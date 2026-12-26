#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Compare retained offline additions. Never dispatch a role or open a board session."""

import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parent))
import project_profile as profiles  # noqa: E402
from project_roles import REVIEW_LIMIT, ROLES, platform_clear, replacement, rework  # noqa: E402
import project_team as team  # noqa: E402
from vision_execution import verify_challenges  # noqa: E402


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read(path):
    require(path.resolve() == path and path.is_file(), "Missing or redirected evidence")
    return json.loads(path.read_bytes(), object_pairs_hook=profiles.unique)


def claim(seen, value):
    identity = str(UUID(value))
    require(identity not in seen, "Reused assignment or advisory session")
    seen.add(identity)


def assignment(row, actor, seen, role=None):
    """A second responsibility may reuse an actor, never the first decision."""
    require(row["agent"] == actor and row["comment"], "Wrong decision author")
    if role:
        require(row["role"] == role and row["decision"] == "pass", "Missing role pass")
    else:
        require(
            row["route"] == "return_to_project" and row["answers"]["assessment"] == "verified",
            "Unresolved coordinator assessment",
        )
    claim(seen, row["run"])
    claim(seen, row["task"])
    return row["identifier"]


def advice(folder, receipt, sessions):
    """Join the delegated receipt to the launch, response and completed thread."""
    require(read(folder / "receipt.json") == receipt, "Unbound specialist receipt")
    binding = read(folder / "binding.json")
    require(read(folder / "launch.json")["state"] == "started", "Missing specialist launch")
    log, output = folder / "events.jsonl", folder / "advice.md"
    require(log.resolve() == log and output.resolve() == output, "Redirected specialist output")
    events = [json.loads(line) for line in log.read_text().splitlines()]
    body = output.read_text().strip()
    require(
        body
        and events[0]["type"] == "thread.started"
        and events[-1]["type"] == "turn.completed"
        and events[-2]["item"]["text"].strip() == body
        and receipt
        == dict(
            binding,
            output=hashlib.sha256(body.encode()).hexdigest(),
            session=events[0]["thread_id"],
        ),
        "Unverified specialist response",
    )
    claim(sessions, receipt["session"])
    return body.splitlines()[0].strip("* ").upper()


def design_route(history, design, lead, skip):
    """Derive the permitted second pass from the first review and the verified scope."""
    plan = [r for r in ROLES if not skip or r != ROLES[4]]
    first = len(plan)
    if lead or any(key.startswith(f"{first + 1}-") for key in design):
        body = history / "roles" / f"{first}-review" / "advice.md"
        require(body.is_file() and body.resolve() == body, "Missing first review")
        route = rework(body.read_text()) if "policy" in design["1-user-stories"] else None
        plan.extend((replacement(route), ROLES[-1]) if route else ROLES)
    for i, (name, stages, _) in enumerate(plan, 1):
        verdict = None
        if stages == ["review"]:
            verdict = (
                "RETURN" if lead or i < len(plan) or "refinement-1-product" in design else "PASS"
            )
        elif i > first and len(plan) == first + 2:
            verdict = "REVISED"
        yield "", i, name, stages, verdict, design[f"{i}-{stages[0]}"]


