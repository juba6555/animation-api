"""Durable job records on the Hugging Face Hub.

The free host's disk is ephemeral: a restart or a redeploy wipes `/data`, and with it the job rows and
the finished videos. A caller that polls `/v1/jobs/{id}` afterwards got a 404, which reads as "the API
lost my work". So every finished job is also written to a private dataset repo (JSON record + the mp4),
and the API falls back to it when the local store or file is gone.

Cost: one HTTPS commit per finished job, in a background thread. If the Hub is unreachable the job is
unaffected; only durability is lost, and that is logged.
"""
import base64
import json
import logging
import os
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger("persist")

DEFAULT_REPO = "Juba6555/animation-api-jobs"
MAX_VIDEO_BYTES = 8 * 1024 * 1024
TIMEOUT_S = 30.0
KEEP_FIELDS = ("id", "status", "tier", "created_at", "updated_at", "request_id", "params", "result", "error")


def enabled() -> bool:
    raw = os.getenv("PERSIST_ENABLED", "true").strip().lower()
    if raw not in ("1", "true", "yes", "on"):
        return False
    return bool(_token())


def _token() -> str:
    return os.getenv("HF_TOKEN", "").strip()


def _repo() -> str:
    return os.getenv("PERSIST_REPO", DEFAULT_REPO)


def _headers() -> Dict[str, str]:
    return {"Authorization": f"Bearer {_token()}"}


def record_for(job: Dict[str, Any]) -> Dict[str, Any]:
    return {key: job.get(key) for key in KEEP_FIELDS if key in job}


def save_job(job: Dict[str, Any], video_path: Optional[str] = None) -> bool:
    """Commit the job record (and its clip) to the Hub. Returns True when the commit landed."""
    if not enabled() or not job.get("id"):
        return False
    files = [
        {
            "path": f"jobs/{job['id']}.json",
            "content": base64.b64encode(json.dumps(record_for(job)).encode()).decode(),
            "encoding": "base64",
        }
    ]
    if video_path and os.path.exists(video_path) and os.path.getsize(video_path) <= MAX_VIDEO_BYTES:
        # The Hub rejects binary blobs in a JSON commit ("use Xet"), so the clip travels as base64
        # inside a .b64 text file: same endpoint, no binary, and it decodes back byte for byte.
        with open(video_path, "rb") as fh:
            files.append(
                {
                    "path": f"videos/{job['id']}.mp4.b64",
                    "content": base64.b64encode(fh.read()).decode(),
                }
            )
    payload = {"summary": f"job {job['id']} {job.get('status')}", "files": files}
    try:
        with httpx.Client(timeout=TIMEOUT_S) as client:
            resp = client.post(
                f"https://huggingface.co/api/datasets/{_repo()}/commit/main",
                headers=_headers(),
                json=payload,
            )
        if resp.status_code >= 400:
            logger.warning("persist commit refused", extra={"error_code": "PERSIST_FAILED", "status": resp.status_code})
            return False
        return True
    except Exception:  # noqa: BLE001 - durability must never break a render
        logger.warning("persist commit failed", extra={"error_code": "PERSIST_FAILED"})
        return False


def load_job(job_id: str) -> Optional[Dict[str, Any]]:
    """Read a job record back from the Hub after a restart. None when it was never persisted."""
    if not enabled() or not job_id.startswith("job_"):
        return None
    try:
        with httpx.Client(timeout=TIMEOUT_S, follow_redirects=True) as client:
            resp = client.get(
                f"https://huggingface.co/datasets/{_repo()}/resolve/main/jobs/{job_id}.json",
                headers=_headers(),
            )
        if resp.status_code >= 400:
            return None
        record = resp.json()
        if not isinstance(record, dict):
            return None
        record.setdefault("created_ts", 0)
        return record
    except Exception:  # noqa: BLE001
        return None


def fetch_video(job_id: str, dest_path: str) -> bool:
    """Restore a clip that a restart deleted from the local disk."""
    if not enabled() or not job_id.startswith("job_"):
        return False
    try:
        with httpx.Client(timeout=60.0, follow_redirects=True) as client:
            resp = client.get(
                f"https://huggingface.co/datasets/{_repo()}/resolve/main/videos/{job_id}.mp4.b64",
                headers=_headers(),
            )
        if resp.status_code >= 400 or not resp.content:
            return False
        try:
            data = base64.b64decode(resp.content)
        except (ValueError, base64.binascii.Error):
            return False
        if not data:
            return False
        os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
        with open(dest_path, "wb") as fh:
            fh.write(data)
        return True
    except Exception:  # noqa: BLE001
        return False
