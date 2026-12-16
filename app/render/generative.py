"""Generative image-to-video backend: calls public Hugging Face Spaces over their Gradio API.

Why a Space and not our own GPU: hosting a model needs a GPU, and the free GPU allowance on our
account is five minutes a day. A public Space runs on its owner's hardware; we only queue a job on it.

The endpoints and parameter names below were read from each Space's own API (`view_api`), not
guessed, and they are pinned here so a silent upstream rename fails loudly instead of quietly
sending the wrong arguments:

  Saravutw/WAN2.2_I2V_LIGHTNING_4-8step_custom  (primary, apache-2.0, Wan2.2 I2V 14B Lightning)
    /generate_video(input_image, last_image, prompt, steps=4, negative_prompt, duration_seconds=3.5,
                    guidance_scale=1, guidance_scale_2=1, seed=42, randomize_seed=True, quality=5,
                    scheduler='UniPCMultistep', flow_shift=3.0, frame_multiplier=16, safe_mode=False,
                    video_component=True) -> (video, download_file, seed)
    /extract_frame(video_path, timestamp) -> image

  AST-1320/Wan-2.2-14B-Image-to-Video-Lightning  (backup, same model family and licence)
    /generate_video(... steps=6, duration_seconds=5.1, quality=6, safe_mode=True,
                    auto_lora_enabled=True, video_component=True) -> (preview, download, seed)
    /extract_frame(video_path, timestamp) -> image

Quota: ZeroGPU gives this account five minutes of GPU a day, reset 24 hours after first use. A 3.5 s
clip books about 57 s, so the day is roughly five clips, shared with the operator's production
station. When the allowance is gone every Space answers with an error containing
"exceeded your ZeroGPU quota" / "ZeroGPU runs limit"; that is raised as QuotaExhausted so the caller
can queue the job instead of failing it silently.
"""
import logging
import os
import shutil
import threading
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger("generative")

DEFAULT_SPACES = (
    "Saravutw/WAN2.2_I2V_LIGHTNING_4-8step_custom,"
    "AST-1320/Wan-2.2-14B-Image-to-Video-Lightning"
)

# Per-Space tuning. Everything here was read from the Space's own /generate_video signature.
SPACE_CONFIG: Dict[str, Dict[str, Any]] = {
    "Saravutw/WAN2.2_I2V_LIGHTNING_4-8step_custom": {
        "endpoint": "/generate_video",
        "steps": 4,
        "quality": 5,
        "duration_min": 0.5,
        "duration_max": 10.0,
    },
    "AST-1320/Wan-2.2-14B-Image-to-Video-Lightning": {
        "endpoint": "/generate_video",
        "steps": 6,
        "quality": 6,
        "duration_min": 0.5,
        "duration_max": 10.0,
    },
}

DEFAULT_PROMPT = (
    "subtle cinematic motion, the character stays consistent, high quality, high resolution, "
    "smooth camera movement"
)

# A refusal is remembered so the next request does not pay a doomed round trip. The allowance resets
# on a 24-hour cycle, so an hour is a conservative pause rather than a claim about the reset time.
_QUOTA_BLOCK_SECONDS = 3600
_QUOTA_CYCLE_SECONDS = 24 * 3600
_CLIENT_TTL_S = 900
_clients: Dict[str, Any] = {}
_state_lock = threading.Lock()
_quota_blocked_until = 0.0
_last_quota_message = ""
_last_quota_at = 0.0


class QuotaExhausted(RuntimeError):
    """The account's free ZeroGPU allowance is gone. No Space will serve us until it resets."""


def spaces() -> List[str]:
    raw = os.getenv("GENERATIVE_SPACES", DEFAULT_SPACES)
    return [s.strip() for s in raw.split(",") if s.strip()]


def enabled() -> bool:
    return os.getenv("GENERATIVE_ENABLED", "true").strip().lower() in ("1", "true", "yes", "on")


def is_quota_error(message: Any) -> bool:
    """A ZeroGPU refusal costs no run: the allowance was already gone before we asked."""
    text = str(message).lower()
    return (
        "zerogpu" in text
        and ("quota" in text or "runs limit" in text or "exceeded" in text)
    ) or "exceeded your zerogpu quota" in text


