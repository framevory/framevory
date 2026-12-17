import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from PIL import Image, ImageStat
from pydantic import ValidationError

from framevory.config.schema import MediaConfig
from framevory.media.decoding import MediaDecoder
from framevory.media.duplicates import has_detail
from framevory.media.imaging import dhash
from framevory.media.protocol import DecodeReply, DecodeResult, DerivativeFile, MediaError
from framevory.media.sandbox import SandboxError, run_confined
from media_files import FORMATS, encode, jpeg, picture, png_bomb, svg

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="the decoder sandbox needs Linux")


@pytest.fixture
def decoder() -> MediaDecoder:
    """Return a decoder with the default limits."""
    return MediaDecoder(MediaConfig())


async def decode(
    decoder: MediaDecoder, tmp_path: Path, data: bytes, media_type: str, name: str = "input"
) -> DecodeResult:
    """Write data to a file and decode it into a fresh output folder."""
    source = tmp_path / name
    source.write_bytes(data)
    output = tmp_path / "output"
    shutil.rmtree(output, ignore_errors=True)
    output.mkdir()
    return await decoder.decode(source, media_type, output)


def opened(tmp_path: Path, file: str) -> Image.Image:
    """Open a generated derivative."""
    image = Image.open(tmp_path / "output" / file)
    image.load()
    return image


@pytest.mark.parametrize("name", sorted(FORMATS))
async def test_representative_formats_decode(
    decoder: MediaDecoder, tmp_path: Path, name: str
) -> None:
    """Every supported format gives a JPEG thumbnail and preview within their sizes."""
    media_type, build = FORMATS[name]
    result = await decode(decoder, tmp_path, build(), media_type, name)
    thumbnail = opened(tmp_path, result.thumbnail.file)
    preview = opened(tmp_path, result.preview.file)
    assert (thumbnail.format, preview.format) == ("JPEG", "JPEG")
    assert max(thumbnail.size) <= 400
    assert max(preview.size) <= 1600
    assert (preview.width, preview.height) == (result.preview.width, result.preview.height)
    assert result.width > 0
    assert result.height > 0
    assert not thumbnail.getexif()


async def test_orientation_turns_the_picture_upright(decoder: MediaDecoder, tmp_path: Path) -> None:
    """A landscape sensor image with orientation 6 becomes a portrait asset."""
    result = await decode(decoder, tmp_path, jpeg(orientation=6), "image/jpeg")
    assert (result.width, result.height, result.orientation) == (240, 320, 6)
    preview = opened(tmp_path, result.preview.file)
    assert preview.height > preview.width


async def test_capture_time_uses_the_offset_when_present(
    decoder: MediaDecoder, tmp_path: Path
) -> None:
    """A capture time with an offset becomes UTC; without one the wall time is kept."""
    with_offset = await decode(
        decoder, tmp_path, jpeg(taken="2024:06:01 14:30:00", offset="+02:00"), "image/jpeg"
    )
    assert with_offset.captured_at == datetime(2024, 6, 1, 12, 30, tzinfo=UTC)
    without = await decode(decoder, tmp_path, jpeg(taken="2024:06:01 14:30:00"), "image/jpeg")
    assert without.captured_at == datetime(2024, 6, 1, 14, 30, tzinfo=UTC)


async def test_location_is_kept_only_when_allowed(tmp_path: Path) -> None:
    """GPS coordinates are dropped by default and read when the instance allows it."""
    data = jpeg(gps=(41.3874, -2.1686))
    private = await decode(MediaDecoder(MediaConfig()), tmp_path, data, "image/jpeg")
    assert (private.latitude, private.longitude) == (None, None)
    allowed = await decode(
        MediaDecoder(MediaConfig(store_location=True)), tmp_path, data, "image/jpeg"
    )
    assert allowed.latitude == pytest.approx(41.3874, abs=1e-3)
    assert allowed.longitude == pytest.approx(-2.1686, abs=1e-3)


async def test_large_images_are_reduced(decoder: MediaDecoder, tmp_path: Path) -> None:
    """The preview and thumbnail keep the aspect ratio within their limits."""
    result = await decode(decoder, tmp_path, jpeg(picture(4000, 2000)), "image/jpeg")
    assert (result.width, result.height) == (4000, 2000)
    assert (result.preview.width, result.preview.height) == (1600, 800)
    assert (result.thumbnail.width, result.thumbnail.height) == (400, 200)


async def test_transparency_and_deep_color_stay_visible(
    decoder: MediaDecoder, tmp_path: Path
) -> None:
    """Transparent areas become white and 16-bit images are not washed out."""
    clear = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    result = await decode(decoder, tmp_path, encode(clear, "PNG"), "image/png")
    assert opened(tmp_path, result.preview.file).getpixel((50, 50)) == (255, 255, 255)
    media_type, build = FORMATS["photo16.png"]
    deep = await decode(decoder, tmp_path, build(), media_type)
    assert ImageStat.Stat(opened(tmp_path, deep.preview.file)).mean[0] < 200


