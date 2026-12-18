# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Observe subsequent formal checkpoints of the enrolled, four-stage Vision intent."""

from pathlib import Path

import vision_decision_host as delivery
from vision_decisions import comment, fingerprint, once
from vision_execution import check, digest, read

STAGES = {
    "requirements-analysis": (
        "Requirements Analysis",
        "inception",
        "requirements.md",
        "verification.md",
    ),
    "user-stories": ("User Stories", "inception", "stories.md", "stage-evidence.md"),
    "code-generation": ("Code Generation", "construction", "code-summary.md", "stage-evidence.md"),
    "build-and-test": (
        "Build and Test",
        "construction",
        "build-and-test-summary.md",
        "test-results.md",
    ),
}


def pending(scope):
    if (scope.parent / "active-intent").read_text().strip() != scope.name:
        return None
    lines = (scope / "aidlc-state.md").read_text().splitlines()
    found = [key for key in STAGES if f"- [?] {key} — EXECUTE" in lines]
    check(len(found) <= 1)
    return found[0] if found else None


def load_packet(scope, stage):
    """Read only the declared text artifacts for the stage, never arbitrary attachments."""
    name, phase, primary, evidence = STAGES[stage]
    directory = scope / phase / stage
    if (
        stage == "requirements-analysis"
        and not (directory / evidence).exists()
        and (directory / "validation-evidence.md").is_file()
    ):
        evidence = "validation-evidence.md"
    requirements = scope / "inception/requirements-analysis/requirements.md"
    paths = [requirements, directory / primary, directory / evidence]
    review = scope / ".aidlc-engine/reviews" / stage / "stage"
    reviews = []
    for f in review.glob("*/[0-9]*.json"):
        check(f.resolve() == f and f.stat().st_size <= 262144)
        row = read(f)
        check(row["stage"] == stage)
        reviews.append((row["recorded_at"], row["request_id"], row))
    native = None
    if reviews:
        row = max(reviews, key=lambda r: r[:2])[2]
        native = {
            "request": row["request_id"],
            "time": row["recorded_at"],
            "body": row["body"],
            "recorded": row["verdict"] if row["body"] else "Review incomplete",
        }
    files = {}
    for path in paths:
        check(path.resolve() == path)
        if path.is_file():
            check(0 < path.stat().st_size <= 65536)
            files[path.name] = path.read_text()
    check(
        sum(map(len, files.values())) <= 95000 and (native is None or len(native["body"]) <= 32000)
    )
    return {
        "stage": name,
        "checkpoint": stage,
        "intent": scope.name,
        "artifacts": files,
        "missing": sorted(p.name for p in set(paths) if not p.is_file()),
        "latestNativeRecord": native,
        "limits": "The latest native record may be incomplete or refer to earlier text. Inspect the evidence. Never infer approval, candidate QA or code review. This is a formal human checkpoint.",
    }


def successor(stage, previous, outcome):
    """A rejected checkpoint can only return as a new revision of the same stage."""
    order = list(STAGES)
    if outcome == "rejected":
        return stage == previous
    return outcome == "accepted" and order.index(stage) == order.index(previous) + 1


def previous_receipt(root):
    current = read(root / "delivered.json")
    current.setdefault("stage", "requirements-analysis")
    for _ in range(32):
        file = root / "subsequent" / current["event"] / "delivered.json"
        if not file.exists():
            return current
        current = read(file)
    raise ValueError("Check decision history")


def owner_context(board, cfg, last, *, allow_done=False):
    path = delivery.ISSUES + cfg["parent"]
    task = board.call(path)
    project = board.call("/api/projects/" + cfg["project"])
    check(task["companyId"] == project["companyId"] == cfg["company"])
    check(task["projectId"] == project["id"] == cfg["project"])
    check(project["decisionOwnerUserId"] == board.user == cfg["owner"])
    check(project["leadAgentId"] == task["assigneeAgentId"] == cfg["lead"])
    check(fingerprint([task["title"], task["description"]]) == cfg["parentHash"])
    check(
        task["status"] in ("in_progress", "in_review", "blocked")
        or (allow_done and task["status"] == "done")
    )
    rows = board.call(path + "/interactions")
    (q,) = [r for r in rows if r["id"] == last["interaction"]]
    if q["status"] == "pending":
        return None
    check(q["resolvedByUserId"] == board.user and q["effectiveResolverPolicy"] == "human_only")
    check(q["payload"]["target"] == last["target"] and q["status"] == q["result"]["outcome"])
    doc = board.call(path + "/documents/" + last["target"]["key"])
    check(
        doc["id"] == last["target"]["documentId"]
        and doc["latestRevisionId"] == last["target"]["revisionId"]
    )
    check(digest(doc["body"].strip().encode()) == last["digest"])
    return task, q, rows


