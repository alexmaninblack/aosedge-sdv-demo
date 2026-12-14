#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Reconcile one enrolled Vision offline run. Inspect by default, never merge."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.request import (HTTPCookieProcessor, HTTPRedirectHandler,
                            ProxyHandler, Request, build_opener)
from uuid import NAMESPACE_URL, uuid5

STAGE = "build-and-test"
SERVER = "http://127.0.0.1:3120"
REPO = "alexmaninblack/vision-pilot-services"
FILES = ("build-instructions.md", "integration-test-instructions.md",
         "build-and-test-summary.md", "test-results.md", "cross-unit-traceability.md")
UUID = r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"


class Hold(Exception):
    """The evidence is incomplete, stale or inconsistent. Do not write."""


def require(condition, reason):
    if not condition:
        raise Hold(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def only(items, reason):
    rows = list(items)
    require(len(rows) == 1, reason)
    return rows[0]


def validate_decision(gate, owner, issue, document, interactions):
    """Bind the latest human answer to the exact approved report and issue."""
    require(gate["stage"] == STAGE and issue["id"] == gate["issueId"],
            "Unexpected issue or stage")
    require(document["id"] == gate["documentId"] and
            document["latestRevisionId"] == gate["revision"] and
            digest(document["body"].strip().encode()) == gate["contentSha256"],
            "The reviewed report changed")
    question = only((q for q in interactions if q["id"] == gate["interaction"]),
                    "Expected one enrolled decision")
    target = question["payload"]["target"]
    require(question["kind"] == "request_confirmation" and
            question["payload"]["acceptLabel"] == "Approve" and
            question["effectiveResolverPolicy"] == question["resolverPolicy"] == "human_only" and
            gate["sha"][:7] in question["payload"]["prompt"] and
            "Build and Test" in question["payload"]["prompt"] and
            question["addresseeUserId"] == owner and owner and
            target["type"] == "issue_document" and target["issueId"] == issue["id"] and
            target["documentId"] == gate["documentId"] and
            target["key"] == gate["document"] and target["revisionId"] == gate["revision"],
            "The confirmation does not match the project owner and target")
    for item in interactions:
        if item["id"] == question["id"]:
            continue
        other = (item.get("payload") or {}).get("target") or {}
        require(item["status"] != "pending" and not (
            other.get("documentId") == document["id"] and
            item["createdAt"] >= question["createdAt"]), "A newer or pending decision exists")
    if question["status"] == "pending":
        return "waiting"
    require(question.get("resolvedByUserId") == owner and not question.get("resolvedByAgentId")
            and question.get("resolvedAt"), "Expected the project owner's decision")
    outcome = question["status"]
    require(outcome in ("accepted", "rejected") and question["result"]["outcome"] == outcome,
            "Unsupported or inconsistent decision")
    return outcome


def validate_results(gate, run, task, packet, receipt, logs, limits, *, active=False):
    """Check the runner identity, immutable source and both raw test logs."""
    require(task["parentId"] == gate["issueId"] and task["identifier"] == gate["qaTask"] and
            run["id"] == gate["qaRun"] == packet["runId"] and
            task["id"] == packet["issueId"] == run["contextSnapshot"]["issueId"] and
            run["agentId"] == packet["agentId"] == task["assigneeAgentId"] == limits["qaAgent"]
            and run["status"] == ("running" if active else "succeeded"),
            "QA run identity or assignment changed")
    require(receipt["candidate"] == packet["candidate"] == gate["sha"] and
            receipt["tree"] == gate["tree"] and receipt["result"] == "passed" and
            receipt["repository"] == f"https://github.com/{REPO}.git", "Unexpected QA receipt")
    suites = (("source", "macosArm64Source", "denied by macOS sandbox"),
              ("linux", "linuxArm64Protocol", "disabled"))
    for label, key, network in suites:
        info = receipt["checks"][key]
        raw = logs[label]
        n = limits[label]
        require(type(n) is int and n > 0 and info["tests"] == n and
                info["exitCode"] == 0 and info["passed"] is True and
                info["network"] == network and digest(raw) == info["logSha256"] and
                re.findall(rb"^Ran (\d+) tests? in ", raw, re.M) == [str(n).encode()] and
                raw.rstrip().endswith(b"\nOK") and
                not re.search(rb"^(?:FAIL|ERROR)|\.\.\. skipped", raw, re.M),
                "Missing, failed or mismatched " + label + " checks")
    require(receipt["checks"]["linuxArm64Protocol"]["imageId"] == limits["image"],
            "Unexpected Linux image")


def native_phase(gate, audit, status):
    """Only acknowledge completion for the enrolled approval, never a prior cycle."""
    records = audit.split("\n---\n")
    gates = [i for i, row in enumerate(records)
             if "**Event**: STAGE_AWAITING_APPROVAL" in row]
    require(gates, "Missing native approval checkpoint")
    checkpoint = records[gates[-1]]
    require("**Stage**: build-and-test\n" in checkpoint and
            "**Next Stage**: none\n" in checkpoint and
            "**Open Decisions**: 0\n" in checkpoint and
            f"**Question Id**: {gate['nativeQuestion']}\n" in checkpoint and
            "=failed" not in checkpoint, "Wrong native gate or unresolved checks")
    later = records[gates[-1] + 1:]
    events = []
    for row in later:
        match = re.search(r"^\*\*Event\*\*: (\w+)$", row, re.M)
        if match:
            events.append((match[1], row))
    require(not any(event in ("GATE_REJECTED", "STAGE_REVISING") for event, _ in events),
            "Native revision requires fresh evidence")
    if status == "Completed":
        approval = only((r for e, r in events if e == "GATE_APPROVED"),
                        "Missing native acceptance")
        require(all(field in approval for field in (
            "**Stage**: build-and-test\n", "**User Input**: Approve\n",
            gate["interaction"], gate["nativeQuestion"], gate["revision"], gate["sha"])),
            "Unrelated workflow completion")
        endings = [event for event, _ in events if event in
                   ("GATE_APPROVED", "STAGE_COMPLETED", "PHASE_VERIFIED", "WORKFLOW_COMPLETED")]
        require(endings == ["GATE_APPROVED", "STAGE_COMPLETED", "PHASE_VERIFIED",
                            "WORKFLOW_COMPLETED"],
                "Incomplete or repeated workflow transition")
        return "complete"
    require(status.startswith("Awaiting your approval on Build and Test") and
            all(e not in ("GATE_APPROVED", "STAGE_COMPLETED", "WORKFLOW_COMPLETED")
                for e, _ in events), "Native workflow is not waiting at the expected gate")
    return "waiting"


def next_step(board, answer, native, returned):
    """Use authoritative post-reads to recover from interrupted handoffs."""
    require(board in ("in_review", "done"), "Unexpected parent state")
    if answer != "accepted":
        require(native == "waiting" and board == "in_review", "Contradictory approval state")
        return "await_owner" if answer == "waiting" else "request_revision"
    if native == "waiting":
        require(board == "in_review", "Paperclip closed before AI-DLC")
        return "relay"
    require(native == "complete", "Unknown workflow state")
    if board != "done":
        return "close"
    return "complete" if returned else "return_result"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise Hold("Unexpected redirect from the local board")


class Board:
    """One local session. No signup, profile change, bootstrap or admin claim."""

    def __init__(self, account):
        self.http = build_opener(ProxyHandler({}), NoRedirect(), HTTPCookieProcessor(CookieJar()))
        require(not account.is_symlink() and account.stat().st_uid == os.getuid()
                and account.stat().st_mode & 0o077 == 0, "Unsafe board account file")
        data = read(account)
        self.call("/api/auth/sign-in/email", "POST",
                  {"email": data["email"], "password": data["password"]})
        self.user = self.call("/api/auth/get-session")["user"]["id"]

    def call(self, path, method="GET", body=None, raw=False):
        require(path.startswith("/api/") and ".." not in path, "Invalid board route")
        data = None if body is None else json.dumps(body).encode()
        query = Request(SERVER + path, method=method, data=data,
                        headers={"Origin": SERVER, "Content-Type": "application/json"})
        with self.http.open(query, timeout=20) as res:
            content = res.read(8 * 1024 * 1024 + 1)
        require(len(content) <= 8 * 1024 * 1024, "Oversized board response")
        return content if raw else json.loads(content)


def command(*args, cwd=None, env=None, timeout=40):
    result = subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=timeout, check=False)
    require(result.returncode == 0, f"{Path(args[0]).name} failed. Inspect local status.")
    return result.stdout.decode()


