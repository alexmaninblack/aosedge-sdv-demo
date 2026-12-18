# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Offline verification policy for approved, unsigned Vision sources."""

from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import project_regression as reg
import project_finish as finish
import vision_execution as ec

sys.path.pop(0)


class Tests(unittest.TestCase):
    def setUp(self):
        self.before = dict(
            inputs=1024,
            workload="w",
            payloads="p",
            results="r",
            accepted=950,
            waits="c",
            diagnostics="d",
            order="o",
            recoveries=0,
            flushes=2,
        )
        self.after = dict(self.before, recoveries=2, flushes=4)
        self.rows = dict(
            base=dict(passed=True, tests=1, inventory=["a"], prefix=self.before),
            candidate=dict(passed=True, tests=2, inventory=["a", "b"], prefix=self.after),
        )

    def test_require_complete_comparison(self):
        self.assertTrue(reg.validate(self.rows, True))
        for key in self.after:
            self.assertFalse(reg.parity(self.before, dict(self.after, **{key: 0})), key)
        for override in (
            dict(inventory=["b", "c"]),
            dict(passed=False),
            dict(tests=3),
            dict(prefix={}),
        ):
            self.assertFalse(
                reg.validate(
                    dict(self.rows, candidate=dict(self.rows["candidate"], **override)), True
                )
            )

    def test_static_inventory(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            (path / "tests").mkdir()
            (path / "tests/test_feature.py").write_text("class A:\n    def test_it(self): pass\n")
            self.assertEqual(reg.inventory(path), ["test_feature.A.test_it"])

    def test_receipt_must_match_raw_tests_and_reviewed_summary(self):
        bound = dict(paired=True)
        summary = dict(passed=True, revision=bound, preserved=1, missing=[], results={})
        for name, row in self.rows.items():
            log = f"Ran {row['tests']} tests in 0.1s\n\nOK\n"
            row.update(
                exit=0, log=log, sha256=reg.digest(log.encode()), binding=reg.wf.fingerprint(bound)
            )
            summary["results"][name] = {k: v for k, v in row.items() if k != "inventory"}
        reg.verify_results(summary, bound, self.rows)
        for override in (
            dict(binding="stale"),
            dict(sha256="wrong"),
            dict(exit=1),
            dict(log="Ran 2 tests in 0.4s\n\nOK\n"),
            dict(inventory=["a", "a"]),
            dict(inventory=["b", "c"]),
        ):
            with self.subTest(override=override), self.assertRaises(ValueError):
                reg.verify_results(
                    summary,
                    bound,
                    dict(self.rows, candidate=dict(self.rows["candidate"], **override)),
                )
        with self.assertRaises(ValueError):
            reg.verify_results(dict(summary, missing=["a"]), bound, self.rows)

    def test_failure_goes_to_engineering_without_accepting_or_repeating(self):
        with (
            patch.object(
                reg.dispatch, "assign", return_value=({"status": "in_progress"}, None, "k")
            ) as assign,
            patch.object(reg, "job") as job,
            patch.object(reg, "run_suite") as run,
            patch.object(reg.finish, "signed_request") as sign,
        ):
            result = reg.diagnose(
                None,
                None,
                {},
                {"description": "change"},
                None,
                None,
                None,
                {"tree": "a"},
                {},
                [],
                {"passed": False},
            )
            self.assertEqual(result, "await_offline_diagnosis")
            self.assertEqual(assign.call_args.args[4], "engineer")
            self.assertFalse(assign.call_args.args[6]["failure"]["passed"])
            job.assert_called_once()
            run.assert_not_called()
            sign.assert_not_called()

    def test_cached_result_requires_fresh_attestation_without_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            proof = "00000000-0000-0000-0000-000000000001"
            home = folder / "offline-regression" / proof
            home.mkdir(parents=True)
            for name in ("binding.json", "complete.json"):
                (home / name).write_text("{}")
            cfg = {role: role for role in ec.ROLES}
            with (
                patch.object(reg, "binding", return_value={}),
                patch.object(reg, "attest", side_effect=ValueError("Stale evidence")),
                patch.object(reg.dispatch, "assign") as assign,
                patch.object(reg, "run_suite") as run,
            ):
                with self.assertRaisesRegex(ValueError, "Stale evidence"):
                    reg.collect(None, None, cfg, {}, folder, None, {"proof": {"id": proof}}, None)
                assign.assert_not_called()
                run.assert_not_called()

    def test_status(self):
        def report(exit, log):
            return reg.outcome(SimpleNamespace(stdout=b"", stderr=log.encode(), returncode=exit))

        text = "Ran 2 tests in 0.1s\n\nOK\n"
        self.assertTrue(report(0, text)["passed"])
        self.assertFalse(report(1, text)["passed"])
        self.assertFalse(report(0, text + text)["passed"])
        self.assertFalse(report(0, text.strip() + " (skipped=1)")["passed"])

    def test_real_failure_cannot_be_routed_as_missing_evidence(self):
        def match(text, options="Accept failure,Abort"):
            return reg.needs_host(
                dict(
                    stage=reg.wf.BUILD,
                    question="1",
                    packet=dict(kind="question", questionText=text),
                ),
                {
                    "Event": "DECISION_RECORDED",
                    "Stage": reg.wf.BUILD,
                    "Question Id": "1",
                    "Question Type": "stage-question",
                    "Options": options,
                    "Decision": text,
                },
            )

        text = "Build and Test failed: Unverified targets. Paired evidence is absent."
        self.assertTrue(match(text))
        self.assertFalse(match(text, "Approve,Reject"))
        for issue in (
            "One test failed",
            "assertion",
            "regression detected",
            "mismatch",
            "conflict",
            "waive",
        ):
            self.assertFalse(match(text + " " + issue))

    def test_roles_and_scope(self):
        brief = dict(mode="regression", tree="abcdef123456")
        self.assertEqual(len({ec.review_job(brief, r) for r in ("engineer", "qa", "reviewer")}), 3)
        self.assertIn(
            "run_assignment", ec.return_detail("qa", {"identifier": "SDV-100"}, "x", "regression")
        )
        self.assertIn(
            "independently",
            ec.return_detail("reviewer", {"identifier": "SDV-100"}, "x", "regression"),
        )

    def test_contribution_authority_is_bound_to_the_results(self):
        seal = dict(patch="diff", base="main", tree="a")
        state = dict(question="why", packet=dict(intent="test"))
        offline = dict(links=dict(report="link1", log="link2"), summary=dict(results=self.rows))
        first = finish.sign_card(state, seal, offline)
        self.assertEqual(first["packet"]["kind"], "sign")
        self.assertIn("Human by exception", first["packet"]["description"])
        self.rows["candidate"]["tests"] += 1
        self.assertNotEqual(first["question"], finish.sign_card(state, seal, offline)["question"])

    def test_no_replay_after_unknown_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            scope = root / "a/b/c/d/s"
            folder = root / "host"
            base = folder / "signed/candidate"
            work = root / "source"
            for path in [base, work]:
                (path / "tests").mkdir(parents=True)
                (path / "tests/test_x.py").write_text("class X:\n    def test_x(self): pass\n")
            identity = reg.wf.fingerprint(reg.candidate.manifest(work))
            bound = dict(baseline=identity, tree=identity)
            host = Mock()
            host.vd.journal.side_effect = ValueError("Unknown attempt")
            with (
                patch.object(reg, "binding", return_value=bound),
                patch.object(reg.candidate, "work", return_value=work),
                patch.object(reg.candidate, "execute") as execute,
            ):
                with self.assertRaisesRegex(ValueError, "Unknown attempt"):
                    reg.run_suite(host, {}, {}, folder, scope, folder, {}, bound)
            execute.assert_not_called()
