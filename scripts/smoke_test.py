#!/usr/bin/env python3
"""Post-deploy smoke test: call the live API and prove a real MP4 comes back."""
import base64
import io
import json
import sys
import time

import httpx
from PIL import Image

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
# The probe must never spend one of the account's ~4-5 daily generative runs: it asks for the
# deterministic tier by default. Pass --generative to exercise the GPU path on purpose.
GENERATIVE = "--generative" in sys.argv[1:]
BASE = (ARGS[0] if ARGS else "http://127.0.0.1:8000").rstrip("/")


def make_png() -> str:
    img = Image.new("RGB", (512, 512), (110, 70, 40))
    for x in range(0, 512, 16):
        for y in range(0, 512, 16):
            img.putpixel((x, y), (200, 170, 90))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def main() -> int:
    report = {"base": BASE}
    with httpx.Client(timeout=120) as client:
        for path in ("/health", "/ready", "/v1/limits", "/v1/models"):
            resp = client.get(BASE + path)
            report[path] = {"status": resp.status_code, "body": resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text[:200]}
            print(path, resp.status_code)
        payload = {
            "image_base64": make_png(),
            "duration_s": 3,
            "fps": 18,
            "width": 480,
            "height": 854,
            "motion": "push_in",
            "seed": 11,
            "tier": "generative" if GENERATIVE else "still2motion",
        }
        started = time.time()
        resp = client.post(BASE + "/v1/generate", json=payload)
        print("POST /v1/generate", resp.status_code)
        report["generate"] = {"status": resp.status_code, "body": resp.text[:400]}
        if resp.status_code != 202:
            print(json.dumps(report, indent=1))
            return 1
        job_id = resp.json()["job_id"]
        state = None
        deadline = time.time() + 900
        while time.time() < deadline:
            state = client.get(f"{BASE}/v1/jobs/{job_id}").json()
            if state["status"] in ("succeeded", "failed", "canceled"):
                break
            time.sleep(5)
        print("job:", state["status"], json.dumps(state.get("result") or state.get("error"))[:400])
        report["job"] = state
        if state["status"] != "succeeded":
            print(json.dumps(report, indent=1))
            return 1
        video = client.get(state["result"]["video_url"])
        print("GET video", video.status_code, len(video.content), "bytes")
        report["video"] = {"status": video.status_code, "bytes": len(video.content), "elapsed_s": round(time.time() - started, 1)}
        ok = video.status_code == 200 and len(video.content) > 10_000 and video.content[4:8] == b"ftyp"
        out = "/tmp/smoke_out.mp4"
        if ok:
            with open(out, "wb") as fh:
                fh.write(video.content)
            print("saved", out)
        print(json.dumps(report, indent=1))
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
