# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Request-bound Paperclip bug fixes. No native or Board approval is manufactured."""

import ast
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import shutil
import tempfile
from uuid import UUID, uuid5

import project_candidate as candidate
import project_change as change
import project_defer as defer
import project_documents as docs
import project_feedback as feedback
import project_finish as finish
import project_scope
import vision_dispatch as dispatch
import vision_execution as ec
from vision_execution import check, digest, read

ISSUES = "/api/issues/"


def request_key(msg):
    """Use the verified message ID when a chat client supplies no transport UUID."""
    value = msg.get("clientRequestId")
    if isinstance(value, str):
        try:
            return str(UUID(value))
        except ValueError:
            pass
    return str(UUID(msg["id"]))


def location(host, nonce):
    path = host.ROOT / "evidence/coordinator/delegations" / str(UUID(nonce))
    check(path.resolve() == path)
    return path


def bind(host, board, cfg, task, folder, request, pins, rows, *, files=None):
    """Register a reviewed coordinator selection or match an existing explicit enrollment."""
    if "analysisId" in request.get("brief", {}) and "target" not in request["brief"]:
        # An analysis-only request cannot inherit a prior explicit enrollment.
        return False
    msg = board.call(ISSUES + cfg["chat"] + "/comments/" + str(UUID(request["message"])))
    auto = "target" in request.get("brief", {})
    nonce = msg.get("clientRequestId")
    if auto:
        check(msg["id"] == request["message"] and msg["issueId"] == cfg["chat"])
        check(task["originRunId"] == request["run"] and task["createdByAgentId"] == cfg["agent"])
        nonce = request_key(msg)
    if not nonce:
        return False
    root = location(host, nonce)
    if auto:
        scope = project_scope.registration(
            cfg, nonce, request, pins, files, read(folder / "lead.json")
        )
        check((root / "scope.json").resolve() == root / "scope.json")
        check(not (root / "dco.json").exists(), "Do not reuse a contribution decision")
    else:
        if not (root / "scope.json").is_file():
            return False
        scope = read(root / "scope.json")
        check("registeredBy" not in scope)
    check(msg["body"] == request["text"] == scope["request"] and not msg.get("deletedAt"))
    check(
        scope["clientRequestId"] == nonce
        and msg["authorUserId"] == cfg["owner"] == scope["owner"] == board.user
    )
    check(task["id"] == folder.name and task["originIssueId"] == cfg["chat"] == scope["chat"])
    check(cfg["project"] == scope["project"] and scope["base"] == pins["main"])
    check(
        scope["component"] == request["related"]["component"]
        and set(request["related"]["requirements"]) <= set(scope["requirements"])
    )
    check(
        scope["route"] == "offline-bugfix"
        and scope["limit"] == "draft"
        and len({cfg[k] for k in ("agent", "lead", "engineer", "qa", "reviewer")}) == 5
    )
    candidate.allowed(pins, scope["files"])
    import vision_workflow as delivery

    active = delivery.current(Path(read(host.HERE / "decision-route.json")["scope"]).parents[4])
    check(
        "- **Status**: Completed" in (active / "aidlc-state.md").read_text().splitlines()
        or defer.released(host, board, cfg, active, rows),
        "Earlier work has not been released",
    )
    record = dict(
        parent=folder.name,
        source=request["message"],
        scope=scope,
        inputs=change.fingerprint(pins),
    )
    if auto:
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        check(not (root / "bound.json").exists() or read(root / "bound.json") == record)
        finish.save(host, root / "scope.json", scope)
    finish.save(host, root / "bound.json", record)
    finish.save(host, folder / "delegated.json", record)
    return True


def restricted(scope, source, proposal):
    """Require one exact replacement or an explicitly scoped new module."""
    check(set(proposal) == {"before", "after", "test", "document"})
    check(all(isinstance(x, str) and "\0" not in x for x in proposal.values()))
    check(all(proposal[k].strip() for k in ("after", "test", "document")))
    before, after = proposal["before"], proposal["after"]
    if scope.get("operation") == "add-module":
        check(source is None and before == scope["anchor"] == "", "Only add an absent module")
        check(
            "SPDX-FileCopyrightText: 2026 maninblack" in after
            and "SPDX-License-Identifier: Apache-2.0" in after,
            "Missing module header",
        )
        updated = after
    else:
        check(
            before.strip()
            and before == scope["anchor"]
            and source.count(before) == 1
            and before != after,
            "Copy the exact anchor and replace it once",
        )
        updated = source.replace(before, after)
    if scope.get("operation") == "add-module":
        check(
            len(json.dumps(proposal, ensure_ascii=False, separators=(",", ":"))) <= 14000,
            "Keep the complete module, tests and design within the 14000-character proposal limit",
        )
    else:
        check(len(after) < 2000, "Keep an anchored replacement under 2000 characters")
    for code in (updated, proposal["test"]):
        ast.parse(code)
    check(
        "SPDX-FileCopyrightText: 2026 maninblack" in proposal["test"]
        and "SPDX-License-Identifier: Apache-2.0" in proposal["test"],
        "Missing repository header",
    )
    check(
        all(k in proposal["document"] for k in scope["requirements"]),
        "Add the requirement trace",
    )
    check(
        not any("\u0400" <= ch <= "\u04ff" for ch in proposal["document"]),
        "Write the design and test note in English",
    )
    document = proposal["document"].lstrip()
    while document.startswith("<!--"):
        header, end, document = document[4:].partition("-->")
        check(
            end
            and header.strip()
            and all(
                line.strip().startswith(("SPDX-FileCopyrightText:", "SPDX-License-Identifier:"))
                for line in header.strip().splitlines()
            ),
            "Only an SPDX header may precede the title",
        )
        document = document.lstrip()
    check(
        document.startswith("# ") and "://" not in proposal["document"],
        "Use a Markdown title and no URLs in the design note",
    )
    return [text.rstrip() + "\n" for text in (updated, proposal["test"], proposal["document"])]


