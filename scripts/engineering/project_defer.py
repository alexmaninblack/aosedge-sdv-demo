# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Project an explicit NFR2 deferral into the original workflow, issue and conversation."""

import json
import os
from pathlib import Path
import re
import subprocess
from uuid import UUID, uuid5

import project_documents as docs
import project_exception as exception
import project_finish as finish
import project_performance as performance
import project_stages as stages
import project_workflow as wf
import vision_dispatch as dispatch
from vision_execution import check, digest, read

ISSUES = "/api/issues/"
LABEL = "Deferred"


def applies(folder):
    """Claim the parent even after it moves to backlog. Never parse a free-text answer."""
    root = exception.folder_for(folder)
    if (root / "defer").exists():
        return True
    if not (root / "owner.json").is_file():
        return False
    label = exception.OPTIONS[0][1]
    return read(root / "owner.json").get("label") in (label, label + " (recommended)")


def accepted(board, cfg, task, folder):
    """Revalidate the pinned human answer, proposal and original performance evidence."""
    root = exception.folder_for(folder)
    saved = read(root / "checkpoint.json")
    owner = read(root / "owner.json")
    check(owner == wf.resolve(board, dict(cfg, parent=task["id"]), saved))
    rows = board.call(ISSUES + task["id"] + "/interactions")
    (answer,) = [row for row in rows if row["id"] == saved["interaction"]]
    exception.validate(answer, saved["card"], task["id"], cfg)
    check(
        saved["action"] == owner["kind"] == "question"
        and saved["stage"] == owner["stage"] == wf.BUILD
        and answer["status"] == "answered"
        and answer["kind"] == "ask_user_questions"
        and answer["result"]["answers"]
        == [dict(questionId="reply-" + saved["question"], optionIds=["defer"])],
        "Only the owner's explicit Defer option can park a change",
    )
    facts = exception.basis(folder)
    check(facts, "No final performance disposition")
    request = read(root.parent.parent / "request.json")
    decision = read(root / "agent-decision.json")
    check(decision["agent"] == cfg["agent"])
    state, _, _ = exception.proposal(task, request["proof"], facts, decision)
    check(
        state["question"] == saved["question"]
        and wf.fingerprint(state["packet"]) == saved["packet"]
    )
    check(state["choices"][0]["id"] == "defer" and state["choices"][0]["label"] == owner["label"])
    report = facts.get("audit", {}).get("report") or facts["report"]
    docs.verify(board, task, report)
    return owner, request, report


def command(host, scope, owner, home, *, relay):
    """Relay only the recorded selection. Use the interaction UUID as the relay session."""
    base = host.ROOT / "aidlc-host"
    workspace = scope.parents[4]
    session = str(UUID(owner["interaction"]))
    env = dict(
        HOME=str(Path.home()),
        PATH=str(base / "bin") + ":" + os.environ["PATH"],
        AIDLC_INSTALL_ROOT=str(base / "install"),
        AIDLC_BIN_DIR=str(base / "bin"),
        CODEX_THREAD_ID=session,
        TMPDIR=str(home),
    )
    if relay:
        argv = ["adapter", "codex", "record-human-turn"]
        data = json.dumps(
            dict(
                hook_event_name="UserPromptSubmit",
                session_id=session,
                cwd=str(workspace),
                prompt=owner["label"],
            )
        )
    else:
        argv = ["orchestrate", "park", "--person-asked"]
        data = ""
    result = subprocess.run(
        [str(base / "bin/aidlc"), "engine", *argv],
        input=data,
        text=True,
        env=env,
        cwd=workspace,
        capture_output=True,
        timeout=60,
        check=True,
    )
    if not relay:
        directive = json.loads(result.stdout)
        check(
            directive["kind"] == "parked" and directive["stage"] == wf.BUILD,
            "AI-DLC did not confirm the pause",
        )


