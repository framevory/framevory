# Operations

The installer puts the `framevory` command on the server. Run it as root. It works on the
installation in `/opt/framevory`, or in the folder that holds its release.

| Command | Purpose |
|---|---|
| `framevory status` | Show the version, the containers, the API health and the last backup. |
| `framevory logs [SERVICE...] [-f]` | Show the container logs. |
| `framevory doctor` | Check Docker, the API, free disk, the last backup, the backup timer and the update button. |
| `framevory setup-link` | Print a one-time link for the first administrator. |
| `framevory backup [run\|init\|list\|check\|drill]` | Make, prepare, list, check or test backups. |
| `framevory restore [SNAPSHOT] --confirm` | Replace all data with a snapshot. |
| `framevory update VERSION\|BUNDLE [--force]` | Install a newer signed release. |
| `framevory update-button on\|off` | Turn the update button of the app on or off. |
| `framevory uninstall [--purge --confirm]` | Remove Framevory. |
| `framevory compose ARGUMENTS...` | Run `docker compose` for this installation. |
| `framevory version` | Print the installed version. |

## Metrics

Framevory can give metrics to Prometheus or to another monitoring system that reads the
Prometheus text format. The endpoint is off until you create a token with the `metrics`
scope:

```bash
docker compose exec api framevory-admin token create --name prometheus --scope metrics
```

The command shows the token once. Framevory sends nothing by itself: the monitoring system
asks for the metrics. A Prometheus scrape configuration:

```yaml
scrape_configs:
  - job_name: framevory
    scheme: https
    metrics_path: /api/v1/metrics
    authorization:
      type: Bearer
      credentials_file: /etc/prometheus/framevory-token
    static_configs:
      - targets: ["media.example.com"]
```

| Metric | Content |
|---|---|
| `framevory_build_info{version}` | The running version. The value is always 1. |
| `framevory_organizations{state}` | Organizations that are `active`, `suspended` or `deleting`. |
| `framevory_jobs{kind,state}` | Background jobs by kind and state, also finished jobs. |
| `framevory_jobs_oldest_waiting_seconds` | How long the oldest due job waits for a worker. A value that grows means that the workers cannot keep up. |
| `framevory_assets{status}` | Files by status in all organizations. |
| `framevory_stored_bytes` | Bytes of uploaded originals, also in external buckets of organizations. |
| `framevory_ai_cost_today{currency}` | Estimated AI cost since midnight UTC. |

The metrics are totals for the instance. They contain no organization names, file names,
users or other content.

## Backups

Framevory uses [restic](https://restic.net/) in a container. A snapshot contains:

- a dump of the PostgreSQL database;
- a copy of the media in the internal storage, with a manifest of sizes and SHA-256
  checksums;
- `framevory.yaml`, `.env`, `compose.media.yaml` and the secrets;
- a manifest with the Framevory version and the database revision.

Files in server folders and in external sources are not in the snapshot: they stay in their
own place. Uploads in an external S3 bucket of an organization are also not in the snapshot.
Back them up with your usual tools. For a bucket, versioning or replication of the storage
service also protects the files.

Restic encrypts each snapshot with the password in `/opt/framevory/secrets/backup_password`.
**Copy this file to a safe place outside the server.** Without it, nobody can read the
backups.

### Repository

Set the repository with the installer (`backup.repository` in the answers file):

| Repository | Example |
|---|---|
| A folder on the server or a mounted disk | `/srv/framevory-backups` |
| An S3 bucket | `s3:https://s3.example.com/bucket/framevory`, with `s3_access_key` and `s3_secret_key` |
| A restic REST server | `rest:https://user:password@backup.example.com/framevory` |

A folder on the same disk does not protect you from a disk failure. Use another disk, another
server or a bucket.

### Schedule

With `backup.enabled: true`, the installer adds the systemd timer `framevory-backup.timer`.
It runs `framevory backup run` at the time of `backup.schedule` (a cron expression), with a
random delay of up to 10 minutes. When the server was off at that time, the backup runs after
the next start. Restic removes snapshots older than `backup.retention_days`.

On a server without systemd, add `framevory backup run` to cron.

The result of the last run is in `/opt/framevory/state/backup-last.env`. `framevory doctor`
reports a failed run.

### Test a restore

```bash
framevory backup drill
```

The drill checks the repository, restores the latest snapshot into a temporary folder,
verifies all checksums and media, and loads the database dump into a temporary PostgreSQL
container without a network. The running installation does not change. Run a drill after
the first backup and then regularly.

## Restore

```bash
framevory restore latest --confirm
```

Restore replaces the database, the uploaded media, the settings and the secrets with the
snapshot. Before it starts, Framevory keeps the current settings in
`/opt/framevory/state/pre-restore-TIME/`. Use a snapshot ID from `framevory backup list` to
restore an older snapshot.

Restore refuses a snapshot from a newer Framevory version. Update first, then restore.

To move Framevory to a new server:

1. Install the same version on the new server, with the same backup repository.
2. Copy the old `backup_password` file to `/opt/framevory/secrets/backup_password` with
   mode `0644`. Do not run a backup before this step.
3. Run `framevory restore latest --confirm`.

## Update

Instance admins can update in the app, see
[Administration](administration.md#updates). The same update runs with a command:

```bash
framevory update 1.1.0
```

This downloads the release from the address in the installed release. You can also download
the bundle yourself and give its path:

```bash
framevory update framevory-1.1.0.tar.gz
```

The update:

1. Checks the signature with the installed release key, and the checksums.
2. Refuses an older version. The same version needs `--force`.
3. Pulls the new images. Framevory continues to run during this time.
4. Makes a backup snapshot when backups are configured.
5. Stops Framevory, and writes a database dump to `/opt/framevory/backup/pre-update/`.
6. Starts the new release. The database migrations run at the start.
7. Removes the images of the old release, and keeps the three newest dumps.

Only one update, restore or backup runs at the same time.

When the new release does not become healthy, the update goes back to the previous release
and, if the migrations changed the database, restores the dump. The command then fails with
the message that the old version runs again.

If the server stops during an update, for example without power, start Framevory again with
`framevory compose up -d`. Then look at `framevory status`, and update again.

### Update button

The button of the app needs systemd. The installer turns it on. To turn it off or on again:

```bash
framevory update-button off
framevory update-button on
```

`on` adds two systemd units, `framevory-update.path` and `framevory-update.service`. They
wait for a request of the app and then run the update as root on the server. The app has no
access to Docker. [Security](security.md#update-button) describes the limits of a request.
`off` removes the units; updates then need the command. To see the log of an update that the
app started, run `journalctl -u framevory-update`.

An installation with 0.1.0-beta.2 or older has no button. Update it one time with the bundle
and the command, then run `framevory update-button on`.

Updates that need a new release key are not possible with `framevory update`. Install such a
release by hand after you check the new key.

## Uninstall

```bash
framevory uninstall
```

This stops and removes the containers, the backup timer and the `framevory` command. The
volumes, the settings, the secrets and the backups stay. Run the installer of the same
version again to start Framevory with the kept data.

```bash
framevory uninstall --purge
```

This also deletes all volumes and `/opt/framevory`, including uploaded media, the database,
the secrets and local backups. You must type `purge` to continue, or give `--confirm`.
Backups in other places stay.
