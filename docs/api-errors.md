# API errors

All API errors use [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) problem details with the
media type `application/problem+json`. Each response has a stable `code` and the
`request_id` that also appears in the `X-Request-ID` header and in the server logs.

```json
{
  "type": "about:blank",
  "title": "Unauthorized",
  "status": 401,
  "detail": "The email address or password is not correct",
  "code": "invalid_credentials",
  "request_id": "01a256a0-870b-7db3-a91b-699b9218de93"
}
```

Clients must use `code`, not `detail`, to make decisions. The text of `detail` can change.

Framevory returns `404 not_found` for a resource that exists but that you cannot see, so a
response does not show whether a resource exists in another organization.

## Codes

| Status | Code | Meaning |
|---|---|---|
| 400 | `bad_request` | The request cannot be read. |
| 401 | `not_authenticated` | Sign in first. |
| 401 | `invalid_credentials` | Wrong email address or password. |
| 401 | `invalid_token` | The setup link is not valid or has expired. |
| 401 | `oidc_failed` | The external sign-in did not complete. |
| 401 | `oidc_unmapped` | The external account is not linked to an active user. |
| 403 | `forbidden` | You do not have the necessary role. |
| 403 | `csrf_failed` | The `X-CSRF-Token` header is missing or wrong. |
| 403 | `invitation_email_mismatch` | The invitation is for another email address. |
| 404 | `not_found` | The resource does not exist or you cannot see it. |
| 409 | `conflict` | The request conflicts with the current state. |
| 409 | `email_taken` | An account with this email address exists. |
| 409 | `slug_taken` | The organization address is in use. |
| 409 | `group_name_taken` | A group with this name exists. |
| 409 | `already_member` | The person is already a member. |
| 409 | `account_exists` | Sign in to accept this invitation. |
| 409 | `last_admin` | The organization or the instance needs at least one admin. |
| 409 | `self_lockout` | You cannot disable or demote your own account. |
| 409 | `last_sign_in_method` | Set a password before you remove the last external account. |
| 409 | `identity_in_use` | The external account is linked to another user. |
| 409 | `setup_complete` | First-run setup is already done. |
| 422 | `validation_error` | A field is missing or has the wrong type. `errors` lists the fields. |
| 422 | `invalid_input` | A value is not accepted. |
| 422 | `invalid_email` | The email address is not valid. |
| 422 | `invalid_slug` | Use lowercase letters, digits and hyphens. |
| 422 | `password_too_short` | The password is shorter than the configured minimum. |
| 422 | `password_too_long` | The password is too long. |
| 422 | `invalid_invitation` | The invitation is not valid, was used or has expired. |
| 422 | `invalid_token` | The password reset link is not valid or has expired. |
| 422 | `account_required` | Give a display name and a password to create an account. |
| 429 | `rate_limited` | Too many attempts. Wait for the time in the `Retry-After` header. |
| 500 | `internal_error` | An unexpected error occurred. Give the `request_id` to the administrator. |