def native(scope, pin, owner):
    """Admit only the original timeline, the relayed answer and one matching pause."""
    lines = (scope / "aidlc-state.md").read_text().splitlines()
    check("- **Current Stage**: build-and-test" in lines and "- **Status**: Running" in lines)
    check(digest((scope / ".aidlc-engine/active-directive.json").read_bytes()) == pin["directive"])
    rows = stages.events(scope)
    n = pin["count"]
    check(
        wf.fingerprint(rows[:n]) == pin["events"] and len(rows) <= n + 2, "Native history diverged"
    )
    tail = rows[n:]
    parked = any(line.startswith("- **Parked**:") for line in lines)
    if tail:
        turn = tail[0]
        check(turn["Event"] == "HUMAN_TURN" and turn["Session"] == owner["interaction"])
        mid = turn["Message Id"]
        check(re.fullmatch(r"[a-f0-9]{8}", mid))
        message = read(scope.parents[3] / ".aidlc-sessions/messages" / (mid + ".json"))
        check(message["session"] == owner["interaction"] and message["text"] == owner["label"])
    if len(tail) == 2:
        event = tail[1]
        check(
            parked
            and "- **Parked At Stage**: build-and-test" in lines
            and "- **Parked By**: person" in lines
            and event["Event"] == "WORKFLOW_PARKED"
            and event["Stage"] == wf.BUILD
            and event["Person Reply"] == owner["label"]
            and event["Message Id"] == mid,
            "Pause is not tied to this Inbox answer",
        )
    else:
        check(not parked and digest((scope / "aidlc-state.md").read_bytes()) == pin["state"])
    return tail


def park(host, scope, home, pin, owner):
    """Recover a missing receipt from the audit. Never replay an uncertain command."""
    for expected, operation in enumerate(("relay", "park")):
        tail = native(scope, pin, owner)
        if len(tail) == expected:
            host.vd.journal(home, operation, "started")
            command(host, scope, owner, home, relay=not expected)
    tail = native(scope, pin, owner)
    check(len(tail) == 2, "No matching native pause")
    return finish.save(host, home / "parked.json", tail[1])


def prepare(host, board, cfg, task, folder, scope, owner, request, home):
    """Pin the signed non-pass and idle change before the first write to AI-DLC."""
    import vision_workflow as delivery

    project = board.call("/api/projects/" + cfg["project"])
    check(
        board.user == cfg["owner"] == project["decisionOwnerUserId"]
        and project["leadAgentId"] == task["assigneeAgentId"] == cfg["lead"]
        and task["companyId"] == cfg["company"] == project["companyId"]
        and task["projectId"] == project["id"] == cfg["project"]
        and task["id"] == folder.name
        and task["originIssueId"] == cfg["chat"]
        and task["createdByAgentId"] == cfg["agent"]
        and task["status"] in ("in_review", "backlog")
        and not any(
            task.get(k)
            for k in ("executionRunId", "checkoutRunId", "archivedAt", "completedAt", "cancelledAt")
        )
        and not board.call(ISSUES + task["id"] + "/recovery-actions").get("active")
    )
    intent = read(folder / "intent.json")
    check(scope.name == intent["intent"] and intent["task"] == task["identifier"])
    check(scope.parents[4].parent == host.ROOT / "workspaces" and scope.resolve() == scope)
    saved = read(folder / "checkpoint.json")
    binding = wf.fingerprint(
        dict(
            owner=owner,
            request=request,
            intent=intent,
            checkpoint=saved,
            description=task["description"],
            title=task["title"],
            chat=cfg["chat"],
            agent=cfg["agent"],
        )
    )
    receipt = home / "request.json"
    if receipt.exists():
        pin = read(receipt)
        check(pin["binding"] == binding)
        return pin
    draft = read(host.ROOT / "paperclip/agent-tools/sdv-coordinator/evidence.json")["draft"]
    check(
        delivery.verified(board, cfg, draft, project, task, observing=True)
        == read(folder / "request.json")
    )
    performance.guard(board, cfg, task, folder, saved, request["local"] is not None)
    proof = performance.evidence(host, board, cfg, task, folder, scope, saved, full=False)
    check(proof == request["proof"] and proof["result"]["status"] in ("inconclusive", "regression"))
    current = scope / ".aidlc-engine/active-directive.json"
    directive = read(current)
    check(directive["kind"] == "run-stage" and directive["stage"] == wf.BUILD)
    events = stages.events(scope)
    pin = dict(
        binding=binding,
        events=wf.fingerprint(events),
        count=len(events),
        labels=sorted(task["labelIds"]),
        directive=digest(current.read_bytes()),
        state=digest((scope / "aidlc-state.md").read_bytes()),
    )
    check(not native(scope, pin, owner))
    return finish.save(host, receipt, pin)


