#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""M5 host for the coordinator's scoped Vision actions. No generic command API."""

import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import threading
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.request import Request
from uuid import UUID

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TOOLS = HERE / "release/scripts/engineering"
sys.path[:0] = [str(TOOLS), str(HERE)]
# The isolated host resolves these from its registered release and local tool tree.
import vision_delivery as vd  # noqa: E402
import vision_qa as qa  # noqa: E402
import coordinator_delivery as mcp  # noqa: E402
import vision_dispatch  # noqa: E402
import vision_decision_host  # noqa: E402

EVIDENCE = ROOT / "evidence/coordinator/SDV-DELIVERY-001"
REG = HERE / "registry"
KEY = "fresh-verification"


def now():
    return datetime.now(timezone.utc).isoformat()


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)


def audit(name, state):
    print(now(), name, state, flush=True)


def installed():
    pins = vd.read(REG / "files.json")
    for name, pin in pins.items():
        vd.require(vd.digest((ROOT / name).read_bytes()) == pin, "Local installation changed")


def ensure_specification_feed():
    """Reconcile the optional local reader after startup and on every healthy poll."""
    directory = ROOT / "workspaces/vision-specification-0.8.0/feed"
    monitor = directory / "monitor.py"
    try:
        if not monitor.is_file():
            return
        # A PID file survives a crash. Only a held lease identifies a live reader.
        with (directory / "projection.lock").open("a") as probe:
            try:
                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
        # Release the probe first. The reader arbitrates overlapping start requests.
        subprocess.run(
            [sys.executable, "-IB", str(monitor), "start"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=True,
            timeout=6,
        )
        audit("specification", "monitor started")
    except (OSError, subprocess.SubprocessError) as error:
        audit("specification", "retry on next healthy poll: " + type(error).__name__)


def optional(board, path):
    try:
        return board.call(path)
    except HTTPError as exc:
        if exc.code != 404:
            raise
        return None


def attach(board, task, name, data, folder):
    path = "/api/issues/" + task["id"] + "/attachments"
    def lookup():
        return [row for row in board.call(path) if row["originalFilename"] == name]
    if not lookup():
        vd.journal(folder, "upload-" + name, "started")
        boundary = "PaperclipEvidence-" + secrets.token_hex(16)
        raw = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
               'Content-Type: text/plain\r\n\r\n').encode() + data + f"\r\n--{boundary}--\r\n".encode()
        url = vd.SERVER + "/api/companies/" + task["companyId"] + "/issues/" + task["id"] + "/attachments"
        req = Request(url, data=raw, headers={"Origin": vd.SERVER,
                      "Content-Type": "multipart/form-data; boundary=" + boundary})
        with board.http.open(req, timeout=30) as reply:
            reply.read(65536)
    item = vd.only(lookup(), "Ambiguous uploaded evidence")
    url = item["contentPath"]
    vd.require(re.fullmatch("/api/attachments/" + vd.UUID + "/content", url) and
               board.call(url, raw=True) == data, "Uploaded evidence changed")
    return url


def validate(board, info, task, project):
    b = info["binding"]
    origin = "/api/issues/" + str(UUID(task["originIssueId"]))
    chat = board.call(origin)
    run = board.call("/api/heartbeat-runs/" + str(UUID(task["originRunId"])))
    vd.require(board.user == project["decisionOwnerUserId"] == chat["conversationUserId"] == b["owner"]
               and project["companyId"] == task["companyId"] == chat["companyId"] == b["company"]
               and chat["conversationAgentId"] == run["agentId"] == b["agent"]
               and run["id"] == task["originRunId"] and run["issueId"] == chat["id"]
               and run["status"] in ("running", "succeeded") and mcp.matches(b, chat, task)
               and task["workMode"] == "standard" and not task.get("parentId")
               and not task.get("executionPolicy") and not task.get("executionState"),
               "Task is not the enrolled conversation's handoff")
    msg = vd.only((c for c in board.call(origin + "/comments")
                   if c["id"] == run["contextSnapshot"]["commentId"]), "Owner request missing")
    expected = mcp.assignment(b, run, chat, project, msg)
    vd.require(all(task[k] == expected[k] for k in ("description", "title", "assigneeAgentId",
               "projectId", "projectWorkspaceId")), "Assignment changed")
    return mcp.parse(msg["body"])


