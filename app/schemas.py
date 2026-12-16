"""Request/response models. Request models are permissive; validation lives in validate_request()."""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class GenerateRequest(BaseModel):
    image_url: Optional[str] = Field(default=None, description="Public http(s) URL of a still image (png/jpg/webp).")
    image_base64: Optional[str] = Field(default=None, description="Base64 (optionally data: URI) still image.")
    prompt: Optional[str] = Field(default=None, description="Optional description of the shot; recorded, not used for pixels.")
    duration_s: float = Field(default=5.0, description="Clip length in seconds.")
    fps: int = Field(default=24, description="Frames per second.")
    width: int = Field(default=720, description="Output width in pixels (even).")
    height: int = Field(default=1280, description="Output height in pixels (even).")
    motion: str = Field(default="push_in", description="push_in | pull_out | pan_right | pan_left | handheld")
    seed: Optional[int] = Field(default=None, description="Deterministic seed; same seed + same input = same clip.")
    tier: str = Field(
        default="auto",
        description=(
            "auto (default: try the generative Space, fall back to the deterministic renderer) | "
            "generative (strict: if the free GPU allowance is gone the job waits in the queue for it "
            "instead of returning a deterministic clip) | still2motion (CPU only)"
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


class WarmupResult(BaseModel):
    ok: bool
    warmup_ms: int
    version: str