def backlog(host, board, cfg, task, home, pin):
    """Preserve project, assignment and existing labels. No close, archive or wake."""
    path = "/api/companies/" + cfg["company"] + "/labels"

    def matches():
        return [v for v in board.call(path) if v["name"].casefold() == LABEL.casefold()]

    if not matches():
        host.vd.journal(home, "create-label", "started")
        board.call(path, "POST", dict(name=LABEL, color="#946200"))
    (label,) = matches()
    check(label["name"] == LABEL and label["companyId"] == cfg["company"])
    ids = sorted(set(pin["labels"]) | {label["id"]})
    path = ISSUES + task["id"]

    def locked():
        row = board.call(path)
        check(
            all(
                row[k] == task[k]
                for k in (
                    "id",
                    "companyId",
                    "originIssueId",
                    "title",
                    "description",
                    "assigneeAgentId",
                    "projectId",
                )
            )
        )
        check(
            not any(
                row.get(k)
                for k in (
                    "executionRunId",
                    "checkoutRunId",
                    "archivedAt",
                    "completedAt",
                    "cancelledAt",
                )
            )
        )
        return row

    fresh = locked()
    if fresh["status"] == "in_review":
        check(sorted(fresh["labelIds"]) == pin["labels"] and not (home / "backlog.json").exists())
        host.vd.journal(home, "move", "started")
        board.call(path, "PATCH", dict(status="backlog", labelIds=ids))
        fresh = locked()
    check(
        fresh["status"] == "backlog" and sorted(fresh["labelIds"]) == ids,
        "Deferred label or backlog missing",
    )
    finish.save(
        host, home / "backlog.json", dict(issue=task["id"], label=label["id"], status="backlog")
    )


def publish(host, board, task, owner, proof, report, home):
    link = docs.document_link(task, owner["target"]["key"])
    finding = {
        "inconclusive": "The comparison could neither rule out nor confirm a slowdown.",
        "regression": "The comparison confirmed a regression.",
    }[proof["result"]["status"]]
    body = (
        "## Deferred · Assessment recovery notice\n\n"
        "The owner chose to defer the notice. Current Assessment behavior stays in place. "
        "NFR2 remains unchanged and open. " + finding + "\n\n"
        f"[Owner decision and alternatives]({link}) · [Verification evidence]({report})\n\n"
        "## What was saved\n\n"
        f"The local candidate `{proof['signed']}` was compared with `{proof['baseline']}`. "
        "AI-DLC is paused at Build and Test. No waiver, publication or deployment was authorized.\n\n"
        "## When to revisit\n\n"
        "Keep this task in Backlog with the Deferred label until the owner requests reconsideration. "
        "Record a supported remedy or a separately approved change of scope before resuming. "
        "Recheck the applicable requirements and obtain QA and independent review for a new candidate."
    )
    key = "deferred-" + owner["interaction"][:12]
    return finish.document(
        host, board, task, home, key, "Deferred · Assessment recovery notice", body
    )


def notify(host, board, cfg, task, owner, home, link, report):
    """Use a native, idempotent automation message in the original private chat."""
    path = ISSUES + cfg["chat"]
    chat = board.call(path)
    check(
        chat["conversationAgentId"] == cfg["agent"]
        and chat["companyId"] == cfg["company"]
        and chat["conversationUserId"] == board.user == cfg["owner"]
    )
    ticket = str(uuid5(UUID(owner["interaction"]), cfg["chat"] + "-deferred"))
    issue = task["identifier"]
    body = (
        f"Vision delivery automation · [{issue}]({docs.issue_link(issue)}) · Deferred\n\n"
        "The owner deferred the Assessment recovery notice. AI-DLC is paused at Build and Test. "
        "NFR2 remains open and unchanged. Current behavior is preserved. "
        f"[Decision]({link}) · [Evidence]({report})\n\n"
        "Coordinator, return a short English status update here. Include the issue ID, Deferred, "
        "NFR2, the pause at Build and Test and both Markdown links above. "
        "Status only. Do not start work or ask for approval."
    )
    target = home / "notice.json"
    if not target.exists():
        if chat.get("executionRunId") or chat.get("conversationState") != "waiting":
            return None
        msg = board.call(path + "/comments", "POST", dict(body=body, clientRequestId=ticket))
        check(
            msg["authorUserId"] == board.user
            and msg["body"] == body
            and msg["issueId"] == cfg["chat"]
        )
        finish.save(host, target, dict(id=msg["id"], ticket=ticket))
    notice = read(target)
    comments = board.call(path + "/comments")
    (ack,) = [m for m in comments if m.get("clientRequestId") == ticket]
    check(ack["id"] == notice["id"] and ack["body"] == body and not ack.get("deletedAt"))
    found = []
    for msg in comments:
        if (
            msg.get("authorAgentId") != cfg["agent"]
            or msg.get("deletedAt")
            or not msg.get("createdByRunId")
            or msg["createdAt"] < ack["createdAt"]
        ):
            continue
        run = dispatch.heartbeat(board, msg["createdByRunId"])
        ctx = run["contextSnapshot"]
        if notice["id"] not in (
            ctx.get("commentId"),
            ctx.get("wakeCommentId"),
            *ctx.get("wakeCommentIds", []),
        ):
            continue
        check(
            run["agentId"] == cfg["agent"]
            and run["companyId"] == cfg["company"]
            and run["id"] == msg["createdByRunId"]
            and ctx["issueId"] == msg["issueId"] == cfg["chat"]
        )
        if run["status"] in ("queued", "running"):
            return None
        text = msg["body"]
        check(
            run["status"] == "succeeded"
            and all(
                s.lower() in text.lower()
                for s in (issue, "deferred", "NFR2", "Build and Test", "paus")
            )
            and {link, report} <= set(re.findall(r"\]\(([^)]+)\)", text)),
            "Incomplete deferred response from coordinator",
        )
        found.append(
            dict(
                run=run["id"],
                comment=msg["id"],
                chat=cfg["chat"],
                notice=ack["id"],
                link=link,
                report=report,
            )
        )
    if not found:
        return None
    (result,) = found
    return finish.save(host, home / "returned.json", result)


