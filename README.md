# Framevory

Your company's visual memory. Framevory indexes your organization's images and videos once and
lets authorized people find them with natural language, without moving the originals.

> **Status:** early development. Not ready for production use.

## Goals

Framevory is being built to:

- Index images (including RAW and SVG) and videos from local folders, S3-compatible storage,
  Google Drive, OneDrive and SharePoint. Originals stay where they are.
- Describe media with the AI provider you choose: OpenAI, Gemini, Anthropic, Ollama or vLLM.
  No GPU is required when you use an external provider.
- Find assets with natural-language search that combines keyword and semantic retrieval, and
  return video timestamps.
- Keep every organization isolated and respect source and collection permissions.
- Run fully self-hosted with Docker Compose. No vendor cloud account, no mandatory telemetry.

Framevory does not perform facial recognition or automated identification of people.

## Development quick start

Requirements: Docker Engine with Compose v2 and Bash.

```bash
scripts/dev-stack.sh up --detach --build --wait
scripts/smoke-test.sh http://127.0.0.1:8088
```

Open <http://127.0.0.1:8088>. Stop the stack with `scripts/dev-stack.sh down`.

Run the checks before you open a pull request:

```bash
scripts/check-backend.sh
scripts/check-web.sh
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow and code style.

## Documentation

- [Configuration](docs/configuration.md)
- [Administration](docs/administration.md)
- [API errors](docs/api-errors.md)

## License

Framevory is free software under the [GNU Affero General Public License v3.0](LICENSE).