def _declared_exhausted_until() -> float:
    """The operator can declare the allowance spent until a timestamp (HF exposes no quota API)."""
    raw = os.getenv("GPU_QUOTA_EXHAUSTED_UNTIL", "").strip()
    if not raw:
        return 0.0
    try:
        from datetime import datetime

        return datetime.fromisoformat(raw).timestamp()
    except ValueError:
        return 0.0


def quota_blocked() -> bool:
    with _state_lock:
        return time.time() < max(_quota_blocked_until, _declared_exhausted_until())


def quota_status() -> Dict[str, Any]:
    with _state_lock:
        now = time.time()
        declared = _declared_exhausted_until()
        return {
            "blocked": now < max(_quota_blocked_until, declared),
            "blocked_until_unix": int(max(_quota_blocked_until, declared)),
            "declared_exhausted_until_unix": int(declared),
            "last_message": _last_quota_message,
            "last_refusal_unix": int(_last_quota_at),
            "cycle_hint_s": _QUOTA_CYCLE_SECONDS,
        }


def _note_quota_error(message: str) -> None:
    global _quota_blocked_until, _last_quota_message, _last_quota_at
    with _state_lock:
        _quota_blocked_until = time.time() + _QUOTA_BLOCK_SECONDS
        _last_quota_message = str(message)[:300]
        _last_quota_at = time.time()


def _hf_token() -> Optional[str]:
    token = os.getenv("HF_TOKEN", "").strip()
    return token or None


def _client(ClientCls: Any, space: str, token: Optional[str]):
    """gradio_client renamed the token kwarg between majors; support both."""
    try:
        return ClientCls(space, token=token, verbose=False)
    except TypeError:  # pragma: no cover - older gradio_client
        return ClientCls(space, hf_token=token, verbose=False)


def _warm_client(ClientCls: Any, space: str, token: Optional[str]):
    """Reuse the client and its parameter list for 15 minutes.

    Creating a client costs ~0.8 s; the signature does not change mid-day. The cache is dropped on
    any error, so a Space that redeploys is re-read on the next call.
    """
    key = f"{space}|{'tok' if token else 'anon'}"
    cached = _clients.get(key)
    now = time.time()
    if cached and now - cached[0] < _CLIENT_TTL_S:
        return cached[1], cached[2]
    client = _client(ClientCls, space, token)
    params = _endpoint_params(client, SPACE_CONFIG.get(space, {}).get("endpoint", "/generate_video"))
    _clients[key] = (now, client, params)
    return client, params


def _endpoint_params(client: Any, endpoint: str) -> List[str]:
    """Names of the parameters the endpoint actually accepts (read from the Space, never guessed)."""
    try:
        info = client.view_api(return_format="dict", print_info=False)
    except Exception:  # noqa: BLE001 - a discovery failure must not lose the call
        return []
    named = (info or {}).get("named_endpoints") or {}
    entry = named.get(endpoint) or {}
    return [
        (p.get("parameter_name") if isinstance(p, dict) else getattr(p, "parameter_name", None))
        for p in (entry.get("parameters") or [])
    ]


def _kwargs_for(
    params: List[str],
    image_path: str,
    duration_s: float,
    prompt: Optional[str],
    seed: Optional[int],
    space: str,
    handle_file: Any,
) -> Dict[str, Any]:
    cfg = SPACE_CONFIG.get(space, {})
    lo, hi = cfg.get("duration_min", 0.5), cfg.get("duration_max", 10.0)
    duration = min(hi, max(lo, float(duration_s)))
    wanted: Dict[str, Any] = {
        "input_image": handle_file(image_path),
        "prompt": (prompt or DEFAULT_PROMPT)[:900],
        "duration_seconds": duration,
        "seed": int(seed) if seed is not None else 42,
        "randomize_seed": False,
        "steps": cfg.get("steps", 4),
        "quality": cfg.get("quality", 5),
        "video_component": True,
        "last_image": None,
    }
    if not params:  # discovery failed: send the known-good primary signature
        return wanted
    return {k: v for k, v in wanted.items() if k in params}


def _extract_video_path(result: Any) -> Optional[str]:
    """Gradio returns a path string, a dict with a 'video'/'path' key, or a list of those."""
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        for key in ("video", "path", "name"):
            value = result.get(key)
            if isinstance(value, str):
                return value
        return None
    if isinstance(result, (list, tuple)):
        for item in result:
            found = _extract_video_path(item)
            if found:
                return found
    return None