def advance(host, board, cfg, route, task, folder):
    """Finish only the deferral. No approval, new intent, test or delivery entry point."""
    import vision_workflow as delivery

    owner, request, report = accepted(board, cfg, task, folder)
    home = exception.folder_for(folder) / "defer"
    home.mkdir(mode=0o700, exist_ok=True)
    check(home.resolve() == home)
    scope = delivery.current(Path(route["scope"]).parents[4])
    pin = prepare(host, board, cfg, task, folder, scope, owner, request, home)
    park(host, scope, home, pin, owner)
    link = publish(host, board, task, owner, request["proof"], report, home)
    backlog(host, board, cfg, task, home, pin)
    result = notify(host, board, cfg, task, owner, home, link, report)
    return "deferred" if result else "deferred_await_coordinator"


def released(host, board, cfg, scope, rows):
    """Allow a new intent only after a fully reconciled, still parked project handoff."""
    if (
        "- **Parked At Stage**: build-and-test"
        not in (scope / "aidlc-state.md").read_text().splitlines()
    ):
        return False
    matches = []
    for row in rows:
        if row.get("originIssueId") != cfg["chat"] or row.get("createdByAgentId") != cfg["agent"]:
            continue
        folder = host.ROOT / "evidence/coordinator/changes" / str(UUID(row["id"]))
        if (folder / "intent.json").is_file() and read(folder / "intent.json")[
            "intent"
        ] == scope.name:
            matches.append(folder)
    if len(matches) != 1:
        return False
    folder = matches[0]
    home = exception.folder_for(folder) / "defer"
    if (folder / "hold.json").exists() or not (home / "returned.json").is_file():
        return False
    task = board.call(ISSUES + folder.name)
    if (
        task["status"] != "backlog"
        or task.get("executionRunId")
        or task.get("checkoutRunId")
        or read(folder / "progress.json")["state"] != "deferred"
    ):
        return False
    moved = read(home / "backlog.json")
    if moved["issue"] != task["id"] or not any(
        label["id"] == moved["label"] and label["name"] == LABEL for label in task["labels"]
    ):
        return False
    owner, request, report = accepted(board, cfg, task, folder)
    check((home / "request.json").is_file())
    pin = prepare(host, board, cfg, task, folder, scope, owner, request, home)
    events = native(scope, pin, owner)
    check(len(events) == 2 and events[1] == read(home / "parked.json"))
    receipt = read(home / "returned.json")
    notice = read(home / "notice.json")
    check(
        receipt["chat"] == cfg["chat"]
        and receipt["notice"] == notice["id"]
        and receipt["report"] == report
    )
    reply = board.call(ISSUES + cfg["chat"] + "/comments/" + str(UUID(receipt["comment"])))
    check(
        reply["authorAgentId"] == cfg["agent"]
        and reply["createdByRunId"] == receipt["run"]
        and not reply.get("deletedAt")
        and receipt["link"] in reply["body"]
        and report in reply["body"]
    )
    return True
