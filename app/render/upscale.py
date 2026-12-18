"""Optional model upscale of a finished clip, on a public Hugging Face Space.

Measured 2026-12-17 against `mushroom2508/video_upscaler` (cpu-basic, no key, no ZeroGPU quota):
a 2.0 s 720x1280 clip came back 1080x1920 in 36 s wall. The contract quotes ~13 s per second of video;
allow ~20 s per second and a 300 s ceiling. The Space returns video only, so the narration is remuxed
back from our own clip here. The model is fixed server-side (`upscaler_name` is accepted but does not
change the model), so `upscaler_factor` is the only real control and 2.0 turns 540x960 into 1080x1920.
"""
import json
import logging
import os
import subprocess
import time
import uuid
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger("upscale")

SPACE = os.environ.get("UPSCALE_SPACE", "https://mushroom2508-video-upscaler.hf.space").rstrip("/")
MODEL_NAME = os.environ.get("UPSCALE_MODEL_NAME", "R-ESRGAN AnimeVideo")
FACTOR = float(os.environ.get("UPSCALE_FACTOR", "2.0"))


class UpscaleFailed(Exception):
    """The Space refused, timed out or returned nothing usable. The caller reports it, never hides it."""


def available() -> bool:
    return os.environ.get("UPSCALE_ENABLED", "1").strip().lower() not in ("0", "false", "no", "off")


def _upload(client: httpx.Client, src: str) -> str:
    upload_id = str(uuid.uuid4())
    # a unique file name every time: the Space caches on the name and would hand back an old result
    name = "clip_%s.mp4" % upload_id
    with open(src, "rb") as fh:
        resp = client.post(
            f"{SPACE}/gradio_api/upload",
            params={"upload_id": upload_id},
            files={"files": (name, fh, "video/mp4")},
        )
    if resp.status_code >= 400:
        raise UpscaleFailed(f"upload returned HTTP {resp.status_code}")
    try:
        path = resp.json()[0]
    except (ValueError, IndexError, KeyError):
        raise UpscaleFailed("upload returned no file path")
    if not isinstance(path, str) or not path:
        raise UpscaleFailed("upload returned an empty file path")
    return path


def _start(client: httpx.Client, path: str, factor: float) -> str:
    body = {
        "data": [
            {"path": path, "meta": {"_type": "gradio.FileData"}},
            MODEL_NAME,
            False,      # as_gif
            1.0,        # speed_factor
            True,       # half_precision
            192,        # tile
            8,          # tile_overlap
            factor,     # upscaler_factor
            8,          # workers
        ]
    }
    resp = client.post(f"{SPACE}/gradio_api/call/start_upscaler", json=body)
    if resp.status_code >= 400:
        raise UpscaleFailed(f"start_upscaler returned HTTP {resp.status_code}")
    event_id = (resp.json() or {}).get("event_id")
    if not event_id:
        raise UpscaleFailed("start_upscaler returned no event_id")
    return str(event_id)


def _wait(client: httpx.Client, event_id: str, deadline: float) -> str:
    """Read the SSE stream until `complete`. A null payload means the Space rejected the job."""
    with client.stream("GET", f"{SPACE}/gradio_api/call/start_upscaler/{event_id}") as stream:
        if stream.status_code >= 400:
            raise UpscaleFailed(f"result stream returned HTTP {stream.status_code}")
        event = None
        for line in stream.iter_lines():
            if time.time() > deadline:
                raise UpscaleFailed("the Space did not finish before the deadline")
            line = line.strip()
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
                continue
            if not line.startswith("data:"):
                continue
            payload = line.split(":", 1)[1].strip()
            if event != "complete":
                continue
            if payload in ("null", ""):
                raise UpscaleFailed("the Space returned an empty result (it rejected the job)")
            try:
                data = json.loads(payload)
                url = data[0].get("url") or ""
            except (ValueError, IndexError, KeyError, TypeError):
                raise UpscaleFailed("the Space returned an unreadable result")
            if not url:
                raise UpscaleFailed("the Space returned a result with no download URL")
            return url
    raise UpscaleFailed("the result stream ended without a verdict")


