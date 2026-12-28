# Changelog

This file lists the notable changes of each Framevory release. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0-beta.3] - 2026-12-28

### Added

- Instance admins update Framevory in the app. The sidebar shows **Upgrade** when a new
  version exists, and a page shows each step. If the new version does not start, the old
  version comes back with your data.
- **Settings > Updates** has an option for automatic updates, off by default. If
  an automatic update fails, the old version comes back, automatic updates stop until you
  update by hand, and Home shows a warning.
- Framevory asks GitHub one time each day for new versions. The request holds no data about
  the server. A switch or `updates.check: false` turns this off.
- `framevory update VERSION` downloads a release and installs it. `framevory update-button on`
  and `off` turn the button of the app on or off.

### Changed

- An update stops Framevory before it copies the database, so a return to the old version
  loses no changes.
- An update removes the images of the old version, and keeps the three newest database dumps.
- The **Assistant** button beside the search opens the assistant on all library pages. The panel
  keeps the conversation when you open a file or another page. Before, the assistant showed only
  beside search results.

### Fixed

- `framevory update` puts a test version before its final version, so `0.1.0-beta.3` can
  update to `0.1.0`.
- A backup and an update do not run at the same time.

### Upgrade notes

- Update 0.1.0-beta.2 to this version with the bundle and `framevory update`. Then run
  `sudo framevory update-button on` one time.

### Known limits

- The update button and automatic updates are tested with releases from a test server, not yet
  with a release on GitHub. The first real test is the update to the version after this one.
