#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Recover a verified question stop. Do not retry an uncertain native or publication action."""

import fcntl
import json
import os
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
from uuid import UUID, uuid5

if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here / "release/scripts/engineering"), str(here)]

import project_change as change
import project_finish as finish
import project_questions as questions
import project_transfer as transfer
import vision_recheck as monitor
import vision_workflow as workflow
from vision_execution import check, read

ISSUES = "/api/issues/"
INTERRUPTED = "Inspect interrupted native transfer before resuming"


def pause_message(hold):
    """Describe only observed events. Never infer a decision from a stopped driver."""
    if hold.get("outcome") == "expired":
        return (
            "Requirements Analysis reached its final time limit. The worker stopped the native "
            "process. Delivery is paused pending technical inspection. No sign-off is requested."
        )
    return (
        "Delivery paused during the native handoff. The original request is preserved. "
        "The worker must verify the process and its output before continuing. "
        "No sign-off is requested."
    )


def original_native(folder):
    message = str(UUID(read(folder / "request.json")["message"]))
    base = folder / "native-history" / message
    check(base.resolve() == base)
    return base


def interrupted_state(folder):
    """Limit unattended reconciliation to a supervised first analysis."""
    base = original_native(folder)
    if (
        not (base / "process.json").is_file()
        or (folder / "native-intake/recovery").exists()
        or any(
            (base / name).exists()
            for name in ("before.json", "parked.json", "reservation.json", "review-stop.json")
        )
    ):
        return {}
    if (base / "native-exit.json").exists():
        outcome = read(base / "native-exit.json")
        if outcome["outcome"] != "completed" or outcome["code"] != 0:
            return dict(outcome=outcome["outcome"])
    elif (base / "native-wait.json").exists():
        outcome = read(base / "native-wait.json")
    else:
        # A driver can disappear before its first deadline. Only a new
        # process receipt tied to this exact driver may be observed.
        outcome = read(base / "process.json")
        if outcome.get("driver") != read(folder / "native-intake/process.json")["pid"]:
            return {}
    check(outcome["pid"] == read(base / "process.json")["pid"])
    check(type(outcome["pid"]) is int and outcome["pid"] > 1)
    return dict(observe=outcome["pid"])


def completed_turn(base):
    """A late response needs both a closed transcript and a matching final message."""
    events = base / "native.jsonl"
    answer = base / "native.md"
    for path in (events, answer):
        check(path.resolve() == path and path.is_file() and path.stat().st_size > 0)
    check(answer.stat().st_size <= 130000)
    with events.open("rb") as stream:
        stream.seek(max(0, events.stat().st_size - 1024 * 1024))
        lines = stream.read().splitlines()
    check(len(lines) >= 2)
    last, end = [json.loads(line) for line in lines[-2:]]
    check(isinstance(last, dict) and isinstance(end, dict))
    check(end.get("type") == "turn.completed" and last.get("type") == "item.completed")
    item = last["item"]
    check(isinstance(item, dict) and item.get("type") == "agent_message")
    check(item["text"] == answer.read_text())


def reconcile(host, board, cfg, task, folder, hold):
    """Adopt one verified late question. Never restart native analysis or answer a gate."""
    if hold.get("reason") != INTERRUPTED or "observe" not in hold:
        return False
    directory = folder / "native-intake"
    attempted = directory / "reconcile.json"
    if (
        attempted.exists()
        or (directory / "recovery").exists()
        or (folder / "delegated.json").exists()
    ):
        return False
    with (directory / "start.json").open() as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check(read(folder / "hold.json") == hold and not attempted.exists())
        check(interrupted_state(folder) == dict(observe=hold["observe"]))
        try:
            stopped(hold["observe"])
        except ValueError:
            # A PID on disk is never sufficient authority to send a signal.
            return False
        stopped(read(directory / "process.json")["pid"])
        check(change.intake.automated(read(folder / "request.json")))
        current = board.call(ISSUES + folder.name)
        check(
            current["status"] in ("backlog", "blocked") and not current.get("activeRecoveryAction")
        )
        if current["status"] == "blocked":
            descriptor = current.get("unblockDescriptor") or {}
            check(isinstance(descriptor, dict))
            check(
                descriptor.get("owner") == "board"
                and descriptor.get("action") == pause_message(hold)
            )
            check((folder / ("handoff-stop-" + change.fingerprint(hold)[:16] + ".json")).is_file())
        host.vd.journal(directory, "reconcile", "started")
        # recover revalidates the live intent, unanswered audit, owner, lead,
        # source pins and binding under the same lock as operator recovery.
        recover(host, board, cfg, current, folder, True)
        host.audit(task["identifier"], "Resumed the original verified native question")
        return True


