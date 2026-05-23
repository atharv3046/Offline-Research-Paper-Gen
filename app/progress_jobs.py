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
            "event_count": len(job["events"]),
        }
