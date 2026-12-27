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
| 401 | `invalid_token` | The setup link is not valid or has expired, or the service token does not exist or was revoked. |
| 401 | `oidc_failed` | The external sign-in did not complete. |
| 401 | `oidc_unmapped` | The external account is not linked to an active user. |
| 401 | `share_password_required` | The link has a password. Send it with the token. |
| 401 | `share_password_invalid` | The password of the link is not correct. |
| 401 | `share_session_required` | The browser has no open link. Open the link again. |
| 403 | `forbidden` | You do not have the necessary role. |
| 403 | `sign_in_again` | The account has no password. Sign in again and repeat the action within 10 minutes. |
| 403 | `csrf_failed` | The `X-CSRF-Token` header is missing or wrong. |
| 403 | `invitation_email_mismatch` | The invitation is for another email address. |
| 403 | `provider_not_allowed` | The instance policy does not allow this AI provider for the task. |
| 403 | `endpoint_not_approved` | The address is not in `ai.org_endpoints`. |
| 403 | `sharing_disabled` | Sharing is off in the organization policies. |
| 403 | `downloads_disabled` | The organization does not let viewers download original files. |
| 403 | `share_no_download` | The link does not allow downloads. |
| 403 | `people_tags_disabled` | People tags are off in the organization policies. |
| 403 | `organization_suspended` | The organization is suspended. You cannot add, sync, share or index media. |
| 403 | `insufficient_scope` | The service token does not have the scope of the endpoint. |
| 404 | `not_found` | The resource does not exist or you cannot see it. |
| 404 | `local_root_not_found` | The server folder does not exist or the organization cannot use it. |
| 404 | `derivative_not_ready` | The thumbnail, preview or preview video does not exist yet. |
| 404 | `keyframe_not_found` | The scene has no keyframe. |
| 404 | `share_unavailable` | The link does not exist, has expired, was revoked or its creator lost access. |
| 409 | `conflict` | The request conflicts with the current state. |
| 409 | `update_button_off` | The server has no update service. |
| 409 | `update_running` | An update is requested or runs. |
| 409 | `update_version_changed` | The newest version is not the version of the request. |
| 409 | `check_locked` | The configuration file turns the check for new versions off. |
| 409 | `check_needed` | Automatic updates need the check for new versions. |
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
| 409 | `source_name_taken` | A source with this name exists. |
| 409 | `managed_source` | You cannot change or delete the uploads source. |
| 409 | `not_syncable` | The uploads source does not need a sync. |
| 409 | `source_paused` | Resume the source first. |
| 409 | `not_cloud_source` | Only Google Drive, OneDrive and SharePoint sources can be connected again. |
| 409 | `read_only_source` | Framevory does not delete files in server folders or external buckets. |
| 409 | `idempotency_conflict` | The idempotency key belongs to an upload with other values. |
| 409 | `upload_closed` | The upload does not accept parts any more. |
| 409 | `upload_expired` | The upload expired. Start a new one. |
| 409 | `parts_missing` | Send all parts before you complete the upload. |
| 409 | `job_not_failed` | Only failed jobs can be retried. |
| 409 | `job_not_active` | Only waiting or running jobs can be cancelled. |
| 409 | `ai_not_configured` | No AI provider is configured for the task, or its secret is missing. |
| 409 | `ai_settings_locked` | `ai.editable: false` in the configuration file locks the AI settings. |
| 409 | `ai_connection_exists` | The hosted provider is already connected. Change that connection. |
| 409 | `ai_connection_in_file` | The connection is in the configuration file. Remove it there. |
| 409 | `ai_connection_in_use` | A task uses the connection. Change the task first. |
| 409 | `search_model_missing` | The search method needs an embedding model or an assistant model that is not configured. |
| 409 | `ai_mode_in_use` | A task uses a provider that the mode does not allow. Change the task first. |
| 409 | `edit_conflict` | Someone changed the item after you read it. Read it again and use the new `revision`. |
| 409 | `collection_name_taken` | A collection with this name exists. |
| 409 | `directory_ref_taken` | Another person has this directory reference. |
| 409 | `event_not_suggested` | Only suggested events can be confirmed or dismissed. |
| 409 | `event_not_confirmed` | Confirm the event before you add or remove files. |
| 409 | `token_name_taken` | An active service token has this name. |
| 409 | `export_not_ready` | The export is not ready, failed or expired. |
| 409 | `organization_not_suspended` | Suspend the organization before you delete it. |
| 409 | `organization_deleting` | The organization is being deleted. |
| 422 | `validation_error` | A field is missing or has the wrong type. `errors` lists the fields. |
| 422 | `invalid_input` | A value is not accepted. |
| 422 | `unknown_time_zone` | The time zone is not in the IANA list of the server. |
| 422 | `invalid_email` | The email address is not valid. |
| 422 | `invalid_slug` | Use lowercase letters, digits and hyphens. |
| 422 | `password_too_short` | The password is shorter than the configured minimum. |
| 422 | `password_too_long` | The password is too long. |
| 422 | `invalid_invitation` | The invitation is not valid, was used or has expired. |
| 422 | `invalid_token` | The password reset link is not valid or has expired. |
| 422 | `account_required` | Give a display name and a password to create an account. |
| 422 | `path_escape` | The path is outside the server folder. |
| 422 | `folder_not_found` | The folder does not exist, the link is not a folder link, or the connected account cannot read the folder. |
| 422 | `connector_not_configured` | The instance has no OAuth app for this provider. See `connectors`. |
| 422 | `client_secret_required` | Give the client secret of a new app or of a changed client ID. |
| 422 | `connector_app_refused` | The provider refused the client ID or the client secret of the app. |
| 422 | `connector_app_unreadable` | The stored client secret cannot be decrypted. Enter it again. |
| 422 | `connect_failed` | The provider did not grant access, or the authorization expired or belongs to another user. Start again. |
| 422 | `credentials_revoked` | The provider no longer accepts the access of the source. Select **Connect again**. |
| 422 | `provider_refused` | The cloud provider refused a request. |
| 422 | `endpoint_not_allowed` | Framevory does not connect to this address. See `storage.allow_private_endpoints`. |
| 422 | `missing_credentials` | Give an access key and a secret key. |
| 422 | `bucket_keys_required` | Give the keys of the bucket. Framevory has no stored keys for it. |
| 422 | `upload_storage_refused` | Framevory cannot list, write, read and delete files in the bucket. |
| 409 | `asset_missing` | The file is missing from its source. |
| 422 | `credentials_unreadable` | The stored credentials cannot be decrypted. Enter them again. |
| 422 | `not_supported` | The source does not support this action. |
| 422 | `empty_file` | The file is empty. |
| 422 | `file_too_large` | The file is larger than `storage.max_upload_bytes`. |
| 422 | `unsupported_media_type` | The file is not a supported image or video. |
| 422 | `invalid_file_name` | The file name is not valid. |
| 422 | `invalid_part` | The part number is out of range. |
| 422 | `part_size_mismatch` | The part does not have the expected size. |
| 422 | `digest_required` | Send the SHA-256 of the part in a `Content-Digest` header. |
| 422 | `checksum_mismatch` | The data does not match its SHA-256. |
| 422 | `endpoint_required` | The AI provider needs an address. |
| 422 | `endpoint_fixed` | The address of a hosted AI provider cannot change. Use the provider `other`. |
| 422 | `api_key_required` | The AI provider needs an API key. |
| 422 | `api_key_invalid` | The API key has spaces or other characters that a key cannot have. |
| 422 | `ai_model_refused` | A model did not pass the test, so the task did not change. The detail has the reason. |
| 422 | `ai_task_fixed` | Only the configuration file sets the embedding model. |
| 422 | `ai_capability_unsupported` | The AI provider cannot do this task. |
| 422 | `ai_input_unsupported` | The AI provider does not accept this input, for example an image format. |
| 422 | `ai_input_too_large` | The input is larger than `max_input_bytes` of the task. |
| 422 | `invalid_cursor` | The cursor belongs to another search, or the member cannot see its file any more. Start again with the first page. |
| 422 | `unknown_group` | A group does not exist in the organization. |
| 422 | `groups_need_restriction` | Only a restricted collection has groups. |
| 422 | `share_too_long` | The link lasts longer than the organization policy allows. |
| 422 | `password_required` | The organization policy requires a password for links. |
| 422 | `invalid_range` | The date range is not valid or is longer than 366 days. |
| 422 | `confirmation_mismatch` | The confirmation is not the slug of the organization. |
| 413 | `payload_too_large` | The request body is too large. |
| 416 | `range_not_satisfiable` | The `Range` header is outside the file. |
| 429 | `rate_limited` | Too many attempts. Wait for the time in the `Retry-After` header. |
| 429 | `quota_exceeded` | The organization reached its storage limit. An instance admin can raise it. |
| 429 | `ai_quota_exceeded` | The organization used its AI cost limit for this month. |
| 500 | `internal_error` | An unexpected error occurred. Give the `request_id` to the administrator. |
| 502 | `bad_gateway` | A service that Framevory uses returned an error. |
| 502 | `ai_request_rejected` | The AI provider refused the request. |
| 502 | `ai_auth_failed` | The AI provider refused the key or the model. |
| 502 | `ai_invalid_output` | The AI provider answered with data that Framevory cannot use. |
| 502 | `ai_refused` | The AI provider refused to answer, for example for safety reasons. |
| 503 | `storage_unavailable` | The storage cannot be reached. |
| 503 | `service_unavailable` | A service that Framevory needs is not available. |
| 503 | `ai_unavailable` | The AI provider cannot be reached or is overloaded. |
| 503 | `ai_timeout` | The AI provider did not answer in time. |
| 503 | `ai_rate_limited` | The provider or `requests_per_minute` limits the requests. Wait for the time in `Retry-After`. |