def report(board, path, key, title, body, folder):
    docpath = path + "/documents/" + key
    doc = optional(board, docpath)
    if not doc:
        vd.journal(folder, "publish-document", "started")
        board.call(docpath, "PUT", dict(title=title, format="markdown", body=body,
                   baseRevisionId=None, changeSummary="Record this coordinator request only."))
        doc = board.call(docpath)
    vd.require(doc["body"].strip() == body.strip() and doc["key"] == key, "Report changed")
    pin = dict(document=doc["id"], revision=doc["latestRevisionId"],
               digest=vd.digest(body.strip().encode()))
    receipt = folder / "document.json"
    if not receipt.exists():
        write(receipt, pin)
    vd.require(vd.read(receipt) == pin, "Document revision changed")
    return doc


def transition(board, task, status, comment, folder):
    path = "/api/issues/" + task["id"]
    fresh = board.call(path)
    vd.require(all(fresh[k] == task[k] for k in ("projectId", "description", "assigneeAgentId",
               "title", "status", "originIssueId")), "Task state changed")
    body = {"status": status, "comment": "Vision delivery automation · " + comment}
    if status == "blocked":
        body["unblockDescriptor"] = {"owner": {"agentId": task["assigneeAgentId"]},
                                     "action": "Inspect the enrollment and recorded evidence before retrying."}
    vd.journal(folder, "to-" + status, "started")
    board.call(path, "PATCH", body)
    vd.require(board.call(path)["status"] == status, "Task status not confirmed")
    audit(task["identifier"], status)


def brief(info, req, text):
    draft = info["draft"]
    rq = vd.only((r for r in draft["requirements"] if r["id"] == req), "Unknown requirement")
    links = info["summary"]["links"]
    rules = "\n".join("- " + s for s in rq["contract"]["rules"])
    return (f"## {req} · {rq['title']}\n\n### Requested outcome\n\n> {text}\n\n"
            "### Scope to review\n\n"
            f"[{', '.join(rq['useCases'])}]({links['useCases']}) → [{req}]({links['requirements']}) → "
            f"[{', '.join(rq['design'])}]({links['design']}) → [{rq['testCase']}]({links['testCases']})\n\n"
            f"Current draft rules from the {info['summary']['observed'][:10]} snapshot\n\n{rules}\n\n"
            "### Next decision\n\nThe Vision Pilot Project Agent must reconcile this request with the current "
            "source and define positive, boundary and failure criteria before Requirements Analysis. "
            "This is an AI-DLC intake only. No baseline edit, stage approval, implementation, PR, "
            "hardware check or deployment has been authorized.")


def run_replay(board, folder, task):
    cfg = vd.enrollment(REG / "SDV-24-replay.json")
    cfg["output"] = str(folder.relative_to(ROOT / "evidence"))
    cfgfile = folder / "qa-replay.json"
    write(cfgfile, cfg)
    receipt = folder / "replay-result.json"
    if not receipt.exists():
        # Check the original owner decision and signed draft before reusing its inputs.
        original = vd.enrollment(REG / "SDV-24-final.json")
        vd.require(vd.Delivery(ROOT, original, board).observe() == "complete",
                   "Original acceptance unavailable")
        vd.require(qa.execute(ROOT, cfg, board, True, 0) == "replay_passed", "Replay incomplete")
        out = folder / ("replay-" + cfg["qaRun"]) / "qa"
        raw = vd.read(out / "vision-candidate-receipt.json")
        logs = [(out / n).read_text() for n in
                ("vision-source-macos-arm64.txt", "vision-protocol-linux-arm64.txt")]
        log = (f"Vision offline replay | {task['identifier']} | {task['id']}\n"
               f"Git commit {cfg['sha']}\nGit tree {cfg['tree']}\n\n"
               f"macOS ARM64 source checks\n{logs[0]}\nLinux ARM64 protocol checks\n{logs[1]}")
        (folder / "test-log.txt").write_text(log)
        write(receipt, dict(task=task["identifier"], taskId=task["id"], finishedAt=now(),
              workflow="Isolated offline replay", sourceDispatch=cfg["qaRun"],
              originalTask="SDV-24", result=raw, combinedLogSha256=vd.digest(log.encode())))
    data = vd.read(receipt)
    log = (folder / "test-log.txt").read_bytes()
    vd.require(data["taskId"] == task["id"] and data["combinedLogSha256"] == vd.digest(log)
               and data["result"]["candidate"] == cfg["sha"] and data["result"]["tree"] == cfg["tree"]
               and data["result"]["result"] == "passed", "Replay artifacts changed")
    return cfg, data, log, receipt.read_bytes()