def trial(cfg, repo, scope, proposal):
    """Require a failing control on the old code and a passing suite on the new code."""
    code, test, doc = [repo / p for p in scope["files"]]
    check(not test.exists() and not doc.exists())
    adding = scope.get("operation") == "add-module"
    if adding:
        check(not code.exists() and not code.is_symlink() and code.resolve() == code)
    content = restricted(scope, None if adding else code.read_text(), proposal)
    test.write_text(content[1])
    red = candidate.execute(cfg, repo, ["tools/check.py"], 80, observe=True)
    evidence = (red.stdout + red.stderr).decode()
    check(
        red.returncode == 1
        and test.stem in evidence
        and "FAILED (" in evidence
        and "Failed to import" not in evidence
        and (not adding or ("AssertionError" in evidence and "ERROR:" not in evidence)),
        "Regression must fail on unchanged source",
    )
    code.write_text(content[0])
    doc.parent.mkdir(exist_ok=True, parents=True)
    doc.write_text(content[2])
    green = candidate.execute(cfg, repo, ["tools/check.py"], 80, observe=True)
    log = (green.stdout + green.stderr).decode()
    check(
        green.returncode == 0 and log.rstrip().endswith("\nOK"),
        "Candidate failed. " + log[-1600:],
    )
    check(
        not any(line.rstrip() != line for text in content for line in text.splitlines()),
        "Remove trailing whitespace",
    )
    return dict(
        passed=True,
        baselineFailure=evidence[-1700:],
        candidateLog=log[-1000:],
        files={p: digest((repo / p).read_bytes()) for p in scope["files"]},
    )


def previews(host, board, cfg, project, task, folder, slot, child, key, scope):
    home = folder / "signed"
    for index in range(1, 4):
        source = slot / f"preview-{index}.json"
        out = slot / f"preview-{index}-result.json"
        if not source.exists():
            return
        proposal = read(source)
        stamp = read(slot / "inspected.json")
        check(
            proposal == dict(stamp, addition=proposal["addition"])
            and stamp
            == dict(
                task=child["id"],
                run=stamp["run"],
                agent=cfg["engineer"],
                role="engineer",
                key=key,
            )
        )
        if not out.exists():
            check(
                ec.candidate_context(
                    cfg,
                    project,
                    task,
                    child,
                    dispatch.heartbeat(board, stamp["run"]),
                    read(slot / "input.json"),
                )
                == "engineer"
            )
            host.vd.journal(folder, "preview-" + key[:16] + "-" + str(index), "started")
            try:
                with tempfile.TemporaryDirectory(dir=folder) as temp:
                    tmp = Path(temp) / "preview"
                    shutil.copytree(
                        home / "candidate",
                        tmp,
                        ignore=shutil.ignore_patterns(".git"),
                        symlinks=True,
                    )
                    check(candidate.manifest(tmp) == candidate.manifest(home / "candidate"))
                    proposed = json.loads(proposal["addition"])
                    if (folder / "feedback.json").exists():
                        proposed = feedback.amend(read(folder / "feedback.json"), proposed)
                    summary = trial(cfg, tmp, scope, proposed)
                    if (folder / "feedback.json").exists():
                        feedback.distinct(folder, summary)
                    tmp.rename(folder / "export")
            except (SyntaxError, ValueError, TypeError, KeyError) as err:
                summary = dict(passed=False, error=str(err)[:1800])
            result = dict(dispatch=stamp, summary=summary)
            if summary["passed"]:
                finish.save(host, folder / "engineer-result.json", result)
                finish.save(host, slot / "result.json", result)
            finish.save(host, out, result)
        if read(out)["summary"]["passed"]:
            return


