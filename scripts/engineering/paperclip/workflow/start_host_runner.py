#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Start the M5 side of the Paperclip workflow bridge."""

import fcntl
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


def main():
    os.umask(0o077)
    # The board's offline handoff has a separate lock and must also recover
    # when the existing protocol runner is already running.
    worker = ROOT / "deployment/vision-delivery/worker.py"
    if worker.is_file():
        subprocess.run([sys.executable, "-B", str(worker), "start"], check=True)
        # Keep the optional, read-only Paperclip view separate from delivery.
        monitor = ROOT / "workspaces/vision-specification-0.8.0/feed/monitor.py"
        if monitor.is_file():
            result = subprocess.run([sys.executable, "-IB", str(monitor), "start"])
            if result.returncode:
                print("Check the Vision specification monitor log.", file=sys.stderr)
    queue = ROOT / "workflow-queue"
    queue.mkdir(mode=0o700, exist_ok=True)
    evidence = ROOT / "evidence/workflow"
    evidence.mkdir(mode=0o700, exist_ok=True)
    with (queue / "host-runner.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("The M5 workflow runner is already running.")
            return
    with (evidence / "runner.log").open("ab") as log:
        process = subprocess.Popen(
            [sys.executable, "-u", str(Path(__file__).with_name("host_runner.py"))],
            cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True,
            env={**os.environ, "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"},
        )
    time.sleep(1)
    if process.poll() is not None:
        raise SystemExit("The M5 workflow runner stopped during startup. Check runner.log.")
    (ROOT / "aidlc-host/runner.pid").write_text(f"{process.pid}\n")
    print(f"M5 workflow runner started as process {process.pid}.")


if __name__ == "__main__":
    main()