def notice(host, board, cfg, task, folder, event, details):
    """Send an attributable, idempotent automation event only to the owner's coordinator."""
    path = ISSUES + cfg["chat"]
    check(task["originIssueId"] == cfg["chat"] and task["createdByAgentId"] == cfg["agent"])
    check(task["companyId"] == cfg["company"] and task["projectId"] == cfg["project"])
    check(task["id"] == folder.name and task["assigneeAgentId"] == cfg["lead"])
    chat = board.call(path)
    check(
        chat["companyId"] == cfg["company"]
        and chat["conversationUserId"] == cfg["owner"] == board.user
    )
    check(chat["conversationAgentId"] == chat["assigneeAgentId"] == cfg["agent"])
    ticket = str(uuid5(UUID(task["id"]), "technical-routing-" + event))
    dest = folder / ("chat-" + ticket + ".json")
    label = task["identifier"]
    request = folder / "request.json"
    language = (
        read(request)["brief"].get("replyLanguage", "English") if request.is_file() else "English"
    )
    check(language in ("English", "Russian"))
    body = (
        f"Vision delivery automation · [{label}](/SDV/issues/{label})\n\n"
        + details
        + f"\n\nCoordinator, acknowledge this status in {language} in this chat. Keep the task link. "
        "Status only. Do not start work, answer a gate or request a routine approval."
    )
    previous = body.replace("this status in Russian", "this status in English")
    if dest.exists():
        check(read(dest)["body"] in {change.fingerprint(body), change.fingerprint(previous)})
        return True
    comments = board.call(path + "/comments")
    found = [m for m in comments if m.get("clientRequestId") == ticket]
    if not found:
        if chat.get("executionRunId") or chat.get("conversationState") != "waiting":
            return False
        msg = board.call(path + "/comments", "POST", dict(body=body, clientRequestId=ticket))
    else:
        (msg,) = found
    check(
        msg["authorUserId"] == board.user
        and msg["body"] in (body, previous)
        and not msg.get("deletedAt")
        and msg["issueId"] == cfg["chat"]
    )
    finish.save(
        host, dest, dict(comment=msg["id"], ticket=ticket, body=change.fingerprint(msg["body"]))
    )
    return True


def pending(host, board, cfg, task, folder):
    """Retain the original notice until the chat is free. Never consume a decision."""
    for file in sorted(folder.glob("route-notice-*.json")):
        event = read(file)
        if not (folder / ("sent-" + file.name)).exists():
            if event["id"].startswith("hold-"):
                flag = folder / "hold.json"
                if (
                    not flag.is_file()
                    or event["id"] != "hold-" + change.fingerprint(read(flag))[:16]
                ):
                    # The chat was busy and this particular hold has cleared.
                    # Preserve the event without claiming it was sent.
                    continue
            if notice(host, board, cfg, task, folder, event["id"], event["details"]):
                finish.save(host, folder / ("sent-" + file.name), event)
            else:
                return


def queue(host, folder, event, text):
    finish.save(host, folder / ("route-notice-" + event + ".json"), dict(id=event, details=text))


def publish_pause(host, board, cfg, task, folder, hold):
    """Reconcile the projection after an interruption between local and Board writes."""
    event = "hold-" + change.fingerprint(hold)[:16]
    queue(host, folder, event, pause_message(hold))
    if (
        hold.get("nativePause")
        and task["status"] in ("backlog", "in_review")
        and not ("observe" in hold and (folder / "native-intake/recovery/verified.json").exists())
    ):
        block_handoff(host, board, cfg, task, folder)


def review_stop_record(folder, reason):
    """Only a driver that recorded its own terminal verdict can request an escalation."""
    if reason != INTERRUPTED:
        return None
    base = original_native(folder)
    message = base.name
    path = base / "review-stop.json"
    if (base / "post-lead-stop.json").exists():
        path = base / "post-lead-stop.json"
    if not path.is_file() or path.resolve() != path:
        return None
    record = read(path)
    check(record["message"] == message and record["kind"] in ("technical", "owner"))
    check(record["stage"] in ("Requirements", "Design", "Coordinator review"))
    check(record["finding"].strip() and record["reason"].strip())
    return record