def saved_preview(host, board, cfg, folder, child, slot, key, scope, source):
    """Reopen only a verified legacy preflight rejection. Keep the original proposal intact."""
    verdict = read(slot / "decision.json")
    stamp = dict(
        task=child["id"],
        run=verdict["run"],
        agent=cfg["engineer"],
        role="engineer",
        key=key,
    )
    check(verdict == dict(stamp, decision="revise", reason=verdict["reason"]))
    check(read(slot / "inspected.json") == stamp)
    check(not any((slot / k).exists() for k in ("request.json", "result.json", "preview-2.json")))
    check(
        read(slot / "preview-1-result.json")
        == dict(dispatch=stamp, summary=dict(passed=False, error="Invalid execution scope"))
    )
    proposal = read(slot / "preview-1.json")
    check(proposal == dict(stamp, addition=proposal["addition"]))
    parsed = json.loads(proposal["addition"])
    check(len(proposal["addition"]) <= 14000)
    if scope.get("operation") == "add-module":
        check(source is None and len(parsed["after"]) >= 2000)
    else:
        check(parsed["document"].lstrip().startswith("<!--"))
    restricted(scope, source, parsed)
    run = dispatch.heartbeat(board, stamp["run"])
    check(
        run["status"] == "succeeded"
        and run["agentId"] == stamp["agent"]
        and run["issueId"] == child["id"]
        and run["companyId"] == cfg["company"]
    )
    matches = [
        row
        for row in board.call(ISSUES + child["id"] + "/comments")
        if row.get("authorAgentId") == stamp["agent"]
        and row.get("createdByRunId") == stamp["run"]
        and not row.get("deletedAt")
        and row["body"] == ec.decision_text(verdict)
    ]
    check(len(matches) == 1, "Missing engineer revision record")
    finish.save(
        host,
        folder / "engineering-return.json",
        dict(verdict, comment=matches[0]["id"], proposal=change.fingerprint(proposal)),
    )
    return proposal["addition"]


def implement(host, board, cfg, project, task, folder, rows, scope, request):
    home = folder / "signed"
    if not home.exists():
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            initial = Path(temp) / "prepared"
            initial.mkdir(mode=0o700)
            candidate.clone(cfg, initial / "candidate", scope["base"])
            finish.save(
                host,
                initial / "plan.json",
                dict(
                    source=request["message"],
                    scope=scope,
                    lead=read(folder / "lead.json"),
                ),
            )
            initial.rename(home)
    check(read(home / "plan.json")["scope"] == scope)
    if (folder / "engineer.json").exists():
        return read(folder / "engineer.json")
    repo = home / "candidate"
    brief = dict(
        mode="implementation",
        assignment=task["description"],
        revision=scope["base"],
        lead=read(folder / "lead.json")["reason"],
        trace=request["related"],
        acceptance=scope["acceptance"],
        files=scope["files"],
        anchor=scope["anchor"],
        source={name: (repo / name).read_text() for name in scope["references"]},
        instructions="You are the component engineer. Use inspect_assignment then run_assignment "
        "with addition equal to a single serialized JSON object with exactly four string fields. "
        "before is the exact anchor, after replaces that anchor including indentation. "
        "test is a complete new offline unittest module. document is a short human-readable Markdown "
        "design and test note with SPDX headers matching this repo, the use case, all assigned requirement IDs, "
        "test IDs, expected results and limitations. No URLs. Preserve interfaces. Keep the serialized "
        "object under 14000 characters. The host checks a failing control then a full passing suite. "
        "Review results before record_decision. Use a distinct corrected preview only after a recorded failure.",
    )
    if scope.get("operation") == "add-module":
        brief["instructions"] = brief["instructions"].replace(
            "before is the exact anchor, after replaces that anchor including indentation.",
            "Set before to the empty string and after to the entire new module with SPDX headers. "
            "Use a failing unittest assertion on the base, e.g. assertIsNotNone on find_spec "
            "inside setUp before importing the module. Avoid import errors at discovery.",
        )
    if (folder / "feedback.json").exists():
        feedback.revise_brief(brief, folder, scope, repo)
    elif (folder / "component-context.json").exists() or not any(
        folder.glob("assign-correction-engineer-*.json")
    ):
        pins = read(folder / "pins.json")
        sources = feedback.references(pins, scope, repo)
        finish.save(host, folder / "component-context.json", {p: pins["files"][p] for p in sources})
        brief.pop("source")
        brief["pages"] = [
            part
            for name, body in sources.items()
            for part in feedback.page_text(name + "\n" + body)
        ]
        check(1 <= len(brief["pages"]) <= 32)
        brief["instructions"] = (
            "Read every numbered source page with inspect_assignment(page=N). "
            "Cover the full assigned acceptance criteria at the offline boundary. "
            + brief["instructions"]
        )
    child, slot, key = dispatch.assign(
        host, board, cfg, task, "engineer", folder, brief, rows, correction=True
    )
    previous = None
    if (
        not brief.get("feedback")
        and child["status"] == "blocked"
        and (slot / "preview-1-result.json").exists()
    ):
        previous = child
        saved = saved_preview(
            host,
            board,
            cfg,
            folder,
            child,
            slot,
            key,
            scope,
            None
            if scope.get("operation") == "add-module"
            else (repo / scope["files"][0]).read_text(),
        )
        if "pages" in brief:
            ec.verify_review_pages(slot, read(slot / "inspected.json"), brief["pages"])
        brief.update(
            mode="implementation-recheck",
            previous=child["identifier"],
            savedProposal=saved,
            instructions="The earlier host rejected this proposal before running checks. "
            "Read every numbered page via inspect_assignment(page=N). Inspect savedProposal and "
            "call run_assignment without arguments to test the exact saved proposal first. "
            "Only after a recorded failure may you submit up to two distinct corrected additions. "
            "Verify a failing control and a passing suite before a pass.",
        )
        child, slot, key = dispatch.assign(
            host, board, cfg, task, "engineer", folder, brief, rows, correction=True
        )
    previews(host, board, cfg, project, task, folder, slot, child, key, scope)
    decision = dispatch.decision(board, cfg, "engineer", child, slot, key, folder)
    if decision:
        if "pages" in brief:
            ec.verify_review_pages(slot, read(slot / "inspected.json"), brief["pages"])
        finish.save(host, folder / "engineer.json", decision)
        if previous:
            check(not previous.get("executionRunId") and previous["status"] == "blocked")
            board.call(
                ISSUES + previous["id"],
                "PATCH",
                dict(
                    status="cancelled",
                    comment="Vision delivery automation · Superseded by "
                    + child["identifier"]
                    + " after the proposal validator repair. The initial revision decision remains in the history.",
                ),
            )
        return decision