def journal(directory, step, state):
    """Persist intent before an external call. Never repeat an uncertain mutation."""
    path = directory / (step + ".json")
    if state == "started":
        require(not path.exists(), "Outstanding attempt. Reconcile before any retry.")
    pending = path.with_suffix(".partial")
    with pending.open("w") as stream:
        json.dump({"step": step, "state": state,
                   "time": datetime.now(timezone.utc).isoformat()}, stream)
        stream.flush()
        os.fsync(stream.fileno())
    pending.replace(path)
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def reconcile(observe, mutate, directory, apply=False):
    """Advance only proven transitions, including after a lost response."""
    for _ in range(4):
        step = observe()
        if not apply or step not in ("relay", "close", "return_result"):
            return step
        if step == "return_result" and (directory / "return_result.json").exists():
            return "waiting_for_chat"
        journal(directory, step, "started")
        mutate(step)
        after = observe()
        if step == after == "return_result":
            return "waiting_for_chat"
        require(step != after, "Action has no confirmed result. Reconcile before retrying.")
        journal(directory, step, "observed")
    raise Hold("Workflow did not converge")


def checked_dir(root, relative):
    path = (root / relative).resolve(strict=True)
    require(path.is_relative_to(root) and path != root and path.is_dir(),
            "Invalid enrollment directory")
    return path