def observe(host, board, cfg, root, *, expected_packet=None):
    """Run once per distinct held stage after a confirmed owner response and native advance."""
    scope = Path(cfg["scope"])
    stage = pending(scope)
    if not stage:
        return 0
    last = previous_receipt(root)
    anchor = last.get("ownerReceipt", last)
    if last.get("returned"):
        check(stage == last["stage"])
    if stage == last["stage"]:
        if last.get("packet"):
            if fingerprint(load_packet(scope, stage)) == last["packet"]:
                return 0
        elif (
            digest((scope / "inception/requirements-analysis/requirements.md").read_bytes())
            == cfg["files"]["requirements"]["digest"]
        ):
            records = (scope / ".aidlc-engine/reviews/requirements-analysis/stage").glob(
                "*/[0-9]*.json"
            )
            if {read(p)["request_id"] for p in records} == set(cfg["initialReviews"]):
                return 0
    previous = owner_context(board, cfg, anchor)
    if not previous:
        return 0
    task, q, interactions = previous
    check(successor(stage, anchor["stage"], q["status"]))
    packet = load_packet(scope, stage)
    if expected_packet is not None:
        check(
            stage == "build-and-test" and fingerprint(packet) == expected_packet,
            "Build and Test evidence changed before assessment",
        )
    event = "vision-gate-" + fingerprint([anchor["interaction"], packet])[:32]
    check(all(r["status"] != "pending" or r.get("idempotencyKey") == event for r in interactions))
    folder = root / "subsequent" / last["event"]
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    once(folder / "event.json", {"event": event})
    brief = dict(
        packet,
        previousDecision=q["status"],
        feedback=q["result"].get("reason"),
        policy={
            "authority": "owner",
            "action": "verify_records",
            "reviewClear": not packet["missing"],
        },
    )
    decision = delivery.assignment(host, board, cfg, folder, "agent", brief)
    if not decision:
        return 1
    check(pending(scope) == stage and load_packet(scope, stage) == packet)
    fresh = owner_context(board, cfg, anchor)
    check(fresh and fresh[1]["result"] == q["result"])
    task = fresh[0]
    path = delivery.ISSUES + cfg["parent"]
    url = "/SDV/issues/" + decision["identifier"] + "#comment-" + decision["comment"]
    receipt = {"stage": stage, "event": event, "packet": fingerprint(packet)}
    if stage == "code-generation" and cfg.get("startBuildAndTest") is True:
        import vision_completion

        receipt["native"] = vision_completion.pin_question(scope, stage, "build-and-test")
    if stage == "build-and-test" and cfg.get("finalizeBuildAndTest") is True:
        import vision_completion

        receipt["native"] = vision_completion.pin_question(scope)
    if decision["route"] == "return_to_project":
        host.vd.journal(folder, "technical-follow-up", "started")
        board.call(
            path + "/comments",
            "POST",
            {
                "body": "Project lead follow-up · [Technical assessment]("
                + url
                + ")\n\n"
                + decision["answers"]["recommendation"]
                + "\n\nReturn evidence for review. No owner decision was recorded."
            },
        )
        receipt["returned"] = True
        receipt["ownerReceipt"] = anchor
    else:
        check(decision["route"] in ("check_then_owner", "escalate"))
        key = "review-" + event[-16:]
        links = []
        for filename, text in packet["artifacts"].items():
            href = host.attach(board, task, key + "-" + filename + ".txt", text.encode(), folder)
            links.append("[" + filename + "](" + href + ")")
        if packet["latestNativeRecord"]:
            record = packet["latestNativeRecord"]
            href = host.attach(
                board,
                task,
                key + "-review.txt",
                (record["recorded"] + "\n" + record["body"]).encode(),
                folder,
            )
            links.append("[Native review record](" + href + ")")
        body = (
            comment(decision) + "\n\n[Coordinator assessment](" + url + ") · " + " · ".join(links)
        )
        doc = host.report(board, path, key, packet["stage"] + " · Decision", body, folder)
        target = {
            "type": "issue_document",
            "issueId": cfg["parent"],
            "key": key,
            "documentId": doc["id"],
            "revisionId": doc["latestRevisionId"],
        }
        question = {
            "kind": "request_confirmation",
            "resolverPolicy": "human_only",
            "continuationPolicy": "none",
            "addresseeUserId": board.user,
            "idempotencyKey": event,
            "title": "Review " + packet["stage"],
            "summary": cfg["label"]
            + " · Review the coordinator recommendation and scope before deciding.",
            "payload": {
                "version": 1,
                "prompt": "Accept this stage or return it for revision? No sign-off, publication, merge or deployment is included.",
                "acceptLabel": "Approve stage",
                "rejectLabel": "Request changes",
                "rejectRequiresReason": True,
                "target": target,
                "detailsMarkdown": "[Decision and evidence](/SDV/issues/"
                + cfg["label"]
                + "#document-"
                + key
                + ")\n\n"
                + decision["answers"]["recommendation"],
            },
        }
        check(pending(scope) == stage and load_packet(scope, stage) == packet)
        rows = board.call(path + "/interactions")
        check(all(r["status"] != "pending" or r.get("idempotencyKey") == event for r in rows))
        if not any(r.get("idempotencyKey") == event for r in rows):
            host.vd.journal(folder, "owner", "started")
            board.call(path + "/interactions", "POST", question)
        (saved,) = [
            r for r in board.call(path + "/interactions") if r.get("idempotencyKey") == event
        ]
        check(
            saved["payload"]["target"] == target
            and saved["effectiveResolverPolicy"] == "human_only"
            and saved["addresseeUserId"] == board.user
        )
        receipt.update(interaction=saved["id"], target=target, digest=digest(body.strip().encode()))
        if saved["status"] == "pending" and task["status"] != "in_review":
            host.transition(
                board,
                task,
                "in_review",
                "[Coordinator assessment]("
                + url
                + ") is ready. Await the owner's decision in Inbox.",
                folder,
            )
    host.write(folder / "delivered.json", receipt)
    return 0