def unsigned(host, board, cfg, project, task, folder, rows, seal, parent, refresh):
    """Review a pinned tree while DCO authority is pending. Never grant publication."""
    root = folder / "unsigned"
    root.mkdir(exist_ok=True, mode=0o700)
    for role in ("qa", "reviewer"):
        brief = dict(
            mode="unsigned",
            assignment=task["description"],
            revision=seal["tree"],
            base=seal["base"],
            patchSha256=seal["digest"],
            changed=seal["names"],
            evidence=read(folder / "engineer-result.json")["summary"],
            scope="Offline tree only. Verify original scope, failure, repair and valid behavior.",
        )
        if (parent / "delegated.json").exists():
            bound = read(parent / "delegated.json")["scope"]
            if bound.get("operation") == "add-module":
                brief["scope"] += " " + bound["acceptance"]
        if role == "reviewer":
            patch = seal["patch"]
            brief.update(
                qa=read(root / "qa-verdict.json"),
                checks=read(root / "qa-result.json")["summary"],
                pages=[patch[i : i + 7500] for i in range(0, len(patch), 7500)],
                instructions="Read every numbered page before your independent decision.",
            )
        else:
            brief["patch"] = seal["patch"]
        if folder != parent:
            brief.pop("patch", None)
            brief.update(
                feedback=feedback.history(folder),
                pages=feedback.page_text(seal["patch"]),
                instructions="Read every numbered patch page with inspect_assignment(page=N). "
                "Check the original acceptance criteria and every returned finding against this "
                "new tree. Explain the evidence for resolution or any remaining gap. "
                + (
                    "Run the offline suite yourself with run_assignment."
                    if role == "qa"
                    else "Independently review the entire patch and fresh QA evidence."
                ),
            )
        if (parent / "delegated.json").exists():
            feedback.review_sources(brief, bound, folder)
        child, slot, key = dispatch.assign(
            host, board, cfg, task, role, root, brief, rows, correction=True
        )
        if role == "qa" and (slot / "request.json").exists():
            stamp = read(slot / "request.json")
            check(
                stamp
                == read(slot / "inspected.json")
                == dict(
                    task=child["id"],
                    role=role,
                    agent=cfg[role],
                    run=stamp["run"],
                    key=key,
                )
            )
            dest = root / "qa-result.json"
            if not dest.exists():
                check(
                    ec.candidate_context(
                        cfg,
                        project,
                        task,
                        child,
                        dispatch.heartbeat(board, stamp["run"]),
                        read(slot / "input.json"),
                    )
                    == role
                )
                host.vd.journal(root, "verify", "started")
                export = folder / "export"
                check(candidate.manifest(export) == seal["files"])
                run = candidate.execute(cfg, export, ["tools/check.py"], 80, observe=True)
                log = (run.stdout + run.stderr).decode()
                passed = run.returncode == 0 and log.rstrip().endswith("\nOK")
                check(
                    (passed or (run.returncode == 1 and "FAILED (" in log))
                    and candidate.manifest(export) == seal["files"]
                )
                finish.save(
                    host,
                    dest,
                    dict(
                        dispatch=stamp,
                        summary=dict(
                            revision=seal["tree"],
                            passed=passed,
                            log=log,
                            sha256=digest(log.encode()),
                        ),
                    ),
                )
            finish.save(host, slot / "result.json", read(dest))
        verdict = dispatch.decision(board, cfg, role, child, slot, key, root, allow_revision=True)
        if not verdict:
            return "unsigned_" + role
        if role == "qa" and (slot / "request.json").exists():
            result = read(root / "qa-result.json")
            check(
                result == read(slot / "result.json")
                and result["summary"]["revision"] == seal["tree"]
                and (result["summary"]["passed"] is True or verdict["decision"] == "revise")
                and result["summary"]["sha256"] == digest(result["summary"]["log"].encode()),
                "Unverified QA result",
            )
        if "pages" in brief and verdict["decision"] == "pass":
            ec.verify_review_pages(slot, read(slot / "inspected.json"), brief["pages"])
        if verdict["decision"] == "revise":
            scope = read(parent / "delegated.json")["scope"]
            return feedback.record(host, board, task, parent, folder, scope, seal, verdict, refresh)
        finish.save(host, root / (role + "-verdict.json"), verdict)
    body = (
        "## Pre-commit review\n\nTree `"
        + seal["tree"]
        + "`. DCO authority is pending. No commit or publication.\n\n"
    )
    for role in ("qa", "reviewer"):
        row = read(root / (role + "-verdict.json"))
        body += (
            "### ["
            + row["identifier"]
            + "]("
            + docs.issue_link(row["identifier"])
            + "#comment-"
            + row["comment"]
            + ")\n\n"
            + row["reason"]
            + "\n\n"
        )
    body += "~~~\n" + read(root / "qa-result.json")["summary"]["log"] + "\n~~~"
    if folder != parent:
        body += feedback.report(folder)
        feedback.close_findings(host, board, cfg, task, folder)
    finish.document(
        host,
        board,
        task,
        parent / "unsigned",
        "precommit-review",
        "Pre-commit review",
        body,
    )
    return "await_authority"


