#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Resolve project responsibilities and execution settings without contacting Paperclip."""

import argparse
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
import project_profile as profiles  # noqa: E402

SESSIONS = {
    "native": "requirementsEngineer",
    "product": "requirementsEngineer",
    "product-lead": "projectAgent",
    "architect": "softwareArchitect",
    "delivery": "projectAgent",
    "aws-platform": "softwareArchitect",
    "architecture-reviewer": "independentReviewer",
}
EFFORTS = {"low", "medium", "high", "max", "ultra"}


def require(ok, reason):
    if not ok:
        raise ValueError("Invalid team policy. " + reason)


def validate(data):
    """Treat configuration as data. It cannot change decision rights or add commands."""
    require(
        isinstance(data, dict)
        and set(data) == {"version", "agents", "sessions"}
        and type(data["version"]) is int
        and data["version"] == 1,
        "Unknown schema.",
    )
    agents, sessions = data["agents"], data["sessions"]
    require(
        isinstance(agents, dict)
        and set(agents) == {"agent", "lead", "engineer", "qa", "reviewer", "runner"},
        "Unexpected Paperclip roster.",
    )
    require(
        isinstance(sessions, dict) and set(sessions) == set(SESSIONS),
        "Missing or extra specialist.",
    )
    for key, entry in agents.items():
        require(
            isinstance(entry, dict)
            and isinstance(entry.get("name"), str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 -]{1,90}", entry["name"]),
            "Missing agent.",
        )
        shared = {
            "name",
            "harness",
            "timeoutSeconds",
            "workingDirectory",
            "requiredEnvironmentNames",
        }
        if key == "runner":
            require(
                set(entry) == shared | {"command", "arguments"}
                and entry.get("harness") == "process",
                "A process cannot select a model.",
            )
        else:
            fields = shared | {"model", "effort", "extraArguments", "instructions", "tools"}
            if key in ("lead", "agent"):
                fields.add("appendInstructions")
            require(
                set(entry) == fields and entry.get("harness") == "codex_local", "Unknown harness."
            )
    require(len({agent["name"] for agent in agents.values()}) == len(agents), "Duplicate agent.")
    for name, row in sessions.items():
        require(
            isinstance(row, dict)
            and set(row) == {"model", "effort", "title", "responsibility"}
            and row["responsibility"] == SESSIONS[name]
            and isinstance(row["title"], str)
            and re.fullmatch(r"[A-Za-z][A-Za-z -]{1,60}", row["title"]),
            "Unexpected specialist responsibility.",
        )
    require(
        len({row["title"] for row in sessions.values()}) == len(sessions), "Duplicate specialist."
    )
    for entry in [*(a for k, a in agents.items() if k != "runner"), *sessions.values()]:
        require(
            isinstance(entry.get("model"), str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", entry["model"])
            and isinstance(entry.get("effort"), str)
            and entry["effort"] in EFFORTS,
            "Invalid model or thinking effort.",
        )
    return data


def load(directory=HERE):
    """Read the repository policy or the single manifest-managed host copy."""
    files = [p for p in (directory / "team.json", directory / "paperclip/team.json") if p.exists()]
    require(
        len(files) == 1 and files[0].resolve() == files[0] and files[0].is_file(),
        "Expected one local policy.",
    )
    return validate(json.loads(files[0].read_bytes(), object_pairs_hook=profiles.unique))


def settings(name, data=None):
    """Pin the exact execution policy used by this host session."""
    policy = load() if data is None else validate(data)
    row = policy["sessions"][name]
    return dict(
        model=row["model"],
        effort=row["effort"],
        responsibility=row["responsibility"],
        policy=profiles.digest(policy),
    )


def roster(profile, policy):
    """Return one human-readable view of configured agents, tools and specialist sessions."""
    profiles.validate(profile)
    validate(policy)
    actors = policy["agents"]
    lines = [
        "| Duty | Accountable agent | Executor | Model | Effort |",
        "| --- | --- | --- | --- | --- |",
    ]
    for key, actor in actors.items():
        duties = [name for name, slot in profile["roles"].items() if slot == key]
        label = ", ".join(re.sub("([A-Z])", r" \1", d).capitalize() for d in duties)
        if key == "agent":
            label = "Intake and return"
        if key == "runner":
            lines.append(f"| Protocol checks | Project lead | {actor['name']} | Process | None |")
            continue
        lines.append(
            f"| {label} | {actor['name']} | Paperclip | {actor['model']} | {actor['effort']} |"
        )
    for name, row in policy["sessions"].items():
        owner = actors[profile["roles"][row["responsibility"]]]["name"]
        executor = "Native AI-DLC" if name == "native" else "Delegated " + name
        lines.append(
            f"| {row['title']} | {owner} | {executor} | {row['model']} | {row['effort']} |"
        )
    return "\n".join(lines)


def work_record(proof, clarification=()):
    """Summarize actual advisory receipts for readers of the design document."""
    data = load()
    counts = {}
    seen = set()
    for row in [*clarification, *proof.values()]:
        require(row["session"] not in seen, "Repeated advisory session.")
        seen.add(row["session"])
        if "policy" not in row:
            continue
        name = row["role"].removeprefix("aidlc-").removesuffix("-agent")
        require(
            all(row.get(k) == v for k, v in settings(name, data).items()),
            "Session policy mismatch.",
        )
        item = data["sessions"][name]
        label = item["title"]
        counts[label] = counts.get(label, 0) + 1
    if not counts:
        return ""
    lines = [
        "## Specialist work",
        "",
        "Separate advisory sessions prepared this design. "
        "The coordinator decision and candidate reviews are recorded separately.",
        "",
        "| Work | Sessions | Responsible agent | Model | Effort |",
        "| --- | --- | --- | --- | --- |",
    ]
    for item in data["sessions"].values():
        title = item["title"]
        if title in counts:
            owner = data["agents"][profiles.ROLES[item["responsibility"]]]["name"]
            lines.append(
                f"| {title} | {counts[title]} | {owner} | {item['model']} | {item['effort']} |"
            )
    if len(seen) != sum(counts.values()):
        lines += ["", "Earlier receipts predate this policy and remain in the history."]
    return "\n\n" + "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True)
    print(roster(profiles.load(parser.parse_args().profile), load()))
