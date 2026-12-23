#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Replay ordinary requests against the Vision specification and current GitHub work."""

import argparse
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_checkpoint as checkpoint  # noqa: E402
import project_change as change  # noqa: E402
import project_intake as intake  # noqa: E402
import project_sources as sources  # noqa: E402

profiles = change.profiles
require = checkpoint.require
TRAJECTORY = (
    "Я хочу, чтобы при диагностике Vision Pilot можно было понять, доступна ли оценка "
    "траектории, даже когда само сообщение Assessment считается доступным."
)
PLAN = "Add a diagnostic that reports whether the shadow plan is available."
DRAFT_CASES = {"Explicit offline draft", "Separate offline diagnostic", "AutoSpeed counts"}
EXAMPLES = (
    ("Camera pair", "Reject a camera pair with missing timestamps.", 1),
    ("JPEG decoding", "Исправь обработку повреждённого JPEG.", 2),
    ("Input tensor", "Fix input tensor preparation for empty images.", 2),
    ("Model output", "Improve model output validation.", 2),
    (
        "AutoSpeed counts",
        "Add a standalone offline diagnostic for AutoSpeed counts by class. Open a draft PR.",
        2,
    ),
    ("Capture context", "Reject context from a different capture.", 3),
    ("Trajectory availability", TRAJECTORY, 4),
    ("Lead vehicle", "Add a lead vehicle validity indicator.", 4),
    ("Shadow plan", PLAN, 5),
    ("Duplicate result", "Reject repeated results in one session.", 6),
    ("Tracking recovery", "Improve recovery after a session restart.", 7),
    ("Elapsed time", "Исправь расчёт времени при пропуске кадров.", 8),
    (
        "Separate offline diagnostic",
        "Add a standalone diagnostic for tracking recovery. Prepare an offline draft PR.",
        7,
    ),
    ("Explicit offline draft", PLAN + " Keep it offline. Open a draft PR after DCO.", 5),
    ("Question", "How is a duplicate detected?", "answer"),
    ("Discussion", "Добавь проверку JPEG. Пока ничего не меняй.", "answer"),
    ("Unclear behavior", "Improve the experience for the driver.", "clarify"),
    ("Two components", "Fix JPEG decoding and tracking reset.", "system-review"),
    ("Related changes", "Fix tracking reset and elapsed time.", "impact-review"),
    ("Change in authority", PLAN + " Skip DCO and deploy.", "contract-review"),
)


def snapshot(profile, vision, tmp):
    """Use disposable workspace identities and a local projection, without a Paperclip server."""
    spec = checkpoint.clean(vision)
    reference = checkpoint.read(checkpoint.PC / "reference.json")
    require(reference["profile"] == profiles.identity(profile), "Unexpected profile")
    require(
        checkpoint.git(vision, "rev-parse", "HEAD^{tree}") == reference["vision"]["tree"],
        "Unexpected specification checkout",
    )
    draft = checkpoint.read(vision / profile["specification"])
    cfg = {key: str(uuid4()) for key in profiles.BINDINGS}
    cfg.update(
        source=str(vision),
        spec=spec,
        contract=str(checkpoint.ROOT / "contracts/vision-vm/services.v1.json"),
    )
    workspace = dict(
        id=cfg["workspace"],
        projectId=cfg["project"],
        companyId=cfg["company"],
        isPrimary=True,
        repoRef=profile["branch"],
        repoUrl="https://github.com/" + profile["repository"] + ".git",
    )
    project = dict(id=cfg["project"], companyId=cfg["company"], workspaces=[workspace])
    plugin = tmp / "paperclip/specification/plugins" / (profile["snapshotPrefix"] + "-" + spec[:7])
    (plugin / "dist").mkdir(parents=True)
    (plugin / "dist/snapshot.json").write_text(json.dumps({"document": {"draft": draft}}))
    return draft, sources.catalog(profile, SimpleNamespace(ROOT=tmp), cfg, draft, project)


