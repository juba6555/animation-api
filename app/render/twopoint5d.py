"""tier=2.5d: the Kemet 2.5D talking-still renderer (numpy + OpenCV + onnxruntime + ffmpeg).

CPU only: it never asks for a GPU second and never spends the ZeroGPU allowance. It also never
substitutes a weaker clip: a plate that cannot carry the move is rejected with a clear error.

Memory is the binding limit on this host (512 MB total), so the depth model is warmed in its own
process first (--depth-only, ~320 MB peak) and the render then runs from the cached depth map
(~370 MB peak at 720x1280). Both run one at a time, below the web server's priority.
"""
import json
import logging
import os
import subprocess
import sys
import time
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger("twopoint5d")

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "animate25d.py")
DEFAULT_MODELS_DIR = os.environ.get("ANIMATE_MODELS_DIR") or "/app/models"

# The plate has to survive a 9:16 frame: the renderer scales the plate to the frame height and
# crops the width, so a wide plate loses most of its pixels and a small plate has nothing to warp.
MIN_PLATE_SIDE = 640
MAX_PLATE_ASPECT = 0.75   # width/height; wider than 3:4 and the frame shows under 75% of the plate


class PlateRejected(Exception):
    """The plate cannot carry a 2.5D move. Callers turn this into a 4xx/failed job, never a clip."""

    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def check_plate(width: int, height: int, out_w: int, out_h: int) -> Dict[str, Any]:
    """Reject a plate the renderer would have to fake its way through. No silent downgrade."""
    if not width or not height:
        raise PlateRejected("PLATE_UNREADABLE", "the plate has no pixel dimensions")
    aspect = width / float(height)
    visible = min(1.0, (out_w / float(out_h)) / aspect) if aspect > 0 else 0.0
    details = {
        "plate_width": width,
        "plate_height": height,
        "plate_aspect": round(aspect, 4),
        "frame_aspect": round(out_w / float(out_h), 4),
        "visible_width_fraction": round(visible, 3),
    }
    if min(width, height) < MIN_PLATE_SIDE:
        raise PlateRejected(
            "PLATE_TOO_SMALL",
            f"the plate is {width}x{height}; 2.5d needs at least {MIN_PLATE_SIDE}px on the short side "
            "(it warps the plate, so a small plate shows its pixels)",
            details,
        )
    if aspect > MAX_PLATE_ASPECT:
        raise PlateRejected(
            "PLATE_WRONG_ASPECT",
            f"the plate is {width}x{height} ({aspect:.2f}:1); a {out_w}x{out_h} frame would show only "
            f"{visible * 100:.0f}% of its width. Send a portrait plate (9:16, or 3:4 at most)",
            details,
        )
    return {"visible_width_fraction": round(visible, 3), "plate_aspect": round(aspect, 4)}


def _run(cmd: list, timeout_s: float, stage: str) -> tuple:
    started = time.time()
    env = os.environ.copy()
    env["ANIMATE_MODELS_DIR"] = env.get("ANIMATE_MODELS_DIR") or DEFAULT_MODELS_DIR
    # ultrafast keeps libx264's buffers small: measured 486 MB -> 367 MB peak on the whole render
    env.setdefault("X264_PRESET", "ultrafast")
    env.setdefault("OMP_NUM_THREADS", "1")
    try:
        proc = subprocess.run(
            cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=max(30.0, timeout_s),
            preexec_fn=lambda: os.nice(10),
        )
    except subprocess.TimeoutExpired:
        raise TimeoutError(f"{stage} exceeded {int(timeout_s)}s")
    out = (proc.stdout or b"").decode("utf-8", "replace")
    err = (proc.stderr or b"").decode("utf-8", "replace")
    if proc.returncode != 0:
        if "FLAT SHOT" in err or "FLAT SHOT" in out:
            # the station's differential gate refused the plate: report the numbers, hand back no clip
            gate = [ln.strip() for ln in (out + err).splitlines() if "corr(" in ln or "GATE" in ln or "control" in ln]
            raise PlateRejected(
                "PLATE_FLAT_SHOT",
                "the station's differential gate refused this plate: the move does not beat a flat zoom "
                "(corr(flow,depth) must reach 0.30 and beat the analytic flat control by 0.15)",
                {"gate": gate[-4:]},
            )
        tail = err.strip().splitlines()[-6:]
        raise RuntimeError(f"{stage} failed (exit {proc.returncode}): " + " | ".join(tail)[:500])
    return round(time.time() - started, 1), [ln.strip() for ln in err.splitlines() if "WARNING" in ln][:4]


def silence_wav(path: str, duration_s: float) -> str:
    """The renderer always takes a wav; a still with no narration gets a silent one."""
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
         "-t", f"{duration_s:.3f}", path],
        check=True,
    )
    return path


def convert_audio(src: str, path: str, duration_s: float) -> str:
    """Any audio the caller sent -> 48k mono wav of the shot length."""
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-ar", "48000", "-ac", "1",
         "-t", f"{duration_s:.3f}", path],
        check=True,
    )
    return path


