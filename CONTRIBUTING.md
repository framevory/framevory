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

`scripts/release-bundle.sh` builds the images, pushes them, pins every image by digest and
signs the bundle with an Ed25519 key. The bundle also holds the license, the third-party
license inventory and CycloneDX SBOMs (`scripts/generate-sbom.sh`). The script also writes a
source archive of the release commit next to the bundle:

```bash
scripts/release-bundle.sh --version 1.0.0 --registry ghcr.io/framevory \
  --key /secure/release.pem
```

The script refuses a key that does not belong to `deploy/release-key.pub`. Only the maintainer
holds the private key. `--new-key` creates a key; a new key also needs a new
`deploy/release-key.pub` and a new fingerprint in `SECURITY.md`, and installations refuse
updates that it signs.

Before a release:

1. Start from a clean checkout of `main` that contains the release.
2. Run the checks: `scripts/check-backend.sh`, `scripts/check-web.sh`, `scripts/check-shell.sh`,
   `scripts/check-dependencies.sh` and `scripts/check-licenses.sh`.
3. Run the installer test: `bash tests/e2e/installer/run.sh`.
4. Set the version in `packages/backend/src/framevory/__init__.py`, in the `pyproject.toml`
   files and in `apps/web/package.json`.
5. Move the `Unreleased` entries of `CHANGELOG.md` under the new version and its date.
6. Tag the commit `vVERSION`, build the bundle, and publish the bundle, the source archive and
   the public key.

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
