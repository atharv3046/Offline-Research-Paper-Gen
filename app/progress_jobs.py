"""In-memory job progress store for polling-based pipeline UI."""

from __future__ import annotations

import time
import uuid
from threading import Lock
from typing import Any

_jobs: dict[str, dict[str, Any]] = {}
_lock = Lock()
_MAX_AGE_SEC = 3600


def _prune_old_jobs() -> None:
    now = time.time()
    stale = [
        jid
        for jid, job in _jobs.items()
        if now - job.get("created", now) > _MAX_AGE_SEC
    ]
    for jid in stale:
        _jobs.pop(jid, None)


def create_job() -> str:
    _prune_old_jobs()
    job_id = str(uuid.uuid4())
    with _lock:
        _jobs[job_id] = {
            "latest": None,
            "events": [],
            "done": False,
            "result": None,
            "error": None,
            "abort_requested": False,
            "cancelled": False,
            "created": time.time(),
        }
    return job_id


def record_progress(job_id: str, event: dict[str, Any]) -> None:
    payload = {"type": "progress", **event}
    with _lock:
        job = _jobs.get(job_id)
        if not job:
            return
        job["events"].append(payload)
        job["latest"] = payload


def complete_job(job_id: str, result: dict[str, Any] | None = None) -> None:
    with _lock:
        job = _jobs.get(job_id)
        if not job:
            return
        job["result"] = result
        job["done"] = True
        job["latest"] = {
            "type": "progress",
            "stage": "complete",
            "message": "Pipeline complete",
            "progress": 100,
        }


def request_abort(job_id: str) -> bool:
    with _lock:
        job = _jobs.get(job_id)
        if not job or job["done"]:
            return False
        job["abort_requested"] = True
        job["latest"] = {
            "type": "progress",
            "stage": "cancelled",
            "message": "Cancellation requested…",
            "progress": job.get("latest", {}).get("progress", 0)
            if isinstance(job.get("latest"), dict)
            else 0,
        }
        return True


def is_job_aborted(job_id: str) -> bool:
    with _lock:
        job = _jobs.get(job_id)
        return bool(job and job.get("abort_requested"))


def cancel_job(job_id: str, message: str = "Generation cancelled by user") -> None:
    with _lock:
        job = _jobs.get(job_id)
        if not job:
            return
        job["abort_requested"] = True
        job["cancelled"] = True
        job["done"] = True
        job["error"] = message
        job["latest"] = {
            "type": "progress",
            "stage": "cancelled",
            "message": message,
            "progress": 0,
        }


def fail_job(job_id: str, message: str) -> None:
    with _lock:
        job = _jobs.get(job_id)
        if not job:
            return
        job["error"] = message
        job["done"] = True
        job["latest"] = {
            "type": "progress",
            "stage": "error",
            "message": message,
            "progress": 0,
        }


def get_job(job_id: str) -> dict[str, Any] | None:
    with _lock:
        job = _jobs.get(job_id)
        if not job:
            return None
        return {
            "job_id": job_id,
            "latest": job.get("latest"),
            "done": job["done"],
            "result": job["result"],
            "error": job["error"],
            "cancelled": job.get("cancelled", False),
            "abort_requested": job.get("abort_requested", False),
            "event_count": len(job["events"]),
        }