def upscale(src: str, out_path: str, *, factor: float = FACTOR, timeout_s: float = 300.0,
            target: Optional[tuple] = None) -> Dict[str, Any]:
    """Upscale `src` and write `out_path` with the original audio back. Raises UpscaleFailed."""
    if not available():
        raise UpscaleFailed("the upscaler is disabled on this deployment (UPSCALE_ENABLED)")
    started = time.time()
    deadline = started + max(60.0, timeout_s)
    raw = out_path + ".raw.mp4"
    try:
        with httpx.Client(timeout=httpx.Timeout(60.0, read=120.0), follow_redirects=True) as client:
            path = _upload(client, src)
            event_id = _start(client, path, factor)
            logger.info("upscale started", extra={"event_id": event_id, "factor": factor})
            url = _wait(client, event_id, deadline)
            with client.stream("GET", url) as resp:
                if resp.status_code >= 400:
                    raise UpscaleFailed(f"download returned HTTP {resp.status_code}")
                with open(raw, "wb") as fh:
                    for chunk in resp.iter_bytes():
                        fh.write(chunk)
        if not os.path.exists(raw) or os.path.getsize(raw) < 10_000:
            raise UpscaleFailed("the Space returned an empty file")
        dims = _probe_dims(raw)
        # the Space drops the audio track and returns mpeg4: put our audio back and re-encode to the
        # h264/yuv420p every other tier delivers, so a 2.5d clip plays anywhere the rest do
        # The Space rounds the result to an even width (1.5x of 540 came back 808, not 810), so scale to
        # the size the caller actually asked for when it is off by a pixel or two.
        scale = []
        if target and dims != tuple(target):
            scale = ["-vf", "scale=%d:%d:flags=lanczos" % (int(target[0]), int(target[1]))]
        # -threads 1 on both sides is not tuning: libx264 sizes its thread pool from the cores the
        # container reports, and on the free host that is what pushed the instance over 512 MB and
        # restarted it mid-encode (2026-12-17 07:17Z). One thread measures 90 MB instead of 208 MB.
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-threads", "1", "-filter_threads", "1",
             "-i", raw, "-i", src,
             "-map", "0:v:0", "-map", "1:a?"] + scale + ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
             "-pix_fmt", "yuv420p", "-threads", "1", "-c:a", "aac", "-b:a", "192k", "-shortest", out_path],
            check=True,
        )
    finally:
        try:
            os.remove(raw)
        except OSError:
            pass
    out_dims = _probe_dims(out_path)
    expected = tuple(target) if target else dims
    if out_dims != expected:
        # a broken remux shows up here as a missing or wrong-sized video stream
        raise UpscaleFailed("the remuxed file is %dx%d, not the %dx%d that was asked for" % (out_dims + expected))
    return {
        "provider": SPACE.split("//")[-1],
        "model_name": MODEL_NAME,
        "factor": factor,
        "input_res": "%dx%d" % _probe_dims(src),
        "output_res": "%dx%d" % out_dims,
        "space_res": "%dx%d" % dims,
        # the Space's own size when it differs from what was asked for, so a snap is visible even though
        # the delivered file is exactly the requested size
        "snapped_to": "%dx%d" % tuple(target) if (target and dims != tuple(target)) else None,
        "seconds": round(time.time() - started, 1),
        "audio": "remuxed from the rendered clip (the Space returns video only)",
        "reencoded": "mpeg4 from the Space -> h264 yuv420p to match the other tiers",
    }


def _probe_dims(path: str) -> tuple:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", path],
        capture_output=True, text=True,
    )
    try:
        w, h = proc.stdout.strip().splitlines()[0].split("x")[:2]
        return int(w), int(h)
    except (IndexError, ValueError):
        raise UpscaleFailed("could not read the video's dimensions")
