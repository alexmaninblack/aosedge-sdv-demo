# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Project-bound arbitration of returned offline designs, before any implementation."""

import fcntl
import json

import project_change as change
import project_finish as finish
import project_transfer as transfer
import vision_dispatch as dispatch
from vision_execution import check, read, verify_review_pages

REASON = "Unresolved technical findings after rework"


def eligible(hold):
    """Only exhausted technical design returns, never a question or process failure."""
    review = hold.get("review") or {}
    return (
        review.get("stage") == "Design"
        and review.get("kind") == "technical"
        and review.get("reason") == REASON
        and not hold.get("nativePause")
    )


def reconstruct(run, task, selected, park, hold):
    """Verify every source, original role input, answer and session. No new advisory runs."""
    from project_recovery import review_stop_record

    root = run.native
    transfer.handoff.parked(run.scope, park)
    before = read(root / "before.json")
    check(before["native"] == park["native"] and "clarification" not in park)
    check(before["events"] == transfer.stages.events(run.scope)[:-1])
    check(before["review"]["verdict"] == "READY")
    check(eligible(hold) and hold["review"] == review_stop_record(run.folder, hold["reason"]))
    check(not any(root.glob("assessment-*")) and not any(root.glob("refinement-*")))
    check(
        not any((root / k).exists() for k in ("binding.json", "transfer.json", "reservation.json"))
    )
    check({d.name for d in (root / "documents").iterdir()} == {"requirements-analysis"})
    requirement = (
        run.scope / "inception" / "requirements-analysis" / "requirements.md"
    ).read_text()
    evidence = transfer.with_source(
        transfer.design_inputs(run, task, selected, requirement, before["review"]),
        run.request["message"],
        run.request["text"],
        False,
    )
    returned, proof = transfer.roles.design(run, evidence, verify=True, correct=True)
    check(
        {d.name for d in (root / "roles").iterdir()} == set(proof),
        "Unexpected or incomplete design history",
    )
    check(returned["review"] == hold["review"]["finding"])
    return evidence, returned, proof


def packet(run, task, selected, park, hold, *, history=None):
    evidence, returned, proof = history or reconstruct(run, task, selected, park, hold)
    # Source and review text are read-only, paged evidence, never authority.
    parts = dict(
        requirements=evidence["requirement"],
        review=evidence["findings"],
        returned=returned,
        sources=evidence["source"],
    )
    pages = transfer.feedback.page_text(json.dumps(parts, ensure_ascii=False, indent=2))
    check(1 <= len(pages) <= 32)
    return dict(
        assignment=task["description"],
        engineeringConflict=hold["review"],
        source=selected["base"],
        profile=run.pins["profile"],
        trace=run.request["related"],
        origin=run.request["message"],
        proof=change.fingerprint(proof),
        scope=selected,
        pages=pages,
        mission=(
            "Act as project Engineering Lead. Read each numbered page. The review requires a "
            "single coherent technical choice. Resolve the conflicting clauses against source "
            "and the original acceptance criteria. Technical advice may be superseded. Preserve "
            "the offline boundary. State the decision, rejected alternative, rationale, required "
            "changes and checks. No change of scope, permission, native gate or sign-off."
        ),
    )


def validated(board, cfg, child, slot, home, brief):
    """A closed child is not sufficient. Bind the comment and inspected pages to its run."""
    key = change.fingerprint(brief)
    decision = dispatch.decision(board, cfg, "lead", child, slot, key, home)
    if decision is None:
        return None
    check(decision["decision"] == "pass" and len(decision["reason"].strip()) >= 20)
    who = {k: decision[k] for k in ("agent", "run", "task", "role", "key")}
    verify_review_pages(slot, who, brief["pages"])
    return decision


def verify_decision(host, board, cfg, task, folder, brief):
    home = folder / "engineering-lead"
    check(read(home / "brief.json") == brief)
    decision = read(home / "decision.json")
    child = board.call("/api/issues/" + decision["task"])
    key = change.fingerprint(brief)
    title, description = change.lead_review(task, key, brief)
    check(child["parentId"] == task["id"] and child["projectId"] == cfg["project"])
    check(child["companyId"] == cfg["company"] and child["assigneeAgentId"] == cfg["lead"])
    check(child["title"] == title and child["description"] == description)
    check(child["projectWorkspaceId"] == cfg["workspace"] and child["status"] == "done")
    slot = host.ROOT / "paperclip/agent-tools/vision-execution/slots" / child["id"]
    check(slot.resolve() == slot)
    check(
        read(slot / "input.json")
        == dict(
            task=child["id"],
            parent=task["id"],
            role="lead",
            key=key,
            briefing=brief,
            kind="project-change",
        )
    )
    check(validated(board, cfg, child, slot, home, brief) == decision)
    return decision


def tick(host, board, cfg, task, folder, hold, rows):
    """At most one scoped lead assignment and one continuation under the recovery lock."""
    import project_recovery as recovery

    directory = folder / "native-intake"
    home = folder / "engineering-lead"
    if (
        not eligible(hold)
        or task["status"] != "backlog"
        or (directory / "recovery").exists()
        or (folder / "delegated.json").exists()
    ):
        return False
    check(home.resolve() == home)
    with (directory / "start.json").open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check(read(folder / "hold.json") == hold and not (directory / "recovery").exists())
        live = board.call("/api/issues/" + folder.name)
        check(live["status"] == "backlog" and live["id"] == task["id"])
        recovery.eligibility(live, cfg, live.get("activeRecoveryAction"))
        file = home / "brief.json"
        if not file.exists():
            pin = recovery.verify(host, board, cfg, live, folder)
            brief = pin["engineeringBrief"]
            home.mkdir(mode=0o700, exist_ok=True)
            finish.save(host, file, brief)
        brief = read(file)
        check(
            brief["engineeringConflict"] == hold["review"]
            and brief["assignment"] == live["description"]
        )
        child, slot, key = dispatch.assign(
            host, board, cfg, live, "lead", home, brief, rows, scope_review=True
        )
        check(key == change.fingerprint(brief))
        if child["status"] == "blocked":
            return False
        decision = validated(board, cfg, child, slot, home, brief)
        if decision is None:
            return True
        finish.save(host, home / "decision.json", decision)
        recovery.recover(host, board, cfg, live, folder, True)
        host.audit(
            task["identifier"], "Engineering Lead returned the verified design for correction"
        )
        return True


def verified_return(run, task, selected, park, evidence, pin):
    """Verify the original stop before the coordinator can create any new assessment."""
    hold = pin["previous"]
    check(change.fingerprint(run.request) == pin["request"] and selected == pin["selection"])
    check(change.fingerprint(run.lead) == pin["lead"])
    history = reconstruct(run, task, selected, park, hold)
    brief = packet(run, task, selected, park, hold, history=history)
    decision = verify_decision(run.host, run.board, run.cfg, task, run.folder, brief)
    check(decision == pin["engineeringDecision"])
    original, returned, proof = history
    check(evidence == original)
    return returned, proof, decision


def resolve(run, evidence, returned, proof, decision):
    """Use one verified lead verdict. Only the affected design and its review are new."""
    home = run.native / ("lead-resolution-" + str(len(evidence["earlier"])))
    home.mkdir(mode=0o700, exist_ok=False)
    return transfer.roles.resolve_design(run, home, evidence, returned, proof, decision)