def replay_review(board, task, folder):
    if task["status"] == "in_review" and (folder / "interaction.json").is_file():
        existing = board.call("/api/issues/" + task["id"] + "/interactions")
        if (len(existing) == 1 and existing[0]["status"] == "pending" and
                existing[0]["id"] == vd.read(folder / "interaction.json")["id"]):
            return
    cfg, data, log, receipt = run_replay(board, folder, task)
    stem = task["identifier"] + "-offline-"
    logurl = attach(board, task, stem + "log.txt", log, folder)
    recurl = attach(board, task, stem + "receipt.txt", receipt, folder)
    path = "/api/issues/" + task["id"]
    link = "/SDV/issues/" + task["identifier"] + "#document-" + KEY
    short = cfg["sha"][:7]
    outcome = f"{cfg['source']} macOS source checks and {cfg['linux']} overlapping Linux protocol checks passed."
    links = f"[Run log]({logurl}) · [Receipt]({recurl})"
    body = (f"## {task['identifier']} · Passed offline\n\n"
            "VP-UC-03 → VP-RQ-06 → Assessment recovery → VP-TC-06\n\n"
            "Assessment should reject duplicate and out-of-order input, preserve the last accepted "
            "reference and recover on fresh matched captures.\n\n"
            f"**{outcome}** The protocol checks repeat part of the source suite.\n\n"
            f"[Draft PR {cfg['pullRequest']}](https://github.com/{vd.REPO}/pull/{cfg['pullRequest']}) · "
            f"[{short}](https://github.com/{vd.REPO}/commit/{cfg['sha']}) · {links}\n\n"
            f"Executed from a clean clone at {data['finishedAt']} by the local replay worker. "
            "Network access was disabled for the test processes. The original "
            "[SDV-24 decision](/SDV/issues/SDV-24#document-offline-completion) identifies the "
            "source inputs only. This replay has its own output. No new engineering verdict, "
            "native AI-DLC stage, fault injection, merge, deployment or hardware run is implied.")
    doc = report(board, path, KEY, "Fresh offline verification", body, folder)
    target = dict(type="issue_document", issueId=task["id"], documentId=doc["id"], key=KEY,
                  revisionId=doc["latestRevisionId"])
    question = {"kind": "request_confirmation", "resolverPolicy": "human_only",
                "continuationPolicy": "none", "addresseeUserId": board.user,
                "idempotencyKey": "sdv-replay:" + task["id"] + ":" + doc["latestRevisionId"],
                "title": "Review this Vision Pilot replay", "summary": outcome,
                "payload": {"version": 1, "prompt": f"Accept this offline replay of {short} only?",
                            "acceptLabel": "Accept verification", "rejectLabel": "Request changes",
                            "rejectRequiresReason": True,
                            "detailsMarkdown": f"[New report]({link}) · {links}", "target": target}}
    questions = board.call(path + "/interactions")
    if not questions and task["status"] == "backlog":
        vd.journal(folder, "ask", "started")
        board.call(path + "/interactions", "POST", question)
        questions = board.call(path + "/interactions")
    q = vd.only(questions, "Expected one replay decision")
    vd.require(q["kind"] == question["kind"] and q["addresseeUserId"] == board.user
               and q["resolverPolicy"] == q["effectiveResolverPolicy"] == "human_only"
               and all(q["payload"]["target"].get(k) == v for k, v in target.items())
               and q["payload"]["prompt"] == question["payload"]["prompt"]
               and q["payload"]["acceptLabel"] == "Accept verification", "Decision target changed")
    question_path = folder / "interaction.json"
    if not question_path.exists():
        write(question_path, {"id": q["id"]})
    vd.require(vd.read(question_path)["id"] == q["id"], "Decision changed")
    if q["status"] == "pending":
        if task["status"] != "in_review":
            transition(board, task, "in_review",
                       f"[Report]({link}) · {links}\n\nReview the new result in Inbox.", folder)
        return
    vd.require(q["resolvedByUserId"] == board.user and not q.get("resolvedByAgentId")
               and q["resolvedAt"] and q["status"] in ("accepted", "rejected")
               and q["result"]["outcome"] == q["status"], "No valid owner resolution")
    if q["status"] == "accepted":
        vd.verify_git(vd.checked_dir(ROOT / "workspaces", cfg["checkout"]), cfg, cfg)
    vd.require(board.call(path + "/documents/" + KEY)["latestRevisionId"] == doc["latestRevisionId"],
               "Stale decision")
    write(folder / "resolution.json", {"outcome": q["status"], "decision": q["id"],
          "target": target, "resolvedAt": q["resolvedAt"], "candidate": cfg["sha"]})
    accepted = q["status"] == "accepted"
    transition(board, task, "done" if accepted else "blocked",
               f"Owner {q['status']} this replay. [Decision](/SDV/issues/{task['identifier']}"
               f"#interaction-{q['id']}) · [Report]({link}) · {links}", folder)


