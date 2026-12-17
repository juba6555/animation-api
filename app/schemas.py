"""Request/response models. Request models are permissive; validation lives in validate_request()."""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class GenerateRequest(BaseModel):
    image_url: Optional[str] = Field(default=None, description="Public http(s) URL of a still image (png/jpg/webp).")
    from_job: Optional[str] = Field(
        default=None,
        description="Chain a shot: use a frame of this finished job's clip as the input image.",
    )
    from_timestamp_s: Optional[float] = Field(
        default=None,
        description="With from_job: which frame to take. Omit for the last frame (the usual chain).",
    )
    image_base64: Optional[str] = Field(default=None, description="Base64 (optionally data: URI) still image.")
    prompt: Optional[str] = Field(default=None, description="Optional description of the shot; recorded, not used for pixels.")
    duration_s: float = Field(default=5.0, description="Clip length in seconds.")
    fps: int = Field(default=24, description="Frames per second.")
    width: int = Field(default=720, description="Output width in pixels (even).")
    height: int = Field(default=1280, description="Output height in pixels (even).")
    motion: str = Field(default="push_in", description="push_in | pull_out | pan_right | pan_left | handheld")
    seed: Optional[int] = Field(default=None, description="Deterministic seed; same seed + same input = same clip.")
    output_width: Optional[int] = Field(
        default=None,
        description="Conform the finished clip to this width (CPU: cover + centre crop, never stretched).",
    )
    output_height: Optional[int] = Field(default=None, description="Conform height; send both or neither.")
    tier: str = Field(
        default="generative",
        description=(
            "generative (default, strict: real generated motion, or a clear failure/queue when the free "
            "GPU allowance is gone) | auto (explicit opt-in to the deterministic fallback, which is "
            "marked degraded with a reason) | still2motion (CPU only, never generative) | "
            "2.5d (CPU depth-parallax talking still, no GPU quota; takes audio_base64 and dolly, and "
            "rejects a plate it cannot carry instead of returning a weaker clip)"
        ),
    )
    dolly: Optional[float] = Field(
        default=None,
        description="tier=2.5d: strength of the forward push, 0.02-0.10 (default 0.08; past 0.10 silhouettes bend).",
    )
    steady: Optional[bool] = Field(default=None, description="tier=2.5d: hold the camera still between moves.")
    clean: Optional[bool] = Field(default=None, description="tier=2.5d: no haze, no glow (product shots).")
    upscale: Optional[bool] = Field(
        default=None,
        description=(
            "tier=2.5d: upscale the rendered clip with a real model on a public HF Space instead of the "
            "built-in lanczos scale (default false). Costs about 20 s of extra time per second of video."
        ),
    )
    audio_base64: Optional[str] = Field(
        default=None,
        description=(
            "tier=2.5d: the narration the mouth follows (wav/mp3/m4a, base64 or data URI). Omit for a "
            "silent clip. The clip is cut to duration_s."
        ),
    )


class JobAccepted(BaseModel):
    job_id: str
    status: str
    tier: str
    created_at: str
    status_url: str
    video_url: Optional[str] = None
    request_id: str


class Shot(BaseModel):
    prompt: Optional[str] = Field(default=None, description="What happens in this shot.")
    duration_s: Optional[float] = Field(default=None, description="This shot's length; defaults to the scene duration.")
    seed: Optional[int] = Field(default=None, description="Seed for this shot; defaults to the scene seed + index.")


class ShotsRequest(BaseModel):
    image_url: Optional[str] = Field(default=None, description="Plate for the first shot (public URL).")
    image_base64: Optional[str] = Field(default=None, description="Plate for the first shot (base64 / data URI).")
    from_job: Optional[str] = Field(default=None, description="Start from a frame of an earlier job's clip.")
    from_timestamp_s: Optional[float] = Field(default=None, description="With from_job: which frame to start from.")
    prompts: List[str] = Field(default_factory=list, description="One prompt per shot, in order (1-8).")
    shots: List[Shot] = Field(default_factory=list, description="Alternative to prompts: per-shot prompt/duration/seed.")
    duration_s: float = Field(default=3.0, description="Default length of each shot.")
    tier: str = Field(default="generative", description="generative | auto | still2motion (applies to every shot).")
    seed: Optional[int] = Field(default=None, description="Base seed; shot i uses seed + i when it has none.")
    prompt: Optional[str] = Field(default=None, description="Shared prompt used for every shot that has none.")
    stitch: bool = Field(default=True, description="Join the shots into one clip (ffmpeg, CPU only).")
    output_width: Optional[int] = Field(
        default=1080, description="Delivery width for the scene (default 1080). Send 0 to keep the Space's size."
    )
    output_height: Optional[int] = Field(
        default=1920, description="Delivery height for the scene (default 1920). Send 0 to keep the Space's size."
    )
    fps: int = Field(default=24, description="Only used by the deterministic tier.")
    width: int = Field(default=720, description="Only used by the deterministic tier.")
    height: int = Field(default=1280, description="Only used by the deterministic tier.")
    motion: str = Field(default="push_in", description="Only used by the deterministic tier.")


class JobView(BaseModel):
    job_id: str
    status: str
    tier: str
    created_at: str
    updated_at: str
    request_id: str
    params: Dict[str, Any]
    result: Optional[Dict[str, Any]] = None
    error: Optional[Dict[str, Any]] = None
    waiting_for: Optional[str] = None
    waiting_until: Optional[str] = None
    progress: Optional[Dict[str, Any]] = None
    poll_after_s: Optional[int] = None


class ModelInfo(BaseModel):
    id: str
    kind: str
    available: bool
    notes: str
    limits: Dict[str, Any] = {}


class Limits(BaseModel):
    service_version: str
    tier_cpu: Dict[str, Any]
    tier_gpu: Dict[str, Any]
    rate_limit: Dict[str, Any]
    queue: Dict[str, Any]
    retention: Dict[str, Any]
    notes: List[str] = []


class FrameRequest(BaseModel):
    timestamp_s: Optional[float] = Field(
        default=None, description="Seconds into the clip. Omit for the last frame."
    )
    engine: str = Field(
        default="local",
        description="local (ffmpeg, no GPU, no quota) | space (the Space's /extract_frame, queues on ZeroGPU)",
    )


class FrameResult(BaseModel):
    job_id: str
    timestamp_s: Optional[float] = None
    engine: str
    media_type: str
    bytes: int
    image_base64: str
    next_step: Dict[str, Any] = {}


class WarmupResult(BaseModel):
    ok: bool
    warmup_ms: int
    version: str
