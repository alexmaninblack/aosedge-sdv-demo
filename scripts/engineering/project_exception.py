# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Request an owner direction after a bounded NFR2 investigation on a signed candidate."""

from uuid import UUID

import project_finish as finish
import project_workflow as wf
import vision_decision_host as assessor
from vision_execution import check, read

OPTIONS = (
    (
        "defer",
        "Defer the recovery notice",
        "Keep NFR2 unchanged. Set the change aside and keep the current behavior.",
    ),
    (
        "design",
        "Explore a broader Assessment design",
        "Keep NFR2 unchanged. Ask for a distinct design proposal and impact analysis before considering any new implementation.",
    ),
    (
        "criteria",
        "Review the performance requirement",
        "Request a separate proposal for measurable limits with rationale, risks and a verification plan. NFR2 stays in force unless a revision is approved.",
    ),
)


def folder_for(folder):
    root = folder / "signed/performance-review/resolution/exception"
    check(root.resolve() == root)
    return root


def basis(folder):
    """Distinguish exhausted remedies from a first non-pass or a pending technical action."""
    root = folder_for(folder).parent
    end = root / "complete.json"
    if not end.is_file():
        return None
    outcome = read(end)
    final = outcome["disposition"]
    facts = dict(coordinator=final, experiment=outcome["result"], report=outcome["report"])
    if final["route"] == "escalate":
        return facts
    if final["route"] != "return_to_project":
        return None
    work = root / "handoff"
    if not (work / "received.json").is_file():
        return None
    team = read(work / "received.json")
    check(team["source"] == wf.fingerprint(outcome))
    lead = team["findings"]["lead"]
    facts.update(project=lead, projectReport=team["report"])
    if (
        lead["decision"] == "escalate"
        and team["findings"].get("reviewer", {}).get("decision") == "escalate"
    ):
        return dict(facts, reviewer=team["findings"]["reviewer"])
    if lead["decision"] != "investigate" or outcome["result"]["supportsProposal"]:
        return None
    if not (work / "reconciled.json").is_file():
        return None
    audit = read(work / "reconciled.json")
    check(audit["source"] == wf.fingerprint(team))
    if audit["result"] not in ("inconclusive", "regression"):
        return None
    return dict(facts, audit=audit)


def advice(host, board, cfg, task, folder, proof, facts):
    """The coordinator authors the choices. Its signed-in run cannot answer for the owner."""
    root = folder_for(folder)
    root.mkdir(exist_ok=True, mode=0o700)
    check(task["id"] == proof["task"] == folder.name and task["status"] == "in_review")
    check(task["createdByAgentId"] == cfg["agent"] and task["originIssueId"] == cfg["chat"])
    check(facts["coordinator"]["agent"] == cfg["agent"])
    if "audit" in facts:
        check(
            facts["audit"]["comparison"] == proof["comparison"]
            and facts["audit"]["result"] == proof["result"]["status"]
        )
    for url in [facts["report"], facts.get("projectReport"), facts.get("audit", {}).get("report")]:
        if url:
            wf.docs.verify(board, task, url)
    brief = dict(
        stage="NFR2 owner decision after investigation",
        checkpoint="project-clarification",
        policy=dict(authority="owner", action="verify_records", reviewClear=False),
        originRun=task["originRunId"],
        assignment=task["description"],
        revision=proof["signed"],
        baseline=proof["baseline"],
        result=proof["result"]["status"],
        limits=proof["result"]["bounds"],
        observations=proof["result"]["samples"],
        evidence=wf.fingerprint(proof),
        followUp=facts,
        availableDirections=[list(v) for v in OPTIONS],
        mission="You are the SDV Engineering Coordinator. Prepare a human-only Inbox decision "
        "for the original issue. The team has reached its stop rule. Do not send it back for "
        "the same audit or repeat testing. You cannot waive NFR2, change product scope or "
        "choose risk for the owner. Use outside_scope for this authority boundary. "
        "In scopeFit present all three concrete choices in the supplied order, with the "
        "trade-off of each, in plain English. In evidence explain the original throughput "
        "and p95 limits and the separate diagnostic result. A positive upper bound alone "
        "does not prove a regression. In recommendation choose ONE direction yourself, "
        "starting with its exact English label, then give your reason and next action in "
        "under 400 characters. Use one line per field. No links or angle brackets. "
        "Do not grant acceptance, sign-off, release or authority to run another comparison.",
    )
    return assessor.assignment(
        host, board, dict(cfg, parent=task["id"], label=task["identifier"]), root, "agent", brief
    )


