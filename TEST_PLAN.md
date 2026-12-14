# Test plan

Run: `python -m pytest -q` (32 tests, ~3 s on a laptop).

## Layers

| Layer | What it proves | Where |
|---|---|---|
| Unit | token bucket refill/isolation, image loading rejects garbage, unknown motion rejected, ffprobe catches a wrong size | `tests/test_units.py` |
| Contract | every documented path exists in the OpenAPI schema, unknown paths and unknown jobs return JSON with a stable code and a request id | `tests/test_api.py` |
| Integration | POST → poll → download a real MP4 whose bytes start with `ftyp`, correct size, duration ≥ requested, sha256 present | `test_generate_end_to_end` |
| Determinism | same image + same seed → identical sha256 | `test_deterministic_seed` |
| Failure injection | first render attempt raises → second attempt succeeds and the result is marked `degraded`; every attempt fails → job `failed` with `RENDER_FAILED` | `test_fallback_chain`, `test_render_failure_is_structured` |
| Limits | duration/fps/size/motion validation, `IMAGE_REQUIRED`, `IMAGE_TOO_LARGE`, SSRF refusal, rate limit `429`, queue full `429`, idempotency replay, cancel, video-before-ready `409` | `tests/test_api.py` |
| Security | no `hf_`/`ghp_`/`sk-`/`AKIA` strings anywhere in the tree | `tests/test_no_secrets.py` |
| Smoke (post-deploy) | the live URL answers `/health`, `/ready`, and produces a downloadable MP4 | `scripts/smoke_test.py` |

## Golden prompts

`scripts/golden_prompts.json` holds fixed inputs (a flat gradient, a face-like synthetic image, a
portrait-aspect still). The golden check asserts properties of the output (valid MP4, requested size,
duration within 0.2 s, non-trivial bitrate), never pixel equality, because encoders differ across hosts.

## Gates

A deploy is allowed only when: pytest green, `scripts/check_secrets.py` clean, Docker image builds,
`/health` and `/ready` return 200, and `scripts/smoke_test.py` returns a real MP4.
