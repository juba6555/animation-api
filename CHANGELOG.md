# Changelog

## v0.5.3 — 2026-12-18 (upscale factor follows the requested size; docs catch up)

- **The upscale factor is derived from `output_width`/`output_height`**, not hardcoded at 2.0. A caller who
  asks for 720x1280 with `upscale:true` now gets 720x1280 (a clean 1.33x of the 540x960 render) instead of
  a silent 1080x1920. A size that is not a whole multiple of the render's aspect is a 422 that names the
  render resolution; a factor outside the model's 1.1-4.0 range is a 422 that names the factor.
- `KNOWN_ISSUES` catches up with reality: the 540x960 render, the measured upscale cost, the Space's mpeg4
  output, and the libx264 thread-pool OOM of 2026-12-17 written down as the high-severity incident it was.
- **The Space rounds the upscale to an even width**: a 1.5x request for 810x1440 came back 808x1440. The
  remux now scales to the exact requested size when it is off, and `result.upscale` reports `space_res`
  and `snapped_to` so the two numbers are both visible. Verified live: asked 810x1440, the Space
  returned 808x1440, the delivered clip is exactly 810x1440.
- 72 tests (2 new for the factor rule).

## v0.5.0 — 2026-12-17 (optional model upscale for 2.5d, off by default)

- `POST /v1/generate` takes `upscale: true` for `tier=2.5d`. The render then stays at 540x960 (no lanczos
  scale in the encode) and a real model on a public HF Space (`mushroom2508/video_upscaler`, cpu-basic, no
  key, no ZeroGPU quota) turns it into 1080x1920 at factor 2.0.
- **Default is false** and `/v1/limits` says so: `upscale_available`, `upscale_default: false`, plus a note
  with the measured cost. Asking for it on any other tier is a 422, not a silent no-op.
- Measured 2026-12-17 on one core: a 2.0 s clip took **40.2 s** end to end (upload + Space + download +
  re-encode). The contract quotes ~13 s per second of video; plan for ~20 s per second on the free host.
- The Space returns **mpeg4 with no audio track**, so the clip is re-encoded to h264/yuv420p (what every
  other tier delivers) and the narration is remuxed back from our own render. Both are stated in
  `result.upscale`. The mpeg4 output is also why the re-encode exists at all, and that re-encode is what
  first pushed the instance over its memory limit.
- **Measured cost, as published in `/v1/limits`** (job_c212f4844c184a8e): a 2.0 s clip took 122 s end to
  end, the upscale step alone 50.3 s, about 25 s per second of video against the Space's quoted 13 s.
- A failed upscale never loses the clip: the job still succeeds with `result.upscale.ok: false` and
  `upscaled_by: "lanczos"`, so the caller can see exactly what they got.
- **The first live attempt restarted the instance.** At 07:17Z the re-encode of the 1080x1920 result
  pushed the free instance past 512 MB and it restarted mid-encode (the job was lost with it). libx264
  sizes its thread pool from the cores the container reports, which is why a 1-core measurement (208 MB)
  did not predict it. The re-encode now runs `-threads 1 -filter_threads 1 -preset ultrafast`: 90 MB
  measured instead of 208 MB, verified with a full upscale at 39.0 s for a 2.0 s clip.
- The gate and the tier are untouched: the gate still runs on the rendered clip, before any upscale.
- 69 tests (3 new: default off, 2.5d-only, switchable off per host).

## v0.4.2 — 2026-12-16 (the station's gate moves into its own process; tier 2.5d goes live)

- **The gate code is untouched.** `verify_station()` and `flat_control_corr()` are called with the same
  arguments and the same thresholds; only the caller moved. The render writes the gate's inputs to a
  small `.npz` (`--gate-dump`, LOCAL PATCH 5a) and a second process runs them (`--gate-only`, 5b) and
  prints one `GATEJSON` line. Local copy md5 `1b349a5c84a13a4c9c2b56bcaef5423f`.
- **Same verdict, measured both ways** on the ep23 scholar plate: inline `corr +0.704 / flat +0.128 /
  delta +0.576`; isolated `corr +0.7038 / flat +0.1275 / delta +0.5763`.
- **A gate that cannot run fails the job** (`GATE_UNAVAILABLE`): no verdict is never a pass. A gate that
  runs and refuses the plate fails it too (`PLATE_FLAT_SHOT` with the three numbers in the error).
- **Measured memory, whole process tree, gate isolated** (this is the number that decides the tier):
  render 487 MB at 720x1280, 441 MB at 640x1136, 388 MB at 540x960; the gate process 104 MB (sequential,
  so the peak is the render, not the sum). With the app's ~85 MB, only 540x960 fits the 512 MB instance.
  The default render size is therefore 540x960 -> 1080x1920, and `upscaled: true` says so in every result.
