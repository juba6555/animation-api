"""Public animation API: FastAPI app, async jobs, structured errors, honest limits."""
import asyncio
import base64
import json
import logging
import os
import shutil
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, Dict, Optional
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import settings
from .errors import APIError, ErrorCode
from .logging_setup import configure_logging
from .ratelimit import TokenBucketLimiter
from . import frames, persist, scene
from .render import generative, still2motion
from .render.probe import ffmpeg_bin, ffprobe_bin
from .runner import Runner
from .schemas import (
    FrameRequest,
    ShotsRequest,
    FrameResult,
    GenerateRequest,
    JobAccepted,
    JobView,
    Limits,
    ModelInfo,
    WarmupResult,
)
from .store import JobStore, iso
from .validate import decode_base64_image, fetch_image_bytes, normalize_request, store_upload

configure_logging(os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("api")
STARTED_AT = time.time()

TITLE = "Juba Animation API"
DESCRIPTION = (
    "Free, public, asynchronous animation API. Send a still image, get an MP4 back. "
    "Tier 1 (still2motion) runs on CPU with no quota. Generative GPU tiers are documented in /v1/models."
)


def _store_narration(data_dir: str, job_id: str, data: bytes) -> str:
    """The narration a 2.5d clip follows; kept beside the plate, never in the job record."""
    path = os.path.join(data_dir, "uploads", f"{job_id}.audio")
    with open(path, "wb") as fh:
        fh.write(data)
    return path


def _data_dir() -> str:
    path = settings.data_dir
    try:
        os.makedirs(os.path.join(path, "videos"), exist_ok=True)
        os.makedirs(os.path.join(path, "uploads"), exist_ok=True)
        test = os.path.join(path, ".write_test")
        with open(test, "w") as fh:
            fh.write("ok")
        os.remove(test)
        return path
    except OSError:
        fallback = os.path.join(os.getcwd(), "data")
        os.makedirs(os.path.join(fallback, "videos"), exist_ok=True)
        os.makedirs(os.path.join(fallback, "uploads"), exist_ok=True)
        return fallback


@asynccontextmanager
async def lifespan(app: FastAPI):
    data_dir = _data_dir()
    app.state.data_dir = data_dir
    app.state.store = JobStore(os.path.join(data_dir, "jobs.db"))
    app.state.runner = Runner(settings, app.state.store)
    app.state.limiter = TokenBucketLimiter(settings.rate_limit_per_hour, settings.rate_limit_burst)
    app.state.selftest = _selftest(data_dir)
    # durable-record counters survive a restart by living in the same private repo
    asyncio.get_running_loop().run_in_executor(None, persist.load_stats)
    await app.state.runner.start()
    cleanup = asyncio.create_task(_cleanup_loop(app))
    logger.info("startup complete", extra={"status": app.state.selftest.get("ok")})
    try:
        yield
    finally:
        cleanup.cancel()
        await app.state.runner.stop()


def _selftest(data_dir: str) -> Dict[str, Any]:
    """Render one tiny clip at startup so /ready reflects a working pipeline, not a guess."""
    out = os.path.join(data_dir, "videos", "_selftest.mp4")
    try:
        import numpy as np
        from PIL import Image

        arr = np.zeros((256, 256, 3), dtype=np.uint8)
        for y in range(256):
            arr[y, :, 0] = 30 + y // 3
            arr[y, :, 1] = 60 + y // 4
            arr[y, :, 2] = 120
        img = Image.fromarray(arr, "RGB")
        import io

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        info = still2motion.render(
            buf.getvalue(), out, duration_s=1.0, fps=12, width=128, height=128,
            motion="push_in", seed=7, grain=0.0, particles=False,
        )
        os.remove(out)
        return {"ok": True, "ms": info["render_ms"], "codec": info["codec"]}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}


async def _cleanup_loop(app: FastAPI) -> None:
    while True:
        try:
            await asyncio.sleep(120)
            _cleanup(app)
        except asyncio.CancelledError:
            return
        except Exception:  # noqa: BLE001
            logger.exception("cleanup failed")


def _cleanup(app: FastAPI) -> None:
    store: JobStore = app.state.store
    data_dir = app.state.data_dir
    cutoff = time.time() - settings.job_ttl_s
    videos = os.path.join(data_dir, "videos")
    for name in os.listdir(videos):
        path = os.path.join(videos, name)
        try:
            if os.path.getmtime(path) < cutoff:
                os.remove(path)
        except OSError:
            continue
    for name in os.listdir(os.path.join(data_dir, "uploads")):
        path = os.path.join(data_dir, "uploads", name)
        try:
            if os.path.getmtime(path) < cutoff:
                os.remove(path)
        except OSError:
            continue
    store.prune(settings.job_row_ttl_s)


