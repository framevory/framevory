"""Deterministic OpenAI-compatible provider for development and tests; it runs no model."""

import hashlib
import json
import math
import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

PORT = int(os.environ.get("FAKE_AI_PORT", "8000"))
API_KEY = os.environ.get("FAKE_AI_KEY", "")
DEFAULT_DIMENSIONS = int(os.environ.get("FAKE_AI_DIMENSIONS", "1024"))
CHARS_PER_TOKEN = 4
DESCRIPTION = {
    "description": "A test image from the fake AI provider.",
    "objects": ["test pattern"],
    "actions": [],
    "tags": ["test"],
    "colors": ["blue"],
    "setting": None,
    "visible_text": [],
    "uncertainty": ["The fake provider does not look at the image."],
    "language": "en",
}


def vector(text: str, dimensions: int) -> list[float]:
    """Return a unit vector that depends only on the text."""
    values = []
    counter = 0
    while len(values) < dimensions:
        digest = hashlib.sha256(f"{counter}:{text}".encode()).digest()
        values.extend((byte - 127.5) / 127.5 for byte in digest)
        counter += 1
    values = values[:dimensions]
    norm = math.sqrt(sum(value * value for value in values)) or 1.0
    return [value / norm for value in values]


def has_image(messages: list[dict[str, Any]]) -> bool:
    """Return whether a chat request contains an image part."""
    return any(
        isinstance(message.get("content"), list)
        and any(part.get("type") == "image_url" for part in message["content"])
        for message in messages
    )


class Handler(BaseHTTPRequestHandler):
    """Answer the OpenAI endpoints that Framevory uses."""

    def do_GET(self) -> None:
        """Report health."""
        if self.path == "/health":
            self._send(HTTPStatus.OK, {"status": "ok"})
        else:
            self._send(HTTPStatus.NOT_FOUND, {"error": {"message": "Not found"}})

    def do_POST(self) -> None:
        """Route a request after the key check."""
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        if API_KEY and self.headers.get("Authorization") != f"Bearer {API_KEY}":
            self._send(HTTPStatus.UNAUTHORIZED, {"error": {"message": "Incorrect API key"}})
            return
        if self.path == "/v1/chat/completions":
            self._chat(json.loads(body))
        elif self.path == "/v1/embeddings":
            self._embeddings(json.loads(body))
        elif self.path == "/v1/audio/transcriptions":
            self._send(
                HTTPStatus.OK,
                {
                    "language": "english",
                    "duration": 1.0,
                    "segments": [{"start": 0.0, "end": 1.0, "text": "Fake transcript."}],
                },
            )
        else:
            self._send(HTTPStatus.NOT_FOUND, {"error": {"message": "Not found"}})

    def _chat(self, request: dict[str, Any]) -> None:
        """Return a description for images and OK for text."""
        messages = request.get("messages", [])
        text = json.dumps(DESCRIPTION) if has_image(messages) else "OK"
        self._send(
            HTTPStatus.OK,
            {
                "model": f"{request.get('model', 'fake')}-fake",
                "choices": [{"message": {"role": "assistant", "content": text}}],
                "usage": {
                    "prompt_tokens": len(json.dumps(messages)) // CHARS_PER_TOKEN,
                    "completion_tokens": len(text) // CHARS_PER_TOKEN,
                },
            },
        )

    def _embeddings(self, request: dict[str, Any]) -> None:
        """Return one deterministic vector per input text."""
        texts = request.get("input", [])
        texts = [texts] if isinstance(texts, str) else texts
        dimensions = int(request.get("dimensions") or DEFAULT_DIMENSIONS)
        self._send(
            HTTPStatus.OK,
            {
                "model": f"{request.get('model', 'fake')}-fake",
                "data": [
                    {"index": index, "embedding": vector(text, dimensions)}
                    for index, text in enumerate(texts)
                ],
                "usage": {"prompt_tokens": sum(len(text) for text in texts) // CHARS_PER_TOKEN},
            },
        )

    def _send(self, status: HTTPStatus, body: dict[str, Any]) -> None:
        """Write a JSON response."""
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:
        """Log one line per request without bodies."""
        print(f"{self.command} {self.path} {args[1] if len(args) > 1 else ''}", flush=True)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()  # noqa: S104
