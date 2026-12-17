"""Measure upload, processing and search speed of a running Framevory through its API.

Run it in a container of the backend image on the instance network; docs/benchmarks.md
shows how. Each run creates a new organization and prints its results as JSON.
"""

import argparse
import base64
import hashlib
import json
import os
import platform
import random
import statistics
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import av
import numpy as np
from PIL import ExifTags, Image, ImageDraw

API = os.environ.get("BENCH_API", "http://caddy/api/v1/")
DATA = Path(os.environ.get("BENCH_DATA", "/bench"))
PASSWORD_FILE = Path(os.environ.get("BENCH_PASSWORD_FILE", "/run/secrets/bench_password"))
PHOTO_SIZE = (4032, 3024)  # pixels, a 12 MP phone camera
VIDEO_SIZE = (1280, 720)  # pixels
SCENE_SIZE = (1600, 900)  # pixels; the camera pans over each scene
FPS = 30
SCENE_SECONDS = 20
SAMPLE_RATE = 48_000  # Hz
TONE_HZ = 440
VIDEO_BITS_PER_SECOND = 4_000_000  # about 1.8 GB per hour
UPLOADERS = 4
POLL_SECONDS = 2.0
TIMEOUT_SECONDS = 6 * 3600
ACTIVE = {"pending", "running", "retry_wait"}
WORDS = (
    "beach",
    "sunset",
    "mountain",
    "forest",
    "city",
    "street",
    "portrait",
    "team",
    "office",
    "product",
    "event",
    "stage",
    "crowd",
    "river",
    "snow",
    "night",
    "garden",
    "building",
    "car",
    "bridge",
    "market",
    "concert",
)


class Session:
    """A signed-in API session that sends its cookies and CSRF token."""

    def __init__(self, email: str, password: str) -> None:
        self.cookies: dict[str, str] = {}
        self.csrf = ""
        self.csrf = self.call("POST", "auth/login", {"email": email, "password": password})[
            "csrf_token"
        ]

    def send(self, method: str, path: str, data: bytes | None, headers: dict[str, str]) -> bytes:
        """Send one request, keep its cookies and return the body of a successful answer."""
        headers = {**headers, "X-CSRF-Token": self.csrf}
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{name}={value}" for name, value in self.cookies.items())
        request = urllib.request.Request(API + path, data, headers, method=method)  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=300) as response:  # noqa: S310
                for header in response.headers.get_all("Set-Cookie") or []:
                    name, _, rest = header.partition("=")
                    self.cookies[name] = rest.split(";", 1)[0]
                return bytes(response.read())
        except urllib.error.HTTPError as error:
            message = f"{method} {path} answered {error.code}: {error.read()[:300]!r}"
            raise SystemExit(message) from None

    def call(self, method: str, path: str, body: Any = None) -> Any:
        """Send JSON and return the JSON answer."""
        data = None if body is None else json.dumps(body).encode()
        answer = self.send(method, path, data, {"Content-Type": "application/json"})
        return json.loads(answer) if answer else None


def photo(path: Path, seed: int) -> None:
    """Write a 12 MP JPEG with camera EXIF data that differs for each seed."""
    rng = random.Random(seed)  # noqa: S311
    red = Image.linear_gradient("L").rotate(rng.randrange(360)).resize(PHOTO_SIZE)
    green = Image.effect_noise(PHOTO_SIZE, rng.uniform(10, 24))
    blue = Image.radial_gradient("L").resize(PHOTO_SIZE)
    image = Image.merge("RGB", (red, green, blue))
    draw = ImageDraw.Draw(image)
    for _ in range(12):
        x, y = rng.randrange(PHOTO_SIZE[0]), rng.randrange(PHOTO_SIZE[1])
        size = rng.randrange(200, 1200)
        draw.ellipse((x, y, x + size, y + size), fill=tuple(rng.randrange(256) for _ in "rgb"))
    taken = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=17 * seed)
    exif = Image.Exif()
    exif[ExifTags.Base.Make] = "Framevory"
    exif[ExifTags.Base.Model] = "Benchmark 12MP"
    exif.get_ifd(ExifTags.IFD.Exif)[ExifTags.Base.DateTimeOriginal] = taken.strftime(
        "%Y:%m:%d %H:%M:%S"
    )
    image.save(path, "JPEG", quality=90, exif=exif)


def photos(count: int) -> list[Path]:
    """Create the photos that do not exist yet and return all of them."""
    folder = DATA / "photos"
    folder.mkdir(parents=True, exist_ok=True)
    paths = [folder / f"photo-{index:05d}.jpg" for index in range(count)]
    missing = [index for index, path in enumerate(paths) if not path.exists()]
    if missing:
        with ProcessPoolExecutor() as pool:
            list(pool.map(photo, [paths[index] for index in missing], missing))
    return paths


