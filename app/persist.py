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
import threading
import time
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger("persist")

DEFAULT_REPO = "Juba6555/animation-api-jobs"
MAX_VIDEO_BYTES = 8 * 1024 * 1024
STATS_PATH = "meta/persist_stats.json"
TIMEOUT_S = 30.0
KEEP_FIELDS = ("id", "status", "tier", "created_at", "updated_at", "request_id", "params", "result", "error")

# A silent failure here is what let durability rot from v0.2.2 to v0.3.3 without anyone noticing, so
# every attempt is counted and every failure is logged at ERROR, and /health publishes the state.
_stats_lock = threading.Lock()
_stats: Dict[str, Any] = {
    "attempts": 0,
    "failures": 0,
    "consecutive_failures": 0,
    "last_attempt_at": None,
    "last_ok": None,
    "last_error": None,
    "failures_today": 0,
    "day": None,
}


def _day(now: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(now))


def _note(ok: bool, error: Optional[str] = None) -> None:
    now = time.time()
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    with _stats_lock:
        if _stats["day"] != day:
            _stats["day"] = day
            _stats["failures_today"] = 0
        _stats["attempts"] += 1
        _stats["last_attempt_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
        _stats["last_ok"] = bool(ok)
        if ok:
            _stats["consecutive_failures"] = 0
        else:
            _stats["failures"] += 1
            _stats["failures_today"] += 1
            _stats["consecutive_failures"] += 1
            _stats["last_error"] = (error or "")[:300]
    _schedule_flush()


def _schedule_flush() -> None:
    """Mirror the counters into the durable repo so a restart does not erase the day's history."""
    if not enabled():
        return
    now = time.time()
    with _stats_lock:
        if now - _stats.get("last_flush_at", 0.0) < 10.0:
            return
        _stats["last_flush_at"] = now
        snapshot = {
            "day": _stats["day"],
            "attempts": _stats["attempts"],
            "failures": _stats["failures"],
            "failures_today": _stats["failures_today"],
            "consecutive_failures": _stats["consecutive_failures"],
            "last_attempt_at": _stats["last_attempt_at"],
            "last_ok": _stats["last_ok"],
            "last_error": _stats["last_error"],
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
        }
    threading.Thread(target=_flush_stats, args=(snapshot,), name="persist-stats", daemon=True).start()


def _flush_stats(snapshot: Dict[str, Any]) -> bool:
    """Commit the counters as plain JSON text (never binary: the Hub rejects those)."""
    if not enabled():
        return False
    payload = {
        "summary": f"persist stats {snapshot.get('day')}",
        "files": [{"path": STATS_PATH, "content": json.dumps(snapshot, ensure_ascii=False)}],
    }
    try:
        with httpx.Client(timeout=TIMEOUT_S) as client:
            resp = client.post(
                f"https://huggingface.co/api/datasets/{_repo()}/commit/main",
                headers=_headers(),
                json=payload,
            )
        if resp.status_code >= 400:
            logger.error(
                "persist stats commit refused",
                extra={"error_code": "PERSIST_FAILED", "status": resp.status_code, "body": (resp.text or "")[:200]},
            )
            return False
        return True
    except Exception as exc:  # noqa: BLE001
        logger.error("persist stats commit failed", extra={"error_code": "PERSIST_FAILED", "error": str(exc)[:200]})
        return False


def load_stats() -> Dict[str, Any]:
    """Read the counters back at startup and merge today's history into this process."""
    if not enabled():
        return stats()
    try:
        with httpx.Client(timeout=TIMEOUT_S, follow_redirects=True) as client:
            resp = client.get(
                f"https://huggingface.co/datasets/{_repo()}/resolve/main/{STATS_PATH}",
                headers=_headers(),
            )
        if resp.status_code >= 400:
            return stats()
        stored = resp.json()
        if not isinstance(stored, dict):
            return stats()
    except Exception:  # noqa: BLE001
        return stats()
    today = _day(time.time())
    with _stats_lock:
        _stats["day"] = today
        if stored.get("day") == today:
            _stats["attempts"] = int(stored.get("attempts") or 0)
            _stats["failures"] = int(stored.get("failures") or 0)
            _stats["failures_today"] = int(stored.get("failures_today") or 0)
            _stats["consecutive_failures"] = int(stored.get("consecutive_failures") or 0)
        _stats["last_attempt_at"] = stored.get("last_attempt_at")
        _stats["last_ok"] = stored.get("last_ok")
        _stats["last_error"] = stored.get("last_error")
        _stats["loaded_from_hub"] = True
    return stats()


def stats() -> Dict[str, Any]:
    with _stats_lock:
        out = dict(_stats)
    out["enabled"] = enabled()
    out["repo"] = _repo()
    return out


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
    try:
        return _commit(job, video_path)
    except Exception as exc:  # noqa: BLE001 - durability must never break a render
        logger.error(
            "persist raised",
            extra={"error_code": "PERSIST_FAILED", "job_id": job.get("id"), "error": str(exc)[:200]},
        )
        _note(False, f"{type(exc).__name__}: {exc}")
        return False


def _commit(job: Dict[str, Any], video_path: Optional[str]) -> bool:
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
            body = (resp.text or "")[:200]
            logger.error(
                "persist commit refused",
                extra={"error_code": "PERSIST_FAILED", "status": resp.status_code, "job_id": job.get("id"), "body": body},
            )
            _note(False, f"HTTP {resp.status_code}: {body}")
            return False
        _note(True)
        return True
    except Exception as exc:  # noqa: BLE001 - durability must never break a render
        logger.error(
            "persist commit failed",
            extra={"error_code": "PERSIST_FAILED", "job_id": job.get("id"), "error": str(exc)[:200]},
        )
        _note(False, f"{type(exc).__name__}: {exc}")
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