@pytest.mark.parametrize(
    ("data", "media_type", "code"),
    [
        (jpeg()[:600], "image/jpeg", "media_corrupt"),
        (
            bytes.fromhex("ffd8ffe000104a46494600") + bytes(range(256)) * 64,
            "image/jpeg",
            "media_corrupt",
        ),
        (b"\x89PNG\r\n\x1a\n" + b"\x00" * 200, "image/png", "media_corrupt"),
        (png_bomb(), "image/png", "media_too_large"),
        (b"\x00\x00\x00\x18ftypmp42", "video/mp4", "unsupported_media_type"),
        (b"II*\x00" + b"\x00" * 64, "image/x-adobe-dng", "media_corrupt"),
        (b"<svg", "image/svg+xml", "media_corrupt"),
    ],
)
async def test_corrupt_media_fails_safely(
    decoder: MediaDecoder, tmp_path: Path, data: bytes, media_type: str, code: str
) -> None:
    """Damaged, oversized or unsupported files fail with a stable code."""
    with pytest.raises(MediaError) as caught:
        await decode(decoder, tmp_path, data, media_type)
    assert caught.value.code == code


async def test_svg_cannot_read_server_files(decoder: MediaDecoder, tmp_path: Path) -> None:
    """Links to files on the server are removed before the drawing is rendered."""
    secret = tmp_path / "secret.png"
    Image.new("RGB", (200, 100), (255, 0, 0)).save(secret)
    body = (
        f'<image href="{secret}" width="200" height="100"/>'
        f'<image xlink:href="file://{secret}" width="200" height="100"/>'
    )
    result = await decode(decoder, tmp_path, svg(body), "image/svg+xml")
    pixel = opened(tmp_path, result.preview.file).getpixel((100, 50))
    assert isinstance(pixel, tuple)
    assert pixel[1] > 200
    assert pixel[0] < 50


async def test_svg_with_entities_is_refused(decoder: MediaDecoder, tmp_path: Path) -> None:
    """Entity declarations, which allow expansion attacks, are not accepted."""
    document = b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaa">]>' + svg("&a;")
    with pytest.raises(MediaError) as caught:
        await decode(decoder, tmp_path, document, "image/svg+xml")
    assert caught.value.code == "unsupported_media_type"


def test_similar_pictures_have_close_hashes() -> None:
    """Resized copies stay within the duplicate distance; other pictures do not."""
    original = picture(800, 600)
    copy = original.resize((400, 300)).convert("L").convert("RGB")
    other = picture(800, 600).transpose(Image.Transpose.ROTATE_180)
    assert (dhash(original) ^ dhash(copy)).bit_count() <= 6
    assert (dhash(original) ^ dhash(other)).bit_count() > 16


CONFINED = """
import os, socket
from framevory.media.sandbox import Limits, confine
confine(Limits(memory_bytes=512 * 1024**2, cpu_seconds=10))
for name, action in (
    ("socket", lambda: socket.socket()),
    ("exec", lambda: os.execv("/bin/true", ["true"])),
    ("memory", lambda: bytearray(1024**3)),
    ("file", lambda: open("/etc/hostname", "rb")),
    ("link", lambda: os.symlink("/etc/hostname", "/tmp/framevory-link")),
):
    try:
        action()
        print(name, "allowed")
    except (PermissionError, MemoryError):
        print(name, "denied")
"""


async def test_sandbox_denies_network_exec_files_and_memory() -> None:
    """The confined process cannot open sockets, programs or files, nor exceed its memory."""
    output = await run_confined([sys.executable, "-I", "-c", CONFINED], b"", 30)
    assert output.decode().split("\n")[:5] == [
        "socket denied",
        "exec denied",
        "memory denied",
        "file denied",
        "link denied",
    ]


async def test_sandbox_stops_runaway_processes() -> None:
    """The wall clock and CPU limits stop a process that never ends."""
    with pytest.raises(SandboxError) as timeout:
        await run_confined([sys.executable, "-I", "-c", "while True: pass"], b"", 1)
    assert timeout.value.code == "decoder_timeout"
    spin = (
        "from framevory.media.sandbox import Limits, confine\n"
        "confine(Limits(memory_bytes=512 * 1024**2, cpu_seconds=1))\n"
        "while True: pass\n"
    )
    with pytest.raises(SandboxError) as cpu:
        await run_confined([sys.executable, "-I", "-c", spin], b"", 30)
    assert cpu.value.code == "decoder_limit"


def test_flat_pictures_are_not_compared() -> None:
    """A flat picture has no detail for similarity; a real picture has."""
    assert not has_detail(dhash(Image.new("RGB", (64, 48), "blue")))
    assert not has_detail(-1)
    assert has_detail(dhash(picture()))


def test_reply_cannot_point_at_other_files() -> None:
    """A decoder reply that names another file is refused."""
    size = {"width": 1, "height": 1, "size": 1}
    reply = {
        "reply": {
            "status": "ok",
            "width": 1,
            "height": 1,
            "phash": 0,
            "thumbnail": {"file": "/run/secrets/instance_secret_key", **size},
            "preview": {"file": "preview.jpg", **size},
        }
    }
    with pytest.raises(ValidationError):
        DecodeReply.model_validate(reply)


def test_output_links_are_not_followed(tmp_path: Path) -> None:
    """The worker refuses an output file that is a link to another file."""
    secret = tmp_path / "secret"
    secret.write_bytes(b"secret")
    (tmp_path / "thumbnail.jpg").symlink_to(secret)
    derivative = DerivativeFile(file="thumbnail.jpg", width=1, height=1, size=6)
    with pytest.raises(MediaError) as refused:
        MediaDecoder.read(tmp_path, derivative)
    assert refused.value.code == "decoder_failed"
