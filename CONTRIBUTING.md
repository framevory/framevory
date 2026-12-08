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
scripts/check-web.sh       # eslint, prettier, vitest, build
```

The continuous integration pipeline runs the same scripts, a Compose smoke test and a secret scan.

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
