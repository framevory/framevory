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