def verify_git(checkout, gate, config):
    def git(*args):
        return command("git", "-C", str(checkout), *args).strip()

    require(git("remote", "get-url", "origin") == f"https://github.com/{REPO}.git"
            and not git("status", "--porcelain", "--untracked-files=all"),
            "Wrong or dirty checkout")
    require(git("rev-parse", "HEAD") == gate["sha"] and
            git("rev-parse", "HEAD^{tree}") == gate["tree"], "Checkout changed")
    number = config["pullRequest"]
    require(type(number) is int and number > 0, "Invalid PR number")
    pr = json.loads(command("gh", "pr", "view", str(number), "--repo", REPO,
                            "--json", "headRefOid,baseRefOid,state,isDraft"))
    require(pr["headRefOid"] == gate["sha"] and pr["baseRefOid"] == config["base"]
            and pr["isDraft"] and pr["state"] == "OPEN", "PR changed or is no longer a draft")


class Delivery:
    """Single-operator M5 adapter. Paths and IDs come from local enrollment."""

    def __init__(self, root, config, board):
        self.cfg = config
        self.api = board.call
        self.owner = board.user
        self.work = checked_dir(root / "workspaces", config["workspace"])
        self.intent = checked_dir(self.work / "aidlc/spaces/default/intents", config["intent"])
        self.checkout = checked_dir(root / "workspaces", config["checkout"])
        self.evidence = checked_dir(root / "evidence", config["evidence"])
        self.engine = root / "aidlc-host/bin/aidlc"
        self.env = dict(os.environ, AIDLC_BIN_DIR=str(self.engine.parent),
                        AIDLC_INSTALL_ROOT=str(root / "aidlc-host/install"))
        self.env["PATH"] = str(self.engine.parent) + os.pathsep + os.environ["PATH"]
        raw = (self.evidence / "decision-request.json").read_bytes()
        require(digest(raw) == config["gateSha256"], "Enrollment changed")
        self.gate = json.loads(raw)
        require(re.fullmatch(r"[a-f0-9]{40}", self.gate["sha"]) and
                re.fullmatch(r"[a-f0-9]{40}", self.gate["tree"]), "Invalid Git identity")
        for key in ("company", "project", "coordinator", "chat", "qaAgent", "reviewAgent"):
            require(re.fullmatch(UUID, config[key]), "Malformed enrollment ID")
        for key in ("interaction", "revision", "issueId", "documentId", "qaRun"):
            require(re.fullmatch(UUID, self.gate[key]), "Malformed gate ID")
        require(re.fullmatch(r"[a-z0-9-]+", self.gate["document"]) and
                re.fullmatch(r"SDV-[1-9]\d*", self.gate["qaTask"]) and
                re.fullmatch(r"[a-z0-9]{8}", self.gate["nativeQuestion"]),
                "Malformed question or document")
        self.issue = "/api/issues/" + self.gate["issueId"]
        self.thread = "/api/issues/" + config["chat"] + "/comments"
        self.key = str(uuid5(NAMESPACE_URL, "sdv-final/" + self.gate["interaction"]))

    def verify_evidence(self, doc):
        gate, cfg = self.gate, self.cfg
        qa = self.api("/api/issues/" + gate["qaTask"])
        require(qa["projectId"] == cfg["project"] and qa["status"] == "done",
                "QA has not finished")
        run = self.api("/api/heartbeat-runs/" + gate["qaRun"])
        files = {"source": "qa/vision-source-macos-arm64.txt",
                 "linux": "qa/vision-protocol-linux-arm64.txt",
                 "receipt": "qa/vision-candidate-receipt.json",
                 "dispatch": "qa/request.json", "id": "identity-check.json",
                 "log": "offline-run.log.txt", "sensor": "final-trace.json",
                 "host-receipt": "host/receipt.json", "binding": "qa/qa-binding.json"}
        data = {}
        for label, name in files.items():
            url = gate["links"][label]
            require(re.fullmatch("/api/attachments/" + UUID + "/content", url)
                    and "](" + url + ")" in doc["body"], "Missing report attachment")
            data[label] = self.api(url, raw=True)
            require(data[label] == (self.evidence / name).read_bytes(),
                    "Attachment mismatch for " + label)
        validate_results(gate, run, qa, json.loads(data["dispatch"]),
                         json.loads(data["receipt"]), data, cfg)
        binding = json.loads(data["binding"])
        require(binding["run"] == gate["qaRun"] and binding["issueId"] == qa["id"] and
                binding["agentId"] == cfg["qaAgent"] and binding["commit"] == gate["sha"]
                and binding["tree"] == gate["tree"], "QA decision binding changed")
        comments = self.api("/api/issues/" + qa["id"] + "/comments")
        verdict = only((c for c in comments if c["id"] == binding["comment"]),
                       "Missing QA decision")
        require(verdict["authorAgentId"] == cfg["qaAgent"] and
                digest(verdict["body"].strip().encode()) == cfg["qaVerdictSha256"],
                "QA decision changed")
        evidence = json.loads(data["id"])
        require(evidence["qaRun"] == gate["qaRun"] and evidence["after"]["worktreeClean"] and
                evidence["after"]["remoteHead"] == gate["sha"] and
                all(evidence[k]["commit"] == gate["sha"] and evidence[k]["tree"] == gate["tree"]
                    for k in ("before", "during", "after")), "Checkout identity changed")
        host = json.loads(data["host-receipt"])
        require(host["sourceHead"] == gate["sha"] and host["tree"] == gate["tree"]
                and host["runs"] and all(r["asExpected"] is True for r in host["runs"]),
                "Unverified host execution")
        trace = json.loads(data["sensor"])
        require(trace["pass"] is True and not trace["uncovered"] and trace["coverage"]
                and all(r["covered"] for r in trace["coverage"]), "Uncovered requirements")
        raw = (self.evidence.parent / "review-binding.json").read_bytes()
        require(digest(raw) == cfg["reviewBindingSha256"], "Reviewer binding changed")
        review = json.loads(raw)
        require(review["head"] == gate["sha"] and review["tree"] == gate["tree"] and
                review["testSha256"] == host["testSha256"] and host["base"] == cfg["base"] and
                review["authorAgent"] == cfg["reviewAgent"] != cfg["qaAgent"] and
                re.fullmatch(UUID, review["run"]), "Missing independent review")
        rr = self.api("/api/heartbeat-runs/" + review["run"])
        require(rr["id"] == review["run"] and rr["agentId"] == cfg["reviewAgent"] and
                rr["status"] == "succeeded",
                "Reviewer run unavailable")
        review_task = self.api("/api/issues/" + rr["contextSnapshot"]["issueId"])
        require(review_task["parentId"] == gate["issueId"] and
                review_task["assigneeAgentId"] == cfg["reviewAgent"] and
                review_task["projectId"] == cfg["project"] and review_task["status"] == "done",
                "Review task mismatch")
        comments = self.api("/api/issues/" + review_task["id"] + "/comments")
        verdict = only((c for c in comments if c["id"] == review["comment"]),
                       "Missing independent verdict")
        reviewed = self.api(self.issue + "/documents/review-" + gate["sha"][:7])
        require(verdict["authorAgentId"] == cfg["reviewAgent"] and
                verdict["body"].strip() and verdict["body"].strip() in reviewed["body"] and
                reviewed["latestRevisionId"] == review["docRevision"] and
                review["docRevision"] == cfg["reviewRevision"] and
                digest(reviewed["body"].strip().encode()) == cfg["reviewSha256"],
                "Independent review changed")

    def native(self):
        require((self.intent.parent / "active-intent").read_text().strip() == self.intent.name,
                "Wrong active AI-DLC intent")
        stage = self.intent / "construction" / STAGE
        files = self.gate["artifacts"]
        require(set(FILES) <= files.keys(), "Incomplete native artifacts")
        for name, value in files.items():
            require(re.fullmatch(r"[a-z0-9-]+\.md", name) and
                    digest((stage / name).read_bytes()) == value, "Stage artifact changed")
        status = command(str(self.engine), "engine", "status", cwd=self.work, env=self.env)
        line = re.search(r"^Status:\s+(.+)$", status, re.M)
        require(line, "Missing native status")
        audit = only((self.intent / "audit").glob("*.md"), "Ambiguous native audit")
        return native_phase(self.gate, audit.read_text(), line[1])

    def observe(self):
        cfg, gate = self.cfg, self.gate
        require(digest((self.evidence / "decision-request.json").read_bytes()) == cfg["gateSha256"]
                and read(self.evidence / "decision-request.json") == gate,
                "Unenrolled or changed gate file")
        project = self.api("/api/projects/" + cfg["project"])
        issue = self.api(self.issue)
        require(project["decisionOwnerUserId"] == self.owner and
                project["companyId"] == issue["companyId"] == cfg["company"] and
                issue["projectId"] == cfg["project"] and
                issue["identifier"] == cfg["issue"] and re.fullmatch(r"SDV-\d+", cfg["issue"]),
                "Wrong project, task or authenticated operator")
        chat = self.api("/api/issues/" + cfg["chat"])
        require(chat["conversationUserId"] == self.owner and chat["companyId"] == cfg["company"]
                and chat["conversationAgentId"] == cfg["coordinator"], "Wrong coordinator chat")
        verify_git(self.checkout, gate, cfg)
        doc = self.api(self.issue + "/documents/" + gate["document"])
        self.verify_evidence(doc)
        phase = self.native()
        report = f"/SDV/issues/{cfg['issue']}#document-{gate['document']}"
        answer_link = f"/SDV/issues/{cfg['issue']}#interaction-{gate['interaction']}"
        messages = self.api(self.thread)
        current = self.api(self.issue + "/documents/" + gate["document"])
        interactions = self.api(self.issue + "/interactions")
        answer = validate_decision(gate, self.owner, issue, current, interactions)
        chosen = next(q for q in interactions if q["id"] == gate["interaction"])
        returned = any(m.get("authorAgentId") == cfg["coordinator"] and
                       chosen.get("resolvedAt") and m["createdAt"] > chosen["resolvedAt"] and
                       gate["sha"][:7] in m["body"] and
                       all("](" + url + ")" in m["body"] for url in
                           (answer_link, report, gate["links"]["log"])) and
                       re.search(r"\bdone\b", m["body"], re.I) and
                       not re.search(r"\b(?:pending|awaiting|not (?:yet )?(?:done|completed))\b",
                                     m["body"], re.I)
                       for m in messages)
        self.result = (f"[Approval]({answer_link}) · [Report]({report}) · "
                       f"[Log]({gate['links']['log']}) · [QA receipt]({gate['links']['receipt']})")
        step = next_step(issue["status"], answer, phase, returned)
        if step == "return_result" and any(m.get("clientRequestId") == self.key
                                           for m in messages):
            return "waiting_for_chat"
        return step

    def relay(self):
        """Forward a verified answer through the installed harness, never edit state."""
        import tomllib

        approved = tomllib.loads((self.work / ".codex/trust-seed.toml").read_text())
        home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
        settings = tomllib.loads((home / "config.toml").read_text())
        hooks = approved["hooks"]["state"]
        registered = settings["hooks"]["state"]
        require(hooks and all(registered.get(k.replace("<PROJECT_DIR>", str(self.work)),
                                              {}).get("trusted_hash") == v["trusted_hash"]
                              for k, v in hooks.items()), "AI-DLC hooks need operator trust")
        args = ["codex", "exec", "--ephemeral", "--skip-git-repo-check",
                "--sandbox", "workspace-write",
                "--model", "gpt-6.1-sol", "-c", 'approval_policy="never"',
                "-c", "sandbox_workspace_write.network_access=false",
                "-c", 'model_reasoning_effort="medium"', "-c", 'web_search="disabled"']
        for name in settings.get("mcp_servers", {}):
            require(re.fullmatch(r"[\w-]+", name), "Unsupported tool name")
            args += ["-c", f"mcp_servers.{name}.enabled=false"]
        gate = self.gate
        prompt = (
            "$aidlc\nApprove\n\n"
            f"Verified project owner reply to Build and Test question {gate['nativeQuestion']} "
            f"in Paperclip interaction {gate['interaction']} for revision {gate['revision']}. "
            "Record that approval on this exact final question only. Complete the intent via "
            f"the installed orchestrator for candidate {gate['sha']}. Keep the exact question, "
            "interaction, report revision and full candidate ID in the reply record. "
            "No other approval, no Git, external tools, product edits, deployment or hardware. "
            "Do not change settings or audit files. Stop at any mismatch or other question.")
        command(*args, prompt, cwd=self.work, env=self.env, timeout=600)
        require(self.native() == "complete", "Native completion not confirmed")

    def mutate(self, step):
        require(self.observe() == step, "Evidence changed before handoff")
        if step == "relay":
            self.relay()
        elif step == "close":
            self.api(self.issue, "PATCH", {"status": "done",
                     "comment": "Offline Build and Test accepted. AI-DLC completed. " +
                                self.result + "\n\nIntegration and deployment remain separate."})
        elif step == "return_result":
            message = (f"Automated offline handoff for {self.cfg['issue']} at "
                       f"{self.gate['sha'][:7]}. The owner accepted Build and Test. "
                       "AI-DLC completed and the task is Done. Reply in English with Done, "
                       "the short commit and these exact links. No other actions. " + self.result)
            self.api(self.thread, "POST", {"body": message, "clientRequestId": self.key})
            # An agent response can arrive later. The intent journal prevents a second post.
        else:
            raise Hold("Unsupported effect")


