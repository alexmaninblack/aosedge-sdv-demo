# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Trusted project definitions and local, identity-bound Paperclip registrations."""

import hashlib
import json
from pathlib import Path, PurePosixPath
import re

import project_python

ADAPTERS = {"python-unittest": project_python}

HERE = Path(__file__).resolve().parent
REGISTRATION = HERE / "project-registration.json"
BINDINGS = (
    "company",
    "project",
    "workspace",
    "owner",
    "chat",
    "agent",
    "lead",
    "engineer",
    "qa",
    "reviewer",
    "runner",
)
ROLES = {
    "projectAgent": "lead",
    "requirementsEngineer": "lead",
    "softwareArchitect": "lead",
    "softwareEngineer": "engineer",
    "verificationEngineer": "qa",
    "independentReviewer": "reviewer",
}
KEYS = {
    "schemaVersion",
    "id",
    "name",
    "repository",
    "branch",
    "specification",
    "snapshotPrefix",
    "contract",
    "components",
    "sharedRoots",
    "testRoot",
    "documentRoot",
    "roles",
    "runtime",
    "verification",
    "adapter",
    "workflow",
    "deliveryLabel",
    "branchSuffix",
}


def require(condition, reason):
    if not condition:
        raise ValueError("Invalid project profile. " + reason)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate field.")
        result[key] = value
    return result


def digest(record):
    raw = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def path(value):
    """Allow literal relative Git paths, never pathspecs, traversal or options."""
    require(
        isinstance(value, str)
        and len(value) <= 240
        and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)*", value),
        "Unsafe path.",
    )
    return PurePosixPath(value)


def validate(profile):
    """Validate all ownership boundaries before invoking any adapter."""
    require(
        isinstance(profile, dict) and set(profile) in (KEYS, KEYS | {"intake"}),
        "Unexpected or missing fields.",
    )
    require(
        type(profile["schemaVersion"]) is int and profile["schemaVersion"] == 1,
        "Unsupported version.",
    )
    require(
        all(
            isinstance(profile[key], str)
            for key in KEYS
            - {"schemaVersion", "roles", "sharedRoots", "components", "verification"}
        ),
        "Expected text fields.",
    )
    for key in ("id", "branchSuffix", "snapshotPrefix", "workflow", "branch"):
        require(re.fullmatch(r"[a-z][a-z0-9-]{0,62}", profile[key]), "Invalid identifier.")
    for key in ("name", "deliveryLabel"):
        require(
            re.fullmatch(r"[A-Za-z][A-Za-z0-9 -]{1,63}", profile[key]),
            "Invalid display text.",
        )
    require(
        re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9_.-]*",
            profile["repository"],
        )
        and not profile["repository"].endswith(".git"),
        "Invalid GitHub repository.",
    )
    verification = profile["verification"]
    require(
        isinstance(verification, dict)
        and set(verification) == {"mode", "suite", "dependencies", "deliveryLimit"}
        and verification["mode"] == "offline"
        and verification["deliveryLimit"] == "draft",
        "Expected offline verification and draft-only delivery.",
    )
    suite = path(verification["suite"])
    dependencies = path(verification["dependencies"])
    require(
        suite != dependencies and suite.suffix in adapter(profile).EXTENSIONS,
        "Invalid verification inputs.",
    )
    require(
        profile["roles"] == ROLES and profile["runtime"] == "paperclip-agent-settings",
        "Unsupported role assignment or runtime.",
    )
    for key in ("contract", "specification"):
        require(path(profile[key]).suffix == ".json", "Expected a JSON input.")
    require(isinstance(profile["sharedRoots"], list), "Expected common source roots.")
    roots = [
        path(v) for v in [*profile["sharedRoots"], profile["testRoot"], profile["documentRoot"]]
    ]
    components = profile["components"]
    require(isinstance(components, dict) and components, "No components.")
    for name, item in components.items():
        require(
            re.fullmatch(r"[A-Za-z][A-Za-z0-9 _-]{0,63}", name)
            and isinstance(item, dict)
            and set(item) == {"entry", "references"},
            "Invalid component.",
        )
        entry = path(item["entry"])
        require(
            len(entry.parts) >= 2 and entry.suffix in adapter(profile).EXTENSIONS,
            "Invalid component entry.",
        )
        roots.append(entry.parent)
        refs = item["references"]
        require(
            isinstance(refs, list)
            and all(
                path(ref).suffix in adapter(profile).EXTENSIONS
                and any(
                    path(ref).is_relative_to(root)
                    for root in [
                        entry.parent,
                        *[path(s) for s in profile["sharedRoots"]],
                        path(profile["testRoot"]),
                    ]
                )
                for ref in refs
            ),
            "Reference outside the component or shared inputs.",
        )
    require(
        len({name.casefold() for name in components}) == len(components),
        "Ambiguous component.",
    )
    if "intake" in profile:
        policy = profile["intake"]
        require(isinstance(policy, dict) and 0 < len(policy) <= 100, "Invalid intake catalog.")
        for label, item in policy.items():
            require(
                isinstance(label, str)
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 -]{1,63}", label)
                and isinstance(item, dict)
                and {"requirement", "module", "signals"}
                <= item.keys()
                <= {"requirement", "module", "signals", "diagnostic"}
                and isinstance(item["requirement"], str)
                and re.fullmatch(r"[A-Z][A-Z0-9-]{1,63}", item["requirement"])
                and all(
                    isinstance(item[k], str) and re.fullmatch(r"[a-z_][a-z0-9_]{1,35}", item[k])
                    for k in ("module", "diagnostic")
                    if k in item
                )
                and isinstance(item["signals"], list)
                and 0 < len(item["signals"]) <= 64
                and all(
                    isinstance(s, str) and re.fullmatch(r"(?:\w+\*? ){0,5}\w+\*?", s)
                    for s in item["signals"]
                ),
                "Invalid intake topic.",
            )
    protected = {suite, dependencies, path(profile["contract"]), path(profile["specification"])}
    require(
        len(protected) == 4
        and all(not item.is_relative_to(root) for item in protected for root in roots),
        "Verification or specification input overlaps an editable root.",
    )
    for i, root in enumerate(roots):
        for other in roots[:i]:
            a, b = [PurePosixPath(str(p).casefold()) for p in (root, other)]
            require(
                not (a.is_relative_to(b) or b.is_relative_to(a)),
                "Overlapping source or output roots.",
            )
    return profile


