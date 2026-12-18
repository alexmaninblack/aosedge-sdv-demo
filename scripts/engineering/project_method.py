# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Delegate a bounded offline Unit method. Never grant a command or plan approval."""

from pathlib import Path
import re
import shlex
from uuid import UUID

import project_candidate as candidate
import project_finish as finish
import project_stages as stages
import project_workflow as wf
import vision_dispatch as dispatch
import vision_execution as ec
from vision_execution import check, digest, read

PLAN = "code-generation-plan.md"
TESTS = "unit-test-instructions.md"
METHOD = "unit-method"
TURN = "method-turn"


def supported(packet):
    """Only hand off a deferred Unit file selection, never a change to the test contract."""
    text = packet["artifacts"].get(TESTS, "")
    return (
        packet["stage"] == wf.CODE
        and packet["kind"] == "implementation"
        and "Unit-scoped command" in text
        and "explicit" in text
        and "deferred" in text
        and "unittest" in text
    )


def readiness(state):
    packet = state["packet"]
    text = packet.get("questionText", "").lower()
    return (
        state["stage"] == wf.CODE
        and packet["kind"] == "question"
        and "verification readiness" in text
        and "check.py" in text
        and "unit-only" in text
        and "whole" in text
        and not any(
            w in text
            for w in ("waive", "reduce coverage", "change requirement", "deployment", "hardware")
        )
    )


def baseline(scope, folder):
    """Anchor requirements and all acceptance criteria to reviewed upstream files."""
    (reqs,) = folder.glob("user-stories-*/approved-files.json")
    (stories,) = reqs.parent.glob("gate-*/fingerprints.json")
    files = read(reqs)
    files.update({"inception/user-stories/" + n: v for n, v in read(stories).items()})
    story = "inception/user-stories/stories.md"
    check(story in files and "inception/requirements-analysis/requirements.md" in files)
    for name, pin in files.items():
        path = scope / name
        check(
            path.is_relative_to(scope)
            and path.resolve() == path
            and digest(path.read_bytes()) == pin,
            "Approved requirements or acceptance evidence changed",
        )
    ids = sorted(set(re.findall(r"\bAC\d+\.\d+\.\d+\b", (scope / story).read_text())))
    check(
        ids and ids == sorted(read(stories.parent / "coverage.json")["criteria"]),
        "Acceptance criteria changed",
    )
    return dict(files=wf.fingerprint(files), criteria=ids)


def targets(task, packet, pins):
    plan = packet["artifacts"][PLAN]
    check(
        supported(packet) and not candidate.plan_conflicts(pins, task, plan),
        "Unit method requires a scoped implementation plan",
    )
    steps = re.split(r"^## Ordered implementation steps\s*$", plan, flags=re.M | re.I)[1]
    steps = re.split(r"^#{1,2} ", steps, flags=re.M)[0]
    prefix = "changes/" + task["identifier"].lower() + "/candidate/"
    names = sorted(
        {
            n.removeprefix(prefix)
            for n in re.findall(r"`([^`\n]+\.py)`", steps)
            if n.removeprefix(prefix).startswith("tests/test_")
        }
    )
    check(names and all(re.fullmatch(r"tests/test_[a-zA-Z0-9_]+\.py", n) for n in names))
    return names


def command(cfg, task, files, method):
    """Construct exact unittest argv from a closed set, without accepting agent shell input."""
    name = task["identifier"].lower()
    check(re.fullmatch(r"[a-z]+-\d+", name) and re.fullmatch(r"/[\w.@/-]+", cfg["python"]))
    check(
        method in ec.UNIT_METHODS
        and files
        and files == sorted(set(files))
        and all(re.fullmatch(r"tests/test_[a-zA-Z0-9_]+\.py", f) for f in files)
    )
    # No discovery, network, dependency installation or workspace-wide writes.
    launcher = (
        "import os,sys,tempfile,unittest;"
        "os.chdir(sys.argv.pop(1));"
        "sys.path[:0]=[os.path.abspath(p) for p in ('tests','common','apps/assessment','apps/perception')];"
        "d=tempfile.TemporaryDirectory(dir=os.getcwd());"
        "tempfile.tempdir=d.name;os.environ.update(TMPDIR=d.name,TEMP=d.name,TMP=d.name);"
        + ("os.chdir('tests');" if method == "explicit-files" else "")
        + "r=unittest.main(module=None,exit=False).result;d.cleanup();"
        "sys.exit(0 if r.testsRun and r.wasSuccessful() and not r.skipped else 1)"
    )
    launcher = launcher.replace("'", '"')
    inputs = [Path(n).name if method == "explicit-files" else Path(n).stem for n in files]
    line = shlex.join(
        [cfg["python"], "-I", "-B", "-c", launcher, "changes/" + name + "/candidate", *inputs]
    )
    check(line.isascii() and len(line) <= 1024)
    return line


