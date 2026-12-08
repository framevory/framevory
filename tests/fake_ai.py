import base64
import hashlib
import io
import json
import math
import re
from typing import Any

import httpx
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


def _main_color(request: httpx.Request) -> str:
    """Return the scene color of the image in a vision request."""
    body = json.loads(request.content)
    for part in body["messages"][-1]["content"]:
        url = part.get("image_url", {}).get("url", "") if isinstance(part, dict) else ""
        if url.startswith("data:"):
            data = base64.b64decode(url.split(",", 1)[1])
            mean = ImageStat.Stat(Image.open(io.BytesIO(data)).convert("RGB")).mean
            return min(COLORS, key=lambda name: math.dist(COLORS[name], mean))
    raise AssertionError("The vision request has no image")


def vision_reply(request: httpx.Request) -> httpx.Response:
    """Describe a scene picture by its main color."""
    reply = {
        "actions": [],
        "setting": None,
        "visible_text": [],
        "uncertainty": [],
        "language": "en",
        **SCENES[_main_color(request)],
    }
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": json.dumps(reply)}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 40},
        },
    )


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
