# Security policy

## Supported versions

Framevory has no stable release yet. Security fixes go to the `develop` branch until the first
release.

## Reporting a vulnerability

Do not open a public issue for a security problem.

Report it privately with GitHub's private vulnerability reporting: open the repository's
**Security** tab and select **Report a vulnerability**.

Include:

- the affected version or commit,
- the steps to reproduce,
- the impact you expect, for example data exposure across organizations.

Do not include real personal data or production media in the report.

## Release signing key

Each release bundle is signed with this Ed25519 key. The same file is in the repository as
`deploy/release-key.pub`.

```text
-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAJy72uQXGQ7w+j6KOwsY/9cf435y5cNncM8x3QYwzNnA=
-----END PUBLIC KEY-----
```

SHA-256 fingerprint of the key:

```text
39ad337bf3122da307768a755a3cd6340be531c7381040251db47a0287b58210
```

The release images are in the GitHub container registry under `ghcr.io/framevory`.