def scope_record(scope, folder, task, packet):
    basis = baseline(scope, folder)
    check(
        set(basis["criteria"])
        == set(re.findall(r"\bAC\d+\.\d+\.\d+\b", packet["artifacts"][PLAN])),
        "Missing acceptance mapping in plan",
    )
    return dict(
        parent=task["id"],
        intent=scope.name,
        unit=wf.unit_name(scope),
        baseline=basis,
        plan=digest(packet["artifacts"][PLAN].encode()),
        instructions=digest(packet["artifacts"][TESTS].encode()),
        files=targets(task, packet, read(folder / "pins.json")),
        pins=wf.fingerprint(read(folder / "pins.json")),
    )


def perform(host, board, cfg, task, child, role, slot, key, home, summary):
    """Answer only the assigned specialist's static method check. Never run candidate code."""
    if not (slot / "request.json").exists():
        return
    req = read(slot / "request.json")
    check(
        req
        == read(slot / "inspected.json")
        == dict(task=child["id"], run=req["run"], agent=cfg[role], role=role, key=key)
    )
    receipt = home / (role + "-result.json")
    if not receipt.exists():
        project = board.call("/api/projects/" + cfg["project"])
        check(
            ec.candidate_context(
                cfg,
                project,
                task,
                child,
                dispatch.heartbeat(board, req["run"]),
                read(slot / "input.json"),
            )
            == role
        )
        finish.save(host, receipt, dict(dispatch=req, summary=summary))
    check(read(receipt) == dict(dispatch=req, summary=summary))
    finish.save(host, slot / "result.json", read(receipt))


def select(host, board, cfg, task, folder, scope, packet, approval):
    """Two distinct authenticated roles must agree on one method for the approved inputs."""
    check(
        approval["answer"] == "accepted"
        and approval["kind"] == "implementation"
        and approval["target"]["issueId"] == task["id"]
        and approval["owner"] == board.user == cfg["owner"]
    )
    info = scope_record(scope, folder, task, packet)
    paths = info["files"]
    export = candidate.work(scope, task)
    check(
        candidate.manifest(export) == candidate.manifest(folder / "signed/candidate")
        and not (scope / wf.COMMAND).exists(),
        "Inspect changed candidate or existing command",
    )
    home = folder / METHOD
    home.mkdir(mode=0o700, exist_ok=True)
    check(home.resolve() == home)
    finish.save(host, home / "scope.json", info)
    methods = {m: command(cfg, task, paths, m) for m in ec.UNIT_METHODS}
    proof = dict(
        passed=True,
        operation="Static check of test selection only. No tests ran.",
        files=paths,
        methods=methods,
        existing=[n for n in paths if (export / n).is_file()],
        planned=[n for n in paths if not (export / n).is_file()],
        acceptanceCriteria=len(info["baseline"]["criteria"]),
        constraints="Both use Python unittest with explicit planned inputs, isolated imports, no bytecode, "
        "temporary storage inside the candidate, no discovery. Missing modules, skips, "
        "empty suite and failures must fail. This is not a filesystem sandbox.",
    )
    roles = {}
    rows = board.call("/api/companies/" + cfg["company"] + "/issues?projectId=" + cfg["project"])
    for role in ("engineer", "qa"):
        brief = dict(
            assignment=task["description"],
            revision=approval["target"]["revisionId"],
            scope=info,
            section=packet["artifacts"][TESTS].split("## Component unit-test inventory")[0][:2450],
            limits="Only choose the deferred Unit test selector. Preserve every planned test, "
            "acceptance criterion, integration test, later full regression and any separate "
            "paired comparison. No changes to the plan, product, thresholds or test obligations. "
            "The host suggestion discovers unrelated tests. This is not permission to run tests.",
            alternatives="named-modules keeps the candidate as cwd. explicit-files uses the tests "
            "directory as cwd. Both name all planned test modules. Record the chosen method "
            "using the method field on record_decision. No arbitrary commands.",
        )
        if role == "qa":
            brief["engineering"] = roles["engineer"]
        child, slot, key = dispatch.assign(
            host, board, cfg, task, role, home, brief, rows, method=True
        )
        perform(host, board, cfg, task, child, role, slot, key, home, proof)
        result = dispatch.decision(board, cfg, role, child, slot, key, home)
        if not result:
            return "await_method_" + role
        roles[role] = finish.save(host, home / (role + "-verdict.json"), result)
    engineer, qa = roles["engineer"], roles["qa"]
    check(
        engineer["agent"] != qa["agent"]
        and engineer["run"] != qa["run"]
        and engineer["method"] == qa["method"],
        "Engineering and QA disagree on Unit verification",
    )
    return finish.save(
        host,
        home / "selection.json",
        dict(
            roles=roles,
            scope=wf.fingerprint(info),
            approval=approval["interaction"],
            method=qa["method"],
            command=methods[qa["method"]],
        ),
    )


