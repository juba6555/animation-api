# Runbook

## Deploy

1. `git push` to `main` on https://github.com/juba6555/animation-api.
2. Render auto-deploys on push (once the service is connected). Manual: Dashboard → the service → Manual Deploy → Deploy latest commit.
3. Watch the build log until `Application startup complete`.
4. `python scripts/smoke_test.py https://<service-url>` and keep the output in the release notes.

## Rollback

Render keeps the previous deploy: Dashboard → the service → Deploys → pick the last working one → "Rollback".
The app keeps no schema migrations, so a rollback is a pure code revert. Tag every release (`v0.1.0`, `v0.1.1`).

## Health

- `/health` — process alive, returns version and uptime.
- `/ready` — ffmpeg and ffprobe present, disk free above the floor, renderer self-test passed at startup.
- `/v1/limits` — live queue depth, real limits.
- Logs are JSON on stdout; grep `"error_code"` to see failures.

## Common incidents

| Symptom | Likely cause | Action |
|---|---|---|
| `/ready` 503 with "renderer self-test failed" | ffmpeg missing or out of disk | check the build log; redeploy |
| every job `TIMEOUT` | host slower than the deadline | raise `RENDER_TIMEOUT_S` or lower default sizes |
| `QUEUE_FULL` constantly | one client flooding | lower `RATE_LIMIT_PER_HOUR`, check logs by client |
| 502/503 from the platform | spin-down or restart | wait ~60 s, call `/v1/warmup`, retry |
| videos 404 after a restart | ephemeral disk, expected | documented; clients must download promptly |

## Secrets

The only runtime secret is `HF_TOKEN` (a fine-grained Hugging Face token, `repo.write` on the owner's
account). It lives in the Render service's Environment tab and is used to attribute generative Space
calls to the account's ZeroGPU quota. It is never in the repo; `scripts/check_secrets.py` and CI block
commits that contain a token-shaped string.

Rotating it: create a new token on huggingface.co/settings/tokens, update the Render environment
variable, save (Render redeploys), then revoke the old token.

`GENERATIVE_ENABLED` (default `true`), `GENERATIVE_SPACES` (comma-separated Space list, first is
primary), and `GENERATIVE_TIMEOUT_S` (default 300) control the generative tier.
`PERSIST_REPO` (default `Juba6555/animation-api-jobs`) is the private dataset where finished jobs are
kept so they survive a restart; `PERSIST_ENABLED=false` turns it off.
`scripts/smoke_test.py <base-url>` is deterministic (`tier=still2motion`) so a routine probe never spends
one of the account's ~4-5 daily generative runs; add `--generative` only when you mean to test the GPU path.