- The gate's numbers travel back in `result.gate` (corr, flat control, delta, thresholds, seconds).
- **Deployed and opened**: build `a2d3db4`, first public call `job_1651e5e9706f4253` succeeded with
  `gate.ok true` and `upscaled true` (540x960 -> 1080x1920), 93 s end to end on the free host.

## v0.4.1 — 2026-12-16 (vendored renderer moved to the station's v51)

- **Renderer = the station's v51**, `animate25d-725e8eec.py`, md5 `b1f8643d6493fac2f02a16d8540b37c5`
  (103,979 bytes), with our four local patches only: `--res`, `--out-res`, `--depth-only`,
  `ANIMATE_MODELS_DIR`. This copy hashes to `59dabb8798164d560e796f2a1acd0759`; both numbers live in
  `app/render/VERSION` and in the file's header with the reason for each patch.
- **The station's differential gate is wired in**: a 2.5d render with `--dolly` now runs
  `corr(flow,depth) >= 0.30` **and** `corr - corr(analytic flat control) >= 0.15`. A plate that fails
  fails the job (`PLATE_FLAT_SHOT`, with the three numbers in the error) and no clip is delivered.
  Measured on the ep23 scholar plate: corr(dolly) +0.704, corr(flat control) +0.128, delta +0.576 -> PASS.
- **Memory went up with the gate** (measured, whole process tree): 547 MB at 720x1280, 434 MB at
  540x960, against 367/386 MB before v51. With the app's own ~85 MB that does not fit the 512 MB free
  instance at any size with headroom. The tier stays closed, so nothing is exposed; the fix (lower
  render size, or running the gate in its own process) is a decision for the operator.
- Renderer warnings (v51 asks for `--steady --clean`) are passed through in `result.renderer_warnings`
  instead of being swallowed.

## v0.4.0 — 2026-12-16 (tier 2.5d: built, tested, switched OFF until the station's v50 metric)

- **`tier: "2.5d"` exists end to end**: `POST /v1/generate` accepts it, a worker runs the Kemet 2.5D
  renderer (`app/render/animate25d.py`, vendored v52 + three local patches: `--res`, `--out-res`,
  `--depth-only`), and the result is a real 1080x1920 30fps h264+aac clip. Measured locally: 202 ->
  `succeeded` in 15s, 3.0s clip, 10.5 MB, `degraded: false`, `gpu_seconds_used: 0`.
- **It never degrades.** A plate it cannot carry is rejected: `422 PLATE_WRONG_ASPECT` (a 1920x1080
  plate would show 32% of its width), `422 PLATE_TOO_SMALL` (under 640px on the short side),
  `422 INVALID_INPUT` for `dolly` above the measured 0.10 limit. There is no fallback path at all.
- **The tier is paused** (`ENABLE_2P5D`, default off) and says so: `503 TIER_PAUSED` with the reason
  (the station is replacing the two conflicting close-up scales with one agreed definition in v50).
  The pause is a flag, not a code path: when v50 lands it is wiring, not building.
- Narration: `audio_base64` (wav/mp3/m4a) drives the mouth; omitted, the clip is silent.
- Memory measured on the free host's 512 MB: whole process tree (renderer + ffmpeg) 553 MB at
  1080x1920, 553 at 810x1440, 367 at 720x1280 with `X264_PRESET=ultrafast`, 386 at 540x960; the depth
  model runs in its own process (322 MB peak) so the model load never shares a process with the render
  buffers. Default render size is 720x1280 scaled to 1080x1920 in the same encode.
- The depth model (99 MB) and the face detector are baked into the image at build time; no runtime
  download, no ephemeral-disk race.
- 66 tests (8 new for the plate gate, the parameter contract and the pause switch).

## v0.3.7 — 2026-12-16

- **No more silent quality regression.** `tier` now defaults to `generative`: a request without a tier
  asks for generated motion and gets it, or gets a clear failure (`503 GPU_QUOTA_EXHAUSTED` up front, or
  a parked job while the allowance resets). It never quietly returns the 2.5D clip.
- `tier: "auto"` is now the **explicit** opt-in to the deterministic fallback. When it degrades, the
  result carries `degraded_reason {code, message, requested_tier, served_tier, how_to_get_generative}`
  instead of a bare boolean, and the service logs a `DEGRADED_FALLBACK` warning with the job id.
- A failing Space under `tier=generative` now fails the job with `GENERATIVE_FAILED` instead of
  substituting a different kind of clip.
- 58 tests (2 new: the default is strict, and only an explicit `auto` falls back with a reason).

## v0.3.6 — 2026-12-16