def proposal(task, proof, facts, decision):
    """Offer direction only. No option accepts a failed check or changes a threshold."""
    check(
        decision["route"] == "escalate"
        and decision["answers"]["assessment"] in ("outside_scope", "conflict")
    )
    answers = decision["answers"]
    head = proof["signed"][:12]
    reference = (
        wf.docs.issue_link(decision["identifier"]) + "#comment-" + str(UUID(decision["comment"]))
    )
    evidence = facts.get("audit", {}).get("report") or facts["report"]
    title = "NFR2 · Assessment recovery notice"
    choices = [dict(id=i, label=label, description=desc) for i, label, desc in OPTIONS]
    rec = answers["recommendation"].strip()
    for option in choices:
        if rec.casefold().startswith(option["label"].casefold()):
            option["label"] += " (recommended)"
            break
    finding = {
        "inconclusive": "The offline checks could neither rule out a slowdown nor confirm one.",
        "regression": "The signed comparison established a regression.",
    }[proof["result"]["status"]]
    prompt = (
        "How should we proceed with the Assessment recovery notice? "
        + finding
        + "\n\nRecommendation from the SDV Engineering Coordinator\n“"
        + rec
        + "”"
    )
    packet = dict(
        kind="question",
        questionText=prompt,
        proof=wf.fingerprint(proof),
        basis=wf.fingerprint(facts),
        coordinator=wf.fingerprint(decision),
    )
    question = "nfr2-" + wf.fingerprint(packet)[:24]
    state = dict(stage=wf.BUILD, title=title, question=question, packet=packet, choices=choices)
    body = (
        "## Owner decision\n\n" + prompt + "\n\n"
        f"[Coordinator assessment · {decision['identifier']}]({reference}) · [Verification evidence]({evidence})\n\n"
        "## Options and consequences\n\n"
        + answers["scopeFit"]
        + "\n\n"
        + "\n\n".join(f"- **{opt['label']}** — {opt['description']}" for opt in choices)
        + "\n\n## Why the team stopped\n\n"
        + answers["evidence"]
        + f"\n\nThe original candidate is `{head}` against `{proof['baseline'][:12]}`. "
        "This decision sets direction only. It cannot mark NFR2 as passed, change the requirement, "
        "authorize signing, trigger a new benchmark or release the change."
    )
    return state, body, reference


def card(task, state, target, owner, link):
    question = wf.decision(task, state, target, owner, link)
    question["title"] = question["payload"]["title"] = task["identifier"] + " · " + state["title"]
    question["summary"] = (
        "Choose a direction after the performance review. [Options and evidence](" + link + ")"
    )
    question["payload"]["questions"][0]["helpText"] = (
        "[Read the coordinator's assessment and evidence](" + link + "). "
        "Your answer sets direction only. NFR2 remains in force. No change will be released."
    )
    return question


def validate(item, request, task_id, cfg):
    wf.validate_card(item, request)
    check(item["issueId"] == task_id and item["companyId"] == cfg["company"])
    check(
        item["createdByUserId"] == item["addresseeUserId"] == cfg["owner"]
        and not item.get("createdByAgentId")
    )
    check(item["title"] == request["title"] and item["summary"] == request["summary"])


def pending_event(folder, rows, cfg):
    """Keep the original signature checkpoint independent of the later owner question."""
    path = folder_for(folder) / "request.json"
    if not path.exists():
        return None
    request = read(path)["card"]
    event = request["idempotencyKey"]
    matches = [r for r in rows if r.get("idempotencyKey") == event]
    check(len(matches) <= 1)
    if matches:
        validate(matches[0], request, folder.name, cfg)
    return event


def idle(folder, rows, cfg, last):
    """Keep polling the owner's interaction without recreating a task or question."""
    root = folder_for(folder)
    if last == "performance_diagnosed":
        return basis(folder) is None
    if last == "performance_direction_recorded":
        return (root / "owner.json").is_file()
    if last != "owner_review":
        return False
    checkpoint = root / "checkpoint.json"
    if not checkpoint.is_file():
        return False
    saved = read(checkpoint)
    (item,) = [r for r in rows if r["id"] == saved["interaction"]]
    validate(item, saved["card"], folder.name, cfg)
    return item["status"] == "pending"


def publish(host, board, cfg, task, root, saved):
    """Reconcile a lost POST from the issue, with a stable key for the pinned decision."""
    request = saved["card"]
    event = request["idempotencyKey"]
    endpoint = "/api/issues/" + task["id"] + "/interactions"
    finish.save(host, root / "request.json", saved)
    rows = board.call(endpoint)
    check(not any(r["status"] == "pending" and r.get("idempotencyKey") != event for r in rows))
    if not any(r.get("idempotencyKey") == event for r in rows):
        check(not (root / "checkpoint.json").exists(), "The recorded owner question is missing")
        if not (root / "ask.json").exists():
            host.vd.journal(root, "ask", "started")
        board.call(endpoint, "POST", request)
        rows = board.call(endpoint)
    (item,) = [r for r in rows if r.get("idempotencyKey") == event]
    validate(item, request, task["id"], cfg)
    record = dict(saved, interaction=str(UUID(item["id"])))
    finish.save(host, root / "checkpoint.json", record)
    if item["status"] == "pending":
        return "owner_review"
    check(item["status"] == "answered", "The owner decision was withdrawn or skipped")
    owner = wf.resolve(board, dict(cfg, parent=task["id"]), record)
    finish.save(host, root / "owner.json", owner)
    return "performance_direction_recorded"


def advance(host, board, cfg, task, folder, proof, facts):
    """Pin one human-only question separately from the native workflow and retain its reply."""
    root = folder_for(folder)
    decision = advice(host, board, cfg, task, folder, proof, facts)
    if decision is None:
        return "await_performance_options"
    state, body, reference = proposal(task, proof, facts, decision)
    wf.docs.verify(board, task, reference)
    key = "owner-" + state["question"]
    link = finish.document(host, board, task, root, key, state["title"], body)
    pin = read(root / key / "document.json")
    target = dict(
        type="issue_document",
        issueId=task["id"],
        key=key,
        documentId=pin["document"],
        revisionId=pin["revision"],
    )
    saved = dict(
        kind="workflow",
        stage=wf.BUILD,
        action="question",
        question=state["question"],
        target=target,
        document=pin,
        packet=wf.fingerprint(state["packet"]),
        card=card(task, state, target, cfg["owner"], link),
    )
    return publish(host, board, cfg, task, root, saved)
