# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Delegated change lifecycle. All Board and commit operations are isolated."""

from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import project_delegated as fix
import project_profile as profiles
import project_feedback as fb
import vision_dispatch as ds
import vision_execution as ec

sys.path.pop(0)


def write(path, value):
    path.write_text(json.dumps(value))


class Revision(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.host = Mock(ROOT=self.root, write=write)
        self.cfg = {"qa": "qa", "reviewer": "reviewer", "company": "co"}
        self.board = Mock(user="owner")
        self.task = dict(id=self.root.name, status="in_review")
        self.scope = dict(clientRequestId=str(uuid4()))
        self.slot = self.root / "slot"
        self.slot.mkdir()
        self.unsigned = self.root / "unsigned"
        self.unsigned.mkdir()
        write(self.root / "delegated.json", dict(scope=self.scope))
        write(self.root / "pins.json", dict(main="initial"))
        write(self.root / "lead.json", dict(decision="pass"))

    def decision(self, role):
        brief = dict(mode="unsigned", revision="original")
        key = ds.fingerprint(brief)
        uid = str(uuid4())
        child = dict(
            id=uid,
            identifier="T-1",
            parentId=self.task["id"],
            companyId="co",
            assigneeAgentId=role,
            status="blocked",
        )
        stamp = dict(task=uid, role=role, run=str(uuid4()), agent=role, key=key)
        d = dict(stamp, decision="revise", reason="Missing negative-control evidence.")
        write(self.slot / "decision.json", d)
        write(self.slot / "inspected.json", stamp)
        write(
            self.slot / "input.json",
            dict(
                kind="coverage-return",
                task=uid,
                parent=self.task["id"],
                role=role,
                key=key,
                briefing=brief,
            ),
        )
        self.run = dict(
            id=stamp["run"],
            status="succeeded",
            companyId="co",
            agentId=role,
            issueId=uid,
        )
        self.comments = [
            dict(
                id="note",
                authorAgentId=role,
                createdByRunId=stamp["run"],
                body=ec.decision_text(d),
            )
        ]
        self.board.call.side_effect = (
            lambda path: self.comments if path.endswith("/comments") else self.run
        )
        return lambda **kw: ds.decision(
            self.board, self.cfg, role, child, self.slot, key, self.unsigned, **kw
        )

    def test_return_is_explicit_and_never_treated_as_pass(self):
        for role in ("qa", "reviewer"):
            decide = self.decision(role)
            with self.assertRaises(ValueError):
                decide()
            self.assertEqual(decide(allow_revision=True)["decision"], "revise")
            self.run["status"] = "running"
            self.assertIsNone(decide(allow_revision=True))
            self.run["status"] = "succeeded"
            self.comments[0]["deletedAt"] = "later"
            with self.assertRaises(ValueError):
                decide(allow_revision=True)
            self.comments[0]["deletedAt"] = None
            self.run["agentId"] = "other"
            with self.assertRaises(ValueError):
                decide(allow_revision=True)

    def test_unmatched_execution_or_partial_qa_receipt_denied(self):
        decide = self.decision("qa")
        write(self.unsigned / "verify.json", {})
        with self.assertRaises(ValueError):
            decide(allow_revision=True)
        write(self.slot / "request.json", {})
        write(self.unsigned / "qa-result.json", dict(dispatch={}))
        with self.assertRaises(ValueError):
            decide(allow_revision=True)

    def test_deltas_preserve_original_tests_and_cannot_widen_scope(self):
        old = dict(
            before="a",
            after="b",
            test="def test_old(): pass\nif __name__ == '__main__': main()",
            document="doc",
        )
        item = dict(proposal=json.dumps(old))
        self.assertEqual(fb.amend(item, dict(document="new"))["after"], "b")
        new = fb.amend(item, dict(appendTests="def test_new(): pass"))
        self.assertLess(new["test"].index("test_old"), new["test"].index("test_new"))
        self.assertLess(new["test"].index("test_new"), new["test"].index("if __name__"))
        for bad in ({}, old, {"command": "run"}, {"test": "t", "appendTests": "t"}):
            with self.assertRaises(ValueError):
                fb.amend(item, bad)

    def make_return(self, work, num):
        (work / "signed").mkdir(exist_ok=True)
        seal = dict(tree=str(num), digest="digest")
        write(work / "signed/patch.json", seal)
        write(work / "engineer-result.json", dict(summary=dict(files=str(num))))
        verdict = dict(
            decision="revise",
            task=str(num),
            role="qa" if num == 1 else "reviewer",
            identifier="Q-" + str(num),
        )
        with (
            patch.object(fix.candidate, "seal_export", return_value=seal),
            patch.object(fb, "proposal", return_value="{}"),
            patch.object(fb, "review_window"),
        ):
            return fb.record(
                self.host,
                self.board,
                self.task,
                self.root,
                work,
                self.scope,
                seal,
                verdict,
                Mock(),
            )

    def test_two_returns_have_distinct_tasks_and_stop_before_signing(self):
        work = self.root
        titles = set()
        for i in (1, 2):
            self.assertEqual(self.make_return(work, i), "engineering_revision")
            work = fb.current(self.root)
            self.assertEqual(fb.current(self.root), work)
            self.assertEqual(len(fb.history(work)), i)
            for role in ("engineer", "qa", "reviewer"):
                titles.add(
                    ec.review_job(
                        dict(
                            mode="implementation" if role == "engineer" else "unsigned",
                            feedback=fb.history(work),
                        ),
                        role,
                    )
                )
        self.assertEqual(len(titles), 6)
        for previous in ("1", "2"):
            with self.assertRaises(ValueError):
                fb.distinct(work, dict(files=previous))
        fb.distinct(work, dict(files="3"))
        with self.assertRaisesRegex(ValueError, "exhausted"):
            self.make_return(work, 3)
        self.host.transition.assert_called_once()
        self.assertFalse((work / "revision").exists())
        self.assertFalse((self.root / "unsigned/decision.json").exists())

    def test_return_does_not_replace_an_authorized_tree(self):
        write(self.unsigned / "decision.json", {})
        with self.assertRaisesRegex(ValueError, "existing decision"):
            self.make_return(self.root, 1)

    def test_modified_pins_or_tree_break_the_chain(self):
        self.make_return(self.root, 1)
        write(self.root / "signed/patch.json", dict(tree="other", digest="digest"))
        with self.assertRaisesRegex(ValueError, "lineage"):
            fb.current(self.root)

    def test_page_receipts_bound_to_engineering_run(self):
        dispatch = dict(role="engineer", run=str(uuid4()))
        write(self.slot / "inspected.json", dispatch)
        pages = ["a", "b"]
        for page in [1, 2]:
            ec.review_page(self.slot, dispatch, pages, page)
        ec.verify_review_pages(self.slot, dispatch, pages)
        with self.assertRaises(FileNotFoundError):
            ec.verify_review_pages(self.slot, dict(dispatch, run="other"), pages)

    def test_timer_after_lost_response_must_match_the_whole_policy(self):
        monitor = dict(externalRef=self.root.name, nextCheckAt="new", timeoutAt="end")
        write(self.root / "monitor.json", dict(nextCheckAt="old"))
        write(
            self.root / "revision-window.json",
            dict(previous=dict(nextCheckAt="old"), scheduled=monitor),
        )
        write(self.root / "extend-revision-review.json", dict(state="started"))
        for deadline, expected in (
            ("unexpected", "old"),
            ("end", "new"),
            ("end", "new"),
        ):
            task = dict(
                self.task,
                executionPolicy=dict(monitor=dict(monitor, timeoutAt=deadline)),
            )
            fb.reconcile_window(self.host, task, self.root)
            self.assertEqual(ec.read(self.root / "monitor.json")["nextCheckAt"], expected)

    def test_only_final_tree_can_reach_publication_and_the_original_chat(self):
        self.make_return(self.root, 1)
        work = fb.current(self.root)
        home = work / "signed"
        home.mkdir()
        write(
            home / "fast.json",
            dict(
                base=dict(revision="base", tests=1),
                candidate=dict(revision="head", tests=2),
            ),
        )
        write(work / "engineer-result.json", dict(summary=dict(passed=True, files="new")))
        task = dict(self.task, identifier="T-1")
        scope = dict(
            subject="test: example",
            rationale=["Fixture."],
            limit="draft",
            draftAuthorized=True,
            summary="Test",
        )

        def submit(tree):
            return fix.signed(
                self.host,
                self.board,
                dict(self.cfg, owner="owner"),
                task,
                self.root,
                scope,
                dict(base="base", tree="new"),
                dict(
                    owner="owner",
                    tree=tree,
                    signer=fix.candidate.SIGNER,
                    scope=fix.change.fingerprint(scope),
                    rightToSubmit=True,
                    authorizeSignoff=True,
                ),
                Mock(),
            )

        with (
            patch.object(fix.candidate, "commit", return_value="head") as commit,
            patch.object(fix.finish, "reviewed") as review,
            patch.object(fix.finish, "publication", return_value=dict(url="pr")) as publish,
        ):
            with self.assertRaises(ValueError):
                submit("1")
            commit.assert_not_called()
            review.return_value = None
            self.assertEqual(submit("new"), "signed_verification")
            publish.assert_not_called()
            review.return_value = dict(
                head="head",
                tests=dict(qa=dict(revision="head")),
                links=dict(report="r", log="l"),
            )
            self.assertEqual(submit("new"), "await_coordinator")
            self.assertEqual(review.call_args.args[4], home)
            self.assertEqual(review.call_args.args[7]["resolvedFindings"][0]["identifier"], "Q-1")
            self.assertEqual(publish.call_args.args[2], home)
            self.assertEqual(ec.read(self.root / "completion.json")["head"], "head")
            self.assertFalse((work / "completion.json").exists())
            self.host.transition.assert_called_once()

    def test_draft_reply_loss_reconciles_exact_remote_head_once(self):
        """Use a simulated remote. Neither git nor gh can reach a real repository."""
        profile = profiles.load("vision-pilot")
        self.enterContext(
            patch.object(profiles, "REGISTRATION", self.root.resolve() / "registration.json")
        )
        profiles.REGISTRATION.write_text(
            json.dumps(profiles.registration(profile, {k: k for k in profiles.BINDINGS}))
        )
        task = dict(identifier="T-5")
        home = self.root / "signed"
        home.mkdir()
        verified = dict(head="commit", tests=dict(base=dict(tests=1), candidate=dict(tests=2)))
        pr = dict(
            number=15,
            url="https://github.com/" + profile["repository"] + "/pull/15",
            headRefOid="commit",
            baseRefName="main",
            isDraft=True,
            state="OPEN",
            headRepositoryOwner=dict(login=profile["repository"].split("/")[0]),
        )
        existing = []
        mutations = []

        def journal(path, key, step):
            marker = path / (key + ".json")
            self.assertFalse(marker.exists())
            write(marker, dict(step=step))

        self.host.vd.journal.side_effect = journal

        def git(repo, action, *args):
            if action == "rev-parse":
                return {"HEAD": "commit", "HEAD^": "base"}[args[0]]
            if action == "ls-remote":
                return "commit refs/heads/codex/t-5-vision-change" if mutations else ""
            if action == "show":
                return "test: fixture"
            self.assertIn("push", args)
            mutations.append("push")
            raise TimeoutError("push receipt lost")

        def cli(repo, tool, command, action, *args):
            self.assertEqual((tool, command), ("gh", "pr"))
            if action == "list":
                return json.dumps(existing)
            self.assertEqual(action, "create")
            self.assertIn("--draft", args)
            existing.append(pr)
            mutations.append("draft")
            raise TimeoutError("draft receipt lost")

        def resume():
            return fix.finish.publication(
                self.host,
                task,
                home,
                verified,
                dict(kind="publish", answer="accepted"),
                dict(main="base", profile=profiles.identity(profile)),
            )

        with (
            patch.object(fix.finish, "git", side_effect=git),
            patch.object(fix.finish, "cmd", side_effect=cli),
        ):
            for expected in ("push", "draft"):
                with self.assertRaisesRegex(TimeoutError, expected):
                    resume()
            self.assertEqual(resume(), pr)
            self.assertEqual(resume(), pr)
            existing[0] = dict(pr, headRefOid="unrelated")
            with self.assertRaises(ValueError):
                resume()
        self.assertEqual(mutations, ["push", "draft"])