def _extract_seed(result: Any) -> Optional[int]:
    if isinstance(result, (list, tuple)):
        for item in reversed(result):
            if isinstance(item, (int, float)) and not isinstance(item, bool):
                return int(item)
    return None


def _run_space(
    ClientCls: Any,
    space: str,
    image_path: str,
    out_path: str,
    duration_s: float,
    prompt: Optional[str],
    seed: Optional[int],
    handle_file: Any,
) -> Dict[str, Any]:
    endpoint = SPACE_CONFIG.get(space, {}).get("endpoint", "/generate_video")
    client, params = _warm_client(ClientCls, space, _hf_token())
    kwargs = _kwargs_for(params, image_path, duration_s, prompt, seed, space, handle_file)
    started = time.time()
    try:
        result = client.predict(api_name=endpoint, **kwargs)
    except Exception as exc:  # noqa: BLE001 - a Space failing is normal
        _clients.pop(f"{space}|{'tok' if _hf_token() else 'anon'}", None)
        raise
    path = _extract_video_path(result)
    if not path or not os.path.exists(path):
        raise RuntimeError(f"{space}: no video in the result ({type(result).__name__})")
    shutil.copyfile(path, out_path)
    return {
        "tier": "generative",
        "space": space,
        "endpoint": endpoint,
        "seed": _extract_seed(result) if seed is None else int(seed),
        "requested_duration_s": duration_s,
        "space_duration_s": kwargs.get("duration_seconds"),
        "degraded": False,
        "attempts": 1,
        "elapsed_ms": int((time.time() - started) * 1000),
    }


def generate(
    image_path: str,
    out_path: str,
    duration_s: float,
    fps: int,
    prompt: Optional[str],
    timeout_s: int = 300,
    seed: Optional[int] = None,
) -> Dict[str, Any]:
    """Run one generation on the primary Space, then the backup. Raises QuotaExhausted if refused."""
    try:
        from gradio_client import Client, handle_file
    except ImportError as exc:  # pragma: no cover - dependency is pinned in requirements
        raise RuntimeError("gradio_client is not installed") from exc

    if quota_blocked():
        raise QuotaExhausted(
            "ZeroGPU allowance already refused recently; skipping the call. "
            + quota_status()["last_message"]
        )

    errors: List[str] = []
    quota_errors: List[str] = []
    started = time.time()

    for space in spaces():
        if time.time() - started > timeout_s:
            errors.append("deadline reached before trying " + space)
            break
        try:
            return _run_space(Client, space, image_path, out_path, duration_s, prompt, seed, handle_file)
        except Exception as exc:  # noqa: BLE001
            message = f"{type(exc).__name__}: {str(exc)[:200]}"
            if is_quota_error(exc):
                quota_errors.append(f"{space}: {message}")
                _note_quota_error(message)
                logger.warning("quota refusal", extra={"error_code": "GPU_QUOTA_EXHAUSTED", "tier": space})
                continue  # the allowance is per account, but the backup is tried once anyway
            errors.append(f"{space}: {message}")
            logger.warning("space failed", extra={"error_code": "GENERATIVE_FAILED", "tier": space})

    if quota_errors and not errors:
        raise QuotaExhausted("all generative spaces refused: " + " | ".join(quota_errors))
    raise RuntimeError("all generative spaces failed: " + " | ".join(errors + quota_errors))


def extract_frame(video_path: str, timestamp: float, out_path: Optional[str] = None) -> Optional[str]:
    """Pull a frame out of a clip with the Space's own /extract_frame (used to chain shots)."""
    try:
        from gradio_client import Client, handle_file
    except ImportError:  # pragma: no cover
        return None
    for space in spaces():
        try:
            client, _ = _warm_client(Client, space, _hf_token())
            result = client.predict(
                api_name="/extract_frame",
                video_path=handle_file(video_path),
                timestamp=float(timestamp),
            )
            path = result if isinstance(result, str) else _extract_video_path(result)
            if path and os.path.exists(path):
                if out_path:
                    shutil.copyfile(path, out_path)
                    return out_path
                return path
        except Exception as exc:  # noqa: BLE001
            logger.warning("extract_frame failed", extra={"error_code": "GENERATIVE_FAILED", "tier": space})
            if is_quota_error(exc):
                _note_quota_error(str(exc))
                break
    return None