def signed(host, board, cfg, task, folder, scope, seal, authority, refresh):
    work = feedback.current(folder)
    home = work / "signed"
    check(
        authority["owner"] == cfg["owner"]
        and authority["signer"] == candidate.SIGNER
        and authority["scope"] == change.fingerprint(scope)
        and ("tree" not in authority or authority["tree"] == seal["tree"])
        and authority["rightToSubmit"] is True
        and authority["authorizeSignoff"] is True,
        "Unconfirmed contribution authority",
    )
    consent = dict(
        kind="sign",
        answer="accepted",
        channel="delegated",
        proof=authority,
        subject=scope["subject"],
        rationale=scope["rationale"],
        tree=seal["tree"],
        task=task["id"],
    )
    finish.save(host, home / "signing-authority.json", consent)
    if not (home / "commit.json").exists():
        refresh()
    head = candidate.commit(host, home, seal, task, consent)
    fast = home / "fast.json"
    if not fast.exists():
        host.vd.journal(home, "fast-run", "started")
        candidate.clone(cfg, home / "base", seal["base"])
        tests = dict(
            base=candidate.suite(cfg, home / "base", seal["base"]),
            candidate=candidate.suite(cfg, home / "candidate", head),
        )
        finish.save(host, fast, tests)
    tests = read(fast)
    check(
        tests["base"]["revision"] == seal["base"]
        and tests["candidate"]["revision"] == head
        and tests["candidate"]["tests"] > tests["base"]["tests"]
    )
    tests["regression"] = read(work / "engineer-result.json")["summary"]
    if work != folder:
        tests["resolvedFindings"] = feedback.history(work)
    verified = finish.reviewed(
        host, board, cfg, task, home, head, seal, tests, task["identifier"].lower()
    )
    if not verified:
        return "signed_verification"
    check(verified["head"] == verified["tests"]["qa"]["revision"] == head)
    if not (home / "push.json").exists():
        refresh()
    check(scope["limit"] == "draft" and scope["draftAuthorized"] is True)
    grant = dict(
        kind="publish",
        answer="accepted",
        channel="delegated",
        task=task["id"],
        head=head,
        scope=change.fingerprint(scope),
        description=scope["summary"],
    )
    finish.save(host, home / "publication-authority.json", grant)
    pr = finish.publication(host, task, home, verified, grant, read(folder / "pins.json"))
    links = dict(verified["links"], pr=pr["url"])
    comment = (
        "Verified "
        + head
        + " · "
        + finish.link_text(verified)
        + " · [Draft PR]("
        + pr["url"]
        + "). QA and independent review passed on this commit. Offline only. No merge or deployment."
    )
    finish.save(host, folder / "completion.json", dict(head=head, links=links, comment=comment))
    host.transition(board, task, "done", comment, home)
    return "await_coordinator"


def review_interruption(board, cfg, task, folder):
    """Recognize only a lost review path caused by consuming this owner's DCO."""
    import project_workflow as workflow

    action = task.get("activeRecoveryAction") or {}
    evidence = action.get("evidence") or {}
    saved = read(folder / "unsigned/decision.json")
    check(
        task["status"] == "blocked"
        and not task.get("executionPolicy")
        and not task.get("blockedBy")
        and not task.get("executionRunId")
        and not task.get("checkoutRunId")
        and not action.get("recoveryIssueId")
        and action.get("status") == "active"
        and action.get("kind") == "missing_disposition"
        and action.get("cause") == "issue_review_path_lost"
        and action.get("sourceIssueId") == task["id"] == folder.name
        and action.get("companyId") == cfg["company"] == task["companyId"]
        and action.get("returnOwnerAgentId") == task["assigneeAgentId"] == cfg["lead"]
        and evidence.get("previousStatus") == "in_review"
        and evidence.get("consumedPathRef") == saved["interaction"]
        and saved["kind"] == "workflow"
        and saved["action"] == "sign"
        and (folder / "unsigned/paused-monitor.json").is_file()
        and (folder / "unsigned/precommit-review/document.json").is_file()
        and (folder / "engineer.json").is_file()
        and (folder / "signed/patch.json").is_file()
        and not (folder / "signed/commit.json").exists(),
        "Unrelated review recovery",
    )
    run = dispatch.heartbeat(board, str(UUID(evidence["correctiveRunId"])))
    ctx = run["contextSnapshot"]
    check(
        run["id"] == evidence["correctiveRunId"]
        and run["status"] == "succeeded"
        and run["companyId"] == cfg["company"]
        and run["issueId"] == task["id"]
        and run["agentId"] == cfg["lead"]
        and ctx.get("wakeReason") == "issue_review_path_lost"
        and ctx.get("reviewPathConsumedRef") == saved["interaction"],
        "Unrelated corrective run",
    )
    owner = workflow.resolve(board, dict(cfg, parent=task["id"]), saved)
    check(
        owner["kind"] == "sign"
        and owner["interaction"] == saved["interaction"]
        and owner["answer"] in ("accepted", "rejected"),
        "Missing contribution decision",
    )
    return dict(
        action=action["id"],
        interaction=saved["interaction"],
        run=run["id"],
        answer=owner["answer"],
    )


