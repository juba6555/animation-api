"""tier=2.5d: the plate gate, the parameter contract, and the pause switch. No render here."""
import base64
import dataclasses
import io

import pytest
from PIL import Image

from app import validate
from app.config import settings
from app.errors import APIError
from app.render import twopoint5d


def _png(width: int, height: int) -> str:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (40, 30, 20)).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _on():
    return dataclasses.replace(settings, enable_2p5d=True)


def _body(**extra):
    body = {"tier": "2.5d", "image_base64": _png(1080, 1920), "duration_s": 1.5}
    body.update(extra)
    return body


def test_portrait_plate_is_accepted():
    info = twopoint5d.check_plate(1080, 1920, 1080, 1920)
    assert info["visible_width_fraction"] == pytest.approx(1.0, abs=0.01)


def test_landscape_plate_is_rejected():
    with pytest.raises(twopoint5d.PlateRejected) as exc:
        twopoint5d.check_plate(1920, 1080, 1080, 1920)
    assert exc.value.code == "PLATE_WRONG_ASPECT"


def test_small_plate_is_rejected():
    with pytest.raises(twopoint5d.PlateRejected) as exc:
        twopoint5d.check_plate(320, 568, 1080, 1920)
    assert exc.value.code == "PLATE_TOO_SMALL"


def test_paused_tier_says_so():
    paused = dataclasses.replace(settings, enable_2p5d=False)
    with pytest.raises(APIError) as exc:
        validate.normalize_request(_body(), paused)
    assert exc.value.status == 503
    assert exc.value.code == "TIER_PAUSED"


def test_dolly_above_the_measured_limit_is_rejected():
    with pytest.raises(APIError) as exc:
        validate.normalize_request(_body(dolly=0.25), _on())
    assert exc.value.status == 422
    assert exc.value.details["field"] == "dolly"


def test_still2motion_knobs_are_rejected_not_ignored():
    with pytest.raises(APIError) as exc:
        validate.normalize_request(_body(width=1080), _on())
    assert exc.value.details["field"] == "width"


def test_defaults_fill_the_delivery_size_and_fps():
    params, image = validate.normalize_request(_body(), _on())
    assert params["output_width"] == 1080 and params["output_height"] == 1920
    assert params["fps"] == 30
    assert params["dolly"] == 0.08
    assert params["tier"] == "2.5d"
    assert image[:4] == b"\x89PNG"


def test_narration_is_carried_as_bytes_not_in_params():
    wav = base64.b64encode(b"RIFF0000WAVEfmt ").decode()
    params, _ = validate.normalize_request(_body(audio_base64=wav), _on())
    assert params["has_audio"] is True
    assert params["_audio_bytes"].startswith(b"RIFF")


def test_upscale_defaults_off():
    params, _ = validate.normalize_request(_body(), _on())
    assert params["upscale"] is False


def test_upscale_is_opt_in_and_2p5d_only():
    params, _ = validate.normalize_request(_body(upscale=True), _on())
    assert params["upscale"] is True
    with pytest.raises(APIError) as exc:
        validate.normalize_request({"tier": "still2motion", "image_base64": _png(1080, 1920), "duration_s": 1.5, "upscale": True}, _on())
    assert exc.value.details["field"] == "upscale"


def test_upscale_can_be_switched_off_on_the_host():
    off = dataclasses.replace(_on(), upscale_available=False)
    with pytest.raises(APIError) as exc:
        validate.normalize_request(_body(upscale=True), off)
    assert exc.value.status == 422


def test_upscale_factor_follows_the_requested_size():
    params, _ = validate.normalize_request(_body(upscale=True, output_width=1080, output_height=1920), _on())
    assert params["upscale_factor"] == pytest.approx(2.0)
    # 540x960 render -> 810x1440 is exactly 1.5x, inside the model's range
    params, _ = validate.normalize_request(_body(upscale=True, output_width=810, output_height=1440), _on())
    assert params["upscale_factor"] == pytest.approx(1.5)


def test_upscale_accepts_any_size_with_the_render_aspect():
    # 720x1280 is the same 9:16 as the 540x960 render, so it is a clean 1.33x and must be accepted
    params, _ = validate.normalize_request(_body(upscale=True, output_width=720, output_height=1280), _on())
    assert params["upscale_factor"] == pytest.approx(720 / 540)


def test_upscale_rejects_a_size_the_render_cannot_reach():
    with pytest.raises(APIError) as exc:
        validate.normalize_request(_body(upscale=True, output_width=1080, output_height=1080), _on())
    assert exc.value.details["field"] == "output_width"
    assert exc.value.details["render_res"] == "540x960"
