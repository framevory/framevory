# Administration

Framevory does not send email. When a person needs a one-time link, an administrator gives
it to them through a channel that they trust. Each link works once and is shown once.

## First-run setup

After the first start, create a setup link:

```bash
docker compose exec api framevory-admin setup-token
```

Open the link within 24 hours. The setup page creates the first instance admin and the first
organization. After setup, the command fails.

## People and organizations

| Task | Where |
|---|---|
| Invite a person to an organization | **Members and groups** of the organization. Copy the invitation link and send it. |
| Create an account without an organization | **Instance > Users**. Copy the password link and send it. |
| Reset a password | **Instance > Users > Password link**, or the command below. |
| Disable an account or end all its sessions | **Instance > Users**. |
| Create an organization | **Instance > Organizations**. |

Instance admins manage accounts and organizations. They do not see the content of an
organization unless they are members of it.

If no instance admin can sign in, create a reset link on the server:

```bash
docker compose exec api framevory-admin user reset-password --email admin@example.com
```

## Audit log

Each organization has an audit log for organization admins. Instance admins also see an
instance audit log for sign-in, setup and account events. The audit log never stores
passwords, tokens or media.

## Sources and uploads

Each organization has an **Uploads** source. Editors and admins upload files on the
**Library** page. The browser sends a file in parts with a SHA-256 checksum for each part.
If the connection stops, select the same file again and the upload continues. A file appears
in the library only after the server checks its full checksum and its file type.

Organization admins manage other sources on the **Sources** page:

| Source | What Framevory does |
|---|---|
| Server folder | Reads a folder that the operator configured in `storage.local_roots`. |
| S3 bucket | Reads objects from an S3-compatible bucket with an access key that you give. |

Framevory never writes to or deletes from server folders and external buckets. **Sync**
reads the source again: new files are added, and files that no longer exist are marked
missing. **Test** checks that Framevory can read the source. A paused source is not read.

A source is available to all members, or only to the groups that you select. Admins always
see all sources. Framevory encrypts the keys of S3 buckets and never shows them again.

The **Sources** page also lists recent background jobs. Select **Retry** on a failed job to
run it again.

## Media indexing

After an upload or a sync, the worker indexes each new or changed image. The library then
shows a thumbnail. Select a file to see its preview, metadata and AI description. Editors
and admins can select **Index again** to make the thumbnail, preview, description and
embedding again. This uses AI quota.

If indexing fails, the file shows **Failed** with the reason. Framevory does not retry a
file that it cannot decode. It retries storage and network errors with increasing delays.

**Duplicates** lists pairs of files that are the same file or look almost the same.
Framevory never deletes a file because of a duplicate. Editors and admins select
**Not duplicates** to hide a pair. Images that are almost flat, for example one colour,
are only compared byte for byte.

After an upgrade, existing files are indexed when a source syncs. To index them at once,
run this command from a shell on the server:

```bash
docker compose exec api framevory-admin media reindex
```

| Option | Effect |
|---|---|
| `--org SLUG` | Only the organization with this address. |
| `--failed` | Also files whose indexing failed. |
| `--all` | All files again, also files that are ready. This uses AI quota. |

### Requirements

- PostgreSQL must have the `pgvector` extension. The Compose stack uses an image that
  includes it. On an external server, install `pgvector` before the upgrade. The migration
  runs `CREATE EXTENSION IF NOT EXISTS vector`, so the database owner must have the right
  to create it, or an administrator must create it first.
- The worker must be able to load a seccomp filter with `libseccomp`. The image includes the
  library. Docker and Podman allow the filter with their default security profiles. If the
  filter cannot load, indexing fails with `sandbox_unavailable` and Framevory does not
  decode the file without it.
- The decoder can use up to `media.sandbox.memory_mb` for each running job. The worker runs
  `FRAMEVORY_WORKER_CONCURRENCY` jobs at the same time, with a default of 2. Keep
  `FRAMEVORY_WORKER_MEMORY` larger than the decoder limit multiplied by the concurrency, or
  lower the limit or the concurrency.

## AI providers

Instance admins see the AI configuration on **Instance > AI providers**: the mode, the
provider and model of each task, the limits, the prices and the organization policy.
**Test** sends a small request to each endpoint of a task and shows the time or the error.
Change the providers in the configuration file and restart Framevory.

From a shell on the server, `framevory-admin ai check` tests all configured tasks. Add
`--task vision` to test one task. The command exits with code 1 when a test fails.

Organization admins see **AI providers** for their organization. When the instance policy
allows it, they can choose their own provider, model, approved address and API key for image
descriptions, the assistant and transcription. **Use the instance default** removes the
organization provider.

**AI usage** shows the requests, failures, tokens, audio minutes and estimated costs of the
organization for the last 7, 30 or 90 days. Requests that the rate limit refuses count as
failures. Estimated costs use the prices of the instance configuration; organization keys
have no price. The audit log records each provider test and each change of an organization
provider, without keys.

