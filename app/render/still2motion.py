"""Tier 1 renderer: deterministic still-image animation on CPU (no GPU, no quota).

The camera moves (push in / pull out / pan / handheld), the frame breathes,
light drifts, dust motes float and grain sits on top. It is not generative
motion: it cannot invent new poses. That limit is documented in /v1/models.
"""
import hashlib
import io
import math
import os
import subprocess
import time
from typing import Any, Dict, Optional, Tuple

import numpy as np
from PIL import Image, ImageOps

from .probe import ffmpeg_bin, validate

MOTIONS = ("push_in", "pull_out", "pan_right", "pan_left", "handheld")
OVERSCAN = 1.10


def load_image(data: bytes) -> Image.Image:
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"not a readable image: {exc}") from exc
    im = ImageOps.exif_transpose(im)
    return im.convert("RGB")


def _cover(im: Image.Image, w: int, h: int, overscan: float = OVERSCAN) -> Image.Image:
    tw, th = max(w, int(round(w * overscan))), max(h, int(round(h * overscan)))
    sw, sh = im.size
    scale = max(tw / sw, th / sh)
    nw, nh = max(tw, int(round(sw * scale))), max(th, int(round(sh * scale)))
    resized = im.resize((nw, nh), Image.LANCZOS)
    left = (nw - tw) // 2
    top = (nh - th) // 2
    return resized.crop((left, top, left + tw, top + th))


