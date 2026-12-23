# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Question preservation, independent decisions and safe recovery without live services."""

import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock
from uuid import uuid4

with patch.object(
    sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/engineering"), *sys.path]
):
    import project_change as change
    import project_handoff as handoff
    import project_questions as q
    import project_recovery as recovery
    from vision_execution import digest


def write(path, data):
    path.write_text(json.dumps(data))


class Clarification(unittest.TestCase):
    def setUp(self):
        ws = self.ws = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        scope = self.scope = ws / "aidlc/spaces/default/intents/change"
        self.phase = scope / "inception/requirements-analysis"
        self.phase.mkdir(parents=True)
        (scope.parent / "active-intent").write_text("change")
        self.state = scope / "aidlc-state.md"
        self.state.write_text(
            "- [-] requirements-analysis — EXECUTE\n- [ ] user-stories — EXECUTE\n"
            "- **Current Stage**: requirements-analysis\n- **Status**: Running\n"
        )
        (scope / "audit").mkdir()
        self.log = scope / "audit/events.md"
        self.log.write_text(
            "**Event**: DECISION_RECORDED\n**Stage**: requirements-analysis\n"
            "**Question Id**: q1\n**Question Type**: answer-mode\n"
            "**Question Chat**: " + str(uuid4()) + "\n"
        )
        self.file = self.phase / q.FILE
        self.file.write_text("Which interface?\n[Answer]:\n")
        self.host = SimpleNamespace(write=write)
        self.task = dict(
            id=str(uuid4()),
            description="Review this offline diagnostic.",
            companyId="c",
            projectId="p",
            identifier="LAB-1",
            originIssueId="chat",
            assigneeAgentId="lead",
            createdByAgentId="agent",
        )
        self.folder = ws / self.task["id"]
        self.folder.mkdir()

    def test_only_live_unanswered_questions(self):
        self.assertEqual(q.capture(self.scope)["question"], "q1")
        self.file.write_text("[Answer]: A\n[Answer]:\n")
        with self.assertRaises(ValueError):
            q.capture(self.scope)
        self.file.write_text("[Answer]:\n")
        self.log.write_text("**Event**: GATE_APPROVED\n\n---\n" + self.log.read_text())
        with self.assertRaises(ValueError):
            q.capture(self.scope)

    def test_parked_question_is_not_a_completed_review(self):
        record = q.capture(self.scope)
        self.state.write_text("- **Parked At Stage**: requirements-analysis\n")
        self.log.write_text(
            self.log.read_text()
            + "\n---\n**Event**: WORKFLOW_PARKED\n**Stage**: requirements-analysis\n"
        )
        events = q.stages.events(self.scope)
        proof = dict(
            state=digest(self.state.read_bytes()),
            event=events[-1],
            history=change.fingerprint(events),
            native=record["native"],
            clarification=record["review"],
        )
        handoff.parked(self.scope, proof)
        with self.assertRaises(ValueError):
            handoff.parked(
                self.scope, dict(proof, clarification=dict(record["review"], question="other"))
            )
        self.file.write_text("[Answer]: A")
        with self.assertRaises(ValueError):
            handoff.parked(self.scope, proof)

    def decide(self, responses):
        write(self.folder / "briefing.json", dict(trace={"useCase": "U"}))
        run = SimpleNamespace(
            native=self.folder,
            ws=self.ws,
            scope=self.scope,
            folder=self.folder,
            host=self.host,
            lead=dict(reason="pass"),
            pins={"main": "main"},
            save=lambda path, value: recovery.finish.save(self.host, path, value),
        )
        original = q.capture(self.scope)
        park = dict(clarification=original["review"], native=original["native"])
        with (
            patch.object(q, "examples", return_value={}),
            patch.object(q.roles, "advice", side_effect=responses),
        ):
            return q.decide(run, self.task, {"references": []}, park, original["review"])

    def test_roles_revise_without_owner_decision(self):
        result = self.decide(
            [
                (v, dict(session=str(i)))
                for i, v in enumerate(
                    ("TECHNICAL", "TECHNICAL", "RETURN", "TECHNICAL\nRevised", "TECHNICAL", "PASS")
                )
            ]
        )
        self.assertEqual(len(result["proof"]), 6)
        self.assertIn("Revised", result["requirement"])
        self.assertEqual(self.file.read_text(), "Which interface?\n[Answer]:\n")

    def test_review_budget_and_normalized_cycles_cannot_produce_a_pass(self):
        run = SimpleNamespace()
        findings = []
        for item in ["First", "Second", "Third"]:
            q.roles.record_return(run, "Requirements", findings, "RETURN\n" + item)
        with self.assertRaisesRegex(ValueError, "Repeated technical finding"):
            q.roles.record_return(run, "Requirements", findings, "**return**  FIRST.")
        with self.assertRaisesRegex(ValueError, "Technical review limit"):
            q.roles.record_return(run, "Requirements", findings, "RETURN\nFourth")
        self.assertFalse((self.folder / "clarification/decision.json").exists())

    def test_design_separates_original_from_coordinator_interpretation(self):
        base = dict(assignment="Stop after match.", earlier=[])
        tagged = recovery.transfer.with_source(base, "owner-message", "Return the index.", True)
        self.assertEqual(tagged["originalRequest"]["text"], "Return the index.")
        self.assertEqual(tagged["originalRequest"]["messageId"], "owner-message")
        self.assertEqual(tagged["assignment"], base["assignment"])
        self.assertIn("technical decision", tagged["decisionSource"])
        self.assertNotIn("originalRequest", base)

    def test_read_only_prior_role_requires_the_same_input_and_complete_receipt(self):
        run = SimpleNamespace(
            native=self.folder,
            ws=self.ws,
            host=Mock(),
            save=lambda path, value: recovery.finish.save(self.host, path, value),
        )

        def complete(folder, _text):
            reply = "RETURN"
            write(folder / "launch.json", {"state": "started"})
            (folder / "advice.md").write_text(reply)
            (folder / "events.jsonl").write_text(
                "\n".join(
                    map(
                        json.dumps,
                        [
                            dict(type="thread.started", thread_id="one"),
                            dict(
                                type="item.completed", item=dict(type="agent_message", text=reply)
                            ),
                            dict(type="turn.completed"),
                        ],
                    )
                )
            )

        args = (run, 1, q.roles.ROLES[-1], {"input": "original"}, {})
        with (
            patch.object(q.roles, "materials", return_value={}),
            patch.object(q.roles, "invoke", side_effect=complete) as invoke,
        ):
            result = q.roles.advice(*args)
            self.assertEqual(q.roles.advice(*args, verify=True), result)
            with self.assertRaises(ValueError):
                q.roles.advice(*args[:3], {"input": "replacement"}, {}, verify=True)
            (self.folder / "roles/1-review/receipt.json").unlink()
            with self.assertRaises(ValueError):
                q.roles.advice(*args, verify=True)
            invoke.assert_called_once()
            run.host.audit.assert_called_once()

    def test_recover_only_two_verified_returns(self):
        def answer(run, index, spec, evidence, prior, *, verify):
            self.assertTrue(verify)
            return "RETURN", dict(session=str(index))

        with patch.object(q.roles, "advice", side_effect=answer):
            rejected, proof = q.roles.design(None, {}, verify=True)
        self.assertEqual(rejected, ["RETURN", "RETURN"])
        self.assertEqual(len(proof), 12)
        with (
            patch.object(
                q.roles, "advice", side_effect=[("PASS", dict(session=str(i))) for i in range(6)]
            ),
            self.assertRaises(ValueError),
        ):
            q.roles.design(None, {}, verify=True)

    def refine(self, responses):
        run = SimpleNamespace(native=self.folder, ws=self.ws, host=self.host, save=None)
        case = dict(originalRequest=dict(messageId="owner", text="Goal"), earlier=[])
        previous = {
            "review": "RETURN",
            "delivery-planning": "plan",
            "infrastructure-design": "local",
        }
        replies = [(body, dict(session=str(i))) for i, body in enumerate(responses)]
        with patch.object(q.roles, "advice", side_effect=replies) as calls:
            result = q.roles.revise(run, case, previous, {"design": dict(session="existing")})
            return result, calls

    def test_refine_returns_to_both_authors_and_reviews_the_revision(self):
        (design, proof), calls = self.refine(
            [
                "REVISED\nfirst",
                "REVISED\nfirst design",
                "RETURN\nmissing check",
                "REVISED\nsecond",
                "REVISED\nsecond design",
                "PASS\ncovered",
            ]
        )
        self.assertEqual(len(proof), 7)
        self.assertEqual(design["revised-requirements"], "REVISED\nsecond")
        self.assertEqual(design["functional-design"], "REVISED\nsecond design")
        self.assertEqual(calls.call_args_list[-1].args[2][0], "architecture-reviewer")
        self.assertEqual(
            calls.call_args_list[-1].args[4]["2-product"], design["revised-requirements"]
        )
        self.assertEqual(design["review"], "PASS\ncovered")

    def test_refinement_stops_on_conflict(self):
        with self.assertRaises(ValueError):
            self.refine(["ESCALATE\nowner scope"])

    def test_refinement_stops_on_exhaustion(self):
        with self.assertRaises(ValueError):
            self.refine(["REVISED\nitem", "REVISED\nunit", "RETURN"] * 2)

    def test_actor_reuse_and_conflict_stop(self):
        with self.assertRaises(ValueError):
            self.decide([("TECHNICAL", dict(session="one"))] * 2)
        with self.assertRaises(ValueError):
            self.decide([("ESCALATE\nExisting contract", dict(session="two"))])
        self.assertFalse((self.folder / "clarification/decision.json").exists())
        self.assertTrue((self.folder / "clarification/conflict.json").exists())

    def test_unrelated_recovery_is_never_consumed(self):
        action = dict(
            kind="deliberate_wait_without_target",
            cause="deliberate_wait_without_target",
            status="active",
            sourceIssueId=self.task["id"],
            ownerAgentId="lead",
            returnOwnerAgentId="lead",
            evidence=dict(latestRunStatus="succeeded"),
        )
        task = dict(self.task, status="in_progress")
        cfg = dict(lead="lead")
        recovery.eligibility(task, cfg, action)
        for key in (
            "ownerAgentId",
            "sourceIssueId",
            "kind",
            "cause",
            "returnOwnerAgentId",
            "recoveryIssueId",
        ):
            with self.assertRaises(ValueError):
                recovery.eligibility(task, cfg, dict(action, **{key: "other"}))
        with self.assertRaises(ValueError):
            recovery.eligibility(dict(task, executionRunId="live"), cfg, action)

    def test_lost_chat_receipt_and_busy_chat(self):
        write(self.folder / "request.json", dict(brief=dict(replyLanguage="Russian")))
        chat = dict(
            companyId="c",
            conversationAgentId="agent",
            assigneeAgentId="agent",
            conversationUserId="owner",
            conversationState="waiting",
            executionRunId="busy",
        )
        cfg = dict(owner="owner", agent="agent", lead="lead", chat="chat", company="c", project="p")
        comments = []

        def api(path, method="GET", body=None):
            if path.endswith("/comments"):
                if method == "POST":
                    comments.append(dict(body, id="one", authorUserId="owner", issueId="chat"))
                    return comments[-1]
                return comments
            return chat

        board = SimpleNamespace(user="owner", call=api)

        def send():
            return recovery.notice(self.host, board, cfg, self.task, self.folder, "test", "Paused")

        self.assertFalse(send())
        chat["executionRunId"] = None
        self.assertTrue(send())
        self.assertIn("in Russian in this chat", comments[0]["body"])
        next(self.folder.glob("chat-*.json")).unlink()
        comments[0]["body"] = comments[0]["body"].replace("in Russian", "in English")
        self.assertTrue(send())
        self.assertTrue(send())
        self.assertEqual(len(comments), 1)
        chat["conversationUserId"] = "other"
        with self.assertRaises(ValueError):
            send()

    def test_no_second_driver(self):
        recovery_dir = self.folder / "native-intake/recovery"
        recovery_dir.mkdir(parents=True)
        write(recovery_dir / "process.json", dict(pid=12))
        write(recovery_dir / "verified.json", dict(parent=self.folder.name))
        with patch.object(recovery.subprocess, "Popen") as start:
            self.assertEqual(
                recovery.recover(self.host, Mock(), {}, self.task, self.folder, True),
                "Already handed off",
            )
            start.assert_not_called()

    def repair_fixture(self):
        uid = self.folder.name
        source, run, action = map(str, (uuid4(), uuid4(), uuid4()))
        cfg = dict(company="c", project="p", lead="lead", owner="owner")
        task = dict(
            self.task,
            status="in_review",
            executionRunId=run,
            executionState=dict(monitor=dict(status="scheduled")),
        )
        kind = "issue_disposition_repair"
        linkage = dict(issueId=uid, companyId="c", agentId="lead")
        retry = dict(
            **linkage,
            id=run,
            status="scheduled_retry",
            runtimeMode="legacy",
            invocationSource="automation",
            triggerDetail="system",
            scheduledRetryReason=kind,
            createdAt="2026-01-01",
            contextSnapshot=dict(
                recoveryActionId=action,
                issueId=uid,
                retryOfRunId=source,
                dispositionRepairSourceRunId=source,
                retryReason=kind,
            ),
        )
        prior = dict(
            **linkage,
            id=source,
            status="succeeded",
            contextSnapshot=dict(recoveryActionId=action, wakeReason=kind),
        )
        event = dict(
            action="issue.recovery_action_resolved",
            companyId="c",
            entityId=uid,
            entityType="issue",
            createdAt="2026-01-02",
            details=dict(
                outcome="cancelled",
                recoveryActionId=action,
                resolutionNote="The issue now has a scheduled monitor.",
            ),
        )
        board = Mock(user="owner")
        reads = {run: retry, source: prior, "activity": [event], uid: task, "interactions": []}

        def call(path, method="GET", body=None):
            if method == "POST":
                self.assertEqual(path, "/api/heartbeat-runs/" + run + "/cancel")
                self.assertEqual(retry["status"], "scheduled_retry")
                if retry["runtimeMode"] == "legacy":
                    self.assertEqual(body, {})
                else:
                    self.assertTrue(body["cancellationRequestId"])
                retry["status"] = "cancelled"
                return retry
            return reads[Path(path).name]

        board.call.side_effect = call
        return board, cfg, task, retry, prior, event

    def test_only_superseded_monitor_repair_matches(self):
        board, cfg, task, retry, prior, event = self.repair_fixture()

        def match():
            return recovery.obsolete(board, cfg, task)

        self.assertEqual(match()["run"], retry["id"])
        for obj, field, value in (
            (task, "checkoutRunId", "busy"),
            (task, "activeRecoveryAction", {"status": "active"}),
            (task, "status", "blocked"),
            (retry, "agentId", "other"),
            (retry, "status", "running"),
            (retry, "startedAt", "started"),
            (retry, "scheduledRetryReason", "rate_limit"),
            (prior, "issueId", "other"),
            (prior, "status", "failed"),
            (event, "entityId", "other"),
            (event["details"], "outcome", "approved"),
            (event["details"], "recoveryActionId", "other"),
            (event, "createdAt", "2025-01-01"),
            (event["details"], "resolutionNote", "other"),
        ):
            with self.subTest(field=field), patch.dict(obj, {field: value}):
                self.assertIsNone(match())

    def test_retire_once_and_never_while_active(self):
        board, cfg, task, retry, prior, event = self.repair_fixture()
        path = self.folder / "native-intake/recovery"
        path.mkdir(parents=True)
        write(path / "verified.json", dict(parent=self.folder.name))
        self.host.vd = Mock()
        self.host.audit = Mock()

        def check_idle():
            return recovery.idle(self.host, board, cfg, task, self.folder)

        with patch.object(recovery.workflow, "monitored_parent"):
            with patch.dict(retry, status="running"):
                self.assertIsNone(check_idle())
                self.host.vd.journal.assert_not_called()
            self.assertIsNone(check_idle())
            self.assertEqual(retry["status"], "cancelled")
            self.assertIsNone(check_idle())
            self.host.vd.journal.assert_called_once()
            task["executionRunId"] = None
            self.assertEqual(check_idle(), task)

    def test_native_stop_uses_correlated_id(self):
        board, cfg, task, retry, prior, event = self.repair_fixture()
        retry["runtimeMode"] = "native"
        path = self.folder / "native-intake/recovery"
        path.mkdir(parents=True)
        write(path / "verified.json", dict(parent=self.folder.name))
        self.host.vd = Mock()
        self.host.audit = Mock()
        with patch.object(recovery.workflow, "monitored_parent"):
            self.assertIsNone(recovery.idle(self.host, board, cfg, task, self.folder))
            self.assertEqual(retry["status"], "cancelled")

    def test_wait_for_our_watchdog_without_restoring_or_replaying(self):
        board, cfg, task, run, *_ = self.repair_fixture()
        rid = run["id"]
        task.update(
            executionRunId=None,
            activeRecoveryAction=dict(
                kind="active_run_watchdog",
                cause="legacy_execution_requires_reconciliation",
                sourceIssueId=self.folder.name,
                evidence=dict(runId=rid),
            ),
        )
        path = self.folder / ("retire-legacy-" + rid + "-result.json")
        write(path, dict(parent=self.folder.name, run=rid, status="cancelled"))
        for status in ("in_review", "blocked"):
            task["status"] = status
            self.assertIsNone(recovery.idle(self.host, board, cfg, task, self.folder))
        board.call.assert_not_called()
        task["status"] = "in_review"
        task["activeRecoveryAction"]["evidence"]["runId"] = str(uuid4())
        with self.assertRaises(ValueError):
            recovery.idle(self.host, board, cfg, task, self.folder)

    def test_only_restore_the_exact_prior_monitor_without_replay(self):
        board, cfg, task, run, prior, event = self.repair_fixture()
        rid = run["id"]
        uid = self.folder.name
        aid = str(uuid4())
        run.update(
            status="cancelled",
            finishedAt="2026-01-03",
            nextEventSeq=3,
            resultJson=dict(cancelledByUserId="owner"),
        )
        scheduled = dict(externalRef=uid, nextCheckAt="2026-01-04")
        write(self.folder / "monitor.json", scheduled)
        task.update(
            status="blocked",
            statusVersion=4,
            executionRunId=None,
            executionPolicy=dict(monitor=scheduled),
            executionState=dict(
                status="idle",
                monitor=dict(status="scheduled", nextCheckAt=scheduled["nextCheckAt"]),
            ),
        )
        proof = dict(run=rid, parent=uid)
        ticket = "retire-legacy-" + rid
        write(self.folder / (ticket + "-proof.json"), proof)
        write(self.folder / (ticket + "-result.json"), dict(proof, status="cancelled"))
        events = [
            dict(seq=1, eventType="lifecycle", message="run cancelled"),
            dict(seq=2, eventType="lifecycle"),
        ]
        action = dict(
            id=aid,
            kind="active_run_watchdog",
            status="resolved",
            cause="legacy_execution_requires_reconciliation",
            sourceIssueId=uid,
            returnOwnerAgentId="lead",
            outcome="blocked",
            evidence=dict(
                runId=rid,
                originalFailureCode="cancelled",
                legacyCancellationBlock=dict(
                    runId=rid, statusVersion=4, previousStatus="in_review"
                ),
                automaticRecovery=dict(
                    runId=rid, policy="preserve_without_replay_v1", replay="blocked"
                ),
            ),
        )
        event.update(
            actorType="system",
            action="issue.execution_recovery_settled",
            runId=rid,
            details=dict(recoveryActionId=aid),
        )
        reads = {
            uid: task,
            rid: run,
            "events": events,
            "interactions": [],
            "recovery-actions": dict(actions=[action]),
            "activity": [event],
        }
        changes = []

        def call(path, method="GET", body=None):
            if method != "GET":
                self.assertEqual((method, path), ("PATCH", "/api/issues/" + uid))
                self.assertEqual(
                    body, dict(status="in_review", executionPolicy=dict(monitor=scheduled))
                )
                changes.append(body)
                task.update(body)
            return reads[Path(path).name]

        board.call.side_effect = call
        self.host.vd = Mock()
        self.host.audit = Mock()
        for row, field, value in (
            (task, "blockedBy", ["other"]),
            (task, "statusVersion", 5),
            (run, "startedAt", "started"),
            (run, "processPid", 77),
            (run, "usageJson", {"provider": True}),
            (event, "runId", "other"),
            (action, "returnOwnerAgentId", "other"),
            (events[1], "eventType", "tool"),
            (reads, "interactions", [dict(status="pending")]),
        ):
            with self.subTest(field=field), patch.dict(row, {field: value}):
                with self.assertRaises(ValueError):
                    recovery.idle(self.host, board, cfg, task, self.folder)
                self.assertEqual(changes, [])
        with patch.object(recovery.workflow, "monitored_parent"):
            self.assertIsNone(recovery.idle(self.host, board, cfg, task, self.folder))
            self.assertEqual(recovery.idle(self.host, board, cfg, task, self.folder), task)
            self.assertEqual(len(changes), 1)
