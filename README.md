# Framevory

Your company's visual memory. Framevory indexes your organization's images and videos once and
lets authorized people find them with natural language, without moving the originals.

> **Status:** early development. Not ready for production use.

## Goals

Framevory is being built to:

- Index images (including RAW and SVG) and videos from local folders, S3-compatible storage,
  Google Drive, OneDrive and SharePoint. Originals stay where they are.
- Describe media with the AI provider you choose: Anthropic, OpenAI, Gemini, xAI, Meta,
  Mistral, DeepSeek, OpenRouter, Ollama, vLLM or another service with the OpenAI API.
  No GPU is required when you use an external provider.
- Find assets with natural-language search that combines keyword and semantic retrieval, and
  return video timestamps.
- Keep every organization isolated and respect source and collection permissions.
- Run fully self-hosted with Docker Compose. No vendor cloud account and no telemetry.

Framevory does not perform facial recognition or automated identification of people.

## Install

Download a release bundle and run its installer as root on Ubuntu 22.04 or 24.04, or Debian
12 or 13:

```bash
tar -xzf framevory-VERSION.tar.gz
sudo framevory-VERSION/install.sh
```

See [Installation](docs/installation.md) and [Operations](docs/operations.md).

## Help wanted: provider tests

Some integrations have only automatic tests with prepared answers or fake servers. Nobody has
tested them with the real service yet:

- **AI providers:** every provider except Ollama
- **Cloud folders:** Google Drive, OneDrive and SharePoint
- **Sign-in:** OpenID Connect

If you have an account with one of these services, please test it.
[Provider tests](docs/provider-tests.md) shows the status, the steps and how to report your
result.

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

- [Installation](docs/installation.md)
- [Operations](docs/operations.md)
- [Configuration](docs/configuration.md)
- [Provider tests](docs/provider-tests.md)
- [Administration](docs/administration.md)
- [Provisioning API](docs/provisioning.md)
- [API errors](docs/api-errors.md)
- [Security](docs/security.md)
- [Benchmarks](docs/benchmarks.md)

## License

Framevory is free software under the [GNU Affero General Public License v3.0](LICENSE). The licenses of the packages that it uses are in
[third-party licenses](docs/third-party-licenses.md).

Every page shows the Framevory version and the license. If you run changed code for other people, publish your changes
and set `instance.source_url` in the [configuration](docs/configuration.md). Every page then links to your source code.
