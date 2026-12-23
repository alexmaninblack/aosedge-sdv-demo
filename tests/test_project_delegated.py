# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Request isolation and guarded release of a parked workflow."""

import json
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import project_defer as defer
import project_profile as profiles
import project_delegated as fix
import vision_workflow as delivery
import vision_execution as ec
import vision_recheck

sys.path.pop(0)


class Admission(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.scope = self.root / "aidlc/spaces/default/intents/active"
        self.scope.mkdir(parents=True)
        (self.scope.parent / "active-intent").write_text("active")
        (self.scope / "aidlc-state.md").write_text(
            "- **Status**: Running\n- **Parked At Stage**: build-and-test\n"
        )
        self.host = Mock(ROOT=self.root)
        self.cfg = {
            "agent": "coordinator",
            "chat": "chat",
            "owner": "owner",
            "project": "p",
        }

    def test_park_alone_never_releases(self):
        self.assertFalse(defer.released(self.host, Mock(), self.cfg, self.scope, []))

    def test_only_own_monitor_can_continue(self):
        self.assertTrue(callable(vision_recheck.schedule))
        task = dict(
            status="in_review",
            id="i",
            executionPolicy={"monitor": dict(externalRef="i", nextCheckAt="at")},
            executionState=dict(
                status="idle",
                completedStageIds=[],
                monitor=dict(status="scheduled", nextCheckAt="at"),
            ),
        )
        (self.root / "open.json").touch()
        (self.root / "monitor.json").write_text('{"externalRef":"i","nextCheckAt":"at"}')
        self.assertIsNone(
            delivery.monitored_parent(self.host, Mock(), task, self.root)["executionState"]
        )
        task["executionState"]["changesRequestedCount"] = 0
        delivery.monitored_parent(self.host, Mock(), task, self.root)
        for value in (1, -1, "0", False):
            task["executionState"]["changesRequestedCount"] = value
            with self.assertRaises(ValueError):
                delivery.monitored_parent(self.host, Mock(), task, self.root)
        task["executionState"]["changesRequestedCount"] = 0
        task["executionState"]["currentParticipant"] = "unrelated"
        with self.assertRaises(ValueError):
            delivery.monitored_parent(self.host, Mock(), task, self.root)
        task["executionState"]["currentParticipant"] = None
        task["executionPolicy"]["monitor"]["nextCheckAt"] = "elsewhere"
        with self.assertRaises(ValueError):
            delivery.monitored_parent(self.host, Mock(), task, self.root)

    def test_release_refusal_leaves_cursor_unchanged(self):
        with patch.object(delivery.relay, "native_command", return_value=(self.root, [], {})):
            release = Mock(return_value=False)
            status = delivery.start(
                self.host,
                dict(identifier="SDV-25"),
                self.root,
                {},
                None,
                None,
                None,
                None,
                None,
                release=release,
            )
            self.assertEqual(status, "waiting_for_workspace")
            self.assertEqual(delivery.current(self.root), self.scope)
            self.host.vd.journal.assert_not_called()
            release.assert_called_once_with(self.scope)

    def test_changed_request_or_base_denied(self):
        nonce = str(uuid4())
        msg = str(uuid4())
        board = Mock(user="owner")
        board.call.return_value = dict(clientRequestId=nonce, authorUserId="owner", body="original")
        root = fix.location(self.host, nonce)
        root.mkdir(parents=True)
        (root / "scope.json").write_text(
            f'{{"clientRequestId":"{nonce}","owner":"owner","chat":"chat","request":"original","project":"p","base":"old"}}'
        )
        for text in ("substitution", "original"):
            with self.assertRaises(ValueError):
                fix.bind(
                    self.host,
                    board,
                    self.cfg,
                    dict(id=self.root.name, originIssueId="chat"),
                    self.root,
                    dict(message=msg, text=text),
                    dict(main="other"),
                    [],
                )
            self.assertFalse((root / "bound.json").exists())

    def test_regular_request_stays_native(self):
        board = Mock()
        board.call.return_value = dict(clientRequestId=str(uuid4()))
        self.assertFalse(
            fix.bind(
                self.host,
                board,
                self.cfg,
                {},
                self.root,
                dict(message=str(uuid4())),
                {},
                [],
            )
        )

    def test_anchor_and_trace(self):
        proposal = dict(
            before="old()",
            after="new()",
            test="# SPDX-FileCopyrightText: 2026 maninblack\n# SPDX-License-Identifier: Apache-2.0\n",
            document="# Design\nVP-RQ-02",
        )
        scope = dict(anchor="old()", requirements=["VP-RQ-02"])
        self.assertEqual(fix.restricted(scope, "old()", proposal)[0], "new()\n")
        header = "<!--\nSPDX-FileCopyrightText: 2026 maninblack\nSPDX-License-Identifier: Apache-2.0\n-->\n\n"
        doc = header + proposal["document"]
        self.assertEqual(
            fix.restricted(scope, "old()", dict(proposal, document=doc))[2], doc + "\n"
        )
        for updated in (
            dict(document="<!-- unrelated -->\n" + doc),
            dict(document=header + "VP-RQ-02"),
            dict(document=doc + " https://example.com"),
            dict(before="other"),
            dict(test="pass"),
            dict(document="# Other"),
            dict(extra="x"),
        ):
            with self.assertRaises(ValueError):
                fix.restricted(scope, "old()", dict(proposal, **updated))
        with self.assertRaises(ValueError):
            fix.restricted(scope, "old()\nold()", proposal)

    def test_standalone_module_uses_the_whole_proposal_limit(self):
        scope = dict(operation="add-module", anchor="", requirements=["RQ"])
        header = (
            "# SPDX-FileCopyrightText: 2026 maninblack\n# SPDX-License-Identifier: Apache-2.0\n"
        )
        module = header + "# " + "x" * 2300
        item = dict(before="", after=module, test=header, document="# RQ")
        self.assertEqual(fix.restricted(scope, None, item)[0], module + "\n")
        with self.assertRaises(ValueError):
            fix.restricted(scope, None, dict(item, test=header + " " * 12000))
        with self.assertRaises(ValueError):
            fix.restricted(
                dict(scope, operation="replace", anchor="old"),
                "old",
                dict(item, before="old", after="x" * 2000),
            )

    def test_saved_preview_must_run_first(self):
        dispatch = dict(task="T", run="A")
        args = dict(addition="corrected")
        self.assertEqual(ec.recheck_args(self.root, dispatch, "saved", {}), dict(addition="saved"))
        (self.root / "preview-1.json").write_text(json.dumps(dict(dispatch, addition="saved")))
        result = self.root / "preview-1-result.json"
        for run, passed in (("other", False), ("A", True), ("A", False)):
            result.write_text(
                json.dumps(dict(dispatch=dict(dispatch, run=run), summary=dict(passed=passed)))
            )
            if run == "A" and not passed:
                self.assertEqual(ec.recheck_args(self.root, dispatch, "saved", args), args)
            else:
                with self.assertRaises(ValueError):
                    ec.recheck_args(self.root, dispatch, "saved", args)

    def test_dco_is_scoped(self):
        auth = dict(
            owner="owner",
            signer=fix.candidate.SIGNER,
            scope="other",
            rightToSubmit=True,
            authorizeSignoff=True,
        )
        with self.assertRaises(ValueError):
            fix.signed(self.host, Mock(), self.cfg, {}, self.root, {}, {}, auth, None)

    def test_owner_wait_requires_the_enrolled_monitor(self):
        wait = self.root / "unsigned"
        wait.mkdir()
        (self.root / "monitor.json").write_text('{"externalRef":"i","serviceName":"check"}')
        (wait / "paused-monitor.json").write_text('{"task":"i","interaction":"q"}')
        (wait / "decision.json").write_text('{"interaction":"q"}')
        monitor = dict(status="cleared", clearReason="manual", serviceName="check", externalRef="i")
        task = dict(id="i", executionState=dict(status="idle", monitor=monitor))
        self.assertIsNone(
            delivery.monitored_parent(self.host, Mock(), task, self.root)["executionState"]
        )
        monitor["clearReason"] = "timeout"
        with self.assertRaises(ValueError):
            delivery.monitored_parent(self.host, Mock(), task, self.root)

    def monitor_fixture(self):
        (self.root / "delegated.json").touch()
        (self.root / "to-in_review.json").touch()
        wait = self.root / "unsigned"
        wait.mkdir()
        self.host.write.side_effect = lambda path, value: path.write_text(json.dumps(value))
        task = dict(
            id=self.root.name,
            status="in_review",
            companyId="company",
            assigneeAgentId="lead",
        )
        self.host.write(
            self.root / "monitor.json",
            dict(
                externalRef=task["id"],
                scheduledBy="board",
                serviceName="Offline verification",
                kind="external_service",
                nextCheckAt="initial",
            ),
        )
        return task

    def test_wait_keeps_a_scheduled_path_without_repeating_the_request(self):
        task = self.monitor_fixture()
        board = Mock()
        fix.owner_monitor(self.host, board, task, self.root)
        fix.owner_monitor(self.host, board, task, self.root)
        board.call.assert_called_once()
        wait = board.call.call_args.args[2]["executionPolicy"]["monitor"]
        self.assertEqual(wait, vision_recheck.offline_monitor(self.root))
        self.assertEqual(wait["externalRef"], task["id"])
        task.update(
            executionPolicy=dict(monitor=wait),
            executionState=dict(status="idle", monitor=dict(wait, status="scheduled")),
        )
        delivery.monitored_parent(self.host, board, task, self.root)
        board.call.return_value = task
        fix.resume_monitor(self.host, board, task, self.root)
        restored = board.call.call_args.args[2]
        self.assertEqual(set(restored), {"executionPolicy"})
        self.assertLess(restored["executionPolicy"]["monitor"]["nextCheckAt"], wait["nextCheckAt"])
        self.assertEqual(
            restored["executionPolicy"]["monitor"],
            vision_recheck.offline_monitor(self.root),
        )

    def test_changed_parent_prevents_timer_restart(self):
        task = self.monitor_fixture()
        board = Mock()
        board.call.return_value = dict(task, assigneeAgentId="different")
        with self.assertRaises(ValueError):
            fix.resume_monitor(self.host, board, task, self.root)
        board.call.assert_called_once_with("/api/issues/" + task["id"])
        self.assertFalse((self.root / "monitor-after-dco.json").exists())

    def test_lost_path_recovery_binds_the_decision_and_the_corrective_run(self):
        task = self.monitor_fixture()
        cfg = dict(self.cfg, lead="lead", company="company")
        wait = self.root / "unsigned"
        (wait / "precommit-review").mkdir()
        (wait / "precommit-review/document.json").touch()
        (wait / "paused-monitor.json").touch()
        (self.root / "engineer.json").touch()
        (self.root / "signed").mkdir()
        (self.root / "signed/patch.json").touch()
        run = str(uuid4())
        event = str(uuid4())
        self.host.write(
            wait / "decision.json",
            dict(kind="workflow", action="sign", interaction=event),
        )
        evidence = dict(correctiveRunId=run, consumedPathRef=event, previousStatus="in_review")
        action = dict(
            id="r",
            kind="missing_disposition",
            status="active",
            cause="issue_review_path_lost",
            companyId=cfg["company"],
            sourceIssueId=task["id"],
            returnOwnerAgentId="lead",
            evidence=evidence,
        )
        task.update(status="blocked", activeRecoveryAction=action)
        heartbeat = dict(
            id=run,
            status="succeeded",
            companyId="company",
            issueId=task["id"],
            agentId="lead",
            contextSnapshot=dict(wakeReason=action["cause"], reviewPathConsumedRef=event),
        )
        board = Mock()
        board.call.return_value = task
        with (
            patch.object(fix.dispatch, "heartbeat", return_value=heartbeat),
            patch.object(
                fix.finish.workflow,
                "resolve",
                return_value=dict(kind="sign", interaction=event, answer="accepted"),
            ),
        ):
            proof = fix.review_interruption(board, cfg, task, self.root)
            for change in (
                dict(blockedBy=["other"]),
                dict(activeRecoveryAction=dict(action, cause="other")),
                dict(
                    activeRecoveryAction=dict(
                        action, evidence=dict(evidence, consumedPathRef="other")
                    )
                ),
            ):
                with self.assertRaises(ValueError):
                    fix.review_interruption(board, cfg, dict(task, **change), self.root)
            heartbeat["contextSnapshot"]["reviewPathConsumedRef"] = "other"
            with self.assertRaises(ValueError):
                fix.review_interruption(board, cfg, task, self.root)
        self.host.write(wait / "recovery.json", dict(proof, answer="rejected"))
        with self.assertRaises(ValueError):
            fix.resume_monitor(self.host, board, task, self.root)
        board.call.assert_not_called()
        self.host.write(wait / "recovery.json", proof)
        fix.resume_monitor(self.host, board, task, self.root)
        body = board.call.call_args.args[2]
        self.assertEqual(body["status"], "in_review")
        self.assertEqual(body["executionPolicy"]["monitor"]["externalRef"], task["id"])
        restored = dict(task, **body)
        restored.update(
            activeRecoveryAction=None,
            executionState=dict(
                status="idle",
                changesRequestedCount=0,
                completedStageIds=[],
                currentParticipant=None,
                reviewRequest=None,
                monitor=dict(body["executionPolicy"]["monitor"], status="scheduled"),
            ),
        )
        self.assertIsNone(
            delivery.monitored_parent(self.host, board, restored, self.root)["executionState"]
        )

    def test_specialist_roles(self):
        self.assertIn("signed", ec.review_job(dict(mode="signed-evidence"), "qa"))
        with self.assertRaises(ValueError):
            ec.review_job(dict(mode="signed-evidence"), "engineer")
        self.assertIn("saved", ec.review_job(dict(mode="implementation-recheck"), "engineer"))
        with self.assertRaises(ValueError):
            ec.review_job(dict(mode="implementation-recheck"), "reviewer")
        self.assertIn("Implement", ec.review_job(dict(mode="implementation"), "engineer"))
        with self.assertRaises(ValueError):
            ec.review_job(dict(mode="implementation"), "qa")
        with self.assertRaises(ValueError):
            ec.review_job(dict(mode="unsigned"), "engineer")

    def test_qa_reads_all_signed_patch_pages_in_its_own_run(self):
        pages = ["implementation", "test assertions", "design"]
        stamp = dict(role="qa", run=str(uuid4()), task=str(uuid4()))
        (self.root / "inspected.json").write_text(json.dumps(stamp))
        for i in [1, 3]:
            ec.review_page(self.root, stamp, pages, i)
        with self.assertRaises(FileNotFoundError):
            ec.verify_review_pages(self.root, stamp, pages)
        ec.review_page(self.root, stamp, pages, 2)
        ec.verify_review_pages(self.root, stamp, pages)
        with self.assertRaises(FileNotFoundError):
            ec.verify_review_pages(self.root, dict(stamp, run=str(uuid4())), pages)

    def test_no_signed_evidence_for_missing_trailer_or_unrelated_patch(self):
        seal = dict(tree="tree", base="base", patch="approved change")
        for responses in [
            ["no sign-off"],
            ["Signed-off-by: " + fix.candidate.SIGNER, "tree", "other"],
        ]:
            with (
                patch.object(fix.finish, "git", side_effect=responses),
                patch.object(fix.finish, "document") as report,
            ):
                with self.assertRaises(ValueError):
                    fix.finish.signed_evidence(self.host, Mock(), {}, self.root, "head", seal, {})
                report.assert_not_called()

    def test_review_packet_carries_exact_document_and_commit_bytes(self):
        import hashlib

        board = Mock()
        board.call.return_value = dict(id="d", latestRevisionId="r", body="Original report")
        raw = b"tree treeid\n\nExample\n\nSigned-off-by: Example\n"
        head = hashlib.sha1(
            b"commit " + str(len(raw)).encode() + b"\x00" + raw, usedforsecurity=False
        ).hexdigest()
        pin = dict(document="d", revision="r", digest=ec.digest(b"Original report"))
        proof = dict(commit=head, tree="treeid", trailer="Signed-off-by: Example", reportPin=pin)
        with patch.object(fix.finish, "cmd", return_value=raw) as cmd:
            data = fix.finish.source_objects(board, dict(id="p"), self.root, proof)
            self.assertEqual(data["gitCommitBody"].encode(), raw)
            self.assertEqual(data["reportBody"], "Original report")
            cmd.return_value = raw.rstrip()
            with self.assertRaises(ValueError):
                fix.finish.source_objects(board, dict(id="p"), self.root, proof)
            cmd.return_value = raw
            board.call.return_value["latestRevisionId"] = "other"
            with self.assertRaises(ValueError):
                fix.finish.source_objects(board, dict(id="p"), self.root, proof)
        with self.assertRaises(ValueError):
            ec.review_job(dict(mode="signed-review-recheck"), "qa")

    def test_completion_receipt_requires_exact_links_in_the_registered_chat(self):
        task = dict(identifier="TEST-1", id=str(uuid4()))
        receipt = dict(head="rev", links=dict(pr="pr", log="log", report="report"), comment="done")
        self.assertFalse(
            fix.complete_reply("TEST-1 [PR](pr) [log](log) [other](report-v2)", receipt, "TEST-1")
        )
        with self.assertRaises(ValueError):
            fix.change.completion_result(
                lambda path: dict(
                    description=fix.change.MARKER + " · X",
                    id=task["id"],
                    status="done",
                    companyId="co",
                    originIssueId="other",
                ),
                dict(self.cfg, company="co"),
                task["id"],
            )
        signed = self.root / "signed"
        signed.mkdir()
        (signed / "verified.json").write_text('{"head":"rev"}')
        (signed / "published.json").write_text('{"url":"pr"}')
        for key in ("report", "log"):
            folder = signed / ("verification-" + key)
            folder.mkdir()
            (folder / "document.json").write_text('{"revision":"r"}')
        self.host.write.side_effect = lambda path, value: path.write_text(json.dumps(value))
        notes = []

        def board_call(path, method="GET", body=None):
            if method == "POST":
                notes.append(
                    dict(
                        body,
                        id="note",
                        issueId="chat",
                        authorUserId="owner",
                        createdAt="1",
                    )
                )
                return notes[-1]
            if path.endswith("/comments"):
                return list(notes)
            return dict(
                conversationAgentId="coordinator",
                assigneeAgentId="coordinator",
                companyId="co",
                conversationUserId="owner",
                conversationState="waiting",
            )

        board = Mock(user="owner", call=board_call)
        cfg = dict(self.cfg, company="co")
        proof = dict(
            revision="rev",
            reportRevision="r",
            logRevision="r",
            url="url",
            count=2,
            links=receipt["links"],
        )

        def once():
            return fix.follow_up(self.host, board, cfg, task, self.root, receipt, dict(id="prior"))

        with patch.object(fix.change, "completion_result", return_value=proof):
            self.assertEqual(once(), "await_coordinator")
            self.assertEqual(once(), "await_coordinator")
            self.assertEqual(len(notes), 1)
            notes.insert(
                0,
                dict(
                    id="reply",
                    authorAgentId="coordinator",
                    createdByRunId="run",
                    createdAt="2",
                    issueId="chat",
                    body="TEST-1 [PR](pr) [report](report) [log](log)",
                ),
            )
            run = dict(
                id="run",
                agentId="coordinator",
                companyId="co",
                status="succeeded",
                contextSnapshot=dict(issueId="chat", commentId="other"),
            )
            with patch.object(fix.dispatch, "heartbeat", return_value=run):
                self.assertEqual(once(), "await_coordinator")
                run["contextSnapshot"]["commentId"] = "note"
                self.assertEqual(once(), "returned")
                self.assertEqual(fix.read(self.root / "returned.json")["comment"], "reply")

    def test_isolated_publication_requires_a_second_qa_on_the_commit(self):
        """Exercise orchestration with fictional objects. No Git or Board access."""
        home = self.root / "signed"
        home.mkdir()
        (self.root / "pins.json").write_text("{}")
        (self.root / "engineer-result.json").write_text('{"summary":{"passed":true}}')
        (home / "fast.json").write_text(
            json.dumps(
                dict(
                    base=dict(revision="base", tests=1),
                    candidate=dict(revision="candidate", tests=2),
                )
            )
        )
        task = dict(id="task", identifier="TEST-1")
        scope = dict(
            subject="test: example",
            rationale=["Fixture."],
            limit="draft",
            draftAuthorized=True,
            summary="Fixture.",
        )
        seal = dict(base="base", tree="fixture")

        def run(tree="fixture"):
            auth = dict(
                owner="owner",
                signer=fix.candidate.SIGNER,
                scope=fix.change.fingerprint(scope),
                tree=tree,
                rightToSubmit=True,
                authorizeSignoff=True,
            )
            return fix.signed(
                self.host, Mock(), self.cfg, task, self.root, scope, seal, auth, Mock()
            )

        with (
            patch.object(fix.finish, "save", side_effect=lambda h, p, d: d),
            patch.object(fix.candidate, "commit", return_value="candidate") as commit,
            patch.object(fix.finish, "reviewed") as review,
            patch.object(fix.finish, "publication", return_value={"url": "fixture"}) as publish,
        ):
            with self.assertRaises(ValueError):
                run("unrelated")
            commit.assert_not_called()
            review.return_value = None
            self.assertEqual(run(), "signed_verification")
            publish.assert_not_called()
            review.return_value = dict(
                head="candidate",
                tests=dict(qa=dict(revision="fixture")),
                links=dict(report="report", log="log"),
            )
            with self.assertRaises(ValueError):
                run()
            publish.assert_not_called()
            review.return_value["tests"]["qa"]["revision"] = "candidate"
            self.assertEqual(run(), "await_coordinator")
            publish.assert_called_once()
            self.assertEqual(publish.call_args.args[4]["head"], "candidate")
            self.host.transition.assert_called_once()

    def auto_setup(self):
        issue = str(uuid4())
        msg = str(uuid4())
        self.folder = self.root / issue
        self.folder.mkdir()
        self.cfg.update(lead="lead", engineer="dev", qa="qa", reviewer="reviewer")
        self.host.HERE = self.root
        self.host.write = lambda path, item: path.write_text(json.dumps(item))
        self.host.write(self.root / "decision-route.json", dict(scope=str(self.scope)))
        self.host.write(self.folder / "lead.json", dict(role="lead", agent="lead", decision="pass"))
        (self.scope / "aidlc-state.md").write_text("- **Status**: Completed\n")
        task = dict(
            id=issue,
            originRunId="run",
            originIssueId="chat",
            createdByAgentId="coordinator",
        )
        request = dict(
            text="Fix malformed input offline. Open a draft PR after DCO.",
            message=msg,
            run="run",
            brief=dict(
                target="core:2",
                base="a" * 40,
                replyLanguage="Russian",
                title="Handle invalid input",
                acceptance="Reset on invalid input.",
                constraints="Preserve recovery.",
                outcome="Reset stale state.",
            ),
            related=dict(
                component="Assessment",
                requirements=["RQ"],
                useCases=["UC"],
                testCases=["TC"],
            ),
        )
        board = Mock(user="owner")
        board.call.return_value = dict(
            id=msg, authorUserId="owner", issueId="chat", body=request["text"]
        )
        self.cfg.update(company="co", workspace="workspace", runner="runner")
        profile = profiles.load("vision-pilot")
        self.enterContext(
            patch.object(profiles, "REGISTRATION", self.root.resolve() / "registration.json")
        )
        profiles.REGISTRATION.write_text(json.dumps(profiles.registration(profile, self.cfg)))
        self.name = "apps/assessment/vision_assessment/core.py"
        self.files = {self.name: "def handle(data):\n    validate(data)\n"}
        self.pins = dict(
            main="a" * 40,
            profile=profiles.identity(profile),
            existing=list(self.files),
            entry=self.name.replace("core", "__main__"),
            openWork=[],
            files={self.name: ec.digest(self.files[self.name].encode())},
        )
        self.args = (
            self.host,
            board,
            self.cfg,
            task,
            self.folder,
            request,
            self.pins,
            [],
        )
        self.grant = fix.location(self.host, msg)

    def test_auto_scope_registration_reconciles_without_dco(self):
        self.auto_setup()
        self.assertTrue(fix.bind(*self.args, files=self.files))
        original = (self.grant / "bound.json").read_bytes()
        (self.folder / "delegated.json").unlink()
        self.assertTrue(fix.bind(*self.args, files=self.files))
        self.assertEqual((self.folder / "delegated.json").read_bytes(), original)
        scope = json.loads(original)["scope"]
        self.assertEqual(scope["anchor"], "    validate(data)")
        self.assertEqual(scope["subject"], "assessment: handle invalid input")
        self.assertEqual(
            scope["files"],
            [
                self.name,
                "tests/test_handle_invalid_input.py",
                "docs/handle-invalid-input.md",
            ],
        )
        self.assertEqual(scope["limit"], "draft")
        self.assertFalse((self.grant / "dco.json").exists())
        self.args[5]["brief"]["title"] = "Another change"
        with self.assertRaises(ValueError):
            fix.bind(*self.args, files=self.files)
        self.assertEqual((self.grant / "bound.json").read_bytes(), original)

    def test_auto_scope_denies_overlap_stale_git_and_nonpass(self):
        self.auto_setup()
        for update in [
            dict(main="b" * 40),
            dict(openWork=[dict(number=9, files=[self.name])]),
            dict(files={self.name: "altered"}),
        ]:
            with patch.dict(self.pins, update), self.assertRaises(ValueError):
                fix.bind(*self.args, files=self.files)
        self.host.write(
            self.folder / "lead.json",
            dict(role="lead", agent="lead", decision="revise"),
        )
        with self.assertRaises(ValueError):
            fix.bind(*self.args, files=self.files)
        self.assertFalse(self.grant.exists())

    def test_chat_language_is_not_a_design_language(self):
        proposal = dict(
            before="old()",
            after="new()",
            test="# SPDX-FileCopyrightText: 2026 maninblack\n# SPDX-License-Identifier: Apache-2.0\n",
            document="# RQ\n\nТест восстановления.",
        )
        with self.assertRaisesRegex(ValueError, "English"):
            fix.restricted(dict(anchor="old()", requirements=["RQ"]), "old()", proposal)