def advance(host, board, cfg, project, task, folder, rows, request, draft, *, precommit_only=False):
    import vision_workflow as delivery

    record = read(folder / "delegated.json")
    scope = record["scope"]
    root = location(host, scope["clientRequestId"])
    pins = read(folder / "pins.json")
    check(
        record == read(root / "bound.json")
        and scope == read(root / "scope.json")
        and task["id"] == record["parent"] == folder.name
        and record["source"] == request["message"]
        and record["inputs"] == change.fingerprint(pins)
        and cfg["owner"] == board.user == scope["owner"] == project["decisionOwnerUserId"]
    )
    import vision_recheck

    if task.get("executionRunId") or task.get("checkoutRunId"):
        return "await_parent_idle"
    recovering = task["status"] == "blocked" and (folder / "unsigned/paused-monitor.json").is_file()
    if recovering:
        recovery = review_interruption(board, cfg, task, folder)
        finish.save(host, folder / "unsigned/recovery.json", recovery)
    elif task["status"] == "blocked":
        check(not (folder / "signed").exists(), "Do not replace an active implementation")
        vision_recheck.schedule(host, board, task, folder, delegated=True)
        return "engineering"
    else:
        check(task["status"] in ("in_review", "backlog") and not task.get("activeRecoveryAction"))

    def refresh():
        check(
            delivery.sources(host, cfg, draft, project, scope["component"])[0] == pins,
            "Git baseline, open work or specification changed",
        )

    if task["status"] == "backlog":
        finish.document(
            host,
            board,
            task,
            folder,
            "offline-scope",
            "Offline change and acceptance criteria",
            "## Offline bug fix\n\n"
            + scope["summary"]
            + "\n\n"
            + scope["acceptance"]
            + "\n\n"
            + (
                "## Registered scope\n\n"
                + "\n".join("- " + name for name in scope["files"])
                + "\n\nSource selection · "
                + scope["target"]
                + " at "
                + scope["base"]
                + "\n\n"
                if "target" in scope
                else ""
            )
            + "## Project scope review\n\n"
            + read(folder / "lead.json")["reason"]
            + "\n\nThis separate delegation covers the component change, offline verification, QA and independent review. "
            "DCO requires its own authority. Only a verified draft PR is in scope. No native approval is recorded.",
        )
        vision_recheck.schedule(host, board, task, folder, delegated=True)
        return "engineering"
    work = feedback.current(folder)
    engineer = implement(host, board, cfg, project, task, work, rows, scope, request)
    if not engineer:
        return "engineering"
    seal = candidate.seal_export(host, work / "export", work)
    check(sorted(scope["files"]) == seal["names"])
    summary = read(work / "engineer-result.json")["summary"]
    check(summary["passed"] and summary["files"] == {k: seal["files"][k] for k in seal["names"]})
    authority = root / "dco.json"
    if not (folder / "unsigned/precommit-review/document.json").exists() and (
        not authority.exists() or (folder / "unsigned").exists()
    ):
        state = unsigned(host, board, cfg, project, task, work, rows, seal, folder, refresh)
        if state != "await_authority":
            return state
    if precommit_only:
        check(
            not authority.exists()
            and (folder / "unsigned/precommit-review/document.json").is_file()
        )
        return "await_authority"
    if not authority.exists():
        state = contribution(host, board, cfg, task, folder, scope, seal, authority)
        if state != "signed_verification":
            return state
    if (folder / "unsigned/decision.json").exists():
        import project_workflow as workflow

        owner = workflow.resolve(
            board, dict(cfg, parent=task["id"]), read(folder / "unsigned/decision.json")
        )
        check(
            owner["answer"] == "accepted"
            and read(authority).get("decision") == owner
            and read(authority).get("tree") == seal["tree"]
        )
        if not (folder / "monitor-after-dco.json").is_file():
            refresh()
            resume_monitor(host, board, task, folder)
            return "signed_verification"
        check(
            task["status"] == "in_review" and (task.get("executionPolicy") or {}).get("monitor"),
            "Unconfirmed verification monitor",
        )
    return signed(host, board, cfg, task, folder, scope, seal, read(authority), refresh)


def monitor_window(folder, minutes):
    now = datetime.now(timezone.utc)

    def future(delay):
        return (
            (now + timedelta(minutes=delay))
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )

    monitor = read(folder / "monitor.json")
    check(monitor["externalRef"] == folder.name and monitor["scheduledBy"] == "board")
    return dict(monitor, nextCheckAt=future(minutes), timeoutAt=future(minutes * 2))


