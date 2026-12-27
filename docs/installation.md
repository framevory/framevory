# Installation

Framevory runs on one Linux server with Docker Compose. The installer checks the server,
asks for consent before it installs software, writes the configuration and starts the
services. No GPU and no cloud account are necessary.

## Requirements

| Item | Minimum | Recommended |
|---|---|---|
| Operating system | Ubuntu 22.04 or 24.04, Debian 12 or 13 (x86_64) | Ubuntu 24.04 |
| Memory | 4 GiB | 8 GiB or more |
| Processor | x86_64 | 4 cores or more |
| Free disk | 20 GiB | 100 GiB or more for uploaded media |
| Docker | Engine 24.0 and Compose 2.20 | The current Docker CE release |

The installer can install Docker CE from Docker's apt repository and the tools `curl`,
`openssl`, `tar` and `iproute2`. It shows the commands first and runs them only after you
agree. Other Linux distributions can work with `--allow-unsupported-os`, but they are not
tested.

Framevory contains media codecs such as H.264, HEVC and AAC. Patents can cover them in some
countries, and the open source licenses do not grant those patent rights. Before you install,
read [Media codec patents](third-party-licenses.md#media-codec-patents).

## Release bundle

Each release is a signed bundle, `framevory-VERSION.tar.gz`, on the
[releases page](https://github.com/framevory/framevory/releases). It contains:

| File | Purpose |
|---|---|
| `install.sh` | The installer. |
| `framevory` | The operations command: status, backups, restore, update, uninstall. |
| `compose.yaml` | The Compose file. |
| `release.env` | The image of each service, pinned by registry digest. |
| `release-key.pub` | The public key of the release signing key. |
| `SHA256SUMS`, `SHA256SUMS.sig` | Checksums of all files and their Ed25519 signature. |

The installer checks the signature and the checksums before it changes the server. It refuses
a bundle with a changed file, an extra file or a symbolic link. It keeps the public key of the
first installation; updates must be signed with the same key.

Before the first installation, compare the key of the bundle with the
[published release key](../SECURITY.md#release-signing-key):

```bash
openssl pkey -pubin -in framevory-1.0.0/release-key.pub -outform DER | sha256sum
```

The result must be the published fingerprint. The images of a release come from
`ghcr.io/framevory` and are pinned by digest in `release.env`.

## Install

Unpack the bundle and run the installer as root:

```bash
tar -xzf framevory-1.0.0.tar.gz
sudo framevory-1.0.0/install.sh
```

The installer runs these steps: preflight, dependencies, files, images, configuration,
folders, start, admin, timer and summary. When a step fails, fix the cause and run the same
command again. A second run keeps the data, the secrets and the settings that you do not
change.

### Modes

| Mode | Use |
|---|---|
| `--mode terminal` (default) | Answer the questions in the terminal. |
| `--mode web` | Answer the questions on a web page. |
| `--mode unattended --config answers.yaml` | Read all answers from a file. |

In web mode, the setup page listens on `127.0.0.1:8099`. Open an SSH tunnel from your
computer, for example `ssh -L 8099:127.0.0.1:8099 root@server`, and open the link that the
installer prints. The link contains a one-time token that expires after 30 minutes. After ten
wrong tokens the setup page stops. Use `--web-bind 0.0.0.0` only on a trusted network,
because the page uses plain HTTP.

The setup page has six steps:

| Step | What you enter |
|---|---|
| Address | The name and the public address, and, if necessary, other ports. |
| Storage | The storage of uploads: this server or an S3 bucket. |
| AI | The AI provider, its key and a model for each task. **Test the key** reads the list of models from the provider. |
| Folders and drives | Folders of this server, and the apps of Google Drive and Microsoft 365. This step is optional. |
| Backups | A folder, an S3 bucket or a restic server, and the schedule. You can also turn backups off. |
| Review | All answers. Framevory tests the bucket and the models here. |

**Install Framevory** works when no answer is missing. The text next to the button shows what
is missing, and the review has a button to correct each item. After the page saves the
answers, the installer continues in the terminal.

### Options

| Option | Meaning |
|---|---|
| `--dir PATH` | Installation folder. The default is `/opt/framevory`. |
| `--dry-run` | Run the checks and print the planned commands. Nothing changes. |
| `--yes` | Answer yes to questions that do not delete data. |
| `--install-dependencies` | Allow the installation of Docker and tools in unattended mode. |
| `--allow-unsupported-os` | Continue on an operating system that is not in the list. |
| `--web-bind ADDRESS`, `--web-port PORT` | Address of the web setup page. |
| `--version` | Print the version of the bundle. |

### Answers file

Unattended mode reads a YAML file. Only `public_url` is required:

```yaml
instance_name: Example Studio
public_url: https://media.example.com
network:
  http_bind: "80"
  https_bind: "443"
storage:
  type: bundled                 # or s3 with endpoint, bucket, access_key and secret_key
local_folders:
  - id: archive
    name: Photo archive
    host_path: /srv/archive     # mounted read-only at /media/archive
    organizations: [example-studio]
ai:
  provider: openai
  api_key: your-provider-key
  models:
    vision: select-a-vision-model
    embedding: select-an-embedding-model
    embedding_dimensions: 1024
  # search:                     # a second provider, only for search by meaning
  #   provider: gemini          # use it in place of models.embedding
  #   api_key: your-second-key
  #   model: select-an-embedding-model
  #   dimensions: 1024
connectors:                     # optional; you can add the apps later on the Sources page
  google_drive:
    client_id: your-google-client-id
    client_secret: your-google-client-secret
  microsoft:
    client_id: your-entra-client-id
    client_secret: your-entra-client-secret
    tenant: organizations
worker_concurrency: 2
backup:
  enabled: true
  schedule: "0 3 * * *"
  retention_days: 14
  repository: /srv/framevory-backups   # or s3:https://host/bucket/path with s3 keys
admin:
  email: admin@example.com
  name: Alex Admin
  organization: Example Studio
  password_file: /root/framevory-admin-password
```

Keep the answers file private: it can contain keys. Without `ai`, Framevory runs without AI
features. Some providers, for example Anthropic, have no embedding model. Then `ai.search` can
name a second provider for [search by meaning](administration.md#search-method). Without
`connectors`, the current apps of the cloud drives stay as they are. Without `admin`, the
installer prints a one-time setup link instead.

Before it writes the files, the installer tests the S3 bucket and each AI model with one
small request.

## Files on the server

| Path | Content |
|---|---|
| `/opt/framevory/framevory.yaml` | The configuration. See [Configuration](configuration.md). |
| `/opt/framevory/.env` | Compose settings: binds, site address, backup folder. |
| `/opt/framevory/compose.media.yaml` | Read-only mounts of server folders, and the secrets of the cloud drive apps and of a second AI provider. |
| `/opt/framevory/secrets/` | Generated passwords and keys. Only root can read them. |
| `/opt/framevory/release/` | The installed release bundle. |
| `/opt/framevory/compose.updates.yaml` | The mounts of the [update button](operations.md#update-button), when it is on. |
| `/opt/framevory/state/` | Installer progress, the last backup result, and the requests and rollbacks of updates. |
| `/usr/local/bin/framevory` | A link to the operations command. |

The installer generates the database, Redis, storage and instance secrets once. It never
prints a secret. Run the installer again to change settings; manual changes to
`framevory.yaml` outside the managed sections stay.

## First administrator

With `admin` in the answers, or in terminal mode, the installer creates the first
administrator and the first organization. The password is read from `password_file` or
asked twice in the terminal. It is not stored by the installer.

In other cases, the installer prints a one-time setup link that is valid for 24 hours. Run
`framevory setup-link` for a new link. After the setup, the link and the command stop
working.

## Next steps

- [Operations](operations.md): backups, restore, updates and uninstall.
- [Administration](administration.md): people, organizations, sources and search.
