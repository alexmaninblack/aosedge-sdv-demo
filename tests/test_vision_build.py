# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline transition tests. Only external services and the product suite are fixtures."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import vision_build as build
import vision_completion as final
import vision_decision_host as worker
import vision_delivery as vd
from vision_execution import decision_text, digest, read

sys.path.pop(0)
import test_vision_completion as base
from test_vision_completion import block, ts, uid, write


class Build(unittest.TestCase):
    def setUp(self):
        base.Completion.make_fixture(self)
        self.root = root = self.host.ROOT
        self.host.attach = self.attach
        self.host.report = self.report
        self.host.vd = vd
        self.cfg.update(
            startBuildAndTest=True,
            workspace=uid(),
            roleWorkspace=uid(),
            base="b" * 40,
            reviewer=uid(),
            python="interpreter",
            checkout=str(root / "workspaces/checkout"),
        )
        self.roles = dict(self.cfg, qa=uid(), engineer=uid())
        write(root / "execution.json", self.roles)
        probe = root / "evidence/probe.py"
        probe.write_text("test")
        self.cfg["files"] = {"probe": {"path": str(probe), "digest": digest(b"test")}}
        self.slots = root / "paperclip/agent-tools/vision-execution/slots"
        self.slots.mkdir(parents=True)
        self.plan = uid()
        write(
            self.slots.parent / "recovery.json",
            {
                "parent": self.task["id"],
                "revision": self.plan,
                "request": digest(self.task["description"].encode()),
            },
        )
        self.candidate = {
            "head": self.head,
            "tree": "c" * 40,
            "base": self.cfg["base"],
            "patchSha256": "d" * 64,
        }
        self.review = {"task": uid(), "identifier": "SDV-99", "run": uid(), "comment": uid()}
        (self.slots / self.review["task"]).mkdir()
        write(
            self.slots / self.review["task"] / "input.json",
            {"briefing": {"approvedPlan": self.plan}},
        )
        pub = root / "evidence/implementation" / ("publication-" + self.head[:12])
        pub.mkdir(parents=True)
        url = "https://github.com/" + vd.REPO + "/pull/42"
        write(pub / "published.json", dict(self.candidate, draft=True, url=url))
        self.owner["title"] = "Review Code Generation"
        self.api["/api/projects/" + self.cfg["project"]]["status"] = "in_progress"
        self.list_path = "/api/companies/" + self.cfg["company"] + "/issues"
        self.children = []
        self.qa = root / "evidence/build-and-test/qa"
        self.directory = self.directory.parent / "build"
        self.question = "abc12345"
        self.audit.write_text(self.gate(build.STAGE, build.BUILD, self.question, 0))
        self.state.write_text("- [?] code-generation — EXECUTE\n")
        code = f"- Commit: `{self.head}`.\n" + " ".join(self.candidate.values()) + " SDV-99 " + url
        self.code = self.scope / "construction/code-generation/code-summary.md"
        self.code.parent.mkdir(parents=True)
        self.code.write_text(code)
        (self.code.parent / "stage-evidence.md").write_text(code)
        req = self.scope / "inception/requirements-analysis/requirements.md"
        req.parent.mkdir(parents=True)
        req.write_text("Recovery on a successful publication")
        self.last.update(
            stage=build.STAGE,
            native=final.pin_question(self.scope, build.STAGE, build.BUILD),
            packet=build.fingerprint(build.watch.load_packet(self.scope, build.STAGE)),
        )
        write(root / "decision-route.json", self.cfg)
        write(root / "evidence/delivered.json", self.last)
        self.enterContext(patch.object(build.suite, "identify", return_value=self.candidate))
        self.enterContext(patch.object(vd, "verify_git", side_effect=self.verify))
        self.enterContext(patch.object(build, "resume", side_effect=self.resume))
        self.enterContext(patch.object(build.suite, "run_suite", side_effect=self.run_suite))
        self.enterContext(
            patch.object(build.watch, "comment", return_value="Review this evidence.")
        )
        self.enterContext(
            patch.object(
                worker,
                "assignment",
                return_value={
                    "route": "check_then_owner",
                    "identifier": "SDV-102",
                    "comment": uid(),
                    "answers": {"recommendation": "Review results."},
                },
            )
        )
        self.specialist = final.specialist
        self.enterContext(patch.object(final, "specialist", side_effect=self.lookup))

    def verify(self, checkout, gate, cfg):
        self.assertEqual(gate["sha"], self.head)
        self.assertEqual(gate["tree"], self.candidate["tree"])

    def lookup(self, *args):
        return self.review if args[4] == "reviewer" else self.specialist(*args)

    def gate(self, stage, next_stage, question, second):
        return block(
            "STAGE_AWAITING_APPROVAL",
            Timestamp=ts(second),
            Stage=stage,
            Next_Stage=next_stage,
            Open_Decisions=0,
            Question_Type="gate",
            Question_Chat=self.thread,
            Question_Id=question,
        )

    def effect(self, name):
        self.calls.append(name)
        if self.failure == name:
            self.failure = None
            raise ConnectionError("lost reply")

    def resume(self, host, cfg, folder, pin, proof, submission=None):
        def append(*events):
            with self.audit.open("a") as out:
                for event in events:
                    out.write("\n---\n" + event)

        if submission is None:
            owner = proof["decision"]
            reply = " ".join(
                [
                    owner["interaction"],
                    owner["time"],
                    owner["target"]["revisionId"],
                    *self.candidate.values(),
                ]
            )
            append(
                block(
                    "HUMAN_TURN",
                    Timestamp=ts(2),
                    Session=self.thread,
                    Open_Questions=self.question,
                    Message_Id="answer",
                ),
                block(
                    "GATE_APPROVED",
                    Timestamp=ts(3),
                    Stage=build.STAGE,
                    User_Input="Approve",
                    Message_Id="answer",
                    Person_Reply=reply,
                ),
                block("STAGE_COMPLETED", Timestamp=ts(3), Stage=build.STAGE),
                block("STAGE_STARTED", Timestamp=ts(3), Stage=build.BUILD),
            )
            self.state.write_text(
                "- [x] code-generation — EXECUTE\n- **Current Stage**: build-and-test\n"
            )
            self.effect("relay")
            return
        path = self.scope / "construction/build-and-test"
        path.mkdir()
        (path / "test-results.md").write_text(str(submission) + str(self.candidate))
        (path / "build-and-test-summary.md").write_text("Offline results")
        append(self.gate(build.BUILD, "none", "bbbbbbbb", 10))
        with self.state.open("a") as out:
            out.write("- [?] build-and-test — EXECUTE\n")
        self.effect("submission")

    def call(self, path, method="GET", body=None, raw=False):
        if method == "GET":
            if path.startswith(self.list_path + "?"):
                return deepcopy(self.children)
            return deepcopy(self.api[path])
        if path == self.list_path and method == "POST":
            self.child = dict(
                body, id=uid(), identifier="SDV-101", companyId=self.cfg["company"], createdAt=ts(4)
            )
            self.children.append(self.child)
            self.api[final.ISSUES + self.child["id"]] = self.child
            self.effect("create")
            return self.child
        if path == final.ISSUES + self.child["id"] and method == "PATCH":
            self.child.update(body)
            self.effect("wake")
            return self.child
        if path == self.path + "/interactions" and method == "POST":
            question = dict(body, id=uid(), status="pending", effectiveResolverPolicy="human_only")
            self.api[path].append(question)
            self.effect("question")
            return question
        self.fail((path, method))

    def attach(self, board, task, name, data, dest):
        key = "attachment/" + name
        if key not in self.api:
            url = "/api/attachments/" + uid() + "/content"
            self.api[key] = url
            self.api[url] = data
            self.effect("upload-" + name.split(".")[-1])
        self.assertEqual(self.api[self.api[key]], data)
        return self.api[key]

    def report(self, board, path, key, title, body, dest):
        route = path + "/documents/" + key
        if route not in self.api:
            self.api[route] = {"id": uid(), "latestRevisionId": uid(), "body": body}
            self.effect("report" if key.startswith("offline-") else "proposal")
        doc = self.api[route]
        self.assertEqual(doc["body"], body)
        build.save(
            self.host,
            dest / "document.json",
            {
                "document": doc["id"],
                "revision": doc["latestRevisionId"],
                "digest": digest(body.strip().encode()),
            },
        )
        return doc

    def request(self):
        self.slot = self.slots / self.child["id"]
        key = read(self.slot / "input.json")["key"]
        self.dispatch = {
            "task": self.child["id"],
            "run": uid(),
            "role": "qa",
            "agent": self.roles["qa"],
            "key": key,
        }
        for file in ("inspected.json", "request.json"):
            write(self.slot / file, self.dispatch)
        self.run_record = {
            "id": self.dispatch["run"],
            "status": "running",
            "companyId": self.cfg["company"],
            "issueId": self.child["id"],
            "agentId": self.roles["qa"],
            "startedAt": ts(5),
        }
        self.api["/api/heartbeat-runs/" + self.dispatch["run"]] = self.run_record

    def decide(self):
        self.child.update(status="done")
        self.run_record.update(status="succeeded", finishedAt=ts(9))
        d = dict(
            self.dispatch, decision="pass", reason="The independent offline comparisons passed."
        )
        write(self.slot / "decision.json", d)
        self.api[final.ISSUES + self.child["id"] + "/comments"] = [
            {
                "id": uid(),
                "authorAgentId": d["agent"],
                "createdByRunId": d["run"],
                "body": decision_text(d),
            }
        ]

    def run_suite(self, checkout, candidate, probe, sha, python, qa):
        self.effect("suite")
        (qa / "offline.log").write_bytes(b"fixture")
        checks = []
        for name in build.suite.CHECKS:
            negative = name == "base behavior with new tests"
            checks.append(
                {
                    "check": name,
                    "checkout": "base" if name.startswith("base ") else "head",
                    "expectedFailure": negative,
                    "exit": int(negative),
                    "observedFailures": list(range(8)),
                    "tests": {"base source": 54, "candidate source": 64}.get(name, 10),
                    "cases": 10,
                }
            )
        return {
            "passed": True,
            "candidate": candidate,
            "started": ts(6),
            "finished": ts(7),
            "checks": checks,
            "logSha256": digest(b"fixture"),
            "admissionProbeSha256": sha,
            "order": {"checks": 32},
            "overlap": {"repeats": 10},
        }

    def poll(self):
        return worker.tick(self.host, self)

    def provision(self):
        self.poll()
        self.poll()
        self.poll()
        self.request()

    def verified(self):
        self.provision()
        self.poll()
        self.decide()

    def drive(self):
        for _ in range(15):
            try:
                self.poll()
            except ConnectionError:
                continue
            if self.children and self.child["status"] == "todo":
                if not hasattr(self, "slot"):
                    self.request()
                if (self.slot / "result.json").exists():
                    self.decide()
            if build.watch.previous_receipt(self.root / "evidence")["stage"] == build.BUILD:
                break
        for event in (
            "relay",
            "create",
            "wake",
            "suite",
            "upload-log",
            "upload-json",
            "submission",
            "report",
            "proposal",
            "question",
        ):
            self.assertEqual(self.calls.count(event), 1, event)
        self.assertEqual(len(self.api[self.path + "/interactions"]), 2)
        self.assertEqual(self.api[self.path + "/interactions"][-1]["status"], "pending")
        before = self.calls.copy()
        self.poll()
        self.assertEqual(before, self.calls)
        self.assertEqual(self.task["status"], "in_review")

    def test_owner_to_next_gate(self):
        self.drive()

    def test_changed_chat_owner(self):
        self.api[final.ISSUES + self.cfg["chat"]]["conversationUserId"] = uid()
        with self.assertRaises(ValueError):
            self.poll()
        self.assertEqual(self.calls, [])

    def test_changed_check_inventory(self):
        self.provision()

        def altered(*args):
            result = self.run_suite(*args)
            result["checks"][7]["check"] = "unrelated check"
            return result

        with (
            patch.object(build.suite, "run_suite", side_effect=altered),
            self.assertRaises(ValueError),
        ):
            self.poll()
        self.assertFalse(read(self.slot / "result.json")["summary"]["passed"])

    def test_runner_stops_before_delivery(self):
        self.provision()

        def interrupted(*args):
            result = self.run_suite(*args)
            self.run_record["status"] = "cancelled"
            return result

        with (
            patch.object(build.suite, "run_suite", side_effect=interrupted),
            self.assertRaises(ValueError),
        ):
            self.poll()
        self.assertTrue((self.qa / "qa-result.json").exists())
        self.assertFalse((self.slot / "result.json").exists())
        self.assertNotIn("report", self.calls)

    def test_coordinator_rechecks_packet(self):
        self.verified()
        self.poll()
        observe = build.watch.observe

        def tamper(*args, **kwargs):
            (self.scope / "construction/build-and-test/test-results.md").write_text("different")
            return observe(*args, **kwargs)

        with (
            patch.object(build.watch, "observe", side_effect=tamper),
            self.assertRaises(ValueError),
        ):
            self.poll()
        self.assertNotIn("question", self.calls)

    def test_no_implicit_enrollment(self):
        self.cfg.pop("startBuildAndTest")
        write(self.root / "decision-route.json", self.cfg)
        self.poll()
        self.assertEqual(self.calls, [])

    def test_lost_relay_reply(self):
        self.failure = "relay"
        self.drive()

    def test_lost_create_reply(self):
        self.failure = "create"
        self.drive()

    def test_lost_wake_reply(self):
        self.failure = "wake"
        self.drive()

    def test_lost_upload_log_reply(self):
        self.failure = "upload-log"
        self.drive()

    def test_lost_upload_json_reply(self):
        self.failure = "upload-json"
        self.drive()

    def test_lost_report_reply(self):
        self.failure = "report"
        self.drive()

    def test_lost_submission_reply(self):
        self.failure = "submission"
        self.drive()

    def test_lost_proposal_reply(self):
        self.failure = "proposal"
        self.drive()

    def test_lost_question_reply(self):
        self.failure = "question"
        self.drive()

    def test_hold_pending(self):
        self.owner.update(status="pending")
        self.poll()
        self.assertEqual(self.calls, [])

    def test_rejection(self):
        self.owner.update(status="rejected", result={"outcome": "rejected"})
        self.poll()
        self.assertEqual(self.calls, [])

    def test_changed_approval(self):
        self.doc["latestRevisionId"] = uid()
        with self.assertRaises(ValueError):
            self.poll()
        self.assertEqual(self.calls, [])

    def test_changed_packet(self):
        self.code.write_text("changed")
        with self.assertRaises(ValueError):
            self.poll()
        self.assertEqual(self.calls, [])

    def test_changed_draft(self):
        with (
            patch.object(vd, "verify_git", side_effect=vd.Hold("Changed PR")),
            self.assertRaises(vd.Hold),
        ):
            self.poll()
        self.assertEqual(self.calls, [])

    def test_unlinked_native_answer(self):
        self.poll()
        self.audit.write_text(self.audit.read_text().replace(self.owner["id"], uid()))
        with self.assertRaises(ValueError):
            self.poll()
        self.assertEqual(self.calls, ["relay"])

    def test_no_retry_of_uncertain_native_turn(self):
        with patch.object(build, "resume") as resume:
            self.poll()
            self.poll()
            self.assertEqual(resume.call_count, 1)
        self.assertEqual(read(self.directory / "progress.json")["state"], "hold_unknown_relay")

    def test_wrong_qa_run(self):
        self.provision()
        write(self.slot / "inspected.json", dict(self.dispatch, run=uid()))
        with self.assertRaises(ValueError):
            self.poll()
        self.assertNotIn("suite", self.calls)

    def test_qa_dispatch_without_receipt(self):
        self.provision()
        vd.journal(self.qa, "dispatch", "started")
        with self.assertRaises(vd.Hold):
            self.poll()
        self.assertNotIn("suite", self.calls)

    def test_recover_before_result_delivery(self):
        self.provision()
        self.poll()
        (self.slot / "result.json").unlink()
        self.poll()
        self.assertEqual(read(self.slot / "result.json"), read(self.qa / "qa-result.json"))
        self.assertEqual(self.calls.count("suite"), 1)

    def test_stale_evidence(self):
        self.provision()

        def stale(*args):
            return dict(self.run_suite(*args), started=ts(1))

        with (
            patch.object(build.suite, "run_suite", side_effect=stale),
            self.assertRaises(ValueError),
        ):
            self.poll()
        self.assertFalse(read(self.slot / "result.json")["summary"]["passed"])
        self.assertNotIn("report", self.calls)

    def test_changed_log(self):
        self.verified()
        (self.qa / "offline.log").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.poll()
        self.assertNotIn("report", self.calls)

    def test_failure_is_not_retried(self):
        self.provision()
        with patch.object(build.suite, "run_suite", side_effect=ValueError("test failed")) as run:
            for _ in range(2):
                with self.assertRaises(ValueError):
                    self.poll()
            self.assertEqual(run.call_count, 1)
        self.assertFalse(read(self.slot / "result.json")["summary"]["passed"])
        self.assertNotIn("report", self.calls)

    def test_no_agent_comment(self):
        self.verified()
        self.api[final.ISSUES + self.child["id"] + "/comments"].clear()
        with self.assertRaises(ValueError):
            self.poll()
        self.assertNotIn("report", self.calls)

    def test_ambiguous_children(self):
        self.poll()
        self.poll()
        self.children.append(dict(self.child, id=uid()))
        with self.assertRaises(vd.Hold):
            self.poll()
        self.assertNotIn("wake", self.calls)

    def test_packet_without_verified_files(self):
        self.verified()
        self.poll()
        (self.scope / "construction/build-and-test/test-results.md").write_text("PASS")
        with self.assertRaises(ValueError):
            self.poll()
        self.assertNotIn("question", self.calls)
