import base64
import time

import pytest

from conftest import make_png, wait_for_job

FAST = {"duration_s": 1, "fps": 12, "width": 128, "height": 128, "motion": "push_in", "seed": 3}


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_ready(client):
    resp = client.get("/ready")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ready"
    assert body["checks"]["ffmpeg"] is True


def test_index_is_html(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]


def test_openapi_contract(client):
    spec = client.get("/openapi.json").json()
    paths = spec["paths"]
    for path in ("/health", "/ready", "/v1/generate", "/v1/jobs/{job_id}", "/v1/jobs/{job_id}/video", "/v1/models", "/v1/limits", "/v1/warmup"):
        assert path in paths, path
    assert spec["info"]["version"]


def test_generate_end_to_end(client, png_b64):
    resp = client.post("/v1/generate", json={"image_base64": png_b64, **FAST})
    assert resp.status_code == 202, resp.text
    body = resp.json()
    job_id = body["job_id"]
    assert body["status"] == "queued"
    assert body["status_url"].endswith(f"/v1/jobs/{job_id}")
    assert resp.headers["location"].endswith(f"/v1/jobs/{job_id}")

    job = wait_for_job(client, job_id)
    assert job["status"] == "succeeded", job
    result = job["result"]
    assert result["codec"] == "h264"
    assert result["width"] == 128 and result["height"] == 128
    assert result["duration_s"] >= 0.9
    assert len(result["sha256"]) == 64

    video = client.get(f"/v1/jobs/{job_id}/video")
    assert video.status_code == 200
    assert video.headers["content-type"] == "video/mp4"
    assert video.content[4:8] == b"ftyp"
    assert len(video.content) > 1000


def test_deterministic_seed(client, png_b64):
    ids = []
    for _ in range(2):
        resp = client.post("/v1/generate", json={"image_base64": png_b64, **FAST})
        assert resp.status_code == 202
        job = wait_for_job(client, resp.json()["job_id"])
        assert job["status"] == "succeeded"
        ids.append(job["result"]["sha256"])
    assert ids[0] == ids[1]


def test_video_not_ready_is_409(client, png_b64):
    resp = client.post("/v1/generate", json={"image_base64": png_b64, **FAST})
    job_id = resp.json()["job_id"]
    early = client.get(f"/v1/jobs/{job_id}/video")
    if early.status_code == 200:
        pytest.skip("render finished before the check")
    assert early.status_code == 409
    assert early.json()["error"]["code"] == "JOB_NOT_READY"


def test_unknown_job_is_json_404(client):
    resp = client.get("/v1/jobs/job_doesnotexist")
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.json()["error"]["code"] == "JOB_NOT_FOUND"
    assert resp.json()["error"]["request_id"]


def test_unknown_path_is_json_404(client):
    resp = client.get("/v1/nope")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.parametrize(
    "payload,code",
    [
        ({}, "IMAGE_REQUIRED"),
        ({"image_base64": "AAAA", "image_url": "https://example.com/a.png"}, "IMAGE_REQUIRED"),
        ({"image_base64": "AAAA", "duration_s": 99}, "INVALID_INPUT"),
        ({"image_base64": "AAAA", "fps": 60}, "INVALID_INPUT"),
        ({"image_base64": "AAAA", "width": 127}, "INVALID_INPUT"),
        ({"image_base64": "AAAA", "motion": "spin"}, "INVALID_INPUT"),
        ({"image_base64": "AAAA", "tier": "gpu", "duration_s": 1, "fps": 12, "width": 128, "height": 128}, "GPU_TIER_DISABLED"),
    ],
)
def test_validation_errors(client, payload, code):
    resp = client.post("/v1/generate", json=payload)
    assert resp.status_code in (422, 503), resp.text
    assert resp.json()["error"]["code"] == code


def test_ssrf_guard(client):
    resp = client.post("/v1/generate", json={"image_url": "http://127.0.0.1:8000/x.png", **FAST})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "INVALID_INPUT"


def test_image_too_large(client):
    big = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * (4 * 1024 * 1024)).decode()
    resp = client.post("/v1/generate", json={"image_base64": big, **FAST})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "IMAGE_TOO_LARGE"


def test_idempotency_key(client, png_b64):
    headers = {"Idempotency-Key": "test-idem-1"}
    first = client.post("/v1/generate", json={"image_base64": png_b64, **FAST}, headers=headers)
    second = client.post("/v1/generate", json={"image_base64": png_b64, **FAST}, headers=headers)
    assert first.status_code == 202
    assert second.status_code == 200
    assert first.json()["job_id"] == second.json()["job_id"]
    assert second.headers.get("x-idempotent-replay") == "true"


