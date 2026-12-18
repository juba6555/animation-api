"""Job queue and worker. One asyncio queue, renders run in threads, fallback on failure."""
import asyncio
import logging
import os
import threading
import time
from typing import Any, Dict, Optional

from . import frames, persist, scene
from .config import Settings
from .errors import ErrorCode
from .render import generative, still2motion, twopoint5d, upscale as upscaler
from .render.probe import probe_video
from .store import JobStore
from .validate import store_upload

logger = logging.getLogger("runner")


class Runner:
    def __init__(self, settings: Settings, store: JobStore) -> None:
        self.settings = settings
        self.store = store
        self._queue: "asyncio.Queue[str]" = asyncio.Queue()
        self._workers: list[asyncio.Task] = []
        self._running = False

    async def start(self) -> None:
        self._running = True
        recovered = self.store.requeue_stale_running()
        if recovered:
            logger.warning("requeued stale running jobs", extra={"duration_ms": recovered})
        for i in range(max(1, self.settings.worker_concurrency)):
            self._workers.append(asyncio.create_task(self._worker(i), name=f"worker-{i}"))
        self._workers.append(asyncio.create_task(self._requeue_loop(), name="requeue"))

    async def stop(self) -> None:
        self._running = False
        for task in self._workers:
            task.cancel()
        self._workers.clear()

    async def _requeue_loop(self) -> None:
        """Every minute, put jobs back in the queue whose GPU-quota wait has expired."""
        while self._running:
            try:
                await asyncio.sleep(60)
                for job_id in self.store.due_waiting(time.time()):
                    logger.info("quota wait over, requeueing", extra={"job_id": job_id})
                    await self.submit(job_id)
            except asyncio.CancelledError:
                return
            except Exception:  # noqa: BLE001 - the loop must survive
                logger.exception("requeue loop error")

    def depth(self) -> int:
        # jobs parked waiting for the GPU quota do not occupy the queue
        return self.store.count_ready("queued") + self.store.count_status("running")

    async def submit(self, job_id: str) -> None:
        await self._queue.put(job_id)

    async def _worker(self, index: int) -> None:
        while self._running:
            try:
                job_id = await self._queue.get()
            except asyncio.CancelledError:
                return
            try:
                await asyncio.to_thread(self._execute, job_id)
            except Exception as exc:  # noqa: BLE001 - worker must never die
                logger.exception("worker crash", extra={"job_id": job_id, "error_code": "WORKER_CRASH"})
                self.store.update(
                    job_id,
                    status="failed",
                    error={"code": ErrorCode.INTERNAL, "message": f"worker error: {type(exc).__name__}"},
                )
            finally:
                self._queue.task_done()

    def _maybe_conform(self, params: Dict[str, Any], path: str) -> Optional[Dict[str, Any]]:
        """Bring a finished clip to the delivery size on the CPU (cover + centre crop, never stretch)."""
        width, height = params.get("output_width"), params.get("output_height")
        if not width or not height:
            return None
        tmp = path + ".conform.mp4"
        try:
            info = scene.conform_clip(path, tmp, int(width), int(height))
            os.replace(tmp, path)
            return info
        except Exception:  # noqa: BLE001 - a failed conform must not lose a good clip
            logger.warning("conform failed", extra={"error_code": "CONFORM_FAILED"})
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            return None

    def _execute_scene(self, job_id: str, job: Dict[str, Any]) -> None:
        """N shots in one job: each shot is a normal job, the hand-off and the stitch are CPU only."""
        data_dir = self.settings.data_dir
        upload = os.path.join(data_dir, "uploads", f"{job_id}.img")
        out_path = os.path.join(data_dir, "videos", f"{job_id}.mp4")
        params = job["params"]
        shots = params.get("shots") or []
        started = time.time()
        deadline = started + self.settings.scene_timeout_s
        if not os.path.exists(upload):
            self.store.update(job_id, status="failed", error={"code": ErrorCode.INTERNAL, "message": "plate missing"})
            self._persist(job_id)
            return
        with open(upload, "rb") as fh:
            image_bytes = fh.read()

        done_ids = list(params.get("shot_jobs") or [])
        clips: list = []
        made: list = []
        for index, shot in enumerate(shots):
            if time.time() > deadline:
                self.store.update(
                    job_id,
                    status="failed",
                    error={"code": ErrorCode.TIMEOUT, "message": f"scene exceeded {self.settings.scene_timeout_s}s", "shot_index": index},
                )
                self._persist(job_id)
                return
            child = None
            if index < len(done_ids):
                candidate = self.store.get(done_ids[index])
                if candidate and candidate["status"] == "succeeded":
                    path = os.path.join(data_dir, "videos", f"{candidate['id']}.mp4")
                    if os.path.exists(path):
                        child = candidate
            if child is None:
                # The delivery size belongs to the scene, not to a shot: conforming each shot and then
                # conforming the stitched scene would upscale twice.
                child_params = {
                    k: v
                    for k, v in params.items()
                    if k not in ("shots", "shot_jobs", "kind", "output_width", "output_height")
                }
                child_params.update({k: v for k, v in (shot or {}).items() if v is not None})
                child_params["kind"] = "shot"
                child_params["scene_job"] = job_id
                child_params["shot_index"] = index
                if index > 0:
                    # every shot after the first starts on the previous shot's last frame
                    child_params["source"] = "frame"
                    child_params["source_ref"] = f"{done_ids[index - 1]}@last"
                child = self.store.create("still2motion", child_params, job["request_id"])
                store_upload(data_dir, child["id"], image_bytes)
                self._execute(child["id"])
                child = self.store.get(child["id"])
                if not child or child["status"] != "succeeded":
                    if child and child.get("waiting_for"):
                        # the GPU allowance is gone: park the whole scene, it resumes at this shot
                        self.store.update(job_id, params={**params, "shot_jobs": done_ids})
                        self.store.mark_waiting(
                            job_id,
                            "gpu_quota",
                            float(child.get("waiting_until_ts") or (time.time() + self.settings.gpu_quota_retry_s)),
                        )
                        return
                    error = dict((child or {}).get("error") or {"code": ErrorCode.INTERNAL, "message": "shot failed"})
                    error["shot_index"] = index
                    error["shots_done"] = done_ids
                    self.store.update(job_id, status="failed", error=error)
                    self._persist(job_id)
                    return
                done_ids.append(child["id"])
                params = {**params, "shot_jobs": done_ids}
                self.store.update(job_id, params=params)
            clip_path = os.path.join(data_dir, "videos", f"{child['id']}.mp4")
            clips.append(clip_path)
            result = child.get("result") or {}
            made.append(
                {
                    "index": index,
                    "job_id": child["id"],
                    "prompt": child["params"].get("prompt"),
                    "duration_s": result.get("duration_s"),
                    "bytes": result.get("bytes"),
                    "tier": result.get("tier"),
                    "space": result.get("space"),
                    "video_url": None,
                }
            )
            if index + 1 < len(shots):
                try:
                    image_bytes = frames.extract_frame(clip_path, None)
                except Exception:  # noqa: BLE001 - keep the scene alive on the plate instead
                    logger.warning("hand-off frame failed", extra={"job_id": job_id, "error_code": "FRAME_FAILED"})

        if not clips:
            self.store.update(job_id, status="failed", error={"code": ErrorCode.INTERNAL, "message": "scene had no shots"})
            self._persist(job_id)
            return
        stitch = bool(params.get("stitch", True))
        if len(clips) == 1:
            import shutil

            shutil.copyfile(clips[0], out_path)
            mode = "single"
        elif stitch:
            mode = scene.concat_clips(clips, out_path).get("mode", "copy")
        else:
            import shutil

            shutil.copyfile(clips[0], out_path)
            mode = "first_shot_only"
        conformed = self._maybe_conform(params, out_path)
        info = probe_video(out_path)
        info.update(
            {
                "kind": "scene",
                "conformed": conformed,
                "shot_count": len(made),
                "shots": made,
                "stitch": mode,
                "tier": made[0].get("tier") if made else None,
                "elapsed_ms": int((time.time() - started) * 1000),
                "quota": scene.quota_snapshot(self.store, self.settings),
            }
        )
        info.pop("path", None)
        self.store.update(job_id, status="succeeded", result=info)
        self._persist(job_id)

    def _execute_twopoint5d(self, job_id: str, job: Dict[str, Any]) -> None:
        """tier=2.5d: CPU depth-parallax, no GPU second, and never a weaker clip in place of the one asked for."""
        data_dir = self.settings.data_dir
        params = job["params"]
        upload = os.path.join(data_dir, "uploads", f"{job_id}.img")
        audio_src = os.path.join(data_dir, "uploads", f"{job_id}.audio")
        out_path = os.path.join(data_dir, "videos", f"{job_id}.mp4")
        started = time.time()
        if not os.path.exists(upload):
            self.store.update(job_id, status="failed", error={"code": ErrorCode.INTERNAL, "message": "uploaded plate missing"})
            return
        duration = float(params.get("duration_s") or 4.0)
        wav = os.path.join(data_dir, "uploads", f"{job_id}.wav")
        has_audio = bool(params.get("has_audio")) and os.path.exists(audio_src)
        try:
            if has_audio:
                twopoint5d.convert_audio(audio_src, wav, duration)
            else:
                twopoint5d.silence_wav(wav, duration)
            info = twopoint5d.render(
                upload,
                wav,
                out_path,
                duration_s=duration,
                dolly=float(params.get("dolly") or 0.08),
                steady=bool(params.get("steady")),
                clean=bool(params.get("clean")),
                seed=params.get("seed"),
                render_w=self.settings.two_point5d_render_w,
                render_h=self.settings.two_point5d_render_h,
                out_w=int(params.get("output_width") or self.settings.two_point5d_out_w),
                out_h=int(params.get("output_height") or self.settings.two_point5d_out_h),
                timeout_s=float(self.settings.two_point5d_timeout_s),
                keep_render_res=bool(params.get("upscale")),
            )
        except twopoint5d.PlateRejected as exc:
            logger.warning(
                "2.5D plate rejected", extra={"job_id": job_id, "error_code": exc.code}
            )
            self.store.update(
                job_id,
                status="failed",
                error={"code": exc.code, "message": exc.message, "details": exc.details, "degraded": False},
            )
            self._persist(job_id)
            return
        except TimeoutError as exc:
            self.store.update(
                job_id,
                status="failed",
                error={"code": ErrorCode.TIMEOUT, "message": str(exc), "degraded": False},
            )
            self._persist(job_id)
            return
        except Exception as exc:  # noqa: BLE001 - a 2.5d failure is reported, never replaced
            logger.exception("2.5D render failed", extra={"job_id": job_id, "error_code": "RENDER_FAILED"})
            self.store.update(
                job_id,
                status="failed",
                error={"code": ErrorCode.RENDER_FAILED, "message": f"{type(exc).__name__}: {str(exc)[:400]}", "degraded": False},
            )
            self._persist(job_id)
            return
        if params.get("upscale"):
            # opt-in only: a real model upscale on a public HF Space, after the gate has already passed
            tmp = out_path + ".upscaled.mp4"
            try:
                info["upscale"] = upscaler.upscale(
                    out_path,
                    tmp,
                    factor=float(params.get("upscale_factor") or self.settings.upscale_factor),
                    target=(int(params.get("output_width") or 0), int(params.get("output_height") or 0)),
                    timeout_s=float(self.settings.upscale_timeout_s),
                )
                os.replace(tmp, out_path)
                info["output_res"] = info["upscale"]["output_res"]
                info["upscaled"] = True
                info["upscaled_by"] = "model"
            except Exception as exc:  # noqa: BLE001 - the clip we already have is good; say what happened
                logger.warning("model upscale failed", extra={"job_id": job_id, "error_code": "UPSCALE_FAILED"})
                info["upscale"] = {"ok": False, "error": "%s: %s" % (type(exc).__name__, str(exc)[:300])}
                info["upscaled_by"] = "lanczos"
                if os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
        probed = probe_video(out_path)
        info.update(probed)
        info.pop("path", None)
        info["tier"] = "2.5d"
        info["has_audio"] = has_audio
        info["duration_s"] = duration
        info["elapsed_ms"] = int((time.time() - started) * 1000)
        self.store.update(job_id, status="succeeded", result=info)
        self._persist(job_id)

    def _persist(self, job_id: str) -> None:
        """Write the finished job (and its clip) to durable storage, off the worker thread."""
        def run() -> None:
            try:
                job = self.store.get(job_id)
                if not job:
                    return
                path = os.path.join(self.settings.data_dir, "videos", f"{job_id}.mp4")
                persist.save_job(job, path if os.path.exists(path) else None)
            except Exception:  # noqa: BLE001 - durability must never break a render
                logger.warning("persist failed", extra={"job_id": job_id, "error_code": "PERSIST_FAILED"})

        threading.Thread(target=run, name=f"persist-{job_id}", daemon=True).start()

    def _can_wait(self, job: Dict[str, Any]) -> bool:
        """A strict generative job waits for the quota, but not forever."""
        if not job:
            return False
        age = time.time() - float(job.get("created_ts") or time.time())
        return age < self.settings.gpu_quota_max_wait_s

    def _execute(self, job_id: str) -> None:
        # Render and encode below the web server's priority: on 0.1 vCPU a busy render must not starve
        # /v1/jobs polling (nice is per-thread on Linux, so only this worker is deprioritised).
        try:
            os.nice(10)
        except OSError:
            pass
        job = self.store.get(job_id)
        if not job:
            return
        wait_until = job.get("waiting_until_ts")
        if wait_until and wait_until > time.time():
            return  # parked for the GPU quota; the requeue loop will bring it back
        if job["status"] == "queued":
            self.store.update(job_id, status="running")
            job = self.store.get(job_id)
        if not job or job["status"] != "running":
            return
        params = job["params"]
        if params.get("kind") == "scene":
            self._execute_scene(job_id, job)
            return
        if str(params.get("tier") or "").lower() == "2.5d":
            self._execute_twopoint5d(job_id, job)
            return
        upload = os.path.join(self.settings.data_dir, "uploads", f"{job_id}.img")
        out_path = os.path.join(self.settings.data_dir, "videos", f"{job_id}.mp4")
        deadline = time.time() + self.settings.render_timeout_s
        started = time.time()

        if not os.path.exists(upload):
            self.store.update(
                job_id,
                status="failed",
                error={"code": ErrorCode.INTERNAL, "message": "uploaded image missing"},
            )
            return

        with open(upload, "rb") as fh:
            image_bytes = fh.read()

        attempts = [
            {
                "duration_s": params["duration_s"],
                "fps": params["fps"],
                "width": params["width"],
                "height": params["height"],
                "motion": params.get("motion", "push_in"),
                "seed": params.get("seed"),
                "grain": 2.2,
                "particles": True,
            },
            {  # lighter fallback: smaller frame, fewer effects, same duration
                "duration_s": params["duration_s"],
                "fps": min(params["fps"], 18),
                "width": min(params["width"], 640) - (min(params["width"], 640) % 2),
                "height": min(params["height"], 640) - (min(params["height"], 640) % 2),
                "motion": params.get("motion", "push_in"),
                "seed": params.get("seed"),
                "grain": 0.0,
                "particles": False,
            },
        ]

        last_error: Optional[Dict[str, Any]] = None
        generative_note: Optional[Dict[str, Any]] = None

        # 1) generative backend (public Space) when the caller wants it and it is enabled
        # Only an explicit tier=auto may fall back to the deterministic renderer. Anything else that
        # asked for generative motion gets the truth (queued or failed), never a quieter clip.
        strict = params.get("tier") != "auto"
        if generative.enabled() and params.get("tier") in (None, "auto", "generative"):
            try:
                if generative.quota_blocked():
                    # a call we already know will be refused must not cost a run
                    raise generative.QuotaExhausted(
                        "the ZeroGPU allowance was refused recently, so the attempt was skipped and no "
                        "run was spent. " + str(generative.quota_status().get("last_message") or "")
                    )
                info = generative.generate(
                    upload,
                    out_path,
                    params["duration_s"],
                    params["fps"],
                    params.get("prompt"),
                    timeout_s=self.settings.generative_timeout_s,
                    seed=params.get("seed"),
                )
                conformed = self._maybe_conform(params, out_path)
                probed = probe_video(out_path)
                info.update(probed)
                if conformed:
                    info["conformed"] = conformed
                info["elapsed_ms"] = int((time.time() - started) * 1000)
                info.pop("path", None)
                self.store.record_gpu_run("succeeded", str(info.get("space") or ""))
                self.store.update(job_id, status="succeeded", result=info)
                self._persist(job_id)
                return
            except generative.QuotaExhausted as exc:
                detail = f"QuotaExhausted: {exc}"
                # a refusal spends nothing: the allowance was already gone before we asked
                self.store.record_gpu_run("refused", detail)
                if strict and self._can_wait(job):
                    until = time.time() + self.settings.gpu_quota_retry_s
                    self.store.mark_waiting(job_id, "gpu_quota", until)
                    logger.warning("parked until the GPU quota resets", extra={"job_id": job_id})
                    return
                generative_note = {
                    "code": ErrorCode.GPU_QUOTA_EXHAUSTED,
                    "message": "the free ZeroGPU allowance is spent; served the deterministic clip instead. "
                    + str(exc)[:300],
                    "requested_tier": "auto",
                    "served_tier": "still2motion",
                    "how_to_get_generative": "retry after the allowance resets, or send tier=generative to fail loudly instead",
                }
            except Exception as exc:  # noqa: BLE001 - fall through to the deterministic renderer
                detail = f"{type(exc).__name__}: {exc}"
                self.store.record_gpu_run("refused" if generative.is_quota_error(detail) else "failed", detail)
                last_error = {
                    "code": ErrorCode.GENERATIVE_FAILED,
                    "message": f"generative backend failed: {str(exc)[:300]}",
                    "requested_tier": "auto",
                    "served_tier": "still2motion",
                    "how_to_get_generative": "retry, or send tier=generative to fail loudly instead",
                }
                generative_note = last_error
                if strict:
                    # the caller asked for generative motion and did not opt into a fallback
                    self.store.record_gpu_run("failed", detail)
                    self.store.update(job_id, status="failed", error=last_error)
                    self._persist(job_id)
                    return

        # 2) deterministic CPU renderer, with one lighter retry
        for index, attempt in enumerate(attempts):
            try:
                info = still2motion.render(
                    image_bytes, out_path, deadline=deadline, **attempt
                )
                info["attempts"] = index + 1
                info["degraded"] = index > 0 or generative_note is not None
                if generative_note is not None:
                    info["generative_fallback"] = generative_note
                    info["degraded_reason"] = {
                        "code": generative_note.get("code"),
                        "message": generative_note.get("message"),
                        "requested_tier": "auto",
                        "served_tier": "still2motion",
                        "how_to_get_generative": generative_note.get("how_to_get_generative"),
                    }
                    logger.warning(
                        "DEGRADED_FALLBACK: served the deterministic tier instead of generated motion",
                        extra={
                            "job_id": job_id,
                            "error_code": "DEGRADED_FALLBACK",
                            "reason": generative_note.get("code"),
                            "requested_tier": "auto",
                        },
                    )
                info["elapsed_ms"] = int((time.time() - started) * 1000)
                info.pop("path", None)
                self.store.update(job_id, status="succeeded", result=info)
                self._persist(job_id)
                return
            except TimeoutError:
                last_error = {
                    "code": ErrorCode.TIMEOUT,
                    "message": f"render exceeded {self.settings.render_timeout_s}s",
                }
                break
            except Exception as exc:  # noqa: BLE001
                last_error = {
                    "code": ErrorCode.RENDER_FAILED,
                    "message": f"{type(exc).__name__}: {str(exc)[:300]}",
                    "attempt": index + 1,
                }
                continue

        self.store.update(job_id, status="failed", error=last_error)
        self._persist(job_id)
