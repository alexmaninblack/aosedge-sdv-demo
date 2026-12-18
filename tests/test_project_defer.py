# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Offline recovery, authorization and delivery checks for the Deferred route."""

import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import project_defer as defer
import vision_workflow as delivery
import vision_delivery as vd

sys.path.pop(0)


def write(path, obj):
    path.write_text(json.dumps(obj))


class Deferred(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.host = SimpleNamespace(write=write, vd=vd, ROOT=self.root, HERE=self.root)
        self.task = dict(
            id=str(uuid4()),
            identifier="SDV-700",
            companyId="company",
            originIssueId="chat",
            projectId="p",
            title="Change",
            description=delivery.change.MARKER + " · change",
            assigneeAgentId="lead",
            status="in_review",
            labelIds=["old"],
            createdByAgentId="agent",
        )
        self.cfg = dict(
            agent="agent", lead="lead", chat="chat", company="company", project="p", owner="user"
        )
        self.folder = self.root / "evidence/coordinator/changes" / self.task["id"]
        self.exception = defer.exception.folder_for(self.folder)
        self.home = self.exception / "defer"
        self.home.mkdir(parents=True)
        self.owner = dict(
            interaction=str(uuid4()),
            kind="question",
            stage="build-and-test",
            label="Defer the recovery notice (recommended)",
        )
        self.board = Mock(user="user")

    def test_only_exact_option(self):
        saved = dict(
            interaction=self.owner["interaction"],
            action="question",
            stage=defer.wf.BUILD,
            question="q",
            card={},
        )
        write(self.exception / "checkpoint.json", saved)
        write(self.exception / "owner.json", self.owner)
        with (
            patch.object(defer.wf, "resolve", return_value=self.owner),
            patch.object(defer.exception, "validate"),
        ):
            for options in (["criteria"], ["design"], [], ["defer", "design"]):
                self.board.call.return_value = [
                    dict(
                        id=saved["interaction"],
                        status="answered",
                        kind="ask_user_questions",
                        result=dict(
                            answers=[dict(questionId="reply-q", optionIds=options, text="defer")]
                        ),
                    )
                ]
                with self.assertRaisesRegex(ValueError, "explicit Defer"):
                    defer.accepted(self.board, self.cfg, self.task, self.folder)

    def test_other_options_have_no_route(self):
        self.home.rmdir()
        for option in defer.exception.OPTIONS[1:]:
            write(self.exception / "owner.json", dict(label=option[1]))
            self.assertFalse(defer.applies(self.folder))

    def test_lost_pause_receipt(self):
        turn = dict(Event="HUMAN_TURN")
        paused = dict(Event="WORKFLOW_PARKED")
        with (
            patch.object(defer, "native", return_value=[turn, paused]),
            patch.object(defer, "command") as command,
        ):
            for _ in range(2):
                self.assertEqual(defer.park(self.host, None, self.home, {}, self.owner), paused)
            command.assert_not_called()

    def test_interruption_after_relay(self):
        turn = dict(Event="HUMAN_TURN")
        paused = dict(Event="WORKFLOW_PARKED")
        with (
            patch.object(defer, "native", side_effect=[[turn], [turn], [turn, paused]]),
            patch.object(defer, "command") as command,
        ):
            defer.park(self.host, None, self.home, {}, self.owner)
            command.assert_called_once_with(self.host, None, self.owner, self.home, relay=False)

    def test_unconfirmed_relay_stops(self):
        vd.journal(self.home, "relay", "started")
        with (
            patch.object(defer, "native", return_value=[]),
            patch.object(defer, "command") as command,
        ):
            with self.assertRaises(vd.Hold):
                defer.park(self.host, None, self.home, {}, self.owner)
            command.assert_not_called()

    def test_wrong_native_answer(self):
        scope = self.root / "aidlc/spaces/default/intents/a"
        (scope / ".aidlc-engine").mkdir(parents=True)
        messages = self.root / "aidlc/.aidlc-sessions/messages"
        messages.mkdir(parents=True)
        write(messages / "00000000.json", dict(session=self.owner["interaction"], text="Other"))
        (scope / "aidlc-state.md").write_text(
            "- **Current Stage**: build-and-test\n- **Status**: Running\n"
        )
        (scope / ".aidlc-engine/active-directive.json").write_bytes(b"{}")
        event = {
            "Message Id": "00000000",
            "Session": self.owner["interaction"],
            "Event": "HUMAN_TURN",
        }
        pin = dict(directive=defer.digest(b"{}"), count=0, events=defer.wf.fingerprint([]))
        with (
            patch.object(defer.stages, "events", return_value=[event]),
            self.assertRaises(ValueError),
        ):
            defer.native(scope, pin, self.owner)

    def test_recover_backlog_before_receipt(self):
        events = []
        labels = []

        def api(path, method="GET", body=None):
            if path.endswith("/labels"):
                if method == "POST":
                    labels.append(dict(body, id="label", companyId="company"))
                return labels
            if method == "PATCH":
                events.append(body)
                self.task.update(body)
                raise OSError("lost response")
            return self.task.copy()

        self.board.call.side_effect = api
        args = (self.host, self.board, self.cfg, self.task, self.home, dict(labels=["old"]))
        with self.assertRaises(OSError):
            defer.backlog(*args)
        defer.backlog(*args)
        self.assertEqual(events, [dict(labelIds=["label", "old"], status="backlog")])
        self.assertEqual(len(labels), 1)
        self.assertEqual(self.task["assigneeAgentId"], "lead")

    def test_backlog_never_enters_new_change_flow(self):
        write(self.root / "execution.json", self.cfg)
        write(self.root / "decision-route.json", {})
        write(self.folder / "checkpoint.json", dict(action="sign"))
        write(self.folder / "intent.json", {})
        write(self.folder / "progress.json", dict(state="deferred"))
        self.board.call.return_value = [dict(self.task, status="backlog")]
        with patch.object(delivery, "advance") as start, patch.object(defer, "advance") as resume:
            self.assertEqual(delivery.tick(self.host, self.board), 0)
            start.assert_not_called()
            resume.assert_not_called()

    def test_chat_reconciles_exact_coordinator_run(self):
        notices = {}
        answers = []

        def api(path, method="GET", body=None):
            if path == "/api/issues/chat":
                return dict(
                    conversationAgentId="agent",
                    companyId="company",
                    conversationUserId="user",
                    conversationState="waiting",
                )
            if method == "POST":
                return notices.setdefault(
                    body["clientRequestId"],
                    dict(body, id="notice", issueId="chat", authorUserId="user", createdAt="1"),
                )
            return list(notices.values()) + answers

        self.board.call.side_effect = api
        args = (
            self.host,
            self.board,
            self.cfg,
            self.task,
            self.owner,
            self.home,
            "decision",
            "report",
        )
        self.assertIsNone(defer.notify(*args))
        (self.home / "notice.json").unlink()
        self.assertIsNone(defer.notify(*args))
        self.assertEqual(len(notices), 1)
        answers.append(
            dict(
                issueId="chat",
                createdAt="2",
                authorAgentId="agent",
                createdByRunId="run",
                id="reply",
                body="SDV-700 Deferred, NFR2 open. Paused at Build and Test. [Decision](decision) [Evidence](report)",
            )
        )
        context = dict(issueId="chat", commentId="another")
        run = dict(
            id="run",
            agentId="agent",
            companyId="company",
            status="succeeded",
            contextSnapshot=context,
        )
        with patch.object(defer.dispatch, "heartbeat", return_value=run):
            self.assertIsNone(defer.notify(*args))
            context["commentId"] = "notice"
            run["status"] = "running"
            self.assertIsNone(defer.notify(*args))
            run["status"] = "succeeded"
            self.assertEqual(defer.notify(*args)["comment"], "reply")
            self.assertEqual(len(notices), 1)
