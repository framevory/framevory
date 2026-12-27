import argparse
import asyncio
import fcntl
import hmac
import os
import secrets
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError

from framevory.ai.registry import DISPLAY_ORDER, PROVIDERS
from framevory.install.answers import MODEL_TASKS, InstallAnswers, ProviderAnswers
from framevory.install.checks import (
    check_connections,
    error_code,
    provider_endpoint,
    provider_models,
    vector_size,
)
from framevory.install.defaults import current_defaults, stored_secrets
from framevory.install.files import InstallDir
from framevory.install.prompts import PROVIDER_LABELS, Console, errors_of
from framevory.install.render import (
    AI_SEARCH_SECRET,
    AI_SECRET,
    InstallError,
    Rendered,
    apply,
    render,
)
from framevory_api.install.cli import EXIT_CANCELLED, write_admin_state

LOCK_FILE = "web-setup.lock"
MAX_WRONG_TOKENS = 10
EXIT_EXPIRED = 5
EXIT_TOO_MANY_TOKENS = 6
EXIT_BUSY = 7
STOP_DELAY_SECONDS = 0.5
CHECKS_SKIPPED = "checks_skipped"
SCRIPT_TYPE = "text/javascript; charset=utf-8"
SCRIPTS = (
    "ai-fields.js",
    "ai.js",
    "app.js",
    "backup.js",
    "basics.js",
    "folders.js",
    "form.js",
    "review.js",
    "server.js",
)
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/geist.woff2": ("geist.woff2", "font/woff2"),
    "/geist-license.txt": ("geist-license.txt", "text/plain; charset=utf-8"),
    **{f"/{name}": (name, SCRIPT_TYPE) for name in SCRIPTS},
}
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "img-src 'self'; font-src 'self'; form-action 'none'; base-uri 'none'; "
        "frame-ancestors 'none'"
    ),
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}


class SetupBusyError(RuntimeError):
    """Raised when another setup server holds the lock."""