def specialists(history, transfer, sessions, *, skip=False, policy=None):
    """Verify every recorded assignment, including the independent review after a return."""
    expected = []
    if "clarification" in transfer:
        branch = transfer["clarification"]
        require(read(history / "clarification/decision.json") == branch, "Clarification mismatch")
        proof = branch["proof"]
        require(len(proof) > 0 and len(proof) % 3 == 0, "Incomplete clarification")
        for i, receipt in enumerate(proof):
            name, stage = (
                ("architect", "contract-design"),
                ("product", "requirements-analysis"),
                ("product-lead", "requirements-analysis"),
            )[i % 3]
            verdict = ("PASS" if i == len(proof) - 1 else "RETURN") if i % 3 == 2 else "TECHNICAL"
            expected.append(("clarification", i + 1, name, [stage], verdict, receipt))
    design = transfer["design"]
    lead = "engineeringDecision" in transfer
    expected.extend(design_route(history, design, lead, skip))
    if lead or "refinement-1-product" in design:
        require(lead != ("clarification" in transfer), "Different recovery authority")
        route, directory = ("lead", "lead-resolution-0") if lead else ("refinement", "refinement-0")
        authors = (
            [("architect", ROLES[1][1] + ROLES[3][1])]
            if lead
            else [
                ("product", ["requirements-analysis", "user-stories"]),
                ("architect", ["domain-design", "functional-design", "nfr-design"]),
            ]
        )
        plan = authors + [("architecture-reviewer", ["review"])]
        count = sum(key.startswith(route + "-") for key in design)
        rounds, extra = divmod(count, len(plan))
        require(0 < rounds < REVIEW_LIMIT and not extra, "Incomplete technical revision")
        for n in range(rounds):
            for i, (name, stages) in enumerate(plan, 1):
                verdict = "REVISED"
                if stages == ["review"]:
                    verdict = "PASS" if n + 1 == rounds else "RETURN"
                expected.append(
                    (
                        directory,
                        n * len(plan) + i,
                        name,
                        stages,
                        verdict,
                        design[f"{route}-{n + 1}-{name}"],
                    )
                )
    require(len(design) == len([e for e in expected if e[0] != "clarification"]), "Extra design")
    counts = Counter()
    folders = set()
    for prefix, i, name, stages, verdict, receipt in expected:
        folder = history / prefix / "roles" / f"{i}-{stages[0]}"
        require(
            receipt["role"] == f"aidlc-{name}-agent" and receipt["stages"] == stages,
            "Unexpected specialist assignment",
        )
        if "policy" in receipt or policy is not None:
            require(
                policy == receipt.get("policy")
                and all(receipt.get(k) == v for k, v in team.settings(name).items()),
                "Specialist policy mismatch",
            )
        result = advice(folder, receipt, sessions)
        require(result != "ESCALATE" and (not verdict or result == verdict), "Unresolved advice")
        counts[name] += 1
        folders.add(folder)
    observed = {p.parent for p in history.rglob("roles/*/receipt.json")}
    require(observed == folders, "Unaccounted advisory receipt")
    return dict(counts)


def authority(decision, signed, parent, owner, tree):
    """Only the recorded owner decision can bind this contribution tree."""
    proof = signed["proof"]
    require(
        decision["kind"] == signed["kind"] == "sign"
        and decision["answer"] == signed["answer"] == "accepted"
        and decision["target"]["issueId"] == signed["task"] == parent
        and decision["owner"] == proof["owner"] == owner
        and proof["decision"] == decision
        and signed["tree"] == proof["tree"] == tree
        and proof["rightToSubmit"] is True
        and proof["authorizeSignoff"] is True,
        "Missing owner authority for the reviewed tree",
    )


def check_log(run, revision, count):
    totals = re.findall(r"^Ran (\d+) tests in ", run["log"], re.M)
    require(
        run["revision"] == revision
        and re.fullmatch("[0-9a-f]{40}", revision)
        and run["sha256"] == hashlib.sha256(run["log"].encode()).hexdigest()
        and run["log"].strip().endswith("\nOK")
        and totals == [str(count)],
        "Mismatched test revision, count or log",
    )


def results(tests, base, head):
    """Verify exact revisions and raw log digests. Matching counts alone are insufficient."""
    for key, revision in (("base", base), ("candidate", head), ("qa", head)):
        check_log(tests[key], revision, tests[key]["tests"])
    require(
        tests["qa"]["passed"] is True
        and tests["regression"]["passed"] is True
        and tests["base"]["tests"] < tests["candidate"]["tests"] == tests["qa"]["tests"],
        "Incomplete comparison",
    )


