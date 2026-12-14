---
title: Juba Animation API
emoji: 🎬
colorFrom: indigo
colorTo: purple
sdk: docker
app_port: 7860
pinned: false
license: mit
short_description: Free async image-to-animation API (still image in, MP4 out)
---

# Juba Animation API

A free, public, asynchronous animation API: POST a still image, poll a job, download an MP4.
No credit card, no account, no API key.

- Base URL: `https://juba65555-animation-api.hf.space`
- Interactive docs: `/docs` · OpenAPI: `/openapi.json`
- Health: `/health` · Readiness: `/ready`

## Quick start (curl)

```bash
curl -X POST https://juba65555-animation-api.hf.space/v1/generate \
  -H 'Content-Type: application/json' \
  -d '{"image_url":"https://example.com/still.jpg","duration_s":5,"fps":24,"width":720,"height":1280,"motion":"push_in"}'
# -> 202 {"job_id":"job_...","status":"queued","status_url":"..."}

curl https://juba65555-animation-api.hf.space/v1/jobs/job_...
curl -o out.mp4 https://juba65555-animation-api.hf.space/v1/jobs/job_.../video
```

## Quick start (Python)

```python
import time, httpx

BASE = "https://juba65555-animation-api.hf.space"
with httpx.Client(timeout=60) as client:
    job = client.post(f"{BASE}/v1/generate", json={
        "image_url": "https://example.com/still.jpg",
        "duration_s": 5, "fps": 24, "width": 720, "height": 1280,
        "motion": "push_in", "seed": 42,
    }).json()
    while True:
        state = client.get(f"{BASE}/v1/jobs/{job['job_id']}").json()
        if state["status"] in ("succeeded", "failed", "canceled"):
            break
        time.sleep(2)
    if state["status"] == "succeeded":
        video = client.get(state["result"]["video_url"])
        open("out.mp4", "wb").write(video.content)
```

## What it actually does

Tier `still2motion` (the default and the only tier enabled here) animates a still image on CPU:
camera push-in / pull-out / pan / handheld, breathing, light drift, dust motes, grain, vignette,
H.264 MP4 at the requested size. It is deterministic: same image + same params + same seed gives
the same file.

**Generative motion is on by default, and it depends on a free GPU quota that runs out.** The API first
tries a public Hugging Face Space running Wan 2.x image-to-video on ZeroGPU; if the Space or the quota
fails, it renders with the deterministic tier instead, so a request always comes back with a clip.
Measured on 2026-12-14: the account's free ZeroGPU allowance was already spent by midday
(`You have exceeded your ZeroGPU runs limit`), so generative calls fell back to 2.5D until the daily reset.

**The deterministic tier is 2.5D, not generative.** It cannot invent a new pose, a new expression or a new
character angle. Generative image-to-video needs a GPU, and every route we measured is closed to a
free public endpoint:

- Hosting it ourselves needs a GPU. Hugging Face refuses to host a Docker or Gradio Space on a free
  account (`402 Payment Required`: "hosting Gradio and Docker Spaces on free cpu-basic requires a PRO
  subscription"), and ZeroGPU is a PRO feature.
- Calling someone else's public ZeroGPU Space without a token is refused: "You have exceeded your
  ZeroGPU runs limit. Authenticate with a Hugging Face token for more quota."
- The non-ZeroGPU alternative (SVD on cpu-basic) does not answer in usable time: two attempts on
  `waloneai/SDXT-Image-To-Video` with `duration=2, fps=6` returned nothing within ~3.5 minutes.
- Calling it with this account's token spends the account's own ZeroGPU quota (~300 GPU-seconds per
  day, measured), which is the budget the operator's production station runs on. The quota is charged
  per token, not per Space.

So `tier=generative` exists in the contract but is off by default: it is an operator-only switch
(`GENERATIVE_ENABLED=true`) and, when on, still falls back to the deterministic renderer if the Space
fails. `/v1/models` and `/v1/limits` say all of this in machine-readable form.

## Limits (real numbers)

| Item | Value |
|---|---|
| Duration | 1–8 s |
| FPS | 12–30 |
| Resolution | min side 128, max 1280 × 1280 |
| Image size | 12 MB |
| Rate limit | 30 requests/hour per client IP (burst 5) |
| Queue | 20 jobs, first-in-first-out, one worker |
| Retention | videos 1 h, job rows 24 h |
| Typical render | 2–20 s for 5 s at 720×1280 |

Read `/v1/limits` for the live values and current queue depth.

## Errors

Every `/v1` failure is JSON: `{"error": {"code", "message", "request_id", "details"}}`.
Stable codes: `INVALID_INPUT`, `IMAGE_REQUIRED`, `IMAGE_TOO_LARGE`, `IMAGE_UNSUPPORTED`,
`IMAGE_FETCH_FAILED`, `RATE_LIMITED`, `QUEUE_FULL`, `JOB_NOT_FOUND`, `JOB_EXPIRED`,
`JOB_NOT_READY`, `GPU_TIER_DISABLED`, `RENDER_FAILED`, `TIMEOUT`, `NOT_FOUND`,
`METHOD_NOT_ALLOWED`, `INTERNAL`. API errors never return HTML.

## Repository map

| File | Purpose |
|---|---|
| `ARCHITECTURE.md` | components, data flow, decisions |
| `API_SPEC.yaml` | OpenAPI 3.1 contract |
| `TEST_PLAN.md` | what is tested and how |
| `RUNBOOK.md` | deploy, rollback, incident steps |
| `STATE.md` | current state, last deploy, next step |
| `KNOWN_ISSUES.md` | known limits and bugs |
| `MAINTENANCE_PROMPT.md` | the prompt a maintenance session runs |
| `CHANGELOG.md` | versions |
| `ROADMAP.md` | what comes next |

## License

MIT (see `LICENSE`). The service is provided as-is, no warranty, no SLA.
