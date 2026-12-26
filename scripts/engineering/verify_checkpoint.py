#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Check the engineering and Vision source trees without starting either application."""

import argparse
import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import tomllib
from uuid import UUID

ENG = Path(__file__).resolve().parent
ROOT = ENG.parents[1]
PC = ENG / "paperclip"
sys.path[:0] = [str(ENG), str(ROOT / "scripts")]
import project_profile as profiles  # noqa: E402
import project_team  # noqa: E402
from distribution.build_scratch import directory  # noqa: E402


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=profiles.unique)


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo, text=True, timeout=30).strip()


def clean(repo):
    require(Path(git(repo, "rev-parse", "--show-toplevel")).resolve() == repo, "Expected Git root")
    require(not git(repo, "status", "--porcelain", "-uall"), f"Dirty checkout: {repo.name}")
    return git(repo, "rev-parse", "HEAD")


def source(name):
    path = (ENG / name).resolve(strict=True)
    require(path.is_relative_to(ENG) and path.is_file(), f"Invalid engineering input: {name}")
    return path


def check_team(profile):
    modules = read(PC / "module-map.json")
    policy = project_team.load(ENG)
    team = policy["agents"]
    require(set(team) == set(profile["roles"].values()) | {"agent", "runner"}, "Role mismatch")
    require(len(modules) == 82, "Unexpected module inventory")
    require(
        modules.get("deployment/vision-delivery/project_team.py") == "project_team.py",
        "Missing role policy resolver",
    )
    for module in ("monitor.py", "refresh.py"):
        require(
            modules.get("workspaces/vision-specification-0.8.0/feed/" + module)
            == "paperclip/specification-feed/" + module,
            "Missing specification feed helper",
        )
    require(
        modules.get("deployment/vision-delivery/project_escalation.py") == "project_escalation.py",
        "Missing Engineering Lead escalation",
    )
    for location in ("deployment/vision-delivery", "paperclip/agent-tools/vision-feature"):
        require(
            modules.get(location + "/project_catalog.py") == "project_catalog.py",
            "Missing host or coordinator catalog transport",
        )
    for path in set(modules.values()):
        ast.parse(source(path).read_bytes())
    for name, role in team.items():
        if name == "runner":
            require(
                role["harness"] == "process"
                and role["arguments"] == ["/workflow/adapter.py"]
                and "deployment/workflow/adapter.py" in modules,
                "Runner mismatch",
            )
            continue
        require(
            role["harness"] == "codex_local" and role["model"] and role["effort"],
            f"Missing Codex configuration for {name}",
        )
        require(source(role["instructions"]).stat().st_size, f"Empty role: {name}")
        if "appendInstructions" in role:
            require("## " in source(role["appendInstructions"]).read_text(), "Missing procedure")
        tools = tomllib.loads(source(role["tools"]).read_text())
        for server in tools["mcp_servers"].values():
            (target,) = [a for a in server["args"] if a.endswith(".py")]
            require(target.startswith("/paperclip/") and target[1:] in modules, "Missing MCP tool")
    print(f"{len(modules)} Python locations, {len(team)} team entries", flush=True)


def check_trace(vision, profile):
    for component in profile["components"].values():
        for path in [component["entry"], *component["references"]]:
            require((vision / path).is_file(), f"Missing component source: {path}")
    draft = read(vision / profile["specification"])
    profiles.check_trace(profile, draft)
    spec = vision / "specification"
    keys = ("useCases", "requirements", "design", "testCases")
    ids = {k: {row["id"] for row in draft[k]} for k in keys}
    for key, count in zip(keys, (3, 8, 3, 8), strict=True):
        require(len(ids[key]) == len(draft[key]) == count, f"Invalid inventory: {key}")
    for key, suffix in (("design", "-design.md"), ("testCases", ".md")):
        for name in ids[key]:
            require((spec / (name.lower() + suffix)).read_text().strip(), f"Empty card: {name}")
    used = {k: set() for k in ("useCases", "design", "testCases")}
    for row in draft["requirements"]:
        contract = row["contract"]
        require(
            contract["inputs"]
            and contract["rules"]
            and all(contract["rules"])
            and contract["result"],
            f"Incomplete contract: {row['id']}",
        )
        for key in ("useCases", "design"):
            require(row[key], f"Missing {key}: {row['id']}")
            used[key].update(row[key])
        used["testCases"].add(row["testCase"])
    require(all(v == ids[k] for k, v in used.items()), "Orphan or unknown card")
    recovery = read(spec / "assessment-recovery.json")
    (row,) = [r for r in draft["requirements"] if r["id"] == recovery["requirement"]["id"]]
    require(row["testCase"] == recovery["verification"]["id"] == "VP-TC-07", "Recovery mismatch")
    print("3 use cases, 8 contracts, 3 designs, 8 test cases", flush=True)


