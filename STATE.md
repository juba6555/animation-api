# STATE

_Last updated: 2026-12-14 00:38 UTC by the build agent (session 1)._

## Current status

**Deployed and verified.** Public base URL: https://animation-api-07sq.onrender.com

Live proof (2026-12-14 00:37 UTC, from the agent's own shell, not a dashboard claim):
- `GET /health` → 200 `{"status":"ok","version":"0.1.0","uptime_s":10}`
- `GET /ready` → 200, ffmpeg+ffprobe present, renderer self-test 1365 ms
- `POST /v1/generate` 1 s 256×256 → job succeeded in 2.1 s, `GET .../video` returned 23,264 bytes,
  ffprobe: h264 256×256, 12 frames, 1.000 s
- `POST /v1/generate` 3 s 480×854 → job succeeded in 23.7 s, 214,866 bytes, ffprobe: h264 480×854, 54 frames

Measured cost on the free instance (0.1 CPU): ~0.44 s per frame at 480×854. 720×1280 extrapolates to
~2.5 min for 5 s, so the documented defaults stay small.

## Hugging Face refusal (literal)

`POST https://huggingface.co/api/repos/create` with `repo_type=space&space_sdk=docker` returned
`402 Payment Required`:

> Static Spaces are free for everyone, but hosting Gradio and Docker Spaces on free cpu-basic requires a PRO subscription. Subscribe at https://huggingface.co/pro

The pricing page also lists "Host ZeroGPU, Gradio & Docker Spaces" as a PRO feature.

| Item | State |
|---|---|
| App (FastAPI, async jobs, structured errors) | done, 32 tests green locally |
| Docker image | written, not built yet |
| GitHub repo | **live**: https://github.com/juba6555/animation-api (public, 21 files) |
| Public deployment | **blocked on host choice** (see below), Render account created, service not created |
| CI | workflow not committed yet |
| Monitoring | not set up yet |
| Public API verified end to end | **no** — nothing is deployed, so nothing was called |

## Host decision (2026-12-14)

Hugging Face Spaces is out. Creating a Docker or Gradio Space on a free account returns
`402 Payment Required`: "Static Spaces are free for everyone, but hosting Gradio and Docker Spaces
on free cpu-basic requires a PRO subscription." ZeroGPU is also listed as a PRO feature on the
pricing page. No money is allowed, so HF can host neither the API nor a ZeroGPU Space.

Chosen host: **Render free web service** (Docker). Free instance: 512 MB RAM, 0.1 CPU, spins down
after 15 min idle (~1 min cold start), ephemeral filesystem, 750 instance-hours/month, no payment
method required. Account created 2026-12-14 through GitHub OAuth on the channel GitHub account
(juba6555), because no existing account of ours offered a free Docker runtime.

Consequences that are documented, not hidden:
- 0.1 CPU means slow renders. Defaults must stay small (see KNOWN_ISSUES).
- The filesystem is ephemeral: a spin-down or redeploy wipes the SQLite job store and the video files.
  A job that is running when the service spins down is lost; the client sees `JOB_NOT_FOUND` after restart.
- Cold start adds ~60 s to the first request after idle; `/v1/warmup` exists for agents that want to pay that cost up front.

Fallbacks if Render proves unusable (in order): Koyeb free web service (Docker, 0.1 vCPU, scale to zero),
then a Vercel/Cloudflare split (synchronous render endpoint + object storage) which would break the async
contract and needs a redesign. Hugging Face static Spaces can still host the docs page for free.

## Credentials created (values are not stored in this repo)

- Hugging Face fine-grained token `animation-api-deploy` (repo.write on Juba6555), created 2026-12-14.
  It turned out HF cannot host the Space, so it is only useful for docs/static hosting.
- GitHub classic PAT `animation-api deploy` (scopes: repo, workflow), created 2026-12-14, used to push this repo.
- Render: account via GitHub OAuth; API key creation was in progress when the session ended.

## Next step

1. Create the Render web service from this repo: New → Web Service → repo `juba6555/animation-api` →
   Runtime Docker → Plan Free → Health check path `/health` → env `DATA_DIR=/tmp/data` (ephemeral),
   `PUBLIC_BASE_URL` left unset so the app derives it from the request.
2. Wait for the build, then run `python scripts/smoke_test.py https://<service>.onrender.com` and keep the output.
3. Only after a real MP4 comes back: report the link to main.
4. Then: commit the docs, the CI workflow, and the monitoring cron.

## Decisions log

- 2026-12-14: tier `still2motion` (deterministic CPU animation) is the only enabled tier. The generative
  GPU tier is refused with `503 GPU_TIER_DISABLED` because the account's ~300 GPU-seconds/day are reserved
  for the Kemet production station.
- 2026-12-14: async contract (POST returns `job_id`) kept even though a single instance could render inline,
  because the contract must survive the move to a slower or serverless host.
- 2026-12-14: no secrets in code; tokens live only in the agent's environment files.
