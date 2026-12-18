# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Classify review findings and check bounded edits to the approved Vision candidate."""

import ast
from collections import Counter
import json
import re

import project_candidate as candidate
import project_workflow as wf
from vision_execution import check, digest, read


def classify(record, task, intent, unit, files, plan, criteria):
    """Return file-bound repairs, evidence obligations and unresolved decisions."""
    prefix = "changes/" + task["identifier"].lower() + "/candidate/"
    summary = (
        f"aidlc/spaces/default/intents/{intent}/construction/{unit}/code-generation/code-summary.md"
    )
    result = dict(repair=[], evidence=[], conflict=[])
    seen = set()
    for item in record["findings"]:
        uid = item["id"]
        check(re.fullmatch(r"R-\d+", uid) and uid not in seen, "Ambiguous review finding")
        seen.add(uid)
        if item["status"] in ("Fixed", "Resolved", "Closed"):
            continue
        location = item["location"].split(" > ")[0]
        action = item["required_action"].strip()
        refs = set(re.findall(r"\bAC\d+\.\d+\.\d+\b", action + " " + item["finding"]))
        kind = "conflict"
        if (
            item["status"] in ("New", "Open")
            and item["severity"] in ("Major", "Minor", "Info")
            and action
            and refs <= set(criteria)
            and not re.search(
                r"\b(?:change|replace|revise|weaken|waive|remove|relax|extend|amend|override)\s+(?:the |approved |existing |current )*(?:plan|requirements?|design|command|contract|acceptance|criteria|permissions?|scope|public api)\b"
                r"|\b(?:unresolved conflict|owner decision|incompatible requirements|credential|deploy|publish release)\b",
                action + " " + item["finding"],
                re.I,
            )
        ):
            if (
                location.startswith(prefix)
                and location[len(prefix) :] in files
                and location in plan
            ):
                kind = "repair"
            elif (
                location == summary
                and item["severity"] in ("Minor", "Info")
                and re.search(r"\b(?:verification|checkpoint|result|evidence)\b", action, re.I)
            ):
                kind = "evidence"
        result[kind].append(item)
    return result


def surface(tree):
    """Preserve existing callable signatures, decorators and class bases."""

    def names(parent, prefix=""):
        for n in parent.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                key = prefix + n.name
                value = ast.dump(n.args) if hasattr(n, "args") else [ast.dump(b) for b in n.bases]
                yield (
                    key,
                    type(n).__name__,
                    str(value),
                    str([ast.dump(d) for d in n.decorator_list]),
                )
                if isinstance(n, ast.ClassDef):
                    yield from names(n, key + ".")

    return Counter(names(tree))


def python_edit(path, old, new):
    before, after = ast.parse(old), ast.parse(new)
    compile(after, path, "exec")
    original, changed = surface(before), surface(after)
    check(
        original <= changed and all(n == 1 for n in changed.values()),
        "Preserve all existing signatures",
    )

    def sensitive(tree):
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal)):
                yield ast.dump(node)
            if isinstance(node, (ast.Name, ast.Attribute)):
                name = node.id if isinstance(node, ast.Name) else node.attr
                if name.startswith("__") or name in {
                    "os",
                    "sys",
                    "open",
                    "exec",
                    "eval",
                    "compile",
                    "breakpoint",
                    "input",
                    "subprocess",
                    "importlib",
                    "socket",
                    "getattr",
                    "setattr",
                    "delattr",
                    "globals",
                    "locals",
                    "vars",
                    "Path",
                    "read_text",
                    "write_text",
                    "write_bytes",
                    "unlink",
                    "system",
                    "popen",
                    "skip",
                    "skipIf",
                    "skipUnless",
                    "skipTest",
                    "expectedFailure",
                    "exit",
                    "_exit",
                }:
                    yield name

    check(
        Counter(sensitive(after)) <= Counter(sensitive(before)),
        "No new imports or external operations",
    )
    if path.startswith("tests/"):

        def assertions(tree):
            for fn in ast.walk(tree):
                if isinstance(fn, ast.FunctionDef):
                    for n in ast.walk(fn):
                        if isinstance(n, ast.Assert) or (
                            isinstance(n, ast.Call)
                            and isinstance(n.func, ast.Attribute)
                            and n.func.attr.startswith(("assert", "fail"))
                        ):
                            yield fn.name, ast.dump(n)

        check(
            Counter(assertions(before)) <= Counter(assertions(after)), "Retain existing assertions"
        )
        extra = sum((changed - original).values())
        check(all(key[0].split(".")[-1].startswith("test_") for key in changed - original))
        return extra
    check(original == changed, "No new component interface")
    return 0


