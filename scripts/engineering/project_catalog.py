# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Refresh a Git snapshot on demand through the registered host, without sharing credentials."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from uuid import UUID, uuid4

import project_change as change


def read(path):
    change.require(path.resolve() == path)
    return json.loads(path.read_bytes())


def publish(path, value):
    """Keep requests, replies and review receipts atomic across container and host."""
    change.require(path.resolve() == path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as stream:
        temp = Path(stream.name)
        try:
            json.dump(value, stream)
            stream.flush()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def refresh(home, run, msg):
    """Obtain one fresh preview or pre-delegation snapshot. Never use an installation cache."""
    nonce = str(uuid4())
    query = dict(run=str(UUID(run["id"])), message=str(UUID(msg["id"])), nonce=nonce)
    request = home / f"catalog-{nonce}.request"
    response = request.with_suffix(".reply")
    publish(request, query)
    try:
        deadline = time.monotonic() + 85
        while time.monotonic() < deadline:
            if response.is_file():
                result = read(response)
                change.require(result["query"] == query)
                change.require(
                    result.get("catalog"),
                    "Invalid scope. Catalog refresh failed. Retry analysis before delegation.",
                )
                return result["catalog"]
            time.sleep(0.25)
        raise ValueError("Invalid scope. Catalog timed out. Retry analysis before delegation.")
    finally:
        request.unlink(missing_ok=True)
        response.unlink(missing_ok=True)


def serve(host, board, cfg, profile):
    """Answer only the bound coordinator's current, direct owner request."""
    from project_sources import catalog

    home = host.ROOT / "paperclip/agent-tools/vision-feature"
    for path in home.glob("catalog-*.request"):
        try:
            change.require(home.resolve() == home)
            nonce = str(UUID(path.stem.removeprefix("catalog-")))
            change.require(path.name == f"catalog-{nonce}.request")
            response = path.with_suffix(".reply")
            if response.exists():
                continue
            query = read(path)
            rid = str(UUID(query["run"]))
            mid = str(UUID(query["message"]))
            change.require(query == dict(run=rid, message=mid, nonce=nonce))
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            continue
        try:
            run = board.call("/api/heartbeat-runs/" + rid)
            change.require(run["id"] == rid and run["status"] == "running")
            chat = "/api/issues/" + cfg["chat"]
            project = board.call("/api/projects/" + cfg["project"])
            msg = change.source(cfg, board.call(chat), project, run, board.call(chat + "/comments"))
            change.require(msg["id"] == mid and board.user == cfg["owner"])
            change.actionable(msg["body"], profile["name"])
            draft = read(home.parent / "sdv-coordinator/evidence.json")["draft"]
            snapshot = catalog(profile, host, cfg, draft, project)
            host.audit("catalog", "Verified " + mid + " for " + rid)
        except (OSError, ValueError, LookupError, TypeError, subprocess.SubprocessError) as exc:
            host.audit("catalog", "Refresh refused " + rid + " " + type(exc).__name__)
            snapshot = None
        if path.exists():
            publish(response, dict(query=query, catalog=snapshot))