def check_viewer(vision, version):
    """Verify the complete source layout without loading a real plugin or owner's data."""
    viewer = vision / "tools/paperclip-specification"
    package = read(viewer / "package.json")
    require(
        package["version"] == version == "0.8.0"
        and package["name"] == "@sdv-lab/vision-specification",
        "Different specification plugin",
    )
    for name in ("view.jsx", "candidate.jsx", "sync-deliveries.mjs", "pull-heads.mjs"):
        require((viewer / name).is_file(), f"Missing plugin source: {name}")
    return viewer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vision", type=Path, required=True)
    vision = parser.parse_args().vision.resolve(strict=True)
    start = time.monotonic()
    revisions = [clean(repo) for repo in (ROOT, vision)]
    print(f"Engineering {revisions[0]} / Vision {revisions[1]}", flush=True)
    ref = read(PC / "reference.json")
    profile = profiles.load("vision-pilot")
    require(ref["profile"] == profiles.identity(profile), "Unexpected profile revision")
    require(ref["vision"]["repository"] == profile["repository"], "Unexpected repository")
    require(
        git(vision, "rev-parse", "HEAD^{tree}") == ref["vision"]["tree"],
        "Unexpected Vision source tree",
    )
    check_team(profile)
    check_trace(vision, profile)
    viewer = check_viewer(vision, ref["vision"]["plugin"])
    with directory(ROOT, root=ROOT / ".tmp") as tmp:
        env = dict(
            PATH=os.environ["PATH"],
            HOME=str(tmp),
            TMPDIR=str(tmp),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_TERMINAL_PROMPT="0",
            PYTHONDONTWRITEBYTECODE="1",
        )

        def run(cwd, *args):
            print(f"Checking {args[-1]}", flush=True)
            subprocess.run(args, cwd=cwd, env=env, check=True, timeout=180)

        python = sys.executable
        for pattern in ("test_project_*.py", "test_vision_*.py"):
            run(ROOT, python, "-B", "-m", "unittest", "discover", "-s", "tests", "-p", pattern)
        run(
            PC,
            python,
            "-IB",
            "-c",
            "import sys,unittest; sys.path[:0]=['vision-delivery','.','..']; "
            "unittest.main(module=None,argv=['unittest','test_connection','workflow.test_adapter'])",
        )
        run(PC, "node", "--test", "codex-catalog/test.mjs")
        for file in sorted(viewer.iterdir()):
            if file.suffix in {".js", ".mjs"}:
                run(viewer, "node", "--check", file.name)
        run(viewer, "node", "--test", "candidates.test.mjs")
        # A fresh workspace has no owner data, GitHub access or historical approvals.
        index = tmp / "index.json"
        archive = tmp / "archive"
        archive.mkdir()
        binding = dict(companyId=str(UUID(int=1)), projectId=str(UUID(int=2)))
        index.write_text(json.dumps(dict(binding=binding, discoverFrom=1)))
        run(viewer, "node", "sync-deliveries.mjs", archive, index, tmp)
        feed = read(tmp / "delivery.json")
        require(feed["binding"] == binding and feed["candidates"] == [], "Unexpected history")
        run(vision, python, "-IB", "tools/check.py")
        receipt = tmp / "recovery.json"
        run(vision, python, "-IB", "tools/verify_assessment_recovery.py", "--receipt", str(receipt))
        result = read(receipt)
        require(
            result["passed"] and result["testsRun"] == 7 and result["revision"] == revisions[1],
            "Unexpected recovery receipt",
        )
    require([clean(repo) for repo in (ROOT, vision)] == revisions, "Source revision changed")
    print(f"PASS offline source checkpoint ({time.monotonic() - start:.1f}s). Both clones clean.")


if __name__ == "__main__":
    main()