def process(board, info, task, project):
    mode, req, text = validate(board, info, task, project)
    folder = EVIDENCE / str(UUID(task["id"]))
    folder.mkdir(mode=0o700, exist_ok=True)
    if mode == "replay":
        replay_review(board, task, folder)
    else:
        path = "/api/issues/" + task["id"]
        doc = report(board, path, "change-brief", "AI-DLC change intake", brief(info, req, text), folder)
        vd.require(doc["latestRevisionId"] and not board.call(path + "/interactions"),
                   "Check existing decisions")
        transition(board, task, "done", f"Intake prepared for {req}. "
                   f"[Change brief](/SDV/issues/{task['identifier']}#document-change-brief). "
                   "Only preparation of the brief is complete. Changes require separate review.", folder)


def inspect_tasks(board, info):
    b = info["binding"]
    query = "/api/companies/" + b["company"] + "/issues?projectId=" + b["project"]
    candidates = [t for t in board.call(query) if t.get("originIssueId") and
                  t["status"] in ("backlog", "in_review") and
                  mcp.matches(b, {"id": t["originIssueId"]}, t)]
    for row in candidates:
        task = None
        try:
            task = board.call("/api/issues/" + str(UUID(row["id"])))
            project = board.call("/api/projects/" + b["project"])
            if task["status"] in ("backlog", "in_review"):
                process(board, info, task, project)
        except HTTPError:
            raise
        except (OSError, ValueError, LookupError, TypeError, vd.Hold, subprocess.SubprocessError) as err:
            reason = str(err) if isinstance(err, vd.Hold) else type(err).__name__
            audit(row["identifier"], "Hold: " + reason)
            folder = EVIDENCE / row["id"]
            if task and folder.exists() and not (folder / "to-blocked.json").exists():
                transition(board, task, "blocked", "Verification paused. " + reason +
                           ". Preserve the existing evidence and review this task.", folder)
    return len(candidates)


def enrolled(board):
    # Only the operator can place local enrollment files outside the container.
    for file in sorted((HERE / "enrollments").glob("*.json")):
        if not re.fullmatch(r"SDV-[1-9]\d*-(qa|final)\.json", file.name):
            continue
        endpoint = file.with_suffix(".state")
        if endpoint.exists() and vd.read(endpoint)["status"] in (
                "complete", "result_delivered", "request_revision", "hold"):
            continue
        try:
            cfg = vd.enrollment(file)
            if file.stem.endswith("-qa"):
                control = vd.checked_dir(ROOT / "paperclip/agent-tools", cfg["control"])
                if not (control / "request.json").exists():
                    continue
                state = qa.execute(ROOT, cfg, board, False, 0)
            else:
                vd.require(cfg["issue"] == file.stem[:-6], "Gate enrollment mismatch")
                delivery = vd.Delivery(ROOT, cfg, board)
                directory = delivery.evidence / "handoff" / delivery.gate["interaction"]
                directory.mkdir(mode=0o700, parents=True, exist_ok=True)
                with (directory / "worker.lock").open("a") as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    state = vd.reconcile(delivery.observe, delivery.mutate, directory, True)
        except HTTPError:
            raise
        except (OSError, ValueError, LookupError, TypeError, vd.Hold, subprocess.SubprocessError) as exc:
            audit(file.stem, type(exc).__name__)
            state = "hold"
        if not endpoint.exists() or vd.read(endpoint)["status"] != state:
            write(endpoint, {"status": state, "time": now()})


def main():
    os.umask(0o077)
    with (HERE / "log/worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        serve()


def serve():
    board = None
    halt = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: halt.set())
    while not halt.is_set():
        try:
            installed()
            if board is None:
                board = vd.Board(ROOT / "credentials/first-owner.json")
            info = vd.read(REG / "evidence.json")
            enrolled(board)
            count = inspect_tasks(board, info)
            count += vision_dispatch.tick(sys.modules[__name__], board)
            count += vision_decision_host.tick(sys.modules[__name__], board)
            status = "ready"
        except (OSError, ValueError, TypeError, LookupError, vd.Hold, subprocess.SubprocessError) as exc:
            if isinstance(exc, HTTPError) and exc.code in (401, 403):
                board = None
            status = type(exc).__name__ + (" " + str(exc.code) if isinstance(exc, HTTPError) else "")
            audit("worker", status)
            count = None
        write(HERE / "log/status.json", {"time": now(), "state": status, "pid": os.getpid(),
              "active": count, "release": "f004bd2"})
        if status == "ready" and not halt.is_set():
            ensure_specification_feed()
        halt.wait(10 if status == "ready" else 45)


if __name__ == "__main__":
    main()
