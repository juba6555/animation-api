"""Frame extraction: the bridge between one clip and the next shot.

The Spaces expose `/extract_frame(video_path, timestamp)`, but that call queues on ZeroGPU and can be
refused when the account's allowance is gone. ffmpeg does the same job on our own CPU in milliseconds
and costs no quota, so it is the default engine here; the Space stays available as `engine="space"`.

Chaining a sequence: take the last frame of clip N, feed it back as the image of clip N+1. Same face,
same light, no extra GPU for the hand-off.
"""
import os
import subprocess
from typing import Optional

from .render.probe import ffmpeg_bin, ffprobe_bin

LAST_FRAME_BACKOFF_S = 0.05


def video_duration_s(video_path: str) -> float:
    try:
        out = subprocess.run(
            [ffprobe_bin(), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video_path],
            capture_output=True,
            timeout=30,
            check=False,
        )
        return float((out.stdout or b"0").decode().strip() or 0.0)
    except (ValueError, OSError, subprocess.SubprocessError):
        return 0.0


def _run(seek_args: list, video_path: str) -> bytes:
    cmd = [ffmpeg_bin(), "-v", "error", "-y"] + seek_args + [
        "-i", video_path, "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=60, check=False)
    return proc.stdout or b""


def extract_frame(video_path: str, timestamp_s: Optional[float] = None) -> bytes:
    """Return one PNG frame. `timestamp_s=None` means the last frame of the clip."""
    if timestamp_s is None:
        data = _run(["-sseof", "-0.15"], video_path)
        if not data:
            raise RuntimeError("ffmpeg could not read the last frame of the clip")
        return data
    ts = max(0.0, float(timestamp_s))
    duration = video_duration_s(video_path)
    if duration:
        ts = min(ts, max(0.0, duration - LAST_FRAME_BACKOFF_S))
    data = _run(["-ss", f"{ts:.3f}"], video_path)
    if not data:  # asked for a moment past the last frame: give it the last one instead
        data = _run(["-sseof", "-0.15"], video_path)
    if not data:
        raise RuntimeError(f"ffmpeg could not extract a frame at {ts:.3f}s")
    return data


def extract_frame_file(video_path: str, timestamp_s: Optional[float], out_path: str) -> str:
    data = extract_frame(video_path, timestamp_s)
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "wb") as fh:
        fh.write(data)
    return out_path
