# Administration

Framevory does not send email. When a person needs a one-time link, an administrator gives
it to them through a channel that they trust. Each link works once and is shown once.

## First-run setup

The installer creates the first instance admin and the first organization, or prints a
setup link. To create a new link on an installed server:

```bash
framevory setup-link
```

In a development stack, use `docker compose exec api framevory-admin setup-token`. Open the
link within 24 hours. The setup page creates the first instance admin and the first
organization. After setup, the link and the command stop working.

To create the first admin from a shell instead:

```bash
docker compose exec api framevory-admin setup admin --email admin@example.com   --name "Alex Admin" --organization "Example Studio"
```

The command asks for the password twice. With `--password-stdin` it reads the password from
standard input.

## Where to find the settings

Select **Settings** at the bottom of the sidebar. The settings menu has three groups: your
organization, **This server** (instance admins only), and **You**, with your account and the
color theme. In this guide, **Settings > Users** means the page **Users** in this menu.

## People and organizations

| Task | Where |
|---|---|
| Invite a person to an organization | **Settings > Members and groups**. Copy the invitation link and send it. |
| Create an account without an organization | **Settings > Users**. Copy the password link and send it. |
| Reset a password | **Settings > Users**, then **Password link** in the menu of the person, or the command below. |
| Disable an account or end all its sessions | **Settings > Users**. |
| Create an organization | **Settings > Organizations**. |
| Set the limits of an organization | **Settings > Organizations > Limits**. |
| Let another system create, limit or suspend organizations | A service token. See [Provisioning API](provisioning.md). |

Instance admins manage accounts and organizations. They do not see the content of an
organization unless they are members of it.

If no instance admin can sign in, create a reset link on the server:

```bash
docker compose exec api framevory-admin user reset-password --email admin@example.com
```

## Limits

Organizations have no limits by default. An instance admin can set these limits on
**Settings > Organizations > Limits**. An empty field means no limit.

| Limit | What counts |
|---|---|
| Storage (GB) | The uploaded originals of the organization, including deleted files until they are purged. Uploads that are in progress count too. |
| Images per month | Images that the organization indexes in a calendar month (UTC). An image that fails to index does not count. |
| Video minutes per month | The length of the videos that the organization indexes in a calendar month (UTC). |
| AI cost per month | The estimated AI cost in one currency, from the prices of the instance configuration. Requests without a price, for example with an organization key, do not count. |

When a limit is reached:

- A new upload is refused with the code `quota_exceeded`.
- A new image or video fails with the code `quota_exceeded`. A video that started under the
  limit finishes. After the limit changes, open the asset and select **Index again**.
- AI requests stop with the code `ai_quota_exceeded`. Search uses keywords only, and new
  files get no AI description until the next month or until the limit changes.

Limits never block viewing, downloads or export. The **Warning at** value (80% by default)
marks a meter as near the limit. Organization admins see their limits and their use on
**Usage and limits**. Each change of a limit is recorded in the instance audit log.

