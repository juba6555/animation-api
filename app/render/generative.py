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
import time
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("generative")

DEFAULT_SPACES = "Wan-AI/Wan2.2-I2V-A14B,fffiloni/wan2-2-i2v"


def _space_list() -> List[str]:
    raw = os.getenv("GENERATIVE_SPACES", DEFAULT_SPACES)
    return [s.strip() for s in raw.split(",") if s.strip()]


def enabled() -> bool:
    return os.getenv("GENERATIVE_ENABLED", "true").strip().lower() in ("1", "true", "yes", "on")


def _hf_token() -> Optional[str]:
    token = os.getenv("HF_TOKEN", "").strip()
    return token or None


def _pick_endpoint(api_info: Any) -> Optional[Tuple[str, List[str], List[str]]]:
    """Return (api_name, image_params, all_params) for the first endpoint with an image input."""
    named = getattr(api_info, "named_endpoints", {}) or {}
    for api_name, info in named.items():
        params = getattr(info, "parameters", []) or []
        image_params = []
        for index, param in enumerate(params):
            component = (getattr(param, "component", "") or "").lower()
            label = (getattr(param, "parameter_name", "") or getattr(param, "label", "") or "").lower()
            if "image" in component or "image" in label:
                image_params.append(param.parameter_name or str(index))
        if image_params:
            return api_name, image_params, [p.parameter_name or str(i) for i, p in enumerate(params)]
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

    token = _hf_token()
    errors: List[str] = []
    started = time.time()

    for space in _space_list():
        if time.time() - started > timeout_s:
            errors.append("deadline reached before trying " + space)
            break
        try:
            client = Client(space, hf_token=token, verbose=False)
            picked = _pick_endpoint(client.view_api(return_format="dict", print_info=False))
            if not picked:
                errors.append(f"{space}: no image endpoint")
                continue
            api_name, image_params, _ = picked
            kwargs: Dict[str, Any] = {}
            for name in image_params:
                kwargs[name] = handle_file(image_path)
            if prompt:
                kwargs.setdefault("prompt", prompt)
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
            errors.append(f"{space}: {type(exc).__name__}: {str(exc)[:160]}")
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
