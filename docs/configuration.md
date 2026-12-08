# Configuration

Framevory reads one YAML file. The default path is `/etc/framevory/framevory.yaml`; set
`FRAMEVORY_CONFIG` to use another path. Unknown keys are rejected, so a typo stops the
service at startup with a clear message.

See [framevory.example.yaml](../deploy/config/framevory.example.yaml) for a complete example.

## Secrets

The configuration never contains secret values. Keys that end in `_ref` name a secret:

1. Framevory reads the file `/run/secrets/<ref>` (Docker secrets). Set `FRAMEVORY_SECRETS_DIR`
   to use another folder.
2. If the file does not exist, it reads the environment variable `FRAMEVORY_SECRET_<REF>`.

`scripts/generate-secrets.sh` creates the secrets for the Compose stack.

## `instance`

| Key | Default | Meaning |
|---|---|---|
| `name` | `Framevory` | Name shown in the interface. |
| `public_url` | required | Address that people use, for example `https://media.example.com`. Links and OIDC callbacks use it. |
| `telemetry` | `false` | Telemetry is off unless you turn it on. |
| `registration` | `invitation` | `invitation`: accounts are created only from invitations or by an instance admin. |

## `security`

| Key | Default | Meaning |
|---|---|---|
| `secret_key_ref` | `instance_secret_key` | Secret used to derive signing keys. |
| `session_idle_hours` | `168` | A session ends after this time without activity. |
| `session_absolute_hours` | `720` | A session ends after this time in all cases. Must be at least `session_idle_hours`. |
| `invitation_ttl_hours` | `168` | Lifetime of an invitation link. |
| `password_reset_ttl_minutes` | `60` | Lifetime of a password reset link. |
| `min_password_length` | `12` | Minimum password length. |
| `login_failures_per_account` | `10` | Failed sign-ins for one email address before a temporary block. |
| `login_failures_per_ip` | `50` | Failed sign-ins from one IP address before a temporary block. |
| `login_window_minutes` | `15` | Time window for the two limits above. |

## `auth.oidc`

Add OpenID Connect providers to let people sign in with an external account. Framevory uses
the authorization code flow with PKCE and identifies an external account by its issuer and
subject, never by its email address.

```yaml
auth:
  oidc:
    - id: corp
      display_name: Corp SSO
      issuer: https://login.example.com/realms/corp
      client_id: framevory
      client_secret_ref: oidc_corp_secret
      scopes: [openid, email, profile]
```

| Key | Default | Meaning |
|---|---|---|
| `id` | required | Lowercase identifier. It appears in URLs and must be unique. |
| `display_name` | required | Text on the sign-in button. |
| `issuer` | required | Issuer URL. Framevory reads `<issuer>/.well-known/openid-configuration` and checks that the issuer matches. |
| `client_id` | required | Client identifier registered at the provider. |
| `client_secret_ref` | none | Secret for confidential clients. Leave it out for public clients. |
| `scopes` | `[openid, email, profile]` | Must include `openid`. |
| `allow_insecure_http` | `false` | Allow an `http://` issuer. Use it only for local tests. |

Register this redirect URI at the provider:

```text
<public_url>/api/v1/auth/oidc/<id>/callback
```

An external account signs in only after a person links it. To link it, the person signs in
with a password and selects the provider on the **Account** page. An external account that is
not linked cannot sign in.