def owner_monitor(host, board, task, folder):
    """Keep a scheduled path throughout a human wait. Renew only near expiry."""
    path = folder / "unsigned/owner-monitor.json"
    check(task["status"] == "in_review" and task["id"] == folder.name)
    if path.exists():
        deadline = datetime.fromisoformat(read(path)["nextCheckAt"])
        if deadline > datetime.now(timezone.utc) + timedelta(hours=1):
            return
    monitor = monitor_window(folder, 24 * 60)
    monitor["notes"] = (
        "Waiting for the contribution decision. The worker checks the original decision and preserves the candidate. Do not duplicate the request."
    )
    previous = read(path) if path.exists() else read(folder / "monitor.json")
    key = "owner-monitor-" + change.fingerprint(previous)[:16]
    host.vd.journal(path.parent, key, "started")
    host.write(path, monitor)
    board.call(ISSUES + task["id"], "PATCH", dict(executionPolicy=dict(monitor=monitor)))


def resume_monitor(host, board, task, folder):
    """Set a maintained review path and status in one Board operation."""
    check(task["id"] == folder.name)
    blocked = task["status"] == "blocked"
    if blocked:
        action = task["activeRecoveryAction"]
        proof = read(folder / "unsigned/recovery.json")
        check(
            proof["answer"] == "accepted"
            and proof["action"] == action["id"]
            and proof["interaction"] == action["evidence"]["consumedPathRef"]
        )
    fresh = board.call(ISSUES + task["id"])
    check(
        all(
            fresh.get(k) == task.get(k)
            for k in (
                "updatedAt",
                "status",
                "assigneeAgentId",
                "projectId",
                "executionPolicy",
                "executionState",
                "activeRecoveryAction",
                "executionRunId",
                "checkoutRunId",
                "blockedBy",
            )
        ),
        "Review context changed before resumption",
    )
    monitor = monitor_window(folder, 15)
    finish.save(host, folder / "monitor-after-dco.json", monitor)
    host.vd.journal(folder, "restart-offline-monitor", "started")
    body = dict(executionPolicy=dict(monitor=monitor))
    if blocked:
        body.update(
            status="in_review",
            comment="Vision delivery automation · Restoring offline verification after the recorded contribution decision. The approved change is unchanged. No new sign-off is requested.",
        )
    board.call(ISSUES + task["id"], "PATCH", body)


def complete_reply(text, receipt, issue):
    return issue in text and all("](" + link + ")" in text for link in receipt["links"].values())


def follow_up(host, board, cfg, task, folder, receipt, original):
    """One explicit, idempotent automation receipt if a native reply lacked links."""
    path = ISSUES + cfg["chat"]
    chat = board.call(path)
    check(
        chat["conversationAgentId"] == cfg["agent"] == chat["assigneeAgentId"]
        and chat["companyId"] == cfg["company"]
        and chat["conversationUserId"] == board.user == cfg["owner"]
    )
    evidence = change.completion_result(lambda url: board.call("/api/" + url), cfg, task["id"])
    home = feedback.current(folder) / "signed"
    check(
        evidence
        and evidence["revision"] == receipt["head"] == read(home / "verified.json")["head"]
        and evidence["links"] == receipt["links"]
        and evidence["reportRevision"]
        == read(home / "verification-report/document.json")["revision"]
        and evidence["logRevision"] == read(home / "verification-log/document.json")["revision"]
        and read(home / "published.json")["url"] == receipt["links"]["pr"],
        "Completion evidence changed",
    )
    ticket = str(uuid5(UUID(task["id"]), cfg["chat"] + receipt["head"] + "-completion"))
    issue = task["identifier"]
    count = str(evidence["count"])
    body = (
        f"Vision delivery automation · [{issue}]({evidence['url']}) · Done\n\n"
        f"The signed revision passed {count}/{count} offline tests. "
        + receipt["comment"]
        + "\n\nCoordinator, return this verified result in "
        + evidence.get("replyLanguage", "English")
        + " with the task, test count, QA and independent review outcome, "
        "and the exact Markdown links to the verification report, runner log and draft PR. "
        "Status only. No new work, approvals, or deployment."
    )
    messages = board.call(path + "/comments")
    matches = [m for m in messages if m.get("clientRequestId") == ticket]
    if not matches:
        if chat.get("executionRunId") or chat.get("conversationState") != "waiting":
            return "await_coordinator"
        host.vd.journal(folder, "notify-completion", "started")
        matches = [board.call(path + "/comments", "POST", dict(body=body, clientRequestId=ticket))]
    (ack,) = matches
    check(
        ack["issueId"] == cfg["chat"]
        and ack["authorUserId"] == board.user
        and not ack.get("deletedAt")
        and ack["body"] == body
        and ack["clientRequestId"] == ticket
    )
    finish.save(
        host,
        folder / "completion-notice.json",
        dict(id=ack["id"], ticket=ticket, original=original["id"]),
    )
    for reply in messages:
        if (
            reply.get("authorAgentId") != cfg["agent"]
            or reply.get("deletedAt")
            or not reply.get("createdByRunId")
            or reply["createdAt"] <= ack["createdAt"]
        ):
            continue
        run = dispatch.heartbeat(board, reply["createdByRunId"])
        ctx = run["contextSnapshot"]
        if ack["id"] not in (
            ctx.get("commentId"),
            ctx.get("wakeCommentId"),
            *ctx.get("wakeCommentIds", []),
        ):
            continue
        if run["status"] in ("running", "queued"):
            return "await_coordinator"
        check(
            run["status"] == "succeeded"
            and run["agentId"] == cfg["agent"]
            and run["companyId"] == cfg["company"]
            and run["id"] == reply["createdByRunId"]
            and ctx["issueId"] == reply["issueId"] == cfg["chat"]
            and complete_reply(reply["body"], receipt, issue),
            "Incomplete coordinator receipt",
        )
        finish.save(
            host,
            folder / "returned.json",
            dict(
                run=run["id"],
                comment=reply["id"],
                links=receipt["links"],
                notice=ack["id"],
                original=original["id"],
            ),
        )
        return "returned"
    return "await_coordinator"