def _smoothstep(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * (3.0 - 2.0 * x)


def _camera(t: float, motion: str, rng: np.random.Generator) -> Tuple[float, float, float]:
    """Return (zoom, dx_px_factor, dy_px_factor) for progress t in [0,1]."""
    ease = _smoothstep(t)
    dx = dy = 0.0
    if motion == "push_in":
        zoom = 1.0 + 0.07 * ease
    elif motion == "pull_out":
        zoom = 1.07 - 0.07 * ease
    else:
        zoom = 1.02 + 0.02 * ease
    if motion == "pan_right":
        dx = 0.030 * (ease - 0.5)
    elif motion == "pan_left":
        dx = -0.030 * (ease - 0.5)
    elif motion == "handheld":
        ph = rng.uniform(0, math.tau)
        dx = 0.008 * math.sin(math.tau * 0.7 * t + ph) + 0.004 * math.sin(math.tau * 1.9 * t + ph * 1.7)
        dy = 0.006 * math.sin(math.tau * 0.5 * t + ph * 0.6) + 0.003 * math.sin(math.tau * 2.3 * t + ph)
    # breathing: a slow, tiny extra zoom so a still frame never looks frozen
    zoom *= 1.0 + 0.0035 * math.sin(math.tau * 0.9 * t)
    return zoom, dx, dy


def _vignette(w: int, h: int, strength: float = 0.14) -> np.ndarray:
    ys = np.linspace(-1.0, 1.0, h, dtype=np.float32)[:, None]
    xs = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
    r2 = xs * xs + ys * ys
    mask = 1.0 - strength * np.clip(r2 / 2.0, 0.0, 1.0)
    return mask.astype(np.float32)


def _motes(w: int, h: int, count: int, rng: np.random.Generator):
    xs = rng.uniform(0, w, count).astype(np.float32)
    ys = rng.uniform(0, h, count).astype(np.float32)
    radii = rng.uniform(1.2, 3.4, count).astype(np.float32)
    speeds = rng.uniform(0.004, 0.016, count).astype(np.float32)
    phases = rng.uniform(0, math.tau, count).astype(np.float32)
    gains = rng.uniform(4.0, 12.0, count).astype(np.float32)
    return xs, ys, radii, speeds, phases, gains


def render(
    image_bytes: bytes,
    out_path: str,
    duration_s: float,
    fps: int,
    width: int,
    height: int,
    motion: str = "push_in",
    seed: Optional[int] = None,
    grain: float = 2.2,
    particles: bool = True,
    deadline: Optional[float] = None,
) -> Dict[str, Any]:
    started = time.time()
    if motion not in MOTIONS:
        raise ValueError(f"unknown motion {motion}")
    seed_val = int(seed) if seed is not None else int.from_bytes(os.urandom(4), "big")
    rng = np.random.default_rng(seed_val)

    base = _cover(load_image(image_bytes), width, height)
    bw, bh = base.size
    total = max(1, int(round(duration_s * fps)))

    vig = _vignette(width, height)
    mx, my, mr, msp, mph, mgn = _motes(width, height, 34, rng)
    grain_sigma = float(max(0.0, grain))
    # Grain is drawn once into a slightly oversized pool and cropped at a random offset each frame.
    # Generating 3 full-frame gaussian arrays per frame cost ~25 ms at 720p on the free host's CPU;
    # cropping from a pool costs ~2 ms and still moves the grain every frame.
    grain_pool = None
    grain_slack_y = grain_slack_x = 0
    if grain_sigma > 0:
        grain_slack_y = max(1, height // 4)
        grain_slack_x = max(1, width // 4)
        grain_pool = rng.standard_normal((height + grain_slack_y, width + grain_slack_x), dtype=np.float32)
        grain_pool *= grain_sigma

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    cmd = [
        ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
        "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_path,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for i in range(total):
            if deadline is not None and time.time() > deadline:
                raise TimeoutError("render deadline exceeded")
            t = i / max(1, total - 1)
            zoom, dxf, dyf = _camera(t, motion, rng)
            s = 1.0 / zoom
            cx = bw / 2.0 + dxf * bw
            cy = bh / 2.0 + dyf * bh
            cx = min(max(cx, width * s / 2.0), bw - width * s / 2.0)
            cy = min(max(cy, height * s / 2.0), bh - height * s / 2.0)
            coeffs = (s, 0.0, cx - width * s / 2.0, 0.0, s, cy - height * s / 2.0)
            frame = base.transform((width, height), Image.AFFINE, coeffs, resample=Image.BICUBIC)

            arr = np.asarray(frame, dtype=np.float32)
            gain = 1.0 + 0.018 * math.sin(math.tau * 0.35 * t + 0.7)
            warm = 0.010 * math.sin(math.tau * 0.22 * t)
            arr[..., 0] *= gain * (1.0 + warm)
            arr[..., 1] *= gain
            arr[..., 2] *= gain * (1.0 - warm)

            if particles:
                for k in range(len(mx)):
                    px = mx[k] + 5.0 * math.sin(math.tau * 0.18 * t + mph[k])
                    py = (my[k] - msp[k] * height * t * 8.0) % height
                    _stamp(arr, px, py, mr[k], mgn[k] * (0.6 + 0.4 * math.sin(math.tau * 0.5 * t + mph[k])))

            np.multiply(arr, vig[..., None], out=arr)
            if grain_pool is not None:
                gy = int(rng.integers(0, grain_slack_y + 1))
                gx = int(rng.integers(0, grain_slack_x + 1))
                np.add(arr, grain_pool[gy:gy + height, gx:gx + width][..., None], out=arr)
            fade = min(1.0, t / 0.06) * min(1.0, (1.0 - t) / 0.06) if total > 6 else 1.0
            if fade < 1.0:
                arr *= 0.35 + 0.65 * fade
            np.clip(arr, 0.0, 255.0, out=arr)
            proc.stdin.write(arr.astype(np.uint8).tobytes())
        proc.stdin.close()
        err = proc.stderr.read().decode("utf-8", "replace")
        code = proc.wait(timeout=120)
    finally:
        if proc.poll() is None:
            proc.kill()
    if code != 0:
        raise RuntimeError(f"ffmpeg exited {code}: {err[:400]}")

    info = validate(out_path, width, height, duration_s)
    with open(out_path, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    info.update(
        {
            "path": out_path,
            "sha256": digest,
            "seed": seed_val,
            "motion": motion,
            "render_ms": int((time.time() - started) * 1000),
            "tier": "still2motion",
        }
    )
    return info


def _stamp(arr: np.ndarray, x: float, y: float, radius: float, gain: float) -> None:
    h, w = arr.shape[0], arr.shape[1]
    r = int(math.ceil(radius * 2))
    x0, x1 = int(x) - r, int(x) + r + 1
    y0, y1 = int(y) - r, int(y) + r + 1
    if x1 <= 0 or y1 <= 0 or x0 >= w or y0 >= h:
        return
    x0, x1 = max(0, x0), min(w, x1)
    y0, y1 = max(0, y0), min(h, y1)
    ys = np.arange(y0, y1, dtype=np.float32)[:, None] - y
    xs = np.arange(x0, x1, dtype=np.float32)[None, :] - x
    falloff = np.exp(-(xs * xs + ys * ys) / (2.0 * radius * radius)) * gain
    arr[y0:y1, x0:x1, :] += falloff[..., None]
