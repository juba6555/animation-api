"""Job queue and worker. One asyncio queue, renders run in threads, fallback on failure."""
import asyncio
import logging
import os
import time
from typing import Any, Dict, Optional

from .config import Settings
from .errors import ErrorCode
from .render import generative, still2motion
from .render.probe import probe_video
from .store import JobStore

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

    async def stop(self) -> None:
        self._running = False
        for task in self._workers:
            task.cancel()
        self._workers.clear()

    def depth(self) -> int:
        return self.store.count_status("queued") + self.store.count_status("running")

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

    def _execute(self, job_id: str) -> None:
        job = self.store.get(job_id)
        if not job:
            return
        if job["status"] == "queued":
            self.store.update(job_id, status="running")
            job = self.store.get(job_id)
        if not job or job["status"] != "running":
            return
        params = job["params"]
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
        if generative.enabled() and params.get("tier") in (None, "auto", "generative"):
            if generative.quota_blocked():
                # a call we already know will be refused must not cost a run
                generative_note = {
                    "code": ErrorCode.GENERATIVE_FAILED,
                    "message": "ZeroGPU quota exhausted for this account; the generative attempt was "
                    "skipped, so no run was spent. " + str(generative.quota_status().get("last_message") or ""),
                }
            else:
                try:
                    info = generative.generate(
                        upload,
                        out_path,
                        params["duration_s"],
                        params["fps"],
                        params.get("prompt"),
                        timeout_s=self.settings.generative_timeout_s,
                    )
                    probed = probe_video(out_path)
                    info.update(probed)
                    info["elapsed_ms"] = int((time.time() - started) * 1000)
                    info.pop("path", None)
                    self.store.record_gpu_run("succeeded", str(info.get("space") or ""))
                    self.store.update(job_id, status="succeeded", result=info)
                    return
                except Exception as exc:  # noqa: BLE001 - fall through to the deterministic renderer
                    detail = f"{type(exc).__name__}: {exc}"
                    # a ZeroGPU refusal means the allowance was already gone: no run was spent
                    self.store.record_gpu_run("refused" if generative.is_quota_error(detail) else "failed", detail)
                    last_error = {
                        "code": ErrorCode.GENERATIVE_FAILED,
                        "message": f"generative backend failed: {str(exc)[:300]}",
                    }
                    generative_note = last_error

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
                info["elapsed_ms"] = int((time.time() - started) * 1000)
                info.pop("path", None)
                self.store.update(job_id, status="succeeded", result=info)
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