def load(name):
    """Load a versioned definition by slug from the trusted source tree."""
    require(re.fullmatch(r"[a-z][a-z0-9-]{0,62}", name), "Unknown project.")
    source = HERE / "profiles" / (name + ".json")
    require(source.resolve() == source and source.is_file(), "Missing project definition.")
    profile = validate(json.loads(source.read_bytes(), object_pairs_hook=unique))
    require(profile["id"] == name, "Project identifier mismatch.")
    return profile


def registration(profile, cfg):
    """Bake the same local registration into each tool without shipping account IDs in Git."""
    validate(profile)
    identities = {k: cfg.get(k) for k in BINDINGS}
    require(
        all(isinstance(v, str) and v.strip() for v in identities.values()),
        "Missing binding.",
    )
    actors = [identities[k] for k in ("agent", "lead", "engineer", "qa", "reviewer", "runner")]
    require(
        len(set(actors)) == len(actors),
        "Coordinator, lead, engineer, QA, reviewer and runner must be independent.",
    )
    return dict(profile=profile, revision=digest(profile), binding=digest(identities))


def registered(cfg):
    """Resolve only a registration made locally for this exact company, chat and team."""
    record = read_record()
    require(record == registration(record["profile"], cfg), "Stale profile or binding.")
    return record["profile"]


def read_record():
    require(
        REGISTRATION.is_file() and REGISTRATION.resolve() == REGISTRATION,
        "Missing registration.",
    )
    record = json.loads(REGISTRATION.read_bytes(), object_pairs_hook=unique)
    require(
        isinstance(record, dict) and set(record) == {"profile", "revision", "binding"},
        "Invalid registration.",
    )
    require(
        record["revision"] == digest(validate(record["profile"])),
        "Changed registration.",
    )
    return record


def pinned(pins):
    profile = read_record()["profile"]
    require(
        pins.get("profile") == identity(profile),
        "Source belongs to another profile revision.",
    )
    return profile


def adapter(profile):
    # Configuration cannot name a module, executable or shell command.
    require(profile["adapter"] in ADAPTERS, "Unsupported adapter.")
    return ADAPTERS[profile["adapter"]]


def identity(profile):
    return dict(id=profile["id"], revision=digest(profile))


def component(profile, name):
    require(name in profile["components"], "Unknown component.")
    return profile["components"][name]


def roster(profile, cfg):
    """Map each responsibility to its accountable Paperclip identity."""
    registration(profile, cfg)
    return {role: cfg[key] for role, key in profile["roles"].items()}


def check_trace(profile, draft):
    names = {req["component"] for req in draft["requirements"]}
    require(
        names == set(profile["components"]),
        "Specification and component ownership disagree.",
    )
