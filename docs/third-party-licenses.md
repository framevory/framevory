# Third-party licenses

This file lists the packages that the Framevory release images run, with the license that
each package declares. `scripts/check-licenses.sh` writes it from `uv.lock` and
`apps/web/package-lock.json`, and CI checks that it is current.

Licenses outside this list need a review before a release: 0BSD, Apache-2.0, BSD-2-Clause, BSD-3-Clause, CC0-1.0, HPND, ISC, LGPL-2.1-or-later, LGPL-3.0-or-later, MIT, MIT-0, MIT-CMU, MPL-2.0, OFL-1.1, PSF-2.0, Unlicense, Zlib.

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

## Python packages

| Package | Version | License |
|---|---|---|
| aiobotocore | 3.10.0 | Apache-2.0 |
| aiohappyeyeballs | 2.7.1 | PSF-2.0 |
| aiohttp | 3.14.5 | Apache-2.0 AND MIT |
| aioitertools | 0.13.0 | MIT |
| aiosignal | 1.4.0 | Apache-2.0 |
| alembic | 1.20.1 | MIT |
| amqp | 5.4.2 | BSD-3-Clause |
| annotated-doc | 0.0.7 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| argon2-cffi | 25.1.0 | MIT |
| argon2-cffi-bindings | 26.2.0 | MIT |
| asyncpg | 0.32.0 | Apache-2.0 |
| attrs | 26.1.0 | MIT |
| av | 19.1.0 | BSD-3-Clause |
| billiard | 4.3.2 | BSD-3-Clause |
| botocore | 1.43.117 | Apache-2.0 |
| celery | 5.7.0 | BSD-3-Clause |
| certifi | 2026.11.20 | MPL-2.0 |
| cffi | 2.1.1 | MIT-0 |
| click | 8.5.1 | BSD-3-Clause |
| click-didyoumean | 0.3.1 | MIT |
| click-plugins | 1.1.1.2 | BSD-3-Clause |
| click-repl | 0.4.1 | MIT |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause |
| defusedxml | 0.7.1 | PSF-2.0 |
| fastapi | 0.165.2 | MIT |
| frozenlist | 1.8.0 | Apache-2.0 |
| greenlet | 3.5.6 | MIT AND PSF-2.0 |
| h11 | 0.16.0 | MIT |
| httpcore | 1.0.9 | BSD-3-Clause |
| httptools | 0.9.0 | MIT |
| httpx | 0.29.0 | BSD-3-Clause |
| idna | 3.21 | BSD-3-Clause |
| jmespath | 1.1.0 | MIT |
| kombu | 5.7.0 | BSD-3-Clause |
| mako | 1.4.3 | MIT |
| markupsafe | 3.0.4 | BSD-3-Clause |
| multidict | 7.2.1 | Apache-2.0 |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| opentelemetry-api | 1.46.1 | Apache-2.0 |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause |
| pgvector | 0.5.1 | MIT |
| pi-heif | 1.4.0 | BSD-3-Clause |
| pillow | 13.0.0 | MIT-CMU |
| prompt-toolkit | 3.0.53 | BSD-3-Clause |
| propcache | 0.5.4 | Apache-2.0 |
| pycparser | 3.12 | BSD-3-Clause |
| pydantic | 2.14.4 | MIT |
| pydantic-core | 2.50.5 | MIT |
| pyjwt | 2.15.1 | MIT |
| python-dateutil | 2.9.0.post0 | Apache-2.0 / BSD-3-Clause |
| python-dotenv | 1.2.4 | BSD-3-Clause |
| pyyaml | 6.0.4 | MIT |
| rawpy | 0.28.0 | MIT |
| redis | 8.2.0 | MIT |
| resvg-py | 0.5.0 | MIT |
| six | 1.17.0 | MIT |
| sqlalchemy | 2.1.10 | MIT |
| starlette | 1.10.0 | BSD-3-Clause |
| typing-extensions | 4.16.0 | PSF-2.0 |
| typing-inspection | 0.4.5 | MIT |
| tzlocal | 5.4.5 | MIT |
| urllib3 | 2.8.0 | MIT |
| uvicorn | 0.56.0 | BSD-3-Clause |
| uvloop | 0.23.0 | MIT |
| vine | 5.1.0 | BSD-3-Clause |
| watchfiles | 1.3.0 | MIT |
| wcwidth | 0.9.6 | MIT |
| websockets | 17.4 | BSD-3-Clause |
| wrapt | 2.5.2 | BSD-2-Clause |
| yarl | 1.25.1 | Apache-2.0 |

## Web packages

| Package | Version | License |
|---|---|---|
| @fontsource-variable/geist | 5.3.1 | OFL-1.1 |
| @hookform/resolvers | 7.0.12 | MIT |
| @noble/hashes | 2.5.0 | MIT |
| @standard-schema/utils | 0.3.0 | MIT |
| @tanstack/history | 1.162.5 | MIT |
| @tanstack/query-core | 5.108.7 | MIT |
| @tanstack/react-query | 5.108.7 | MIT |
| @tanstack/react-router | 1.171.0 | MIT |
| @tanstack/react-store | 0.11.4 | MIT |
| @tanstack/react-virtual | 3.14.32 | MIT |
| @tanstack/router-core | 1.172.0 | MIT |
| @tanstack/store | 0.11.3 | MIT |
| @tanstack/virtual-core | 3.19.17 | MIT |
| cookie-es | 3.1.1 | MIT |
| html-parse-stringify | 4.0.1 | MIT |
| i18next | 27.2.11 | MIT |
| isbot | 5.2.5 | Unlicense |
| lucide-react | 1.89.0 | ISC |
| openapi-fetch | 0.17.0 | MIT |
| openapi-typescript-helpers | 0.1.0 | MIT |
| react | 19.3.1 | MIT |
| react-dom | 19.3.1 | MIT |
| react-hook-form | 7.93.0 | MIT |
| react-i18next | 18.0.3 | MIT |
| scheduler | 0.28.0 | MIT |
| seroval | 1.9.0 | MIT |
| seroval-plugins | 1.9.0 | MIT |
| use-sync-external-store | 1.7.0 | MIT |
| zod | 4.6.7 | MIT |