def report_stop(host, board, cfg, task, folder, hold):
    """Deliver one evidence document and, for an owner conflict only, one Inbox question."""
    import project_exception
    import project_workflow as wf

    record = hold["review"]
    check(record == review_stop_record(folder, hold["reason"]))
    check(task["id"] == folder.name and cfg["owner"] == board.user)
    check(task["originIssueId"] == cfg["chat"] and task["createdByAgentId"] == cfg["agent"])
    check(task["projectId"] == cfg["project"] and task["companyId"] == cfg["company"])
    check(not (folder / "delegated.json").exists())
    event = "review-stop-" + change.fingerprint(hold)[:16]
    home = folder / event
    home.mkdir(mode=0o700, exist_ok=True)
    check(home.resolve() == home)
    owner = record["kind"] == "owner"
    title = record["stage"] + (" · Owner decision" if owner else " · Technical review paused")
    next_step = (
        "Keep the accepted scope and defer the conflicting part, or describe the proposed "
        "change for a new impact review. I recommend retaining the accepted scope until "
        "the conflict has been resolved."
        if owner
        else "The technical reviewers could not close this finding. The engineering lead should "
        "compare the returned clauses with the pinned sources before resuming. "
        "No owner decision is requested."
    )
    body = (
        "## "
        + title
        + "\n\n"
        + record["reason"]
        + ".\n\n"
        + next_step
        + "\n\n## Review evidence\n\n"
        + "\n".join("    " + line for line in record["finding"].splitlines())
        + "\n\nThe original intake stays parked. No approval, sign-off or publication is granted."
    )
    link = finish.document(host, board, task, home, event, title, body)
    if owner:
        pin = read(home / event / "document.json")
        target = dict(
            type="issue_document",
            issueId=task["id"],
            key=event,
            documentId=pin["document"],
            revisionId=pin["revision"],
        )
        state = dict(
            question=event,
            title=title,
            packet=dict(
                kind="question",
                questionText="How should the team resolve this conflict?\n\n"
                + record["finding"][:1700]
                + "\n\n"
                + next_step,
            ),
            choices=[
                dict(
                    id="defer",
                    label="Keep scope and defer the conflict",
                    description="Keep the current contract and preserve the finding.",
                ),
                dict(
                    id="review",
                    label="Request impact analysis",
                    description="Assess alternatives before any change of scope.",
                ),
            ],
        )
        saved = dict(
            kind="workflow",
            stage=workflow.STAGE,
            action="question",
            question=event,
            target=target,
            document=pin,
            packet=wf.fingerprint(state["packet"]),
            card=wf.decision(task, state, target, cfg["owner"], link),
        )
        project_exception.publish(host, board, cfg, task, home, saved)
    answered = (home / "owner.json").is_file()
    status = (
        "The owner recorded a direction. The team must review it before resuming."
        if answered
        else "A decision about scope or authority is in Inbox."
        if owner
        else next_step
    )
    queue(
        host,
        folder,
        event + ("-answered" if answered else ""),
        f"[{title}]({link}). {record['reason']}. {status}",
    )
    if not owner or answered:
        finish.save(host, home / "delivered.json", dict(link=link, owner=owner))


def block_handoff(host, board, cfg, task, folder):
    """Keep a terminal driver hold distinct from an assignment to the project agent."""
    path = ISSUES + folder.name
    latest = board.call(path)
    check(task["id"] == folder.name and board.user == cfg["owner"])
    check(latest["projectId"] == cfg["project"] and latest["companyId"] == cfg["company"])
    check(latest["assigneeAgentId"] == cfg["lead"] and latest["originIssueId"] == cfg["chat"])
    check(
        latest["createdByAgentId"] == cfg["agent"] and latest["description"] == task["description"]
    )
    check((folder / "hold.json").is_file() and not (folder / "delegated.json").exists())
    if latest["status"] != task["status"] or any(
        latest.get(k)
        for k in ("activeRecoveryAction", "checkoutRunId", "executionRunId", "blockedBy")
    ):
        return
    if latest["status"] == "in_review":
        check((folder / "native-intake/recovery/verified.json").is_file())
        workflow.monitored_parent(host, board, latest, folder)
    elif latest["status"] != "backlog":
        return
    check(not board.call(path + "/interactions"))
    # A comment or an agent-owned unblock descriptor starts a new agent run.
    # There is no agent operation that can safely replay an uncertain driver.
    hold = read(folder / "hold.json")
    action = pause_message(hold)
    event = "handoff-stop-" + change.fingerprint(hold)[:16]
    if (folder / (event + ".json")).exists():
        return
    host.vd.journal(folder, event, "started")
    board.call(
        path, "PATCH", dict(status="blocked", unblockDescriptor=dict(owner="board", action=action))
    )
    check(board.call(path)["status"] == "blocked", "Delivery hold not reflected on the task")
    host.audit(task["identifier"], "blocked")


def stopped(pid):
    check(type(pid) is int and pid > 1)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return
    raise ValueError("An earlier process may still be running")


def eligibility(task, cfg, action):
    check(task["assigneeAgentId"] == cfg["lead"] and not task.get("blockedBy"))
    check(
        not any(
            task.get(k)
            for k in ("executionRunId", "checkoutRunId", "executionPolicy", "executionState")
        )
    )
    if task["status"] in ("blocked", "backlog") and not action:
        return
    check(task["status"] == "in_progress" and action and action["status"] == "active")
    check(action["kind"] == action["cause"] == "deliberate_wait_without_target")
    check(
        action["ownerAgentId"] == action["returnOwnerAgentId"] == cfg["lead"]
        and action["sourceIssueId"] == task["id"]
        and not action.get("recoveryIssueId")
    )
    check(action["evidence"]["latestRunStatus"] == "succeeded")