app = FastAPI(
    title=TITLE,
    description=DESCRIPTION,
    version=settings.version,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url=None,
)


# ---------------------------------------------------------------- middleware
@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or "req_" + uuid.uuid4().hex[:12]
    request.state.request_id = request_id
    started = time.time()
    response = await call_next(request)
    response.headers["X-Request-Id"] = request_id
    if request.url.path.startswith("/v1"):
        logger.info(
            "request",
            extra={
                "request_id": request_id,
                "path": request.url.path,
                "method": request.method,
                "status": response.status_code,
                "duration_ms": int((time.time() - started) * 1000),
                "client": _client_key(request),
            },
        )
    return response


def _client_key(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _error_response(request: Request, exc: APIError) -> JSONResponse:
    body = {
        "error": {
            "code": exc.code,
            "message": exc.message,
            "request_id": getattr(request.state, "request_id", None),
            "details": exc.details,
        }
    }
    headers = {}
    if exc.retry_after:
        headers["Retry-After"] = str(exc.retry_after)
    logger.warning(
        "api_error",
        extra={"request_id": getattr(request.state, "request_id", None), "error_code": exc.code, "status": exc.status},
    )
    return JSONResponse(status_code=exc.status, content=body, headers=headers)


@app.exception_handler(APIError)
async def api_error_handler(request: Request, exc: APIError):
    return _error_response(request, exc)


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    details = []
    for item in exc.errors()[:10]:
        details.append({"field": ".".join(str(p) for p in item.get("loc", [])[1:]), "message": item.get("msg")})
    api_exc = APIError(ErrorCode.INVALID_INPUT, "request body failed validation", status=422, details={"errors": details})
    return _error_response(request, api_exc)


@app.exception_handler(StarletteHTTPException)
async def http_handler(request: Request, exc: StarletteHTTPException):
    code = ErrorCode.NOT_FOUND if exc.status_code == 404 else ErrorCode.METHOD_NOT_ALLOWED
    if exc.status_code not in (404, 405):
        code = ErrorCode.INVALID_INPUT
    api_exc = APIError(code, str(exc.detail), status=exc.status_code)
    return _error_response(request, api_exc)


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception):
    logger.exception("unhandled", extra={"request_id": getattr(request.state, "request_id", None)})
    api_exc = APIError(ErrorCode.INTERNAL, "internal error", status=500)
    return _error_response(request, api_exc)


# ---------------------------------------------------------------- static downloads
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
DOWNLOADS = {
    # path -> (bundled file, ASCII name, display name, media type)
    "knee-app.apk": ("knee-app.apk", "knee-app.apk", "تمارين-الركبة.apk", "application/vnd.android.package-archive"),
}


# ---------------------------------------------------------------- helpers
def _base_url(request: Request) -> str:
    if settings.public_base_url:
        return settings.public_base_url
    return str(request.base_url).rstrip("/")


def _job_view(job: Dict[str, Any], request: Request) -> Dict[str, Any]:
    base = _base_url(request)
    view = {
        "job_id": job["id"],
        "status": job["status"],
        "tier": job["tier"],
        "created_at": job["created_at"],
        "updated_at": job["updated_at"],
        "request_id": job["request_id"],
        "params": {k: v for k, v in job["params"].items() if k != "source_ref"},
        "result": None,
        "error": job["error"],
    }
    if job["status"] == "succeeded" and job["result"]:
        result = dict(job["result"])
        result["video_url"] = f"{base}/v1/jobs/{job['id']}/video"
        view["result"] = result
    if job.get("params", {}).get("kind") == "scene":
        shots = job["params"].get("shots") or []
        done = len(job["params"].get("shot_jobs") or [])
        view["progress"] = {"shots_done": done, "shot_count": len(shots)}
    if job.get("waiting_for"):
        view["waiting_for"] = job["waiting_for"]
        view["waiting_until"] = job.get("waiting_until")
        view["poll_after_s"] = 60
    elif job["status"] in ("queued", "running"):
        view["poll_after_s"] = 2
    return view


def _max_shots_per_scene() -> int:
    """Read at request time so an operator (or a test) can raise it without a rebuild."""
    try:
        return max(1, int(os.getenv("MAX_SHOTS_PER_SCENE", str(settings.max_shots_per_scene))))
    except ValueError:
        return settings.max_shots_per_scene


def _job_video_path(state: Any, job_id: str) -> str:
    return os.path.join(state.data_dir, "videos", f"{job_id}.mp4")


