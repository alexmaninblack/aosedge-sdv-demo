# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Deliver one real Paperclip owner answer to its matching native AI-DLC checkpoint."""

import json
import os
import shutil
import subprocess
from pathlib import Path
from uuid import UUID

import tomllib
import project_team
import vision_checkpoint as watch
from vision_decision_host import snapshot
from vision_decisions import fingerprint
from vision_execution import check, digest, read

PROCESS = None


def authorize(cfg, last, q, rows):
    """Neither an agent recommendation nor an earlier owner response is a capability."""
    target = last["target"]
    check(q["id"] == last["interaction"] and q["issueId"] == cfg["parent"] == target["issueId"])
    check(q["companyId"] == cfg["company"] and q["kind"] == "request_confirmation")
    check(q["status"] in ("accepted", "rejected") and q["result"]["outcome"] == q["status"])
    check(q["effectiveResolverPolicy"] == q["resolverPolicy"] == "human_only")
    check(q["addresseeUserId"] == q["resolvedByUserId"] == cfg["owner"])
    check(not q.get("resolvedByAgentId") and q["resolvedAt"] and q["payload"]["target"] == target)
    check(q["idempotencyKey"] == last["event"] and q["continuationPolicy"] == "none")
    check(not any(item["status"] == "pending" for item in rows))
    check(len([item for item in rows if item["payload"].get("target") == target]) == 1)
    label = (
        q["payload"]["acceptLabel"] if q["status"] == "accepted" else q["payload"]["rejectLabel"]
    )
    if last.get("kind") == "plan":
        check(last["stage"] == target["key"] == "units-generation-plan")
        check(label == ("Approve plan" if q["status"] == "accepted" else "Revise plan"))
    else:
        check(
            label
            in (
                ("Approve requirements", "Approve stage")
                if q["status"] == "accepted"
                else ("Request changes",)
            )
        )
    return {
        "interaction": str(UUID(q["id"])),
        "target": target,
        "stage": last["stage"],
        "answer": q["status"],
        "label": label,
        "time": q["resolvedAt"],
        "owner": q["resolvedByUserId"],
        "documentDigest": last["digest"],
        "reason": q["result"].get("reason"),
    }


def receipt(board, cfg, last):
    scope = Path(cfg["scope"])
    check(watch.pending(scope) == last["stage"])
    actual = watch.owner_context(board, cfg, last)
    if actual is None:
        return None
    task, q, rows = actual
    check(task["originIssueId"] == cfg["chat"] and task["createdByAgentId"] == cfg["agent"])
    response = authorize(cfg, last, q, rows)
    if last.get("packet"):
        check(fingerprint(watch.load_packet(scope, last["stage"])) == last["packet"])
    else:
        check(last["stage"] == "requirements-analysis")
        snapshot(cfg)
        # Match the actual downloads too. A matching title is insufficient.
        doc = board.call("/api/issues/" + task["id"] + "/documents/" + last["target"]["key"])
        for name, ref in cfg["downloads"].items():
            check(
                ref in doc["body"]
                and digest(board.call(ref, raw=True)) == cfg["files"][name]["digest"]
            )
    return response


def prompt(record):
    check(record["answer"] == "accepted")
    stage = record["stage"]
    check(stage in ("requirements-analysis", "user-stories"))
    if stage == "requirements-analysis":
        work = """Proceed to User Stories under the existing plan. The owner accepted
the amended FR6 and FR7 with the remaining native review risks, including the
unfinished Product Lead review R-03. Do not mark any of those items resolved.
Produce the native User Stories artifacts in English. Include the operator,
the one-time recovery notice, negative and interleaved scenarios, admission
coverage, traceability to all FR and NFR entries, and clear acceptance criteria.
Use the actual supplied evidence under inputs/sdv-37. Check VP-UC-01, VP-RQ-02
and VP-TC-02, preserving VP-RQ-01 and VP-TC-01. Use the existing scope for
routine execution choices. The team may decide technical details within that
scope. If a separate human decision is required, stop and present it. For the
prescribed native review use a fresh independent reviewer session, never a
previous verdict or self-review. Record verification and the scope of any
limitations in inception/user-stories/stage-evidence.md before opening the
gate. Stop at the next actual human question. No Code Generation this turn."""
    else:
        work = """Proceed only to the initial Code Generation plan or the next
required human question. Plan the smallest scoped change for the assigned
Vision engineer. Do not implement, publish or write any product files.
No construction policy choice or plan approval has been made."""
    return (
        "$aidlc\nApprove\n\n"
        f"Relay of the authenticated Paperclip decision owner for {stage} only. "
        f"The owner selected {record['label']!r} in interaction {record['interaction']} "
        f"at {record['time']} for revision {record['target']['revisionId']}. "
        "Use the native engine to apply that one answer at the matching held "
        "gate only. If that exact stage is no longer waiting, stop. Keep the audit.\n\n"
        + work
        + "\n\nUse the installed workflow and hooks. Workflow artifacts only. Never edit "
        "engine state directly. No external tools, product checkout, network "
        "commands, hardware, deploy, Git operations, sign-off or approval of any "
        "other stage. Do not modify hook settings. Use English throughout. "
        "For new Vision material follow the project's NOTICE and AGENTS.md. "
        "Use SPDX-FileCopyrightText: 2026 maninblack and Apache-2.0 where applicable. "
        "Preserve existing attribution and do not rewrite historical review evidence. "
        "For the implementation plan account for both independent Perception publish "
        "call sites in the pinned source, the module entry point and the buffered "
        "pipeline. Require offline coverage of both or evidence of any exclusion."
    )