def review_stop(run, task, selected, park):
    """Verify complete returned designs. Never replay a partial or accepted revision."""
    root = run.native
    transfer.handoff.parked(run.scope, park)
    check("clarification" in park and not any(root.glob("assessment-*")))
    check(
        not any((root / k).exists() for k in ("binding.json", "transfer.json", "reservation.json"))
    )
    check({d.name for d in (root / "documents").iterdir()} == {"requirements-analysis"})
    if (root / "refinement-0").is_dir():
        check(not (run.folder / "native-intake/recovery").exists())
        return transfer.attest_source_return(run, task, selected, park)[0]
    check(not any(root.glob("refinement-*")))
    selected = transfer.proposal(run.pins, run.request["text"], run.request, legacy=True)
    cycles = 2 if (run.folder / "native-intake/recovery/verified.json").exists() else 1
    check(len(list((root / "roles").iterdir())) == cycles * 2 * len(transfer.roles.ROLES))
    decision = questions.decide(run, task, selected, park, park["clarification"], verify=True)
    evidence = transfer.design_inputs(
        run, task, selected, decision["requirement"], decision, legacy=True
    )
    reviews, proof = transfer.roles.design(run, evidence, verify=True)
    check(
        not {r["session"] for r in proof.values()}.intersection(
            r["session"] for r in decision["proof"]
        )
    )
    return transfer.returned_design(reviews, proof, decision)


def clarification_stop(run, task, selected, park):
    """Reconstruct the initial and revised technical reviews without launching a role."""
    base = run.native
    transfer.handoff.parked(run.scope, park)
    check("clarification" in park and not (run.folder / "native-intake/recovery").exists())
    check(not any(base.glob("assessment-*")) and not any(base.glob("refinement-*")))
    for key in (
        "roles",
        "documents",
        "binding.json",
        "transfer.json",
        "reservation.json",
        "released.json",
    ):
        check(
            not (base / key).exists(),
            "Delivery already progressed beyond clarification",
        )
    check(read(base / "before.json")["review"] == park["clarification"])
    check(transfer.references(run, selected))
    return questions.decide(run, task, selected, park, park["clarification"], inspect_return=True)


