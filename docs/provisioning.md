# Provisioning API

The provisioning API lets another system manage organizations on a Framevory instance. For
example, a signup or billing service can create an organization when a customer subscribes,
change its limits when the plan changes and suspend it when a payment fails.

A self-hosted instance does not need this API. It is off until you create a service token.

## Service tokens

A service token is a secret for a system, not for a person. It is not linked to a user and
it does not open the web app. Create one on the server:

```bash
docker compose exec api framevory-admin token create --name billing --scope provisioning
```

The command prints the token once. Framevory stores only its SHA-256 hash. Keep the token in
the secret store of the system that calls the API.

| Command | Result |
|---|---|
| `token create --name <name> --scope <scope>` | Creates a token. Repeat `--scope` for more scopes. |
| `token list` | Shows the name, scopes, creation time and last use of each active token. |
| `token revoke --name <name>` | Stops the token at once. The name becomes free again. |

| Scope | Gives access to |
|---|---|
| `provisioning` | The endpoints on this page. |
| `metrics` | The metrics endpoint. See [Metrics](operations.md#metrics). |

A token with the `provisioning` scope acts as an instance admin for these endpoints only. It
cannot read media, members or audit events. Each change records the token name in the
instance audit log.

Send the token in the `Authorization` header:

```bash
curl -X PUT https://media.example.com/api/v1/provisioning/organizations/acme \
  -H "Authorization: Bearer $FRAMEVORY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name": "Acme Pictures", "owner_email": "owner@acme.example"}'
```

These endpoints do not use cookies, so they do not need the `X-CSRF-Token` header.

## Endpoints

All paths start with `/api/v1/provisioning/organizations/{slug}`. The slug is the address of
the organization: 1 to 63 lowercase letters, digits and hyphens.

| Method and path | Result |
|---|---|
| `PUT {slug}` | Creates or updates the organization. |
| `GET {slug}` | Returns the organization, its member count, its limits and its use. |
| `GET {slug}/usage?since=YYYY-MM-DD&until=YYYY-MM-DD` | Returns the use per UTC day. |
| `POST {slug}/owner-invitation` | Creates a new admin invitation. |
| `POST {slug}/suspend` | Suspends the organization. |
| `POST {slug}/resume` | Ends the suspension. |
| `POST {slug}/exports` | Starts an export of the organization. |
| `GET {slug}/exports/{export_id}` | Returns the state of an export. |
| `DELETE {slug}?confirm={slug}` | Deletes a suspended organization and all its data. |

### Create or update

The body of `PUT {slug}`:

| Field | Required | Meaning |
|---|---|---|
| `name` | yes | The name that members see. |
| `owner_email` | yes | The address of the first admin. Framevory uses it only when it creates the organization. |
| `quotas` | no | The limits of the organization. Leave it out to keep the current limits. |

The `quotas` object replaces all limits. A field that is missing or `null` means no limit.
[Limits](administration.md#limits) explains what each limit counts.

| Field of `quotas` | Unit |
|---|---|
| `storage_bytes` | Bytes of stored originals. |
| `images_per_month` | Indexed images in a calendar month (UTC). |
| `video_minutes_per_month` | Minutes of indexed video in a calendar month (UTC). |
| `ai_cost_per_month` and `ai_currency` | Estimated AI cost in a calendar month, with a three-letter currency code. Give both or neither. |
| `warn_percent` | The percentage at which a meter shows a warning. The default is 80. |

The first call for a slug creates the organization and answers `201`. The response has an
`invitation_url` for the owner. Framevory does not send email: give the link to the owner,
for example in your welcome email. The link works once.

A later call with the same slug answers `200`. It updates the name and the limits, and
`invitation_url` is `null`. Thus you can repeat a call after a timeout: it does not create a
second organization or a second invitation. Two calls at the same time for the same slug
also make one organization.

If the owner loses the link, `POST {slug}/owner-invitation` with `{"email": "..."}` creates a
new one. The earlier pending invitations for that address stop working.

### Use for billing

`GET {slug}/usage` returns the use of each UTC day from `since` to `until`, both included,
for at most 366 days:

| Field | Content |
|---|---|
| `amounts` | One row for each day and kind. The kinds are `image_indexed`, `video_seconds_indexed`, `egress_bytes` (original files that Framevory sent) and `storage_bytes` (the stored bytes of the daily snapshot). |
| `ai_cost` | The estimated AI cost of each day and currency, from the prices in the instance configuration. Requests without a price do not count. |

A day without use has no row. The values of a day can still increase until the day ends.

## Suspension

`POST {slug}/suspend` stops these actions at once:

- New uploads and the completion of uploads in progress.
- Source syncs, new sources and scheduled syncs.
- Indexing. A file that waits for indexing fails with the code `organization_suspended`.
- AI requests. Search uses keywords only.
- New shared links and **Index again**.

Members can still sign in, view, search and download. Existing shared links still work.
Members see a notice on each page of the organization. Instance admins see **Suspended** in
**Settings > Organizations**.

`POST {slug}/resume` ends the suspension. Framevory then indexes again the files that failed
with `organization_suspended`. Both calls are safe to repeat.

## Export

`POST {slug}/exports` starts an export, also for a suspended organization. If an export of the
organization is waiting or running, the call returns that export. The answer is `202` with
the export:

| Field | Content |
|---|---|
| `id` | The export id. |
| `status` | `pending`, `running`, `ready`, `failed` or `expired`. |
| `size`, `file_count`, `asset_count` | The size of the ZIP file, the copied files and the listed files, when it is ready. |
| `error_code` | The reason when the status is `failed`. |
| `expires_at` | When Framevory deletes the ZIP file, 7 days after it is ready. |

The token cannot download the ZIP file. An organization admin downloads it on **Export** in
the web app. [Export an organization](administration.md#export-an-organization) describes
its content.

## Deletion

`DELETE {slug}?confirm={slug}` deletes an organization. The organization must be suspended,
and `confirm` must be the slug. Before you delete an organization, start an export and give
the owner time to download it.

The call answers `202` and sets `deleted_at`. At once, members cannot open the organization
and its shared links stop working. A background job then:

1. Stops the jobs of the organization. It waits until running jobs end.
2. Deletes all objects of the organization in the managed bucket: uploads, previews and
   exports.
3. Deletes all records of the organization: files, collections, events, people tags,
   shared links, members, invitations, settings, usage records and its audit log.

After the job, `GET {slug}` answers `404` and the slug is free again. The instance audit log
keeps the deletion request and the end of the purge, with the slug.

Framevory does not delete files in server folders, external S3 buckets or cloud folders. The
uploads of the organization in its own bucket also stay in that bucket. User accounts
stay; an instance admin can disable accounts that have no organization. Backups keep the
data until the backups expire.

While the deletion runs, `GET {slug}` and a repeated `DELETE` still work. Other calls for the
organization answer `409 organization_deleting`.

## Errors

The errors use the format of [API errors](api-errors.md). These codes are specific to this
API:

| Status | Code | Meaning |
|---|---|---|
| 401 | `not_authenticated` | The `Authorization` header is missing. |
| 401 | `invalid_token` | The token does not exist or was revoked. |
| 403 | `insufficient_scope` | The token does not have the `provisioning` scope. |
| 404 | `not_found` | No organization has this slug. |
| 422 | `validation_error` | The slug or a field of the body is not valid. |
| 409 | `organization_not_suspended` | Suspend the organization before you delete it. |
| 409 | `organization_deleting` | The organization is being deleted. |
| 422 | `invalid_range` | `until` is before `since`, or the range is longer than 366 days. |
| 422 | `confirmation_mismatch` | `confirm` is not the slug of the organization. |