Framevory also keeps a usage record for each organization: the images and video seconds
that it indexes, the bytes of original files that it sends, and a daily snapshot of its
stored bytes. Framevory does not send these records anywhere. A billing system can read
them with the [Provisioning API](provisioning.md#use-for-billing).

### Suspended organizations

A system with a service token can suspend an organization, for example after a failed
payment. Members of a suspended organization can still view, search and download, but they
cannot add, sync, share or index media. [Suspension](provisioning.md#suspension) lists the
details. **Settings > Organizations** marks these organizations as **Suspended**.

The same system can then delete a suspended organization with all its data. **Settings >
Organizations** marks it as **Being deleted** until the purge ends.
[Deletion](provisioning.md#deletion) lists what is deleted and what stays.

### Service tokens

| Task | Command |
|---|---|
| Create a token | `docker compose exec api framevory-admin token create --name billing --scope provisioning` |
| List the tokens | `docker compose exec api framevory-admin token list` |
| Revoke a token | `docker compose exec api framevory-admin token revoke --name billing` |

The create command shows the token once. Framevory keeps only a hash of it.

## Export an organization

Organization admins can export the organization on **Export**. The export is one ZIP file.
Framevory makes it in the background and keeps it for 7 days. Then the file is deleted and
you can start a new export.

The ZIP file contains:

| Path | Content |
|---|---|
| `originals/<asset id>/<file name>` | The original file of each upload. |
| `framevory-export.json` | The organization, its sources, and each file with its caption and AI description, the collections, the events and the people tags. |

Files of server folders, S3 buckets and cloud folders stay in their source. The JSON file
lists them with their path, but the ZIP file does not contain them. Files of cloud folders
with upstream permissions are not in the export, because Framevory cannot check those
permissions for the export. Files in the trash are not in the export.

The export contains all other files of the organization, also the files of restricted
collections. Only organization admins can start and download an export. Each start and each
download is recorded in the audit log of the organization. Limits and suspension do not
stop an export.

## Activity

Organization admins see on **Settings > Activity** what happens in their organization. The page
has two lists:

- **Background jobs** shows the jobs, newest first. Select **Retry** on a failed job to run it
  again, or **Cancel** to stop a waiting or running job. A cancelled index job stops its decoder
  at once and deletes its work files; the file shows **Failed** with the reason `cancelled`.
- **Audit log** shows who did what and when, with the identifier of the item. The log never stores
  passwords, tokens or media. It stores a person as an identifier, and the page adds the current
  name of each member. A person who left the organization shows as an identifier.

Instance admins also have the page **Activity** under **This server**. It shows the number of
jobs by kind and state, the latest failures, and an audit log for sign-in, setup and account
events.

## Sources and uploads

Each organization has an **Uploads** source. Editors and admins upload files on the
**Uploads** page or with the **Upload** button at the top of each page. The browser sends a
file in parts with a SHA-256 checksum for each part. If the connection stops, select the
same file again and the upload continues. A file appears in the library only after the
server checks its full checksum and its file type.

Organization admins open **Settings > Sources**. **Uploads** shows where uploads go. Uploads
never go to a connected folder. **Connected folders** shows each kind of source with its
folders. Select **Connect**, or **Add a folder** for one more folder:

| Source | What Framevory does |
|---|---|
| Server folder | Reads a folder that the operator configured in `storage.local_roots`. |
| S3 bucket | Reads the photos and videos that were in a bucket before you used it for uploads. See [storage of uploads](#storage-of-uploads). |
| Google Drive | Reads a folder in My Drive or in a shared drive, with read-only access. |
| OneDrive and SharePoint | Reads a folder of a Microsoft 365 account, with read-only access. |

Framevory never writes to or deletes from an external source. The menu of a folder has its
actions. **Sync now** reads the source again: new files are added, and files that no longer
exist are marked missing. **Test the connection** checks that Framevory can read the source.
A paused source is not read. Framevory also syncs each source on a schedule
(`storage.sync_interval_minutes`).

A source is available to all members, or only to the groups that you select. Admins always
see all sources. Framevory encrypts the keys of S3 buckets and never shows them again.

### Storage of uploads

Select **Change storage** to choose where the uploads of the organization go:

- **Internal S3**: the storage of the Framevory server. This is the default.
- **External S3**: your own bucket on S3 or on a self-hosted S3-compatible server.

To use an external bucket:

1. Type the endpoint, the bucket, the region and the keys, and select **Test and continue**.
   Framevory lists the bucket, and writes, reads and deletes a small file.
2. Select if Framevory moves the current uploads to the bucket.
3. Select if Framevory adds the photos and videos that are already in the bucket, and who
   sees them. They become an external source of the kind **S3 bucket**. Framevory reads them
   and does not copy or change them.
4. Select **Save**.

Framevory keeps uploads below `framevory-uploads/<organization id>/` in the bucket. It does
not write or delete other files of the bucket. The keys need permission to list the bucket,
and to read, write and delete objects below `framevory-uploads/`.

A move runs in the background, and files stay available. Framevory copies each file, compares
its checksum, and then deletes the old copy after one hour. If you do not move the uploads,
they stay in their storage and Framevory continues to read them there. You can move them
later with **Change storage**. Keep the old bucket and its keys until no uploads are in it.

To change the keys of the bucket, select **Change storage** and type both new keys. Leave them
empty to keep the stored keys.

- Previews, preview videos and exports always stay in the internal storage.
- The storage limit of the organization also counts uploads in an external bucket.
- Backups of Framevory do not contain an external bucket. See
  [backups](operations.md#backups).
- For a bucket on a private address, the instance admin sets
  [`storage.allow_private_endpoints`](configuration.md).

### Cloud folders

Each service needs an app that you register with Google or Microsoft. If the instance has no
app yet, **Connect** first asks an instance admin for the client ID and the client secret,
and shows the redirect address to register (see
[configuration](configuration.md#connectors)). Instance admins change or remove the app
later with **App settings** in the menu of the service. After you change the client ID,
reconnect each folder of the service.

On **Settings > Sources**:

1. Select **Connect** next to the service, type a name and paste the folder link.
2. Select who sees the files, and select **Connect**.
3. Sign in to the service and accept read-only access. The service then returns you to
   the **Sources** page, and the first sync starts.

Framevory keeps only an encrypted refresh token. After the first full scan, a sync reads
only the changes. Framevory reads all the folder again every `storage.full_rescan_days`.
A renamed file keeps its index. A changed file is indexed again.

**Who sees the files** has two modes:

- **Source access only**: the source access (all members or the selected groups) decides.
- **Upstream permissions**: a member also needs access to the file in the service. A file
  shared with the email address of the member is visible. A Google Drive file that anyone
  can find on the web is visible to all members. Sharing links do not give access in
  Framevory. Framevory refuses access when it cannot match a person or group to a member.

Under **Upstream groups**, the page lists the Google groups, Microsoft 365 groups and email
domains that have access to the files. A Google domain counts only when people in the
domain can find the file.

Framevory reads new permissions of a file when the service reports the file as changed.
Microsoft 365 does not report a change to permissions alone to read-only apps, and Google
does not document it. Such a change shows after the next full scan, at the latest after
`storage.full_rescan_days`. Use a lower value if removed access must stop sooner. Select a Framevory group next to an upstream group to
give the members of that group the files of the upstream group. Framevory does not read the
members of upstream groups.

If the service no longer accepts the access, the source shows **Needs a new sign-in** and
scheduled syncs stop. Select **Connect again** and sign in again with an account that can
read the folder. When you delete a Google Drive source, Framevory also revokes its token.
For a Microsoft 365 source, remove the app consent in the Microsoft account if you no longer
use it.

## Media indexing

After an upload or a sync, the worker indexes each new or changed image or video. The
library then shows a thumbnail, and videos show their length. Select a file to see its
preview, metadata and AI description. Editors and admins can select **Index again** to make
the thumbnail, preview, description and embedding again. This uses AI quota.

A video page plays the preview video. **Scenes** shows a keyframe for each scene, and
**Transcript** shows the timed speech when the `transcription` task is configured. Select a
scene or a line to play from there. A link with `?t=` and a number of seconds opens the video
at that time. Search results show the matching moments, for example "1:23 speech", as links
to that time. Transcripts and scene descriptions come from AI models and can contain errors.

If indexing fails, the file shows **Failed** with the reason. Framevory does not retry a
file that it cannot decode. It retries storage and network errors with increasing delays.

**Duplicates** lists pairs of files that are the same file or look almost the same.
Framevory never deletes a file because of a duplicate. Editors and admins select
**Not duplicates** to hide a pair. Images that are almost flat, for example one colour,
are only compared byte for byte.

After an upgrade, existing files are indexed when a source syncs. Videos that were added
before Framevory indexed videos stay **Pending** until then. To index them at once, run this
command from a shell on the server:

```bash
docker compose exec api framevory-admin media reindex
```

| Option | Effect |
|---|---|
| `--org SLUG` | Only the organization with this address. |
| `--failed` | Also files whose indexing failed. |
| `--all` | All files again, also files that are ready. This uses AI quota. |

### Requirements

- PostgreSQL must have the `pgvector` extension. The Compose stack uses an image that
  includes it. On an external server, install `pgvector` before the upgrade. The migration
  runs `CREATE EXTENSION IF NOT EXISTS vector`, so the database owner must have the right
  to create it, or an administrator must create it first.
- The worker must be able to load a seccomp filter with `libseccomp`. The image includes the
  library. Docker and Podman allow the filter with their default security profiles. If the
  filter cannot load, indexing fails with `sandbox_unavailable` and Framevory does not
  decode the file without it.
- Long videos need time: each step of a video gets the `sandbox` limits plus
  `media.video.cpu_seconds_per_minute` for each started minute. The job keeps its lease
  while it runs, so a long job is not started again by another worker.
- The decoder can use up to `media.sandbox.memory_mb` for each running job. The worker runs
  `FRAMEVORY_WORKER_CONCURRENCY` jobs at the same time, with a default of 2. Keep
  `FRAMEVORY_WORKER_MEMORY` larger than the decoder limit multiplied by the concurrency, or
  lower the limit or the concurrency.

## Home and library

The search field is at the top of each page. Press **Ctrl+K** (**Cmd+K** on a Mac) to go to it.
The sidebar has the pages of the library and the first five collections. On a small screen, the
most used pages are at the bottom, and **More** opens the full menu.

**Home** shows the newest files, your favorites, collections and events. The list **Needs your
attention** is above them when there is something to do:

| Item | Who sees it | Action |
| --- | --- | --- |
| A cloud folder needs a new sign-in | Admins | **Connect again** opens the sign-in of the service. |
| Another source does not sync | Admins | **Open sources** shows the state and the reason. |
| Framevory found possible events | Editors, admins | **Review** opens the suggestions. |
| Files are not in the search | Editors, admins | **Show files** opens the library with the failed files. |

**Library** shows
all files that you may see, newest first, and their number. The filters above the grid leave
only the files of one type, orientation, collection or range of days. The list at the right
changes the order: the newest or oldest files, the date taken or the name. For a file without
a date taken, Framevory uses the date of the file or the day when it came into the library.
The address of the page contains the filters and the order, so you can save it as a bookmark
or send it to a member.

In the grid, the arrow keys move between files, **Home** and **End** go to the start and end
of a row, and **Ctrl+Home** and **Ctrl+End** go to the first and last file. Enter opens a
file. Select **Skip to content** with the Tab key to go past the navigation.
**Settings > Appearance** sets the color theme of the device: system, light or dark.

To work with many files, select them with the box in the corner of each file. **Shift** and a
click select all files from the last one. While files are selected, a click on a file also
selects it. With the keyboard, the space bar selects a file and **Esc** clears the selection.
You can select up to 200 files. The bar at the bottom of the page then has these actions:

| Action | Result |
| --- | --- |
| **Add to collection** | Editors add the files to a collection, or to a new one. |
| **Favorite** | Marks the files for you only. |
| **Share** | Editors make a link. For more than one file, Framevory first makes a collection with the files. |
| **Download** | Downloads one original, or a ZIP file with all originals. |
| **Remove from …** | Takes the files out of the favorites, the collection or the event that you look at. The files stay in the library. |

When a source does not answer or a file is not there any more, the ZIP file contains
`not-included.txt` with the names of these files.

On a file page, the arrows beside the preview open the previous and the next file. The left
and right arrow keys do the same. They follow the list that you opened the file from, with
its filters and its order, and the arrow at the top goes back to this list. For search
results, they follow the results that the page showed.

On a file page, editors change the **Caption**. Search uses the caption before the AI
description, and Framevory makes new search vectors for the file. When two people change a
caption at the same time, the second person sees a conflict, loads the latest version and
saves again. **Favorite** marks a file for you only.

## Uploads

**Uploads** sends photos, videos or a whole folder to the managed library. Uploads continue
while you use other pages. **Cancel** stops an upload; **Retry** continues it from the last
part that the server received. Framevory skips files in a folder that are not photos or
videos. The managed library keeps file names only, not the folder structure.

While files upload, a number next to **Uploads** in the sidebar shows how many are left. If
uploads fail, the number is red and counts them. **Current uploads** shows the progress and
the reason of a failure. **History** lists your own uploads with their state, also after you
close the browser. The name of an upload opens its file while the file is in the library. If
an upload is **Not finished**, choose the same file again in the same browser to continue it.

## Collections

Editors make collections and add files from the library, a search or the file page. The creator of a collection and
admins change its name, its text and its color, or delete it. Deleting a collection does not
delete its files.

Each collection has one of six colors, and it is the same on every page. A small square in
the color stands next to the collection in the sidebar and next to each of its files in the
grid. Hold the pointer over the squares to see the names. A new collection gets the color
that the fewest collections use, and you can select another one.

Admins can restrict a collection with **Access**. Only admins and the members of the chosen
groups then see the collection and its files. A restricted collection hides its files from
other members everywhere: in the library, in search, in other collections, in events and in
shared links. A restriction always wins over other access.

## Events

Framevory suggests events from capture times and folders (see
[Configuration](configuration.md#events)). Editors review suggestions in **Events >
Suggestions**: **Confirm** makes the event visible to all members, **Dismiss** removes the
suggestion and Framevory does not suggest these files again. Editors can also create events
by hand and add files to confirmed events from the file page. Viewers see confirmed events
only.

## Shared links

Editors share a file, a collection or a confirmed event with people who have no account.
**Share** makes a link that expires after a number of days. The link can have a password and
can allow downloads of original files. Framevory shows the link one time only. **Shared
links** lists the links that you made; admins see all links of the organization. **Revoke**
stops a link at once.

A link shows only files that its creator may still see. When the creator loses access,
leaves the organization or loses the editor role, the link stops working. When an admin
turns sharing off, all links stop. Opening a link and each revocation are in the audit log.

## People tags

People tags are off by default. When an admin turns them on in **Policies**, admins keep a
list of people on **People**, and editors tag people by hand on the file page. A person can
have a directory reference, for example an employee number. Framevory does not detect or
recognize faces or people, and it does not suggest tags. Check that the use of people tags
agrees with the privacy rules of your organization before you turn them on. The audit log
records tag changes with identifiers only.

## Policies

Admins set the rules of the organization on **Policies**:

| Policy | Default | Effect |
|---|---|---|
| Let editors share links | on | Off stops all links of the organization at once. |
| Require a password for new links | on | New links need a password of at least 8 characters. |
| Longest link lifetime | 30 days | From 1 to 365 days. |
| Let viewers download original files | on | Off hides downloads from viewers. Previews stay visible. |
| Turn on manual people tags | off | Shows **People** and the people tags on file pages. |

## Health

Instance admins see on **Settings > Health** the state and response time of the database, Redis
and managed storage, and the AI provider of each task. The pages **Health** and **Activity** show
error codes, not file content or secrets.

## Updates

**Settings > Updates** shows the installed version, the newest version and the
last updates to instance admins. When a new version exists, the sidebar shows **Upgrade**.

1. Select **Upgrade**. The window shows both versions and what is new.
2. Enter your password and select **Upgrade now**. A page shows each step.
3. Wait until the page opens Framevory. Nobody can use Framevory for approximately one
   minute while the new version starts.

Framevory makes a copy of the database first. If the new version does not start, the old
version comes back with your data. An admin who signs in without a password needs a sign-in
of the last 10 minutes instead of the password.

| Setting | Default | What it does |
|---|---|---|
| **Look for new versions** | On | Framevory asks GitHub one time each day. The request holds no data about the server, but GitHub sees its IP address. |
| **Update automatically** | Off | Framevory installs a new version at the hour that you select, in the time zone of your browser. |

If an automatic update fails, the old version comes back and automatic updates stop, also for
newer versions. Home and the **Updates** page show a warning to instance admins. Automatic
updates start again after an update by hand succeeds.

Framevory offers test versions, for example `0.1.0-beta.3`, only to a server that runs a test
version. When the server has no update button, the page shows the command instead. See
[Operations](operations.md#update).

## Search

Members search with the field at the top of each page. Results contain only files of sources
that the member can see. Framevory finds dates, orientation and file types in the words, for
example "vertical photos from 2024", and shows them as filters. An aspect ratio such as 9:16
or 16:9 becomes the vertical, horizontal or square filter. Remove a filter to search again
without it. The filters above the results replace filters that Framevory finds in the words.
When search by meaning is not available, the page shows that it shows only word matches.
When no file contains all the words, the page shows files that contain some of them. Files
that match more words, or rarer words, come first.

When the `assistant` AI task is configured, the AI model also compares each search with the
descriptions of the files. The page first shows the usual results. After some seconds it
shows the files that fit, each with a percentage and a short reason, and leaves out the
others. The results have three groups: strong, possible and weak matches. The model
understands the search in any language and with typing errors, so this also works without an
embedding model. In a large library the model compares only the nearest files, and a button
shows the results without a percentage. Framevory sends the search and the names, dates,
sizes and descriptions of the compared files to the AI provider. The model sees only files
that the member may see. The percentage is an estimate of the model and can be wrong. The
[search method](#search-method) can turn the comparison off.

When the `assistant` AI task is configured, the **Assistant** button beside the search opens
a panel that answers questions about the library. The panel is closed at first. It keeps the
conversation while the member uses other pages, until the page is loaded again. It searches with the permissions of the member and cites only files that its
searches returned and that the member can still see. The assistant sends the question and
the names, dates and descriptions of matching files to the AI provider. Each member sees
only their own conversations. **Clear conversation** deletes one. Framevory deletes
conversations `search.assistant.retention_days` after the last question.

### Search profiles

A profile is the vector space of one embedding model. Search uses one active profile. To
change the model, add it as `ai.embedding_next` (see
[Configuration](configuration.md#changing-the-embedding-model)), restart Framevory and run
these commands from a shell on the server:

```bash
docker compose exec api framevory-admin search profiles
docker compose exec api framevory-admin search backfill --profile text-v2
docker compose exec -T api framevory-admin search evaluate --org studio --queries /dev/stdin < gold.json
docker compose exec api framevory-admin search activate text-v2
```

| Command | Effect |
|---|---|
| `search profiles` | Shows each profile, whether it is active and how many descriptions have a vector. |
| `search backfill --profile NAME` | Queues vectors for descriptions that have none in the profile. This uses AI quota. |
| `search evaluate --org SLUG --queries FILE` | Shows recall@20 and nDCG@20 of each configured profile. Add `--profile NAME` for one profile. |
| `search activate NAME` | Makes search use the profile. It refuses a profile with missing vectors; `--force` activates it anyway. |

The query file is a JSON list such as
`[{"query": "red car at night", "relevant": ["ASSET-ID"]}]`. The evaluation sees all sources
of the organization. To go back, activate the previous profile; the command prints its name.
Keep the previous model in the configuration until you do not need to go back.

## AI providers

Instance admins set up AI on **Settings > AI providers**. Changes work at once, without a
restart:

1. Select **Add a provider**. Anthropic, OpenAI, Google Gemini, xAI, Meta,
   Mistral, DeepSeek and OpenRouter need only a key. Ollama and vLLM need the address of your
   server. **Other service** is for every other service with the OpenAI API: enter its address
   and, if it needs one, its key. Framevory reads the list of models to test the connection.
2. Select **Set up** or **Change** on a task. Select the provider and the model. The
   list of models comes from the provider at that moment, so new models show without an update
   of Framevory. **Type a model ID** accepts a model that the list does not have.
3. Add a fallback and prices if you want them. The AI cost limit of an organization needs
   prices.

Framevory saves a task only when each model answers a small request. The provider can charge
you for this request. Keys are stored encrypted and are never shown again.

Some providers do not tell which models accept images. Then the list also shows models that
fail the test.

The settings of this page replace the ones in the configuration file, also after you run the
installer again. **Remove** and **Use the configuration file** bring the settings of the file
back. The embedding model of search, the limits and the timeouts stay in the
[configuration file](configuration.md#ai). To lock the page, set `ai.editable: false` there.

**Instance policy** sets where AI can run and which providers organizations can choose. A mode
that stops a task is refused: change the provider of the task first.

**Test** sends a small request to each endpoint of a task and shows the time or the error.

### Search method

Search always uses the words of names and descriptions. **Search method** on **Settings > AI
providers** selects what also finds files by meaning, for all organizations:

| Method | Pros | Cons |
|---|---|---|
| **Embeddings and AI** (default) | Best for a large library: embeddings look at all files, and the AI model checks the nearest ones. Shows a percentage and a reason. Continues to work when one model does not answer. | Needs two models. Each new search costs tokens of the AI model, and the percentages show after some seconds. Sends descriptions to the AI provider. |
| **Embeddings only** | Shows the results at once. Each search costs very little. Looks at all files. | Needs an embedding model. Can show files that are only a little similar. Shows no percentages and no reasons. |
| **AI only** | Needs no embedding model. Understands sentences, typing errors and other languages. Shows a percentage and a reason. | Compares only a limited number of files, so it can miss files in a large library. Has the costs, the time and the data transfer of the AI model. |

The default method uses each model that is configured. With only an `assistant` model, it
works like **AI only**.

The AI model compares 30 files for one search. You can select from 5 to 200 files. More files
find more, but each search costs more and takes longer: the page shows an estimate of the
tokens, and of the price when the assistant task has prices. Framevory compares more than 50
files in more than one request, so check `requests_per_minute` of the task.

A warning shows when the AI model alone searches a library that has more files than it
compares. Then add an embedding model in the [configuration file](configuration.md#ai), or
increase the number of files. The **Search** page shows the same warning for a search with too
many files.

A change of the method keeps the vectors. New files also continue to get vectors while an
embedding model is configured, so you can change the method back at any time.

From a shell on the server, `framevory-admin ai check` tests all configured tasks. Add
`--task vision` to test one task. The command exits with code 1 when a test fails.

Organization admins see the tasks of their organization on **Settings > AI**. When the
instance policy allows it, **Use own provider** selects their own provider, model, approved
address and API key for image descriptions, the assistant and transcription. **Load the
models** shows the models that the key can use. **Use the instance default** removes the
organization provider.

**Usage and limits** shows the limits of the organization and the AI requests, failures, tokens, audio minutes and estimated costs of the
organization for the last 7, 30 or 90 days. Requests that the rate limit refuses count as
failures. Estimated costs use the prices of the instance configuration; organization keys
have no price. The audit log records each provider test and each change of a provider, a task
or the policy, without keys.