def audit(folder, profile, cfg, seen):
    """Read one original task without changing its state or replaying the delivery."""
    parent = read(folder / "native-intake/parent.json")
    request = read(folder / "request.json")
    pins = read(folder / "pins.json")
    binding = read(folder / "delegated.json")
    scope = binding["scope"]
    history = folder / "native-history" / str(UUID(binding["source"]))
    transfer = read(history / "transfer.json")
    claim(seen, folder.name)
    claim(seen, request["run"])
    require(
        folder.name == parent["id"] == binding["parent"]
        and parent["message"] == request["message"] == scope["message"]
        and request["run"] == scope["originRun"]
        and scope["project"] == cfg["project"]
        and scope["chat"] == cfg["chat"]
        and scope["owner"] == cfg["owner"]
        and pins["profile"] == profiles.identity(profile)
        and scope["component"] in profile["components"]
        and scope["component"] == request["related"]["component"]
        and pins["entry"] == profile["components"][scope["component"]]["entry"]
        and scope["requirements"] == request["related"]["requirements"]
        and request["brief"]["acceptance"].strip()
        and scope["acceptance"].split("\n\n", 2)[1:2] == [request["brief"]["acceptance"]]
        and scope["base"] == pins["main"]
        and scope["route"] == "offline-addition"
        and scope["limit"] == "draft"
        and scope["draftAuthorized"] is True,
        "Different intake, project or scope",
    )
    park = read(history / "park-result.json")
    released = read(history / "released.json")
    require(
        read(history / "binding.json") == binding
        and park["kind"] == "parked"
        and park["stage"] == "requirements-analysis"
        and transfer["origin"] == transfer["analysis"] == history.name
        and transfer["park"] == read(history / "parked.json")
        and released["binding"] == transfer["registration"]
        and released["ownerDecision"] is False
        and all(transfer["authorizes" + op] is False for op in ("SignOff", "Merge", "Deployment")),
        "Native and delegated authority mismatch",
    )
    for key, page in (
        ("requirement", "requirements-analysis"),
        ("document", "delegated-design"),
        ("scope", "offline-scope"),
    ):
        require(
            transfer[key] == read(history / "documents" / page / "document.json"),
            "Document revision mismatch",
        )
    lead = read(folder / "lead.json")
    assessments = list(history.glob("assessment-*/brief.json"))
    require(len(assessments) == 1, "Expected one coordinator assessment")
    brief = read(assessments[0])
    require(
        brief["requestReference"] == request["message"]
        and brief["originRun"] == request["run"]
        and brief["trace"] == request["related"]
        and brief["lead"] == lead["reason"]
        and brief["revision"] == transfer["requirement"]["revision"]
        and read(assessments[0].parent / "agent-decision.json") == transfer["coordinator"],
        "Coordinator assessed different requirements",
    )
    assignments = {"scope": assignment(lead, cfg["lead"], seen, "lead")}
    policy = binding.get("teamPolicy")
    skip = False
    if policy is not None:
        native = read(history / "intent.json")["requestedSession"]
        require(
            native == team.settings("native") and native["policy"] == policy,
            "Native policy mismatch",
        )
        require(
            all(
                brief["selection"][k] == scope[k]
                for k in ("files", "base", "component", "requirements", "operation")
            ),
            "Design differs from the signed scope",
        )
        skip = platform_clear(
            SimpleNamespace(lead=lead),
            dict(
                scope=brief["selection"],
                trace=brief["trace"],
                lead=brief["lead"],
                source=brief["references"],
            ),
        )
    advisory = specialists(history, transfer, seen, skip=skip, policy=policy)
    if "engineeringDecision" in transfer:
        resolution = read(folder / "engineering-lead/decision.json")
        require(transfer["engineeringDecision"] == resolution, "Different lead decision")
        assignments["arbitration"] = assignment(resolution, cfg["lead"], seen, "lead")
    assignments["assessment"] = assignment(transfer["coordinator"], cfg["agent"], seen)
    home = folder / "signed"
    plan = read(home / "plan.json")
    patch = read(home / "patch.json")
    verified = read(home / "verified.json")
    head, tree = verified["head"], patch["tree"]
    require(
        plan["lead"] == lead
        and plan["scope"] == scope
        and plan["source"] == history.name
        and patch["component"] == scope["component"].lower()
        and sorted(scope["files"]) == sorted(patch["names"])
        and patch["base"] == scope["base"]
        and released["tree"] == tree,
        "Different implementation scope",
    )
    jobs = {}
    checks = read(home / "signed-checks/document.json")
    for slot in ("engineer", "unsigned/qa", "unsigned/reviewer", "signed/qa", "signed/reviewer"):
        name = slot if slot == "engineer" else slot + "-verdict"
        role = slot.split("/")[-1]
        row = read(folder / (name + ".json"))
        assignments[slot] = assignment(row, cfg[role], seen, role)
        if slot == "signed/qa" and policy is not None:
            verify_challenges(dict(challengeRequirements=scope["requirements"]), row["reason"])
        if slot.startswith("signed/"):
            require(verified["verdicts"][role] == row, "Unbound signed verdict")
            require(
                head in row["reason"] and checks["revision"] in row["reason"],
                "Decision does not cite signed checks",
            )
        if slot.startswith("unsigned/"):
            require(tree in row["reason"], "Decision does not cite the reviewed tree")
        if role != "reviewer":
            output = "signed/full-qa/qa" if slot == "signed/qa" else slot
            result = read(folder / (output + "-result.json"))
            require(
                result["dispatch"] == {k: row[k] for k in ("agent", "task", "key", "role", "run")},
                "Test execution and decision disagree",
            )
            jobs[slot] = result["summary"]
    tests = verified["tests"]
    check_log(jobs["unsigned/qa"], tree, tests["candidate"]["tests"])
    require(
        read(home / "fast.json") == {k: tests[k] for k in ("base", "candidate")},
        "Different worker result",
    )
    require(
        jobs["engineer"] == tests["regression"]
        and jobs["engineer"]["files"] == {k: patch["files"][k] for k in patch["names"]}
        and jobs["unsigned/qa"]["passed"] is True
        and jobs["unsigned/qa"]["revision"] == tree
        and jobs["signed/qa"] == tests["qa"],
        "Wrong candidate or rerun",
    )
    decision = read(folder / "unsigned/decision-result.json")
    authority(decision, read(home / "signing-authority.json"), folder.name, cfg["owner"], tree)
    results(tests, pins["main"], head)
    publication = read(home / "publication-authority.json")
    pr = read(home / "published.json")
    complete, reply = read(folder / "completion.json"), read(folder / "returned.json")
    claim(seen, reply["run"])
    require(
        publication["task"] == folder.name
        and publication["kind"] == "publish"
        and publication["answer"] == "accepted"
        and pr["isDraft"] is True
        and pr["state"] == "OPEN"
        and pr["headRepositoryOwner"]["login"] == profile["repository"].split("/")[0]
        and publication["head"] == pr["headRefOid"] == complete["head"] == head
        and pr["baseRefName"] == profile["branch"]
        and pr["url"] == f"https://github.com/{profile['repository']}/pull/{pr['number']}"
        and reply["links"] == complete["links"] == dict(verified["links"], pr=pr["url"])
        and all(
            reply["links"][k]
            == f"/{parent['identifier'].split('-')[0]}/issues/{parent['identifier']}#document-verification-{k}"
            for k in ("report", "log")
        )
        and reply["comment"]
        and datetime.fromisoformat(decision["time"])
        < datetime.fromisoformat(read(home / "commit.json")["time"])
        < datetime.fromisoformat(read(home / "open-pr.json")["time"])
        < datetime.fromisoformat(read(home / "to-done.json")["time"]),
        "Invalid draft or return",
    )
    return dict(
        task=parent["identifier"],
        trace=request["related"],
        assignments=assignments,
        advice=advisory,
        head=head,
        tests=tests["qa"]["tests"],
        pr=pr["number"],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", type=Path, required=True, help="Local delivery configuration directory"
    )
    parser.add_argument("--profile", required=True, help="Registered profile slug")
    parser.add_argument("changes", nargs="+", type=Path, help="Private change directories")
    args = parser.parse_args()
    config = args.config.resolve()
    profile = profiles.load(args.profile)
    cfg = read(config / "execution.json")
    require(
        read(config / "project-registration.json") == profiles.registration(profile, cfg),
        "Stale team registration",
    )
    seen = set()
    rows = [audit(folder.resolve(), profile, cfg, seen) for folder in args.changes]
    require(len({item["trace"]["component"] for item in rows}) >= 2, "Two components required")
    print(
        json.dumps(
            dict(profile=profiles.identity(profile), roles=profile["roles"], changes=rows), indent=2
        )
    )


if __name__ == "__main__":
    main()