def _run_gate(npz_path: str, plate_path: str, timeout_s: float) -> Dict[str, Any]:
    """Run the station's gate on the render's own inputs. No gate, no clip: a broken gate fails the job."""
    if not os.path.exists(npz_path):
        raise RuntimeError("GATE_UNAVAILABLE: the render wrote no gate inputs")
    started = time.time()
    env = os.environ.copy()
    env["ANIMATE_MODELS_DIR"] = env.get("ANIMATE_MODELS_DIR") or DEFAULT_MODELS_DIR
    env.setdefault("OMP_NUM_THREADS", "1")
    try:
        proc = subprocess.run(
            [sys.executable, SCRIPT, plate_path, "--gate-only", npz_path],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=max(30.0, timeout_s),
            preexec_fn=lambda: os.nice(10),
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("GATE_UNAVAILABLE: the gate did not finish in %ds" % int(timeout_s))
    out = (proc.stdout or b"").decode("utf-8", "replace")
    for line in out.splitlines():
        if line.startswith("GATEJSON "):
            try:
                payload = json.loads(line[len("GATEJSON "):])
            except ValueError:
                raise RuntimeError("GATE_UNAVAILABLE: the gate printed unreadable output")
            payload["seconds"] = round(time.time() - started, 1)
            if proc.returncode not in (0, 1):
                raise RuntimeError("GATE_UNAVAILABLE: the gate exited %d" % proc.returncode)
            return payload
    tail = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-3:]
    raise RuntimeError("GATE_UNAVAILABLE: no gate verdict (exit %d) %s" % (proc.returncode, " | ".join(tail))[:400])


def render(
    plate_path: str,
    wav_path: str,
    out_path: str,
    *,
    duration_s: float,
    dolly: float = 0.08,
    steady: bool = False,
    clean: bool = False,
    seed: Optional[int] = None,
    render_w: int = 720,
    render_h: int = 1280,
    out_w: int = 1080,
    out_h: int = 1920,
    timeout_s: float = 900.0,
    keep_render_res: bool = False,
) -> Dict[str, Any]:
    """Render one 2.5D clip. Raises PlateRejected / TimeoutError / RuntimeError; never returns a short clip."""
    if not os.path.exists(SCRIPT):
        raise RuntimeError("the 2.5D renderer is not bundled in this build")
    if not os.path.exists(os.path.join(DEFAULT_MODELS_DIR, "depth_small.onnx")):
        raise RuntimeError(
            "the depth model is not in the image (ANIMATE_MODELS_DIR=%s)" % DEFAULT_MODELS_DIR
        )
    budget = float(timeout_s)
    # 1) depth map in its own process: the 100 MB model load is the memory peak, and it must not
    #    share a process with the render buffers
    used, _ = _run(
        [sys.executable, SCRIPT, plate_path, "--depth-only", "--res", f"{render_w}x{render_h}"],
        min(300.0, budget),
        "depth",
    )
    budget -= used
    if budget <= 30:
        raise TimeoutError("depth pass left no time for the render")
    # 2) the render itself, scaled to the delivery size in the same ffmpeg pass (one encode)
    if keep_render_res:
        # a model upscale follows, so do not spend an encode on the lanczos scale first
        out_w, out_h = render_w, render_h
    gate_npz = out_path + ".gate.npz"
    cmd = [
        sys.executable, SCRIPT, plate_path, wav_path, out_path,
        "--dur", f"{duration_s:.3f}",
        "--dolly", f"{dolly:.3f}",
        "--res", f"{render_w}x{render_h}",
        "--out-res", f"{out_w}x{out_h}",
        # the station's differential gate runs in its own process (see LOCAL PATCH 5): the render hands it
        # its exact inputs instead of running it beside the render buffers
        "--gate-dump", gate_npz,
    ]
    if steady:
        cmd.append("--steady")
    if clean:
        cmd.append("--clean")
    if seed is not None:
        cmd += ["--seed", str(int(seed))]
    render_s, warnings = _run(cmd, budget, "render")
    if not os.path.exists(out_path) or os.path.getsize(out_path) < 10_000:
        raise RuntimeError("the renderer finished without a usable file")
    # 3) the station's gate, alone. A gate that cannot run is a failure, never a pass.
    gate = _run_gate(gate_npz, plate_path, min(budget - render_s, 300.0))
    try:
        os.remove(gate_npz)
    except OSError:
        pass
    if not gate.get("ok"):
        raise PlateRejected(
            "PLATE_FLAT_SHOT",
            "the station's differential gate refused this plate: the move does not beat a flat zoom of the "
            "same plate (needs corr >= %.2f and a %.2f margin over the analytic flat control)"
            % (gate.get("min_corr", 0.30), gate.get("min_delta", 0.15)),
            {"gate": gate},
        )
    return {
        "engine": "2.5d",
        "render_res": f"{render_w}x{render_h}",
        "output_res": f"{out_w}x{out_h}",
        "upscaled": (render_w, render_h) != (out_w, out_h),
        "dolly": round(dolly, 3),
        "steady": bool(steady),
        "clean": bool(clean),
        "seed": seed,
        "depth_pass_s": used,
        "render_s": render_s,
        "degraded": False,
        "gpu_seconds_used": 0,
        # v51's own warning (it asks for --steady --clean when the camera move must be judged cleanly);
        # passed through verbatim instead of swallowed
        "renderer_warnings": warnings,
        "gate": gate,
        "gate_note": "the station's differential gate ran in its own process on the finished clip (corr>=0.30 and a 0.15 margin over the analytic flat control)",
    }
