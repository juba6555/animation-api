# STATE

_Last updated: 2026-12-20 13:02 UTC._

## Current status

Persistence watch, 2026-12-20: Render logged one job-record write timeout at 2026-12-19 12:54:42 UTC.
No second PERSIST_FAILED event appeared through 2026-12-20 12:54:42 UTC in Render application logs.
A separate stats-write error at 2026-12-19 01:02:44 UTC predates that 24-hour watch. At closeout,
public health was OK with zero UTC-day or consecutive persistence failures and no degradation alert.
No known issue opened for recurrence in this window. No code, retry, hosting, or deployment change.

Maintenance, 2026-12-19 12:12 EET: 72 tests passed; secret scan clean. Public health and readiness
passed on v0.5.6 (self-test 1265 ms); limits showed an empty queue and no persistence alert. The quota
endpoint showed no active or stale override; no account or runtime changes were needed.

Render Free Tier incident, 2026-12-18/19: public health returned 502 while the dashboard still showed live.
The 20:03 EET redeploy of docs-only commit 88d0459 brought back v0.5.6 briefly; 502 recurred by 20:56.
Render confirmed a platform incident affecting free services and marked it resolved at 23:48 EET.
After one failed cold-start probe, public health returned 200 again at 00:18 EET with persistence loaded
and no alert. No second redeploy, restart, app fix, or always-on probe was used. See KNOWN_ISSUES 14.

Upscale size contract, 2026-12-18 12:39 EET (v0.5.6): the factor follows the requested output size (810x1440
-> 1.5x of the 540x960 render), a size that is not a clean multiple of the render is a 422 naming the render
resolution, and the Space's own rounding is snapped back to the requested size. Verified live on the public
URL: asked 810x1440, the Space returned 808x1440, the delivered clip is exactly 810x1440 (`space_res` and
`snapped_to` say so). One real failure surfaced and was fixed on the way: the post-upscale size check
compared against the Space's size, so every snapped clip fell back to lanczos with `upscale.ok false`
(job_57a3ea2374c64ab7) - the fallback kept the clip and said why, which is the behaviour we want.
Maintenance, 2026-12-18 12:16 EET: 72 tests green, secrets clean, `/ready` ok (ffmpeg, ffprobe, 69 GB free,
selftest 1.6 s), `/v1/quota` clean (no declared state left). Top fix this session: the upscale factor is now
derived from the requested output size instead of a fixed 2.0, so `upscale:true` can no longer return a
different size than the one asked for (v0.5.3). KNOWN_ISSUES refreshed with the 2.5d/upscale facts.
Maintenance, 2026-12-17 12:16 EET: 69 tests green, secrets scan clean, `/ready` ok (ffmpeg, ffprobe, 72 GB
free, renderer selftest 1.7 s). The two stale quota variables were deleted from the Render environment
(their window had passed at 06:18): the service now carries only `ENABLE_2P5D` and `HF_TOKEN`, and
`/v1/quota` reports `exhausted false, remaining 300, declared null, exhausted_until_unix 0`, so
`tier=generative` is accepted again on its real allowance. Live version 0.5.2, no code change this session.
Optional model upscale, 2026-12-17 (v0.5.0): `upscale: true` on tier=2.5d sends the 540x960 render to
`mushroom2508/video_upscaler` (HF Space, CPU, no key, no ZeroGPU) at factor 2.0 and delivers h264 1080x1920.
Default false; measured 40.2 s for a 2.0 s clip on one core. The Space returns mpeg4 with no audio, so the
clip is re-encoded to h264 and our audio is remuxed back. A failed upscale keeps the lanczos clip and says so.
Morning check, 2026-12-17 09:04 EET: the service is up on its own (no rebuild, no recreate) at v0.4.2,
persist clean (`failures_today 0`, `consecutive 0`, `last_ok true`), `/v1/quota` back to a full 300 s with
`exhausted false` after the daily reset, `tier_2p5d` enabled with an empty queue.

