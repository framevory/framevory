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
| `source_url` | address in the image | Address of the source code that this instance runs. The interface shows a link to it. Release images link to the release page of their version, which has the Framevory source and the third-party sources. If you change the code, publish your changes and put their address here. The AGPL requires this. |
| `telemetry` | `false` | Reserved. Framevory sends no usage data, and this value changes nothing. |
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

## `storage`

```yaml
storage:
  managed:
    endpoint: http://rustfs:9000
    bucket: framevory-media
    access_key_ref: storage_access_key
    secret_key_ref: storage_secret_key
  local_roots:
    - id: archive
      display_name: Photo archive
      path: /media/local
      organizations: [my-studio]
  max_upload_bytes: 53687091200
```

| Key | Default | Meaning |
|---|---|---|
| `managed.endpoint` | `http://rustfs:9000` | S3-compatible storage for uploads, previews and exports. The Compose stack includes RustFS. Organization admins can select [another bucket for uploads](administration.md#storage-of-uploads). |
| `managed.region` | `us-east-1` | Region of the managed bucket. |
| `managed.bucket` | `framevory-media` | Bucket for uploads. Framevory creates it if it does not exist. |
| `managed.path_style` | `true` | Use `<endpoint>/<bucket>` addresses. Set `false` for virtual-host addresses. |
| `managed.access_key_ref`, `managed.secret_key_ref` | `storage_access_key`, `storage_secret_key` | Secrets for the managed bucket. |
| `local_roots` | none | Server folders that organization admins can add as sources. Framevory only reads them. |
| `local_roots[].id` | required | Lowercase identifier. Sources refer to it, so do not change it. |
| `local_roots[].display_name` | required | Name that organization admins see. |
| `local_roots[].path` | required | Absolute path inside the containers. |
| `local_roots[].organizations` | none | Organization addresses that can use this folder. An organization that is not in the list cannot see the folder. |
| `allow_private_endpoints` | `false` | Allow external S3 buckets on private and loopback addresses, for uploads and for sources. Metadata and link-local addresses are always refused. |
| `max_upload_bytes` | 50 GiB | Largest file that a person can upload. |
| `upload_ttl_hours` | `24` | An unfinished upload expires after this time and its parts are deleted. |
| `deleted_retention_days` | `30` | Files of deleted uploads stay in storage for this time. Then Framevory removes them. |
| `sync_interval_minutes` | `60` | Framevory reads server folders, buckets and cloud folders again after this time. `0` turns scheduled sync off; **Sync now** still works. |
| `full_rescan_days` | `7` | A cloud folder is read completely after this time. Between full reads, Framevory reads only the changes. A full read also applies permission changes that the service does not report. |

### Server folders

Mount a folder read-only into the `api` and `worker` containers with
`compose.local-media.yaml`:

```bash
FRAMEVORY_LOCAL_MEDIA=/srv/photos docker compose \
  -f deploy/compose/compose.yaml -f deploy/compose/compose.local-media.yaml up -d
```

The folder is then at `/media/local`. Add a `local_roots` entry with that path. Framevory
does not follow symbolic links and refuses paths outside the folder.

## `connectors`

Organization admins can add folders of Google Drive, OneDrive and SharePoint as sources.
Each provider is available only when you register an OAuth app with the provider and
enter it. Framevory asks only for read access and never writes to or deletes from cloud
folders.

There are two ways to enter an app:

- On the **Sources** page, an instance admin enters the app when they connect the first
  folder, and changes it later with **App settings**. Framevory stores the client secret
  encrypted. A restart is not necessary.
- The installer asks for the apps and writes them here. You can also write them yourself.

An app from the **Sources** page replaces the app in this file. If an instance admin removes
it, the app in this file is used again.

```yaml
connectors:
  google_drive:
    client_id: 1234567890-abc.apps.googleusercontent.com
    client_secret_ref: google_drive_client_secret
  microsoft:
    client_id: 00000000-0000-0000-0000-000000000000
    client_secret_ref: microsoft_client_secret
    tenant: organizations
```

| Key | Default | Meaning |
|---|---|---|
| `google_drive.client_id` | required | Client ID of the Google OAuth client. |
| `google_drive.client_secret_ref` | required | Secret that holds the client secret. |
| `google_drive.authorize_url`, `token_url`, `revoke_url`, `api_url` | Google addresses | Change them only for a test provider. |
| `microsoft.client_id` | required | Application (client) ID of the Microsoft Entra app. |
| `microsoft.client_secret_ref` | required | Secret that holds the client secret. |
| `microsoft.tenant` | `organizations` | `organizations` accepts work and school accounts of all tenants. Use your tenant ID to accept only your own accounts. |
| `microsoft.authority_url`, `graph_url` | Microsoft addresses | Change them for a national cloud or a test provider. |
| `allow_insecure_http` | `false` | Allow `http` provider addresses and private download addresses. Use it only for development. |

In both apps, register this redirect URI, with your `instance.public_url`:

```text
https://photos.example.com/api/v1/connectors/oauth/callback
```

**Google.** In the Google Cloud console, enable the Google Drive API and create an OAuth
client of type **Web application**. Framevory asks for the
`https://www.googleapis.com/auth/drive.readonly` scope. Google classifies this scope as
restricted: an app for accounts outside your own Google Workspace organization needs
verification by Google.

**Microsoft.** In Microsoft Entra, register an app with a **Web** redirect URI and create a
client secret. Add these delegated Microsoft Graph permissions: `offline_access`,
`User.Read`, `User.ReadBasic.All`, `Files.Read.All` and `Sites.Read.All`. Your tenant
policy can require admin consent.

Framevory encrypts the refresh token of each cloud source with the instance secret key. The
provider gives this token to the admin who connects the folder, so the source reads only what
that account can read.

## `media`

Framevory indexes each image and video in the background. It makes a thumbnail and a
preview, reads the metadata and looks for duplicates. When the `vision` and `embedding` AI
tasks are configured, it also stores a description and a search embedding. Videos also get
scenes with keyframes, a playable preview video and, with the `transcription` task, timed
speech.

```yaml
media:
  thumbnail_size: 400
  preview_size: 1600
  store_location: false
  description_language: English
  sandbox:
    memory_mb: 1536
    cpu_seconds: 120
    timeout_seconds: 180
  video:
    max_duration_seconds: 14400
    max_keyframes: 24
    proxy: true
    proxy_short_side: 720
```

| Key | Default | Meaning |
|---|---|---|
| `thumbnail_size` | `400` | Longest side of a thumbnail in pixels, from 64 to 1024. |
| `preview_size` | `1600` | Longest side of a preview in pixels, from 256 to 4096. It must be larger than `thumbnail_size`. Framevory sends the preview to the `vision` provider. |
| `max_pixels` | `120000000` | Largest image, in pixels, that Framevory decodes. A larger image fails with `media_too_large`. |
| `max_file_bytes` | 2 GiB | Largest file that Framevory indexes. |
| `temp_dir` | system default | Folder for work files. The Compose worker keeps them on the `worker_scratch` volume. |
| `store_location` | `false` | Store the GPS position from the EXIF data. A position is personal data, so it is off by default. |
| `description_language` | `English` | Language of AI descriptions. |
| `duplicate_distance` | `6` | Largest difference, in bits of the 64-bit perceptual hash, between two similar images. `0` finds only images that look identical. The maximum is 16. |
| `sandbox.memory_mb` | `1536` | Memory limit of the decoder process. |
| `sandbox.cpu_seconds` | `120` | CPU time limit of the decoder process. |
| `sandbox.timeout_seconds` | `180` | Time limit of the decoder process. |

Framevory decodes JPEG, PNG, GIF (first frame), WebP, TIFF, BMP, AVIF, HEIC and HEIF,
the raw formats DNG, CR2, CR3, NEF, ARW, ORF, RW2, RAF, PEF and SRW, and SVG. A raw file uses
its embedded JPEG when it is large enough. Otherwise Framevory develops the raw data at half
size.

### Videos

Framevory reads MP4, MOV, M4V, 3GP, Matroska, WebM, AVI, MPEG, MPEG-TS and WMV files with the
FFmpeg libraries of PyAV, in the same sandbox as images. For each video it:

1. Reads the duration, size, rotation, codecs, capture time and, with `store_location`, the
   position.
2. Finds the scenes: a cut is a large change of colour between two sampled frames. Short
   scenes join the previous scene, and long scenes split into parts.
3. Saves a keyframe from the middle of each scene. The poster, which gives the thumbnail and
   the preview, comes from the longest of the first three scenes.
4. Cuts the sound into mono Opus chunks for transcription. A video without sound, or with
   sound below `video.silence_dbfs`, is not sent to the provider.
5. Encodes a preview video: H.264 and AAC in MP4, with the short side at most
   `video.proxy_short_side`. Browsers play the preview, never the original.

With the `vision` task, each keyframe gets a description, and the video description joins
them. With the `transcription` task, the speech becomes segments of at most 30 seconds.
Search finds scenes and speech by their words and by their meaning, and the results link to
the time in the video.

| Key | Default | Meaning |
|---|---|---|
| `video.max_duration_seconds` | `14400` | Longest video, from 10 seconds to 24 hours. A longer video fails with `video_too_long`. |
| `video.analysis_fps` | `4.0` | Frames per second that scene detection samples. |
| `video.scene_threshold` | `27.0` | Colour change that counts as a cut. Lower values find more scenes. |
| `video.min_scene_seconds` | `2.0` | Shortest scene. |
| `video.max_segment_seconds` | `60` | Longest scene before it splits into parts. |
| `video.max_keyframes` | `24` | Most keyframes, and so most `vision` requests, for one video. The maximum is 200. |
| `video.keyframe_size` | `768` | Longest side of a keyframe in pixels. |
| `video.proxy` | `true` | Make a preview video. Without it, a video shows its poster only. |
| `video.proxy_short_side` | `720` | Short side of the preview video in pixels. |
| `video.proxy_crf` | `28` | H.264 quality, from 15 (best) to 40 (smallest). |
| `video.proxy_audio_kbps` | `96` | AAC bit rate of the preview video. |
| `video.max_proxy_mb` | `4096` | Largest preview video. A larger one is not kept, and the video shows its poster. |
| `video.transcription_chunk_seconds` | `600` | Length of one sound chunk, and so of one `transcription` request. |
| `video.silence_dbfs` | `-50.0` | Sound with a lower peak level counts as silent. |
| `video.cpu_seconds_per_minute` | `60` | Extra CPU and wall time for each started minute of video, added to the `sandbox` limits of each step. |

The preview video and the keyframes use managed storage. The size of a preview video depends
on the content and on `video.proxy_crf`; `video.max_proxy_mb` limits it.
`media.max_file_bytes` also limits videos.

Each file is decoded in a separate process with the `sandbox` limits. This process opens
only the file and its two outputs. After that it cannot open other files, open network
connections or start programs. SVG files cannot load other files or addresses, and their
text uses no system fonts.

Capture times without a time zone are stored as they appear in the file. Framevory shows them
without a time zone change.

## `ai`

The AI gateway sends work to providers for four tasks: image descriptions (`vision`), search
embeddings (`embedding`), the assistant (`assistant`) and transcription (`transcription`).
A task without configuration is not available; other features continue to work.

There are two ways to set up the providers:

- Instance admins enter them on **Settings > AI providers**. Framevory stores the keys
  encrypted. A restart is not necessary. See [Administration](administration.md#ai-providers).
- The installer asks for the first provider and writes it here. You can also write the
  providers yourself. Then restart Framevory.

A provider, a task or a policy from the page replaces the one in this file. If an instance
admin removes it, the one in this file is used again. The `embedding` task and the limits come
only from this file. With `editable: false`, Framevory uses only this file and locks the page.

```yaml
ai:
  editable: true
  mode: external
  tasks:
    vision:
      provider: openai
      model: select-a-vision-model
      secret_ref: ai_default
      requests_per_minute: 300
      pricing: {currency: EUR, input_per_million_tokens: "2.5", output_per_million_tokens: "10"}
      fallback: {provider: gemini, model: select-a-vision-model, secret_ref: ai_fallback}
    embedding:
      provider: openai
      model: select-an-embedding-model
      secret_ref: ai_default
      profile: text-v1
      dimensions: 1024
  allow_org_overrides: false
```

### Modes

| Mode | Providers | Use |
|---|---|---|
| `external` | All except Ollama and vLLM | No GPU on the server. Media and text go to the hosted providers. |
| `local` | Ollama, vLLM | Inference stays on servers that you run. |
| `hybrid` | All | Hosted and self-hosted providers. |

Framevory refuses to start when a task, a fallback or an organization provider is outside the
mode. The gateway checks the mode again before each request.

### Providers

| Provider | Tasks in Framevory | Address |
|---|---|---|
| `openai` | vision, embedding, assistant, transcription | `https://api.openai.com/v1`, or `base_url` |
| `gemini` | vision, embedding, assistant | `https://generativelanguage.googleapis.com/v1beta`, or `base_url` |
| `anthropic` | vision, assistant | `https://api.anthropic.com/v1`, or `base_url` |
| `xai` | vision, assistant | `https://api.grok.com/v1`, or `base_url` |
| `meta` | vision, assistant | `https://api.meta.ai/v1`, or `base_url` |
| `mistral` | vision, assistant | `https://api.mistral.ai/v1`, or `base_url` |
| `deepseek` | vision, assistant | `https://api.deepseek.com`, or `base_url` |
| `openrouter` | vision, embedding, assistant | `https://openrouter.ai/api/v1`, or `base_url` |
| `ollama` | vision, embedding, assistant | `base_url` is required, for example `http://ollama:11434` |
| `vllm` | vision, embedding, assistant, transcription | `base_url` is required, for example `http://vllm:8000/v1` |
| `other` | vision, embedding, assistant, transcription | `base_url` is required, for example `https://ai.example.com/v1` |

The table shows what the Framevory adapter can send. The model that you select must also
support the task. `other` is for every service with the OpenAI API. Framevory sends it only
the parameters that most of these services accept. Use `vllm` when you run such a server
yourself: `local` mode permits it. Transcription needs segment timestamps: the server must
return `verbose_json` with `segments`. Ollama accepts JPEG and PNG images only.

Hosted providers need `secret_ref`. For `ollama`, `vllm` and `other`, `secret_ref` is
optional.

Ollama unloads a model when it needs the memory for another model. Then the next search waits
until the embedding model loads again, and a search that waits longer than
`search.query_timeout_seconds` uses only word matches. Give Ollama enough memory for the vision
and the embedding model, and do not set `OLLAMA_MAX_LOADED_MODELS` lower than `2`.

### Task settings

| Key | Default | Meaning |
|---|---|---|
| `provider`, `model` | required | The provider and the model name as the provider writes it. |
| `base_url` | provider address | Another address, for example a proxy or a regional endpoint. |
| `secret_ref` | none | Secret with the API key. |
| `timeout_seconds` | `60` | Time for one request. |
| `max_retries` | `2` | Retries after a timeout, an overload or a rate limit, with growing waits. |
| `requests_per_minute` | none | Limit for all Framevory processes together, kept in Redis. |
| `max_input_bytes` | 20 MiB | Larger inputs are refused before a request. |
| `max_output_tokens` | `4096` | Limit for the answer. Models that think before they answer use a part of it. |
| `pricing` | none | Your prices per million tokens. Framevory uses them only for cost estimates. |
| `fallback` | none | A second endpoint for timeouts and outages. It is not used when a provider refuses a request. |
| `profile`, `dimensions` | required for `embedding` | Name and size of the vector space. Framevory refuses vectors of another size. |

An embedding fallback must use the same model, because vectors of two models cannot be
compared. Framevory checks that image descriptions are JSON objects with the expected fields
and treats their text as data, never as instructions.

### Changing the embedding model

Vectors of two models are never compared. To move search to another model without a gap,
add the new model as `ai.embedding_next`, with the same keys as `ai.tasks.embedding` and
another `profile` name:

```yaml
ai:
  embedding_next:
    provider: openai
    model: select-the-new-embedding-model
    secret_ref: ai_default
    profile: text-v2
    dimensions: 1024
```

After a restart, Framevory makes vectors of new descriptions for both profiles. Search uses
only the active profile. See [Administration](administration.md#search-profiles) for the
commands that fill, measure and activate the new profile.

### Organization providers

| Key | Default | Meaning |
|---|---|---|
| `allow_org_overrides` | `false` | Let organization admins choose their own provider for vision, assistant and transcription. |
| `org_providers` | none | Providers that organizations can choose. They must be allowed by the mode. |
| `org_endpoints` | none | Addresses that organizations can use. `ollama`, `vllm` and `other` need one of them. |

Embeddings always use the instance model, so that all search vectors stay compatible.
Framevory encrypts organization API keys and never shows them again. An organization
provider replaces the instance default and has no fallback. If you remove a provider or an
address from the policy, requests of that organization fail with `provider_not_allowed`
until an organization admin changes the provider. Framevory never moves the data to the
instance default without the organization's choice.

### Development without keys

`scripts/fake-ai-provider.py` is a fake OpenAI-compatible server that runs no model. It
gives each image one of a few fixed descriptions, makes vectors from the words of a text,
rates searches by their words, and answers assistant questions with one search. Use it to develop and test without accounts:

```bash
FRAMEVORY_CONFIG_FILE=./framevory.fake-ai.yaml \
  bash scripts/dev-stack.sh -f deploy/compose/compose.fake-ai.yaml up -d --build --wait
```

The same stack starts `scripts/fake-cloud-provider.py`, a fake Google Drive with OAuth.
Connect a Google Drive folder with the folder link `fake-shoot`. The consent page
(`http://localhost:8089/auth`) accepts at once. To test a sync, change a file and select
**Sync now**:

```bash
curl -X POST http://localhost:8089/fake/files/beach -d '{"name": "sea.png"}'
curl -X POST http://localhost:8089/fake/files/forest -d '{"edit": true}'
curl -X POST http://localhost:8089/fake/files/studio -d '{"trashed": true}'
```

## `search`

Search combines word matches with embedding similarity. Without an `embedding` task, or when
the provider does not answer, search uses only word matches. When nothing matches all the
words or the meaning, search returns assets that match some of the words. Each method gives
an asset one rank: a video ranks by its best match in its description or in one of its
scenes, so a video gets no more weight than an image.

| Key | Default | Meaning |
|---|---|---|
| `method` | `combined` | What finds files by meaning: `combined` (embeddings and the comparison of the AI model), `embeddings` or `ai`. See [Search method](administration.md#search-method). |
| `min_similarity` | `0.3` | Lowest cosine similarity for a match by meaning. The correct value depends on the embedding model: with `nomic-embed-text`, unrelated assets also pass `0.3`. If unrelated assets show in the results, increase the value and test it with `framevory-admin search evaluate`. |
| `rrf_k` | `60` | Constant of reciprocal rank fusion. Larger values give lower ranks more weight. |
| `max_candidates` | `200` | Results that each method keeps before fusion. |
| `query_timeout_seconds` | `5` | Time that a search waits for the vector of its text. After it, the search uses only word matches. The provider call continues, so that a model that loads slowly becomes ready and the vector goes into the cache. |
| `query_cache_seconds` | `600` | Time that Redis keeps the vector of a search text and the comparison of the model. `0` turns the cache off. |
| `matching.max_candidates` | `30` | Files that the model of the `assistant` task compares for one search, from 5 to 200. If more files pass the filters, a first request asks the model for related words, and the nearest files are compared. A larger value finds more, but costs more and takes longer. |
| `matching.min_percent` | `40` | Lowest percentage that shows in the results. |
| `matching.timeout_seconds` | `60` | Time that a comparison can take. After it, the page keeps the usual results. |
| `assistant.max_tool_rounds` | `3` | Searches that the assistant can make for one question. |
| `assistant.max_results` | `12` | Results of each assistant search. |
| `assistant.history_messages` | `20` | Earlier messages that the assistant gets with a question. |
| `assistant.retention_days` | `30` | Days after the last question before Framevory deletes a conversation. |

What an instance admin selects on **Settings > AI providers** replaces `method` and
`matching.max_candidates`. `ai.editable: false` locks them.

Word matches use English word forms. The assistant and the comparison need the `assistant` AI
task. A comparison needs about 350 input tokens for each file, so a small and fast model keeps
the cost of a search low.

## `events`

The worker suggests events from capture times. Editors confirm or dismiss the suggestions.

| Key | Default | Meaning |
|---|---|---|
| `gap_hours` | `8` | Hours without photos or videos that end one event and start the next. From 1 to 168. |
| `min_assets` | `3` | Smallest number of photos and videos in a suggestion. From 2 to 1000. |

Framevory looks for events every 6 hours and when an editor selects **Find events**. Files
without a capture time are not in suggestions. In server folders and external buckets, a new
folder also starts a new event, and the folder name becomes the name of the suggestion.

## `sharing`

Organization admins turn sharing on or off and set the rules of links on **Policies**. These
keys protect all links of the instance.

| Key | Default | Meaning |
|---|---|---|
| `session_minutes` | `60` | Minutes that a browser keeps an opened link before the visitor opens it again. From 5 to 1440. A session never lasts longer than the link. |
| `failures_per_share` | `10` | Wrong passwords for one link in the window. After this, the link refuses passwords until the window ends. |
| `failures_per_ip` | `50` | Wrong passwords from one address in the window, for all links. |
| `window_minutes` | `15` | Length of the window for the two limits. |

Links use `instance.public_url`, for example `https://media.example.com/s#TOKEN`. The token
is in the fragment, so browsers do not send it to servers or in `Referer` headers. Framevory
keeps only a hash of the token and an Argon2 hash of the password.

## `updates`

| Key | Default | Meaning |
|---|---|---|
| `check` | `true` | Let instance admins turn the daily check for new versions on or off. `false` turns the check and automatic updates off and locks the switch. |
| `releases_url` | The GitHub releases of Framevory | Address of the list of releases, in the format of the GitHub API. Framevory only shows versions from this list. The server downloads a version from the address in its installed release. |

See [Updates](administration.md#updates).

## `backup`

The installer writes this section. The `framevory` command reads it to plan backups. See
[Operations](operations.md#backups).

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `false` | Run scheduled backups. Requires `destination_ref`. |
| `schedule` | `0 3 * * *` | Cron expression of the backup time: minute, hour, day of month, month, day of week. Ranges, lists and steps are allowed. |
| `retention_days` | `14` | Snapshots older than this are removed after each backup. From 1 to 3650. |
| `destination_ref` | none | Secret with the restic repository: `/repository` for the backup folder in `.env`, or an `s3:` or `rest:` address. |
| `password_ref` | `backup_password` | Secret with the repository password. |
| `s3_access_key_ref`, `s3_secret_key_ref` | none | Secrets with the S3 keys of an `s3:` repository. |

The host folder of a folder repository is `FRAMEVORY_BACKUP_DIR` in `.env`.