## Indexing failures

These codes appear in the `error_code` field of an asset with the status `failed`. They are
not HTTP errors.

| Code | Meaning |
|---|---|
| `media_corrupt` | The file is damaged or is not a valid image or video. |
| `media_too_large` | The file or the image is larger than `media.max_file_bytes` or `media.max_pixels`. |
| `unsupported_media_type` | Framevory cannot decode this file type. |
| `decoder_limit` | The decoder reached its memory, CPU or file size limit. |
| `decoder_timeout` | The decoder did not finish within `media.sandbox.timeout_seconds`. |
| `decoder_failed` | The decoder stopped for another reason. |
| `sandbox_unavailable` | The worker cannot load the seccomp filter, so it does not decode the file. |
| `video_too_long` | The video is longer than `media.video.max_duration_seconds`. |
| `unsupported_codec` | The video has no video stream that FFmpeg can decode. |
| `cancelled` | An admin cancelled the index job. |
| `quota_exceeded` | The organization reached its monthly image or video limit. Raise the limit and select **Index again**. |
| `organization_suspended` | The organization was suspended. Framevory indexes the file again when the organization is resumed. |
| `index_failed` | Indexing failed after all retries. The worker logs have the reason. |

A video whose preview video fails stays `ready`: the asset shows its poster and the
`proxy_error` field of `video` has the code. A failed transcription sets `transcript_status`
to `failed`.

A failed description or embedding does not change the status of the asset. The job list
shows these errors, for example `ai_invalid_output` or `embedding_profile_mismatch`. The
second code means that the embedding model or `dimensions` changed but the `profile` name did
not. Give the new model a new profile name, as
[Changing the embedding model](configuration.md#changing-the-embedding-model) explains.
