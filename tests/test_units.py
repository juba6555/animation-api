import io

import pytest
from PIL import Image

from app.ratelimit import TokenBucketLimiter
from app.render import still2motion


def test_limiter_bucket_refills():
    limiter = TokenBucketLimiter(per_hour=3600, burst=2)
    assert limiter.allow("a", now=0.0)[0] is True
    assert limiter.allow("a", now=0.0)[0] is True
    blocked, retry = limiter.allow("a", now=0.0)
    assert blocked is False and retry >= 1
    assert limiter.allow("a", now=2.0)[0] is True


def test_limiter_isolates_keys():
    limiter = TokenBucketLimiter(per_hour=1, burst=1)
    assert limiter.allow("a", now=0.0)[0] is True
    assert limiter.allow("b", now=0.0)[0] is True


def test_load_image_rejects_garbage():
    with pytest.raises(ValueError):
        still2motion.load_image(b"not an image")


def test_render_rejects_unknown_motion(tmp_path):
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (10, 20, 30)).save(buf, format="PNG")
    with pytest.raises(ValueError):
        still2motion.render(buf.getvalue(), str(tmp_path / "x.mp4"), 1.0, 12, 64, 64, motion="spin")


def test_probe_validates_size(tmp_path):
    from app.render.probe import ProbeError, validate

    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (10, 20, 30)).save(buf, format="PNG")
    out = tmp_path / "clip.mp4"
    still2motion.render(buf.getvalue(), str(out), 1.0, 12, 64, 64, seed=1, grain=0, particles=False)
    info = validate(str(out), 64, 64, 1.0)
    assert info["codec"] == "h264"
    with pytest.raises(ProbeError):
        validate(str(out), 128, 128, 1.0)


def test_store_counts_gpu_runs(tmp_path):
    import time

    from app.store import JobStore

    store = JobStore(str(tmp_path / "jobs.db"))
    assert store.count_gpu_runs_since(0) == 0
    store.record_gpu_run("succeeded", "Saravutw/WAN2.2")
    store.record_gpu_run("failed", "AppError: boom")
    store.record_gpu_run("refused", "You have exceeded your ZeroGPU runs limit")
    assert store.count_gpu_runs_since(0) == 2
    assert store.count_gpu_runs_since(time.time() + 60) == 0


def test_store_parks_and_releases_waiting_jobs(tmp_path):
    import time

    from app.store import JobStore

    store = JobStore(str(tmp_path / "jobs.db"))
    job = store.create("still2motion", {"tier": "generative"}, "req")
    assert store.count_ready("queued") == 1
    store.mark_waiting(job["id"], "gpu_quota", time.time() + 3600)
    parked = store.get(job["id"])
    assert parked["status"] == "queued" and parked["waiting_for"] == "gpu_quota"
    assert store.count_ready("queued") == 0
    assert store.due_waiting(time.time()) == []
    released = store.due_waiting(time.time() + 3700)
    assert released == [job["id"]]
    assert store.get(job["id"])["waiting_for"] is None
    assert store.count_ready("queued") == 1


def test_persist_stats_are_written_as_text_and_merged(monkeypatch, tmp_path):
    """The counters must be durable and text-only (the Hub rejects binary files in a commit)."""
    import json

    from app import persist

    sent = {}

    class FakeResp:
        status_code = 200
        text = ""

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, headers=None, json=None):
            sent["url"] = url
            sent["payload"] = json
            return FakeResp()

        def get(self, url, headers=None):
            class R:
                status_code = 200

                @staticmethod
                def json():
                    import time

                    return {
                        "day": time.strftime("%Y-%m-%d", time.gmtime()),
                        "attempts": 7,
                        "failures": 4,
                        "failures_today": 2,
                        "consecutive_failures": 2,
                        "last_ok": False,
                        "last_error": "HTTP 400: rejected",
                    }

            return R()

    monkeypatch.setenv("HF_TOKEN", "tok")
    monkeypatch.setenv("PERSIST_ENABLED", "true")
    monkeypatch.setattr(persist.httpx, "Client", FakeClient)
    monkeypatch.setattr(persist, "_schedule_flush", lambda: None)

    assert persist._flush_stats({"day": "2026-12-16", "attempts": 1}) is True
    entry = sent["payload"]["files"][0]
    assert entry["path"] == persist.STATS_PATH
    assert "encoding" not in entry  # plain text, never a binary blob
    json.loads(entry["content"])

    merged = persist.load_stats()
    assert merged["failures_today"] == 2
    assert merged["last_error"] == "HTTP 400: rejected"
    assert merged["loaded_from_hub"] is True
