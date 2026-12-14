"""Validate a rendered file with ffprobe. A file only counts if it probes clean."""
import json
import shutil
import subprocess
from typing import Any, Dict


class ProbeError(RuntimeError):
    pass


def ffmpeg_bin() -> str:
    return shutil.which("ffmpeg") or "/usr/bin/ffmpeg"


def ffprobe_bin() -> str:
    return shutil.which("ffprobe") or "/usr/bin/ffprobe"


def probe_video(path: str) -> Dict[str, Any]:
    cmd = [
        ffprobe_bin(), "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", path,
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=60)
    if proc.returncode != 0:
        raise ProbeError(f"ffprobe failed: {proc.stderr.decode('utf-8', 'replace')[:300]}")
    data = json.loads(proc.stdout.decode("utf-8", "replace") or "{}")
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise ProbeError("no video stream in output")
    nb_frames = int(video.get("nb_frames") or 0)
    duration = float(video.get("duration") or data.get("format", {}).get("duration") or 0.0)
    if nb_frames <= 0 and duration <= 0:
        raise ProbeError("output has no frames")
    return {
        "codec": video.get("codec_name"),
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "pix_fmt": video.get("pix_fmt"),
        "fps": video.get("avg_frame_rate"),
        "nb_frames": nb_frames,
        "duration_s": round(duration, 3),
        "bytes": int(data.get("format", {}).get("size") or 0),
    }


def validate(path: str, width: int, height: int, min_duration_s: float) -> Dict[str, Any]:
    info = probe_video(path)
    if info["codec"] != "h264":
        raise ProbeError(f"unexpected codec {info['codec']}")
    if (info["width"], info["height"]) != (width, height):
        raise ProbeError(f"size mismatch {info['width']}x{info['height']} != {width}x{height}")
    if info["duration_s"] + 0.2 < min_duration_s:
        raise ProbeError(f"duration too short {info['duration_s']}s")
    return info