- **Static downloads.** `GET /dl/knee-app.apk` serves the bundled Android app with
  `Content-Type: application/vnd.android.package-archive` and
  `Content-Disposition: attachment; filename="knee-app.apk"; filename*=UTF-8''<Arabic name>`. The file
  ships inside the image (`app/static/`), so it does not depend on the job store or on anything the API
  writes; the free instance may still cold-start on the first request, but the link never rots.
- 56 tests (2 new: the APK comes back byte-identical by sha256, and an unknown download is a JSON 404).

## v0.3.5 — 2026-12-16

- **The durability counters now survive restarts.** They are mirrored to `meta/persist_stats.json` in the
  same private repo (plain JSON text, never a binary blob) after every attempt and read back at startup,
  so `failures_today` and `last_error` describe the day rather than the current process. On the free host
  a single failure per process lifetime would otherwise never reach the alert threshold.
- `alerts.persist_degraded` now trips at **two failures in a day** as well as three consecutive ones.
- 54 tests (1 new: the stats file is text-only and merges back).

## v0.3.4 — 2026-12-16

- **No more silent durability failures.** `/health` now carries a `persist` block (attempts, failures
  today, consecutive failures, `last_ok`, `last_error`, repo) and an `alerts.persist_degraded` flag that
  trips at three consecutive failures or three in a day. Every failed commit logs at **ERROR** with the
  Hub's response body, which is what was missing when this broke in v0.2.2 and stayed broken.
- 53 tests (1 new: the health block and the alert flag).

## v0.3.3 — 2026-12-16

- **Durability was silently broken since v0.2.2.** The Hub rejects binary files in a JSON commit
  ("Your push was rejected because it contains binary files... use Xet"), so every clip upload returned
  `400` and, because the clip rode in the same commit, the job record was rejected with it. Clips now
  travel as base64 inside a `.b64` text file and decode back byte for byte. Verified against the real
  Hub: commit accepted, record read back, restored clip identical to the original (293,309 bytes).
- **A scene is capped at one shot on this host** (`MAX_SHOTS_PER_SCENE`, default 1). A 3-shot x 2 s scene
  restarted the free 0.1-vCPU instance mid-render. Over the cap the API answers `422 TIER_TOO_HEAVY`
  with the chain recipe (`/v1/jobs/{id}/frame` then `from_job`) instead of accepting work it cannot
  finish. The multi-shot machinery stays for a host that can carry it.
- Render and encode below the web server: the worker thread runs at `nice 10` and ffmpeg runs
  `-threads 1`, so `/v1/jobs` polling keeps answering while a render is in flight.
- 52 tests.

## v0.3.2 — 2026-12-16

- **A scene conforms once, not per shot.** Child shots inherited `output_width`/`output_height`, so every
  shot was upscaled to 1080x1920 and then the stitched scene was upscaled again — two resamples and a
  soft final image. Shots now keep the renderer's own size and only the finished scene is conformed.
- Every shot after the first records `params.source: "frame"` and `source_ref: "<previous shot>@last"`,
  so a scene's chain is traceable shot by shot.
- 51 tests (1 new: shots keep their size, only the scene is conformed, and shot N starts on shot N-1).

## v0.3.1 — 2026-12-16

- **Delivery size for scenes.** `/v1/shots` conforms the finished scene to **1080x1920** by default
  (scale to cover, centre-crop, never stretch) on the CPU, and returns a publish-ready file rather than
  an intermediate. `/v1/generate` conforms when `output_width`/`output_height` are sent. Every result
  carries `conformed: {width, height, mode, upscaled}`, and `upscaled: true` states plainly that this is
  a resize, not new detail. `output_width/height: 0` keeps the Space's own size.
- **Scene progress while it runs.** `GET /v1/jobs/{id}` on a scene now returns
  `progress: {shots_done, shot_count}`, so a long scene is not a black box.
- The operator-declared quota state expires by itself: once `GPU_QUOTA_EXHAUSTED_UNTIL` passes,
  `GPU_QUOTA_REMAINING_S` is ignored, so nothing has to be cleaned up by hand after the reset.
- 50 tests (2 new: the conform, and the progress field).

## Docs refresh — 2026-12-16 (no code change, version stays 0.3.0)

- `KNOWN_ISSUES.md` rewritten against the live system: the old rows still said the public API was 2.5D
  only and that the GPU path did not exist, which stopped being true when the real Space call landed.
  The quota row now carries the recorded numbers (300 GPU-s/day signed in, 120 s anonymous, ~57 s booked
  per 3 s clip, plus the per-day run cap) and the early-refusal behaviour.
- `STATE.md` "Next step" replaced: it still described v0.1.0 follow-ups.

## v0.3.0 — 2026-12-16