- Only Anthropic, Ollama and OpenRouter had a test with the real service, and only in part.
  The other AI providers, the Google Drive and Microsoft 365 connectors and OpenID Connect
  sign-in are not tested with the real services yet. See
  [provider tests](https://github.com/framevory/framevory/blob/develop/docs/provider-tests.md).
- An external bucket for uploads is tested only with RustFS, not with other S3 services.

## [0.1.0-beta.2] - 2026-12-27

### Added

- The AI model of the assistant compares each search with the descriptions of the files. The
  results show a percentage and a short reason, and files that do not fit do not show. This
  works in all languages and without an embedding model. Each new search sends a request to
  your AI provider.
- Instance admins select the search method on **Settings > AI providers**: embeddings and the
  AI comparison, only embeddings, or only the AI comparison. The page shows the pros and cons
  of each method. The AI model compares 30 files for one search by default, and an admin can
  select from 5 to 200. A warning shows when the AI model alone cannot compare a full library.
- Each collection has a color. The sidebar, the grid and the file page show it, so you see at
  once which collections a file is in. The card of a collection shows its three newest
  files.
- The **Library** page has filters for the type, the orientation, the collection and the date
  taken. It shows the number of files and sorts them by age, date taken or name.
- Select many files in the library, a search, the favorites, a collection or an event, and add
  them to a collection, mark them as favorites, share them, download them as one ZIP file or
  remove them from the list.
- The file page opens the previous and the next file of the list that you came from, with two
  arrows or the arrow keys.
- **Home** lists what needs your attention: a cloud folder that needs a new sign-in, a source that
  does not sync, possible events to review, and files that Framevory could not process.
- The **Uploads** page has a history of your own uploads, which stays after a page reload.
- The sidebar shows how many uploads are in progress or failed.
- **Ctrl+K** goes to the search field from every page.
- Instance admins enter, change and remove the Google and Microsoft apps on the **Sources**
  page, without a restart. The installer also asks for these apps.
- Organization admins select the storage of uploads on the **Sources** page: the internal S3
  storage or an external S3 bucket. Framevory tests the bucket, and can move the current
  uploads and add the photos that are already in the bucket.
- Instance admins change the AI providers on **Settings > AI providers**, without a restart:
  the keys, the model of each task, fallbacks, prices, the mode and the organization policy.
  The list of models comes from the provider. Framevory tests each model before it saves.
  `ai.editable: false` in the configuration file locks the page.
- New AI providers: xAI, Meta, Mistral, DeepSeek, OpenRouter, and **Other service** for every
  service with the OpenAI API.
- Organization admins select the model of their own AI provider from a list.
- The installer can set up a second AI provider for search by meaning, for example when the
  first one is Anthropic, which has no embedding model.
- The setup page of the installer tests the AI key, shows the models of the provider in a
  list and reads the vector size of an embedding model.

### Changed

- The web app has a new design with neutral colors, the Geist typeface and one style for
  every page, in a light and a dark theme. A color now always has a meaning, for example a
  state that needs attention or the strength of a match.
- The sidebar has only the pages of the library and the first collections. All settings are
  in one area: the organization, the server, and your account.
- The search field and the **Upload** button are at the top of each page. On a small screen,
  the most used pages are at the bottom.
- Search results have three groups: strong, possible and weak matches.
- Pages show less common actions in a menu. The first account needs one field less.
- The setup page of the installer has six steps and a review of all answers. It shows what is
  missing when the installation cannot start, and what search cannot do without an embedding
  model.
- The **Home** and **Library** pages do not show the list of uploads any more.
- The **Sources** page shows the storage of uploads and every kind of connected folder. Forms
  open in a dialog. The page adds an S3 bucket only as the storage of uploads. S3 sources that
  exist continue to work.
- One **Activity** page has the background jobs and the audit log, for each organization and for
  the server. It replaces the pages **Jobs** and **Audit log**. The audit log shows each action in
  words, with the name of the member.
- Search understands aspect ratios such as 9:16 and 16:9 as orientation filters.
- When nothing matches all the words of a search, the results are files that match some of the
  words, with the best matches first. Before, one unknown word made the result empty.
- The default of `max_output_tokens` is 4096. Models that think before they answer use a part
  of this limit.

### Fixed

- The sidebar keeps its scroll position when you open another page.
- The list of background jobs shows a name for each type of job.

### Known limits

- Only Anthropic, Ollama and OpenRouter had a test with the real service, and only in part.
  The other AI providers, the Google Drive and Microsoft 365 connectors and OpenID Connect
  sign-in are not tested with the real services yet. See
  [provider tests](https://github.com/framevory/framevory/blob/develop/docs/provider-tests.md).
- An external bucket for uploads is tested only with RustFS, not with other S3 services.

## [0.1.0-beta.1] - 2026-12-23

The first beta release contains these features.

### Added

- Organizations with admin, editor and viewer roles, groups, invitations, instance admins,
  OIDC sign-in, password reset and an audit log.
- Sources: resumable uploads with checksums, server folders, S3-compatible buckets, and
  Google Drive, OneDrive and SharePoint folders with their permissions. Originals stay in place.
- Media processing in a sandbox: JPEG, PNG, WebP, AVIF, HEIC, TIFF, SVG and camera RAW
  images; videos with scenes, keyframes, proxies and transcripts.
- AI gateway for OpenAI, Gemini, Anthropic, Ollama and vLLM, with a route per task, fallback,
  rate limits, cost records and organization overrides.
- Search that combines keywords and meaning, with filters, video moments and an assistant.
- Favorites, collections, events, duplicates, trash, and manual people tags that are off by
  default. Framevory does not recognize faces or identify people.
- Share links with expiry, passwords and download control.
- Home pages for members, organization admins and instance admins.
- An installer for Ubuntu and Debian, signed release bundles, updates that roll back,
  encrypted backups, restore and restore drills.
- Security checks on every API route, dependency audits, a third-party license inventory,
  SBOMs and a source archive with each release, and a source code link on every page.

### Known limits

- The OpenAI, Gemini, Anthropic and vLLM providers, the Google Drive and Microsoft 365
  connectors and OpenID Connect sign-in are not tested with the real services yet. See
  [provider tests](https://github.com/framevory/framevory/blob/develop/docs/provider-tests.md).
