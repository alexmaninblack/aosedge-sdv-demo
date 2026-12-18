#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Start, check or stop just the Vision delivery worker on the M5."""

import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
LOG = ROOT / "log"


def running():
    with (LOG / "worker.lock").open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True


def main():
    os.umask(0o077)
    if len(sys.argv) != 2 or sys.argv[1] not in ("start", "status", "stop"):
        raise SystemExit("Use start, status or stop.")
    op = sys.argv[1]
    if running():
        st = json.loads((LOG / "status.json").read_bytes())
        if op != "stop":
            print(json.dumps(st))
            return
        pid = str(st["pid"])
        command = subprocess.check_output(["ps", "-o", "command=", "-p", pid], text=True)
        if not command.rstrip().endswith(" -I -B -u " + str(ROOT / "host.py")):
            raise SystemExit("Process identity changed. No signal sent.")
        os.kill(st["pid"], signal.SIGTERM)
        for _ in range(60):
            if not running():
                print("Vision delivery stopped.")
                return
            time.sleep(1)
        raise SystemExit("Waiting for the in-flight delivery to finish. Check status again.")
    if op != "start":
        print("Vision delivery stopped.")
        return
    keep = ("HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "CODEX_HOME", "AIDLC_BIN_DIR",
            "AIDLC_INSTALL_ROOT", "DOCKER_CONFIG", "GH_CONFIG_DIR")
    env = {k: os.environ[k] for k in keep if os.environ.get(k)}
    env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    with (LOG / "worker.log").open("ab") as output:
        p = subprocess.Popen([sys.executable, "-I", "-B", "-u", str(ROOT / "host.py")],
                             cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                             stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
    for _ in range(30):
        time.sleep(0.5)
        if p.poll() is not None:
            raise SystemExit("Worker stopped at startup. See log/worker.log.")
        status = LOG / "status.json"
        if status.is_file():
            st = json.loads(status.read_bytes())
            if st.get("pid") == p.pid:
                print(json.dumps(st))
                if st["state"] != "ready":
                    raise SystemExit(1)
                return
    raise SystemExit("Host startup pending. Inspect status again.")


if __name__ == "__main__":
    main()
