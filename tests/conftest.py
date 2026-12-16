import os
import pathlib
import sys
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="anim-test-"))
os.environ.setdefault("MAX_DURATION_S", "2")
os.environ.setdefault("MIN_DURATION_S", "1")
os.environ.setdefault("MAX_IMAGE_BYTES", str(3 * 1024 * 1024))
os.environ.setdefault("RATE_LIMIT_PER_HOUR", "600")
os.environ.setdefault("RATE_LIMIT_BURST", "200")
os.environ.setdefault("QUEUE_CAPACITY", "50")
os.environ.setdefault("LOG_LEVEL", "WARNING")
# tests must never call a real Space: the generative tier is exercised with mocks only
os.environ.setdefault("GENERATIVE_ENABLED", "false")
os.environ.setdefault("PUBLIC_BASE_URL", "https://example.hf.space")
# durability writes to the Hub: never from tests
os.environ.setdefault("PERSIST_ENABLED", "false")
# the free host caps a scene at one shot; the tests exercise the multi-shot machinery
os.environ.setdefault("MAX_SHOTS_PER_SCENE", "8")

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import io  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

import app.main as main_module  # noqa: E402


def make_png(width: int = 256, height: int = 256, color=(120, 80, 40)) -> bytes:
    img = Image.new("RGB", (width, height), color)
    for x in range(0, width, 8):
        for y in range(0, height, 8):
            img.putpixel((x, y), (min(255, color[0] + 40), color[1], min(255, color[2] + 60)))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture(scope="session")
def client():
    with TestClient(main_module.app) as c:
        yield c


@pytest.fixture()
def png_b64():
    import base64

    return base64.b64encode(make_png()).decode()


def wait_for_job(client, job_id, timeout=120.0):
    import time

    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        resp = client.get(f"/v1/jobs/{job_id}")
        assert resp.status_code == 200, resp.text
        last = resp.json()
        if last["status"] in ("succeeded", "failed", "canceled"):
            return last
        time.sleep(0.4)
    raise AssertionError(f"job did not finish: {last}")