tier 2.5d is LIVE, 2026-12-16 22:05 UTC (v0.4.2):
- Render deploy `a2d3db4` built with onnxruntime + opencv-headless and both models baked in
  (`depth_small.onnx` 99,060,839 bytes, `yunet.onnx` 232,589 bytes; the build log prints them).
- First public call, `job_1651e5e9706f4253`: succeeded, 1080x1920 h264 30fps, 3.0 s, 8.5 MB,
  `gate.ok true` (corr 0.6835 / flat control 0.1231 / delta 0.5604), `upscaled true`
  (540x960 -> 1080x1920), `degraded false`, `gpu_seconds_used 0`. 93 s end to end on the free host
  (depth 27 s, render 53 s, gate 12 s).
- The tier is switched on with `ENABLE_2P5D=1` on the Render service. The station's v51 differential
  gate runs in its own process (LOCAL PATCH 5) so the peak is the render (388 MB at 540x960), not the sum.
- Renderer copy: `app/render/animate25d.py` md5 `1b349a5c84a13a4c9c2b56bcaef5423f`, upstream
  `b1f8643d6493fac2f02a16d8540b37c5` (the station's v51). `221934e8` is retired; `app/render/VERSION` says so.

tier 2.5d is built and paused, 2026-12-16 (v0.4.0):
- The tier runs end to end (route, validation, silent or narrated wav, renderer, probe) and is switched
  OFF with `ENABLE_2P5D` until the station ships v50. While off it answers `503 TIER_PAUSED` and names
  the reason; it does not pretend to judge a plate with the old metric.
- Measured memory (512 MB host): the render tree peaks at 553 MB at 1080x1920, 367 MB at 720x1280 with
  `X264_PRESET=ultrafast`. Default is 720x1280 -> 1080x1920 in one encode. The depth pass runs in its
  own process (322 MB) so the 99 MB model load never overlaps the render buffers.

Degradation is no longer silent, 2026-12-16 (v0.3.7):
- Default `tier` is `generative` (strict). A caller who wants the deterministic fallback must say
  `tier: "auto"`, and then the result carries `degraded_reason` with the code, the message, the requested
  and served tiers, and how to get generative output; the log gets a `DEGRADED_FALLBACK` warning.
- A failing Space under `generative` fails the job (`GENERATIVE_FAILED`) instead of substituting 2.5D.
- Evidence behind the change: no durable record of a degraded job exists (persistence began 2026-12-16
  08:23Z and every job since was an explicit `still2motion` test), so the count of degraded results
  before that is unrecoverable; on 2026-12-14 the allowance was refused from 07:10 EET, which means every
  `auto` call that day fell back.

Static download, 2026-12-16 (v0.3.6):
- `GET /dl/knee-app.apk` serves `app/static/knee-app.apk` (54,373 bytes, sha256 `eda3e887…`) with the
  Android media type and an attachment filename (ASCII + UTF-8 forms). Independent of the API routes.

Durable counters, 2026-12-16 (v0.3.5):
- The persist counters live in `meta/persist_stats.json` on the Hub as well as in memory: written after
  each attempt (throttled to one commit per 10 s), read at startup. `failures_today` and `last_error`
  now describe the day, not the current process — the free instance restarts often enough that a
  per-process counter would never reach the threshold.
- `alerts.persist_degraded` trips at 2 failures in a day or 3 consecutive.

Silent-failure guard, 2026-12-16 (v0.3.4):
- `/health` publishes `persist` (attempts, failures_today, consecutive_failures, last_ok, last_error)
  and `alerts.persist_degraded` (true at 3 consecutive failures or 3 in a day). Failures log at ERROR
  with the Hub's body. Lesson from v0.2.2-v0.3.3: durability failed silently for a day.

Stability + durability, 2026-12-16 (v0.3.3):
- Found in Render's log: `persist commit refused, status 400` since v0.2.2 — the Hub rejects binary
  files in a JSON commit, so clips never landed and the record failed with them. Clips are now stored
  as base64 text (`videos/<id>.mp4.b64`); verified against the real Hub end to end.
- A 3-shot x 2 s scene restarted the free instance mid-render. `/v1/shots` now caps a scene at one shot
  (`MAX_SHOTS_PER_SCENE=1`) and answers `422 TIER_TOO_HEAVY` with the manual chain recipe.
- Worker renders at `nice 10` and ffmpeg at `-threads 1` so the API keeps answering during a render.
- Open question: the restart cause (CPU starvation vs the 512 MB memory limit) is not stated in the
  log; Render shows only "instance restarted".

Scene conform fix, 2026-12-16 (v0.3.2):
- Child shots no longer inherit `output_width/height`: only the finished scene is conformed, so a scene
  is upscaled once instead of twice.
- Shot N (N>0) records `source: "frame"` and `source_ref: "<previous shot>@last"`.
- Verified the station's planned shape end to end: 3 shots x 2 s, chained, conformed once.

Conform + progress, 2026-12-16 (v0.3.1):
- Scenes come back at 1080x1920 by default: ffmpeg cover + centre crop on the CPU, `conformed` in the
  result, `upscaled: true` (a resize, not new detail). `output_width/height: 0` keeps the Space size.
- A running scene exposes `progress: {shots_done, shot_count}`.
- The declared quota state now expires on its own: after `GPU_QUOTA_EXHAUSTED_UNTIL`, the declared
  remaining is ignored, so no manual cleanup is needed tomorrow morning (the maintenance wake still
  checks it).

Scenes + quota visibility, 2026-12-16 (v0.3.0):
- `POST /v1/shots`: plate + `prompts[]` (max 8) + duration -> N shots chained by CPU frames and stitched
  by ffmpeg. Each shot is its own job; a scene that runs out of quota parks and resumes at the failed
  shot without regenerating the finished ones.
- `GET /v1/quota` and a `quota` block in every 202: `exhausted`, `remaining_s`, budgets 300/120 s,
  `runs_used_today`. `tier=generative` is refused with `503 GPU_QUOTA_EXHAUSTED` before any Space call
  when the allowance is gone.
- Operator-declared quota state lives in `GPU_QUOTA_EXHAUSTED_UNTIL` / `GPU_QUOTA_REMAINING_S` (HF has no
  quota API). Clear both when the allowance resets.

Durability, 2026-12-16 (v0.2.2):
- A finished job is committed to the private Hub dataset `Juba6555/animation-api-jobs` (record JSON +
  mp4). `GET /v1/jobs/{id}`, `/video` and `/frame` fall back to it after a restart, so a job no longer
  disappears when the free instance reboots.
- The Hub's old upload endpoint is retired; writes use `POST /api/datasets/{repo}/commit/main` with
  base64 files (verified against the live Hub).

Shot chaining, 2026-12-16 (v0.2.1):
- `POST /v1/jobs/{id}/frame` -> base64 PNG of any frame (default: the last one), pulled by ffmpeg on
  our CPU (`engine: "local"`), so a hand-off costs no GPU. `engine: "space"` uses `/extract_frame`.
- `POST /v1/generate` accepts `from_job` + `from_timestamp_s` instead of an image, so clip N+1 starts
  from clip N's last frame. Exclusive with `image_url`/`image_base64`.
- Decided: the station has first claim on the ZeroGPU allowance; camera moves stay on `still2motion`;
  the generative tier is kept for shots with performance in them.

Real Space call, 2026-12-16 (v0.2.0):
- `app/render/generative.py` now pins `/generate_video` on the primary Space and the backup, with the
  parameters read from each Space's `view_api` (the names in the brief, `image`/`inference_steps`, are
  not what the Space declares: it is `input_image` and `steps`).
