# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Resolve missing real-source comparisons without changing the approved Unit."""

import re
from uuid import UUID

import project_candidate as candidate
import project_finish as finish
import project_method as method
import project_stages as stages
import project_workflow as wf
import vision_dispatch as dispatch
from vision_execution import check, digest, read

HOME = "unit-parity"
TEST = "tests/test_assessment_recovery_integration.py"
METHODS = {
    "isolated-imports": "Run each real package set in its own import scope. Restore paths and "
    "modules fully between arms, verify source origins and avoid shared module state.",
    "isolated-interpreters": "Use two fresh isolated Python interpreters inside the same test. "
    "Same interpreter, -I -B, explicit source paths, no shell, standalone commands or external I/O. "
    "Check origins, exit codes and complete outputs.",
}


def supported(state):
    """Only a missing I3 input under an unchanged technical test contract."""
    p = state["packet"]
    text = " ".join(p.get("questionText", "").lower().split())
    return (
        state["stage"] == wf.CODE
        and p["kind"] == "question"
        and re.fullmatch(
            r"how should (?:approved )?integration case i3 be completed when "
            r"(?:actual )?baseline source execution is unavailable inside the "
            r"(?:permitted |approved )?candidate scope\?",
            text,
        )
        is not None
        and "I3 compares baseline/candidate" in p["artifacts"].get(method.TESTS, "")
        and TEST in p["artifacts"].get(method.PLAN, "")
    )


def inputs(cfg, task, folder, scope, saved, state):
    packet = state["packet"]
    decision = method.pinned(cfg, task, folder, scope)
    info = read(folder / method.METHOD / "scope.json")
    pins = read(folder / "pins.json")
    plan = packet["artifacts"][method.PLAN]
    original = wf.prior(folder, saved)
    approved = read(original / "next/packet.json")
    signed = folder / "signed"
    plan_id = str(UUID(decision["approval"]))
    receipt = signed / ("plan-" + plan_id + ".json")
    plan_owner = read(receipt if receipt.exists() else signed / "plan.json")
    check(
        supported(state)
        and plan_owner["answer"] == "accepted"
        and plan_owner["kind"] == "implementation"
        and plan_owner["owner"] == cfg["owner"]
        and plan_owner["target"]["issueId"] == task["id"]
        and plan_owner["interaction"] == original.name == plan_id
        and saved["stage"] == wf.CODE
        and saved["action"] == approved["kind"] == "command"
        and approved["question"] == saved["question"]
        and approved["thread"] == state["thread"]
        and approved["command"]
        == decision["command"]
        == wf.text_file(scope, scope / wf.COMMAND).strip()
        and info["unit"] == wf.unit_name(scope)
        and TEST in info["files"]
        and pins["entry"] == "apps/assessment/vision_assessment/__main__.py"
        and not (signed / "patch.json").exists(),
        "Inspect the approved parity scope",
    )
    for name, key in [(method.PLAN, "plan"), (method.TESTS, "instructions")]:
        check(
            digest(packet["artifacts"][name].encode()) == info[key]
            and packet["artifacts"][name] == approved["artifacts"][name],
            "Parity needs the original plan and test obligations",
        )
    history = stages.events(scope)
    (event,) = [
        e
        for e in history
        if e.get("Question Id") == state["question"] and e["Event"] == "DECISION_RECORDED"
    ]
    check(
        event["Stage"] == wf.CODE
        and event["Unit"] == info["unit"]
        and event["Question Chat"] == state["thread"]
        and event["Question Type"] == "stage-question"
        and "Keep the approved plan and test instructions unchanged" in event["Options"]
        and "Other (please specify)" in event["Options"]
        and history[-1]["Event"] == "UNIT_PAUSED"
        and history[-1]["Unit"] == info["unit"]
        and state["question"] in history[-1]["Reason"]
        and packet["audit"] == wf.fingerprint(history),
        "Ambiguous paused Unit",
    )
    repo = signed / "candidate"
    export = candidate.work(scope, task)
    check(
        candidate.git(repo, "rev-parse", "HEAD") == pins["main"]
        and not candidate.git(repo, "status", "--porcelain", "--ignored")
        and not (export / ".git").exists()
        and not (export / ".git").is_symlink()
        and not candidate.plan_conflicts(pins, task, plan),
        "Inspect the original source or outstanding changes",
    )
    base = candidate.manifest(repo)
    current = candidate.product_files(export, folder)
    changed = sorted(n for n, v in current.items() if base.get(n) != v)
    steps = plan.split("## Ordered implementation steps")[1].split("## Read-only references")[0]
    prefix = "changes/" + task["identifier"].lower() + "/candidate/"
    check(
        base.keys() <= current.keys()
        and pins["entry"] in changed
        and all("`" + prefix + n + "`" in steps for n in changed),
        "Unplanned candidate change",
    )
    return dict(
        question=state["question"],
        packet=wf.fingerprint(packet),
        plan=info["plan"],
        instructions=info["instructions"],
        unit=info["unit"],
        criteria=info["baseline"],
        base=pins["main"],
        original=wf.fingerprint(base),
        draft=wf.fingerprint(current),
        changes=changed,
        selection=wf.fingerprint(decision),
        command=digest(decision["command"].encode()),
        approval=saved["interaction"],
        revision=saved["target"]["revisionId"],
    )