def returned(host, board, cfg, task, folder):
    """Only acknowledge a completed coordinator run on the original issue."""
    receipt = read(folder / "completion.json")
    check(task["status"] == "done" and task["originIssueId"] == cfg["chat"])
    for msg in board.call(ISSUES + cfg["chat"] + "/comments"):
        if (
            msg.get("authorAgentId") != cfg["agent"]
            or msg.get("deletedAt")
            or not msg.get("createdByRunId")
            or msg["createdAt"] < task["completedAt"]
        ):
            continue
        run = dispatch.heartbeat(board, msg["createdByRunId"])
        ctx = run["contextSnapshot"]
        if not any(r["id"] == task["id"] for r in ctx.get("chatCompletionUpdates", [])):
            continue
        if run["status"] != "succeeded":
            return "await_coordinator"
        check(
            ctx["issueId"] == cfg["chat"] == msg["issueId"]
            and run["agentId"] == cfg["agent"]
            and run["companyId"] == cfg["company"]
            and ctx["wakeReason"] == "chat_task_completed"
        )
        if not complete_reply(msg["body"], receipt, task["identifier"]):
            return follow_up(host, board, cfg, task, folder, receipt, msg)
        finish.save(
            host,
            folder / "returned.json",
            dict(run=run["id"], comment=msg["id"], links=receipt["links"]),
        )
        return "returned"
    return "await_coordinator"


def contribution(host, board, cfg, task, folder, scope, seal, authority):
    """Offer one exact human DCO decision. Never consume a workflow stage confirmation."""
    import project_workflow as wf

    home = folder / "unsigned"
    key = "contribution-" + seal["digest"][:12]
    body = (
        "## Contribution authority\n\n"
        "The proposed change passed [offline QA and independent review]("
        + docs.document_link(task, "precommit-review")
        + ").\n\n"
        "Confirm only if you have the right to submit this exact change and authorize the following sign-off.\n\n"
        "Signed-off-by: " + candidate.SIGNER + "\n\n"
        "With this authority the worker will commit, repeat the checks and independent review on the commit, "
        "and open the previously requested draft PR if all checks pass. Keep local stops submission. No merge or deployment.\n\n"
        "Base "
        + seal["base"]
        + " · Tree "
        + seal["tree"]
        + "\n\n~~~~~~diff\n"
        + seal["patch"]
        + "\n~~~~~~"
    )
    link = finish.document(host, board, task, home, key, "Contribution and DCO", body)
    pin = read(home / key / "document.json")
    target = dict(
        type="issue_document",
        issueId=task["id"],
        key=key,
        documentId=pin["document"],
        revisionId=pin["revision"],
    )
    state = dict(title="Contribution and DCO", question=key, packet=dict(kind="sign"))
    card = wf.decision(task, state, target, cfg["owner"], link)
    path = ISSUES + task["id"] + "/interactions"
    items = board.call(path)
    event = card["idempotencyKey"]
    check(not any(i["status"] == "pending" and i.get("idempotencyKey") != event for i in items))
    if not any(i.get("idempotencyKey") == event for i in items):
        check(not (home / "decision.json").exists(), "Recorded owner decision missing")
        host.vd.journal(home, "ask-contribution", "started")
        board.call(path, "POST", card)
        items = board.call(path)
    (item,) = [i for i in items if i.get("idempotencyKey") == event]
    wf.validate_card(item, card)
    saved = dict(
        kind="workflow",
        stage=wf.BUILD,
        action="sign",
        question=key,
        card=card,
        interaction=item["id"],
        document=pin,
        target=target,
    )
    finish.save(host, home / "decision.json", saved)
    if item["status"] == "pending":
        owner_monitor(host, board, task, folder)
        return "await_authority"
    owner = wf.resolve(board, dict(cfg, parent=task["id"]), saved)
    finish.save(host, home / "decision-result.json", owner)
    if owner["answer"] != "accepted":
        return "kept_local"
    finish.save(
        host,
        authority,
        dict(
            owner=owner["owner"],
            signer=candidate.SIGNER,
            scope=change.fingerprint(scope),
            rightToSubmit=True,
            authorizeSignoff=True,
            tree=seal["tree"],
            decision=owner,
        ),
    )
    return "signed_verification"
