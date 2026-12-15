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

## API reference

| Endpoint | Method | What it does |
|---|---|---|
| `/health` | GET | Process alive. Returns version and uptime. Always 200 while the app runs. |
| `/ready` | GET | ffmpeg and ffprobe present, disk above the floor, renderer self-test passed. 200 or 503 with `problems[]`. |
| `/v1/generate` | POST | Accepts the job, returns `202` with `job_id` and `status_url`. `202` is not "done": poll. |
| `/v1/jobs/{job_id}` | GET | Job state: `queued`, `running`, `succeeded`, `failed`, `canceled`, plus `result` or `error`. |
| `/v1/jobs/{job_id}/video` | GET | The MP4. `409 JOB_NOT_READY` while the job is running, `410 JOB_EXPIRED` after retention. |
| `/v1/jobs/{job_id}` | DELETE | Cancels a queued job. A running render cannot be canceled (`409`). |
| `/v1/models` | GET | Tiers and whether each is available right now. |
| `/v1/limits` | GET | Live limits, queue depth, and the generative tier's quota state. |
| `/v1/warmup` | POST | Renders a tiny test clip so the next real request does not pay cold-start cost. |

### `POST /v1/generate`

```json
{
  "image_url": "https://example.com/still.jpg",
  "prompt": "optional, recorded with the job",
  "duration_s": 3,
  "fps": 24,
  "width": 480,
  "height": 832,
  "motion": "push_in",
  "seed": 42,
  "tier": "auto"
}
```

- Send **exactly one** of `image_url` or `image_base64` (a `data:` URI is accepted). Neither or both
  returns `422 IMAGE_REQUIRED`.
- `tier`: `auto` (default: try generative, fall back), `generative` (same, but the intent is explicit),
  `still2motion` (deterministic only, never touches a GPU).
- `motion`: `push_in`, `pull_out`, `pan_right`, `pan_left`, `handheld` — used only by `still2motion`.
- `seed` makes the deterministic tier reproducible byte for byte.
- Send `Idempotency-Key: <your key>` so a retry returns the original job instead of a second render.

### What `degraded` means

When the request asks for generative motion and the GPU route is unavailable — quota exhausted, Space
asleep, Space error — the job still succeeds, on the deterministic renderer, and says so:

```json
{
  "status": "succeeded",
  "result": {
    "tier": "still2motion",
    "degraded": true,
    "generative_fallback": {
      "code": "GENERATIVE_FAILED",
      "message": "generative backend failed: ... You have exceeded your ZeroGPU runs limit ..."
    }
  }
}
```

`degraded: true` always means "you got the deterministic clip, not the generative one", and
`generative_fallback.message` carries the upstream reason verbatim. A caller that needs generative
output must check `result.tier` and treat anything else as a refusal, not as a result.

### Latency, measured

| Path | Observed | Where the time goes |
|---|---|---|
| Generative, first call after idle | 56.9 s | ~1 s client setup, the rest is the Space's queue and GPU allocation |
| Generative, warm | 30.8 s | same route, Space already warm |
| Deterministic, 3 s at 480x854 | 23.7 s | ~0.44 s per frame on a 0.1-CPU free instance |
| Deterministic, 1 s at 256x256 | 2.1 s | ~0.18 s per frame |

Our own overhead on the generative path is about 1 s (client + endpoint discovery, now cached for 15
minutes); the rest belongs to the Space and cannot be scheduled from here.

## Limits (real numbers)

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
