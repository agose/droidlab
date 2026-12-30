"""Tiny in-process background-job tracker for long tasks (image downloads).

A job runs a shell command, streams its combined output into a rolling buffer,
and records the final exit code. The web UI polls /api/jobs to show progress.
"""
from __future__ import annotations

import subprocess
import threading
import time
import uuid

_JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()
_MAX_LOG = 6000  # keep the last N chars of output


def start_job(shell_cmd: str, label: str, env: dict | None = None) -> str:
    jid = uuid.uuid4().hex[:8]
    with _LOCK:
        _JOBS[jid] = {
            "id": jid, "label": label, "state": "running",
            "log": "", "code": None, "started": time.time(),
        }

    def run():
        try:
            proc = subprocess.Popen(
                ["/bin/bash", "-lc", shell_cmd],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                env=env,
            )
            for line in proc.stdout:  # type: ignore[union-attr]
                with _LOCK:
                    _JOBS[jid]["log"] = (_JOBS[jid]["log"] + line)[-_MAX_LOG:]
            proc.wait()
            with _LOCK:
                _JOBS[jid]["code"] = proc.returncode
                _JOBS[jid]["state"] = "done" if proc.returncode == 0 else "failed"
        except Exception as e:  # noqa: BLE001
            with _LOCK:
                _JOBS[jid]["state"] = "failed"
                _JOBS[jid]["log"] += f"\n[job error] {e}"

    threading.Thread(target=run, daemon=True).start()
    return jid


def start_fn_job(fn, label: str) -> str:
    """Run a Python callable as a background job. `fn` receives a `log(msg)`
    callback and returns a dict; its 'detail' and ok/fail set the final state."""
    jid = uuid.uuid4().hex[:8]
    with _LOCK:
        _JOBS[jid] = {
            "id": jid, "label": label, "state": "running",
            "log": "", "code": None, "started": time.time(),
        }

    def _log(msg):
        with _LOCK:
            _JOBS[jid]["log"] = (_JOBS[jid]["log"] + str(msg) + "\n")[-_MAX_LOG:]

    def run():
        try:
            res = fn(_log) or {}
            ok = bool(res.get("ok"))
            if res.get("detail"):
                _log(res["detail"])
            with _LOCK:
                _JOBS[jid]["code"] = 0 if ok else 1
                _JOBS[jid]["state"] = "done" if ok else "failed"
                _JOBS[jid]["result"] = res
        except Exception as e:  # noqa: BLE001
            with _LOCK:
                _JOBS[jid]["state"] = "failed"
                _JOBS[jid]["log"] += f"\n[job error] {e}"

    threading.Thread(target=run, daemon=True).start()
    return jid


def job_status(jid: str) -> dict | None:
    with _LOCK:
        j = _JOBS.get(jid)
        return dict(j) if j else None


def list_jobs() -> list[dict]:
    with _LOCK:
        return [dict(j) for j in sorted(_JOBS.values(), key=lambda x: x["started"], reverse=True)]