def scene(rng: random.Random) -> Image.Image:
    """Draw one scene that the synthetic camera pans over."""
    image = Image.linear_gradient("L").rotate(rng.randrange(360)).resize(SCENE_SIZE)
    image = Image.merge("RGB", (image, Image.effect_noise(SCENE_SIZE, 12), image))
    draw = ImageDraw.Draw(image)
    for _ in range(20):
        x, y = rng.randrange(SCENE_SIZE[0]), rng.randrange(SCENE_SIZE[1])
        size = rng.randrange(40, 400)
        draw.rectangle((x, y, x + size, y + size), fill=tuple(rng.randrange(256) for _ in "rgb"))
    return image


def video(minutes: int) -> Path:
    """Create a 720p H.264 video with AAC sound of the given length, once."""
    path = DATA / f"video-{minutes}min.mp4"
    if path.exists():
        return path
    rng = random.Random(minutes)  # noqa: S311
    scenes = [scene(rng) for _ in range(12)]
    pan = SCENE_SIZE[0] - VIDEO_SIZE[0]
    scene_frames = FPS * SCENE_SECONDS
    samples_per_frame = SAMPLE_RATE // FPS
    tone = (np.sin(2 * np.pi * TONE_HZ * np.arange(SAMPLE_RATE) / SAMPLE_RATE) * 8000).astype(
        np.int16
    )
    partial = path.with_suffix(".part")
    with av.open(str(partial), "w", format="mp4") as container:
        picture = container.add_stream("libx264", rate=FPS)
        picture.width, picture.height = VIDEO_SIZE
        picture.pix_fmt = "yuv420p"
        picture.bit_rate = VIDEO_BITS_PER_SECOND
        picture.options = {"preset": "veryfast"}
        sound = container.add_stream("aac", rate=SAMPLE_RATE, layout="mono")
        for index in range(minutes * 60 * FPS):
            image = scenes[(index // scene_frames) % len(scenes)]
            left = pan * (index % scene_frames) // scene_frames
            frame = av.VideoFrame.from_image(image.crop((left, 90, left + VIDEO_SIZE[0], 810)))
            frame.pts = index
            container.mux(picture.encode(frame))
            start = index * samples_per_frame % SAMPLE_RATE
            chunk = tone[start : start + samples_per_frame].reshape(1, -1)
            audio = av.AudioFrame.from_ndarray(chunk, format="s16", layout="mono")
            audio.sample_rate = SAMPLE_RATE
            audio.pts = index * samples_per_frame
            container.mux(sound.encode(audio))
        container.mux(picture.encode(None))
        container.mux(sound.encode(None))
    partial.rename(path)
    return path


def sha256(path: Path) -> str:
    """Return the SHA-256 of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def upload(session: Session, org: str, path: Path, media_type: str) -> str:
    """Upload one file in parts, complete it and return the upload id."""
    uploads = f"orgs/{org}/uploads"
    created = session.call(
        "POST",
        uploads,
        {
            "name": path.name,
            "size": path.stat().st_size,
            "media_type": media_type,
            "sha256": sha256(path),
            "idempotency_key": uuid.uuid4().hex,
        },
    )
    with path.open("rb") as file:
        for number in range(1, created["part_count"] + 1):
            chunk = file.read(created["part_size"])
            digest = base64.b64encode(hashlib.sha256(chunk).digest()).decode()
            headers = {
                "Content-Type": "application/octet-stream",
                "Content-Digest": f"sha-256=:{digest}:",
            }
            session.send("PUT", f"{uploads}/{created['id']}/parts/{number}", chunk, headers)
    session.call("POST", f"{uploads}/{created['id']}/complete")
    return str(created["id"])


def job_counts(session: Session) -> dict[tuple[str, str], int]:
    """Count the jobs of every organization by kind and state."""
    counts = session.call("GET", "admin/jobs")["counts"]
    return {(item["kind"], item["state"]): item["count"] for item in counts}


def busy(counts: dict[tuple[str, str], int]) -> set[str]:
    """Return the job kinds that still wait or run."""
    return {kind for (kind, state), count in counts.items() if state in ACTIVE and count}


def wait_idle(session: Session, started: float) -> tuple[float, dict[str, float]]:
    """Wait until no job waits or runs; return the time and when each job kind went idle."""
    idle_at: dict[str, float] = {}
    while True:
        elapsed = time.monotonic() - started
        kinds = busy(job_counts(session))
        for kind in kinds:
            idle_at[kind] = elapsed
        if not kinds:
            return elapsed, idle_at
        if elapsed > TIMEOUT_SECONDS:
            raise SystemExit("the jobs did not finish in time")
        time.sleep(POLL_SECONDS)


def job_delta(
    before: dict[tuple[str, str], int], after: dict[tuple[str, str], int]
) -> dict[str, dict[str, int]]:
    """Return the jobs that finished during the run, by kind and final state."""
    delta: dict[str, dict[str, int]] = {}
    for (kind, state), count in after.items():
        added = count - before.get((kind, state), 0)
        if added and state not in ACTIVE:
            delta.setdefault(kind, {})[state] = added
    return delta


def ingest(session: Session, org: str, files: list[Path], media_type: str) -> dict[str, Any]:
    """Upload files with parallel clients and wait until every job has finished."""
    before = job_counts(session)
    if busy(before):
        raise SystemExit(f"jobs are still running before the run: {sorted(busy(before))}")
    started = time.monotonic()
    with ThreadPoolExecutor(UPLOADERS) as pool:
        ids = list(pool.map(lambda path: upload(session, org, path, media_type), files))
    uploaded = time.monotonic() - started
    finished, idle_at = wait_idle(session, started)
    states = [session.call("GET", f"orgs/{org}/uploads/{upload_id}") for upload_id in ids]
    size = sum(path.stat().st_size for path in files)
    return {
        "files": len(files),
        "bytes": size,
        "upload_seconds": round(uploaded, 1),
        "upload_mb_per_second": round(size / 1e6 / uploaded, 1),
        "total_seconds": round(finished, 1),
        "files_per_minute": round(len(files) / finished * 60, 1),
        "kind_idle_seconds": {kind: round(value, 1) for kind, value in sorted(idle_at.items())},
        "jobs": job_delta(before, job_counts(session)),
        "uploads_completed": sum(1 for state in states if state["asset_id"]),
    }


def percentile(values: list[float], rank: int) -> float:
    """Return a percentile with linear interpolation, rounded to one decimal."""
    return round(statistics.quantiles(values, n=100, method="inclusive")[rank - 1], 1)


def queries() -> Iterator[str]:
    """Yield distinct two-word queries."""
    for first in WORDS:
        for second in WORDS:
            if first != second:
                yield f"{first} {second}"


def search(session: Session, org: str, count: int) -> dict[str, Any]:
    """Time searches once with new queries and again with the same queries."""
    texts = list(queries())[:count]
    results: dict[str, Any] = {}
    for name in ("first", "repeated"):
        latencies, hits = [], []
        for text in texts:
            body = {"query": text, "parse_query": False, "limit": 50}
            started = time.perf_counter()
            answer = session.call("POST", f"orgs/{org}/search", body)
            latencies.append((time.perf_counter() - started) * 1000)
            hits.append(len(answer["hits"]))
        results[name] = {
            "queries": len(texts),
            "p50_ms": percentile(latencies, 50),
            "p95_ms": percentile(latencies, 95),
            "max_ms": round(max(latencies), 1),
            "mean_hits": round(statistics.mean(hits), 1),
        }
    return results


def machine() -> dict[str, Any]:
    """Describe the processor and memory that the containers see."""
    cpuinfo = Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines()
    model = next((line.split(":", 1)[1].strip() for line in cpuinfo if "model name" in line), "")
    meminfo = Path("/proc/meminfo").read_text(encoding="utf-8").split()
    return {
        "cpu": model,
        "cpus": os.cpu_count(),
        "memory_gb": round(int(meminfo[meminfo.index("MemTotal:") + 1]) / 1024**2, 1),
        "kernel": platform.release(),
    }


def main() -> None:
    """Prepare the media, run the chosen measurements and print the results."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    parser.add_argument("--photos", type=int, default=1000)
    parser.add_argument("--video-minutes", type=int, default=60)
    parser.add_argument("--searches", type=int, default=200)
    arguments = parser.parse_args()
    files = photos(arguments.photos) if arguments.photos else []
    clip = video(arguments.video_minutes) if arguments.video_minutes else None
    session = Session(arguments.email, PASSWORD_FILE.read_text(encoding="utf-8").strip())
    stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
    org = session.call(
        "POST", "orgs", {"name": f"Benchmark {stamp}", "slug": f"benchmark-{stamp}"}
    )["id"]
    results: dict[str, Any] = {"started": stamp, "machine": machine()}
    if files:
        results["photos"] = ingest(session, org, files, "image/jpeg")
    if arguments.searches:
        results["search"] = search(session, org, arguments.searches)
    if clip:
        results["video"] = ingest(session, org, [clip], "video/mp4")
        results["video"]["minutes"] = arguments.video_minutes
    text = json.dumps(results, indent=2)
    (DATA / f"results-{stamp}.json").write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
