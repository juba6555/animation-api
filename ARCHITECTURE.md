# Architecture

## Shape

```
client --POST /v1/generate--> FastAPI (single uvicorn worker)
                                  |  validate + SSRF guard + rate limit
                                  |  store job row (SQLite, WAL)
                                  |  save image to data/uploads/<job_id>.img
                                  v
                              asyncio.Queue
                                  |
                                  v
                          worker thread (asyncio.to_thread)
                                  |  still2motion.render()  (numpy + PIL)
                                  |  ffmpeg rawvideo -> libx264 mp4
                                  |  ffprobe validate (codec/size/frames)
                                  v
                          data/videos/<job_id>.mp4  -->  GET /v1/jobs/{id}/video
```

No external service, no database server, no queue broker, no API keys. One process, one directory.

## Components

| Module | Responsibility |
|---|---|
| `app/main.py` | routes, middleware (request id, access log), error handlers, lifespan |
| `app/config.py` | every limit as an env var with a default |
| `app/validate.py` | request validation, base64/URL image intake, SSRF guard, size caps |
| `app/store.py` | SQLite job store: create/get/idempotency/claim/prune/requeue |
| `app/runner.py` | asyncio queue, worker, two-attempt fallback chain, failure capture |
| `app/render/still2motion.py` | the renderer: camera path, breathing, light drift, motes, grain, vignette |
| `app/render/probe.py` | ffprobe validation, so a broken file never counts as success |
| `app/ratelimit.py` | token bucket per client key |
| `app/logging_setup.py` | JSON logs with request_id/job_id/duration/error_code |

## Why the tiers look like this

The brief asked for Pixar-style generative motion with free open models. Generative image-to-video
needs a GPU. The only free GPU we have is the channel Hugging Face account's ZeroGPU allowance, which is
metered in **runs, not GPU-seconds**: measured 2026-12-15, about **4-5 runs per day for the whole
account**, and that allowance is what the Kemet production station runs on. Spending it on a public endpoint would break the station, so the public API does not
expose it: `tier=gpu` is a documented `503`, not a silent failure.

What is left is a deterministic CPU renderer that turns a still into moving footage. It is honest about
what it is: camera, breathing, light, dust, grain. It cannot invent a new pose. This is the same trade
the operator's own 2.5D tool makes, and it is why `/v1/models` describes the tier as
`deterministic-image-animation` rather than pretending otherwise.

## Failure handling

| Failure | Behaviour |
|---|---|
| bad input | `422` with a stable code and the field name |
| rate limited | `429 RATE_LIMITED` + `Retry-After` |
| queue full | `429 QUEUE_FULL` + `Retry-After`, job not created |
| render raises | second, lighter attempt (smaller frame, no grain/motes); if that fails, `failed` with `RENDER_FAILED` and the job id |
| render exceeds deadline | `failed` with `TIMEOUT`, ffmpeg killed |
| output unreadable | `failed` with `RENDER_FAILED` (ffprobe gate) |
| process restarts with jobs in `running` | `requeue_stale_running()` puts them back in the queue at startup |
| unexpected exception | `500 INTERNAL` JSON with `request_id`, stack logged, never HTML |

## Data and retention

`data/jobs.db` (SQLite), `data/uploads/<job>.img`, `data/videos/<job>.mp4`.
Videos and uploads are deleted after `JOB_TTL_S` (default 1 h), job rows after `JOB_ROW_TTL_S` (default 24 h),
by a cleanup task that runs every 2 minutes.

## Decisions (ADR-lite)

- **Async job contract** even though one instance could render inline: the contract has to survive a move to a
  slower or serverless host, and long renders must not hold an HTTP connection.
- **SQLite over Redis/Postgres**: the free tiers that exist are either paid or ephemeral; SQLite is one file
  and the app is single-instance by design.
- **ffprobe gate**: a render only counts as succeeded when ffprobe reads the file back with the right codec,
  size and frame count. No silent "success" with a 0-byte mp4.
- **Idempotency-Key**: an agent retrying a POST gets the original job back instead of a second render.
- **SSRF guard**: `image_url` must resolve to a public IP; private, loopback and link-local addresses are refused.