def _load_job(state: Any, job_id: str) -> Optional[Dict[str, Any]]:
    """Local store first, then the durable copy on the Hub (a restart wipes the local disk)."""
    job = state.store.get(job_id)
    if job:
        return job
    record = persist.load_job(job_id)
    if record:
        record.setdefault("created_ts", 0)
    return record


def _ensure_video(state: Any, job_id: str, path: str) -> bool:
    """The clip is on local disk, or it comes back from the durable copy."""
    if os.path.exists(path):
        return True
    return persist.fetch_video(job_id, path)


def _frame_from_job(state: Any, job_id: str, timestamp_s: Optional[float]) -> bytes:
    """Read a frame out of a finished job's clip, for chaining. CPU only, no GPU, no quota."""
    job = _load_job(state, job_id)
    if not job:
        raise APIError(ErrorCode.JOB_NOT_FOUND, f"no job {job_id} to take a frame from", status=404)
    if job["status"] != "succeeded":
        raise APIError(
            ErrorCode.JOB_NOT_READY,
            f"job {job_id} is {job['status']}; wait for it to succeed before chaining from it",
            status=409,
            details={"status": job["status"]},
            retry_after=2,
        )
    path = _job_video_path(state, job_id)
    if not _ensure_video(state, job_id, path):
        raise APIError(ErrorCode.JOB_EXPIRED, "that clip expired; its frames are gone", status=410)
    return frames.extract_frame(path, timestamp_s)


# ---------------------------------------------------------------- endpoints
@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def index():
    return HTMLResponse(
        f"""<!doctype html><html><head><meta charset="utf-8"><title>{TITLE}</title>
<style>body{{font:16px/1.6 system-ui,sans-serif;max-width:760px;margin:48px auto;padding:0 20px;color:#111}}
code,pre{{background:#f4f4f5;border-radius:6px}}pre{{padding:14px;overflow:auto}}a{{color:#0b62d6}}</style></head><body>
<h1>{TITLE}</h1>
<p>Free, asynchronous animation API. POST a still image, poll a job, download an MP4.</p>
<pre>curl -X POST {settings.public_base_url or ''}/v1/generate \\
  -H 'Content-Type: application/json' \\
  -d '{{"image_url":"https://example.com/still.jpg","duration_s":5,"motion":"push_in"}}'</pre>
<p><a href="/docs">Interactive docs</a> · <a href="/openapi.json">OpenAPI</a> ·
<a href="/v1/models">Models</a> · <a href="/v1/limits">Limits</a> ·
<a href="/health">Health</a> · <a href="/ready">Ready</a></p>
<p>Version {settings.version}.</p></body></html>"""
    )


@app.get("/dl/{name}", include_in_schema=False)
async def download(name: str):
    """Static files shipped in the image (an APK, say). Independent of the API routes above."""
    entry = DOWNLOADS.get(name)
    if not entry:
        raise APIError(ErrorCode.NOT_FOUND, f"no download named {name}", status=404)
    filename, ascii_name, display_name, media_type = entry
    path = os.path.join(STATIC_DIR, filename)
    if not os.path.exists(path):
        raise APIError(ErrorCode.NOT_FOUND, f"{name} is not bundled in this build", status=404)
    disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(display_name)}"
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Content-Disposition": disposition, "Cache-Control": "public, max-age=86400"},
    )


@app.get("/health")
async def health():
    """Liveness plus the one thing that can rot silently: durable job records."""
    persist_state = persist.stats()
    return {
        "status": "ok",
        "version": settings.version,
        "uptime_s": int(time.time() - STARTED_AT),
        "persist": persist_state,
        "alerts": {
            "persist_degraded": bool(
                persist_state.get("enabled")
                and (
                    persist_state.get("consecutive_failures", 0) >= 3
                    or persist_state.get("failures_today", 0) >= 2
                )
            )
        },
    }


@app.get("/ready")
async def ready(request: Request):
    problems = []
    if not shutil.which("ffmpeg") and not os.path.exists(ffmpeg_bin()):
        problems.append("ffmpeg missing")
    if not shutil.which("ffprobe") and not os.path.exists(ffprobe_bin()):
        problems.append("ffprobe missing")
    try:
        free_mb = shutil.disk_usage(request.app.state.data_dir).free // (1024 * 1024)
    except OSError:
        free_mb = 0
    if free_mb < settings.disk_min_free_mb:
        problems.append(f"disk free {free_mb}MB below {settings.disk_min_free_mb}MB")
    selftest = request.app.state.selftest
    if not selftest.get("ok"):
        problems.append("renderer self-test failed")
    payload = {
        "status": "ready" if not problems else "degraded",
        "checks": {
            "ffmpeg": "ffmpeg missing" not in problems,
            "ffprobe": "ffprobe missing" not in problems,
            "disk_free_mb": free_mb,
            "renderer_selftest_ms": selftest.get("ms"),
        },
        "problems": problems,
        "version": settings.version,
    }
    return JSONResponse(status_code=200 if not problems else 503, content=payload)