def pinned(cfg, task, folder, scope):
    home = folder / METHOD
    info = read(home / "scope.json")
    decision = read(home / "selection.json")
    check(
        info["parent"] == task["id"]
        and info["intent"] == scope.name
        and info["baseline"] == baseline(scope, folder)
        and info["pins"] == wf.fingerprint(read(folder / "pins.json"))
        and decision["scope"] == wf.fingerprint(info)
    )
    for role in ("engineer", "qa"):
        d = read(home / (role + "-verdict.json"))
        check(
            d == decision["roles"][role]
            and d["method"] == decision["method"]
            and d["decision"] == "pass"
            and cfg[role] == d["agent"]
        )
    check(cfg["engineer"] != cfg["qa"])
    check(decision["command"] == command(cfg, task, info["files"], decision["method"]))
    return decision


def proposed(cfg, task, folder, scope):
    if (folder / METHOD / "selection.json").exists():
        return pinned(cfg, task, folder, scope)["command"]
    return candidate.command(cfg, task)


def check_proposal(cfg, task, folder, scope, state):
    """Recheck the joint decision before publication and again at the actual owner reply."""
    packet = state["packet"]
    check(
        packet["kind"] == "command" and packet["command"] == proposed(cfg, task, folder, scope),
        "Inspect the proposed verification command",
    )
    if not (folder / METHOD / "selection.json").exists():
        return
    info = read(folder / METHOD / "scope.json")
    check(
        digest(packet["artifacts"][PLAN].encode()) == info["plan"]
        and digest(packet["artifacts"][TESTS].encode()) == info["instructions"]
        and info["unit"] == wf.unit_name(scope),
        "Plan or verification obligations changed after method selection",
    )
    (event,) = [
        e
        for e in stages.events(scope)
        if e.get("Question Id") == state["question"] and e["Event"] == "DECISION_RECORDED"
    ]
    check(
        event["Question Type"] == "verification-command"
        and event["Question Chat"] == state["thread"]
        and event["Command SHA-256"] == digest(packet["command"].encode()),
        "Verification command does not match the native decision",
    )
    check(
        candidate.manifest(candidate.work(scope, task))
        == candidate.manifest(folder / "signed/candidate"),
        "Inspect candidate changes before authorizing a Unit command",
    )


def report(task, decision, info):
    parts = [
        "## Unit verification method",
        "Engineering and QA selected **"
        + decision["method"]
        + "** for the approved Unit. The plan and all "
        + str(len(info["baseline"]["criteria"]))
        + " acceptance criteria are unchanged. This is a technical decision only. No tests have run.",
    ]
    for role in ("engineer", "qa"):
        d = decision["roles"][role]
        parts.append(
            "["
            + ("Engineering" if role == "engineer" else "QA")
            + " decision]("
            + wf.docs.issue_link(d["identifier"])
            + "#comment-"
            + str(UUID(d["comment"]))
            + ")\n\n"
            + d["reason"]
        )
    parts.append("### Planned test files\n\n" + "\n".join("- `" + x + "`" for x in info["files"]))
    parts.append(
        "The command uses explicit unittest inputs and candidate-local temporary storage. "
        "It excludes the separate full regression and performance comparison. "
        "Both remain required. Only the exact command awaits owner permission."
    )
    return "\n\n".join(parts)


