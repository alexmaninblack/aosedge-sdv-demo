# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: Apache-2.0
"""Start a single local feed, scoped to the lifetime of the delivery host."""

import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
HEARTBEAT = HERE.parents[2] / "deployment/vision-delivery/log/status.json"
LOCK = HERE / "projection.lock"
SCRIPT = HERE / "refresh.py"


def owner():
    """A replacement delivery process must supervise its own generation."""
    try:
        info = json.loads(HEARTBEAT.read_bytes())
        pid = int(info["pid"])
        if pid < 2 or not 0 <= time.time() - HEARTBEAT.stat().st_mtime <= 180:
            return None
        os.kill(pid, 0)
        return pid
    except (OSError, KeyError, ValueError, TypeError):
        return None


def main():
    os.umask(0o077)
    host = owner()
    if host is None:
        raise SystemExit("Local delivery host is not active.")
    if sys.argv[1:] == ["start"]:
        env = dict(
            PATH="/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            HOME=str(Path.home()),
            GIT_NO_LAZY_FETCH="1",
            GIT_OPTIONAL_LOCKS="0",
            GIT_TERMINAL_PROMPT="0",
        )
        with (HERE / "projection.log").open("ab") as log:
            worker = subprocess.Popen(
                [sys.executable, "-IB", str(Path(__file__).resolve()), "monitor"],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                cwd="/",
                env=env,
                start_new_session=True,
            )
        for _ in range(40):
            if worker.poll() is not None:
                raise SystemExit(worker.returncode)
            if LOCK.exists() and LOCK.read_text().strip() == str(worker.pid):
                print("Vision specification monitoring active.")
                return
            time.sleep(0.1)
        raise SystemExit("Check the local specification monitor log.")
    if sys.argv[1:] != ["monitor"]:
        raise SystemExit("Expected start or monitor.")
    with LOCK.open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        lock.seek(0)
        lock.truncate()
        lock.write(str(os.getpid()) + "\n")
        lock.flush()
        while owner() == host:
            try:
                subprocess.run([sys.executable, "-IB", SCRIPT], check=True, timeout=80)
            except (OSError, subprocess.SubprocessError) as error:
                print("Projection failed, retrying:", type(error).__name__, file=sys.stderr)
            for _ in range(15):
                time.sleep(1)
                if owner() != host:
                    return


if __name__ == "__main__":
    main()