- Live proof on a real plate, primary Space, 3 s, seed 1234: 480x832 h264, 49 frames, 3.062 s,
  347,480 bytes, **15.0 s wall** (`/downloads/api_gen_proof_commander.mp4`, frames checked: the head
  turns, the face stays consistent).
- Quota: 5 min of ZeroGPU a day, ~57 s per 3.5 s clip, ~5 clips, shared with the station. A refusal is
  `QuotaExhausted` -> backup Space tried once -> `auto` degrades with `GPU_QUOTA_EXHAUSTED`, strict
  `generative` parks the job (`waiting_for: gpu_quota`) and the requeue loop retries it.

**v0.3.7.** Public base URL: https://animation-api-07sq.onrender.com

Maintenance session 2026-12-15 11:00 EET (09:00 UTC), no generative call made:
- Checks: pytest 38 passed, `check_secrets.py` clean, `/health` 200 `0.1.2`, `/ready` 200 (selftest
  1597 ms, disk 68 GB free), `/v1/limits` 200, CI green on `7b94f6dc` including the 08:00 UTC scheduled
  probe (which now runs deterministic, so it spent no run).
- Top item from ROADMAP #2 (speed): grain generation was the biggest per-frame Python cost, so v0.1.3
  cropped grain from a pre-drawn pool. Local microbenchmark said -27% at 720p, but the **live** job was
  slower and much heavier: 480x854 3 s seed 11 went 24,415 ms / 151,006 bytes (v0.1.2) →
  **29,419 ms / 489,611 bytes (v0.1.3)**. Reverted in v0.1.4 and redeployed. Rule for this renderer:
  judge speed work by the live end-to-end number only; x264 on 0.1 vCPU dominates the Python side.
