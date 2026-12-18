"""Request normalisation, image intake and SSRF guards."""
import base64
import binascii
import io
import ipaddress
import os
import socket
import uuid
from typing import Any, Dict, Tuple
from urllib.parse import urlparse

import httpx

from .config import Settings
from .errors import APIError, ErrorCode
from .render import twopoint5d
from .render.still2motion import MOTIONS

MAX_REDIRECTS = 3


def _fail(code: str, message: str, field: str, status: int = 422, **extra) -> APIError:
    details = {"field": field}
    details.update(extra)
    return APIError(code, message, status=status, details=details)


def _check_public_host(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise _fail(ErrorCode.INVALID_INPUT, "image_url must be http or https", "image_url")
    host = parsed.hostname or ""
    if not host:
        raise _fail(ErrorCode.INVALID_INPUT, "image_url has no host", "image_url")
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        raise _fail(ErrorCode.IMAGE_FETCH_FAILED, f"cannot resolve host {host}", "image_url", status=422)
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise _fail(ErrorCode.INVALID_INPUT, "image_url must point at a public address", "image_url")


def fetch_image_bytes(url: str, settings: Settings) -> bytes:
    _check_public_host(url)
    try:
        with httpx.Client(timeout=20.0, follow_redirects=True, max_redirects=MAX_REDIRECTS) as client:
            with client.stream("GET", url) as resp:
                if resp.status_code >= 400:
                    raise _fail(
                        ErrorCode.IMAGE_FETCH_FAILED,
                        f"image_url returned HTTP {resp.status_code}",
                        "image_url",
                        status=422,
                    )
                ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                if ctype and not ctype.startswith("image/"):
                    raise _fail(
                        ErrorCode.IMAGE_UNSUPPORTED,
                        f"image_url content-type is {ctype}, expected image/*",
                        "image_url",
                    )
                chunks = []
                total = 0
                for chunk in resp.iter_bytes():
                    total += len(chunk)
                    if total > settings.max_image_bytes:
                        raise _fail(
                            ErrorCode.IMAGE_TOO_LARGE,
                            f"image larger than {settings.max_image_bytes} bytes",
                            "image_url",
                        )
                    chunks.append(chunk)
                return b"".join(chunks)
    except APIError:
        raise
    except httpx.HTTPError as exc:
        raise _fail(ErrorCode.IMAGE_FETCH_FAILED, f"could not fetch image_url: {type(exc).__name__}", "image_url", status=422)


def decode_base64_image(raw: str, settings: Settings) -> bytes:
    payload = raw.strip()
    if payload.startswith("data:"):
        _, _, payload = payload.partition(",")
    try:
        data = base64.b64decode(payload, validate=False)
    except (binascii.Error, ValueError):
        raise _fail(ErrorCode.INVALID_INPUT, "image_base64 is not valid base64", "image_base64")
    if not data:
        raise _fail(ErrorCode.INVALID_INPUT, "image_base64 decoded to zero bytes", "image_base64")
    if len(data) > settings.max_image_bytes:
        raise _fail(ErrorCode.IMAGE_TOO_LARGE, f"image larger than {settings.max_image_bytes} bytes", "image_base64")
    return data


def normalize_request(body: Dict[str, Any], settings: Settings) -> Tuple[Dict[str, Any], bytes]:
    """Validate the payload, return (params, image_bytes)."""
    image_url = body.get("image_url")
    image_b64 = body.get("image_base64")
    from_job = body.get("from_job")
    if sum(1 for x in (image_url, image_b64, from_job) if x) != 1:
        raise _fail(
            ErrorCode.IMAGE_REQUIRED,
            "send exactly one of image_url, image_base64 or from_job",
            "image_url",
            hint="from_job chains a shot: it uses a frame of an earlier job's clip as the input image.",
        )

    duration = float(body.get("duration_s", 5.0))
    if not (settings.min_duration_s <= duration <= settings.max_duration_s):
        raise _fail(
            ErrorCode.INVALID_INPUT,
            f"duration_s must be between {settings.min_duration_s} and {settings.max_duration_s}",
            "duration_s",
        )

    fps = int(body.get("fps", settings.default_fps))
    if not (settings.min_fps <= fps <= settings.max_fps):
        raise _fail(ErrorCode.INVALID_INPUT, f"fps must be between {settings.min_fps} and {settings.max_fps}", "fps")

    width = int(body.get("width", 720))
    height = int(body.get("height", 1280))
    if width % 2 or height % 2:
        raise _fail(ErrorCode.INVALID_INPUT, "width and height must be even", "width")
    if not (settings.min_side <= width <= settings.max_width):
        raise _fail(ErrorCode.INVALID_INPUT, f"width must be between {settings.min_side} and {settings.max_width}", "width")
    if not (settings.min_side <= height <= settings.max_height):
        raise _fail(ErrorCode.INVALID_INPUT, f"height must be between {settings.min_side} and {settings.max_height}", "height")

    motion = str(body.get("motion", "push_in")).lower()
    if motion not in MOTIONS:
        raise _fail(ErrorCode.INVALID_INPUT, f"motion must be one of {list(MOTIONS)}", "motion")

    prompt = body.get("prompt")
    if prompt is not None:
        if not isinstance(prompt, str):
            raise _fail(ErrorCode.INVALID_INPUT, "prompt must be a string", "prompt")
        if len(prompt) > settings.max_prompt_chars:
            raise _fail(ErrorCode.INVALID_INPUT, f"prompt longer than {settings.max_prompt_chars} characters", "prompt")

    tier = str(body.get("tier", "auto")).lower()
    if tier not in ("auto", "still2motion", "generative", "gpu", "2.5d"):
        raise _fail(ErrorCode.INVALID_INPUT, "tier must be auto, generative, still2motion, 2.5d or gpu", "tier")
    dolly = steady = clean = audio_bytes = None
    upscale = False
    out_w = out_h = None
    if tier == "2.5d":
        if not settings.enable_2p5d:
            raise APIError(
                ErrorCode.TIER_PAUSED,
                "the 2.5d tier is paused: the plate-acceptance metric is being replaced by the station's v50 "
                "definition, so no plate is judged by the old one.",
                status=503,
                details={
                    "why": "two conflicting close-up scales (0.716 vs 0.181) both gated acceptance; the "
                    "station is shipping one agreed definition (v50)",
                    "use_instead": "tier=still2motion (CPU, no quota) until the tier is switched on",
                },
            )
        # the request model always carries its defaults, so "explicitly set" means "differs from the default"
        for knob, default in (("fps", 24), ("width", 720), ("height", 1280), ("motion", "push_in")):
            if body.get(knob) is not None and str(body.get(knob)).lower() != str(default):
                raise _fail(
                    ErrorCode.INVALID_INPUT,
                    f"{knob} is a still2motion knob and is not used by tier=2.5d, which renders 30 fps and "
                    "takes its delivery size from output_width/output_height",
                    knob,
                )
        raw_dolly = body.get("dolly")
        dolly = 0.08 if raw_dolly in (None, "") else float(raw_dolly)
        if not (0.0 < dolly <= settings.two_point5d_max_dolly):
            raise _fail(
                ErrorCode.INVALID_INPUT,
                f"dolly must be greater than 0 and at most {settings.two_point5d_max_dolly} "
                "(past that the depth warp bends silhouettes)",
                "dolly",
                max=settings.two_point5d_max_dolly,
            )
        steady = bool(body.get("steady"))
        clean = bool(body.get("clean"))
        upscale = bool(body.get("upscale"))
        upscale_factor = None
        if upscale and not settings.upscale_available:
            raise APIError(
                ErrorCode.INVALID_INPUT,
                "upscale is turned off on this deployment",
                status=422,
                details={"field": "upscale", "use_instead": "leave it out and the clip is scaled with lanczos"},
            )
        out_w = int(body.get("output_width") or settings.two_point5d_out_w)
        out_h = int(body.get("output_height") or settings.two_point5d_out_h)
        if upscale:
            # the model upscales the rendered frame, so the requested delivery size decides the factor.
            # A size the renderer's aspect cannot reach is a 422, never a quietly different clip.
            rw, rh = settings.two_point5d_render_w, settings.two_point5d_render_h
            if out_w * rh != out_h * rw:
                raise _fail(
                    ErrorCode.INVALID_INPUT,
                    f"output {out_w}x{out_h} does not have the rendered frame's aspect "
                    f"({rw}x{rh}); with upscale:true the clip can only be a whole multiple of the render",
                    "output_width",
                    render_res=f"{rw}x{rh}",
                )
            upscale_factor = out_w / float(rw)
            if not (1.1 <= upscale_factor <= 4.0):
                raise _fail(
                    ErrorCode.INVALID_INPUT,
                    f"output {out_w}x{out_h} needs an upscale factor of {upscale_factor:.2f}, outside the "
                    "model's 1.1-4.0 range",
                    "output_width",
                    factor=round(upscale_factor, 3),
                    render_res=f"{rw}x{rh}",
                )
        for name, value in (("output_width", out_w), ("output_height", out_h)):
            if value % 2 or not (128 <= value <= 2160):
                raise _fail(ErrorCode.INVALID_INPUT, f"{name} must be even and between 128 and 2160", name)
        if body.get("audio_base64"):
            raw = str(body["audio_base64"])
            if raw.startswith("data:"):
                raw = raw.split(",", 1)[-1]
            try:
                audio_bytes = base64.b64decode(raw, validate=False)
            except (binascii.Error, ValueError):
                raise _fail(ErrorCode.INVALID_INPUT, "audio_base64 is not valid base64", "audio_base64")
            if len(audio_bytes) > settings.max_image_bytes:
                raise _fail(
                    ErrorCode.IMAGE_TOO_LARGE,
                    f"audio is larger than {settings.max_image_bytes} bytes",
                    "audio_base64",
                )
    if tier == "gpu":
        raise APIError(
            ErrorCode.GPU_TIER_DISABLED,
            "The GPU tier is not enabled on this deployment.",
            status=503,
            details={
                "why": "The account's free ZeroGPU quota (about 300 GPU-seconds/day) is reserved for the operator's production station.",
                "use_instead": "tier=still2motion (default) or tier=auto",
            },
        )

    seed = body.get("seed")
    if seed is not None:
        try:
            seed = int(seed)
        except (TypeError, ValueError):
            raise _fail(ErrorCode.INVALID_INPUT, "seed must be an integer", "seed")

    if from_job:
        image = body.get("_from_job_image")
        if not image:
            raise _fail(ErrorCode.IMAGE_FETCH_FAILED, f"could not read a frame from job {from_job}", "from_job")
    else:
        image = fetch_image_bytes(image_url, settings) if image_url else decode_base64_image(image_b64, settings)

    if tier == "2.5d":
        try:
            from PIL import Image  # noqa: PLC0415 - only the 2.5d gate needs the pixels' size

            with Image.open(io.BytesIO(image)) as probe:
                plate_w, plate_h = probe.size
        except Exception:  # noqa: BLE001 - an unreadable plate is a 4xx, never a render
            raise _fail(ErrorCode.PLATE_UNREADABLE, "the plate could not be read as an image", "image_base64")
        try:
            twopoint5d.check_plate(plate_w, plate_h, out_w, out_h)
        except twopoint5d.PlateRejected as exc:
            raise APIError(exc.code, exc.message, status=422, details=dict(exc.details, field="image_base64"))

    params = {
        "duration_s": duration,
        "fps": fps,
        "width": width,
        "height": height,
        "motion": motion,
        "seed": seed,
        "prompt": prompt,
        "tier": tier,
        "source": "frame" if from_job else ("url" if image_url else "base64"),
        "source_ref": (str(body.get("source_ref") or "") or (image_url or ""))[:300],
    }
    if body.get("upscale") and tier != "2.5d":
        raise _fail(
            ErrorCode.INVALID_INPUT,
            "upscale is only available with tier=2.5d",
            "upscale",
            use_instead="tier=2.5d renders at 540x960; the other tiers render at the size you ask for",
        )
    if tier == "2.5d":
        params.update(
            {
                "upscale": upscale,
                "upscale_factor": upscale_factor,
                "dolly": dolly,
                "steady": steady,
                "clean": clean,
                "output_width": out_w,
                "output_height": out_h,
                "fps": 30,
                "has_audio": bool(audio_bytes),
            }
        )
        if audio_bytes:
            params["_audio_bytes"] = audio_bytes
    return params, image


def store_upload(data_dir: str, job_id: str, image: bytes) -> str:
    path = os.path.join(data_dir, "uploads", f"{job_id}.img")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(image)
    return path
