# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""One project request across worker polls, native handoff and independent reviews."""

from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import runpy
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(ROOT / "scripts/engineering"), str(ROOT / "tests"), *sys.path]):
    adapter = runpy.run_path(str(ROOT / "scripts/engineering/paperclip/vision-delivery/host.py"))
    import test_project_intake as intake
    import project_candidate as candidate
    import project_delegated as delegated
    import project_delivery as delivery
    import project_finish as finish
    import project_handoff as handoff
    import project_recovery as recovery
    import project_transfer as transfer
    import vision_delivery as vd
    import vision_execution as ec
    import vision_workflow as workflow
    from vision_execution import digest, read


recorded_advice = transfer.roles.advice


def uid():
    return str(uuid4())


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


class Interrupted(Exception):
    """Simulated process exit after persisting intent, before receiving a response."""


class Board:
    """Retain simulated server state across fresh reads by the actual worker."""

    def __init__(self, case, now):
        self.case = case
        self.user = case.cfg["owner"]
        self.now = now
        self.runs = {case.run["id"]: case.run}
        self.documents = {}
        self.cards = []
        self.comments = {case.chat["id"]: case.messages}
        self.effects = Counter()

    def call(self, path, method="GET", body=None):
        return deepcopy(self.route(path, method, deepcopy(body)))

    def route(self, path, method, body):
        c = self.case
        cfg = c.cfg
        company = "/api/companies/" + cfg["company"] + "/issues"
        if method == "GET":
            if path in self.documents:
                return self.documents[path]
            if path == company + "?projectId=" + cfg["project"]:
                return c.rows
            if path == "/api/projects/" + cfg["project"]:
                return c.project
            if path.startswith("/api/heartbeat-runs/"):
                return self.runs[Path(path).name]
        if method == "POST" and path == company:
            self.effects[body["idempotencyKey"]] += 1
            row = dict(
                body, id=uid(), identifier=f"SDV-{100 + len(c.rows)}", companyId=cfg["company"]
            )
            c.rows.append(row)
            self.comments[row["id"]] = []
            return row
        if not path.startswith("/api/issues/"):
            raise AssertionError((method, path))
        name, _, tail = path.removeprefix("/api/issues/").partition("/")
        (row,) = [r for r in [c.chat, *c.rows] if name in (r["id"], r.get("identifier"))]
        if tail == "documents" and method == "GET":
            return [d for key, d in self.documents.items() if key.startswith(path + "/")]
        if tail.startswith("documents/") and row == c.rows[0]:
            key = Path(tail).name
            if method == "GET":
                raise HTTPError(path, 404, "Missing", {}, None)
            if method == "PUT" and path not in self.documents:
                self.effects[key] += 1
                self.documents[path] = dict(
                    id=uid(), latestRevisionId=uid(), key=key, body=body["body"]
                )
                return self.documents[path]
        if not tail and method == "GET":
            return row
        if tail == "interactions" and row == c.rows[0]:
            if method == "GET":
                return self.cards
            if method == "POST":
                self.effects["inbox"] += 1
                item = dict(
                    body,
                    id=uid(),
                    issueId=name,
                    createdByUserId=self.user,
                    companyId=cfg["company"],
                    effectiveResolverPolicy="human_only",
                    status="pending",
                    createdAt=self.now(),
                )
                self.cards.append(item)
                return item
        if tail.startswith("comments/") and method == "GET":
            (msg,) = [m for m in self.comments[name] if m["id"] == Path(tail).name]
            return msg
        if tail == "comments":
            if method == "GET":
                return self.comments[name]
            if method == "POST" and name == cfg["chat"]:
                self.effects[body["clientRequestId"]] += 1
                msg = dict(
                    body, id=uid(), authorUserId=self.user, issueId=name, createdAt=self.now()
                )
                self.comments[name].append(msg)
                return msg
        if method == "PATCH" and not tail:
            if "executionPolicy" in body:
                self.effects["timer"] += 1
            if body.get("status") == "done":
                row["completedAt"] = self.now()
                if row == c.rows[0]:
                    self.effects["close"] += 1
                    self.comments.setdefault(name, []).append(
                        dict(
                            id=uid(),
                            issueId=name,
                            authorUserId=self.user,
                            body=body["comment"],
                            createdAt=self.now(),
                        )
                    )
            row.update(body, updatedAt=self.now())
            return row
        raise AssertionError((method, path))


class Repository:
    """Simulate Git objects, a runner and exact remote readback without a Git executable."""

    def __init__(self, files, profile, base, faults):
        self.files, self.profile, self.base = files, profile, base
        self.failure = "exit" if faults else None
        self.tree = ""
        self.ref = ""
        self.drafts = []
        self.actions = []
        self.head = self.base
        self.runs = []

    def clone(self, cfg, dest, revision):
        if revision != self.base:
            raise AssertionError(revision)
        for name, text in self.files.items():
            (dest / name).parent.mkdir(parents=True, exist_ok=True)
            (dest / name).write_text(text)

    def git(self, repo, op, *args):
        if op == "rev-parse":
            return {
                "HEAD": self.base if repo.name == "base" else self.head,
                "HEAD^": self.base,
                "HEAD^{tree}": self.tree,
                self.head + "^{tree}": self.tree,
            }[args[0]]
        if op == "add":
            self.names = list(args[1:])
            self.diff = "".join(name + "\n" + (repo / name).read_text() for name in self.names)
            self.tree = digest(self.diff.encode())[:40]
            return ""
        if op == "write-tree":
            return digest(
                "".join(name + "\n" + (repo / name).read_text() for name in self.names).encode()
            )[:40]
        if op == "diff":
            if "--check" in args:
                return ""
            return "\n".join(self.names) if "--name-only" in args else self.diff
        if op == "status":
            return ""
        if op == "-c" and "commit" in args:
            self.actions.append("commit")
            self.message = args[-1]
            self.raw = f"tree {self.tree}\nparent {self.base}\n\n{self.message}\n".encode()
            self.head = hashlib.sha1(
                b"commit %d\0" % len(self.raw) + self.raw, usedforsecurity=False
            ).hexdigest()
            return ""
        if op == "show":
            return {
                "--format=%B": self.message,
                "--format=%b": self.message.split("\n", 1)[1],
                "--format=%s": self.message.splitlines()[0],
                "--format=%an <%ae>": candidate.SIGNER,
            }[args[1]]
        if op == "ls-remote":
            return self.ref
        if op == "-c" and "push" in args:
            self.actions.append("push")
            self.ref = args[-1].replace(":", " ")
            if self.failure == "wrong-head":
                self.ref = self.ref.replace(self.head, self.base)
            if self.failure in ("timeout", "wrong-head"):
                raise subprocess.TimeoutExpired(["git", "push"], 60)
            if self.failure == "exit":
                raise Interrupted("push")
            return ""
        raise AssertionError((op, args))

    def cmd(self, repo, *args):
        if args == ("git", "cat-file", "commit", self.head):
            return self.raw
        if args[:3] == ("gh", "pr", "list"):
            return json.dumps(self.drafts).encode()
        if args[:3] != ("gh", "pr", "create") or "--draft" not in args:
            raise AssertionError(args)
        self.actions.append("draft")
        repository = self.profile["repository"]
        self.drafts.append(
            dict(
                number=23,
                url=f"https://github.com/{repository}/pull/23",
                headRefOid=self.head,
                baseRefName="main",
                isDraft=True,
                state="OPEN",
                headRepositoryOwner=dict(login=repository.split("/")[0]),
            )
        )
        if self.failure == "missing-draft":
            self.drafts.clear()
        if self.failure in ("timeout", "missing-draft"):
            raise subprocess.TimeoutExpired(["gh", "pr", "create"], 60)
        if self.failure == "exit":
            raise Interrupted("draft")

    def execute(self, cfg, repo, args, timeout, *, observe=False):
        if args != ["tools/check.py"]:
            raise AssertionError(args)
        test = repo / self.test
        module = repo / self.module
        self.runs.append(repo.name)
        if test.exists() and not module.exists():
            log = f"{test.stem} AssertionError\nFAILED (failures=1)"
        elif module.exists() and "start=0" in module.read_text():
            log = "Wrong recovery position\nFAILED (failures=1)"
        else:
            log = f"Ran {65 if test.exists() else 54} tests in 0.1s\n\nOK"
        if observe:
            return subprocess.CompletedProcess(args, int("FAILED" in log), log.encode(), b"")
        return log.encode(), b""


