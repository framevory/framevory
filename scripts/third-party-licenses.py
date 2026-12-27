"""Write the third-party license inventory of the runtime Python and web packages."""

import argparse
import json
import re
import sys
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement

ALLOWED = (
    "0BSD",
    "Apache-2.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "CC0-1.0",
    "HPND",
    "ISC",
    "LGPL-2.1-or-later",
    "LGPL-3.0-or-later",
    "MIT",
    "MIT-0",
    "MIT-CMU",
    "MPL-2.0",
    "OFL-1.1",
    "PSF-2.0",
    "Unlicense",
    "Zlib",
)
CLASSIFIERS = {
    "Apache Software License": "Apache-2.0",
    "BSD License": "BSD-3-Clause",
    "ISC License (ISCL)": "ISC",
    "MIT License": "MIT",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "Python Software Foundation License": "PSF-2.0",
    "The Unlicense (Unlicense)": "Unlicense",
    "Historical Permission Notice and Disclaimer (HPND)": "HPND",
    "GNU Lesser General Public License v3 or later (LGPLv3+)": "LGPL-3.0-or-later",
    "GNU Lesser General Public License v2 or later (LGPLv2+)": "LGPL-2.1-or-later",
}
NAMES = {
    "apache 2.0": "Apache-2.0",
    "apache license 2.0": "Apache-2.0",
    "apache software license": "Apache-2.0",
    "apache-2.0": "Apache-2.0",
    "bsd": "BSD-3-Clause",
    "bsd license": "BSD-3-Clause",
    "bsd-3-clause": "BSD-3-Clause",
    "mit": "MIT",
    "mit license": "MIT",
    "new bsd": "BSD-3-Clause",
    "new bsd license": "BSD-3-Clause",
    "psf": "PSF-2.0",
    "psfl": "PSF-2.0",
}
# The resvg-py wheel declares no license; its repository states MIT.
OVERRIDES = {"resvg-py": "MIT"}
HEADER = """# Third-party licenses

This file lists the packages that the Framevory release images run, with the license that
each package declares. `scripts/check-licenses.sh` writes it from `uv.lock` and
`apps/web/package-lock.json`, and CI checks that it is current.

Licenses outside this list need a review before a release: {allowed}.

## Native libraries and images

Some Python wheels contain native libraries with their own licenses. The most important are
FFmpeg with the GPL-2.0-or-later encoders x264 and x265 in `av`, libheif and libde265
(LGPL-3.0-or-later) in `pi-heif`, and LibRaw (LGPL-2.1) in `rawpy`. Framevory uses the GPL
libraries under GPL-3.0-or-later, which is compatible with its AGPL-3.0-only license.
`third_party/manifest.toml` lists these libraries, and CI checks the list against the
images. The license texts are in the images:

- backend: `/usr/share/doc/framevory/third-party-notices.txt`, the `*.dist-info/licenses`
  folders of the Python packages, `framevory_api/install/static/geist-license.txt` for the
  Geist font of the setup page (OFL-1.1), and `/usr/share/doc/*/copyright` for Debian packages
- web: `/usr/share/doc/framevory/third-party-notices.txt` for Caddy and its Go modules,
  and `/third-party-licenses.txt` of the web app for its npm packages

Each release has the file `framevory-VERSION-third-party-sources.tar` with the source
archives, patches and build scripts of the GPL and LGPL libraries, and the lists of Debian
packages in both images.

The LGPL libraries (FFmpeg and GnuTLS in `av`, libheif and libde265 in `pi-heif`, LibRaw in
`rawpy`) are separate shared libraries, and you can replace them with modified versions.
Nothing in the Framevory license stops you from changing the combined work or from reverse
engineering it to debug such changes.

The Compose file also starts images that their publishers distribute: PostgreSQL with
pgvector (PostgreSQL License), Redis (RSALv2, SSPLv1 or AGPLv3, at the user's choice),
RustFS (Apache-2.0) and restic (BSD-2-Clause).

## Media codec patents

Framevory contains software that encodes and decodes media formats such as H.264/AVC,
H.265/HEVC, AAC and MP3: FFmpeg, x264 and x265 in `av`, and libde265 in `pi-heif`. Patents
of other parties can cover some of these formats in some countries. Depending on the law and
the use, a patent license or a royalty payment can be necessary. The open source licenses of
Framevory and of these libraries do not grant all such patent rights. Users and distributors
must check what applies to their use and their countries.

The AMD AMF headers in `av` carry a notice from AMD: AMD gives no license for the media
standards, and the user pays any royalties that apply. The backend notices file has the full
text.

## Redis

Framevory uses Redis 8 as a separate service. The Compose file pulls the official image from
Docker Hub, and the Framevory images do not contain the Redis server. Redis 8 is available
under RSALv2, SSPLv1 or AGPLv3, and users can choose AGPLv3. The Redis repository at
https://github.com/redis/redis has the source code and the license texts. Framevory talks to
Redis over the network with the `redis` Python package (MIT).
"""
_NAME = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==")