@app.post("/v1/generate", response_model=JobAccepted, status_code=202)
async def generate(body: GenerateRequest, request: Request):
    state = request.app.state
    key = _client_key(request)
    allowed, retry_after = state.limiter.allow(key)
    if not allowed:
        raise APIError(
            ErrorCode.RATE_LIMITED,
            f"rate limit is {settings.rate_limit_per_hour} requests/hour per client",
            status=429,
            details={"limit_per_hour": settings.rate_limit_per_hour, "burst": settings.rate_limit_burst},
            retry_after=retry_after,
        )

    idem = request.headers.get("idempotency-key") or getattr(body, "idempotency_key", None)
    if idem:
        existing = state.store.find_by_idempotency(idem)
        if existing:
            view = _job_view(existing, request)
            return JSONResponse(
                status_code=200,
                content={
                    "job_id": existing["id"],
                    "status": existing["status"],
                    "tier": existing["tier"],
                    "created_at": existing["created_at"],
                    "status_url": f"{_base_url(request)}/v1/jobs/{existing['id']}",
                    "video_url": (view["result"] or {}).get("video_url"),
                    "request_id": existing["request_id"],
                },
                headers={"X-Idempotent-Replay": "true"},
            )

    if state.runner.depth() >= settings.queue_capacity:
        raise APIError(
            ErrorCode.QUEUE_FULL,
            "queue is full, retry shortly",
            status=429,
            details={"queue_capacity": settings.queue_capacity},
            retry_after=5,
        )

    body_dict = body.model_dump()
    if body_dict.get("from_job") and (body_dict.get("image_url") or body_dict.get("image_base64")):
        raise APIError(
            ErrorCode.IMAGE_REQUIRED,
            "send exactly one of image_url, image_base64 or from_job",
            status=422,
            details={"field": "from_job"},
        )
    if body_dict.get("from_job"):
        body_dict["_from_job_image"] = await asyncio.to_thread(
            _frame_from_job, state, body_dict["from_job"], body_dict.get("from_timestamp_s")
        )
        body_dict["source_ref"] = f"{body_dict['from_job']}@{body_dict.get('from_timestamp_s', 'last')}"
    quota_snapshot = scene.quota_snapshot(state.store, settings)
    if quota_snapshot["exhausted"] and str(body_dict.get("tier") or "auto").lower() == "generative":
        raise APIError(
            ErrorCode.GPU_QUOTA_EXHAUSTED,
            "the free ZeroGPU allowance is spent, so this job was refused before touching the GPU",
            status=503,
            details={"quota": quota_snapshot, "use_instead": "tier=auto (deterministic clip) or retry after the reset"},
            retry_after=max(60, int(quota_snapshot["exhausted_until_unix"] - time.time())),
        )
    tier = str(body.tier or "generative").lower()   # the strict tier check runs again below, before the job
    params, image = await asyncio.to_thread(normalize_request, body_dict, settings)
    if tier != "2.5d":
        params["output_width"] = body.output_width
        params["output_height"] = body.output_height
    audio = params.pop("_audio_bytes", None)
    job = state.store.create("2.5d" if tier == "2.5d" else "still2motion", params, request.state.request_id, idem)
    await asyncio.to_thread(store_upload, state.data_dir, job["id"], image)
    if audio:
        await asyncio.to_thread(_store_narration, state.data_dir, job["id"], audio)
    await state.runner.submit(job["id"])

    base = _base_url(request)
    return JSONResponse(
        status_code=202,
        content={
            "job_id": job["id"],
            "status": "queued",
            "tier": job["tier"],
            "created_at": job["created_at"],
            "status_url": f"{base}/v1/jobs/{job['id']}",
            "video_url": None,
            "quota": quota_snapshot,
            "request_id": request.state.request_id,
        },
        headers={"Location": f"{base}/v1/jobs/{job['id']}"},
    )


@app.get("/v1/jobs/{job_id}", response_model=JobView)
async def get_job(job_id: str, request: Request):
    job = await asyncio.to_thread(_load_job, request.app.state, job_id)
    if not job:
        raise APIError(ErrorCode.JOB_NOT_FOUND, f"no job {job_id}", status=404)
    return _job_view(job, request)


