"""Runtime configuration. Everything comes from environment variables; no secrets in code."""
import os
from dataclasses import dataclass, field


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    version: str = field(default_factory=lambda: os.getenv("APP_VERSION", "0.3.3"))
    data_dir: str = field(default_factory=lambda: os.getenv("DATA_DIR", "/data"))

    # generation limits
    min_duration_s: float = field(default_factory=lambda: _float("MIN_DURATION_S", 1.0))
    max_duration_s: float = field(default_factory=lambda: _float("MAX_DURATION_S", 8.0))
    min_side: int = field(default_factory=lambda: _int("MIN_SIDE", 128))
    max_width: int = field(default_factory=lambda: _int("MAX_WIDTH", 1280))
    max_height: int = field(default_factory=lambda: _int("MAX_HEIGHT", 1280))
    min_fps: int = field(default_factory=lambda: _int("MIN_FPS", 12))
    max_fps: int = field(default_factory=lambda: _int("MAX_FPS", 30))
    default_fps: int = field(default_factory=lambda: _int("DEFAULT_FPS", 24))
    max_image_bytes: int = field(default_factory=lambda: _int("MAX_IMAGE_BYTES", 12 * 1024 * 1024))
    max_prompt_chars: int = field(default_factory=lambda: _int("MAX_PROMPT_CHARS", 2000))

    # queue / workers
    queue_capacity: int = field(default_factory=lambda: _int("QUEUE_CAPACITY", 20))
    worker_concurrency: int = field(default_factory=lambda: _int("WORKER_CONCURRENCY", 1))
    render_timeout_s: int = field(default_factory=lambda: _int("RENDER_TIMEOUT_S", 240))

    # rate limiting
    rate_limit_per_hour: int = field(default_factory=lambda: _int("RATE_LIMIT_PER_HOUR", 30))
    rate_limit_burst: int = field(default_factory=lambda: _int("RATE_LIMIT_BURST", 5))

    # retention
    job_ttl_s: int = field(default_factory=lambda: _int("JOB_TTL_S", 3600))
    job_row_ttl_s: int = field(default_factory=lambda: _int("JOB_ROW_TTL_S", 86400))
    disk_min_free_mb: int = field(default_factory=lambda: _int("DISK_MIN_FREE_MB", 200))

    # optional GPU tier (off by default: it spends the account's shared free GPU quota)
    enable_gpu_tier: bool = field(default_factory=lambda: _bool("ENABLE_GPU_TIER", False))
    gpu_daily_seconds: int = field(default_factory=lambda: _int("GPU_DAILY_SECONDS", 0))
    # The account's free ZeroGPU allowance is counted in RUNS, not GPU-seconds. Measured by the
    # operator's production station on 2026-12-15: 4 LeapTalk runs completed and the 5th was
    # refused, so the whole account gets ~4-5 generative runs a day, shared with the station.
    gpu_daily_runs: int = field(default_factory=lambda: _int("GPU_DAILY_RUNS", 4))
    gpu_daily_runs_high: int = field(default_factory=lambda: _int("GPU_DAILY_RUNS_HIGH", 5))
    gpu_space: str = field(default_factory=lambda: os.getenv("GPU_SPACE", ""))
    hf_token: str = field(default_factory=lambda: os.getenv("HF_TOKEN", ""))

    # generative backend: public Hugging Face Spaces (their hardware, not ours)
    generative_enabled: bool = field(default_factory=lambda: _bool("GENERATIVE_ENABLED", True))
    generative_timeout_s: int = field(default_factory=lambda: _int("GENERATIVE_TIMEOUT_S", 300))
    generative_spaces: str = field(default_factory=lambda: os.getenv("GENERATIVE_SPACES", ""))
    # tier=generative (strict) parks a job instead of degrading when the ZeroGPU allowance is gone
    gpu_quota_retry_s: int = field(default_factory=lambda: _int("GPU_QUOTA_RETRY_S", 3600))
    gpu_quota_max_wait_s: int = field(default_factory=lambda: _int("GPU_QUOTA_MAX_WAIT_S", 86400))
    # the recorded free allowance, and what one clip is measured to book against it
    gpu_daily_seconds_budget: int = field(default_factory=lambda: _int("GPU_DAILY_SECONDS_BUDGET", 300))
    gpu_anonymous_seconds_budget: int = field(default_factory=lambda: _int("GPU_ANONYMOUS_SECONDS_BUDGET", 120))
    gpu_seconds_per_run_est: int = field(default_factory=lambda: _int("GPU_SECONDS_PER_RUN_EST", 57))
    scene_timeout_s: int = field(default_factory=lambda: _int("SCENE_TIMEOUT_S", 1800))
    # 0.1 vCPU cannot render several shots in one job without starving the API, so the free host
    # caps a scene at one shot. Raise this only on a host that can carry it.
    max_shots_per_scene: int = field(default_factory=lambda: _int("MAX_SHOTS_PER_SCENE", 1))
    # Operator-declared quota state. HF has no API for the ZeroGPU remainder, so the operator records
    # what the account page says; the API refuses generative work up front instead of discovering the
    # refusal at the Space. Clear both when the allowance resets.
    gpu_quota_exhausted_until: str = field(default_factory=lambda: os.getenv("GPU_QUOTA_EXHAUSTED_UNTIL", ""))
    gpu_quota_remaining_s: str = field(default_factory=lambda: os.getenv("GPU_QUOTA_REMAINING_S", ""))

    public_base_url: str = field(default_factory=lambda: os.getenv("PUBLIC_BASE_URL", "").rstrip("/"))


settings = Settings()
