# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Observe the implementation plan question before any authorization to generate code."""

import json
import re
from pathlib import Path
from uuid import UUID

import vision_checkpoint as watch
from vision_decision_host import assignment
from vision_decisions import fingerprint, once
from vision_execution import check, digest, read


def question_from_session(folder):
    question = None
    with (folder / "native.jsonl").open() as stream:
        for line in stream:
            try:
                evt = json.loads(line)
                i = evt["item"]
                if (
                    evt["type"] != "item.completed"
                    or i.get("exit_code") != 0
                    or "orchestrate" not in i.get("command", "")
                ):
                    continue
                reply = json.loads(i["aggregated_output"])
            except (ValueError, TypeError, KeyError):
                continue
            if (
                isinstance(reply, dict)
                and reply.get("kind") == "ask"
                and reply.get("ask_type") == "plan-approval"
            ):
                question = reply
    return question


def inputs(scope, session):
    directive = question_from_session(session)
    check(directive is not None)
    card = directive["plan_approval"]
    question = directive["question"]
    check(isinstance(question, str) and 0 < len(question) < 512)
    check(card["choices"] == ["Approve Plan", "Request Changes", "I'll edit the files"])
    (target,) = card["targets"]
    home = scope / "construction/code-generation"
    check(Path(target["plan_path"]).name == "code-generation-plan.md")
    check((scope.parents[4] / target["plan_path"]).resolve() == home / "code-generation-plan.md")
    files = {}
    for name in (
        "code-generation-plan.md",
        "unit-test-instructions.md",
        "code-generation-questions.md",
    ):
        path = home / name
        check(path.is_file() and path.resolve() == path and 0 < path.stat().st_size <= 65536)
        files[name] = path.read_text()
    events = "\n".join(f.read_text() for f in (scope / "audit").glob("*.md"))
    matches = [
        part
        for part in events.split("\n---\n")
        if "**Event**: QUESTION_ASKED" in part
        and "**Question Type**: plan-approval" in part
        and "**Stage**: code-generation" in part
    ]
    check(matches and "**Event**: PLAN_APPROVAL_RECORDED" not in events)
    question_id = re.search(r"\*\*Question Id\*\*: ([a-z0-9-]+)", matches[-1])[1]
    check(directive["question_id"] == question_id and directive["stage"] == "code-generation")
    check(json.loads(re.search(r"\*\*Options\*\*: (.+)", matches[-1])[1]) == card["choices"])
    return {
        "id": question_id,
        "title": question,
        "options": card["choices"],
        "summary": target["summary"],
        "note": card.get("note"),
        "path": target["plan_path"],
        "files": files,
    }