@app.get("/v1/jobs/{job_id}/video")
async def get_video(job_id: str, request: Request):
    job = await asyncio.to_thread(_load_job, request.app.state, job_id)
    if not job:
        raise APIError(ErrorCode.JOB_NOT_FOUND, f"no job {job_id}", status=404)
    if job["status"] != "succeeded":
        raise APIError(
            ErrorCode.JOB_NOT_READY,
            f"job is {job['status']}",
            status=409,
            details={"status": job["status"]},
            retry_after=2,
        )
    path = os.path.join(request.app.state.data_dir, "videos", f"{job_id}.mp4")
    if not await asyncio.to_thread(_ensure_video, request.app.state, job_id, path):
        raise APIError(ErrorCode.JOB_EXPIRED, "video expired; results are kept for a limited time", status=410)
    return FileResponse(path, media_type="video/mp4", filename=f"{job_id}.mp4")


@app.post("/v1/jobs/{job_id}/frame", response_model=FrameResult)
async def job_frame(job_id: str, body: FrameRequest, request: Request):
    """One frame of a finished clip, ready to be fed back into POST /v1/generate as the next shot."""
    state = request.app.state
    engine = (body.engine or "local").lower()
    if engine not in ("local", "space"):
        raise APIError(ErrorCode.INVALID_INPUT, "engine must be local or space", status=422)
    job = _load_job(state, job_id)
    if not job:
        raise APIError(ErrorCode.JOB_NOT_FOUND, f"no job {job_id}", status=404)
    if job["status"] != "succeeded":
        raise APIError(
            ErrorCode.JOB_NOT_READY,
            f"job is {job['status']}",
            status=409,
            details={"status": job["status"]},
            retry_after=2,
        )
    path = _job_video_path(state, job_id)
    if not _ensure_video(state, job_id, path):
        raise APIError(ErrorCode.JOB_EXPIRED, "clip expired; its frames are gone", status=410)

    if engine == "space":
        out = os.path.join(state.data_dir, "frames", f"{job_id}_{body.timestamp_s or 'last'}.png")
        got = await asyncio.to_thread(
            generative.extract_frame, path, body.timestamp_s if body.timestamp_s is not None else 0.0, out
        )
        if not got:
            raise APIError(ErrorCode.GENERATIVE_FAILED, "the Space could not extract a frame", status=502)
        with open(got, "rb") as fh:
            data = fh.read()
    else:
        data = await asyncio.to_thread(frames.extract_frame, path, body.timestamp_s)

    return {
        "job_id": job_id,
        "timestamp_s": body.timestamp_s,
        "engine": engine,
        "media_type": "image/png",
        "bytes": len(data),
        "image_base64": base64.b64encode(data).decode(),
        "next_step": {
            "how": "POST /v1/generate with from_job and (optionally) from_timestamp_s, or with this image_base64",
            "chain": {"from_job": job_id, "from_timestamp_s": body.timestamp_s},
        },
    }


@app.delete("/v1/jobs/{job_id}")
async def cancel_job(job_id: str, request: Request):
    store = request.app.state.store
    job = store.get(job_id)
    if not job:
        raise APIError(ErrorCode.JOB_NOT_FOUND, f"no job {job_id}", status=404)
    if job["status"] == "queued":
        store.update(job_id, status="canceled", error={"code": ErrorCode.JOB_CANCELED, "message": "canceled by client"})
        return {"job_id": job_id, "status": "canceled"}
    if job["status"] == "running":
        raise APIError(ErrorCode.JOB_NOT_READY, "a running render cannot be canceled", status=409, details={"status": "running"})
    return {"job_id": job_id, "status": job["status"]}