def instructions(decision):
    return (
        "Engineering selected " + decision["method"] + " and independent QA concurred. "
        "The approved test instructions explicitly defer choosing the Unit command. "
        "Use this exact proposal for that open field, preserving the approved plan, "
        "test instructions, requirements, all acceptance criteria, exclusions, later regression "
        "and separate comparison. It is an offline unittest selection, not a plan revision. "
        "No agent has approved a command. Keep the existing plan approval. "
        "Ask the actual owner for verification-command approval through the installed "
        "checkpoint protocol before any product writes or tests. Use the exact single "
        "line below in verification-command.txt and log the native verification-command "
        "decision without --unit or --single. Command permission applies to the whole "
        "intent. Stop at this decision. Never run or approve the proposed command now.\n"
        + decision["command"]
        + "\n"
    )


def continue_method(host, board, cfg, task, folder, scope, run, saved, answer, state, fresh):
    """Resolve the technical question once, preserving the previous human decision."""
    plan = read(wf.prior(folder, saved) / "next/packet.json")
    check(plan["question"] == saved["question"] and supported(plan))
    for name in (PLAN, TESTS):
        check(
            state["packet"]["artifacts"][name] == plan["artifacts"][name],
            "Approved plan or test instructions changed",
        )
    decision = select(host, board, cfg, task, folder, scope, plan, answer)
    if isinstance(decision, str):
        return decision
    check(decision == pinned(cfg, task, folder, scope))
    finish.confirm_refs(folder, fresh())
    check(
        wf.snapshot(scope, run) == state
        and read(folder / "checkpoint.json") == saved
        and wf.resolve(board, cfg, saved) == answer
        and (scope.parent / "active-intent").read_text().strip() == scope.name
    )
    history = stages.events(scope)
    check(wf.fingerprint(history) == state["packet"]["audit"])
    start = dict(
        stage=wf.CODE,
        target=wf.CODE,
        unit=wf.unit_name(scope),
        intent=scope.name,
        question=state["question"],
        events=len(history),
        thread=state["thread"],
        history=wf.fingerprint(history),
    )
    answer_text = (
        "Use the planned Unit scope with "
        + decision["method"]
        + ". Keep all approved obligations unchanged."
    )
    record = dict(
        kind="method",
        answer="delegated",
        interaction=saved["interaction"],
        reason=answer_text,
        decision=wf.fingerprint(decision),
        role="engineering-and-qa",
    )
    text = (
        "Technical response to question " + state["question"] + " in " + scope.name + ". "
        "The operator has delegated selection of the test method to Engineering and QA "
        "within the unchanged approved scope. This response is from the two specialists. "
        "It is not a new Board approval or a request to edit any approved document. "
        "Use the Other response to the pending readiness question. Record its exact "
        "technical answer once with aidlc engine log answer for code-generation, unit "
        + start["unit"]
        + " and details exactly as follows, without quotation marks:\n"
        + answer_text
        + "\nDo not repeat Plan Approval or replay a prior decision. "
        + wf.SCOPE
        + instructions(decision)
    )
    finish.save(host, run / "method-question.json", state["packet"])
    stages.dispatch(
        host, read(host.HERE / "decision-route.json"), scope, run / TURN, task, start, record, text
    )
    return "await_native_stage"


def completed(cfg, task, folder, scope, run, saved):
    """Accept only a separate technical reply, never a new approval."""
    sub = run / TURN
    record = read(sub / "owner.json")
    start = read(sub / "start.json")
    decision = pinned(cfg, task, folder, scope)
    check(
        record["kind"] == "method"
        and record["answer"] == "delegated"
        and record["interaction"] == saved["interaction"] == decision["approval"]
        and record["decision"] == wf.fingerprint(decision)
        and start["question"] == read(run / "method-question.json")["question"]
        and start["thread"] == read(run / "start.json")["thread"]
    )
    events = wf.validate_turn(scope, sub, record)
    answers = [e for e in events if e["Event"] == "QUESTION_ANSWERED"]
    check(
        len(answers) == 1
        and answers[0].get("Details") == record["reason"]
        and answers[0].get("Stage") == wf.CODE
        and answers[0].get("Unit") == start["unit"]
        and not any(
            e["Event"]
            in (
                "PLAN_APPROVAL_RECORDED",
                "STAGE_STARTED",
                "UNIT_STARTED",
                "CHECKPOINT_APPROVED",
                "STAGE_COMPLETED",
                "GATE_APPROVED",
            )
            for e in events
        ),
        "Unexpected action during method selection",
    )
    check(
        candidate.manifest(candidate.work(scope, task))
        == candidate.manifest(folder / "signed/candidate"),
        "Candidate changed before command approval",
    )
    return wf.snapshot(scope, sub)
