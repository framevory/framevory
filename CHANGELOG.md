# Changelog

This file lists the notable changes of each Framevory release. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Changed

- Search understands aspect ratios such as 9:16 and 16:9 as orientation filters.
- When nothing matches all the words of a search, the results are files that match some of the
  words, with the best matches first. Before, one unknown word made the result empty.

### Fixed

- The sidebar keeps its scroll position when you open another page.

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