@app.get("/v1/models")
async def models():
    return {
        "models": [
            {
                "id": "still2motion",
                "kind": "deterministic-image-animation",
                "available": True,
                "notes": "Camera move, breathing, light drift, dust, grain. CPU only, no quota. Cannot invent new poses.",
                "limits": {
                    "duration_s": [settings.min_duration_s, settings.max_duration_s],
                    "fps": [settings.min_fps, settings.max_fps],
                    "max_width": settings.max_width,
                    "max_height": settings.max_height,
                    "motions": list(still2motion.MOTIONS),
                },
            },
            {
                "id": "still2motion_fast",
                "kind": "deterministic-image-animation",
                "available": True,
                "notes": "Automatic fallback when the full-quality attempt fails: smaller frame, fewer effects.",
                "limits": {"max_side": 640, "fps_max": 18},
            },
            {
                "id": "2.5d",
                "kind": "depth-parallax-talking-still",
                "available": bool(settings.enable_2p5d),
                "notes": (
                    "The Kemet 2.5D renderer: one plate, a depth map, a forward push and a mouth that follows "
                    "narration. CPU only and it never touches the GPU allowance. It never degrades: a plate it "
                    "cannot carry is rejected, not turned into a weaker clip. PAUSED until the station ships its "
                    "v50 plate-acceptance metric, so the tier is off and says so."
                ),
                "limits": {
                    "duration_s": [settings.min_duration_s, settings.max_duration_s],
                    "fps": [30, 30],
                    "render_res": f"{settings.two_point5d_render_w}x{settings.two_point5d_render_h}",
                    "delivery_res_default": f"{settings.two_point5d_out_w}x{settings.two_point5d_out_h}",
                    "dolly": [0.02, settings.two_point5d_max_dolly],
                    "plate_min_side": 640,
                    "plate_max_aspect": 0.75,
                    "known_failures": [
                        "a close-up that fills the frame has almost no depth to move through (flat zoom)",
                        "night plates: the depth model reads them weakly",
                        "water: the largest source of tearing in the station's own tests",
                        "forward push only: no rotation and no lateral move",
                    ],
                },
            },
            {
                "id": "generative_space",
                "kind": "generative-image-to-video",
                "available": bool(settings.generative_enabled) and not generative.quota_blocked(),
                "notes": "Calls a public Hugging Face Space (someone else's GPU). Queue time and completion are not guaranteed. The account's free ZeroGPU allowance is ~4-5 runs per day (runs, not GPU-seconds) and is shared with the operator's production station. When the quota is gone the API records it and serves the deterministic tier instead, marking the job degraded.",
                "limits": {
                    "timeout_s": settings.generative_timeout_s,
                    "queue": "unknown, set by the Space",
                    "runs_per_day": [settings.gpu_daily_runs, settings.gpu_daily_runs_high],
                    "quota_unit": "runs",
                },
            },
        ],
        "default": "still2motion",
    }


@app.get(
    "/v1/limits",
    description=(
        "Live limits. tier_generative.quota_model is 'runs per day, not GPU-seconds': the account's free "
        "ZeroGPU allowance is about 4-5 generative runs a day for the whole Hugging Face account (measured "
        "2026-12-15: 4 runs completed, the 5th refused) and is shared with the operator's Kemet production "
        "station. runs_used_today counts only the runs this API started since 00:00 UTC, so runs_remaining "
        "is an upper bound. A request that cannot get a run still succeeds with result.degraded=true and "
        "result.generative_fallback, never a silently different clip."
    ),
)
async def limits(request: Request):
    state = request.app.state
    now = time.time()
    day_start = now - (now % 86400)  # 00:00 UTC
    runs_used = state.store.count_gpu_runs_since(day_start)
    return {
        "service_version": settings.version,
        "tier_cpu": {
            "name": "still2motion",
            "quota": "none (CPU, no GPU seconds)",
            "duration_s": [settings.min_duration_s, settings.max_duration_s],
            "fps": [settings.min_fps, settings.max_fps],
            "resolution": {"min_side": settings.min_side, "max_width": settings.max_width, "max_height": settings.max_height},
            "image_max_bytes": settings.max_image_bytes,
            "typical_render_s": "2-15 for 5s at 720x1280",
        },
        "tier_2p5d": {
            "name": "2.5d",
            "available": bool(settings.enable_2p5d),
            "status": "enabled" if settings.enable_2p5d else "paused until the station's v50 plate metric",
            "quota": "none (CPU, no GPU seconds)",
            "fps": 30,
            "render_res": f"{settings.two_point5d_render_w}x{settings.two_point5d_render_h}",
            "delivery_res_default": f"{settings.two_point5d_out_w}x{settings.two_point5d_out_h}",
            "dolly": [0.02, settings.two_point5d_max_dolly],
            "plate": {"min_side": 640, "max_aspect": 0.75},
            "upscale_available": bool(settings.upscale_available),
            "upscale_default": False,
            "upscale_factor_from_output_size": True,
            "upscale_note": (
                "send upscale:true to have the rendered clip upscaled by a real model on a public Hugging Face "
                "Space instead of the built-in lanczos scale. Measured on this free host 2026-12-17 "
                "(job_c212f4844c184a8e): a 2.0 s clip took 122 s end to end, of which the upscale step alone was "
                "50.3 s, i.e. about 25 s per second of video (the Space's own contract quotes 13 s). A 5 s clip "
                "is therefore roughly 4 minutes. The Space returns mpeg4 with no audio track, so the clip is "
                "re-encoded to h264 and the narration remuxed back. The factor follows output_width/output_height "
                "(a whole multiple of the 540x960 render); a size that is not a clean multiple is a 422. Off by "
                "default for that cost."
            ),
            "typical_render_s": "12-20 per 4s clip on 1 core at 720x1280; the free host is slower",
            "memory_measured_mb": {
                "1080x1920_render": 553,
                "810x1440_render": 553,
                "720x1280_render": 367,
                "540x960_render": 386,
                "depth_pass": 322,
                "note": "whole process tree (renderer + ffmpeg) on a 512 MB instance: only the smaller sizes fit",
            },
        },
        "tier_generative": {
            "name": "generative_space",
            "available": bool(settings.generative_enabled) and not generative.quota_blocked(),
            "quota": generative.quota_status(),
            "quota_model": "runs per day, not GPU-seconds",
            "quota_unit": "one run = one image-to-video generation started on a ZeroGPU Space",
            "runs_per_day_measured": {
                "low": settings.gpu_daily_runs,
                "high": settings.gpu_daily_runs_high,
                "measured_by": "the operator's production station on 2026-12-15: 4 runs completed, the 5th was refused",
            },
            "runs_used_today": runs_used,
            "runs_remaining": max(0, settings.gpu_daily_runs - runs_used),
            "runs_counted_from": "runs this API started since 00:00 UTC; the account is shared, so runs_remaining is an upper bound",
            "shared_with": "the operator's Kemet production station (same Hugging Face account and token)",
            "how": "queues a job on a public Hugging Face Space; the GPU is the Space owner's",
            "guarantees": "none: queue length, cold starts and endpoint changes are outside our control",
            "quota_rule": "ZeroGPU quota is charged per token, not per Space: every generative run this API starts spends one of the same ~4-5 daily runs the station needs",
        },
        "rate_limit": {
            "per_hour_per_client": settings.rate_limit_per_hour,
            "burst": settings.rate_limit_burst,
            "key": "client IP (X-Forwarded-For aware)",
        },
        "queue": {"capacity": settings.queue_capacity, "depth": state.runner.depth()},
        "retention": {"video_ttl_s": settings.job_ttl_s, "job_row_ttl_s": settings.job_row_ttl_s},
        "notes": [
            "Results are deleted after the retention window; download promptly.",
            "Same seed + same image + same params gives the same clip.",
            "Generative motion (public Space) is on by default, but its queue time and duration are not guaranteed and it depends on a shared free GPU allowance of ~4-5 runs per day (runs, not GPU-seconds); a degraded job says so in result.generative_fallback.",
            "The generative quota is shared with the operator's production station: a run spent here is a run the station cannot use, and runs_remaining cannot see the station's runs.",
        ],
    }