- **`POST /v1/shots`: a whole scene in one call.** One plate plus `prompts[]` (or per-shot `shots[]`),
  a per-shot duration, one `tier`. Each shot is a normal job (inspectable, downloadable, durable); the
  hand-off between shots is a frame pulled by ffmpeg on the CPU; the final stitch is ffmpeg too
  (stream copy when the shots match, one re-encode when they do not). Max 8 shots.
- A scene that runs out of GPU allowance mid-way **parks** (`waiting_for: "gpu_quota"`) and resumes at
  the failed shot, reusing the shots already made instead of regenerating them.
- **Quota is now visible before the work starts.** `GET /v1/quota`, plus a `quota` block in every `202`
  from `/v1/generate` and `/v1/shots`: `exhausted`, `remaining_s`, `daily_budget_s` (300), `anonymous_budget_s`
  (120), `runs_used_today`, `exhausted_until_unix`.
- **Refuse early, never wait for a refusal.** When the allowance is spent, `tier=generative` is answered
  `503 GPU_QUOTA_EXHAUSTED` with the quota block, without touching a Space; `tier=auto` skips the
  generative attempt and renders deterministically.
- The operator can declare the account's state (`GPU_QUOTA_EXHAUSTED_UNTIL`, `GPU_QUOTA_REMAINING_S`)
  because HF exposes no quota API; the API then refuses up front instead of discovering the refusal.
- 48 tests (4 new: a two-shot deterministic scene, the early refusal, the quota endpoint, the parked
  strict job).

## v0.2.2 — 2026-12-16

- **A finished job survives a restart.** The free host wipes `/data` on restart, so `GET /v1/jobs/{id}`
  used to answer `404 JOB_NOT_FOUND` for work the caller had already been told succeeded. Every finished
  job is now also committed to a private Hub dataset (`PERSIST_REPO`, default
  `Juba6555/animation-api-jobs`): the job record as JSON and the clip as mp4.
- `GET /v1/jobs/{id}`, `GET /v1/jobs/{id}/video` and `POST /v1/jobs/{id}/frame` fall back to that copy:
  the record answers 200, the clip is restored to disk on demand before it is served or a frame is taken.
- Writes run in a daemon thread after the job finishes; a Hub failure never touches the render. Clips
  over 8 MB are not uploaded. `PERSIST_ENABLED=false` disables it (tests do).
- 45 tests (2 new: a job answered from the durable record, and persistence off in tests).

## v0.2.1 — 2026-12-16

- **Shot chaining.** `POST /v1/jobs/{job_id}/frame` returns a frame of a finished clip as a base64 PNG,
  and `POST /v1/generate` accepts `from_job` (+ optional `from_timestamp_s`) to use that frame as the
  next shot's input image. `from_job` is exclusive with `image_url`/`image_base64`.
- The frame is pulled with ffmpeg on our own CPU (`engine: "local"`, the default): no GPU, no quota, and
  it works even when the ZeroGPU allowance is spent. `engine: "space"` calls the Spaces'
  `/extract_frame` for parity. Asking for a moment past the last frame returns the last frame.
- A chained job records `params.source: "frame"` and `params.source_ref: "<job_id>@<time>"`.
- 43 tests (3 new: frame + chain, unknown/unfinished job errors, two image sources rejected).

## v0.2.0 — 2026-12-16

- **The generative tier now calls the real Space API instead of discovering an endpoint at runtime.**
  `app/render/generative.py` pins `/generate_video` on `Saravutw/WAN2.2_I2V_LIGHTNING_4-8step_custom`
  (primary) and `AST-1320/Wan-2.2-14B-Image-to-Video-Lightning` (backup), with the parameter names read
  from each Space's own `view_api`. Only parameters a Space declares are sent, so the backup's different
  signature still works.
- Verified live on a real plate: commander plate, 3 s, seed 1234 -> 480x832 h264, 49 frames, 3.062 s,
  347,480 bytes, in 15.0 s wall on the primary Space.
- Quota handling: a `ZeroGPU` refusal is raised as `QuotaExhausted`, the backup Space is tried once,
  and then the tier decides. `tier=auto` degrades with `GPU_QUOTA_EXHAUSTED`; **`tier=generative` parks
  the job** (`status: queued`, `waiting_for: gpu_quota`, `waiting_until`, `poll_after_s: 60`) and a
  requeue loop retries it when the wait expires, failing after 24 h. Waiting jobs do not occupy the queue.
- `extract_frame()` wraps the Spaces' `/extract_frame` so a shot can be chained from the previous clip's
  last frame.
- Docs: the exact endpoint, parameter list, licence, quota (5 min/day, ~57 s per 3.5 s clip, ~5 clips a
  day, shared with the station), what the generative tier does not honour (width/height/fps/motion) and
  the tier-vs-quota table.
- 40 tests.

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
