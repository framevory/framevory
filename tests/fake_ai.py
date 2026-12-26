import base64
import hashlib
import io
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any

import httpx
import respx
from PIL import Image, ImageDraw, ImageStat

WORD = re.compile(r"[a-z0-9]+")
STOP_WORDS = frozenset(
    {"and", "are", "for", "from", "into", "the", "with", "this", "that", "was", "were"}
)
SCENES: dict[str, dict[str, Any]] = {
    "red": {
        "description": "A red sports car parked on a city street at night.",
        "objects": ["car", "street"],
        "tags": ["car", "night", "city"],
        "colors": ["red"],
    },
    "blue": {
        "description": "Waves rolling onto a sandy beach under a clear sky.",
        "objects": ["waves", "sand"],
        "tags": ["beach", "ocean", "summer"],
        "colors": ["blue"],
    },
    "green": {
        "description": "Tall trees along a forest trail in the morning light.",
        "objects": ["trees", "trail"],
        "tags": ["forest", "hiking"],
        "colors": ["green"],
    },
}
COLORS = {"red": (200, 30, 30), "blue": (30, 60, 200), "green": (30, 160, 50)}


def bag_of_words(text: str, dimensions: int) -> list[float]:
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


def scene(color: str, width: int = 320, height: int = 240) -> Image.Image:
    """Draw a picture whose main color decides what the fake vision provider sees."""
    image = Image.new("RGB", (width, height), COLORS[color])
    draw = ImageDraw.Draw(image)
    draw.rectangle((width // 8, height // 6, width // 3, height // 2), fill="white")
    draw.ellipse((width // 2, height // 2, width - 10, height - 10), fill="black")
    return image


def _image_color(body: dict[str, Any]) -> str | None:
    """Return the scene color of the image in a chat request, if it has one."""
    content = body["messages"][-1]["content"]
    for part in content if isinstance(content, list) else ():
        url = part.get("image_url", {}).get("url", "")
        if url.startswith("data:"):
            data = base64.b64decode(url.split(",", 1)[1])
            mean = ImageStat.Stat(Image.open(io.BytesIO(data)).convert("RGB")).mean
            return min(COLORS, key=lambda name: math.dist(COLORS[name], mean))
    return None


def _vision_message(color: str) -> dict[str, Any]:
    """Describe a scene picture by its main color."""
    reply = {
        "actions": [],
        "setting": None,
        "visible_text": [],
        "uncertainty": [],
        "language": "en",
        **SCENES[color],
    }
    return {"content": json.dumps(reply)}


@dataclass
class FakeAssistant:
    """Plays a model that searches with the question, then cites the first results."""

    arguments: dict[str, Any] | None = None
    tool_name: str = "search_assets"
    always_search: bool = False
    calls: int = 1
    extra: str = ""

    def message(self, body: dict[str, Any]) -> dict[str, Any]:
        """Return the next model turn of a conversation."""
        messages = body["messages"]
        last = messages[-1]
        if "tools" in body and (last["role"] == "user" or self.always_search):
            question = next(
                item["content"] for item in reversed(messages) if item["role"] == "user"
            )
            calls = [
                {
                    "id": f"call_{len(messages)}_{number}",
                    "type": "function",
                    "function": {
                        "name": self.tool_name,
                        "arguments": json.dumps(self.arguments or {"query": question}),
                    },
                }
                for number in range(self.calls)
            ]
            return {"content": None, "tool_calls": calls}
        if last["role"] == "tool":
            results = json.loads(last["content"]).get("results", [])
            cited = " ".join(f"[asset:{item['id']}]" for item in results[:2])
            text = f"I found {cited}." if cited else "Nothing matched."
        else:
            text = "I could not finish the search."
        return {"content": text + self.extra}


@dataclass
class FakeMatcher:
    """Plays a model that knows related words and rates candidates by the wanted words they hold."""

    words: list[str] = field(default_factory=list)
    reply: str | None = None

    def message(self, body: dict[str, Any]) -> dict[str, Any] | None:
        """Answer a request for words or a comparison; return None for other requests."""
        content = body["messages"][-1]["content"]
        if not isinstance(content, str) or not content.startswith("Search: "):
            return None
        query, *lines = content.split("\n")
        if not lines:
            return {"content": json.dumps({"words": self.words})}
        if self.reply is not None:
            return {"content": self.reply}
        wanted = {word for word in WORD.findall(query.lower())[1:] if len(word) > 3}
        wanted = set(self.words) or wanted
        matches = []
        for candidate in map(json.loads, lines[1:]):
            held = wanted & set(WORD.findall(json.dumps(candidate).lower()))
            percent = 100 * len(held) / len(wanted) if wanted else 0
            matches.append({"n": candidate["n"], "percent": percent, "reason": " ".join(held)})
        return {"content": json.dumps({"matches": matches})}


class FakeProvider:
    """A mocked OpenAI-compatible provider: scene vision, bag-of-words vectors, an assistant."""

    def __init__(self, mock: respx.MockRouter, base_url: str) -> None:
        self.assistant = FakeAssistant()
        self.matcher = FakeMatcher()
        self.chat = mock.post(f"{base_url}/chat/completions").mock(side_effect=self._chat)
        self.embeddings = mock.post(f"{base_url}/embeddings").mock(side_effect=embeddings_reply)

    def _chat(self, request: httpx.Request) -> httpx.Response:
        """Answer a vision or an assistant request."""
        body = json.loads(request.content)
        color = _image_color(body)
        if color:
            message = _vision_message(color)
        else:
            message = self.matcher.message(body) or self.assistant.message(body)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": message}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 40},
            },
        )

    def requests(self, kind: str) -> list[dict[str, Any]]:
        """Return the decoded bodies of the vision or assistant requests, in order."""
        bodies = [json.loads(call.request.content) for call in self.chat.calls]
        return [body for body in bodies if (_image_color(body) is None) == (kind == "assistant")]


class FakeGemini:
    """Plays a Gemini 3 model: two searches at once, and no reply without its signature."""

    signature = "c2lnbmF0dXJl"

    def __init__(self, mock: respx.MockRouter, base_url: str, model: str) -> None:
        url = f"{base_url}/models/{model}:generateContent"
        self.route = mock.post(url).mock(side_effect=self._reply)

    def _reply(self, request: httpx.Request) -> httpx.Response:
        """Check the function calls since the last question, then search or answer."""
        contents = json.loads(request.content)["contents"]
        asked = max(index for index, turn in enumerate(contents) if "text" in turn["parts"][0])
        for turn in contents[asked:]:
            calls = [part for part in turn["parts"] if "functionCall" in part]
            if calls and calls[0].get("thoughtSignature") != self.signature:
                return httpx.Response(400, json={"error": {"message": "missing signature"}})
        if len(contents) > asked + 1:
            return self._turn([{"text": "Both searches are done."}])
        question = contents[asked]["parts"][0]["text"]
        call = {"name": "search_assets", "args": {"query": question}}
        first = {"functionCall": {**call, "id": "a1"}, "thoughtSignature": self.signature}
        return self._turn([first, {"functionCall": {**call, "id": "a2"}}])

    @staticmethod
    def _turn(parts: list[dict[str, Any]]) -> httpx.Response:
        """Return one model turn."""
        return httpx.Response(200, json={"candidates": [{"content": {"parts": parts}}]})

    def requests(self) -> list[list[dict[str, Any]]]:
        """Return the contents of each request, in order."""
        return [json.loads(call.request.content)["contents"] for call in self.route.calls]


def embeddings_reply(request: httpx.Request) -> httpx.Response:
    """Embed each input text as a bag of words."""
    body = json.loads(request.content)
    texts = [body["input"]] if isinstance(body["input"], str) else body["input"]
    dimensions = int(body.get("dimensions") or 64)
    return httpx.Response(
        200,
        json={
            "data": [
                {"index": index, "embedding": bag_of_words(text, dimensions)}
                for index, text in enumerate(texts)
            ],
            "usage": {"prompt_tokens": sum(len(text) for text in texts) // 4},
        },
    )