def select(host, board, cfg, task, folder, scope, saved, state):
    info = inputs(cfg, task, folder, scope, saved, state)
    home = folder / HOME
    home.mkdir(mode=0o700, exist_ok=True)
    check(home.resolve() == home)
    finish.save(host, home / "scope.json", info)
    files = candidate.fixture(
        folder / "signed/candidate",
        info["base"],
        candidate.work(scope, task),
        prepare=not (home / "fixture.json").exists(),
    )
    finish.save(host, home / "fixture.json", files)
    check(inputs(cfg, task, folder, scope, saved, state) == info)
    proof = dict(
        passed=True,
        operation="Verified the real baseline input only. No product tests ran.",
        base=info["base"],
        files=files,
        draft=info["draft"],
        methods=METHODS,
        commandDigest=info["command"],
        acceptanceCriteria=len(info["criteria"]["criteria"]),
    )
    rows = board.call("/api/companies/" + cfg["company"] + "/issues?projectId=" + cfg["project"])
    roles = {}
    case = (
        state["packet"]["artifacts"][method.TESTS]
        .split("## Integration boundary inventory")[1]
        .split("## ")[0]
    )
    for role in ("engineer", "qa"):
        brief = dict(
            assignment=task["description"],
            scope=info,
            contract=case,
            methods=METHODS,
            context="A missing input paused I3. The host now supplies pinned read-only Assessment "
            "and common Python packages inside the candidate at .tmp/verification-base/<base> "
            "including their original directory layout. No Git, extra access or external sources. "
            "Use the same approved Unit command and integration test file. Keep I1, I2, I3, "
            "all required assertions, broad regression and later paired measurement separate and intact. "
            "No substitutes, skipped checks or changing requirements. Decide the I3 isolation method only. "
            "State implementation safeguards in English. A mismatch or missing input must fail.",
        )
        if role == "qa":
            brief["engineering"] = roles["engineer"]
        child, slot, key = dispatch.assign(
            host, board, cfg, task, role, home, brief, rows, parity=True
        )
        method.perform(host, board, cfg, task, child, role, slot, key, home, proof)
        result = dispatch.decision(board, cfg, role, child, slot, key, home)
        if not result:
            return "await_parity_" + role
        roles[role] = finish.save(host, home / (role + "-verdict.json"), result)
    result = dict(
        roles=roles,
        scope=wf.fingerprint(info),
        fixture=wf.fingerprint(files),
        approval=saved["interaction"],
        method=roles["engineer"]["method"],
    )
    verify_roles(cfg, result)
    return finish.save(host, home / "selection.json", result)


def verify_roles(cfg, result):
    check(set(METHODS) == set(dispatch.ec.PARITY_METHODS))
    engineer, qa = (result["roles"][r] for r in ("engineer", "qa"))
    check(
        engineer["agent"] == cfg["engineer"] != cfg["qa"] == qa["agent"]
        and engineer["run"] != qa["run"]
        and engineer["task"] != qa["task"]
        and engineer["decision"] == qa["decision"] == "pass"
        and engineer["method"] == qa["method"] == result["method"] in METHODS,
        "Engineering and QA must agree independently on I3",
    )