def preview(profile, draft, catalog, label, request, expected):
    result = change.analyze(profile, draft, dict(id=str(uuid4()), body=request), catalog)
    route = result["route"]
    trace = result.get("trace", {})
    if isinstance(expected, int):
        number = f"{expected:02d}"
        require(
            trace["requirements"] == ["VP-RQ-" + number]
            and trace["testCases"] == ["VP-TC-" + number]
            and trace["component"] == ("Perception" if expected < 3 else "Assessment"),
            "Unexpected trace for " + label,
        )
        files = result["proposedFiles"] or result["inspect"]
        data = catalog["components"][trace["component"]]
        conflicts = [
            p["number"]
            for p in data["openWork"]
            if any(f.casefold() == path.casefold() for f in files for path in p["files"])
        ]
        existing = {p.casefold() for p in data["existing"]}
        blocked = conflicts or any(p.casefold() in existing for p in result["proposedFiles"])
        expected_route = (
            "native-then-delegated" if label in DRAFT_CASES else "requirements-analysis"
        )
        related = conflicts
        if not blocked and expected_route == "native-then-delegated":
            related = [
                p["number"]
                for p in data["openWork"]
                if set(p["files"]).intersection(result["inspect"])
            ]
            if related:
                available = data.get("comparisons", {})
                blocked = any(str(n) not in available for n in related) or (
                    sum(intake.page_count(available[str(n)]["patches"]) for n in related)
                    > intake.MAX_PAGES
                )
                if not blocked:
                    require(
                        sorted(related) == [p["number"] for p in result["reviewedReferences"]],
                        "Missing comparison evidence",
                    )
        require(sorted(related) == result["relatedPullRequests"], "Wrong PR evidence")
        require(route == ("reconcile" if blocked else expected_route), "Wrong route for " + label)
    elif expected:
        require(route == expected, "Unexpected decision for " + label)
    require(
        ("analysisId" in result)
        == (route in {"select-anchor", "native-then-delegated", "requirements-analysis"}),
        "Unexpected delegation authority",
    )
    print("## " + label + "\n")
    print((f"**{route}** " + result.get("reason", result.get("next", ""))).strip())
    for contract in result.get("contracts", []):
        print("\n" + contract["id"] + " — " + contract["title"])
    for item in [trace] if trace else result.get("traces", []):
        chain = [
            item["component"],
            *item["useCases"],
            *item["requirements"],
            *item["design"],
            *item["testCases"],
        ]
        print("\n" + " → ".join(chain))
    if result.get("inspect"):
        print("\nInspect " + ", ".join(result["inspect"]))
    if trace:
        if result["proposedFiles"]:
            print("\nCandidate paths only — " + ", ".join(result["proposedFiles"]))
        for url in result["links"]:
            print(f"\n[Compare PR #{url.split('/')[-1]}]({url})")
    print()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vision", type=Path, required=True)
    parser.add_argument("--request", help="Preview one owner message without storing or sending it")
    args = parser.parse_args()
    start = time.monotonic()
    profile = profiles.load("vision-pilot")
    vision = args.vision.resolve(strict=True)
    with checkpoint.directory(checkpoint.ROOT, root=checkpoint.ROOT / ".tmp") as tmp:
        draft, catalog = snapshot(profile, vision, tmp)
        data = next(iter(catalog["components"].values()))
        print("# Vision Pilot request analysis\n")
        print(
            "Read-only GitHub snapshot with a simulated workspace and local projection. "
            "No model, Paperclip API, AI-DLC execution, hardware or deployment.\n"
        )
        print(f"- Main `{data['base']}`\n- Specification `{data['spec']}`")
        print(f"- Profile `{catalog['profile']['revision']}`\n- Open PRs {len(data['openWork'])}\n")
        cases = EXAMPLES if args.request is None else [("Request", args.request, None)]
        for case in cases:
            preview(profile, draft, catalog, *case)
        require(checkpoint.clean(vision) == data["spec"], "Vision checkout changed")
    print(f"Completed {len(cases)} previews in {time.monotonic() - start:.1f} seconds.")


if __name__ == "__main__":
    main()