def test_rate_limit(client, png_b64):
    from app.ratelimit import TokenBucketLimiter

    original = client.app.state.limiter
    client.app.state.limiter = TokenBucketLimiter(per_hour=1, burst=1)
    try:
        first = client.post("/v1/generate", json={"image_base64": png_b64, **FAST})
        assert first.status_code == 202
        second = client.post("/v1/generate", json={"image_base64": png_b64, **FAST})
        assert second.status_code == 429
        assert second.json()["error"]["code"] == "RATE_LIMITED"
        assert int(second.headers["retry-after"]) >= 1
    finally:
        client.app.state.limiter = original


def test_queue_full(client, png_b64):
    import app.config as config_module

    original = config_module.settings.queue_capacity
    object.__setattr__(config_module.settings, "queue_capacity", 0)
    try:
        resp = client.post("/v1/generate", json={"image_base64": png_b64, **FAST})
        assert resp.status_code == 429
        assert resp.json()["error"]["code"] == "QUEUE_FULL"
    finally:
        object.__setattr__(config_module.settings, "queue_capacity", original)


def test_cancel_queued_job(client, png_b64):
    resp = client.post("/v1/generate", json={"image_base64": png_b64, **FAST})
    job_id = resp.json()["job_id"]
    cancel = client.delete(f"/v1/jobs/{job_id}")
    assert cancel.status_code in (200, 409)
    if cancel.status_code == 200:
        assert cancel.json()["status"] == "canceled"


def test_fallback_chain(client, png_b64, monkeypatch):
    from app.render import still2motion

    real = still2motion.render
    failed_paths = set()

    def flaky(image_bytes, out_path, **kwargs):
        if out_path not in failed_paths:
            failed_paths.add(out_path)
            raise RuntimeError("injected failure")
        return real(image_bytes, out_path, **kwargs)

    monkeypatch.setattr(still2motion, "render", flaky)
    resp = client.post("/v1/generate", json={"image_base64": png_b64, **FAST})
    job = wait_for_job(client, resp.json()["job_id"])
    assert job["status"] == "succeeded"
    assert job["result"]["degraded"] is True
    assert job["result"]["attempts"] == 2


