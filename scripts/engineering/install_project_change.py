#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Install the project handoff extension on the registered idle Vision delivery host."""

import fcntl
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tomllib

HERE = Path(__file__).resolve().parent
TOOL_MODULES = (
    "project_catalog.py",
    "project_change.py",
    "project_scope.py",
    "project_intake.py",
    "project_profile.py",
    "project_python.py",
)


def check(ok):
    if not ok:
        raise ValueError("Check the installed revision, worker and registered roles")


def ready(status):
    """A healthy worker may already have resumed a waiting assignment at startup."""
    count = status.get("active")
    return status.get("state") == "ready" and type(count) is int and count >= 0


def idle_transfer(root):
    """Reserve the driver's existing lock while changing the local installation."""
    path = root / "evidence/coordinator/native-transfer.lock"
    check(path.resolve() == path)
    stream = path.open("a")
    try:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as error:
        stream.close()
        raise ValueError(
            "An isolated project handoff is active. Keep the worker running."
        ) from error
    return stream


def put(path, data):
    tmp = path.with_name(path.name + ".change-tmp")
    with tmp.open("xb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    os.replace(tmp, path)


def tool_config(text):
    """Retire the experiment without altering other MCP servers or their permissions."""
    expected = tomllib.loads(text)
    data = expected["mcp_servers"]["sdv_feature"]
    keep = ["feature_progress", "delegate_project_change"]
    retired = "delegate_vision_feature"
    check(
        set(data["enabled_tools"]) <= {*keep, retired}
        and "feature_progress" in data["enabled_tools"]
    )
    section = "[mcp_servers.sdv_feature]"
    prefix, sep, body = text.partition(section)
    check(sep and body)
    block, rest = re.split(r"(?=^\[)", body, 1, flags=re.M)
    block, count = re.subn(
        r"^enabled_tools\s*=.*$",
        "enabled_tools = " + json.dumps(keep),
        block,
        flags=re.M,
    )
    check(count == 1)
    if "tool_timeout_sec" in data and data["tool_timeout_sec"] < 105:
        block, count = re.subn(
            r"^tool_timeout_sec\s*=.*$", "tool_timeout_sec = 105", block, flags=re.M
        )
        check(count == 1)
        data["tool_timeout_sec"] = 105
    rest = re.sub(
        r"^\[mcp_servers\.sdv_feature\.tools\.delegate_vision_feature\]\n[^\[]*",
        "",
        rest,
        flags=re.M,
    )
    result = prefix + section + block + rest
    if keep[1] not in data["tools"]:
        result += (
            '\n[mcp_servers.sdv_feature.tools.delegate_project_change]\napproval_mode = "approve"\n'
        )
    data["enabled_tools"] = keep
    data["tools"].pop(retired, None)
    data["tools"].setdefault(keep[1], {"approval_mode": "approve"})
    for name, tool in (
        ("sdv_lab", "start_vision_delivery"),
        ("sdv_execution", "start_coverage_work"),
    ):
        server = expected["mcp_servers"].get(name)
        if not server or tool not in server["enabled_tools"]:
            continue
        server["enabled_tools"].remove(tool)
        server["tools"].pop(tool, None)
        header = f"[mcp_servers.{name}]"
        prefix, sep, body = result.partition(header)
        check(sep and body)
        block, rest = re.split(r"(?=^\[)", body, 1, flags=re.M)
        block, count = re.subn(
            r"^enabled_tools\s*=.*$",
            "enabled_tools = " + json.dumps(server["enabled_tools"]),
            block,
            flags=re.M,
        )
        check(count == 1)
        rest = re.sub(
            r"^" + re.escape(f"[mcp_servers.{name}.tools.{tool}]") + r"\n[^\[]*",
            "",
            rest,
            flags=re.M,
        )
        result = prefix + header + block + rest
    check(tomllib.loads(result) == expected and set(data["tools"]) == set(keep))
    return result


def render_instructions(content, suffix):
    """Retire only known one-off routes. Preserve operator and security instructions."""
    obsolete = {
        "## Enrolled local feature requests",
        "## Delegated Assessment recovery work",
        "## Vision delivery in this conversation",
        "## SDV-37 native decision handoff",
    }
    prefix = content.split(suffix.splitlines()[0])[0]
    sections = re.split(r"(?m)(?=^## )", prefix)
    prefix = "".join(
        section for section in sections if section and section.splitlines()[0] not in obsolete
    )
    prefix = prefix.replace(
        "The separate replay and intake commands still require their exact owner\nmessages. The read-only discovery tools",
        "The read-only discovery tools",
    )
    prefix = prefix.replace(" The paused Native Codex Test is experimental.", "")
    result = prefix.rstrip() + "\n\n" + suffix
    check(
        all(
            old not in result
            for old in ("delegate_vision_feature", "start_coverage_work", "start_vision_delivery")
        )
    )
    return result


def host_profile(name):
    """This installer owns a single existing host. Never rebind it to another product."""
    import project_profile as profiles

    profile = profiles.load(name)
    check(profile["id"] == "vision-pilot" and profile["workflow"] == "vision-aidlc")
    check(
        profile["branch"] == "main"
        and profile["verification"]["suite"] == "tools/check.py"
        and profile["verification"]["dependencies"] == "requirements-test.txt"
        and profile["testRoot"] == "tests"
        and profile["documentRoot"] == "docs"
    )
    return profile


def retired_routes(root, manifest):
    """Retire the old intake and only the completed SDV-66 verification enrollment."""
    retired = {}
    for key in (
        "paperclip/agent-tools/vision-feature/catalog.json",
        "paperclip/agent-tools/vision-feature/recheck.json",
        "deployment/vision-delivery/recheck.json",
    ):
        path = root / key
        check(path.resolve() == path)
        if not path.exists():
            continue
        raw = path.read_bytes()
        check(manifest.get(key) == hashlib.sha256(raw).hexdigest())
        if key.startswith("deployment/"):
            folder = json.loads(raw)["folder"]
            if folder != "coordinator/SDV-AUTONOMY-007/run":
                continue
            receipt = root / "evidence" / folder / "completed.json"
            if not receipt.is_file():
                continue
            check(receipt.resolve() == receipt)
            result = json.loads(receipt.read_bytes())
            check(
                result["task"] == "SDV-66"
                and result["delivery"]["comment"]
                and result["links"]["Task"] == "/SDV/issues/SDV-66"
            )
        retired[path] = raw
    return retired


def feed_helpers(root):
    """Upgrade an existing optional feed without provisioning a new project."""
    directory = root / "workspaces/vision-specification-0.8.0/feed"
    if not (directory / "index.json").is_file():
        return {}
    check(directory.resolve() == directory)
    return {
        directory / name: (HERE / "paperclip/specification-feed" / name).read_bytes()
        for name in ("monitor.py", "refresh.py")
    }


def configure(root, evidence, project_name):
    """Update only scoped tools and revision-checked instructions. Keep a rollback copy."""
    os.umask(0o077)
    # A reserved, isolated handoff is excluded from the polling worker's active count.
    with idle_transfer(root):
        pass
    # Resolve the incoming package before importing the outgoing worker.
    sys.path.insert(0, str(HERE))
    import project_profile as profiles
    import project_sources
    import project_team

    profile = host_profile(project_name)
    team = project_team.load(HERE)
    rt = root / "deployment/vision-delivery"
    at = root / "paperclip/agent-tools"
    sys.path[:0] = [str(rt / "release/scripts/engineering"), str(rt)]
    import vision_delivery as vd
    import host

    cfg = vd.read(rt / "execution.json")
    board = vd.Board(root / "credentials/first-owner.json")
    check(board.user == cfg["owner"])
    reg = rt / "registry/files.json"
    manifest = vd.read(reg)
    host.installed()

    def control(action):
        return subprocess.check_output(
            [sys.executable, "-I", "-B", str(rt / "worker.py"), action],
            text=True,
            timeout=82,
        )

    def entry(role, *args):
        path = "/api/agents/" + cfg[role] + "/instructions-bundle/file"
        if not args:
            return board.call(path + "?path=AGENTS.md")
        rev, text = args
        board.call(path, "PUT", dict(path="AGENTS.md", content=text, baseRevisionId=rev))
        check(entry(role)["content"] == text)

    data = {rt / "team.json": (json.dumps(team, indent=2) + "\n").encode()}
    data[rt / "host.py"] = (HERE / "paperclip/vision-delivery/host.py").read_bytes()
    for stem in (
        "vision_decision_host",
        "vision_decisions",
        "vision_execution",
        "vision_recheck",
        "vision_dispatch",
        "project_delivery",
        "vision_workflow",
        "project_stages",
        "project_documents",
        "project_workflow",
        "project_candidate",
        "project_method",
        "project_parity",
        "project_rework",
        "project_unit",
        "project_regression",
        "project_performance",
        "project_exception",
        "project_defer",
        "project_delegated",
        "project_handoff",
        "project_roles",
        "project_team",
        "project_questions",
        "project_recovery",
        "project_escalation",
        "project_transfer",
        "project_feedback",
        "project_resolution",
        "project_guard_trial",
        "project_correction",
        "project_finish",
        "vision_relay",
        "project_change",
        "project_scope",
        "project_intake",
        "project_profile",
        "project_python",
        "project_sources",
        "project_catalog",
    ):
        path = HERE / (stem + ".py")
        data[rt / path.name] = path.read_bytes()
    record = profiles.registration(profile, cfg)
    registration = (json.dumps(record, indent=2) + "\n").encode()
    data[rt / "project-registration.json"] = registration
    for sub in ("vision-feature", "vision-execution"):
        check(profiles.registration(profile, vd.read(at / sub / "binding.json")) == record)
        data[at / sub / "project-registration.json"] = registration
        for filename in TOOL_MODULES:
            if filename == "project_catalog.py" and sub != "vision-feature":
                continue
            data[at / sub / filename] = data[rt / filename]
    feature_binding = at / "vision-feature/binding.json"
    previous_binding = vd.read(feature_binding)
    for field in ("requestHash", "requirement", "trace"):
        previous_binding.pop(field, None)
    check(profiles.registration(profile, previous_binding) == record)
    data[feature_binding] = (json.dumps(previous_binding, indent=2) + "\n").encode()
    retired = retired_routes(root, manifest)
    for path in retired:
        del manifest[str(path.relative_to(root))]
    project = board.call("/api/projects/" + cfg["project"])
    draft = vd.read(at / "sdv-coordinator/evidence.json")["draft"]
    # Preflight the source registration without pinning a stale runtime catalog.
    project_sources.catalog(profile, host, cfg, draft, project)
    data[at / "vision-feature/feature.py"] = (HERE / "project_feature.py").read_bytes()
    data[at / "vision-execution/vision_execution.py"] = data[rt / "vision_execution.py"]
    data[at / "vision-decisions/vision_decisions.py"] = data[rt / "vision_decisions.py"]
    config = at / "sdv-coordinator/workspace/.codex/config.toml"
    data[config] = tool_config(config.read_text()).encode()
    for path in (
        at / "sdv-coordinator/evidence.json",
        at / "vision-feature/binding.json",
        at / "vision-execution/binding.json",
    ):
        manifest[str(path.relative_to(root))] = vd.digest(path.read_bytes())
    # Include the reader in the same backup and rollback. It is optional and its
    # availability must not become a prerequisite for agent work.
    helpers = feed_helpers(root)
    data.update(helpers)
    for path, content in data.items():
        check(path.resolve() == path)
        if path.suffix == ".py":
            compile(content, str(path), "exec")
        key = str(path.relative_to(root))
        if path not in helpers or key in manifest:
            manifest[key] = vd.digest(content)
    data[reg] = (json.dumps(manifest, indent=2) + "\n").encode()
    # Preserve unchanged Paperclip tools, connection configuration and file metadata.
    data = {p: raw for p, raw in data.items() if not p.exists() or p.read_bytes() != raw}
    original = {p: p.read_bytes() if p.exists() else None for p in data}
    original.update(retired)
    instructions = {}
    for role, name in (("agent", "coordinator"), ("lead", "lead")):
        check(board.call("/api/agents/" + cfg[role])["status"] == "idle")
        item = entry(role)
        text = (HERE / ("project-change-" + name + ".md")).read_text()
        suffix = text[text.index("## ") :]
        body = render_instructions(item["content"], suffix)
        instructions[role] = item, body
    state = json.loads(control("status"))
    check(state["state"] == "ready" and state["active"] == 0)
    evidence.mkdir(mode=0o700, parents=True, exist_ok=False)
    for path, raw in original.items():
        if raw is not None:
            dest = evidence / "backup" / path.relative_to(root)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)
    for role, (item, _) in instructions.items():
        host.write(evidence / (role + ".json"), item)
    print(control("stop"), flush=True)
    try:
        guard = idle_transfer(root)
    except BaseException:
        print(control("start"), flush=True)
        raise
    try:
        for path, content in data.items():
            check((path.read_bytes() if path.exists() else None) == original[path])
            put(path, content)
        for path, expected in retired.items():
            check(path.read_bytes() == expected)
            path.unlink()
        host.installed()
        check(all(path.read_bytes() == raw for path, raw in helpers.items()))
        for role, (item, body) in instructions.items():
            if item["content"] != body:
                entry(role, item["revision"]["id"], body)
        guard.close()
        status = json.loads(control("start"))
        check(ready(status))
        host.write(
            evidence / "installed.json",
            dict(
                profile=profiles.identity(profile),
                roles=profiles.roster(profile, cfg),
                previous=state,
                current=status,
                manifest=hashlib.sha256(reg.read_bytes()).hexdigest(),
                revisions={r: entry(r)["revision"]["id"] for r in instructions},
            ),
        )
        print(status)
    except BaseException:
        control("stop")
        for path, raw in original.items():
            if raw is not None:
                put(path, raw)
            elif path.exists() and path.read_bytes() == data[path]:
                path.unlink()
        try:
            for role, (item, body) in instructions.items():
                current = entry(role)
                if current["content"] == body and body != item["content"]:
                    entry(role, current["revision"]["id"], item["content"])
        finally:
            guard.close()
            print(control("start"))
        raise


if __name__ == "__main__":
    configure(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3])