class WaitingForRunner(Exception):
    """Yield the simulated MCP call until the next real worker poll."""


class ProjectJourney(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sys, "path", [str(ROOT / "scripts/engineering"), *sys.path]))
        # Deny side effects even if a future adapter escapes a transport double.
        for target in (
            "socket.socket.connect",
            "socket.getaddrinfo",
            "subprocess.Popen",
            "os.system",
        ):
            self.enterContext(patch(target, side_effect=AssertionError(target)))
        self.fx = intake.CoordinatorIntake()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.root = self.fx.root
        self.c = c = self.fx.case
        # Keep the reference scenario trace while leaving the other fixture cards intact.
        for group, original, label in (
            ("useCases", "Use3", "VP-UC-03"),
            ("design", "Design3", "assessment-recovery"),
            ("testCases", "Test3", "VP-TC-07"),
        ):
            (card,) = [r for r in c.draft[group] if r["id"] == original]
            card["id"] = label
            requirement = c.draft["requirements"][6]
            if group == "testCases":
                requirement["testCase"] = label
            else:
                requirement[group] = [label]
        write(self.root / "sdv-coordinator/evidence.json", dict(draft=c.draft))
        self.fx.catalog["specification"] = intake.profiles.digest(c.draft)
        c.cfg["roleWorkspace"] = uid()
        self.elapsed = 0
        self.events = []
        self.board = Board(c, self.now)
        self.host = SimpleNamespace(
            ROOT=self.root,
            HERE=self.root / "host",
            now=self.now,
            write=write,
            report=adapter["report"],
            transition=adapter["transition"],
            installed=lambda: None,
            audit=lambda name, status: self.events.append((self.elapsed, status)),
            vd=SimpleNamespace(journal=vd.journal, Hold=vd.Hold, Board=lambda path: self.board),
        )
        self.enterContext(patch.dict(adapter["transition"].__globals__, audit=self.host.audit))
        self.slots = self.root / "paperclip/agent-tools/vision-execution/slots"
        self.slots.mkdir(parents=True)
        self.ws = self.root / "ws"
        (self.ws / "inputs").mkdir(parents=True)
        self.intents = self.ws / "aidlc/spaces/default/intents"
        previous = self.intents / "previous"
        previous.mkdir(parents=True)
        (previous / "aidlc-state.md").write_text("- **Status**: Completed\n")
        (self.intents / "active-intent").write_text(previous.name)
        (self.intents / "intents.json").write_text("[]")
        write(self.host.HERE / "decision-route.json", dict(scope=str(previous)))
        write(self.host.HERE / "execution.json", c.cfg)
        write(
            self.root / "paperclip/agent-tools/sdv-coordinator/evidence.json", dict(draft=c.draft)
        )
        self.heartbeat()
        self.driver = SimpleNamespace(pid=101, poll=lambda: None)
        self.sessions = []
        self.team_run = False
        self.faults = False
        for pool in (handoff.PROCESSES, workflow.PROCESSES):
            self.enterContext(patch.dict(pool, {}, clear=True))
        for module, name, value in (
            (ec, "HOME", self.slots.parent),
            (ec, "time", SimpleNamespace(monotonic=lambda: self.elapsed, sleep=self.yield_call)),
            (workflow, "sources", lambda *args: deepcopy((self.pins, self.files))),
            (workflow.relay, "native_command", lambda *args: (self.ws, ["fixture"], {})),
            (
                handoff,
                "subprocess",
                SimpleNamespace(**vars(subprocess) | {"Popen": self.start_driver}),
            ),
            (
                workflow,
                "subprocess",
                SimpleNamespace(
                    **vars(subprocess) | {"Popen": self.native_question, "run": self.create_intent}
                ),
            ),
            (transfer, "subprocess", SimpleNamespace(**vars(subprocess) | {"run": self.park})),
            (transfer.roles, "advice", self.advice),
            (transfer.assessor, "assignment", self.assess),
            (candidate, "SIGNER", "Offline Fixture <fixture@example.invalid>"),
        ):
            self.enterContext(patch.object(module, name, value))
        for module in (handoff, transfer):
            self.enterContext(
                patch.object(
                    module, "time", SimpleNamespace(monotonic=lambda: self.elapsed, sleep=self.step)
                )
            )

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.fromisoformat(self.now()).astimezone(tz)

        for module in (transfer.monitor, delegated, vd):
            self.enterContext(patch.object(module, "datetime", Clock))

    def now(self):
        instant = datetime(2026, 12, 18, 14, 39, tzinfo=timezone.utc) + timedelta(
            seconds=self.elapsed
        )
        return instant.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    def heartbeat(self):
        write(self.host.HERE / "log/status.json", dict(time=self.now(), state="ready"))

    def intake(self, faults=False, *, paged=False):
        self.faults = faults
        self.files = self.fx.files["Assessment"]
        self.pins = self.fx.pins["Assessment"]
        self.files.update(
            {
                "common/vision_common/protocol.py": "# Event records\n" * 1550,
                "common/vision_common/temporal.py": "# Pinned admission logic\n",
                "tests/test_assessment.py": "# Pinned component test\n",
                "tests/test_protocol.py": "# Pinned protocol test\n",
                "tests/fixtures.py": "# Offline records\n" * 570,
            }
        )
        self.pins.update(
            existing=list(self.files), files={k: digest(v.encode()) for k, v in self.files.items()}
        )
        text, row, _, _ = self.fx.overlap()
        if paged:
            packet = self.pins["comparisons"][str(row["number"])]
            packet["patches"][row["files"][-1]] += "\n+test" * 9500
        self.fx.args.update(
            outcome="Report the position of the first AVAILABLE after the gap.",
            acceptance="Count from the gap. A truncated recording means unconfirmed recovery.",
        )
        self.c.msg.update(createdAt=self.now(), updatedAt=self.now())
        self.original = text.replace(
            "после разрыва.",
            "после разрыва. Покажи позицию первого AVAILABLE и проверь всю запись.",
        )
        plan = self.fx.preview(self.original)
        if paged:
            self.assertGreater(len(plan["comparisonPages"]), 4)
            for number in plan["comparisonPages"]:
                self.fx.call(
                    intake.feature.STATUS, comparisonPage=number, analysisId=plan["analysisId"]
                )
        self.assertEqual(plan["trace"]["requirements"], ["VP-RQ-07"])
        self.assertEqual(plan["trace"]["useCases"], ["VP-UC-03"])
        self.assertEqual(plan["trace"]["design"], ["assessment-recovery"])
        self.assertEqual(plan["trace"]["testCases"], ["VP-TC-07"])
        self.assertEqual(plan["reviewedReferences"][0]["head"], row["head"])
        self.assertTrue(set(row["files"]).isdisjoint(plan["proposedFiles"]))
        self.assertFalse(self.fx.send(plan)["reused"])
        self.assertTrue(self.fx.send(plan)["reused"])
        (self.task,) = self.c.rows
        self.c.run["status"] = "succeeded"
        self.folder = self.root / "evidence/coordinator/changes" / self.task["id"]
        self.native = self.folder / "native-history" / self.c.msg["id"]
        self.repo = repo = Repository(self.files, self.fx.profile, self.pins["main"], faults)
        repo.module, repo.test, _ = plan["proposedFiles"]
        for module, attrs in [(candidate, ("clone", "git", "execute")), (finish, ("git", "cmd"))]:
            for attr in attrs:
                self.enterContext(patch.object(module, attr, getattr(repo, attr)))

    def tick(self):
        self.elapsed += 1
        self.heartbeat()
        delivery.tick(self.host, self.board, {self.fx.profile["workflow"]: workflow.tick})
        hold = self.folder / "hold.json"
        reservation = self.native / "reservation.json"
        if hold.exists() and not (reservation.exists() and reservation.samefile(hold)):
            self.fail(read(hold))
        return read(self.folder / "progress.json")["state"]

    def start_driver(self, args, **kwargs):
        self.assertEqual(args[-1], self.folder / "native-intake")
        self.board.effects["launch"] += 1
        return self.driver

    def create_intent(self, args, **kwargs):
        self.assertEqual(args[1:4], ["engine", "intent", "create"])
        self.board.effects["intent"] += 1
        scope = self.intents / "assessment"
        scope.mkdir()
        (self.intents / "active-intent").write_text(scope.name)
        self.state = scope / "aidlc-state.md"
        self.state.write_text(
            self.task["identifier"] + "\n- [-] requirements-analysis — EXECUTE\n"
            "- [ ] user-stories — EXECUTE\n- **Current Stage**: requirements-analysis\n- **Status**: Running\n"
        )

    def native_question(self, command, **kwargs):
        self.assertEqual(command, ["fixture"])
        scope = self.state.parent
        self.question = scope / "inception/requirements-analysis/requirements-analysis-questions.md"
        self.question.parent.mkdir(parents=True)
        self.question.write_text("What offline interface should represent recovery?\n[Answer]:\n")
        self.audit = scope / "audit/events.md"
        self.audit.parent.mkdir()
        self.audit.write_text(
            "**Event**: DECISION_RECORDED\n**Stage**: requirements-analysis\n"
            "**Question Id**: q1\n**Question Type**: answer-mode\n**Question Chat**: "
            + uid()
            + "\n"
        )
        (self.native / "native.md").write_text("Waiting for clarification.")
        return SimpleNamespace(pid=102, wait=lambda timeout: 0)

    def park(self, args, **kwargs):
        self.assertEqual(args[1:], ["engine", "orchestrate", "park"])
        self.board.effects["park"] += 1
        self.state.write_text("- **Parked At Stage**: requirements-analysis\n")
        self.audit.write_text(
            self.audit.read_text()
            + "\n---\n**Event**: WORKFLOW_PARKED\n**Stage**: requirements-analysis\n"
        )
        return SimpleNamespace(stdout=b"{}")

    def advice(self, run, index, spec, evidence, prior, **kwargs):
        role, stages, _ = spec
        self.sessions.append((role, stages[0]))
        packet = evidence.get("references", evidence.get("source"))
        for path, data in self.files.items():
            if Path(path).name not in ("pipeline.py", "preprocessing.py"):
                self.assertEqual(packet[path], data)
        if "nativeQuestion" in evidence:
            text = (
                "PASS"
                if role == "product-lead"
                else "TECHNICAL\nRead a single JSON Lines recording."
            )
        else:
            self.assertEqual(
                evidence["originalRequest"], dict(messageId=self.c.msg["id"], text=self.original)
            )
            text = "Verify recovery and validate the recording."
            if "returned" in evidence:
                self.assertIn("RETURN", evidence["returned"]["review"])
                text = (
                    "PASS"
                    if role == "architecture-reviewer"
                    else "REVISED\nValidate through EOF after counting."
                )
            elif self.team_run and "correction" in evidence and role == "architect":
                text = "REVISED\nValidate through EOF after counting."
            elif (
                self.team_run
                and role == "architecture-reviewer"
                and "currentDesign" not in evidence
            ):
                text = "RETURN\nRework: design\nSpecify validation after recovery."
            elif role == "architecture-reviewer":
                text = "RETURN\nSpecify validation after recovery." if self.faults else "PASS"
        if self.team_run:
            return text, dict(
                session=uid(),
                role="aidlc-" + role + "-agent",
                stages=stages,
                **transfer.roles.project_team.settings(role),
            )
        return text, dict(session=uid())

    def assess(self, host, board, cfg, here, role, brief):
        self.assertEqual(set(brief["references"]), set(brief["selection"]["references"]))
        self.assertIn("common/vision_common/temporal.py", brief["references"])
        self.assertEqual(brief["requestReference"], self.c.msg["id"])
        self.assertEqual(brief["design"]["review"], "PASS")
        return dict(
            answers=dict(assessment="verified", reason="Within the offline contract."),
            route="return_to_project",
            agent=cfg["agent"],
            identifier="SDV-90",
            comment=uid(),
        )

    def yield_call(self, seconds):
        raise WaitingForRunner

    def step(self, seconds):
        self.elapsed += seconds
        self.heartbeat()
        self.assertLess(self.elapsed, 240, "No progress within the simulated time budget")
        if self.faults and not self.board.effects["interrupted"]:
            self.board.effects["interrupted"] += 1
            self.assertTrue((self.folder / "hold.json").samefile(self.native / "reservation.json"))
            raise Interrupted("reservation")
        if self.task.get("activeRecoveryAction") and self.elapsed > self.settle_after:
            self.assertEqual(self.task["activeRecoveryAction"]["kind"], "active_run_watchdog")
            self.assertFalse((self.folder / "signed").exists())
            self.task.pop("activeRecoveryAction")
            self.board.effects["settled"] += 1
        self.agents()

    def agents(self):
        for row in list(self.c.rows):
            if row["status"] != "todo":
                continue
            slot = self.slots / row["id"]
            ticket = read(slot / "input.json")
            role = ticket["role"]
            if not row.get("executionRunId"):
                run = dict(
                    id=uid(),
                    agentId=row["assigneeAgentId"],
                    companyId=row["companyId"],
                    status="running",
                    issueId=row["id"],
                )
                row["executionRunId"] = run["id"]
                self.board.runs[run["id"]] = run
            run = self.board.runs[row["executionRunId"]]

            def api(path, body=None, method="GET"):
                if method == "PATCH":
                    self.board.comments[row["id"]].append(
                        dict(
                            id=uid(),
                            issueId=row["id"],
                            authorAgentId=run["agentId"],
                            createdByRunId=run["id"],
                            body=body["comment"],
                        )
                    )
                return self.board.call("/api/" + path, method, body)

            def tool(name, **args):
                return ec.specialist(
                    SimpleNamespace(api=api), self.c.cfg, run, row, self.c.project, name, args
                )

            brief = tool(ec.READ)
            if role == "lead" and brief.get("pages"):
                with self.assertRaises((ValueError, FileNotFoundError)):
                    tool(
                        ec.FINISH,
                        decision="pass",
                        reason="PR #72 changes validation independently.",
                    )
            if role in ("qa", "reviewer", "engineer"):
                pages = "\n".join(ticket["briefing"]["pages"])
                self.assertIn("common/vision_common/temporal.py", pages)
                self.assertIn("apps/assessment/vision_assessment/core.py", pages)
            for page in brief.get("pages", []):
                part = tool(ec.READ, page=page)
                self.assertEqual(part["content"], ticket["briefing"]["pages"][page - 1])
            try:
                if role == "engineer":
                    self.assertGreater(len(brief["pages"]), 1)
                    if self.faults:
                        self.assertIn("Validate through EOF", brief["acceptance"])
                        result = tool(ec.RUN, addition=self.proposal(0))
                        self.assertIn("Wrong recovery position", result["error"])
                    self.assertTrue(tool(ec.RUN, addition=self.proposal(1))["passed"])
                elif role == "qa":
                    self.assertTrue(tool(ec.RUN)["passed"])
                elif role == "reviewer":
                    self.assertEqual(brief["qa"]["agent"], self.c.cfg["qa"])
            except WaitingForRunner:
                continue
            why = "Checked the entire assignment against its evidence."
            if role == "lead":
                why = "PR #72 changes validation. This offline reader is independent."
                if self.team_run:
                    why += "\nPlatform impact: none"
            if self.team_run and role == "qa" and brief.get("mode") == "signed-evidence":
                with self.assertRaisesRegex(ValueError, "Missing QA challenge"):
                    tool(ec.FINISH, decision="pass", reason=why)
                for requirement in brief["challengeRequirements"]:
                    why += f"\nChallenge {requirement} | bad final record | reject input | review confirms EOF check"
            if self.team_run and role == "reviewer" and "qaRun" in brief:
                self.assertIn("Challenge ", brief["qa"]["reason"])
            tool(ec.FINISH, decision="pass", reason=why)
            row.pop("executionRunId")
            run["status"] = "succeeded"

    def proposal(self, offset):
        # The runner is a protocol double. Never execute generated source in the test host.
        header = (
            "# SPDX-FileCopyrightText: 2026 maninblack\n# SPDX-License-Identifier: Apache-2.0\n"
        )
        module = Path(self.repo.module).stem
        # Exercise the whole-module and multi-page patch boundaries together.
        source = header + "# Event records from one capture session.\n" * 188
        source += (
            "def position(events):\n"
            "    result = None\n"
            f"    for index, event in enumerate(events, start={offset}):\n"
            "        if event not in ('GAP', 'WAIT', 'AVAILABLE'):\n"
            "            raise ValueError(event)\n"
            "        if event == 'AVAILABLE' and result is None:\n"
            "            result = index\n"
            "    return result\n"
        )
        test = header + (
            "import unittest\n"
            "from importlib.util import find_spec\n"
            "class Recording(unittest.TestCase):\n"
            "    def test_from_gap(self):\n"
            f"        self.assertIsNotNone(find_spec('vision_assessment.{module}'))\n"
            f"        from vision_assessment.{module} import position\n"
            "        sample = ['GAP', 'WAIT', 'GAP', 'AVAILABLE']\n"
            "        self.assertEqual(position(sample), 4)\n"
            "        self.assertIsNone(position(sample[:-1]))\n"
            "        self.assertRaises(ValueError, position, sample + ['INVALID'])\n"
        )
        return json.dumps(
            dict(
                before="",
                after=source,
                test=test,
                document="# Recovery\n\nVP-UC-03 and VP-RQ-07. Run VP-TC-07 from the gap. "
                "Expect position 4 and unconfirmed recovery on truncation. Validate through EOF.\n",
            )
        )

    def drive(self):
        handoff.Run(self.host, self.folder / "native-intake").launch()

    def precommit(self, faults=False):
        self.intake(faults)
        self.assertEqual(self.tick(), "project_review")
        self.agents()
        self.assertEqual(self.tick(), "native_transfer")
        self.assertEqual(self.tick(), "native_transfer")
        if faults:
            with self.assertRaisesRegex(Interrupted, "reservation"):
                self.drive()
            self.assertFalse((self.folder / "delegated.json").exists())
            rid = uid()
            transfer.monitor.schedule(self.host, self.board, self.task, self.folder, delegated=True)
            self.settle_after = self.elapsed + 4
            write(
                self.folder / ("retire-legacy-" + rid + "-result.json"),
                dict(parent=self.task["id"], run=rid, status="cancelled"),
            )
            self.task.update(
                status="in_review",
                activeRecoveryAction=dict(
                    kind="active_run_watchdog",
                    cause="legacy_execution_requires_reconciliation",
                    sourceIssueId=self.task["id"],
                    evidence=dict(runId=rid),
                ),
            )
        self.drive()
        self.assertFalse(self.board.cards)
        self.assertFalse(self.repo.actions)
        self.assertFalse((self.folder / "hold.json").exists())
        self.assertEqual(self.question.read_text().splitlines()[-1], "[Answer]:")
        self.assertNotIn("APPROVED", self.audit.read_text())
        record = read(self.native / "transfer.json")
        for field in ("authorizesSignOff", "authorizesMerge", "authorizesDeployment"):
            self.assertFalse(record[field])
        if faults:
            self.assertEqual(
                self.sessions[-3:],
                [
                    ("product", "requirements-analysis"),
                    ("architect", "domain-design"),
                    ("architecture-reviewer", "review"),
                ],
            )
        self.assertEqual(read(self.native / "released.json")["tree"], self.repo.tree)
        self.assertEqual(read(self.folder / "delegated.json")["scope"]["request"], self.original)
        self.assertEqual(self.board.effects["timer"], 1)
        self.assertEqual(self.task["executionPolicy"]["monitor"]["externalRef"], self.task["id"])
        self.assertEqual(self.tick(), "await_authority")
        self.assertEqual(self.tick(), "await_authority")
        self.assertEqual(self.board.effects["timer"], 2)
        monitor = self.task["executionPolicy"]["monitor"]
        self.assertEqual(self.window(monitor), (86399, 172799))
        (card,) = self.board.cards
        self.assertEqual(card["status"], "pending")
        self.assertEqual(card["payload"]["acceptLabel"], "Authorize sign-off")
        self.assertFalse(self.repo.actions)
        return card

    def window(self, monitor):
        start = datetime.fromisoformat(self.now())
        return tuple(
            (datetime.fromisoformat(monitor[key]) - start).total_seconds()
            for key in ("nextCheckAt", "timeoutAt")
        )

    def resolve(self, card, status="accepted"):
        self.elapsed += 30
        card.update(
            status=status,
            resolvedByUserId=self.board.user,
            resolvedAt=self.now(),
            result=dict(outcome=status, reason="Offline fixture only."),
        )
        self.assertGreater(card["resolvedAt"], card["createdAt"])

    def finish(self, faults, *, timeout=False):
        card = self.precommit(faults)
        if timeout:
            self.repo.failure = "timeout"
        self.resolve(card)
        self.assertEqual(self.tick(), "signed_verification")
        self.assertFalse(self.repo.actions)
        self.assertEqual(self.window(self.task["executionPolicy"]["monitor"]), (900, 1800))
        for _ in range(12):
            try:
                state = self.tick()
            except Interrupted as exc:
                self.assertTrue(faults)
                self.assertIn(str(exc), ("push", "draft"))
                continue
            if state == "await_coordinator":
                break
            self.assertEqual(state, "signed_verification")
            self.agents()
        self.assertEqual(self.task["status"], "done")
        timeouts = [s for _, s in self.events if "timed out" in s]
        self.assertEqual(len(timeouts), 2 if timeout else 0)
        self.assertEqual(self.repo.actions, ["commit", "push", "draft"])
        home = self.folder / "signed"
        self.assertEqual(
            self.repo.runs,
            ["preview", "preview"] * (2 if faults else 1)
            + ["export", "base", "candidate", "candidate"],
        )
        verified = read(home / "verified.json")
        for role in ("qa", "reviewer"):
            before = read(self.folder / f"unsigned/{role}-verdict.json")
            after = verified["verdicts"][role]
            self.assertEqual(after["agent"], self.c.cfg[role])
            self.assertNotEqual(before["run"], after["run"])
            for verdict, revision in ((before, self.repo.tree), (after, self.repo.head)):
                ticket = read(self.slots / verdict["task"] / "input.json")
                self.assertEqual(ticket["briefing"]["revision"], revision)
        self.assertEqual(verified["tests"]["qa"]["revision"], self.repo.head)
        self.assertEqual(read(home / "published.json")["headRefOid"], self.repo.head)
        self.assertEqual(self.tick(), "await_coordinator")
        self.reply()
        self.assertEqual(self.tick(), "returned")
        before = self.board.effects.copy()
        for _ in range(3):
            self.assertEqual(self.tick(), "returned")
        self.assertEqual(self.board.effects, before)
        (reply,) = [m for m in self.c.messages if m.get("authorAgentId")]
        self.assertEqual(reply["id"], read(self.folder / "returned.json")["comment"])
        self.assertGreaterEqual(reply["createdAt"], self.task["completedAt"])
        self.assertEqual(self.board.effects["timer"], 3)
        self.assertEqual(self.repo.actions, ["commit", "push", "draft"])
        for effect in (
            "launch",
            "intent",
            "park",
            "inbox",
            "close",
            "verification-report",
            "verification-log",
        ):
            self.assertEqual(before[effect], 1, effect)
        self.assertEqual(len(self.c.rows), 7)
        self.assertEqual(len(self.board.cards), 1)
        self.assertEqual(before["settled"], int(faults))
        self.assertTrue(
            handoff.released(self.folder.parent, self.board, self.c.cfg, self.state.parent)
        )

    def reply(self):
        cfg = self.c.cfg
        result = intake.change.completion_result(
            lambda path: self.board.call("/api/" + path), cfg, self.task["id"]
        )
        self.assertEqual(result["revision"], self.repo.head)
        self.assertEqual(result["links"], read(self.folder / "completion.json")["links"])
        self.assertEqual(result["count"], 65)
        self.assertEqual(result["replyLanguage"], "Russian")
        links = " ".join(f"[{label}]({url})" for label, url in result["links"].items())
        run = dict(
            id=uid(),
            agentId=cfg["agent"],
            companyId=cfg["company"],
            status="succeeded",
            contextSnapshot=dict(
                issueId=cfg["chat"],
                wakeReason="chat_task_completed",
                chatCompletionUpdates=[dict(id=self.task["id"])],
            ),
        )
        self.board.runs[run["id"]] = run
        self.c.messages.append(
            dict(
                issueId=cfg["chat"],
                id=uid(),
                createdAt=self.now(),
                authorAgentId=cfg["agent"],
                createdByRunId=run["id"],
                body=result["issue"] + " " + result["revision"] + " " + links,
            )
        )

    def unconfirmed_write(self, failure, reason, actions):
        self.resolve(self.precommit())
        self.repo.failure = failure
        for _ in range(12):
            delivery.tick(self.host, self.board, {self.fx.profile["workflow"]: workflow.tick})
            if (self.folder / "hold.json").exists():
                break
            self.agents()
        self.assert_hold(reason)
        self.assertEqual(self.repo.actions, actions)
        self.assertNotEqual(self.task["status"], "done")
        self.assertFalse((self.folder / "returned.json").exists())

    def test_wrong_remote_head_stops_before_draft(self):
        self.unconfirmed_write("wrong-head", "Reconcile publication", ["commit", "push"])

    def test_no_draft_after_timeout_stops_before_done(self):
        self.unconfirmed_write("missing-draft", "Expected one draft", ["commit", "push", "draft"])

    def test_timeout_after_confirmed_remote_writes(self):
        self.finish(False, timeout=True)

    def test_large_reference_requires_separate_coordinator_and_lead_page_reads(self):
        self.intake(paged=True)
        self.assertEqual(self.tick(), "project_review")
        self.assertGreater(len(read(self.folder / "briefing.json")["pages"]), 4)
        self.agents()
        self.assertEqual(self.tick(), "native_transfer")
        self.assertEqual(len(self.c.rows), 2)

    def test_from_original_message_to_returned_draft(self):
        self.finish(False)

    def test_selective_design_return_and_qa_challenge_to_simulated_draft(self):
        self.team_run = True
        self.finish(False)
        design = read(self.native / "transfer.json")["design"]
        self.assertEqual(len(design), 7)
        self.assertEqual(
            self.sessions[-2:],
            [("architect", "domain-design"), ("architecture-reviewer", "review")],
        )
        self.assertNotIn(("aws-platform", "infrastructure-design"), self.sessions)
        self.assertIn("teamPolicy", read(self.folder / "delegated.json"))
        self.assertIn("Challenge ", read(self.folder / "signed/qa-verdict.json")["reason"])

    def interrupt_native(self):
        self.intake()
        self.assertEqual(self.tick(), "project_review")
        self.agents()
        self.assertEqual(self.tick(), "native_transfer")
        with patch.object(transfer, "deliver", side_effect=Interrupted):
            with self.assertRaises(Interrupted):
                self.drive()
        answer = (self.native / "native.md").read_text()
        events = [
            dict(type="item.completed", item=dict(type="agent_message", text=answer)),
            dict(type="turn.completed"),
        ]
        (self.native / "native.jsonl").write_text("\n".join(map(json.dumps, events)))
        self.driver.poll = lambda: 1
        self.driver.returncode = 1
        self.simulate_driver_exit()

    def poll_hold(self):
        delivery.tick(self.host, self.board, {self.fx.profile["workflow"]: workflow.tick})

    def test_interrupted_driver_adopts_one_verified_question(self):
        self.interrupt_native()
        self.poll_hold()
        self.assertEqual(self.task["status"], "blocked")
        self.assertEqual(read(self.folder / "progress.json")["state"], "native_hold")
        self.assertNotIn("saved question", self.task["unblockDescriptor"]["action"])
        self.poll_hold()
        self.assertFalse((self.folder / "hold.json").exists())
        self.assertEqual(self.task["status"], "in_review")
        self.assertEqual(read(self.folder / "progress.json")["state"], "native_transfer")
        self.assertEqual(handoff.PROCESSES[self.task["id"]].pid, 103)
        with patch.object(recovery, "notice") as post:
            recovery.pending(self.host, self.board, self.c.cfg, self.task, self.folder)
            post.assert_not_called()
        self.drive()
        self.assert_single_handoff()

    def test_wait_for_late_child_after_driver_loss(self):
        self.interrupt_native()
        (self.native / "native-exit.json").unlink()
        write(self.native / "native-wait.json", dict(pid=102, when=self.now()))
        with patch.object(recovery, "stopped", side_effect=ValueError("Still running")):
            for _ in range(3):
                self.poll_hold()
        self.assertEqual(self.task["status"], "blocked")
        self.assertFalse((self.folder / "native-intake/reconcile.json").exists())
        self.poll_hold()
        self.assertEqual(self.task["status"], "in_review")
        self.drive()
        self.assert_single_handoff()

    def test_an_unrelated_blocker_cannot_be_cleared(self):
        self.interrupt_native()
        self.poll_hold()
        self.task["unblockDescriptor"]["action"] = "Hold for another reason"
        self.poll_hold()
        self.assertTrue((self.folder / "hold.json").exists())
        self.assertEqual(self.task["status"], "blocked")
        self.assertFalse((self.folder / "native-intake/recovery").exists())

    def test_mismatched_response_stays_held(self):
        self.interrupt_native()
        (self.native / "native.md").write_text("A different answer")
        self.poll_hold()
        self.poll_hold()
        self.assertTrue((self.folder / "hold.json").exists())
        self.assertEqual(self.task["status"], "blocked")
        self.assertFalse((self.folder / "native-intake/recovery").exists())

    def test_second_interruption_is_held_without_another_recovery(self):
        self.interrupt_native()
        self.poll_hold()
        self.poll_hold()
        resumed = handoff.PROCESSES[self.task["id"]]
        resumed.poll = lambda: 1
        resumed.returncode = 1
        for _ in range(3):
            self.poll_hold()
        self.assertNotIn(self.task["id"], handoff.PROCESSES)
        self.assertEqual(self.task["status"], "blocked")
        self.assertNotIn("observe", read(self.folder / "hold.json"))
        self.assertFalse((self.folder / "native-intake/refinement").exists())
        self.assertFalse(self.board.cards)
        self.assertFalse(self.repo.actions)

    def test_partial_turn_cannot_trigger_a_second_driver(self):
        self.interrupt_native()
        (self.native / "native.jsonl").write_text('{"type":"turn.started"}\n')
        for _ in range(3):
            self.poll_hold()
        self.assertEqual(self.task["status"], "blocked")
        self.assertTrue((self.folder / "hold.json").exists())
        self.assertFalse((self.folder / "native-intake/recovery").exists())
        self.assertFalse(self.board.cards)
        self.assertFalse(self.repo.actions)

    def test_timed_out_child_is_never_replayed_even_with_an_answer(self):
        self.interrupt_native()
        write(self.native / "native-exit.json", dict(pid=102, outcome="expired", code=-15))
        for _ in range(3):
            self.poll_hold()
        self.assertIn("time limit", self.task["unblockDescriptor"]["action"])
        self.assertEqual(self.task["status"], "blocked")
        self.assertFalse((self.folder / "native-intake/recovery").exists())
        self.assertFalse(self.board.cards)

    def test_from_returned_design_through_interruption_and_correction(self):
        self.finish(True)

    def test_two_parked_returns_resume_from_the_seventh_role(self):
        self.intake()
        self.assertEqual(self.tick(), "project_review")
        self.agents()
        self.assertEqual(self.tick(), "native_transfer")
        calls = []
        home = self.native / "clarification"

        def invoke(folder, prompt):
            slot = int(folder.name.split("-")[0])
            if "clarification" in folder.parts:
                calls.append(slot)
                if slot > 6:
                    self.assertIn('"latest": "RETURN\\nMap failures"', prompt)
                    self.assertIn('"previous": ["RETURN\\nCheck size"]', prompt)
                body = {3: "RETURN\nCheck size", 6: "RETURN\nMap failures", 9: "PASS"}.get(
                    slot, "TECHNICAL\nValidate size and map failures."
                )
            else:
                body = "PASS" if folder.name.endswith("-review") else "Validate through EOF."
            (folder / "advice.md").write_text(body)
            events = [
                dict(type="thread.started", thread_id=uid()),
                dict(type="item.completed", item=dict(type="agent_message", text=body)),
                dict(type="turn.completed"),
            ]
            (folder / "events.jsonl").write_text("\n".join(map(json.dumps, events)))

        def old_limit(run, stage, findings, body):
            if findings:
                proof = [read(f / "receipt.json") for f in sorted((home / "roles").iterdir())]
                write(home / "conflict.json", dict(reason=body, proof=proof))
                raise ValueError("Old review limit")
            findings.append(body)

        self.enterContext(patch.object(transfer.roles, "materials", return_value={}))
        self.enterContext(patch.object(transfer.roles, "invoke", invoke))
        self.enterContext(patch.object(transfer.roles, "advice", recorded_advice))
        with (
            patch.object(transfer.roles, "correction", lambda evidence, findings: evidence),
            patch.object(transfer.roles, "record_return", old_limit),
            self.assertRaisesRegex(ValueError, "Old review limit"),
        ):
            self.drive()
        original = (home / "conflict.json").read_bytes()
        write(self.folder / "hold.json", dict(reason=recovery.INTERRUPTED))
        self.simulate_driver_exit()
        args = self.host, self.board, self.c.cfg, self.task, self.folder
        self.check_resume(args, home / "roles/6-requirements-analysis/advice.md")
        self.assertEqual(calls, list(range(1, 7)))
        self.drive()
        self.assertEqual(calls, list(range(1, 10)))
        self.assertEqual((home / "conflict.json").read_bytes(), original)
        self.assertEqual(len(read(home / "decision.json")["proof"]), 9)
        self.assert_single_handoff()

    def test_returned_design_is_assigned_once_to_the_registered_engineering_lead(self):
        import project_escalation as escalation

        self.intake()
        self.assertEqual(self.tick(), "project_review")
        self.agents()
        self.assertEqual(self.tick(), "native_transfer")
        review = dict(
            kind="technical",
            stage="Design",
            reason=escalation.REASON,
            finding="RETURN\nAlign the validation rule with the observed input.",
            message=self.c.msg["id"],
        )
        hold = dict(reason=recovery.INTERRUPTED, review=review)
        write(self.folder / "hold.json", hold)
        brief = dict(
            assignment=self.task["description"],
            engineeringConflict=review,
            pages=["Source at the selected revision.", "Returned error contract."],
        )
        self.assertFalse(escalation.eligible(dict(hold, review=dict(review, kind="owner"))))
        self.assertFalse(escalation.eligible(dict(hold, nativePause=True)))
        self.assertFalse(escalation.eligible(dict(hold, review=dict(review, stage="Requirements"))))
        args = self.host, self.board, self.c.cfg, self.task, self.folder, hold, self.c.rows
        with (
            patch.object(recovery, "verify", return_value={"engineeringBrief": brief}),
            patch.object(recovery, "recover") as resume,
        ):
            self.assertTrue(escalation.tick(*args))
            self.assertTrue(escalation.tick(*args))
            self.assertEqual(len(self.c.rows), 3)
            child = self.c.rows[-1]
            self.assertEqual(child["title"], transfer.change.DESIGN_REVIEW)
            self.assertEqual(child["assigneeAgentId"], self.c.cfg["lead"])
            self.assertEqual(child["parentId"], self.task["id"])
            resume.assert_not_called()
            self.agents()
            self.assertTrue(escalation.tick(*args))
            resume.assert_called_once()
            directory = self.folder / "native-intake/recovery"
            directory.mkdir()
            self.assertFalse(escalation.tick(*args))
            resume.assert_called_once()
        verify = self.host, self.board, self.c.cfg, self.task, self.folder, brief
        result = escalation.verify_decision(*verify)
        self.assertEqual(result["task"], child["id"])
        self.assertEqual(result["decision"], "pass")
        slot = self.slots / child["id"]
        page = slot / ("part-" + result["run"] + "-1.json")
        page.unlink()
        with self.assertRaises((ValueError, FileNotFoundError)):
            escalation.verify_decision(*verify)
        self.assertFalse(self.board.cards)
        self.assertFalse(self.repo.actions)

    def test_arbitration_replaces_design_only_after_a_fresh_review(self):
        roles = transfer.roles
        calls = []

        def advise(run, index, spec, evidence, prior):
            calls.append(spec[0])
            self.assertEqual(evidence["engineeringLead"]["reason"], "Use local checks.")
            self.assertEqual(evidence["correction"]["latest"], "RETURN\nAmbiguity")
            return ("REVISED\nOne design" if index == 1 else "PASS\nVerified"), dict(session=uid())

        run = SimpleNamespace(ws=self.ws, host=self.host, save=write)
        returned = {
            "user-stories": "Original story",
            "delivery-planning": "Plan",
            "infrastructure-design": "No changes",
            "domain-design": "Superseded",
            "review": "RETURN\nAmbiguity",
        }
        decision = dict(
            role="lead", decision="pass", identifier="SDV-300", reason="Use local checks."
        )
        args = run, self.root, {}, returned, {"old": dict(session=uid())}, decision
        with patch.object(roles, "advice", side_effect=advise):
            data, proof = roles.resolve_design(*args)
        self.assertEqual(calls, ["architect", "architecture-reviewer"])
        self.assertEqual(data["user-stories"], "Original story")
        self.assertNotIn("Superseded", str(data))
        self.assertEqual(len(proof), 3)
        with (
            patch.object(roles, "advice", return_value=("REVISED\nOne design", args[4]["old"])),
            self.assertRaises(ValueError),
        ):
            roles.resolve_design(*args)
        with (
            patch.object(
                roles,
                "advice",
                side_effect=[
                    ("REVISED\nOne design", dict(session=uid())),
                    ("RETURN\nAmbiguity", dict(session=uid())),
                ],
            ),
            self.assertRaisesRegex(ValueError, "Repeated technical"),
        ):
            roles.resolve_design(*args)

    def exercise_review_stop(self, kind, expected):
        self.intake()
        self.assertEqual(self.tick(), "project_review")
        self.agents()
        self.assertEqual(self.tick(), "native_transfer")
        verdict = "ESCALATE" if kind == "owner" else "RETURN"

        def role(*a, **kwargs):
            text, pin = self.advice(*a, **kwargs)
            if a[2][0] == "product-lead":
                text = verdict + "\nUnresolved scope boundary."
            return text, pin

        with patch.object(transfer.roles, "advice", role), self.assertRaises(ValueError):
            self.drive()
        review = recovery.review_stop_record(self.folder, recovery.INTERRUPTED)
        self.assertEqual(review["kind"], kind)
        hold = dict(reason=recovery.INTERRUPTED, review=review)
        write(self.folder / "hold.json", hold)
        for _ in range(3):
            delivery.tick(self.host, self.board, {self.fx.profile["workflow"]: workflow.tick})
        self.assertEqual(len(self.board.cards), expected)
        self.assertEqual(len(self.board.documents), 1)
        self.assertFalse((self.folder / "delegated.json").exists())
        self.assertFalse(self.repo.actions)

    def test_conflict_posts_only_one_owner_question(self):
        self.exercise_review_stop("owner", 1)
        self.assertEqual(self.board.cards[0]["effectiveResolverPolicy"], "human_only")

    def test_repeated_finding_only_reports_a_technical_stop(self):
        self.exercise_review_stop("technical", 0)

    def test_returned_partial_sources_resume_at_the_authors_only(self):
        self.intake()
        self.assertEqual(self.tick(), "project_review")
        self.agents()
        self.assertEqual(self.tick(), "native_transfer")
        calls = []

        def invoke(folder, prompt):
            name = folder.name.split("-", 1)[1]
            calls.append(name)
            if "clarification" in folder.parts:
                body = "PASS" if folder.name.startswith("3-") else "TECHNICAL\nJSON Lines"
            elif name == "review":
                body = "PASS" if "refinement-1" in folder.parts else "RETURN\nMissing temporal.py"
            else:
                body = "REVISED\nValidate through EOF."
            if "refinement-1" in folder.parts:
                self.assertIn("Pinned admission logic", prompt)
                self.assertIn("Missing temporal.py", prompt)
            (folder / "advice.md").write_text(body)
            events = [
                dict(type="thread.started", thread_id=uid()),
                dict(type="item.completed", item=dict(type="agent_message", text=body)),
                dict(type="turn.completed"),
            ]
            (folder / "events.jsonl").write_text("\n".join(map(json.dumps, events)))

        def earlier(run):
            selected = transfer.proposal(run.pins, run.text, run.request, legacy=True)
            park, review = transfer.pause(run)
            inputs = transfer.design_inputs
            with patch.object(transfer, "design_inputs", lambda *a: inputs(*a, legacy=True)):
                transfer.technical(run, self.task, selected, park, review)

        self.enterContext(patch.object(transfer.roles, "materials", return_value={}))
        self.enterContext(patch.object(transfer.roles, "invoke", invoke))
        self.enterContext(patch.object(transfer.roles, "advice", recorded_advice))
        with (
            patch.object(transfer, "deliver", earlier),
            # Seed a transcript from the two-revision policy. Restore the
            # current policy before reading or resuming this transcript.
            patch.object(transfer.roles, "REVIEW_LIMIT", 3),
            patch.object(transfer.roles, "correction", lambda evidence, findings: evidence),
            patch.object(transfer.roles, "record_return", lambda r, s, f, b: f.append(b)),
            self.assertRaisesRegex(ValueError, "Independent review returned"),
        ):
            self.drive()
        self.assertEqual(len(calls), 15)
        write(self.folder / "hold.json", dict(reason=recovery.INTERRUPTED))
        args = self.host, self.board, self.c.cfg, self.task, self.folder
        recovery.block_handoff(*args)
        self.assertEqual(self.task["status"], "blocked")
        self.assertEqual(self.task["unblockDescriptor"]["owner"], "board")
        self.assertNotIn("comment", self.task)
        self.simulate_driver_exit()
        self.check_resume(args, self.native / "refinement-0/roles/6-review/advice.md")
        self.assertEqual(len(calls), 15)
        self.drive()
        self.assertEqual(calls[15:], ["requirements-analysis", "domain-design", "review"])
        self.assert_single_handoff()

    def simulate_driver_exit(self):
        self.enterContext(patch.object(recovery, "stopped"))
        self.enterContext(
            patch.object(
                handoff,
                "os",
                SimpleNamespace(
                    **(vars(handoff.os) | {"getpid": lambda: 103, "kill": self.no_process})
                ),
            )
        )
        self.enterContext(
            patch.object(
                recovery,
                "subprocess",
                SimpleNamespace(
                    Popen=lambda *a, **k: SimpleNamespace(pid=103, poll=lambda: None),
                    DEVNULL=-1,
                    STDOUT=-2,
                ),
            )
        )

    def check_resume(self, args, file):
        saved = file.read_bytes()
        file.write_text("PASS")
        with self.assertRaises(ValueError):
            recovery.recover(*args, False)
        file.write_bytes(saved)
        self.assertIn("Verified", recovery.recover(*args, False))
        recovery.recover(*args, True)
        self.assertEqual(recovery.recover(*args, True), "Already handed off")

    def assert_single_handoff(self):
        self.assertEqual(self.board.effects["park"], 1)
        self.assertEqual(self.board.effects["intent"], 1)
        self.assertEqual(self.board.effects["requirements-analysis"], 1)
        self.assertEqual(self.tick(), "await_authority")
        self.assertEqual(self.tick(), "await_authority")
        self.assertEqual(len(self.board.cards), 1)
        self.assertFalse(self.repo.actions)

    @staticmethod
    def no_process(*args):
        raise ProcessLookupError

    def assert_hold(self, reason):
        for _ in range(2):
            delivery.tick(self.host, self.board, {self.fx.profile["workflow"]: workflow.tick})
            self.assertIn(reason, read(self.folder / "hold.json")["reason"])
            self.assertFalse(self.repo.drafts)
            self.assertFalse((self.folder / "completion.json").exists())
            self.assertEqual(len(self.board.cards), 1)

    def test_owner_refusal_never_signs_on_repeat(self):
        self.resolve(self.precommit(), "rejected")
        self.assertEqual(self.tick(), "kept_local")
        self.assertEqual(self.tick(), "kept_local")
        self.assertFalse(self.repo.actions)
        self.assertEqual(self.board.effects["inbox"], 1)

    def test_agent_cannot_resolve_owner_dco(self):
        item = self.precommit()
        self.resolve(item)
        item["resolvedByAgentId"] = self.c.cfg["lead"]
        self.assert_hold("Not the registered owner")
        self.assertFalse(self.repo.actions)

    def test_changed_contribution_revision_stops_before_signing(self):
        item = self.precommit()
        self.resolve(item)
        doc = item["payload"]["target"]["key"]
        self.board.documents[f"/api/issues/{self.task['id']}/documents/{doc}"][
            "latestRevisionId"
        ] = uid()
        self.assert_hold("Document revision changed")
        self.assertFalse(self.repo.actions)

    def test_open_draft_moved_while_waiting_for_dco(self):
        item = self.precommit()
        self.resolve(item)
        self.pins["openWork"][0]["head"] = "e" * 40
        self.assert_hold("Git baseline, open work or specification changed")
        self.assertFalse(self.repo.actions)

    def test_signed_qa_count_must_match_candidate(self):
        self.resolve(self.precommit())
        self.assertEqual(self.tick(), "signed_verification")
        self.assertEqual(self.tick(), "signed_verification")
        self.agents()
        self.assertEqual(self.repo.actions, ["commit"])
        with patch.object(candidate, "suite", return_value=dict(tests=64, revision=self.repo.head)):
            self.assert_hold("Invalid execution scope")
        self.assertEqual(self.repo.actions, ["commit"])
        self.assertFalse((self.folder / "signed/reviewer-verdict.json").exists())

    def test_wait_deadline_preserves_the_original_intent(self):
        self.intake()
        self.assertEqual(self.tick(), "project_review")
        self.agents()
        self.assertEqual(self.tick(), "native_transfer")
        # No worker heartbeat arrives after reservation. Advance virtual time only.
        with patch.object(self, "heartbeat"):
            with self.assertRaises(TimeoutError):
                self.drive()
        self.assertEqual(self.elapsed, 122)
        self.assertTrue((self.folder / "hold.json").samefile(self.native / "reservation.json"))
        self.assertFalse(self.board.cards)
        self.assertFalse(self.repo.actions)
        self.drive()
        self.assertEqual(self.tick(), "await_authority")
        self.assertEqual(self.board.effects["intent"], 1)
        self.assertEqual(self.board.effects["park"], 1)
        self.assertEqual(len(self.board.cards), 1)