def verify(host, board, cfg, task, folder):
    """Verify the original authority, lead pass, source and audit before any recovery write."""
    uid = folder.name
    check(task["id"] == uid and folder.resolve() == folder and task["projectId"] == cfg["project"])
    hold = read(folder / "hold.json")
    check(
        hold["reason"] == INTERRUPTED
        and read(folder / "progress.json")["state"] in ("native_transfer", "native_hold")
    )
    check(
        not any(
            (folder / f).exists()
            for f in ("delegated.json", "checkpoint.json", "intent.json", "unsigned", "signed")
        )
    )
    check(not board.call(ISSUES + uid + "/interactions"))
    directory = folder / "native-intake"
    request = read(folder / "request.json")
    check(directory.resolve() == directory and read(directory / "incoming.json") == request)
    check(change.intake.transfer(request))
    original = read(directory / "process.json")
    check(original["message"] == request["message"])
    stopped(original["pid"])
    base = folder / "native-history" / str(UUID(request["message"]))
    check(base.resolve() == base)
    stopped(read(base / "process.json")["pid"])
    if "observe" in hold:
        check(interrupted_state(folder) == dict(observe=hold["observe"]))
        completed_turn(base)
    if (base / "native-exit.json").exists():
        exit_record = read(base / "native-exit.json")
        check(exit_record["pid"] == read(base / "process.json")["pid"])
        check(exit_record["outcome"] == "completed" and exit_record["code"] == 0)
    check((base / "native.md").read_text().strip())
    route = read(host.HERE / "decision-route.json")
    scope = workflow.current(Path(route["scope"]).parents[4])
    intent = read(base / "intent.json")
    check(intent["intent"] == scope.name and intent["task"] == task["identifier"])
    paused = (base / "before.json").exists()
    proof = read(base / "parked.json") if paused else questions.capture(scope)
    project = board.call("/api/projects/" + cfg["project"])
    draft = read(host.ROOT / "paperclip/agent-tools/sdv-coordinator/evidence.json")["draft"]
    observed = task
    action = task.get("activeRecoveryAction")
    if task["status"] == "in_review" and (directory / "recovery/verified.json").exists():
        observed = workflow.monitored_parent(host, board, task, folder)
    else:
        eligibility(task, cfg, action)
        if action:
            run = workflow.dispatch.heartbeat(board, action["evidence"]["latestRunId"])
            check(
                run["issueId"] == uid
                and run["agentId"] == cfg["lead"]
                and run["status"] == "succeeded"
            )
    check(workflow.verified(board, cfg, draft, project, observed, observing=True) == request)
    pins, files = workflow.sources(host, cfg, draft, project, request["related"]["component"])
    check(pins == read(folder / "pins.json") and intent["source"] == pins["main"])
    check(workflow.brief(task, draft, request, pins, files) == read(folder / "briefing.json"))
    lead = read(folder / "lead.json")
    check(lead["decision"] == "pass" and lead["agent"] == cfg["lead"] and lead["role"] == "lead")
    child = board.call(ISSUES + lead["task"])
    check(
        child["status"] == "done"
        and child["parentId"] == uid
        and child["assigneeAgentId"] == cfg["lead"]
    )
    selection = transfer.proposal(pins, request["text"], request)
    extra = {}
    if paused:
        check(change.intake.automated(request))
        run = SimpleNamespace(
            native=base,
            folder=folder,
            ws=Path(route["scope"]).parents[4],
            scope=scope,
            host=host,
            save=None,
            request=request,
            files=files,
            pins=pins,
            lead=lead,
        )
        if "clarification" not in proof:
            import project_escalation

            check(task["status"] == "backlog" and not action)
            check(not (directory / "recovery").exists())
            extra["engineeringBrief"] = project_escalation.packet(run, task, selection, proof, hold)
        elif (base / "clarification/conflict.json").exists() and not (
            base / "clarification/decision.json"
        ).exists():
            check(not board.call(ISSUES + uid + "/documents"))
            extra["clarificationReturn"] = clarification_stop(run, task, selection, proof)
        else:
            extra["designReturn"] = review_stop(run, task, selection, proof)
    if "designReturn" in extra or "engineeringBrief" in extra:
        document = board.call(ISSUES + uid + "/documents/requirements-analysis")
        check(
            read(base / "documents/requirements-analysis/document.json")
            == dict(
                document=document["id"],
                revision=document["latestRevisionId"],
                digest=transfer.digest(document["body"].strip().encode()),
            ),
            "Published requirements changed during the hold",
        )
        prior = directory / "recovery"
        if (prior / "verified.json").exists():
            launched = read(prior / "process.json")
            check(launched["message"] == request["message"])
            stopped(launched["pid"])
            pin = read(prior / "verified.json")
            check(pin["designReturn"] == extra["designReturn"])
            check(
                pin["request"] == change.fingerprint(request)
                and pin["stop"] == change.fingerprint(proof)
            )
            check(read(prior / "previous-hold.json") == pin["previous"])
            check(task["status"] == "in_review" and not action)
            decision = read(base / "clarification/decision.json")
            old = transfer.proposal(pins, request["text"], request, legacy=True)
            evidence = transfer.with_source(
                transfer.design_inputs(
                    run, task, old, decision["requirement"], decision, legacy=True
                ),
                request["message"],
                request["text"],
                True,
            )
            evidence["earlier"].append(pin["designReturn"])
            reviews, receipts = transfer.roles.design(run, evidence, verify=True)
            extra["refinement"] = change.fingerprint(receipts)
            check(len(reviews) == 2)
    return dict(
        parent=uid,
        request=change.fingerprint(request),
        previous=hold,
        message=request["message"],
        lead=change.fingerprint(lead),
        intent=intent,
        selection=selection,
        stop=change.fingerprint(proof),
        question=(
            read(base / "before.json")["question"]
            if "engineeringBrief" in extra
            else proof["clarification"]["question"]
            if paused
            else proof["question"]
        ),
        **extra,
    )


def obsolete(board, cfg, task):
    """Match only a pending repair for a cancelled action superseded by this monitor."""
    uid, run_id = task["id"], task.get("executionRunId")
    if (
        not run_id
        or task["status"] != "in_review"
        or task.get("checkoutRunId")
        or task.get("activeRecoveryAction")
        or task.get("blockedBy")
        or task.get("assigneeAgentId") != cfg["lead"]
        or task["companyId"] != cfg["company"]
        or task["projectId"] != cfg["project"]
        or ((task.get("executionState") or {}).get("monitor") or {}).get("status") != "scheduled"
    ):
        return None
    endpoint = "/api/heartbeat-runs/"
    retry = board.call(endpoint + str(UUID(run_id)))
    ctx = retry.get("contextSnapshot") or {}
    kind = "issue_disposition_repair"
    source = ctx.get("dispositionRepairSourceRunId")
    action = ctx.get("recoveryActionId")

    def matches(run, expected):
        return (
            run.get("id") == expected
            and run.get("issueId") == uid
            and run.get("companyId") == cfg["company"]
            and run.get("agentId") == cfg["lead"]
        )

    if not (
        matches(retry, run_id)
        and retry.get("status") == "scheduled_retry"
        and retry.get("invocationSource") == "automation"
        and retry.get("triggerDetail") == "system"
        and retry.get("scheduledRetryReason") == ctx.get("retryReason") == kind
        and not retry.get("startedAt")
        and not retry.get("finishedAt")
        and ctx.get("issueId") == uid
        and source
        and action
        and ctx.get("retryOfRunId") == source
    ):
        return None
    original = board.call(endpoint + str(UUID(source)))
    snapshot = original.get("contextSnapshot") or {}
    if not (
        matches(original, source)
        and original.get("status") == "succeeded"
        and snapshot.get("recoveryActionId") == action
        and snapshot.get("wakeReason") == kind
    ):
        return None
    for event in board.call(ISSUES + uid + "/activity"):
        data = event.get("details") or {}
        if (
            event["action"] == "issue.recovery_action_resolved"
            and event.get("entityType") == "issue"
            and event.get("entityId") == uid
            and event.get("companyId") == cfg["company"]
            and data.get("outcome") == "cancelled"
            and data.get("recoveryActionId") == action
            and "scheduled monitor" in (data.get("resolutionNote") or "")
            and event["createdAt"] > retry["createdAt"]
        ):
            return dict(
                parent=uid, run=run_id, source=source, action=action, resolved=event["createdAt"]
            )
    return None


