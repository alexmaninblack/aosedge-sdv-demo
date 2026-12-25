# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: Apache-2.0
"""Run a single read-only projection while the local coordinator is active."""

from datetime import datetime, timezone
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
    target = HERE / "status.json"
    if target.exists() and json.loads(target.read_bytes()).get("result") == state:
        return
    temp = HERE / "status.json.new"
    temp.write_text(
        json.dumps({"changedAt": datetime.now(timezone.utc).isoformat(), "result": state}, indent=2)
        + "\n"
    )
    temp.replace(target)


if __name__ == "__main__" and ready():
    os.umask(0o077)
    try:
        subprocess.run(
            ["/opt/homebrew/bin/node", SYNC, CHANGES, HERE / "index.json", DIST],
            cwd=HERE,
            check=True,
            timeout=70,
            stdin=subprocess.DEVNULL,
            capture_output=True,
        )
        record(
            {
                "status": "ready",
                "sha256": hashlib.sha256((DIST / "delivery.json").read_bytes()).hexdigest(),
            }
        )
    except (OSError, subprocess.SubprocessError) as error:
        record({"status": "rejected", "error": type(error).__name__})
        raise SystemExit(1)