def edits(original, addition):
    """Apply unique exact anchors. The host selects all permitted filenames."""
    rows = json.loads(addition)
    check(type(rows) is list and 1 <= len(rows) <= 12, "Expected a list of replacements")
    result = dict(original)
    touched = set()
    for row in rows:
        check(isinstance(row, dict) and set(row) == {"path", "old", "new"})
        name, old, new = (row[k] for k in ("path", "old", "new"))
        check(
            all(
                isinstance(s, str) and s.strip() and "\0" not in s and "\r" not in s
                for s in (name, old, new)
            )
        )
        check(
            name in original
            and old != new
            and original[name].count(old) == result[name].count(old) == 1,
            "Use one unique original anchor in a reviewed file",
        )
        result[name] = result[name].replace(old, new, 1)
        touched.add(name)
    check(touched == set(original), "Address every reviewed file")
    extra = 0
    for name, value in result.items():
        check(original[name] != value and 0 < len(value.encode()) <= 150000)
        if name.endswith(".py"):
            extra += python_edit(name, original[name], value)
        else:
            check(name.startswith("docs/") and name.endswith(".md"))
    return result, extra


def briefing(task, scope, info, home, role, decisions):
    mode = info["mode"]
    proof = info["proof"]
    evidence = dict(
        assignment=task["description"],
        mode=mode,
        unit=info["unit"],
        findings=info["findings"],
        review=info["review"],
        proof=proof,
        decisions=dict(decisions),
        limits="Only the verified ordinary Unit. Preserve requirements, behavior contract, plan, acceptance, "
        "command, all checks and public interfaces. Escalate any conflict. Full regression, paired "
        "performance checks and deployment are separate. Do not claim them as passed.",
    )
    if mode == "evidence":
        evidence["scope"] = (
            "Reconcile every listed verification observation against the later native proof. "
            "The original source-only review predates the checkpoint. Pass only if the exact "
            "authorized check has now passed on this candidate and nothing else is owed at Unit scope."
        )
        evidence["tree"] = info["tree"]
        evidence["priorReview"] = info["closure"]
        parts = [wf.text_file(scope, wf.directory(scope, wf.CODE) / "code-summary.md")]
    else:
        original = read(home / "original.json")["source"]
        check(all(digest(s.encode()) == info["old"][n] for n, s in original.items()))
        evidence["files"] = sorted(original)
        if role == "engineer":
            evidence["format"] = (
                'Use addition as a JSON string containing [{"path":"file","old":"unique literal","new":"replacement"}]. '
                "Only the listed files, all findings, at most 12 edits. Keep signatures, imports, tests and "
                "assertions intact. No new dependencies, tools, I/O or global operations."
            )
        else:
            evidence["edits"] = json.loads(read(home / "accepted.json")["addition"])
        parts = [name + "\n" + text for name, text in original.items()]
        parts.append(wf.text_file(scope, scope / "inception/user-stories/stories.md"))
        parts.append(
            wf.text_file(scope, wf.directory(scope, wf.CODE) / "unit-test-instructions.md")
        )
    for prior in ("engineer", "qa"):
        if prior in decisions:
            evidence[prior + "Result"] = read(home / (prior + "-result.json"))["summary"]
    if role == "reviewer":
        evidence["pages"] = [s[i : i + 7500] for s in parts for i in range(0, len(s), 7500)]
    else:
        evidence["reference"] = parts
    return evidence


def evidence_result(info, scope, task, command):
    """Return existing receipts only, never execute a command for an evidence question."""
    import project_rework as rw

    proof = rw.proof(scope, command)
    check(proof == info["proof"] and rw.count(proof["stderr_tail"]) == info["tests"])
    check(wf.fingerprint(candidate.manifest(candidate.work(scope, task))) == info["tree"])
    return dict(
        passed=True,
        proof=proof["id"],
        command=proof["command_sha256"],
        tests=info["tests"],
        tree=info["tree"],
        log=proof["stderr_tail"],
        sha256=proof["stderr_sha256"],
    )
