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

**Generative motion is on by default, and it depends on a free GPU quota that runs out.** The allowance
is counted in **runs, not GPU-seconds**: measured on 2026-12-15, the whole account gets about **4-5
generative runs a day**, shared with the operator's production station (details under
[Limits](#limits-real-numbers)). The API first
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
- Calling it with this account's token spends the account's own ZeroGPU allowance: **~4-5 runs per
  day for the whole account** (measured 2026-12-15: 4 runs completed, the 5th refused), which is the
  budget the operator's production station runs on. The allowance is metered in runs and charged per
  token, not per Space.

So `tier=generative` exists in the contract but is off by default: it is an operator-only switch
(`GENERATIVE_ENABLED=true`) and, when on, still falls back to the deterministic renderer if the Space
fails. `/v1/models` and `/v1/limits` say all of this in machine-readable form.

## API reference

The precise contract - every endpoint, field, error code and limit, checked against the live service on
2026-12-28 - is in [API.md](API.md). The machine-readable copy is [API_SPEC.yaml](API_SPEC.yaml).

| Endpoint | Method | What it does |
|---|---|---|
| `/health` | GET | Process alive, plus a `persist` block (durable-record attempts, failures today, consecutive failures, last error) and `alerts.persist_degraded`. Always 200 while the app runs. |
| `/ready` | GET | ffmpeg and ffprobe present, disk above the floor, renderer self-test passed. 200 or 503 with `problems[]`. |
| `/v1/generate` | POST | Accepts the job, returns `202` with `job_id` and `status_url`. `202` is not "done": poll. |
| `/v1/jobs/{job_id}` | GET | Job state: `queued`, `running`, `succeeded`, `failed`, `canceled`, plus `result` or `error`. |
| `/v1/jobs/{job_id}/video` | GET | The MP4. `409 JOB_NOT_READY` while the job is running, `410 JOB_EXPIRED` after retention. |
| `/v1/jobs/{job_id}/frame` | POST | One frame of a finished clip, as base64 PNG. `engine: "local"` (default) uses ffmpeg on our CPU: no GPU, no quota. `engine: "space"` uses the Space's `/extract_frame`. |
| `/v1/jobs/{job_id}` | DELETE | Cancels a queued job. A running render cannot be canceled (`409`). |
| `/v1/shots` | POST | A scene of shots in one call. This deployment allows 1 shot per scene (`422 TIER_TOO_HEAVY` for more), so a longer scene is chained by the caller. |
| `/v1/models` | GET | Tiers and whether each is available right now. |
| `/v1/limits` | GET | Live limits, queue depth, and the generative tier's quota state. |
| `/v1/quota` | GET | Quota snapshot: GPU-seconds remaining and generative runs left today. |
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
- `tier`: **`generative` is the default.** It means real generated motion, or a clear failure
  (`503 GPU_QUOTA_EXHAUSTED`, or a job that parks until the allowance resets) — never a quieter clip.
  `auto` is an explicit opt-in to the deterministic fallback, and anything it returns is marked
  `degraded` with a reason. `still2motion` is CPU only and never touches a GPU. `2.5d` is the CPU depth-parallax renderer (one
  plate, a depth map, a mouth that follows narration) and never touches the GPU allowance either. `gpu`
  is refused with `503 GPU_TIER_DISABLED` on this deployment.
- `motion`: `push_in`, `pull_out`, `pan_right`, `pan_left`, `handheld` — used only by `still2motion`.
- `seed` makes the deterministic tier reproducible byte for byte.
- Send `Idempotency-Key: <your key>` so a retry returns the original job instead of a second render.

### Scenes: many shots in one call

> **This deployment allows 1 shot per scene** (`MAX_SHOTS_PER_SCENE=1`): asking for more returns
> `422 TIER_TOO_HEAVY` before any render. Build a longer scene by chaining `POST /v1/jobs/{id}/frame`
> into `from_job`.

`POST /v1/shots` builds a whole scene from one plate and a list of prompts. Each shot is a normal job
(so each one is inspectable, downloadable and durable on its own), the hand-off between shots is a frame
pulled by ffmpeg on our CPU, and the final stitch is ffmpeg too. The only GPU time spent is the shot
generations themselves.

```bash
curl -X POST $BASE/v1/shots -H 'Content-Type: application/json' -d '{
  "image_base64": "<plate>",
  "prompts": ["he lifts his eyes from the scroll", "he turns toward the door", "he steps into the light"],
  "duration_s": 3,
  "tier": "generative",
  "seed": 1200
}'
# 202
# {"job_id":"job_...","status":"queued","kind":"scene","shot_count":3,
#  "status_url":".../v1/jobs/job_...","video_url":null,
#  "quota":{"exhausted":false,"remaining_s":103.4,"daily_budget_s":300,...}}
```

Poll `status_url`; the finished scene carries everything:

```json
{
  "status": "succeeded",
  "result": {
    "kind": "scene",
    "shot_count": 3,
    "shots": [{"index": 0, "job_id": "job_...", "duration_s": 3.06, "bytes": 207547, "tier": "generative"}, ...],
    "stitch": "copy",
    "duration_s": 9.2,
    "video_url": ".../v1/jobs/job_.../video",
    "quota": {"exhausted": false, "remaining_s": 103.4}
  }
}
```

Parameters:

| Field | Meaning |
|---|---|
| `image_url` / `image_base64` / `from_job` | The plate for shot 1. Exactly one. `from_job` starts the scene on a frame of an earlier clip. |
| `prompts[]` | One prompt per shot, in order (max 8). |
| `shots[]` | Or per-shot objects: `{prompt, duration_s, seed}`. |
| `duration_s` | Default length of each shot (1-8 s). A 9-12 s scene is 3-4 shots of 3 s. |
| `tier` | `generative` (default, strict), `auto`, `still2motion`. Applies to every shot. |
| `seed` | Base seed; shot *i* uses `seed + i` unless it names its own. |
| `stitch` | `true` (default) joins the shots into one clip; `false` keeps only the first shot as the scene file and lists every shot separately. |
| `output_width` / `output_height` | Delivery size, default **1080x1920**. The scene is scaled to cover and centre-cropped (never stretched) on the CPU. Send `0` for both to keep the Space's own size. |

A running scene reports where it is:

```json
{"status": "running", "progress": {"shots_done": 1, "shot_count": 3}, "poll_after_s": 2}
```

Scene rules:

- Shots run one after another, because shot N+1 starts on shot N's last frame. A 3-shot scene of 3 s
  clips is roughly three clip generations end to end.
- If the allowance runs out mid-scene the scene **parks** (`waiting_for: "gpu_quota"`) and resumes at the
  shot that failed: the shots already made are reused, not regenerated.
- If a shot fails outright the scene fails with `error.shot_index` and `error.shots_done`.
- The hand-off frame is CPU work, so a join never costs GPU time.

### Chaining shots (frame hand-off)

A sequence is built one clip at a time: take the last frame of clip N and feed it to clip N+1, so the
face, the light and the framing carry over without a new generation.

```bash
# 1) one clip
curl -X POST $BASE/v1/generate -H 'Content-Type: application/json' \
  -d '{"image_base64":"...","duration_s":3,"tier":"generative"}'

# 2) its last frame (ffmpeg on our CPU: no GPU, no quota)
curl -X POST $BASE/v1/jobs/<job_id>/frame -H 'Content-Type: application/json' -d '{}'
# -> {"job_id":"...","timestamp_s":null,"engine":"local","media_type":"image/png",
#     "bytes":42350,"image_base64":"...","next_step":{"chain":{"from_job":"<job_id>"}}}

# 3) the next shot, seeded by that frame
curl -X POST $BASE/v1/generate -H 'Content-Type: application/json' \
  -d '{"from_job":"<job_id>","from_timestamp_s":2.9,"prompt":"he turns toward the door","duration_s":3,"tier":"generative"}'
```

- `from_job` is exclusive with `image_url`/`image_base64`: exactly one image source per request.
- `from_timestamp_s` picks the moment; omit it for the last frame, which is the usual hand-off.
- `engine: "space"` on the frame endpoint calls the Space's own `/extract_frame` instead of ffmpeg. It
  gives the same frame and queues on ZeroGPU, so ffmpeg is the default.
- A chained job reports `params.source: "frame"` and `params.source_ref: "<job_id>@<time>"`, so a
  sequence stays traceable.

### Delivery size (conform)

The Space renders 480x832; a channel master is 1080x1920. `/v1/shots` conforms the finished scene by
default, and `/v1/generate` does it when you send `output_width`/`output_height`:

- scale to **cover** the target, then **centre-crop** the excess. Never stretched: 480x832 (0.577) to
  1080x1920 (0.5625) loses 28 px of width and no shape at all.
- CPU work (ffmpeg), no GPU, no quota. The result says what happened:
  `"conformed": {"width": 1080, "height": 1920, "mode": "cover_center_crop", "upscaled": true}`.
- It is an **upscale**: the file meets the delivery spec, it does not add detail the Space did not
  render. `upscaled: true` says so in every result.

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

`degraded: true` always means "you got the deterministic clip, not the generative one". It can only
happen when the caller sent `tier: "auto"` — the default `generative` fails or waits instead. A degraded
result carries `degraded_reason`, which says what happened and what to do about it:

```json
"degraded_reason": {
  "code": "GPU_QUOTA_EXHAUSTED",
  "message": "the free ZeroGPU allowance is spent; served the deterministic clip instead. ...",
  "requested_tier": "auto",
  "served_tier": "still2motion",
  "how_to_get_generative": "retry after the allowance resets, or send tier=generative to fail loudly instead"
}
```

Every degraded result also writes a `DEGRADED_FALLBACK` warning to the service log with the job id and
the reason code, so a fallback is never silent on either side.

### Latency, measured

| Path | Observed | Where the time goes |
|---|---|---|
| Generative, first call after idle | 56.9 s | ~1 s client setup, the rest is the Space's queue and GPU allocation |
| Generative, warm | 30.8 s | same route, Space already warm |
| Deterministic, 3 s at 480x854 | 23.7 s | ~0.44 s per frame on a 0.1-CPU free instance |
| Deterministic, 1 s at 256x256 | 2.1 s | ~0.18 s per frame |

Our own overhead on the generative path is about 1 s (client + endpoint discovery, now cached for 15
minutes); the rest belongs to the Space and cannot be scheduled from here.

## The generative tier: the real Space call

`tier: "generative"` calls a public Hugging Face Space that runs Wan 2.2 image-to-video on ZeroGPU.
The endpoint and parameter names below were read from each Space's own API (`view_api`), and they are
pinned in `app/render/generative.py` so an upstream rename fails loudly instead of sending wrong
arguments.

| Order | Space | Licence | Hardware |
|---|---|---|---|
| 1 (primary) | `Saravutw/WAN2.2_I2V_LIGHTNING_4-8step_custom` | apache-2.0 | ZeroGPU `zero-a10g` |
| 2 (backup) | `AST-1320/Wan-2.2-14B-Image-to-Video-Lightning` | apache-2.0 | ZeroGPU `zero-a10g` |

Primary call, exactly as the Space declares it:

```
POST /generate_video
  input_image (image) · last_image (image, optional) · prompt (text)
  steps (slider, 1-10, default 4) · negative_prompt (text)
  duration_seconds (slider, 0.5-10, default 3.5)
  guidance_scale · guidance_scale_2 · seed · randomize_seed
  quality (slider, 1-10, default 5) · scheduler ('UniPCMultistep')
  flow_shift · frame_multiplier · safe_mode · video_component
  -> (video, download file, actual seed)
```

The API sends `steps`, `quality`, `duration_seconds`, `prompt`, `seed` (with `randomize_seed=false` so a
call is reproducible) and `video_component=true`, and fills only the parameters the Space actually
declares. `/extract_frame(video_path, timestamp)` exists on both Spaces and returns a frame; it is what
makes chained shots possible (last frame of one clip becomes the first frame of the next).

**What the generative tier does not honour:** `width`, `height`, `fps` and `motion`. The Space decides
the frame size and rate from its own model (a 3 s request came back 480x832 at 16 fps). Those fields
still apply to `still2motion`.

**Quota.** ZeroGPU gives this account **300 GPU-seconds a day** signed in (**120 s** without signing in,
and anonymous runs are not charged to this account), reset 24 hours after first use. The platform also
caps the number of runs per day, so it can refuse with "daily limit reached" while seconds remain. A 3.5 s
clip books about 57 s, so a day is roughly **five clips**, shared with the operator's production
station. When it is gone every Space answers with `You have exceeded your ZeroGPU quota`; the API
records it, tries the backup Space once, and then either degrades or queues depending on the tier:

| `tier` | When the allowance is gone |
|---|---|
| `auto` (default) | Returns the deterministic clip with `result.degraded: true` and `result.generative_fallback.code: "GPU_QUOTA_EXHAUSTED"`. Never a silent substitution. |
| `generative` (strict) | Parks the job: `status: "queued"`, `waiting_for: "gpu_quota"`, `waiting_until: <ISO time>`, `poll_after_s: 60`. It is retried automatically when the wait expires, and fails with `GPU_QUOTA_EXHAUSTED` after `GPU_QUOTA_MAX_WAIT_S` (24 h). |
| `still2motion` | Never touches a GPU. |

`GET /v1/quota` returns the same numbers on their own, and every `202` from `/v1/generate` and
`/v1/shots` carries a `quota` block, so a caller knows before it starts:

```json
{"exhausted": true, "remaining_s": 103.4, "daily_budget_s": 300, "anonymous_budget_s": 120,
 "runs_used_today": 2, "exhausted_until_unix": 1797484680, "counted_from": "..."}
```

When `exhausted` is true, `tier=generative` is refused immediately with `503 GPU_QUOTA_EXHAUSTED` and the
quota block in `details` — the request never reaches a Space. `tier=auto` still returns a clip: it skips
the generative attempt entirely and renders deterministically.

A refused call spends nothing, so a parked job does not consume the allowance it is waiting for.

## Limits (real numbers)

These are the values the running service returns, not a plan. `/v1/limits` is the machine-readable copy.

| Limit | Value | Notes |
|---|---|---|
| Duration | 1-8 s | `MIN_DURATION_S` / `MAX_DURATION_S` |
| FPS | 12-30 | default 24 |
| Frame size | 128 px min side, 1280x1280 max | `MIN_SIDE`, `MAX_WIDTH`, `MAX_HEIGHT` |
| Image upload | 12 MB | `MAX_IMAGE_BYTES` |
| Rate limit | 30 requests/hour per client IP, burst 5 | `RATE_LIMIT_PER_HOUR`, `RATE_LIMIT_BURST` |
| Queue | 20 jobs | full queue returns `429 QUEUE_FULL` |
| Retention | video 1 h, job row 24 h | download promptly |
| Deterministic render | 2-15 s for 5 s at 720x1280 | 0.1-CPU free instance, ~0.44 s/frame at 480x854 |
| Generative runs | **~4-5 runs/day for the whole account** | shared with the operator's Kemet station |

### The generative quota is counted in runs, not GPU-seconds

Measured on 2026-12-15 by the operator's production station: 4 image-to-video runs completed and the
5th was refused with `You have exceeded your ZeroGPU runs limit`. Each run is one clip (roughly 12-15 s
of GPU time booked per run, but the allowance is metered per run, not per second). So the honest
capacity is **4-5 generative clips a day for the entire Hugging Face account**, and the station and
this API draw from the same pool.

`/v1/limits` reports it:

```json
{
  "tier_generative": {
    "available": true,
    "quota_model": "runs per day, not GPU-seconds",
    "quota_unit": "one run = one image-to-video generation started on a ZeroGPU Space",
    "runs_per_day_measured": {"low": 4, "high": 5, "measured_by": "the operator's production station on 2026-12-15: 4 runs completed, the 5th was refused"},
    "runs_used_today": 2,
    "runs_remaining": 2,
    "shared_with": "the operator's Kemet production station (same Hugging Face account and token)"
  }
}
```

`runs_used_today` counts only the runs **this API** started since 00:00 UTC. The station's runs are not
visible from here, so `runs_remaining` is an **upper bound**: if the station already spent the day's
allowance, a request still comes back with a degraded clip carrying the refusal reason. A call that is
skipped because the quota is already known to be gone spends no run, and its `generative_fallback`
message says so.

## Errors

Every `/v1` failure is JSON: `{"error": {"code", "message", "request_id", "details"}}`.
Stable codes: `INVALID_INPUT`, `IMAGE_REQUIRED`, `IMAGE_TOO_LARGE`, `IMAGE_UNSUPPORTED`,
`IMAGE_FETCH_FAILED`, `RATE_LIMITED`, `QUEUE_FULL`, `JOB_NOT_FOUND`, `JOB_EXPIRED`,
`JOB_NOT_READY`, `JOB_CANCELED`, `GPU_TIER_DISABLED`, `GPU_QUOTA_EXHAUSTED`, `TIER_TOO_HEAVY`,
`TIER_PAUSED`, `PLATE_TOO_SMALL`, `PLATE_WRONG_ASPECT`, `PLATE_UNREADABLE`, `PLATE_FLAT_SHOT`,
`GENERATIVE_FAILED`, `RENDER_FAILED`, `TIMEOUT`, `NOT_FOUND`, `METHOD_NOT_ALLOWED`, `INTERNAL`.
API errors never return HTML. The full catalog with HTTP status and which codes were checked live is in
[API.md](API.md#errors).

## Results survive a restart

The free host's disk is ephemeral: a restart or a redeploy wipes the job store and the clips. So every
finished job is also written to a private Hugging Face dataset repo (`PERSIST_REPO`, default
`Juba6555/animation-api-jobs`): a small JSON record plus the mp4.

- `GET /v1/jobs/{id}` answers `200` after a restart, from that record.
- `GET /v1/jobs/{id}/video` restores the clip to local disk on demand and serves it.
- `POST /v1/jobs/{id}/frame` works after a restart too (the clip is restored first).
- Writes happen in a background thread after a job finishes, so a slow Hub never delays a render. If the
  Hub is unreachable the job still completes; only durability is lost, and it is logged as
  `PERSIST_FAILED`.
- `PERSIST_ENABLED=false` turns it off (tests run that way). Clips above 8 MB are not uploaded.
- The durability counters themselves (`meta/persist_stats.json`, plain text) are kept in the same repo,
  written after every attempt and read at startup, so `/health` reports the day rather than the current
  process. `alerts.persist_degraded` trips at two failures in a day or three consecutive.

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