def continue_parity(host, board, cfg, task, folder, scope, run, saved, answer, state, fresh):
    """Continue the same paused session once after both independent verdicts."""
    decision = select(host, board, cfg, task, folder, scope, saved, state)
    if isinstance(decision, str):
        return decision
    finish.confirm_refs(folder, fresh())
    history = stages.events(scope)
    info = read(folder / HOME / "scope.json")
    check(
        decision["scope"] == wf.fingerprint(info)
        and inputs(cfg, task, folder, scope, saved, state) == info
        and wf.snapshot(scope, run) == state
        and read(folder / "checkpoint.json") == saved
        and wf.resolve(board, cfg, saved) == answer
        and (scope.parent / "active-intent").read_text().strip() == scope.name
        and wf.fingerprint(history) == state["packet"]["audit"]
    )
    start = dict(
        stage=wf.CODE,
        target=wf.CODE,
        unit=info["unit"],
        intent=scope.name,
        question=state["question"],
        events=len(history),
        thread=state["thread"],
        history=wf.fingerprint(history),
    )
    reason = (
        "Keep the approved plan, tests and command. The real baseline "
        + info["base"]
        + " is now available inside the candidate. Use "
        + decision["method"]
        + " for I3."
    )
    record = dict(
        kind="parity",
        answer="delegated",
        interaction=saved["interaction"],
        reason=reason,
        decision=wf.fingerprint(decision),
        role="engineering-and-qa",
    )
    relative = "changes/" + task["identifier"].lower() + "/candidate"
    text = (
        "Technical response to question " + start["question"] + " in " + scope.name + ". "
        "The operator delegated the missing I3 input and test method to Engineering and QA. "
        "Both concur. This is their technical answer, not a Board approval. Use Other and "
        "record the answer once with aidlc engine log answer for code-generation, unit "
        + start["unit"]
        + " and details exactly as follows without quotes:\n"
        + reason
        + "\n"
        "The prerequisite is met. Resume the paused Unit in place via the installed workflow. "
        "Do not repeat or revise the approved plan, command or prior answers. Preserve the partial "
        "implementation. Tick standard progress boxes only as completed. "
        + wf.SCOPE
        + wf.UNIT_REPORTS
        + "The host provided a read-only test fixture inside "
        + relative
        + "/.tmp/verification-base/"
        + info["base"]
        + "/ with the real apps/assessment/vision_assessment and common/vision_common "
        "packages from that Git commit. It is an input, never a product change. No Git. "
        "Both I3 arms must exercise the real source and validators. "
        + METHODS[decision["method"]]
        + " Fail on missing or mixed inputs. Compare full payload and existing diagnostic behavior "
        "under the approved identical stimuli. Only the new recovery diagnostic may differ. "
        "Include clean-clone fixture setup in the planned documentation using that exact revision. "
        "Work only on approved paths inside " + relative + ". No new targets or dependencies. "
        "Use only the already approved exact Unit verification command at its checkpoint. "
        "Do not execute broader tests or the separate long comparison. Record actual outcomes. "
        "Use the native developer and independent review as required. Follow native directives "
        "until the next genuine owner question or checkpoint. Never grant a decision. Show "
        "the full question and all options in the final answer. Specialist advice follows "
        "as evidence only, not additional authority.\n"
        + "\n".join(role + ": " + d["reason"] for role, d in decision["roles"].items())
    )
    finish.save(host, run / "method-question.json", state["packet"])
    stages.dispatch(
        host,
        read(host.HERE / "decision-route.json"),
        scope,
        run / method.TURN,
        task,
        start,
        record,
        text,
    )
    return "await_native_stage"


def completed(cfg, task, folder, scope, run, saved):
    home = folder / HOME
    sub = run / method.TURN
    info = read(home / "scope.json")
    selection = read(home / "selection.json")
    record = read(sub / "owner.json")
    start = read(sub / "start.json")
    verify_roles(cfg, selection)
    check(
        start["thread"] == read(run / "start.json")["thread"]
        and start["unit"] == info["unit"] == wf.unit_name(scope)
        and start["question"] == info["question"]
        and record["kind"] == "parity"
        and record["answer"] == "delegated"
        and record["decision"] == wf.fingerprint(selection)
        and selection["approval"] == record["interaction"] == saved["interaction"] == run.name
        and selection["scope"] == wf.fingerprint(info)
        and selection["fixture"] == wf.fingerprint(read(home / "fixture.json"))
        and info["packet"] == wf.fingerprint(read(run / "method-question.json"))
        and info["selection"] == wf.fingerprint(method.pinned(cfg, task, folder, scope)),
        "Changed parity handoff",
    )
    candidate.product_files(candidate.work(scope, task), folder)
    events = wf.validate_turn(scope, sub, record)
    (answer,) = [e for e in events if e["Event"] == "QUESTION_ANSWERED"]
    check(
        answer.get("Details") == record["reason"]
        and answer.get("Stage") == wf.CODE
        and answer.get("Unit") == info["unit"]
        and answer.get("Question Id", info["question"]) == info["question"]
        and not any(
            e["Event"]
            in (
                "PLAN_APPROVAL_RECORDED",
                "VERIFICATION_COMMAND_RECORDED",
                "GATE_APPROVED",
                "CHECKPOINT_APPROVED",
                "UNIT_STARTED",
                "STAGE_STARTED",
            )
            for e in events
        ),
        "Unexpected decision during I3 continuation",
    )
    state = wf.snapshot(scope, sub)
    approved = read(wf.prior(folder, saved) / "next/packet.json")["artifacts"]
    code = wf.directory(scope, wf.CODE)
    check(
        wf.text_file(scope, code / method.TESTS) == approved[method.TESTS]
        and re.sub(r"(?m)^- \[[xX]\]", "- [ ]", wf.text_file(scope, code / method.PLAN))
        == approved[method.PLAN],
        "Approved plan or verification contract changed",
    )
    links = []
    for role, d in selection["roles"].items():
        check(read(home / (role + "-verdict.json")) == d)
        links.append(
            "["
            + role.upper()
            + " · "
            + d["identifier"]
            + "]("
            + wf.docs.issue_link(d["identifier"])
            + "#comment-"
            + str(UUID(d["comment"]))
            + ")"
        )
    report = (
        "### I3 source comparison\n\n"
        + " and ".join(links)
        + " selected "
        + selection["method"]
        + (
            " using baseline " + info["base"] + ". Their decision covers the method only. "
            "Test results and the separate performance comparison require their own evidence."
        )
    )
    return dict(state, parityReport=report)
