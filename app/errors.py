"""Structured error contract. Every /v1 failure is JSON with a stable code."""
from typing import Any, Dict, Optional


class ErrorCode:
    INVALID_INPUT = "INVALID_INPUT"
    IMAGE_REQUIRED = "IMAGE_REQUIRED"
    IMAGE_TOO_LARGE = "IMAGE_TOO_LARGE"
    IMAGE_UNSUPPORTED = "IMAGE_UNSUPPORTED"
    IMAGE_FETCH_FAILED = "IMAGE_FETCH_FAILED"
    RATE_LIMITED = "RATE_LIMITED"
    QUEUE_FULL = "QUEUE_FULL"
    JOB_NOT_FOUND = "JOB_NOT_FOUND"
    JOB_EXPIRED = "JOB_EXPIRED"
    JOB_NOT_READY = "JOB_NOT_READY"
    JOB_CANCELED = "JOB_CANCELED"
    GPU_TIER_DISABLED = "GPU_TIER_DISABLED"
    GPU_QUOTA_EXHAUSTED = "GPU_QUOTA_EXHAUSTED"
    TIER_TOO_HEAVY = "TIER_TOO_HEAVY"
    TIER_PAUSED = "TIER_PAUSED"
    PLATE_TOO_SMALL = "PLATE_TOO_SMALL"
    PLATE_WRONG_ASPECT = "PLATE_WRONG_ASPECT"
    PLATE_UNREADABLE = "PLATE_UNREADABLE"
    GENERATIVE_FAILED = "GENERATIVE_FAILED"
    RENDER_FAILED = "RENDER_FAILED"
    TIMEOUT = "TIMEOUT"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    NOT_FOUND = "NOT_FOUND"
    INTERNAL = "INTERNAL"


class APIError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status: int = 400,
        details: Optional[Dict[str, Any]] = None,
        retry_after: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details or {}
        self.retry_after = retry_after