@app.get("/v1/quota")
async def quota(request: Request):
    """The shared GPU allowance as this service can see it, plus the operator-declared state."""
    return scene.quota_snapshot(request.app.state.store, settings)


@app.post("/v1/shots", status_code=202)
async def shots(body: ShotsRequest, request: Request):
    """A scene in one call: N prompts, one plate, chained on the CPU, stitched on the CPU."""
    state = request.app.state
    allowed, retry_after = state.limiter.allow(_client_key(request))
    if not allowed:
        raise APIError(
            ErrorCode.RATE_LIMITED,
            f"rate limit is {settings.rate_limit_per_hour} requests/hour per client",
            status=429,
            details={"limit_per_hour": settings.rate_limit_per_hour, "burst": settings.rate_limit_burst},
            retry_after=retry_after,
        )

    tier = str(body.tier or "generative").lower()
    if tier not in ("auto", "still2motion", "generative", "2.5d"):
        raise APIError(
            ErrorCode.INVALID_INPUT,
            "tier must be auto, generative, still2motion or 2.5d",
            status=422,
            details={"field": "tier"},
        )

    shot_defs = [s.model_dump() for s in body.shots]
    if not shot_defs and body.prompts:
        shot_defs = [{"prompt": p} for p in body.prompts]
    if not shot_defs and body.prompt:
        shot_defs = [{"prompt": body.prompt}]
    if not shot_defs:
        raise APIError(ErrorCode.INVALID_INPUT, "send prompts[] or shots[]", status=422, details={"field": "prompts"})
    cap = _max_shots_per_scene()
    if len(shot_defs) > cap:
        raise APIError(
            ErrorCode.TIER_TOO_HEAVY,
            f"this deployment renders at most {cap} shot per scene",
            status=422,
            details={
                "max_shots": cap,
                "why": "the free host has 0.1 vCPU; several shots in one job starve the API and the "
                "instance restarts mid-scene",
                "use_instead": "one shot per call, chained with POST /v1/jobs/{id}/frame and from_job",
                "chain_example": {
                    "step1": {"POST": "/v1/shots", "body": {"image_base64": "...", "prompts": ["shot 1"]}},
                    "step2": {"POST": "/v1/jobs/<job_id>/frame", "body": {}},
                    "step3": {"POST": "/v1/generate", "body": {"from_job": "<job_id>", "prompt": "shot 2"}},
                },
            },
        )
    if len(shot_defs) > scene.MAX_SHOTS:
        raise APIError(
            ErrorCode.INVALID_INPUT,
            f"at most {scene.MAX_SHOTS} shots in one scene",
            status=422,
            details={"field": "shots", "max": scene.MAX_SHOTS},
        )
    for index, shot in enumerate(shot_defs):
        duration = float(shot.get("duration_s") or body.duration_s)
        if not (settings.min_duration_s <= duration <= settings.max_duration_s):
            raise APIError(
                ErrorCode.INVALID_INPUT,
                f"shots[{index}].duration_s must be between {settings.min_duration_s} and {settings.max_duration_s}",
                status=422,
                details={"field": f"shots[{index}].duration_s"},
            )
        shot["duration_s"] = duration
        if shot.get("seed") is None and body.seed is not None:
            shot["seed"] = int(body.seed) + index

    if sum([bool(body.image_url), bool(body.image_base64), bool(body.from_job)]) != 1:
        raise APIError(
            ErrorCode.IMAGE_REQUIRED,
            "send exactly one of image_url, image_base64 or from_job",
            status=422,
            details={"field": "image_url"},
        )

    quota_snapshot = scene.quota_snapshot(state.store, settings)
    if quota_snapshot["exhausted"] and tier == "generative":
        raise APIError(
            ErrorCode.GPU_QUOTA_EXHAUSTED,
            "the free ZeroGPU allowance is spent, so this scene was refused before touching the GPU",
            status=503,
            details={"quota": quota_snapshot, "use_instead": "tier=still2motion (CPU, no quota) or retry after the reset"},
            retry_after=max(60, int(quota_snapshot["exhausted_until_unix"] - time.time())),
        )

    if body.from_job:
        image = await asyncio.to_thread(_frame_from_job, state, body.from_job, body.from_timestamp_s)
        source, source_ref = "frame", f"{body.from_job}@{body.from_timestamp_s or 'last'}"
    elif body.image_url:
        image = await asyncio.to_thread(fetch_image_bytes, body.image_url, settings)
        source, source_ref = "url", body.image_url[:300]
    else:
        image = await asyncio.to_thread(decode_base64_image, body.image_base64, settings)
        source, source_ref = "base64", ""

    params = {
        "kind": "scene",
        "shots": shot_defs,
        "duration_s": body.duration_s,
        "tier": tier,
        "fps": body.fps,
        "width": body.width,
        "height": body.height,
        "motion": body.motion,
        "seed": body.seed,
        "prompt": body.prompt,
        "stitch": bool(body.stitch),
        "output_width": body.output_width or None,
        "output_height": body.output_height or None,
        "source": source,
        "source_ref": source_ref,
    }
    job = state.store.create("scene", params, request.state.request_id)
    await asyncio.to_thread(store_upload, state.data_dir, job["id"], image)
    await state.runner.submit(job["id"])
    base = _base_url(request)
    return JSONResponse(
        status_code=202,
        content={
            "job_id": job["id"],
            "status": "queued",
            "kind": "scene",
            "shot_count": len(shot_defs),
            "status_url": f"{base}/v1/jobs/{job['id']}",
            "video_url": None,
            "quota": quota_snapshot,
            "request_id": request.state.request_id,
        },
        headers={"Location": f"{base}/v1/jobs/{job['id']}"},
    )


@app.post("/v1/warmup", response_model=WarmupResult)
async def warmup(request: Request):
    started = time.time()
    data_dir = request.app.state.data_dir
    out = os.path.join(data_dir, "videos", "_warmup.mp4")
    try:
        import io

        import numpy as np
        from PIL import Image

        arr = np.zeros((320, 320, 3), dtype=np.uint8)
        arr[..., 1] = 90
        arr[..., 2] = 140
        buf = io.BytesIO()
        Image.fromarray(arr, "RGB").save(buf, format="PNG")
        still2motion.render(
            buf.getvalue(), out, duration_s=1.0, fps=12, width=160, height=160,
            motion="push_in", seed=1, grain=0.0, particles=False,
        )
    except Exception as exc:  # noqa: BLE001
        raise APIError(ErrorCode.RENDER_FAILED, f"warmup failed: {type(exc).__name__}", status=500)
    finally:
        if os.path.exists(out):
            os.remove(out)
    return {"ok": True, "warmup_ms": int((time.time() - started) * 1000), "version": settings.version}
