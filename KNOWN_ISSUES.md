# KNOWN ISSUES

No open critical defect. Everything below is a documented limitation of a free deployment.

| # | Severity | Issue | Impact | Mitigation / next |
|---|---|---|---|---|
| 1 | high (by design) | No generative motion. The public API animates a still image; it cannot invent a pose. | A request for "Pixar-style motion from a prompt" is not served. | `tier=gpu` returns `503 GPU_TIER_DISABLED` with the reason; `/v1/models` says it in machine-readable form. Real generative i2v needs a GPU tier the zero-budget rule forbids. |
| 2 | medium | Host CPU is 0.1 vCPU on the free plan. | 720p 5 s renders take minutes; long jobs may exceed the render timeout. | Defaults are small (see `/v1/limits`); the runner falls back to a lighter attempt before failing; `RENDER_TIMEOUT_S` is configurable. |
| 3 | medium | Ephemeral filesystem on the free host. | A spin-down or redeploy deletes the job store and finished videos; in-flight jobs are lost. | Retention is short anyway; clients must download promptly; the API returns `JOB_NOT_FOUND`/`JOB_EXPIRED` rather than a broken link. |
| 4 | medium | Cold start after 15 min idle (~60 s). | The first request after idle is slow or times out for impatient clients. | `POST /v1/warmup`; documented in README; monitoring pings keep it warm during working hours. |
| 5 | low | No auth on the API, only per-IP rate limiting. | A distributed client can exhaust the queue. | Queue capacity 20, per-IP 30/h; both configurable; the queue returns `QUEUE_FULL` with `Retry-After`. |
| 6 | low | Job store is SQLite on the instance. | No horizontal scaling. | Single worker by design; documented. |
| 7 | low | ffmpeg/libx264 output is H.264 yuv420p only. | No other codecs. | Documented in `/v1/models`. |
| 8 | low | GPU tier code path does not exist, only a documented refusal. | An operator who wants it must implement it. | ROADMAP item; the refusal is tested. |