def cancellation_receipt(board, cfg, task, folder):
    """Prove that the only block came from retiring our own unstarted repair."""
    uid = folder.name
    check(
        task["id"] == uid
        and task["companyId"] == cfg["company"]
        and task["projectId"] == cfg["project"]
    )
    check(board.user == cfg["owner"] and task["assigneeAgentId"] == cfg["lead"])
    check(
        task["status"] == "blocked"
        and not any(
            task.get(k)
            for k in (
                "blockedBy",
                "activeRecoveryAction",
                "checkoutRunId",
                "executionRunId",
                "assigneeUserId",
            )
        )
    )
    path = ISSUES + uid
    check(not board.call(path + "/interactions"))
    check(not (folder / "delegated.json").exists())
    policy = task["executionPolicy"]
    scheduled = monitor.offline_monitor(folder)
    live = policy["monitor"]
    state = task["executionState"]
    check(scheduled["externalRef"] == uid and live["externalRef"] in ("[redacted]", uid))
    check(
        not policy.get("stages")
        and all(live.get(k) == v for k, v in scheduled.items() if k != "externalRef")
    )
    check(
        state["status"] == "idle"
        and state["monitor"]["status"] == "scheduled"
        and state["monitor"]["nextCheckAt"] == scheduled["nextCheckAt"]
        and not state["monitor"].get("attemptCount")
    )
    history = board.call(path + "/recovery-actions")
    check(not history.get("active"))
    (action,) = history["actions"]
    data = action["evidence"]
    rid = str(UUID(data["runId"]))
    check(
        action["kind"] == "active_run_watchdog"
        and action["status"] == "resolved"
        and action["cause"] == "legacy_execution_requires_reconciliation"
        and action["sourceIssueId"] == uid
        and action["outcome"] == "blocked"
        and action["returnOwnerAgentId"] == cfg["lead"]
        and data["originalFailureCode"] == "cancelled"
    )
    check(
        data["legacyCancellationBlock"]
        == dict(runId=rid, statusVersion=task["statusVersion"], previousStatus="in_review")
    )
    auto = data["automaticRecovery"]
    check(
        auto["runId"] == rid
        and auto["policy"] == "preserve_without_replay_v1"
        and auto["replay"] == "blocked"
    )
    ticket = "retire-legacy-" + rid
    proof = read(folder / (ticket + "-proof.json"))
    check(
        proof["parent"] == uid
        and proof["run"] == rid
        and read(folder / (ticket + "-result.json")) == dict(**proof, status="cancelled")
    )
    runpath = "/api/heartbeat-runs/" + rid
    run = board.call(runpath)
    check(
        run["id"] == rid
        and run["issueId"] == uid
        and run["agentId"] == cfg["lead"]
        and run["companyId"] == cfg["company"]
    )
    check(
        run["status"] == "cancelled"
        and run["runtimeMode"] == "legacy"
        and run["finishedAt"]
        and not any(
            run.get(k)
            for k in (
                "startedAt",
                "processPid",
                "processGroupId",
                "processStartedAt",
                "sessionIdAfter",
                "usageJson",
                "nativeSessionId",
            )
        )
    )
    check(run["resultJson"]["cancelledByUserId"] == board.user)
    events = board.call(runpath + "/events")
    check(
        run["nextEventSeq"] == 3
        and [(e["seq"], e["eventType"]) for e in events] == [(1, "lifecycle"), (2, "lifecycle")]
        and events[0]["message"] == "run cancelled"
    )
    event = board.call(path + "/activity")[0]
    check(
        event["action"] == "issue.execution_recovery_settled"
        and event["actorType"] == "system"
        and event["entityId"] == uid
        and event["runId"] == rid
        and event["details"]["recoveryActionId"] == action["id"]
    )
    return dict(
        parent=uid,
        run=rid,
        action=str(UUID(action["id"])),
        version=task["statusVersion"],
        monitor=scheduled,
    )