@contextmanager
def setup_lock(folder: InstallDir) -> Iterator[None]:
    """Hold an exclusive lock that the kernel releases when the process ends."""
    folder.state_dir.mkdir(parents=True, exist_ok=True)
    handle = os.open(folder.state_dir / LOCK_FILE, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SetupBusyError("another setup server is running") from exc
        yield
    finally:
        os.close(handle)


@dataclass
class WebSetup:
    """State of one setup server: its token, its deadline and how it ended."""

    folder: InstallDir
    token: str
    expires_at: float
    skip_checks: bool = False
    wrong_tokens: int = 0
    exit_code: int | None = None
    done: asyncio.Event = field(default_factory=asyncio.Event)
    apply_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def finish(self, code: int) -> None:
        """End the setup; later requests are refused."""
        if self.exit_code is None:
            self.exit_code = code
            self.done.set()

    async def authorize(self, request: Request) -> None:
        """Accept only the one-time token; stop after expiry or too many wrong tokens."""
        if self.exit_code is not None:
            raise HTTPException(410, "setup_finished")
        if time.monotonic() >= self.expires_at:
            self.finish(EXIT_EXPIRED)
            raise HTTPException(410, "token_expired")
        scheme, _, value = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() == "bearer" and hmac.compare_digest(value.encode(), self.token.encode()):
            return
        self.wrong_tokens += 1
        if self.wrong_tokens >= MAX_WRONG_TOKENS:
            self.finish(EXIT_TOO_MANY_TOKENS)
        raise HTTPException(401, "invalid_token")


class CheckRequest(BaseModel):
    """Answers to check, and whether to test connections."""

    answers: dict[str, Any]
    test: bool = False


class ProviderRequest(BaseModel):
    """A provider to ask; search is true for the second provider, which has its own key."""

    provider: ProviderAnswers
    search: bool = False

    @property
    def secret(self) -> str:
        """Return the name of the stored key of this provider."""
        return AI_SEARCH_SECRET if self.search else AI_SECRET


class VectorSizeRequest(ProviderRequest):
    """An embedding model to measure."""

    model: str = Field(min_length=1, max_length=200)


class ApplyRequest(BaseModel):
    """Answers to write."""

    answers: dict[str, Any]


def _prepare(
    raw: dict[str, Any], folder: InstallDir
) -> tuple[InstallAnswers, Rendered] | list[str]:
    """Validate and render web answers; the first admin comes from the setup link instead."""
    try:
        answers = InstallAnswers.model_validate({**raw, "admin": None})
        return answers, render(answers, folder)
    except ValidationError as exc:
        return errors_of(exc)
    except InstallError as exc:
        return str(exc).splitlines()


def _providers() -> list[dict[str, Any]]:
    """Describe each provider for the page."""
    return [
        {
            "name": str(name),
            "label": PROVIDER_LABELS[name],
            "tasks": [task.value for task in MODEL_TASKS if task in PROVIDERS[name].tasks],
            "requires_key": PROVIDERS[name].requires_key,
            "self_hosted": PROVIDERS[name].self_hosted,
            "default_base_url": PROVIDERS[name].default_base_url,
        }
        for name in DISPLAY_ORDER
        if name in PROVIDER_LABELS
    ]


def _page(static: Traversable, name: str, media_type: str) -> Callable[[], Response]:
    """Serve one bundled file."""

    def page() -> Response:
        return Response(static.joinpath(name).read_bytes(), media_type=media_type)

    return page


def create_app(setup: WebSetup, console: Console) -> FastAPI:
    """Build the setup page and its token-protected API."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    static = files("framevory_api.install").joinpath("static")
    api = APIRouter(prefix="/api", dependencies=[Depends(setup.authorize)])

    @app.middleware("http")
    async def secure(request: Request, call_next: Any) -> Response:
        response: Response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    @app.exception_handler(HTTPException)
    async def refused(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"error": "invalid_request"}, status_code=422)

    for path, (name, media_type) in STATIC.items():
        app.add_api_route(path, _page(static, name, media_type), include_in_schema=False)

    @api.get("/defaults")
    async def defaults() -> dict[str, Any]:
        return {
            "defaults": current_defaults(setup.folder),
            "stored": stored_secrets(setup.folder),
            "providers": _providers(),
            "skip_checks": setup.skip_checks,
            "expires_in": max(0, round(setup.expires_at - time.monotonic())),
        }

    @api.post("/check")
    async def check(body: CheckRequest) -> dict[str, Any]:
        prepared = _prepare(body.answers, setup.folder)
        if isinstance(prepared, list):
            return {"valid": False, "errors": prepared, "results": [], "notes": []}
        answers, rendered = prepared
        results = []
        if body.test and not setup.skip_checks:
            results = [asdict(result) for result in await check_connections(answers, setup.folder)]
        return {"valid": True, "errors": [], "results": results, "notes": list(rendered.notes)}

    @api.post("/models")
    async def models(body: ProviderRequest) -> dict[str, Any]:
        if setup.skip_checks:
            return {"error_code": CHECKS_SKIPPED, "models": []}
        endpoint = provider_endpoint(body.provider, setup.folder, body.secret)
        try:
            async with httpx.AsyncClient(follow_redirects=False) as http:
                offered = await provider_models(endpoint, http)
        except Exception as exc:
            return {"error_code": error_code(exc), "models": []}
        return {
            "error_code": None,
            "models": [
                {
                    "id": model.id,
                    "name": model.name,
                    "tasks": [task.value for task in MODEL_TASKS if model.fits(task)],
                }
                for model in offered
            ],
        }

    @api.post("/vector-size")
    async def size(body: VectorSizeRequest) -> dict[str, Any]:
        if setup.skip_checks:
            return {"error_code": CHECKS_SKIPPED, "dimensions": None}
        endpoint = provider_endpoint(body.provider, setup.folder, body.secret, body.model)
        try:
            async with httpx.AsyncClient(follow_redirects=False) as http:
                return {"error_code": None, "dimensions": await vector_size(endpoint, http)}
        except Exception as exc:
            return {"error_code": error_code(exc), "dimensions": None}

    @api.post("/apply")
    async def apply_answers(body: ApplyRequest) -> dict[str, Any]:
        async with setup.apply_lock:
            if setup.exit_code is not None:
                raise HTTPException(410, "setup_finished")
            prepared = _prepare(body.answers, setup.folder)
            if isinstance(prepared, list):
                return {"applied": False, "errors": prepared}
            answers, rendered = prepared
            created = apply(rendered, setup.folder)
            write_admin_state(answers, setup.folder)
            setup.finish(0)
        for note in rendered.notes:
            console.say(f"Note: {note}")
        console.say("The configuration was written from the web page.")
        return {"applied": True, "notes": list(rendered.notes), "created": created}

    app.include_router(api)
    return app


async def serve(setup: WebSetup, app: FastAPI, host: str, port: int) -> int:
    """Serve until apply, expiry, too many wrong tokens or an interrupt."""
    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level="warning",
        access_log=False,
        server_header=False,
        date_header=False,
        proxy_headers=False,
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    waiter = asyncio.create_task(setup.done.wait())
    remaining = max(0.0, setup.expires_at - time.monotonic())
    finished, _ = await asyncio.wait(
        {task, waiter}, timeout=remaining, return_when=asyncio.FIRST_COMPLETED
    )
    if not finished:
        setup.finish(EXIT_EXPIRED)
    waiter.cancel()
    if not task.done():
        await asyncio.sleep(STOP_DELAY_SECONDS)
        server.should_exit = True
        await task
    return setup.exit_code if setup.exit_code is not None else EXIT_CANCELLED


def run_web(args: argparse.Namespace, console: Console) -> int:
    """Serve the setup page with a one-time token in the address fragment."""
    folder = InstallDir(Path(args.dir))
    token = secrets.token_urlsafe(32)
    try:
        with setup_lock(folder):
            setup = WebSetup(
                folder=folder,
                token=token,
                expires_at=time.monotonic() + args.token_minutes * 60,
                skip_checks=args.skip_checks,
            )
            console.say(
                "Open this address in a browser on this computer, or through an SSH tunnel:"
            )
            console.say(f"  {args.url.rstrip('/')}/#token={token}")
            console.say(f"The address works once and expires in {args.token_minutes} minutes.")
            code = asyncio.run(serve(setup, create_app(setup, console), args.host, args.port))
    except SetupBusyError as exc:
        console.say(f"error: {exc}")
        return EXIT_BUSY
    messages = {
        EXIT_EXPIRED: "The setup address expired.",
        EXIT_TOO_MANY_TOKENS: "Too many wrong tokens; the setup server stopped.",
        EXIT_CANCELLED: "Cancelled.",
    }
    if code in messages:
        console.say(messages[code])
    return code
