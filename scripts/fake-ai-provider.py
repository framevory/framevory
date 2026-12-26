"""Deterministic OpenAI-compatible provider for development and tests; it runs no model."""

import hashlib
import json
import math
import os
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

PORT = int(os.environ.get("FAKE_AI_PORT", "8000"))
API_KEY = os.environ.get("FAKE_AI_KEY", "")
DEFAULT_DIMENSIONS = int(os.environ.get("FAKE_AI_DIMENSIONS", "1024"))
CHARS_PER_TOKEN = 4
WORD = re.compile(r"[a-z0-9]+")
STOP_WORDS = frozenset({"and", "are", "for", "from", "into", "the", "with", "this", "that"})
SCENES = (
    ("A red sports car parked on a city street at night.", ["car", "street"], ["car", "city"]),
    ("Waves rolling onto a sandy beach under a clear sky.", ["waves", "sand"], ["beach", "sea"]),
    ("Tall trees along a forest trail in the morning light.", ["trees", "trail"], ["forest"]),
    ("A team meeting around a wooden table in a bright office.", ["table", "laptop"], ["office"]),
    ("A snowy mountain peak above a quiet blue lake.", ["mountain", "lake"], ["landscape"]),
    ("A plate of pasta with tomatoes on a kitchen counter.", ["plate", "pasta"], ["food"]),
)
TOOL_NAME = "search_assets"
SEARCH_PREFIX = "Search: "
CITED_RESULTS = 3


def description(seed: str) -> dict[str, Any]:
    """Pick one of a few fixed scenes from a hash of the image, so the library varies."""
    text, objects, tags = SCENES[int(hashlib.sha256(seed.encode()).hexdigest(), 16) % len(SCENES)]
    return {
        "description": text,
        "objects": objects,
        "actions": [],
        "tags": tags,
        "colors": [],
        "setting": None,
        "visible_text": [],
        "uncertainty": ["The fake provider does not look at the image."],
        "language": "en",
    }


def vector(text: str, dimensions: int) -> list[float]:
    """Return a unit vector of hashed word counts, so that shared words mean similar vectors."""
    values = [0.0] * dimensions
    for word in WORD.findall(text.lower()):
        if len(word) < 3 or word in STOP_WORDS:
            continue
        stem = word[:-1] if len(word) > 3 and word.endswith("s") else word
        digest = hashlib.sha256(stem.encode()).digest()
        values[int.from_bytes(digest[:4], "big") % dimensions] += 1.0 if digest[4] & 1 else -1.0
    norm = math.sqrt(sum(value * value for value in values))
    if not norm:
        values[0], norm = 1.0, 1.0
    return [value / norm for value in values]


def image_url(messages: list[dict[str, Any]]) -> str | None:
    """Return the address of the first image part of a chat request."""
    for message in messages:
        content = message.get("content")
        for part in content if isinstance(content, list) else ():
            if part.get("type") == "image_url":
                return str(part["image_url"]["url"])
    return None


def matching_turn(content: str) -> dict[str, Any]:
    """Give the words of a search, or rate candidates by the share of its words that they hold."""
    search, *lines = content.split("\n")
    wanted = {word for word in WORD.findall(search.lower())[1:] if len(word) > 3}
    if not lines:
        return {"words": sorted(wanted)}
    matches = []
    for line in lines[1:]:
        held = sorted(wanted & set(WORD.findall(line.lower())))
        percent = round(100 * len(held) / len(wanted)) if wanted else 0
        reason = f"The fake provider found: {', '.join(held)}."
        matches.append({"n": json.loads(line)["n"], "percent": percent, "reason": reason})
    return {"matches": matches}


def assistant_turn(request: dict[str, Any]) -> dict[str, Any]:
    """Search once with the question, then cite the first results."""
    messages = request.get("messages", [])
    last = messages[-1] if messages else {}
    if str(last.get("content")).startswith(SEARCH_PREFIX):
        return {"role": "assistant", "content": json.dumps(matching_turn(last["content"]))}
    if request.get("tools") and last.get("role") == "user":
        call = {
            "id": f"call_{len(messages)}",
            "type": "function",
            "function": {"name": TOOL_NAME, "arguments": json.dumps({"query": last["content"]})},
        }
        return {"role": "assistant", "content": None, "tool_calls": [call]}
    if last.get("role") == "tool":
        results = json.loads(last.get("content") or "{}").get("results", [])
        cited = ", ".join(f"[asset:{item['id']}]" for item in results[:CITED_RESULTS])
        text = f"These assets match: {cited}." if cited else "No asset matches this question."
        return {"role": "assistant", "content": text}
    return {"role": "assistant", "content": "OK"}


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
        """Describe images; play a searching assistant for text."""
        messages = request.get("messages", [])
        url = image_url(messages)
        if url is not None:
            message = {"role": "assistant", "content": json.dumps(description(url))}
        else:
            message = assistant_turn(request)
        self._send(
            HTTPStatus.OK,
            {
                "model": f"{request.get('model', 'fake')}-fake",
                "choices": [{"message": message}],
                "usage": {
                    "prompt_tokens": len(json.dumps(messages)) // CHARS_PER_TOKEN,
                    "completion_tokens": len(json.dumps(message)) // CHARS_PER_TOKEN,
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