def assess(host, b, cfg, last, folder):
    scope = Path(cfg["scope"])
    session = Path(cfg["relayRoot"]) / str(UUID(last["interaction"]))
    check(read(session / "result.json")["stage"] == "user-stories")
    check((scope.parent / "active-intent").read_text().strip() == scope.name)
    check("- [-] code-generation — EXECUTE" in (scope / "aidlc-state.md").read_text().splitlines())
    task, q, rows = watch.owner_context(b, cfg, last)
    check(q["status"] == "accepted")
    check(fingerprint(watch.load_packet(scope, "user-stories")) == last["packet"])
    packet = inputs(scope, session)
    key = "sdv-plan-" + fingerprint([q["id"], packet])[:40]
    check(all(r["status"] != "pending" or r.get("idempotencyKey") == key for r in rows))
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    once(folder / "identity.json", {"key": key, "ownerDecision": q["id"], "id": packet["id"]})
    brief = {
        "stage": "Code Generation plan",
        "checkpoint": "plan-approval",
        "intent": scope.name,
        "policy": {"authority": "owner", "action": "verify_records", "reviewClear": True},
        "request": task["description"],
        "reviewScope": "Assess the implementation plan against the approved stories. No generation or execution is authorized by this assessment. Check that the module entry point and buffered pipeline are covered, and exclude replay of all three failed payloads. Treat the separate personal DCO as outside technical authority.",
        "stories": (scope / "inception/user-stories/stories.md").read_text(),
        "nativePlan": packet["files"]["code-generation-plan.md"],
        "tests": packet["files"]["unit-test-instructions.md"],
    }
    d = assignment(host, b, cfg, folder, "agent", brief)
    if not d:
        return 1
    check(inputs(scope, session) == packet)
    if d["route"] == "return_to_project":
        once(folder / "repair.json", d["answers"])
        if not cfg.get("planEvidence"):
            return 0
        correction = folder / "clarification"
        correction.mkdir(mode=0o700, exist_ok=True)
        proposal = read(Path(cfg["planEvidence"]))
        check(fingerprint(proposal) == cfg["evidenceKey"])
        check(proposal["facts"]["main"] == cfg["base"])
        lead_brief = dict(
            brief,
            checkpoint="plan-clarification",
            stage="AC1.1.4 clarification",
            priorFinding=d["answers"],
            supplement=proposal,
            reviewScope="Review this binding clarification of AC1.1.4. State the exact corrected reading and how to verify every attempted and accepted capture on both paths. Assess the fresh project checks. The upstream review record must be preserved. Only the owner can approve the plan or authorize DCO.",
        )
        lead = assignment(host, b, cfg, correction, "lead", lead_brief)
        if not lead:
            return 1
        check(lead["answers"]["assessment"] == "verified")
        resubmission = dict(
            lead_brief,
            checkpoint="plan-recheck",
            stage="Corrected publication test plan",
            projectResponse=lead["answers"],
            reviewScope="Reassess the original gap with the project clarification, which is part of the test plan presented to the owner. It supersedes the ambiguous wording without changing behavior or rewriting historical records. Check all three failed attempts, both paths and preflight evidence. Keep later product QA separate.",
        )
        d = assignment(host, b, cfg, correction, "agent", resubmission)
        if not d:
            return 1
        check(inputs(scope, session) == packet)
        if d["route"] == "return_to_project":
            once(correction / "unresolved.json", d["answers"])
            return 0
        once(
            folder / "supplement.json",
            {
                "addendum": proposal["clarification"],
                "lead": lead["identifier"],
                "summary": lead["answers"],
                "key": cfg["evidenceKey"],
            },
        )
        key = "sdv-plan-" + fingerprint([key, cfg["evidenceKey"], d["key"]])[:40]
    check(d["route"] in ("check_then_owner", "escalate"))
    publish(host, b, cfg, folder, packet, d, task, key)
    return 0


def tick(host, board, cfg, last, session):
    """Deliver the plan only when the engine actually requested one on this intent."""
    scope = Path(cfg["scope"])
    folder = session / "plan"
    if (
        (folder / "owner-answer.json").exists()
        or (folder / "clarification/unresolved.json").exists()
        or ((folder / "repair.json").exists() and not cfg.get("planEvidence"))
    ):
        return False
    if (scope.parent / "active-intent").read_text().strip() != scope.name:
        return False
    if "- [-] code-generation — EXECUTE" not in (scope / "aidlc-state.md").read_text().splitlines():
        return False
    if not (folder / "plan.json").exists():
        if question_from_session(session) is None:
            return False
        return bool(assess(host, board, cfg, last, folder))
    result = outcome(board, cfg, folder, inputs(scope, session))
    if result:
        once(folder / "owner-answer.json", result)
        host.audit(cfg["label"], "received plan decision")
    return False