- v0.1.4 deployed and verified live (`c5cc3f5f06`): `/health` `0.1.4`, and the same probe job now returns
  **151,006 bytes, sha256 `e3954695…`** (byte-identical to v0.1.2) in 25,290 ms. Baseline restored.
- Still open from ROADMAP #2: the encoder is the real cost. A useful next experiment is encoder settings
  (preset/CRF/tune) measured on the live host, not more numpy work.

Quota unit corrected (2026-12-15 06:30 UTC, docs + API, no generative call made):
- The station measured the account's free ZeroGPU allowance in **runs**: 4 runs completed, the 5th
  refused, ~12-15 s booked per run. Real capacity is **~4-5 runs per day for the whole account**, not
  the "~300 GPU-seconds/day" written on 2026-12-14. Every doc that repeated the wrong unit was fixed
  (README, ARCHITECTURE, KNOWN_ISSUES, API_SPEC, CHANGELOG).
- `/v1/limits` now reports `quota_model: "runs per day, not GPU-seconds"`, `quota_unit`,
  `runs_per_day_measured {low, high, measured_by}`, `runs_used_today`, `runs_remaining`,
  `runs_counted_from`, `shared_with`. `runs_used_today` comes from a new `gpu_runs` table that records
  every generative attempt; it can only see this service, so `runs_remaining` is an upper bound.
- Quota-blocked requests no longer pay a doomed round trip: the runner checks the circuit breaker first,
  records no run, and the degraded result says `no run was spent`.
- pytest 37 passed (3 new), secrets scan clean. No generation attempted: the day's runs stay with the station.

Deployed and verified live (2026-12-15 06:34 UTC):
- Render deploy `dep-dcgdu6afngtc73e22ch0` from commit `06d00be3` succeeded; `/health` → `0.1.2`,
  `/v1/limits` returns the new run fields (`runs_used_today: 0`, `runs_remaining: 4` on the fresh instance).
