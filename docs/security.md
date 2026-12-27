# Security

To report a vulnerability, see [SECURITY.md](../SECURITY.md).

## Controls

| Area | What Framevory does |
|---|---|
| Organizations | PostgreSQL row-level security separates the data of each organization. The API also checks membership and role on the server for every request. A member of one organization gets `404` for the data of another one. |
| Sessions | The session cookie is `HttpOnly` and `SameSite=Lax`, and `Secure` with an HTTPS public address. Each change needs the CSRF header. Sessions end after an idle time and after an absolute time. |
| Passwords | Argon2id hashes. Failed logins and wrong share passwords are limited per account, per address and per link. |
| Uploads | Framevory checks the size and the checksum of each part, and reads the file type from the content. Decoders run in a child process without network access, with CPU, memory and time limits. SVG files cannot load other files. |
| Outbound requests | Framevory refuses metadata, link-local and reserved addresses. It refuses private addresses unless the instance admin allows them. For external S3 buckets, it checks the address again when it connects. |
| Secrets | Keys and refresh tokens of sources, upload buckets and AI providers are encrypted with AES-256-GCM. The key comes from the instance secret, and each value is bound to its owner, so it cannot move to another organization. The API never returns them. Logs do not contain passwords, keys or tokens, and the access log drops the values of query parameters. |
| Cloud folders | Read-only scopes, PKCE and a single-use state that belongs to the admin who started the connection. Framevory only reads files. It refuses access to a file when it cannot match the upstream permissions to a member. |
| AI assistant | The assistant can only search, with the access of the member who asks. Framevory checks each cited asset. Text from the library counts as untrusted data. |
| Web | Content Security Policy without inline scripts, `X-Frame-Options: DENY`, `nosniff`, and HSTS on HTTPS. Share links carry their token after `#`, so servers do not receive it in the address. |
| Telemetry | None. Framevory sends no usage data. |

## Operator checklist

- Use an HTTPS public address (`instance.public_url`). The cookies are `Secure` only then.
- Open only ports 80 and 443 to the internet. The other services use internal networks.
- Keep a copy of `secrets/backup_password` outside the server, and run `framevory backup drill`
  regularly.
- Install updates when they come out. Each release image contains the security updates of its
  base distribution at build time.
- Keep `storage.allow_private_endpoints` off unless your S3 storage is on a private network.
- Allow only the AI endpoints that you trust as approved addresses on **Instance > AI providers**
  or in `ai.org_endpoints`.
- Give the Google and Microsoft apps only the scopes in [configuration](configuration.md#connectors).
- Container logs rotate at 3 files of 10 MB for each service. Keep them for a short time:
  they contain IP addresses.

## Checks in the project

| Command | What it checks |
|---|---|
| `scripts/check-backend.sh` | Unit and integration tests. They include sweeps of all API routes: no route works without a session, a non-member gets `404` on every route of another organization, ids of another organization resolve nowhere, every change needs the CSRF header, and admin routes refuse other users. Another test runs flows with secrets and checks the logs. |
| `scripts/check-dependencies.sh` | Known vulnerabilities in the locked Python and web packages (`pip-audit` and `npm audit`). CI runs it on each change and every week. |
| `scripts/scan-images.sh` | Known vulnerabilities in the Framevory images and the PostgreSQL, Redis, RustFS and restic images (Grype). It fails on a high or critical vulnerability that a newer package version fixes. CI runs it on each change and every week: findings in the Framevory images stop the change, findings in the other images show in the report until their projects publish a fixed image. `.grype.yaml` lists the accepted findings, each with a reason. |
| `scripts/check-web.sh` | Lint, types, tests and build of the web application. |
| CI `secrets-scan` | Gitleaks on the full history. |
