# Provider tests

Framevory works with many external services, and the project does not have an account for each
of them. This page shows which services passed a test with the real service, and how you can
test the others.

To help, select a service that is not tested, follow the steps below and write your result in
the [open test issues](https://github.com/framevory/framevory/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22).
A failed test helps as much as a test that passes.

## Status

All services have automatic tests that use prepared answers or a fake server. These tests
cannot show how the real service behaves.

### AI providers

| Provider | Test with the real service |
|---|---|
| Ollama | Tested on 2026-12-19 with Ollama 0.40.24, `qwen3-vl:2b-instruct` and `nomic-embed-text`: descriptions, embeddings, search and the assistant. The test found search and assistant problems. They are fixed, but the fixes are not tested with a real model yet. |
| OpenRouter, with the `openai` provider and a `base_url` | Partly tested on 2026-12-19: `framevory-admin ai check` passed for embeddings and the assistant. Image descriptions are not tested, because the free models were not available. |
| OpenAI | **Not tested.** This includes transcription. |
| Gemini | **Not tested.** Test the assistant with a model of Gemini 3 or later: these models need their [thought signatures](https://ai.google.dev/gemini-api/docs/generate-content/thought-signatures) back after a search. Framevory sends them back, but only a fake server has checked it. |
| Anthropic | Partly tested on 2026-12-26 with `claude-sonnet-5-6`: `framevory-admin ai check`, image descriptions and the comparison of a search with the descriptions. The assistant with a question is not tested. |
| xAI, Meta, Mistral, DeepSeek | **Not tested.** |
| OpenRouter, with the `openrouter` provider | **Not tested.** |
| vLLM | **Not tested.** This includes transcription. |
| Other services with the OpenAI API | **Not tested.** |
| The list of models on **Settings > AI providers** | Tested on 2026-12-27 with Anthropic. **Not tested** with the other providers. |

### Cloud folders and sign-in

| Service | Test with the real service |
|---|---|
| Google Drive | **Not tested.** |
| OneDrive and SharePoint | **Not tested.** |
| Sign-in with OpenID Connect | **Not tested** with any provider. |

## Before you start

- Use test files only. AI providers receive the images, the audio and the text of the files.
- The providers can charge you for the requests. Set a low spending limit first.
- Use a new clone of the repository, so that the test does not change other data.
- You need Docker Engine with Compose v2 and Bash.

Git ignores the files `deploy/compose/*.local.yaml` and the folder `deploy/compose/secrets/`.

## Test an AI provider

1. Create `deploy/compose/framevory.local.yaml`. Set your provider and your models:

   ```yaml
   schema_version: 1
   instance:
     name: Framevory (provider test)
     public_url: http://localhost:8088
   ai:
     mode: external
     tasks:
       vision:
         provider: openai
         model: select-a-vision-model
         secret_ref: ai_default
         max_output_tokens: 4096
       embedding:
         provider: openai
         model: select-an-embedding-model
         secret_ref: ai_default
         profile: provider-test
         dimensions: 1024
       assistant:
         provider: openai
         model: select-a-chat-model
         secret_ref: ai_default
         max_output_tokens: 4096
       transcription:
         provider: openai
         model: select-a-transcription-model
         secret_ref: ai_default
   ```

   - Remove the tasks that the provider does not have. Gemini has no `transcription` task in
     Framevory. Anthropic has only `vision` and `assistant`.
   - For Gemini, set `dimensions` to the default size of the embedding model.
   - For vLLM, use `mode: local` and set `base_url` for each task.
   - Transcription needs a model that returns `verbose_json` with segments.

   [Configuration](configuration.md#ai) describes all settings.

2. Write your API key to the secret file:

   ```bash
   scripts/generate-secrets.sh deploy/compose/secrets
   read -rsp "API key: " key && printf '%s' "$key" > deploy/compose/secrets/ai_default; unset key
   ```

3. Start Framevory and test the connection:

   ```bash
   export FRAMEVORY_CONFIG_FILE=./framevory.local.yaml
   scripts/dev-stack.sh up --detach --build --wait
   scripts/dev-stack.sh exec api framevory-admin ai check
   ```

4. Create the setup link, open it and create the first admin:

   ```bash
   scripts/dev-stack.sh exec api framevory-admin setup-token
   ```

5. Do these checks in the browser:

   - [ ] Upload about five different images. Each image becomes ready, and its description is
         correct.
   - [ ] Upload an image that contains text. The visible text is correct.
   - [ ] Upload a short video with speech. The scenes have descriptions. With the
         `transcription` task, the transcript has correct times.
   - [ ] Search for something that an image shows, with words that are not in its description.
         The correct image comes first. This needs the `embedding` task.
   - [ ] Ask the assistant for one of the images, and then ask only for videos. The answers show
         the correct files.
   - [ ] **Test** on **Settings > AI providers** shows no error, and **Usage and limits** shows the
         requests.

## Test Google Drive, OneDrive or SharePoint

1. Register an OAuth app with the provider, as [Configuration](configuration.md#connectors)
   describes. Use this redirect URI:

   ```text
   http://localhost:8088/api/v1/connectors/oauth/callback
   ```

   For Microsoft 365, you need a work or school account.

   To test an app that an instance admin enters, start the normal development stack, skip steps
   2 to 4, and enter the client ID and the client secret in the dialog of **Connect**.

2. Create `deploy/compose/framevory.local.yaml`. For Microsoft 365, use the `microsoft` keys:

   ```yaml
   schema_version: 1
   instance:
     name: Framevory (provider test)
     public_url: http://localhost:8088
   connectors:
     google_drive:
       client_id: your-client-id
       client_secret_ref: provider_client_secret
   ```

3. Create `deploy/compose/compose.local.yaml`, so that the services can read the client secret:

   ```yaml
   services:
     api:
       secrets: [provider_client_secret]
     worker:
       secrets: [provider_client_secret]
     scheduler:
       secrets: [provider_client_secret]
   secrets:
     provider_client_secret:
       file: ./secrets/provider_client_secret
   ```

4. Write the client secret to its file and start Framevory:

   ```bash
   scripts/generate-secrets.sh deploy/compose/secrets
   read -rsp "Client secret: " key && printf '%s' "$key" > deploy/compose/secrets/provider_client_secret; unset key
   export FRAMEVORY_CONFIG_FILE=./framevory.local.yaml
   scripts/dev-stack.sh -f deploy/compose/compose.local.yaml up --detach --build --wait
   scripts/dev-stack.sh exec api framevory-admin setup-token
   ```

5. Create the first admin with the link. Then do these checks on the **Sources** page, with a
   folder that contains test images and a subfolder:

   - [ ] **Connect** next to the service opens a dialog, and its **Connect** button opens the
         sign-in page. After you accept, Framevory shows the source, and the first sync finds
         all files.
   - [ ] Rename a file, change a file, add a file and delete a file in the service. After
         **Sync now**, the library shows the four changes.
   - [ ] With **Upstream permissions**, a member sees only the files that are shared with the
         email address of the member.
   - [ ] Remove the access of Framevory in your account at the service. After the next
         sync, the source shows **Needs a new sign-in**, and **Connect again** repairs it.
   - [ ] For Google Drive, delete the source. Framevory is no longer in the list of connected
         apps of your Google account.
   - [ ] Test a shared drive (Google) or a SharePoint folder (Microsoft), if you have one.

## Test sign-in with OpenID Connect

Do steps 2 to 4 of the test for cloud folders, with this part in place of `connectors`:

```yaml
auth:
  oidc:
    - id: test
      display_name: Test provider
      issuer: https://login.example.com
      client_id: your-client-id
      client_secret_ref: provider_client_secret
```

Register this redirect URI at the provider:

```text
http://localhost:8088/api/v1/auth/oidc/test/callback
```

Then do these checks:

- [ ] Before you link the account, sign-in with the provider is refused.
- [ ] Sign in with your password and link the provider on the **Account** page.
- [ ] Sign out. Sign-in with the provider now works.

## Report your result

Write a comment in the issue of the service, with this information:

- The service, the models or the account type, and the date
- The Framevory commit (`git rev-parse HEAD`)
- For AI providers, the output of `framevory-admin ai check`
- The checks that passed and the checks that failed, with the error text

Do not publish API keys, client secrets, tokens, email addresses, folder links or private
files. Read logs before you copy them. If you find a security problem, do not write it in an
issue. Report it as [SECURITY.md](../SECURITY.md) describes.

After the test, revoke the API key or delete the OAuth app. This command removes the test
stack and **all its data**:

```bash
scripts/dev-stack.sh down --volumes
```