def invocation(aws, settings, folder, session=None):
    session = project_team.settings("native") if session is None else session
    # A fresh reviewer must be able to open the parent session. An ephemeral
    # parent has no saved rollout and can strand a native independent review.
    args = [
        shutil.which("codex"),
        "exec",
        "--ignore-rules",
        "--sandbox",
        "workspace-write",
        "--model",
        session["model"],
        "--json",
        "--output-last-message",
        str(folder / "native.md"),
    ]
    check(args[0] and aws.is_dir())
    options = [
        'approval_policy="never"',
        "sandbox_workspace_write.network_access=false",
        'model_provider="openai"',
        "model_reasoning_effort=" + json.dumps(session["effort"]),
        "features.default_mode_request_user_input=false",
        'web_search="disabled"',
        "features.multi_agent=true",
    ]
    servers = settings.get("mcp_servers", {})
    if servers:
        options.append(
            "mcp_servers={"
            + ", ".join(json.dumps(k) + " = { enabled = false }" for k in servers)
            + "}"
        )
    for opt in options:
        args += ["-c", opt]
    return args + ["-"]


def native_command(host, cfg, folder, session=None):
    """Prepare a network-disabled, trusted workflow command without starting it."""
    scope = Path(cfg["scope"])
    aws = scope.parents[4]
    check(aws.resolve() == aws and aws.parent == host.ROOT / "workspaces")
    trust = tomllib.loads((aws / ".codex/trust-seed.toml").read_text())
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    settings = tomllib.loads((home / "config.toml").read_text())
    installed = settings.get("hooks", {}).get("state", {})
    check(trust["hooks"]["state"])
    for key, value in trust["hooks"]["state"].items():
        name = key.replace("<PROJECT_DIR>", str(aws))
        check(installed.get(name, {}).get("trusted_hash") == value["trusted_hash"])
    cmd = invocation(aws, settings, folder, session)
    env = os.environ.copy()
    env["AIDLC_INSTALL_ROOT"] = str(host.ROOT / "aidlc-host/install")
    env["AIDLC_BIN_DIR"] = str(host.ROOT / "aidlc-host/bin")
    env["PATH"] = env["AIDLC_BIN_DIR"] + ":" + env["PATH"]
    return aws, cmd, env


def run(host, board, cfg, last, folder, record):
    global PROCESS
    aws, cmd, env = native_command(host, cfg, folder)
    check(receipt(board, cfg, last) == record)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    message = prompt(record)
    host.vd.journal(folder, "claim", "started")
    host.write(folder / "owner.json", record)
    (folder / "input.txt").write_text(message)
    with (folder / "input.txt").open("rb") as source, (folder / "native.jsonl").open("xb") as log:
        PROCESS = subprocess.Popen(
            cmd,
            cwd=aws,
            env=env,
            stdin=source,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    host.write(
        folder / "launch.json", {"pid": PROCESS.pid, "when": host.now(), "stage": record["stage"]}
    )
    host.audit(cfg["label"], "relayed " + record["stage"])


def tick(host, board, cfg, root):
    """Claim before launching. Reconcile from durable evidence after a restart."""
    global PROCESS
    last = watch.previous_receipt(root)
    if last.get("returned") or last["stage"] not in cfg["relayStages"]:
        return False
    scope = Path(cfg["scope"])
    folder = Path(cfg["relayRoot"]) / str(UUID(last["interaction"]))
    if (folder / "result.json").exists():
        if last["stage"] == "user-stories" and cfg.get("observePlan"):
            import vision_plan_review

            return vision_plan_review.tick(host, board, cfg, last, folder)
        return False
    if (folder / "claim.json").exists():
        if PROCESS is not None:
            if PROCESS.poll() is None:
                return True
            check(PROCESS.returncode == 0)
            PROCESS = None
        else:
            check((folder / "launch.json").exists())
            try:
                os.kill(read(folder / "launch.json")["pid"], 0)
                return True
            except ProcessLookupError:
                pass
        check((folder / "native.md").stat().st_size > 0)
        state = (scope / "aidlc-state.md").read_text().splitlines()
        check(f"- [x] {last['stage']} — EXECUTE" in state)
        host.write(
            folder / "result.json",
            {
                "stage": last["stage"],
                "interaction": last["interaction"],
                "nextHold": watch.pending(scope),
                "finished": host.now(),
                "summaryDigest": digest((folder / "native.md").read_bytes()),
            },
        )
        host.audit(cfg["label"], "confirmed " + last["stage"])
        return False
    if watch.pending(scope) != last["stage"]:
        return False
    record = receipt(board, cfg, last)
    if not record or record["answer"] != "accepted":
        return False
    run(host, board, cfg, last, folder, record)
    return True
