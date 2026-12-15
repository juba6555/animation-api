"""Generative image-to-video backend: calls public Hugging Face Spaces over their Gradio API.

Why a Space and not our own GPU: hosting a model needs a GPU, and the free GPU quota on our
account is tiny. A public Space runs on its owner's hardware; we only queue a job on it.

Endpoint names differ between Spaces, so this module discovers the API at runtime
(`Client.view_api`) and picks the first endpoint that takes an image input. Failures are
expected (queue full, Space asleep, API change), so every call is time-boxed and the caller
falls back to the deterministic renderer.
"""
import logging
import os
import shutil
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("generative")

DEFAULT_SPACES = (
    "Saravutw/WAN2.2_I2V_LIGHTNING_4-8step_custom,"
    "Upsampler/wan-2-2-14b-image-to-video,"
    "Wan-AI/Wan2.1"
)

# When the account's ZeroGPU quota is gone, every Space refuses us until the quota resets.
# Remember the refusal so the next requests fail fast instead of paying a round trip each time.
_QUOTA_BLOCK_SECONDS = 6 * 3600
_CLIENT_TTL_S = 900
_clients: Dict[str, Any] = {}
_state_lock = threading.Lock()
_quota_blocked_until = 0.0
_last_quota_message = ""


def _space_list() -> List[str]:
    raw = os.getenv("GENERATIVE_SPACES", DEFAULT_SPACES)
    return [s.strip() for s in raw.split(",") if s.strip()]


def enabled() -> bool:
    return os.getenv("GENERATIVE_ENABLED", "true").strip().lower() in ("1", "true", "yes", "on")


def is_quota_error(message: Any) -> bool:
    """A ZeroGPU refusal costs no run: the allowance was already gone before we asked."""
    text = str(message)
    return "ZeroGPU runs limit" in text or "ZeroGPU quota" in text


def quota_blocked() -> bool:
    with _state_lock:
        return time.time() < _quota_blocked_until


def quota_status() -> Dict[str, Any]:
    with _state_lock:
        return {
            "blocked": time.time() < _quota_blocked_until,
            "blocked_until_unix": int(_quota_blocked_until),
            "last_message": _last_quota_message,
        }


def _note_quota_error(message: str) -> None:
    global _quota_blocked_until, _last_quota_message
    with _state_lock:
        _quota_blocked_until = time.time() + _QUOTA_BLOCK_SECONDS
        _last_quota_message = message[:300]


def _hf_token() -> Optional[str]:
    token = os.getenv("HF_TOKEN", "").strip()
    return token or None


def _warm_client(ClientCls, space: str, token: Optional[str]):
    """Reuse the client and its discovered endpoint for 15 minutes.

    Creating a client costs ~0.8 s and the endpoint signature never changes mid-day, so a warm
    process skips both on every call after the first.
    """
    key = f"{space}|{'tok' if token else 'anon'}"
    cached = _clients.get(key)
    now = time.time()
    if cached and now - cached[0] < _CLIENT_TTL_S:
        return cached[1], cached[2]
    client = _client(ClientCls, space, token)
    picked = _pick_endpoint(client.view_api(return_format="dict", print_info=False))
    _clients[key] = (now, client, picked)
    return client, picked


def _client(ClientCls, space: str, token: Optional[str]):
    """gradio_client renamed the token kwarg between majors; support both."""
    try:
        return ClientCls(space, token=token, verbose=False)
    except TypeError:
        return ClientCls(space, hf_token=token, verbose=False)


def _pick_endpoint(api_info: Any) -> Optional[Tuple[str, List[str], List[str]]]:
    """Return (api_name, image_params, all_params) for the first endpoint with an image input."""
    named = api_info.get("named_endpoints", {}) if isinstance(api_info, dict) else getattr(api_info, "named_endpoints", {})
    named = named or {}
    for api_name, info in named.items():
        params = info.get("parameters", []) if isinstance(info, dict) else getattr(info, "parameters", [])
        params = params or []
        image_params = []
        for index, param in enumerate(params):
            if isinstance(param, dict):
                component = str(param.get("component", "") or "").lower()
                label = str(param.get("parameter_name") or param.get("label") or "").lower()
                name = param.get("parameter_name") or str(index)
            else:
                component = str(getattr(param, "component", "") or "").lower()
                label = str(getattr(param, "parameter_name", "") or getattr(param, "label", "") or "").lower()
                name = getattr(param, "parameter_name", None) or str(index)
            if "image" in component or "image" in label:
                image_params.append(name)
        if image_params:
            return api_name, image_params, [p.get("parameter_name") if isinstance(p, dict) else getattr(p, "parameter_name", str(i)) for i, p in enumerate(params)]
    return None


def generate(
    image_path: str,
    out_path: str,
    duration_s: float,
    fps: int,
    prompt: Optional[str],
    timeout_s: int = 300,
) -> Dict[str, Any]:
    """Run one generation on the first Space that answers. Raises RuntimeError if all fail."""
    try:
        from gradio_client import Client, handle_file
    except ImportError as exc:  # pragma: no cover - dependency is pinned in requirements
        raise RuntimeError("gradio_client is not installed") from exc

    if quota_blocked():
        raise RuntimeError(
            "ZeroGPU quota exhausted for this account; skipping generative attempt. "
            + quota_status()["last_message"]
        )

    token = _hf_token()
    errors: List[str] = []
    started = time.time()

    for space in _space_list():
        if time.time() - started > timeout_s:
            errors.append("deadline reached before trying " + space)
            break
        try:
            client, picked = _warm_client(Client, space, token)
            if not picked:
                errors.append(f"{space}: no image endpoint")
                continue
            api_name, image_params, all_params = picked
            kwargs: Dict[str, Any] = {}
            for name in image_params:
                kwargs[name] = handle_file(image_path)
            if "prompt" in all_params:
                kwargs["prompt"] = prompt or "subtle cinematic motion, keep the character consistent"
            if "duration_seconds" in all_params:
                kwargs["duration_seconds"] = max(1, int(round(duration_s)))
            if "steps" in all_params:
                kwargs["steps"] = 8
            result = client.predict(api_name=api_name, **kwargs)
            path = _extract_video_path(result)
            if not path or not os.path.exists(path):
                errors.append(f"{space}: no video in result")
                continue
            shutil.copyfile(path, out_path)
            return {
                "tier": "generative",
                "space": space,
                "endpoint": api_name,
                "elapsed_ms": int((time.time() - started) * 1000),
                "degraded": False,
                "attempts": 1,
                "requested_duration_s": duration_s,
                "requested_fps": fps,
            }
        except Exception as exc:  # noqa: BLE001 - a Space failing is normal
            _clients.pop(f"{space}|{'tok' if token else 'anon'}", None)
            message = f"{type(exc).__name__}: {str(exc)[:200]}"
            errors.append(f"{space}: {message}")
            if is_quota_error(exc):
                _note_quota_error(message)
                break
            logger.warning("space failed", extra={"error_code": "GENERATIVE_FAILED", "tier": space})
    raise RuntimeError("all generative spaces failed: " + " | ".join(errors))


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
