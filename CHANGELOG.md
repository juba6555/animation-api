# Changelog

## v0.1.4 — 2026-12-15

- **Reverted v0.1.3's grain pool.** It was faster in isolation (720p 2 s -27% locally) but slower on the
  real host, where x264 dominates: the same live job (480x854, 3 s, fps 18, seed 11) went from
  **24,415 ms / 151,006 bytes on v0.1.2** to **29,419 ms / 489,611 bytes on v0.1.3**. The pool-cropped
  grain changes more per frame, so the encoder spent the saved Python time and then some. Back to
  per-frame grain; the measured v0.1.2 numbers are the baseline again. Lesson recorded in STATE.md:
  speed work on this renderer must be judged by the live end-to-end number, not by a Python microbenchmark.

## v0.1.3 — 2026-12-15

- **Faster deterministic renderer.** Grain was regenerated as three full-frame gaussian arrays every
  frame (~25 ms/frame at 720p, the single biggest Python cost). It is now drawn once into a slightly
  oversized pool and cropped at a random offset per frame (~2 ms). Measured locally: 720p 2 s
  3583 → 2616 ms (-27%), 480x854 3 s 2473 → 1701 ms (-31%). Same grain amplitude: decoded frame
  std 3.03 in both, frame-to-frame difference 0.67 → 0.80, and a 2x zoom crop of the same frame from
  each build is visually identical. Determinism (same seed, same file) still holds.
- x264 bitrate rises at the same CRF (480p 2 s: 137 KB → 254 KB) because the grain pattern now moves
  more per frame; quality is unchanged and the files stay small.
- 38 tests green.

## v0.1.2 — 2026-12-15

- **Quota model corrected in the docs and the API: runs, not GPU-seconds.** The operator's station
  measured the account's free ZeroGPU allowance on 2026-12-15: 4 image-to-video runs completed and the
  5th was refused, so the real capacity is ~4-5 runs per day for the whole account, shared with the
  station. Earlier notes said "~300 GPU-seconds/day"; that unit was wrong.
- `/v1/limits` now returns `quota_model`, `quota_unit`, `runs_per_day_measured {low, high, measured_by}`,
  `runs_used_today`, `runs_remaining`, `runs_counted_from` and `shared_with` under `tier_generative`.
- New `gpu_runs` table in the job store records every generative attempt (success or failure), so
  `runs_used_today` is a real count rather than a guess. Rows older than 7 days are pruned.
- A request that arrives while the quota circuit breaker is open now spends **no** run: the generative
  attempt is skipped and the degraded result says `no run was spent` instead of paying a doomed call.
- `/v1/models` publishes `runs_per_day` and `quota_unit` for the generative tier.
- README gained a "Limits (real numbers)" section with the measured table and a `/v1/limits` sample.
- The 6-hourly live smoke probe now asks for `tier=still2motion` by default (`--generative` to opt in).
  An uptime probe must never spend one of the account's ~4-5 daily runs. Found the hard way on
  2026-12-15: the first post-deploy smoke attempted a generative run and was refused.
- A ZeroGPU refusal is recorded as `refused` and excluded from `runs_used_today`: a refused call
  spends nothing, so it must not look like a spent run.
- 38 tests (4 new: run counting, `/v1/limits` run fields, quota-blocked job spends no run, quota
  refusal spends no run).

## v0.1.1 — 2026-12-14

- Generative tier on by default (`GENERATIVE_ENABLED=true`) with a guaranteed fallback to the
  deterministic renderer; runtime endpoint discovery, primary + backup Space, per-call timeout.
- Quota circuit breaker: a ZeroGPU refusal is remembered for 6 hours, so later requests skip the
  Space round trip instead of retrying (a degraded job went from 9.5 s to 6.5 s).
- A degraded job now carries `degraded: true` and `generative_fallback {code, message}`.
- `HF_TOKEN` documented as the only runtime secret, held in the host's environment.
- Verified live: `/health`, `/ready`, generate + download, fallback reporting.
- Still blocked for real generative output on the API: the account's free ZeroGPU allowance is
  exhausted (measured twice, 07:10 and 12:12 EET).

## v0.1.0 — 2026-12-14

First release.

- Async generation: `POST /v1/generate` → `job_id`, `GET /v1/jobs/{id}`, `GET /v1/jobs/{id}/video`, `DELETE /v1/jobs/{id}`.
- Tier `still2motion`: deterministic CPU image animation (camera, breathing, light drift, motes, grain, vignette), H.264 MP4.
- Two-attempt fallback chain and an ffprobe gate on every output.
- Structured JSON errors with stable codes, request ids, `Retry-After` where relevant.
- Idempotency-Key replay, per-IP token bucket, bounded queue.
- `/health`, `/ready`, `/v1/models`, `/v1/limits`, `/v1/warmup`, `/docs`, `/openapi.json`.
- Generative tier `generative_space`: calls a public Hugging Face Space over its Gradio API, with runtime
  endpoint discovery, a primary + backup Space, timeouts, a quota-refusal circuit breaker, and a guaranteed
  fallback to `still2motion`. A degraded job reports `degraded` and `generative_fallback` in its result.
- 34 tests; no secrets in the tree.
