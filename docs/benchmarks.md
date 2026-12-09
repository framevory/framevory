# Benchmarks

These measurements show how fast Framevory uploads, processes and searches media on one
small machine. They measure Framevory's own work: the AI provider was a fake that answers at
once. Use them to plan workers and hardware, not as a promise.

## Results

Measured on 2026-12-09 with the commit that added `scripts/benchmark.py`, on the machine in
[Machine](#machine). Every job succeeded in every run.

| Measurement | 2 worker processes (default) | 4 worker processes |
|---|---|---|
| 1,000 photos, 3.44 GB: from first upload to last job | 21.1 min | 17.4 min |
| Photos processed per minute | 47.5 | 57.4 |
| Upload speed while processing runs, 4 clients | 11.7 MB/s | 11.6 MB/s |
| Search, new queries: p50 / p95 | 48 ms / 62 ms | 49 ms / 67 ms |
| Search, repeated queries: p50 / p95 | 36 ms / 46 ms | 38 ms / 47 ms |
| 60-minute video, 1.84 GB: from upload to last job | 20.1 min | not measured |
| Video upload speed, 1 client | 22.2 MB/s | not measured |

Search ran over the 1,000 photos of the run. In each set of 200 searches, one or two requests
took 0.5 to 1.4 seconds. The benchmark did not find the cause.

For the video, the media step (probe, scenes, keyframes, proxy and sound) took 1,112 seconds:
about 0.31 times the length of the video. One video uses one worker process, so more worker
processes do not make one video faster. They let more files run at the same time.

## What the numbers mean

- Photo processing is limited by the processor. Each photo is decoded in its own sandboxed
  process. Two more worker processes gave 21% more photos per minute on 4 processor cores.
- With a real AI provider, each photo also waits for a description and an embedding, and each
  video waits for a transcript per 10-minute part. The provider's speed and request limits
  then often decide the speed. Set `requests_per_minute` to the limit of your provider.
- Search time grows with the size of the library. Framevory compares the query with every
  vector of the organization; libraries larger than 1,000 assets were not measured.

## Method

`scripts/benchmark.py` uses the API like a client, through Caddy:

1. It signs in as an instance admin and creates a new organization.
2. Four parallel clients upload the files in parts with checksums.
3. It waits until no background job waits or runs, and checks that every upload completed.
4. It sends 200 different two-word searches, then the same 200 again. The searches ask for
   50 results and do not use the assistant to read the query.
5. It uploads the video and waits again.

The media is synthetic and made by the script:

- Photos: 4032 × 3024 pixels (12 MP), JPEG quality 90, 3.4 MB on average, with camera EXIF
  data. Each photo is different.
- Video: 60 minutes, 1280 × 720 pixels, 30 frames per second, H.264 at about 4 Mbit/s, with
  AAC sound. A synthetic camera pans over a new scene every 20 seconds.

Each run started from empty volumes. The configuration was
`deploy/compose/framevory.benchmark.yaml`: the fake AI provider without request limits, and
all other settings at their defaults.

## Machine

- Laptop with an Intel Core i5-10210U (4 cores, 8 threads, low-power), 15.8 GB of memory and
  an NVMe SSD.
- Windows 11 Home, Docker Desktop 29.10.1 with WSL 2. The containers had 8 CPUs and 7.7 GB of
  memory.
- Containers of other projects ran at the same time and used about 0.3 CPU cores.

## Limits

- One run per setting, so the spread between runs is not known.
- Real photos, RAW files, 1080p or 4K video and HEVC take a different time than this
  synthetic media.
- Not measured: search quality, local AI models and GPUs, libraries larger than 1,000 assets,
  many users at the same time, and cloud folder syncs.

## Run it yourself

Start the development stack with the benchmark configuration and a fresh project:

```bash
FRAMEVORY_CONFIG_FILE=./framevory.benchmark.yaml FRAMEVORY_WORKER_CONCURRENCY=2 \
  bash scripts/dev-stack.sh -f deploy/compose/compose.fake-ai.yaml -p framevory-bench \
  up -d --build --wait
```

Put a password for a new instance admin in a file outside the repository, for example
`~/bench_password`, and create the admin:

```bash
bash scripts/dev-stack.sh -f deploy/compose/compose.fake-ai.yaml -p framevory-bench \
  exec -T api framevory-admin setup admin --email bench@example.com --name Bench \
  --organization Bench --slug bench --password-stdin < ~/bench_password
```

Run the benchmark in a container on the stack's network. The first run makes the media in
the `framevory-bench` volume, which takes about 30 minutes on the machine above:

```bash
docker run --rm --user 0 --network framevory-bench_edge \
  -v "$PWD/scripts:/scripts:ro" -v framevory-bench:/bench \
  -v "$HOME/bench_password:/run/secrets/bench_password:ro" \
  framevory/backend:dev python /scripts/benchmark.py --email bench@example.com
```

`--photos`, `--video-minutes` and `--searches` change the amount of work; `0` skips a part.
The script prints the results as JSON and also writes them to the volume.
