# Contributing to Framevory

Thank you for helping. This guide explains how to propose a change.

## Workflow

- Create a branch from `develop`: `feature/short-description` or `fix/short-description`.
- Open the pull request against `develop`. `main` contains released versions only.
- Describe the requirement, the tests you added, migration notes and the security impact.

## Checks

All checks run in containers, so you only need Docker and Bash:

```bash
scripts/check-backend.sh   # ruff, mypy, pytest
scripts/check-web.sh       # eslint, prettier, vitest with axe checks, build
scripts/check-shell.sh     # shellcheck
```

The continuous integration pipeline runs the same scripts, a Compose smoke test and a secret scan.

Page tests call `expectAccessible()`, which runs axe-core on the rendered page. Add this check
to the test of every new page and dialog.

Changes to the installer or the `framevory` command also need the end-to-end test. It builds
signed bundles, pushes the images to a local registry on `127.0.0.1:5000` and installs
Framevory in privileged Ubuntu and Debian containers that run their own Docker Engine:

```bash
tests/e2e/installer/run.sh                         # Ubuntu 24.04 and Debian 13
tests/e2e/installer/run.sh --system ubuntu:24.04 --keep
```

It takes about 25 minutes on an 8-core machine. The work files stay in `dist/e2e`.

## Releases

A version tag on `main` starts the release workflow (`.github/workflows/release.yml`). It runs
all checks and the installer test, builds the images, pushes them to `ghcr.io/framevory`, pins
every image by digest, signs the bundle and publishes a GitHub release with the bundle, the
source archive, the third-party sources and the public key. The bundle also holds the license,
the third-party license inventory and CycloneDX SBOMs (`scripts/generate-sbom.sh`).

To make a release:

1. Set the version in `packages/backend/src/framevory/__init__.py`, in the `pyproject.toml`
   files and in `apps/web/package.json`, then run `uv lock` and `npm install --package-lock-only`
   in `apps/web`. `scripts/check-version.sh VERSION` checks every file.
2. Move the `Unreleased` entries of `CHANGELOG.md` under `## [VERSION] - DATE`.
3. Merge the release into `main`, then tag it and push the tag:

   ```bash
   git tag -a v1.0.0 -m "Framevory 1.0.0"
   git push origin v1.0.0
   ```

A tag with a suffix, for example `v1.1.0-rc.1`, makes a pre-release. The workflow stops before it
publishes anything when the tag is not on `main`, a version field differs, or `CHANGELOG.md` has
no section for the version.

The signing key is the secret `RELEASE_SIGNING_KEY` of the `release` environment, which only
version tags can use. `scripts/release-bundle.sh` refuses a key that does not belong to
`deploy/release-key.pub`. The script also runs on a computer with Docker:

```bash
scripts/release-bundle.sh --version 1.0.0 --registry ghcr.io/framevory \
  --key /secure/release.pem --source-url https://github.com/framevory/framevory
```

`--new-key` creates a key. A new key also needs a new `deploy/release-key.pub` and a new
fingerprint in `SECURITY.md`, and installations refuse updates that it signs.

## Third-party notices

`third_party/manifest.toml` lists the native libraries inside the Python wheels, their licenses
and their source archives with SHA-256 sums, and the Caddy build of the web image. The images
ship the notices of `third_party/notices/`. When a wheel with native code, Caddy or Go changes,
update the manifest, then generate the notices again and check both images:

```bash
scripts/third-party.sh notices
scripts/third-party.sh check framevory/backend:dev framevory/web:dev
```

The continuous integration pipeline and the release run the same check. The release also
publishes the source archives of the manifest (`scripts/third-party.sh sources DIR`).

## Dependency updates and image scans

Dependabot opens weekly pull requests against `develop` for the GitHub Actions, the base images
in `deploy/docker`, the Caddy module, the Python packages and the web packages. It proposes a
version only when the version is 7 days old. A pull request that changes a component of
`third_party/manifest.toml`, for example Go, a Caddy module or a wheel with native code, fails
the third-party check until you update the manifest and the notices on its branch.

`scripts/check-dependencies.sh` fails on each known vulnerability in the Python and web packages.
Update the package. If no fixed release exists and the finding does not apply to Framevory, add its
ID with a reason to `accepted` in the script, and remove it when a fix ships.

`scripts/scan-images.sh` scans images for known vulnerabilities with Grype:

```bash
scripts/scan-images.sh --services framevory/backend:dev framevory/web:dev
```

It fails on a high or critical vulnerability that a newer package version fixes. Update the
package or the image. If a finding does not apply to Framevory, add an ignore rule with a
reason to `.grype.yaml`. The web image builds Caddy from source (`deploy/docker/caddy`), so a
new Go image or `go get MODULE@VERSION` followed by `go mod tidy` in that folder fixes a Go
finding without a new Caddy release. The first scan downloads the Grype database (about
270 MB) into the Docker volume `framevory-grype-db`.

## Code style

- Write clean code: clear names, short functions, no dead or commented-out code.
- Python is fully typed (`mypy --strict`). TypeScript runs in strict mode without `any`.
- Do not explain code with comments. Give every function and class a docstring: one line, or
  two to three lines for complex code. Use inline comments only for units or important facts.
- Keep commits small, with a one-line message in the imperative mood, for example
  `Add health endpoint`.

## Security and privacy

- Never commit secrets, real media or personal data. Tests use synthetic fixtures.
- Authorization is enforced on the server. Every change must keep organizations isolated.
- Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).