def canonical(name: str) -> str:
    """Normalize a package name as PEP 503 does."""
    return re.sub(r"[-_.]+", "-", name).lower()


def python_license(dist: metadata.Distribution) -> str:
    """Return the declared license: SPDX expression, known name, classifiers or short field."""
    info = dist.metadata
    override = OVERRIDES.get(canonical(info["Name"]))
    expression = (info.get("License-Expression") or "").strip()
    field = (info.get("License") or "").strip()
    found = sorted(
        {
            CLASSIFIERS.get(value.rsplit(" :: ", 1)[-1], value.rsplit(" :: ", 1)[-1])
            for value in info.get_all("Classifier") or []
            if value.startswith("License :: ")
        }
    )
    short = field if "\n" not in field and len(field) <= 60 else ""
    return (
        override
        or expression
        or NAMES.get(short.lower())
        or " / ".join(found)
        or short
        or "UNKNOWN"
    )


def allowed(expression: str) -> bool:
    """Accept an expression when one alternative, or each part, is in the allowed list."""
    if " / " in expression:
        return all(allowed(part) for part in expression.split(" / "))
    if " OR " in expression:
        return any(allowed(part) for part in expression.split(" OR "))
    parts = [part.strip(" ()") for part in expression.split(" AND ")]
    return all(part in ALLOWED for part in parts)


def python_rows(requirements: Path) -> list[tuple[str, str, str]]:
    """Return name, version and license of each runtime Python package."""
    wanted = set()
    for line in requirements.read_text(encoding="utf-8").splitlines():
        if _NAME.match(line.strip()):
            requirement = Requirement(line.strip())
            if requirement.marker is None or requirement.marker.evaluate():
                wanted.add(canonical(requirement.name))
    rows = {}
    for dist in metadata.distributions():
        name = canonical(dist.metadata["Name"])
        if name in wanted:
            rows[name] = (name, dist.version, python_license(dist))
    missing = wanted - rows.keys()
    if missing:
        raise SystemExit(f"Packages not installed: {', '.join(sorted(missing))}")
    return sorted(rows.values())


def web_rows(package_lock: Path) -> list[tuple[str, str, str]]:
    """Return name, version and license of each production web package."""
    packages = json.loads(package_lock.read_text(encoding="utf-8"))["packages"]
    return sorted(
        (path.rsplit("node_modules/", 1)[-1], entry["version"], entry.get("license", "UNKNOWN"))
        for path, entry in packages.items()
        if path and not entry.get("dev") and not entry.get("devOptional")
    )


def table(title: str, rows: list[tuple[str, str, str]]) -> list[str]:
    """Render one Markdown table, marking licenses that need review."""
    lines = [f"## {title}", "", "| Package | Version | License |", "|---|---|---|"]
    for name, version, license_ in rows:
        mark = "" if allowed(license_) else " (review)"
        lines.append(f"| {name} | {version} | {license_}{mark} |")
    return [*lines, ""]


def main() -> None:
    """Print the inventory, or compare it with a file; fail when a license needs review."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--requirements", type=Path, required=True)
    parser.add_argument("--package-lock", type=Path, required=True)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    python, web = python_rows(args.requirements), web_rows(args.package_lock)
    text = "\n".join(
        [
            HEADER.format(allowed=", ".join(ALLOWED)),
            *table("Python packages", python),
            *table("Web packages", web),
        ]
    )
    review = [row for row in python + web if not allowed(row[2])]
    if args.check is None:
        sys.stdout.write(text)
    elif args.check.read_text(encoding="utf-8") != text:
        raise SystemExit(f"{args.check} is not current: run scripts/check-licenses.sh --write")
    if review:
        names = ", ".join(f"{name} ({license_})" for name, _, license_ in review)
        print(f"Licenses that need review: {names}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
