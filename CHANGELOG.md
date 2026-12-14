# Changelog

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
