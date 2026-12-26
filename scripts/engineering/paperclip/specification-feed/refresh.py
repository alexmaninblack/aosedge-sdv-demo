# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: Apache-2.0
"""Run a single read-only projection while the local coordinator is active."""

from datetime import datetime, timezone
import fcntl
from pathlib import Path
import hashlib
import json
import os
import subprocess

HERE = Path(__file__).resolve().parent
ENGINEERING = HERE.parents[2]
DIST = ENGINEERING / "paperclip/specification/plugins/vision-specification-0.8.0/dist"
HEARTBEAT = ENGINEERING / "deployment/vision-delivery/log/status.json"
CHANGES = ENGINEERING / "evidence/coordinator/changes"
SYNC = HERE / "source/tools/paperclip-specification/sync-deliveries.mjs"


def ready():
    try:
        heartbeat = json.loads(HEARTBEAT.read_bytes())
        age = datetime.now(timezone.utc) - datetime.fromisoformat(heartbeat["time"])
        return (
            0 <= age.total_seconds() < 90
            and heartbeat["state"] == "ready"
            and (DIST / "snapshot.json").is_file()
            and CHANGES.is_dir()
        )
    except (OSError, KeyError, ValueError, TypeError):
        return False


def record(state):
    """Report each check separately from the last change to its result."""
    target = HERE / "status.json"
    try:
        previous = json.loads(target.read_bytes())
        if not isinstance(previous, dict):
            previous = {}
    except (FileNotFoundError, ValueError):
        previous = {}
    now = datetime.now(timezone.utc).isoformat()
    unchanged = previous.get("result") == state
    success = now if state["status"] == "ready" else previous.get("lastSuccessAt")
    current = {
        "changedAt": previous.get("changedAt", now) if unchanged else now,
        "checkedAt": now,
        "lastSuccessAt": success,
        "result": state,
    }
    temp = HERE / "status.json.new"
    temp.write_text(json.dumps(current, indent=2) + "\n")
    temp.replace(target)


def project(lock):
    """Validate the saved archive and replace the feed only after a successful scan."""
    if not ready():
        record({"status": "waiting"})
        return
    try:
        subprocess.run(
            ["/opt/homebrew/bin/node", SYNC, CHANGES, HERE / "index.json", DIST],
            cwd=HERE,
            check=True,
            timeout=70,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            pass_fds=(lock.fileno(),),
        )
        record(
            {
                "status": "ready",
                "sha256": hashlib.sha256((DIST / "delivery.json").read_bytes()).hexdigest(),
            }
        )
    except (OSError, subprocess.SubprocessError) as error:
        record({"status": "rejected", "error": type(error).__name__})
        raise SystemExit(1) from error


def main():
    os.umask(0o077)
    # Keep the writer lease in Node too. A monitor or wrapper can exit mid-scan.
    with (HERE / "writer.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        project(lock)


if __name__ == "__main__":
    main()