def restore_monitor(host, board, cfg, task, folder):
    """Restore only the prior review path. Do not retry the cancelled provider."""
    proof = cancellation_receipt(board, cfg, task, folder)
    ticket = "restore-monitor-" + proof["action"]
    path = ISSUES + folder.name
    finish.save(host, folder / (ticket + "-proof.json"), proof)
    check(cancellation_receipt(board, cfg, board.call(path), folder) == proof)
    host.vd.journal(folder, ticket, "started")
    board.call(
        path, "PATCH", dict(status="in_review", executionPolicy=dict(monitor=proof["monitor"]))
    )
    restored = board.call(path)
    check(restored["status"] == "in_review" and not restored.get("activeRecoveryAction"))
    workflow.monitored_parent(host, board, restored, folder)
    finish.save(
        host,
        folder / (ticket + "-result.json"),
        dict(run=proof["run"], status="in_review", replay=False),
    )
    host.audit(
        task["identifier"],
        "Original review monitor restored without replaying the cancelled repair",
    )


def idle(host, board, cfg, task, folder):
    """Wait for actual work. Reconcile only the cancelled repair of a monitored parent."""
    action = task.get("activeRecoveryAction") or {}
    if (
        action.get("kind") == "active_run_watchdog"
        and action.get("cause") == "legacy_execution_requires_reconciliation"
        and action.get("sourceIssueId") == task["id"] == folder.name
        and task["status"] in ("in_review", "blocked")
    ):
        # The Board publishes the watchdog before its final cancellation receipt.
        # Let the bounded caller poll. Only a settled block can authorize restoration.
        rid = str(UUID(action["evidence"]["runId"]))
        path = folder / ("retire-legacy-" + rid + "-result.json")
        if path.is_file() and path.resolve() == path:
            receipt = read(path)
            check(receipt["parent"] == task["id"] and receipt["run"] == rid)
            check(receipt["status"] == "cancelled")
            return None
    if task["status"] == "blocked" and any(folder.glob("retire-legacy-*-result.json")):
        restore_monitor(host, board, cfg, task, folder)
        return None
    if not task.get("executionRunId") and not task.get("checkoutRunId"):
        check(not task.get("activeRecoveryAction"))
        return task
    if task["id"] != folder.name or not (folder / "native-intake/recovery/verified.json").is_file():
        return None
    proof = obsolete(board, cfg, task)
    if not proof:
        return None
    workflow.monitored_parent(host, board, task, folder)
    check(
        board.user == cfg["owner"]
        and read(folder / "native-intake/recovery/verified.json")["parent"] == folder.name
    )
    path = "/api/heartbeat-runs/" + proof["run"]
    mode = board.call(path).get("runtimeMode")
    check(mode in ("legacy", "native"), "Unknown retry runtime")
    ticket = "retire-" + mode + "-" + proof["run"]
    if (folder / (ticket + ".json")).exists():
        return None
    fresh = board.call(ISSUES + folder.name)
    if obsolete(board, cfg, fresh) != proof:
        return None
    workflow.monitored_parent(host, board, fresh, folder)
    check(not board.call(ISSUES + folder.name + "/interactions"))
    final = board.call(path)
    if (
        final.get("runtimeMode") != mode
        or final["status"] != "scheduled_retry"
        or final.get("startedAt")
    ):
        return None
    finish.save(host, folder / (ticket + "-proof.json"), proof)
    host.vd.journal(folder, ticket, "started")
    # Correlated Stop is native-only. Legacy runs use the Board's ordinary Stop.
    body = (
        dict(cancellationRequestId=str(uuid5(UUID(proof["run"]), ticket)))
        if mode == "native"
        else {}
    )
    board.call(path + "/cancel", "POST", body)
    check(board.call(path)["status"] == "cancelled")
    finish.save(host, folder / (ticket + "-result.json"), dict(**proof, status="cancelled"))
    host.audit(task["identifier"], "Retired scheduled repair for a superseded recovery action")
    return None