def enrollment(path):
    """Load operator-controlled enrollment rather than agent-supplied settings."""
    require(path.is_file() and path.stat().st_uid == os.getuid() and
            not path.stat().st_mode & 0o077 and not path.is_symlink(),
            "Expected a private operator enrollment")
    return read(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Local SDV Engineering installation")
    parser.add_argument("enrollment", type=Path, help="Operator-reviewed local JSON")
    parser.add_argument("--apply", action="store_true", help="Allow verified handoffs")
    parser.add_argument("--wait", type=int, default=0, metavar="SECONDS",
                        help="Bounded wait for the owner and coordinator")
    args = parser.parse_args()
    os.umask(0o077)
    root = args.root.resolve(strict=True)
    require(0 <= args.wait <= 3600, "Wait must be between zero and one hour")
    cfg = enrollment(args.enrollment)
    board = Board(root / "credentials/first-owner.json")
    delivery = Delivery(root, cfg, board)
    if not args.apply:
        print(delivery.observe())
        return
    directory = delivery.evidence / "handoff" / delivery.gate["interaction"]
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        end = time.monotonic() + args.wait
        while True:
            step = reconcile(delivery.observe, delivery.mutate, directory, apply=True)
            print(step, flush=True)
            remaining = end - time.monotonic()
            if remaining <= 0 or step not in ("waiting_for_chat", "await_owner"):
                return
            time.sleep(min(15, remaining))


if __name__ == "__main__":
    try:
        main()
    except (Hold, LookupError, TypeError, OSError, ValueError, subprocess.SubprocessError) as error:
        print("Hold:", error if isinstance(error, Hold) else type(error).__name__, file=sys.stderr)
        sys.exit(1)
