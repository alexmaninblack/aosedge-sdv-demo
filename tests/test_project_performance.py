# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Performance diagnosis is separate from signed acceptance."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import project_performance as p
import install_project_change as installer
import project_finish as finish
import vision_execution as ec

sys.path.pop(0)


def measurement(delta):
    rows = []
    for i in range(20):
        base = dict(
            arm="base",
            throughput=100,
            p95Ns=100,
            workload="w",
            parity="p",
            seconds=120,
            warmup=30,
            count=12000,
        )
        cand = dict(base, arm="candidate", throughput=100 - delta[i], p95Ns=100 + delta[i])
        rows.extend([cand, base] if i % 2 else [base, cand])
    return dict(
        job=dict(candidate="b" * 40, base="a" * 40),
        rows=rows,
        comparison=p.candidate.comparison(rows),
    )


class Diagnosis(unittest.TestCase):
    def test_resuming_work_does_not_trigger_install_rollback(self):
        self.assertTrue(installer.ready(dict(state="ready", active=0)))
        self.assertTrue(installer.ready(dict(state="ready", active=1)))
        for bad in (
            dict(state="HTTPError 429", active=None),
            dict(state="ready", active=-1),
            dict(state="ready", active=True),
        ):
            self.assertFalse(installer.ready(bad))

    def test_inconclusive_and_regression_never_pass(self):
        for loss, status in (([-1, 1] * 10, "inconclusive"), ([1] * 20, "regression")):
            result = p.analysis(measurement(loss))
            self.assertEqual(result["status"], status)
            self.assertEqual(len(result["pairs"]), 20)
            self.assertEqual(result["samples"], 480000)
            self.assertEqual([r["throughputLoss"] for r in result["pairs"]], loss)
            self.assertNotIn("passed", result)
        with self.assertRaises(ValueError):
            p.analysis(measurement([-1] * 20))

    def test_edited_or_missing_measurement(self):
        for edit in ("missing", "order", "workload", "parity", "verdict"):
            sample = measurement([-1, 1] * 10)
            if edit == "missing":
                sample["rows"].pop()
            elif edit == "verdict":
                sample["comparison"]["status"] = "pass"
            else:
                sample["rows"][3]["arm" if edit == "order" else edit] = "changed"
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                p.analysis(sample)

    def test_raw_log_integrity(self):
        sample = dict(
            clock="monotonic_ns",
            resolutionNs=1,
            warmupNs=30 * 10**9,
            elapsedNs=120 * 10**9,
            latenciesNs=[100] * 950 + [200] * 50,
            workload="w",
            parity="p",
        )
        row = dict(
            clock="monotonic_ns",
            resolutionNs=1,
            warmup=30,
            seconds=120,
            count=1000,
            throughput=1000 / 120,
            p95Ns=100,
            workload="w",
            parity="p",
        )
        p.audit(sample, row)
        for override in (
            dict(warmupNs=29999999999),
            dict(elapsedNs=119999999999),
            dict(latenciesNs=[100] * 949 + [200] * 51),
            dict(latenciesNs=[100] * 999),
            dict(clock="wall"),
            dict(resolutionNs=0),
            dict(parity="changed"),
        ):
            with self.assertRaises(ValueError):
                p.audit(dict(sample, **override), row)

    def test_review_is_required_for_escalation(self):
        roles = {r: dict(decision="investigate") for r in p.ROLES}
        for action in ("investigate", "repair"):
            roles["lead"]["decision"] = action
            self.assertEqual(p.next_action(roles), action)
        roles["lead"]["decision"] = "escalate"
        self.assertEqual(p.next_action(roles), "investigate")
        roles["reviewer"]["decision"] = "escalate"
        self.assertEqual(p.next_action(roles), "escalate")
        roles["qa"]["decision"] = "pass"
        with self.assertRaises(ValueError):
            p.next_action(roles)

    def test_diagnosis_is_distinct_from_approval(self):
        for route in ec.ROUTES:
            item = ec.decision_payload(
                dict(role="qa", decision=route, reason="Inspect the pair order.")
            )
            self.assertEqual(item["status"], "done")
            self.assertIn("remains open", item["comment"])
            self.assertNotIn("· pass", item["comment"])
        self.assertEqual(len({ec.performance_title(r, {"revision": "a" * 40}) for r in p.ROLES}), 4)

    def test_signed_nonpass_begins_analysis_and_pass_proceeds(self):
        for delta in ([-1] * 20, [-1, 1] * 10, [1] * 20):
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                (folder / "signed").mkdir()
                (folder / "signed/fast.json").write_text(
                    '{"base":{"revision":"main","tests":2},"candidate":{"revision":"new","tests":4}}'
                )
                seal = dict(base="main", names=[p.candidate.REPLAY])
                with (
                    patch.object(p.wf, "text_file", return_value="zero-degradation"),
                    patch.object(p.candidate, "measurements", return_value=measurement(delta)),
                    patch.object(finish, "document"),
                    patch.object(p, "begin") as begin,
                    patch.object(finish, "specialists", return_value=None) as verify,
                    patch.object(p.candidate, "commit") as commit,
                ):
                    self.assertIsNone(
                        finish.checks(None, None, None, None, folder, seal, "new", folder)
                    )
                    if delta == [-1] * 20:
                        verify.assert_called_once()
                        begin.assert_not_called()
                    else:
                        begin.assert_called_once()
                        verify.assert_not_called()
                    commit.assert_not_called()

    def test_resume_cannot_sign_replay_or_accept(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            home = p.home_for(folder)
            home.mkdir(parents=True)
            saved = dict(kind="workflow", action="sign")
            self.assertFalse(p.active(folder, saved))
            (home / "request.json").write_text(
                '{"local":null,"proof":{"signed":"abc","result":{"status":"regression"}}}'
            )
            self.assertFalse(p.active(folder, dict(saved, action="publish")))
            self.assertTrue(p.active(folder, saved))
            with (
                patch.object(p, "guard"),
                patch.object(
                    p, "evidence", return_value=dict(signed="abc", result=dict(status="regression"))
                ),
                patch.object(p, "collect", return_value="await_performance_qa") as collect,
                patch.object(finish, "checks", side_effect=AssertionError),
                patch.object(p.candidate, "commit", side_effect=AssertionError),
                patch.object(p.wf, "publish", side_effect=AssertionError),
            ):
                self.assertEqual(
                    finish.resume(None, None, None, None, folder, None, saved, None),
                    "await_performance_qa",
                )
                (home / "complete.json").write_text(
                    '{"head":"abc","status":"regression","action":"repair"}'
                )
                with patch(
                    "project_resolution.advance", return_value="await_performance_coordinator"
                ) as route:
                    self.assertEqual(
                        finish.resume(None, None, None, None, folder, None, saved, None),
                        "await_performance_coordinator",
                    )
                    route.assert_called_once()
                collect.assert_called_once()

    def test_follow_up_is_finite_and_has_separate_assignment_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            home = p.home_for(folder)
            (home / "intervals").mkdir(parents=True)
            (home / "complete.json").write_text('{"action":"investigate"}')
            self.assertFalse(p.finished(folder))
            (home / "intervals/complete.json").write_text('{"action":"unverified"}')
            self.assertTrue(p.finished(folder))
        for role in p.ROLES[:-1]:
            orig = dict(revision="a" * 40)
            self.assertNotEqual(
                ec.performance_title(role, orig),
                ec.performance_title(role, dict(orig, intervals=True)),
            )
        self.assertNotIn("investigate", ec.INTERVAL_ROUTES)
        self.assertNotIn("pass", ec.INTERVAL_ROUTES)

    def test_between_publications_uses_only_the_measured_gaps(self):
        rows = measurement([0] * 20)["rows"]

        def raw(i, row):
            return dict(
                clock="monotonic_ns",
                resolutionNs=1,
                warmupNs=30 * 10**9,
                elapsedNs=120 * 10**9,
                latenciesNs=[100] * 12000,
                workload="w",
                parity="p",
            )

        for row in rows:
            row.update(clock="monotonic_ns", resolutionNs=1)
        data = p.interval_data(dict(rows=rows), raw)
        self.assertEqual(len(data["runs"]), 40)
        self.assertAlmostEqual(data["meanNs"]["base"], (120 * 10**9 - 12000 * 100) / 11999)
        self.assertEqual(data["meanDifferenceNs"], 0)
        self.assertEqual(data["higher"], 0)
        with self.assertRaises(ValueError):
            p.interval_data(dict(rows=rows[:-1]), raw)
        rows[-1]["arm"] = rows[-2]["arm"]
        with self.assertRaises(ValueError):
            p.interval_data(dict(rows=rows), raw)

    def test_reject_stale_receipt_before_any_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            home = p.home_for(folder)
            home.mkdir(parents=True)
            (home / "request.json").write_text('{"local":null,"proof":{"signed":"old"}}')
            with (
                patch.object(p, "guard"),
                patch.object(p, "evidence", return_value=dict(signed="new")),
                patch.object(p, "collect", side_effect=AssertionError),
                self.assertRaisesRegex(ValueError, "Performance inputs changed"),
            ):
                p.advance(None, None, None, None, folder, None, {})

    def test_missing_authority_never_withdraws_or_restarts(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            home = p.home_for(folder)
            home.mkdir(parents=True)
            (home / "request.json").write_text('{"local":{},"proof":{}}')
            with (
                patch.object(p, "guard", side_effect=ValueError("Stale decision")),
                patch.object(p.rework, "withdraw", side_effect=AssertionError),
                patch.object(p, "collect", side_effect=AssertionError),
                self.assertRaisesRegex(ValueError, "Stale decision"),
            ):
                p.advance(None, None, None, None, folder, None, {})

    def test_analysis_tool_rejects_success_and_false_proof(self):
        ctx = Mock()
        parent = dict(id="p")
        ctx.api.return_value = parent
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            task = dict(
                id="00000000-0000-0000-0000-000000000001",
                parentId="00000000-0000-0000-0000-000000000002",
            )
            ticket = dict(kind=ec.PERFORMANCE, key="k", briefing=dict(revision="a" * 40))
            dispatch = dict(task=task["id"], run="r", agent="qa", role="qa", key="k")

            def read(path):
                return {
                    "input.json": ticket,
                    "inspected.json": dispatch,
                    "result.json": dict(
                        dispatch=dispatch, summary=dict(status="pass", head="a" * 40)
                    ),
                }[path.name]

            with (
                patch.object(ec, "HOME", home),
                patch.object(ec, "read", side_effect=read),
                patch.object(ec, "candidate_context", return_value="qa"),
                patch.object(ec, "publish", side_effect=AssertionError),
            ):
                for choice in ("pass", "investigate"):
                    with self.assertRaises(ValueError):
                        ec.specialist(
                            ctx,
                            {},
                            dict(id="r", agentId="qa"),
                            task,
                            {},
                            ec.FINISH,
                            dict(decision=choice, reason="This cannot attest any pass."),
                        )