def reserved(host, board, cfg, task, folder, directory, native, apply):
    """Resume a sealed handoff under the same reservation, never from native intake."""
    request = read(folder / "request.json")
    msg = request["message"]
    check(directory.resolve() == directory and native.resolve() == native)
    check(read(directory / "incoming.json") == request and change.intake.transfer(request))
    check(task["id"] == folder.name and task["assigneeAgentId"] == cfg["lead"])
    check(task["companyId"] == cfg["company"] and task["projectId"] == cfg["project"])
    if task["status"] == "blocked":
        proof = cancellation_receipt(board, cfg, task, folder)
        output = directory / ("continuation-" + proof["action"])
    else:
        check(task["status"] == "in_review" and not task.get("activeRecoveryAction"))
        workflow.monitored_parent(host, board, task, folder)
        output = directory / "continuation"
    check(not board.call(ISSUES + folder.name + "/interactions"))
    check(not (folder / "checkpoint.json").exists() and not (native / "released.json").exists())
    for attempt in (
        directory,
        directory / "recovery",
        directory / "refinement",
        *directory.glob("continuation*"),
    ):
        check(attempt.resolve() == attempt)
        if (attempt / "start.json").exists():
            last = read(attempt / "process.json")
            check(last["message"] == msg)
            stopped(last["pid"])
    receipt = read(native / "reservation.json")
    record = read(native / "transfer.json")
    bound = read(native / "binding.json")
    check(receipt["parent"] == task["id"] and receipt["message"] == msg == bound["source"])
    check(record["registration"] == change.fingerprint(bound))
    check(bound["inputs"] == change.fingerprint(read(folder / "pins.json")))
    check(
        not (
            transfer.delegated.location(host, bound["scope"]["clientRequestId"]) / "dco.json"
        ).exists()
    )
    scope = workflow.current(Path(read(host.HERE / "decision-route.json")["scope"]).parents[4])
    check(receipt["intent"] == scope.name)
    transfer.handoff.parked(scope, record["park"])
    check(not (output / "start.json").exists(), "Inspect the continuation before another attempt")
    if not apply:
        return "Verified reserved handoff for " + task["identifier"]
    check(output.resolve() == output)
    output.mkdir(mode=0o700, exist_ok=True)
    finish.save(
        host,
        output / "verified.json",
        dict(parent=folder.name, message=msg, registration=record["registration"]),
    )
    launch(host, directory, output, msg)
    return "Resuming " + task["identifier"] + " at the verified offline handoff"


def recover(host, board, cfg, task, folder, apply):
    """Operator-authorized recovery has one journal and a separate process receipt."""
    directory = folder / "native-intake"
    recovery = directory / "recovery"
    check(recovery.resolve() == recovery)
    if (recovery / "process.json").is_file() and not (folder / "hold.json").exists():
        check(read(recovery / "verified.json")["parent"] == task["id"])
        return "Already handed off"
    native = folder / "native-history" / str(UUID(read(folder / "request.json")["message"]))
    flag = folder / "hold.json"
    if (
        flag.exists()
        and (native / "reservation.json").is_file()
        and flag.samefile(native / "reservation.json")
    ):
        return reserved(host, board, cfg, task, folder, directory, native, apply)
    pin = verify(host, board, cfg, task, folder)
    if "engineeringBrief" in pin:
        import project_escalation

        brief = pin.pop("engineeringBrief")
        if not apply and not (folder / "engineering-lead/decision.json").exists():
            return "Verified " + task["identifier"] + " saved design return for Engineering Lead"
        pin["engineeringDecision"] = project_escalation.verify_decision(
            host, board, cfg, task, folder, brief
        )
    if "refinement" in pin:
        recovery = directory / "refinement"
        check(recovery.resolve() == recovery and not recovery.exists())
    if not apply:
        return "Verified " + task["identifier"] + " saved question " + pin["question"]
    recovery.mkdir(mode=0o700, exist_ok=True)
    finish.save(host, recovery / "verified.json", pin)
    check(
        not (recovery / "start.json").exists(),
        "Inspect the original recovery. Do not duplicate it.",
    )
    if task["status"] != "in_review":
        monitor.schedule(host, board, task, folder, delegated=True, restoring=True)
    task = board.call(ISSUES + task["id"])
    check(task["status"] == "in_review" and not task.get("activeRecoveryAction"))
    workflow.monitored_parent(host, board, task, folder)
    check(read(folder / "hold.json") == pin["previous"])
    finish.save(host, recovery / "previous-hold.json", pin["previous"])
    launch(host, directory, recovery, pin["message"])
    check(read(folder / "hold.json") == pin["previous"])
    host.write(folder / "progress.json", dict(state="native_transfer", when=host.now()))
    (folder / "hold.json").unlink()
    return "Resuming " + task["identifier"] + " from its original question"


def launch(host, directory, recovery, message):
    host.vd.journal(recovery, "start", "started")
    with (recovery / "driver.log").open("xb") as log:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-IB",
                "-u",
                str(host.HERE / "project_handoff.py"),
                host.HERE,
                directory,
            ],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    # An automatic recovery is a direct child of the long-lived polling
    # worker. Keep the handle so a failed recovery can be reaped and held.
    transfer.handoff.PROCESSES[directory.parent.name] = proc
    finish.save(host, recovery / "process.json", dict(pid=proc.pid, message=message))


def main(uid, apply):
    import host

    os.umask(0o077)
    host.installed()
    check(Path(__file__).resolve().parent == host.HERE)
    cfg = read(host.HERE / "execution.json")
    board = host.vd.Board(host.ROOT / "credentials/first-owner.json")
    home = host.ROOT / "evidence/coordinator/changes" / str(UUID(uid))
    with (home / "native-intake/start.json").open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        task = board.call(ISSUES + home.name)
        print(recover(host, board, cfg, task, home, apply))


if __name__ == "__main__":
    check(len(sys.argv) == 3 and sys.argv[2] in ("check", "resume"))
    main(sys.argv[1], sys.argv[2] == "resume")
