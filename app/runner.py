"""Job queue and worker. One asyncio queue, renders run in threads, fallback on failure."""
import asyncio
import logging
import os
import threading
import time
from typing import Any, Dict, Optional

from . import persist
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
        strict = params.get("tier") == "generative"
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
                probed = probe_video(out_path)
                info.update(probed)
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
                }
            except Exception as exc:  # noqa: BLE001 - fall through to the deterministic renderer
                detail = f"{type(exc).__name__}: {exc}"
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