def test_render_failure_is_structured(client, png_b64, monkeypatch):
    from app.render import still2motion

    monkeypatch.setattr(still2motion, "render", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    resp = client.post("/v1/generate", json={"image_base64": png_b64, **FAST})
    job = wait_for_job(client, resp.json()["job_id"])
    assert job["status"] == "failed"
    assert job["error"]["code"] == "RENDER_FAILED"
    assert job["job_id"] == resp.json()["job_id"]


def test_models_and_limits(client):
    models = client.get("/v1/models").json()
    ids = [m["id"] for m in models["models"]]
    assert "still2motion" in ids and "generative_space" in ids
    limits = client.get("/v1/limits").json()
    assert limits["tier_generative"]["available"] is False
    assert limits["rate_limit"]["per_hour_per_client"] > 0
    assert limits["queue"]["capacity"] >= 0


def test_warmup(client):
    resp = client.post("/v1/warmup")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    assert resp.json()["warmup_ms"] >= 0


def test_generative_success_path(client, png_b64, monkeypatch, tmp_path):
    """When the generative backend returns a video, the job reports tier=generative."""
    import io
    import shutil

    from PIL import Image

    from app.render import generative, still2motion

    buf = io.BytesIO()
    Image.new("RGB", (128, 128), (30, 60, 120)).save(buf, format="PNG")
    sample = str(tmp_path / "gen.mp4")
    still2motion.render(buf.getvalue(), sample, 1.0, 12, 128, 128, seed=2, grain=0, particles=False)

    def fake_generate(image_path, out_path, duration_s, fps, prompt, timeout_s=300, seed=None):
        shutil.copyfile(sample, out_path)
        return {"tier": "generative", "space": "fake/space", "endpoint": "/generate_video", "elapsed_ms": 1, "degraded": False, "attempts": 1}

    monkeypatch.setenv("GENERATIVE_ENABLED", "true")
    monkeypatch.setattr(generative, "generate", fake_generate)
    resp = client.post("/v1/generate", json={"image_base64": png_b64, "tier": "generative", **FAST})
    job = wait_for_job(client, resp.json()["job_id"])
    assert job["status"] == "succeeded", job
    assert job["result"]["tier"] == "generative"
    assert job["result"]["space"] == "fake/space"


def test_generative_failure_fails_loudly_by_default(client, png_b64, monkeypatch):
    """tier=generative means generated motion or a clear failure, never a quieter clip."""
    from app.render import generative

    def boom(*args, **kwargs):
        raise RuntimeError("space down")

    monkeypatch.setenv("GENERATIVE_ENABLED", "true")
    monkeypatch.setattr(generative, "generate", boom)
    resp = client.post("/v1/generate", json={"image_base64": png_b64, "tier": "generative", **FAST})
    job = wait_for_job(client, resp.json()["job_id"])
    assert job["status"] == "failed", job
    assert job["error"]["code"] == "GENERATIVE_FAILED"


def test_generative_failure_falls_back_only_when_auto_is_explicit(client, png_b64, monkeypatch):
    """tier=auto is the explicit opt-in for the fallback, and the result says why it fell back."""
    from app.render import generative

    def boom(*args, **kwargs):
        raise RuntimeError("space down")

    monkeypatch.setenv("GENERATIVE_ENABLED", "true")
    monkeypatch.setattr(generative, "generate", boom)
    resp = client.post("/v1/generate", json={"image_base64": png_b64, "tier": "auto", **FAST})
    job = wait_for_job(client, resp.json()["job_id"])
    assert job["status"] == "succeeded", job
    assert job["result"]["tier"] == "still2motion"
    assert job["result"]["degraded"] is True
    assert job["result"]["degraded_reason"]["code"] == "GENERATIVE_FAILED"


def test_limits_reports_gpu_runs_not_seconds(client):
    """The generative allowance is counted in runs, and /v1/limits counts this service's runs."""
    import app.main as main_module

    gen = client.get("/v1/limits").json()["tier_generative"]
    assert gen["quota_model"] == "runs per day, not GPU-seconds"
    assert gen["quota_unit"].startswith("one run =")
    assert gen["runs_per_day_measured"]["low"] >= 1
    assert gen["runs_per_day_measured"]["high"] >= gen["runs_per_day_measured"]["low"]
    assert "Kemet" in gen["shared_with"]
    before = gen["runs_used_today"]
    assert isinstance(before, int) and before >= 0
    assert gen["runs_remaining"] == max(0, gen["runs_per_day_measured"]["low"] - before)

    main_module.app.state.store.record_gpu_run("succeeded", "unit-test")
    after = client.get("/v1/limits").json()["tier_generative"]
    assert after["runs_used_today"] == before + 1
    assert after["runs_remaining"] <= gen["runs_remaining"]


def test_strict_generative_job_parks_when_the_space_refuses(client, png_b64, monkeypatch):
    """A job accepted while the allowance looked fine, then refused by the Space, waits instead of degrading."""
    import app.main as main_module
    from app.render import generative

    monkeypatch.setenv("GENERATIVE_ENABLED", "true")
    monkeypatch.setattr(generative, "quota_blocked", lambda: False)

    def refuse(*args, **kwargs):
        raise generative.QuotaExhausted("You have exceeded your ZeroGPU quota.")

    monkeypatch.setattr(generative, "generate", refuse)
    store = main_module.app.state.store
    before = store.count_gpu_runs_since(0)

    resp = client.post("/v1/generate", json={"image_base64": png_b64, "tier": "generative", **FAST})
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["job_id"]
    deadline = time.time() + 30
    job = None
    while time.time() < deadline:
        job = client.get(f"/v1/jobs/{job_id}").json()
        if job.get("waiting_for"):
            break
        time.sleep(0.3)
    assert job["status"] == "queued"
    assert job["waiting_for"] == "gpu_quota"
    assert job["waiting_until"]
    assert store.count_gpu_runs_since(0) == before


def test_quota_blocked_auto_job_degrades_explicitly(client, png_b64, monkeypatch):
    """tier=auto keeps its contract: a clip always comes back, marked degraded with the reason."""
    import app.main as main_module
    from app.render import generative

    monkeypatch.setenv("GENERATIVE_ENABLED", "true")
    monkeypatch.setattr(generative, "quota_blocked", lambda: True)
    monkeypatch.setattr(
        generative,
        "quota_status",
        lambda: {
            "blocked": True,
            "blocked_until_unix": 0,
            "last_message": "You have exceeded your ZeroGPU quota.",
            "last_refusal_unix": 0,
            "cycle_hint_s": 86400,
        },
    )
    store = main_module.app.state.store
    before = store.count_gpu_runs_since(0)

    resp = client.post("/v1/generate", json={"image_base64": png_b64, "tier": "auto", **FAST})
    job = wait_for_job(client, resp.json()["job_id"])
    assert job["status"] == "succeeded"
    result = job["result"]
    assert result["degraded"] is True
    assert result["generative_fallback"]["code"] == "GPU_QUOTA_EXHAUSTED"
    # a degraded result must say why, not just carry a boolean
    reason = result["degraded_reason"]
    assert reason["code"] == "GPU_QUOTA_EXHAUSTED"
    assert reason["requested_tier"] == "auto"
    assert reason["served_tier"] == "still2motion"
    assert reason["message"]
    assert "generative" in reason["how_to_get_generative"]
    assert store.count_gpu_runs_since(0) == before


def test_quota_refusal_spends_no_run(client, png_b64, monkeypatch):
    """A ZeroGPU refusal means the allowance was already gone, so it must not count as a run."""
    import app.main as main_module
    from app.render import generative

    monkeypatch.setenv("GENERATIVE_ENABLED", "true")
    monkeypatch.setattr(generative, "quota_blocked", lambda: False)

    def refuse(*args, **kwargs):
        raise RuntimeError(
            "all generative spaces failed: AppError: You have exceeded your ZeroGPU runs limit."
        )

    monkeypatch.setattr(generative, "generate", refuse)
    store = main_module.app.state.store
    before = store.count_gpu_runs_since(0)
    resp = client.post("/v1/generate", json={"image_base64": png_b64, "tier": "auto", **FAST})
    job = wait_for_job(client, resp.json()["job_id"])
    assert job["status"] == "succeeded"
    assert job["result"]["degraded"] is True
    assert store.count_gpu_runs_since(0) == before


def test_frame_extraction_and_chaining(client, png_b64):
    """A finished clip yields a frame, and that frame can seed the next shot with from_job."""
    import base64 as b64

    first = client.post("/v1/generate", json={"image_base64": png_b64, **FAST}).json()["job_id"]
    assert wait_for_job(client, first)["status"] == "succeeded"

    frame = client.post(f"/v1/jobs/{first}/frame", json={})
    assert frame.status_code == 200, frame.text
    body = frame.json()
    assert body["engine"] == "local"
    assert body["media_type"] == "image/png"
    assert body["bytes"] > 100
    assert b64.b64decode(body["image_base64"])[:4] == b"\x89PNG"
    assert body["next_step"]["chain"]["from_job"] == first

    mid = client.post(f"/v1/jobs/{first}/frame", json={"timestamp_s": 0.5})
    assert mid.status_code == 200 and mid.json()["timestamp_s"] == 0.5

    nxt = client.post("/v1/generate", json={"from_job": first, "duration_s": 1, "fps": 12, "width": 128, "height": 128, "tier": "still2motion"})
    assert nxt.status_code == 202, nxt.text
    job = wait_for_job(client, nxt.json()["job_id"])
    assert job["status"] == "succeeded"
    assert job["params"]["source"] == "frame"


def test_frame_rejects_unknown_and_unfinished_jobs(client):
    assert client.post("/v1/jobs/job_doesnotexist/frame", json={}).status_code == 404
    assert client.post("/v1/generate", json={"from_job": "job_doesnotexist", "tier": "still2motion"}).status_code == 404


def test_generate_rejects_two_image_sources(client, png_b64):
    resp = client.post("/v1/generate", json={"image_base64": png_b64, "from_job": "job_x", **FAST})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "IMAGE_REQUIRED"


def test_job_survives_a_restart_via_durable_record(client, monkeypatch):
    """After a restart the local store is empty; the job must still answer 200 from the durable copy."""
    from app import persist

    record = {
        "id": "job_persisted0001",
        "status": "succeeded",
        "tier": "generative",
        "created_at": "2026-12-16T07:00:00Z",
        "updated_at": "2026-12-16T07:00:21Z",
        "request_id": "req_persisted",
        "params": {"duration_s": 3.0, "tier": "generative"},
        "result": {"tier": "generative", "space": "Saravutw/WAN2.2_I2V_LIGHTNING_4-8step_custom", "bytes": 1000},
        "error": None,
    }
    monkeypatch.setattr(persist, "load_job", lambda job_id: dict(record) if job_id == record["id"] else None)
    resp = client.get(f"/v1/jobs/{record['id']}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "succeeded"
    assert body["result"]["tier"] == "generative"


def test_persist_disabled_by_default_in_tests():
    from app import persist

    assert persist.enabled() is False
    assert persist.load_job("job_whatever") is None


def test_shots_scene_chains_and_stitches(client, png_b64):
    """Two shots in one call, deterministic tier: chained by frames, stitched on the CPU."""
    resp = client.post(
        "/v1/shots",
        json={
            "image_base64": png_b64,
            "prompts": ["he looks up", "he turns away"],
            "duration_s": 1,
            "tier": "still2motion",
            "width": 128,
            "height": 128,
            "fps": 12,
            "seed": 41,
        },
    )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["kind"] == "scene" and body["shot_count"] == 2
    job = wait_for_job(client, body["job_id"], timeout=180)
    assert job["status"] == "succeeded", job
    result = job["result"]
    assert result["kind"] == "scene"
    assert result["shot_count"] == 2
    assert len(result["shots"]) == 2
    assert result["shots"][0]["job_id"] != result["shots"][1]["job_id"]
    assert result["stitch"] in ("copy", "reencode")
    assert result["bytes"] > 1000
    assert result["duration_s"] > 1.5
    assert "quota" in result and "remaining_s" in result["quota"]


def test_shots_refuses_generative_when_quota_is_spent(client, png_b64, monkeypatch):
    from app.render import generative

    monkeypatch.setattr(generative, "quota_blocked", lambda: True)
    monkeypatch.setattr(
        generative,
        "quota_status",
        lambda: {"blocked": True, "blocked_until_unix": int(time.time()) + 3600, "declared_exhausted_until_unix": int(time.time()) + 3600, "last_message": "daily limit reached"},
    )
    resp = client.post(
        "/v1/shots",
        json={"image_base64": png_b64, "prompts": ["a"], "duration_s": 1, "tier": "generative"},
    )
    assert resp.status_code == 503, resp.text
    err = resp.json()["error"]
    assert err["code"] == "GPU_QUOTA_EXHAUSTED"
    assert err["details"]["quota"]["exhausted"] is True
    assert "remaining_s" in err["details"]["quota"]


def test_quota_endpoint(client):
    body = client.get("/v1/quota").json()
    for key in ("exhausted", "remaining_s", "daily_budget_s", "anonymous_budget_s", "runs_used_today", "counted_from"):
        assert key in body


def test_scene_conforms_to_delivery_size(client, png_b64):
    """A scene comes back at 1080x1920 by default: cover + centre crop, never stretched."""
    resp = client.post(
        "/v1/shots",
        json={
            "image_base64": png_b64,
            "prompts": ["a", "b"],
            "duration_s": 1,
            "tier": "still2motion",
            "width": 240,
            "height": 416,
            "fps": 12,
        },
    )
    assert resp.status_code == 202, resp.text
    job = wait_for_job(client, resp.json()["job_id"], timeout=180)
    assert job["status"] == "succeeded", job
    result = job["result"]
    assert result["conformed"]["mode"] == "cover_center_crop"
    assert (result["width"], result["height"]) == (1080, 1920)
    assert result["shots"][0]["duration_s"] == 1.0


def test_scene_progress_is_visible(client, png_b64):
    resp = client.post(
        "/v1/shots",
        json={"image_base64": png_b64, "prompts": ["a", "b"], "duration_s": 1, "tier": "still2motion", "width": 128, "height": 128, "fps": 12, "output_width": 0, "output_height": 0},
    )
    job_id = resp.json()["job_id"]
    seen = None
    deadline = time.time() + 60
    while time.time() < deadline:
        job = client.get(f"/v1/jobs/{job_id}").json()
        seen = job.get("progress")
        if job["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.2)
    assert seen is not None, "a scene job must expose progress while it runs"
    assert seen["shot_count"] == 2
    assert 0 <= seen["shots_done"] <= 2
    final = client.get(f"/v1/jobs/{job_id}").json()
    assert final["status"] == "succeeded"
    assert final["result"]["conformed"] is None  # output 0 = keep the source size


def test_scene_conforms_once_not_per_shot(client, png_b64):
    """Shots keep their own size; only the finished scene is conformed (no double upscale)."""
    resp = client.post(
        "/v1/shots",
        json={
            "image_base64": png_b64,
            "shots": [{"prompt": "a", "duration_s": 1}, {"prompt": "b", "duration_s": 1}],
            "duration_s": 2,
            "tier": "still2motion",
            "width": 240,
            "height": 416,
            "fps": 12,
        },
    )
    assert resp.status_code == 202, resp.text
    job = wait_for_job(client, resp.json()["job_id"], timeout=180)
    assert job["status"] == "succeeded", job
    assert job["result"]["conformed"]["width"] == 1080
    shot_ids = [s["job_id"] for s in job["result"]["shots"]]
    for index, shot_id in enumerate(shot_ids):
        shot = client.get(f"/v1/jobs/{shot_id}").json()
        # the shot itself was never conformed: it keeps the requested frame size
        assert shot["result"]["width"] == 240 and shot["result"]["height"] == 416
        assert "conformed" not in shot["result"]
        if index > 0:
            assert shot["params"]["source"] == "frame", "shot N must start on shot N-1's last frame"


def test_shots_refuses_multi_shot_scenes_on_the_free_host(client, png_b64, monkeypatch):
    """0.1 vCPU cannot carry several shots in one job: refuse clearly instead of dying mid-scene."""
    monkeypatch.setenv("MAX_SHOTS_PER_SCENE", "1")
    resp = client.post(
        "/v1/shots",
        json={"image_base64": png_b64, "prompts": ["a", "b"], "duration_s": 1, "tier": "still2motion"},
    )
    assert resp.status_code == 422, resp.text
    err = resp.json()["error"]
    assert err["code"] == "TIER_TOO_HEAVY"
    assert err["details"]["max_shots"] == 1
    assert "from_job" in err["details"]["use_instead"]
    # one shot is still fine
    ok = client.post(
        "/v1/shots",
        json={"image_base64": png_b64, "prompts": ["a"], "duration_s": 1, "tier": "still2motion", "width": 128, "height": 128, "fps": 12, "output_width": 0, "output_height": 0},
    )
    assert ok.status_code == 202, ok.text


def test_health_reports_persist_state_and_raises_an_alert(client, monkeypatch):
    """A silent durability failure is exactly what went unnoticed for a day: /health must show it."""
    from app import persist

    body = client.get("/health").json()
    assert "persist" in body
    for key in ("attempts", "failures_today", "consecutive_failures", "last_ok", "enabled"):
        assert key in body["persist"]
    assert body["alerts"]["persist_degraded"] is False  # persistence is off in tests, nothing to degrade

    # three consecutive failures must raise the alert flag
    monkeypatch.setattr(persist, "enabled", lambda: True)
    for _ in range(3):
        persist._note(False, "HTTP 400: rejected")
    body = client.get("/health").json()
    assert body["persist"]["consecutive_failures"] >= 3
    assert body["alerts"]["persist_degraded"] is True
    assert body["persist"]["last_error"]
    persist._note(True)  # a success clears the streak
    assert client.get("/health").json()["persist"]["consecutive_failures"] == 0


def test_knee_apk_download_is_served_byte_identical(client):
    """A static APK must come back exactly as shipped, with the Android media type."""
    import hashlib

    resp = client.get("/dl/knee-app.apk")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/vnd.android.package-archive"
    assert "attachment" in resp.headers["content-disposition"]
    assert "knee-app.apk" in resp.headers["content-disposition"]
    assert resp.headers["content-disposition"].count("filename*=UTF-8''") == 1
    assert hashlib.sha256(resp.content).hexdigest() == "eda3e8873583e3a6f7573e65181b28c132d7df4389aedc620725be2bcefa2a4d"


def test_unknown_download_is_a_json_404(client):
    resp = client.get("/dl/nope.apk")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "NOT_FOUND"


def test_default_tier_is_generative_not_silent_fallback(client, png_b64, monkeypatch):
    """No tier in the request means real generated motion or a clear failure, never a quieter clip."""
    from app.render import generative

    monkeypatch.setattr(generative, "quota_blocked", lambda: True)
    monkeypatch.setattr(
        generative,
        "quota_status",
        lambda: {"blocked": True, "blocked_until_unix": int(time.time()) + 600, "declared_exhausted_until_unix": int(time.time()) + 600, "last_message": "daily limit reached"},
    )
    resp = client.post("/v1/generate", json={"image_base64": png_b64, **FAST})
    assert resp.status_code == 503, resp.text
    assert resp.json()["error"]["code"] == "GPU_QUOTA_EXHAUSTED"