- The post-deploy smoke test exposed a real bug: `scripts/smoke_test.py` sent no `tier`, so the
  **6-hourly CI probe was asking for a generative run every cycle**. On the first run after the deploy it
  attempted one and was refused with `You have exceeded your ZeroGPU runs limit` (so it spent nothing:
  the station had already used the day's allowance). Fixed in v0.1.2: the probe asks for
  `tier=still2motion`, `--generative` opts in, and a ZeroGPU refusal is recorded as `refused` and
  excluded from `runs_used_today`.
- Redeployed twice more the same session: `a578bdf5dc` (probe deterministic + refusals excluded) and
  `11fe801173` (the runs-quota contract now also lives in the OpenAPI description, so `/docs` and
  `/openapi.json` show it). Live check after the last deploy: `/health` `0.1.2`, `/openapi.json`
  description present, `/v1/limits` → `runs_used_today: 0`, `runs_remaining: 4`, and a deterministic
  smoke run returned a 151,006-byte MP4 with `degraded: false` in 24.5 s.
- That smoke run also produced a real deterministic clip through the public API: job
  `job_db74302164dd48bd`, 151,006 bytes, `GET /v1/jobs/.../video` 200 in 30.9 s. `degraded: true`
  with the refusal message, which is the documented contract.

Maintenance session 2026-12-14 12:12 EET (10:12 UTC):
- pytest 34 passed, `check_secrets.py` clean, `/health` 200.
- Generative retry with the Kemet plate on `Saravutw/WAN2.2_I2V_LIGHTNING_4-8step_custom`:
  refused again at 12:12 EET with `You have exceeded your ZeroGPU runs limit. Subscribe to Hugging
  Face PRO to get 40 min of ZeroGPU quota a day`. The free allowance is still spent.
- Free-credit route that does work today: **FLUX 3.1 Video in FLUX Studio** on the channel account.
  Produced one real 5 s 9:16 720p clip from the `ep15_s04_sitdown` plate for 30 credits (balance
  2121/2500), ready in under 45 s, 3.41 MB mp4, stored in the account's Studio library.
  It is not reachable from the public API (browser-only, session-authenticated asset URL).
- Conclusion for the contract: the API's generative tier works mechanically and falls back honestly,
  but real generative output needs either the daily ZeroGPU reset or an API key for a provider with
  free credit. FLUX Studio remains the manual free path.

Earlier verification round (2026-12-14 00:48 UTC):
- CI green on the latest commit `0005005d` (three consecutive green runs).
- `scripts/smoke_test.py https://animation-api-07sq.onrender.com`: `/health` 200, `/ready` 200,
  `/v1/limits` 200, `/v1/models` 200, `POST /v1/generate` 202 → job succeeded in 25.1 s,
  `GET .../video` 200, 151,006 bytes, ffprobe h264 480×854, 54 frames, 3.000 s.
- Repo variable `API_BASE` is set to the live URL, so the 6-hourly uptime probe runs against it.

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

## Generative backend measurements (2026-12-14)

| Case | Result |
|---|---|
| Anonymous call to a public ZeroGPU Space (`Upsampler/wan-2-2-14b-image-to-video`) | refused: `AppError: You have exceeded your ZeroGPU runs limit. Authenticate with a Hugging Face token for more quota - https://huggingface.co/settings/tokens` |
| `AST-1320/Wan-2.2-14B-Image-to-Video-Lightning` (fast, non-streaming) | endpoint answers in ~1 s but returns UI updates (`{'__type__': 'update'}, ..., 0`), not a video file path: not usable as an API |
| Call with the account token | **not run at all**, on purpose: the quota is charged per token, so it would spend the Kemet station's ~300 GPU-seconds/day |
| CPU-basic Space `waloneai/SDXT-Image-To-Video` (not on ZeroGPU, no token), two attempts with `duration=2`, `fps=6` | no result within ~3.5 minutes total; killed both times |

Decision update (2026-12-14 07:10 EET, after the operator reopened the original brief): the generative tier is
**required by the contract**, so it is enabled again by default (`GENERATIVE_ENABLED=true`) with
`still2motion` as the guaranteed fallback, and a fast-skip when the account's ZeroGPU quota is exhausted.

Measured at 07:10 EET with the Kemet plate `ep15_s04_sitdown` and the account token:

- `Saravutw/WAN2.2_I2V_LIGHTNING_4-8step_custom` (ZeroGPU, `/generate_video`, params:
  input_image, last_image, prompt, steps, duration_seconds, seed, ...) answered immediately with
  `AppError: You have exceeded your ZeroGPU runs limit. Subscribe to Hugging Face PRO to get 40 min of
  ZeroGPU quota a day - https://huggingface.co/subscribe/pro?from=ZeroGPU`.
- So the account's free daily ZeroGPU allowance is spent (the production station used it earlier today).
  Nothing generative can run until it resets; PRO is $9/month and the zero-spend rule forbids it.
- `Wan-AI/Wan2.1` (the official Space) is in `RUNTIME_ERROR` right now, so the Wan2.1 + Pixar LoRA route
  has no working host at this moment either.

Deployment state after this change (verified live, 2026-12-14 05:16 UTC):
- Render service rebuilt with `HF_TOKEN` in its environment (the account's fine-grained token), so the
  public API now makes *authenticated* Space calls, not anonymous ones. The live error changed from
  "Authenticate with a Hugging Face token" to the PRO quota message, which proves the token is wired.
- `POST /v1/generate` with `tier=generative` and the Kemet plate returned a clip in 9.5 s through the
  fallback, and `/v1/limits` then reported `quota.blocked=true` with that message. Nothing fails silently.
- `generative_space` reports `available: true` on a fresh instance and flips to `false` once the quota
  refusal is recorded, for 6 hours.
- A degraded job now says so in its own result: `degraded: true` plus
  `generative_fallback: {code, message}` carrying the Space's exact refusal, so a caller never has to
  guess whether it got generative motion or the deterministic fallback. Verified live 05:18 UTC
  (job succeeded in 6.5 s, tier still2motion, degraded true).

What the code does about it: `app/render/generative.py` remembers the quota refusal for 6 hours and skips
the Space round trip, `/v1/limits` reports `quota.blocked`, and every request still returns a clip via
`still2motion` instead of failing. `GENERATIVE_ENABLED=false` by default; the code path exists
(`app/render/generative.py`, runtime endpoint discovery, primary + backup Space, timeouts) and falls back
to the deterministic renderer on any failure. Two tests cover both branches with a mocked Space.

## Maintenance session close-out (2026-12-14 12:20 EET)

- v0.1.1 deployed and live (`/health` → `0.1.1`); 34 tests green; secrets scan clean; CI green.
- One real generative clip produced through FLUX 3.1 Video (see `RECIPE_FLUX31_VIDEO.md`): 5.04 s,
  704×1280, 24 fps, 121 frames, 3.41 MB, AAC audio, 30 credits, balance 2,121.
  Verdict from the operator: identity held, head turn real, but the forearm jumps between ~2 s and ~3 s,
  so the clip is a test, not episode material. Next clip: face plate, head turn only, arms named as static.
- The public API still cannot serve generative output: the ZeroGPU allowance was still exhausted at
  12:12 EET. FLUX Studio is a browser-only, per-clip manual route with ~70 clips of credit left.
- Clip 2 (face plate `ep22_s11_commander`, prompt "slow head turn to the right then back to camera,
  hands not visible, no arms, no body movement"): 5.04 s, 704×1280, 24 fps, 121 frames, 4.70 MB,
  32.5 credits, balance 2,089. No hands or arms entered frame; identity held. This is the pattern for
  talking-head shots.

## CI incident (2026-12-14 12:25 EET)

CI went red on commit `63888de7`: `test_generate_end_to_end` expected 128×128 but got 640, and
`test_deterministic_seed` hit `KeyError: 'sha256'`. Cause: with `GENERATIVE_ENABLED` defaulting to true,
the test suite had network access on the runner, called an anonymous public Space, and got a real
640×640 video back — so the "deterministic renderer" assertions ran against a generative result.
Fix: `tests/conftest.py` sets `GENERATIVE_ENABLED=false`; the generative branches are exercised only
through mocked tests. Lesson: tests must never depend on the network.

## North-star goal (from the operator, 2026-12-14)

The public API must produce a real generative clip from a face plate with no human in the loop.
Current gap: the API serves 2.5D itself; the generative path is either a public Space gated by the
account's ZeroGPU quota or a manual FLUX Studio session. First move: try a BFL API key (see ROADMAP).

## MILESTONE: the public API returned a generative clip (2026-12-15 02:25 EET)

The ZeroGPU allowance reset overnight, and the deployed API served a real generative clip with no human
in the loop:

- `POST https://animation-api-07sq.onrender.com/v1/generate` with `tier=generative`, the Kemet plate
  `ep15_s04_sitdown`, 3 s, 480×832, prompt "the seated workers breathe and glance toward the gate...".
- Job `job_8e77911cf20e41df`: `succeeded`, **tier `generative`**, Space
  `Saravutw/WAN2.2_I2V_LIGHTNING_4-8step_custom`, end to end **56.9 s**, video 288,332 bytes,
  ffprobe h264 480×832, 49 frames, 3.06 s.
- A direct call to the same Space from this box took 22.7 s and returned 255,354 bytes (480x832, 49
  frames), so the extra ~34 s is queue + API overhead, not rendering.
- Quota spent: roughly 50-60 GPU-seconds of the account's ~300/day (a 5 s 480p Wan clip measures
  82-105 s, so a 3 s clip is proportionally less).

Second clip, same route, a **face plate** (`ep22_s11_commander`, 3 s, 480x832, "slow head turn to the
right then back to camera, subtle breathing, no arm movement"): `succeeded`, `tier: generative`,
30.8 s end to end, 465,783 bytes, h264 480x832, 49 frames, 3.06 s. Identity held, no distortion; motion
is subtler than the FLUX 3.1 clips because the Space runs 4 steps to save quota.

This closes the north-star gap that was open yesterday: the API can now produce generative output
itself. What it does not change: the quota is small and shared with the production station, so the
generative tier is best-effort and still falls back to the deterministic renderer.

## Not our Space (2026-12-14 16:39 EET)

`huggingface.co/spaces/juba65555/pixar-video-tool` is **not this project**. Facts from the Hub API:
static SDK, 4 files (README, index.html, style.css, .gitattributes), created 2026-12-14T14:33Z, no API,
no hardware. This project's only Space attempt returned `402 Payment Required` at 02:32Z the same day,
and the deployment lives on Render. The Space's README points at `github.com/juba65555/pixar-video-tool`,
which returns 404; this account has exactly one repository, `juba6555/animation-api`.

## Latency work (2026-12-15 02:30 EET, no quota spent)

Measured the generative path's own overhead with the Space client only (no generation, no GPU):
client init **0.84 s**, `view_api` discovery **0.00 s** (cached by the library), endpoint pick **0.00 s**.
So of the 56.9 s first call vs 30.8 s warm call, roughly **1 s is ours** and the rest is the Space's
queue and GPU allocation, which we cannot schedule from here.

Change shipped: the Space client and its discovered endpoint are cached per (space, token) for 15
minutes, so every call after the first skips the 0.8 s setup. Cache is dropped on any error.

## Next step (v0.3.0, 2026-12-16)

1. **Tomorrow morning, before any generative work:** the allowance resets ~06:18 EET (unix 1797481080).
   Clear `GPU_QUOTA_EXHAUSTED_UNTIL` and `GPU_QUOTA_REMAINING_S` in Render's Environment and redeploy,
   otherwise `tier=generative` keeps answering `503 GPU_QUOTA_EXHAUSTED`.
2. The station's daily agent has the `/v1/shots` documentation; the first real scene it runs is the
   proof that matters (parking/resume mid-scene has only been unit-tested, not yet seen live).
3. Not done, in rough value order: a conform step (upscale/reframe the Space's 480x832 output to the
   episode's 1080x1920, CPU only), audio, and a scene-level progress field (`shots_done / shot_count`)
   on the job view while it runs.
4. Keep-warm during working hours is still unbuilt; the 6-hourly CI probe is the only pinger.

## Decisions log

- 2026-12-14: tier `still2motion` (deterministic CPU animation) is the only enabled tier. The generative
  GPU tier is refused with `503 GPU_TIER_DISABLED` because the account's free GPU allowance is reserved
  for the Kemet production station.
- 2026-12-15: that allowance is counted in **runs, not GPU-seconds** (~4-5 runs/day, measured by the
  station). The API documents and reports it in runs; `runs_remaining` is an upper bound because the
  station's runs are invisible from here.
- 2026-12-14: async contract (POST returns `job_id`) kept even though a single instance could render inline,
  because the contract must survive the move to a slower or serverless host.
- 2026-12-14: no secrets in code; tokens live only in the agent's environment files.