def publish(host, b, cfg, folder, packet, d, task, key):
    path = "/api/issues/" + task["id"]
    link = "/SDV/issues/" + task["identifier"]
    doc_key = "implementation-plan-" + packet["id"]
    plan = packet["files"]["code-generation-plan.md"]
    tests = packet["files"]["unit-test-instructions.md"]
    decision = "/SDV/issues/" + d["identifier"] + "#comment-" + d["comment"]
    brief = "\n".join(packet["summary"])
    if (folder / "supplement.json").exists():
        extra = read(folder / "supplement.json")
        check(extra["key"] == cfg["evidenceKey"])
        brief += (
            "\n\n## AC1.1.4 · Required interpretation\n\n"
            + extra["addendum"]
            + "\n\n[Project review](/SDV/issues/"
            + extra["lead"]
            + ") · "
            + extra["summary"]["evidence"]
        )
    body = (
        "# Perception recovery · Implementation plan\n\n"
        + brief
        + "\n\n"
        + "[Coordinator assessment]("
        + decision
        + ")\n\n"
        + d["answers"]["recommendation"]
        + "\n\n"
        + "Approval of this plan covers only scoped code and offline checks. Credit, sign-off and publication are separate decisions. No merge or deployment.\n\n"
        + plan
        + "\n\n"
        + tests
    )
    doc = host.report(b, path, doc_key, "Implementation plan and offline checks", body, folder)
    details = (
        (packet["note"] + "\n\n" if packet.get("note") else "")
        + brief
        + "\n\n[Read the implementation plan and tests]("
        + link
        + "#document-"
        + doc_key
        + ")\n\n"
        + packet["path"]
    )
    options = [
        {"id": i, "label": label}
        for i, label in zip(
            ["approve-plan", "request-changes", "edit-files"], packet["options"], strict=True
        )
    ]
    q1 = {
        "id": "plan-" + packet["id"],
        "prompt": packet["title"],
        "options": options,
        "helpText": details,
        "required": True,
        "allowOther": False,
        "selectionMode": "single",
    }
    q2 = {
        "id": "contribution-" + packet["id"],
        "prompt": "Do you confirm the right to submit this SDV-37 change and authorize the sign-off below?",
        "helpText": "This choice is separate from the plan. It applies only to the scoped Perception recovery change and its tests and documentation. Signed-off-by: alexmaninblack <Alex@agizim.com>. The project requires DCO authorization before committing and opening a draft PR. No merge or deployment.",
        "options": [
            {"id": "defer", "label": "Keep local, no sign-off"},
            {"id": "confirm", "label": "I confirm my right to submit and authorize this sign-off"},
        ],
        "selectionMode": "single",
        "allowOther": False,
        "required": True,
    }
    questions = [q1, q2]
    question = {
        "kind": "ask_user_questions",
        "resolverPolicy": "human_only",
        "continuationPolicy": "none",
        "addresseeUserId": b.user,
        "idempotencyKey": key,
        "title": "Vision Pilot · Code Generation plan",
        "summary": "[Review the plan and offline tests]("
        + link
        + "#document-"
        + doc_key
        + "). Assess the plan and contribution authority separately.",
        "payload": {
            "version": 1,
            "title": "SDV-37 · Code Generation plan",
            "questions": questions,
            "submitLabel": "Submit decision",
            "supersedeOnUserComment": False,
        },
    }
    matches = [r for r in b.call(path + "/interactions") if r.get("idempotencyKey") == key]
    if not matches:
        host.vd.journal(folder, "owner", "started")
        b.call(path + "/interactions", "POST", question)
    (q,) = [r for r in b.call(path + "/interactions") if r.get("idempotencyKey") == key]
    check(q["effectiveResolverPolicy"] == "human_only" and q["addresseeUserId"] == b.user)
    check(q["payload"]["questions"] == questions)
    check(b.call(path + "/documents/" + doc_key)["latestRevisionId"] == doc["latestRevisionId"])
    saved = {
        "interaction": q["id"],
        "document": doc_key,
        "revision": doc["latestRevisionId"],
        "digest": digest(doc["body"].strip().encode()),
        "nativeId": packet["id"],
        "packet": fingerprint(packet),
        "questions": questions,
        "event": key,
    }
    if task["status"] != "in_review" and q["status"] == "pending":
        host.transition(
            b,
            task,
            "in_review",
            "[User Stories]("
            + link
            + "#document-handoff-acceptance) was approved. The [implementation plan]("
            + link
            + "#document-"
            + doc_key
            + ") is ready for the decision owner in Inbox. No candidate or deployment has been authorized by this notification.",
            folder,
        )
    host.write(folder / "plan.json", saved)


def outcome(b, cfg, folder, packet):
    saved = read(folder / "plan.json")
    path = "/api/issues/" + cfg["parent"]
    doc = b.call(path + "/documents/" + saved["document"])
    check(
        doc["latestRevisionId"] == saved["revision"]
        and digest(doc["body"].strip().encode()) == saved["digest"]
    )
    check(fingerprint(packet) == saved["packet"])
    (q,) = [r for r in b.call(path + "/interactions") if r["id"] == saved["interaction"]]
    check(
        q["effectiveResolverPolicy"] == "human_only"
        and q["addresseeUserId"] == b.user == cfg["owner"]
    )
    check(q["payload"]["questions"] == saved["questions"] and q["idempotencyKey"] == saved["event"])
    if q["status"] == "pending":
        return None
    check(
        q["resolvedByUserId"] == b.user
        and not q.get("resolvedByAgentId")
        and q["status"] == "answered"
    )
    answers = q["result"]["answers"]
    choices = []
    check(len(answers) == len(saved["questions"]))
    for question in saved["questions"]:
        (answer,) = [a for a in answers if a["questionId"] == question["id"]]
        (option,) = answer["optionIds"]
        check(option in [o["id"] for o in question["options"]])
        choices.append(option)
    return {
        "interaction": q["id"],
        "resolvedAt": q["resolvedAt"],
        "revision": saved["revision"],
        "plan": choices[0],
        "dco": choices[1] == "confirm",
        "owner": q["resolvedByUserId"],
        "nativeId": saved["nativeId"],
    }
