# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Replay role routing with synthetic advisory replies and no external processes."""

import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import project_roles as roles  # noqa: E402
import project_team as team  # noqa: E402
import verify_roles as audit  # noqa: E402
import vision_execution as execution  # noqa: E402
import vision_relay as relay  # noqa: E402


def save(path, data):
    with path.open("x") as dest:
        json.dump(data, dest)


def packet(component, decision):
    module, requirement = {
        "Perception": ("input_preprocessing_diagnostic", "VP-RQ-02"),
        "Assessment": ("capture_context_diagnostic", "VP-RQ-03"),
    }[component]
    files = [
        f"apps/{component.lower()}/vision_{component.lower()}/{module}.py",
        f"tests/test_{module}.py",
        f"docs/{module.replace('_', '-')}.md",
    ]
    return dict(
        originalRequest=dict(messageId="message", text="Add an offline diagnostic."),
        lead=decision["reason"],
        trace=dict(component=component, requirements=[requirement]),
        scope=dict(
            operation="add-module",
            component=component,
            base="a" * 40,
            files=files,
            requirements=[requirement],
        ),
        source={"core.py": "# frozen example"},
        earlier=[],
    )


class TeamPolicy(unittest.TestCase):
    def test_profile_is_independent_of_model_configuration(self):
        data = team.load()
        profile = team.profiles.load("vision-pilot")
        before = team.profiles.identity(profile)
        data["sessions"]["architect"].update(model="other-model", effort="medium")
        output = team.roster(profile, data)
        self.assertIn("Delegated architect | other-model | medium", output)
        self.assertIn("Process | None", output)
        self.assertEqual(before, team.profiles.identity(profile))
        self.assertNotEqual(team.settings("architect", data), team.settings("architect"))

    def test_policy_cannot_change_rights_or_assign_a_model_to_a_process(self):
        for section, key, change in [
            ("agents", "runner", dict(model="other-model")),
            ("agents", "qa", dict(harness="process")),
            ("agents", "reviewer", dict(command="true")),
            ("sessions", "architect", dict(responsibility="independentReviewer")),
            ("sessions", "native", dict(command="true")),
            ("sessions", "delivery", dict(model="--trust")),
            ("sessions", "product", dict(effort="maybe")),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                data = team.load()
                data[section][key].update(change)
                team.validate(data)

    def test_one_host_copy_and_native_command(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name).resolve()
            data = team.load()
            data["sessions"]["native"].update(model="fixture-model", effort="high")
            save(root / "team.json", data)
            cfg = team.settings("native", team.load(root))
            with patch.object(relay.shutil, "which", return_value="test-codex"):
                args = relay.invocation(root, {}, root, cfg)
            self.assertEqual(args[args.index("--model") + 1], "fixture-model")
            self.assertIn('model_reasoning_effort="high"', args)
            self.assertIn("sandbox_workspace_write.network_access=false", args)
            (root / "paperclip").mkdir()
            save(root / "paperclip/team.json", data)
            with self.assertRaises(ValueError):
                team.load(root)

    def test_qa_must_address_each_requirement_once_before_passing(self):
        brief = dict(challengeRequirements=["VP-RQ-02", "VP-RQ-03"])
        first = "Challenge VP-RQ-02 | boolean size | reject value | assertion checks rejection"
        second = (
            "Challenge VP-RQ-03 | missing context | unavailable | coverage includes absent input"
        )
        execution.verify_challenges(brief, first + "\n" + second)
        execution.verify_challenges({}, "Historical reason")
        for text in (
            first,
            first + "\n" + first,
            first + "\n" + second.replace("03", "09"),
            first + "\n" + second.replace("unavailable", "pending"),
        ):
            with self.assertRaises(ValueError):
                execution.verify_challenges(brief, text)

    def test_specialist_launch_uses_reviewed_settings_and_rejects_drift(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name).resolve()
            (root / ".codex").mkdir()
            (root / ".codex/config.toml").write_text("")
            cfg = team.load()
            cfg["sessions"]["architect"].update(model="other-model", effort="medium")
            save(
                root / "binding.json",
                dict(
                    role="aidlc-architect-agent",
                    input=execution.digest(b"fixture"),
                    **team.settings("architect", cfg),
                ),
            )
            with (
                patch.object(roles.subprocess, "run") as call,
                patch.object(Path, "home", return_value=root),
            ):
                with self.assertRaisesRegex(ValueError, "policy changed"):
                    roles.invoke(root, "fixture")
                call.assert_not_called()
                with patch.object(team, "load", return_value=cfg):
                    roles.invoke(root, "fixture")
                args = call.call_args.args[0]
                self.assertEqual(args[args.index("--model") + 1], "other-model")
                self.assertIn('model_reasoning_effort="medium"', args)
                self.assertIn("read-only", args)
                self.assertIn("features.multi_agent=false", args)


class OfflineRoles(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.lead = dict(
            role="lead",
            decision="pass",
            reason="No runtime or platform changes.\nPlatform impact: none",
        )

        def journal(folder, step, state):
            save(folder / "launch.json", dict(step=step, state=state))

        self.run_state = SimpleNamespace(
            native=self.home,
            ws=self.home,
            lead=self.lead,
            save=save,
            host=SimpleNamespace(vd=SimpleNamespace(journal=journal), audit=lambda *args: None),
        )
        self.replies = []
        self.calls = []
        self.enterContext(patch.object(roles, "materials", return_value={"rule": "offline"}))
        self.enterContext(patch.object(roles, "invoke", side_effect=self.invoke))

    def invoke(self, folder, prompt):
        key = folder.name.split("-", 1)[1]
        self.calls.append(key)
        if key == "review":
            self.assertIn("First line exactly PASS, RETURN or ESCALATE.", prompt)
            self.assertNotIn("First line exactly PASS or RETURN.", prompt)
            text = self.replies.pop(0)
        elif "First line REVISED" in prompt:
            text = "REVISED\nOne complete replacement with its boundary checks."
        else:
            text = "Original " + key
        events = [
            dict(type="thread.started", thread_id=str(uuid4())),
            dict(type="item.completed", item=dict(type="agent_message", text=text)),
            dict(type="turn.completed"),
        ]
        (folder / "events.jsonl").write_text("\n".join(map(json.dumps, events)))
        (folder / "advice.md").write_text(text)

    def exercise(self, component, area):
        self.replies = [
            f"RETURN\nRework: {area}\nCover the boundary.",
            "PASS\nAll sections checked.",
        ]
        evidence = packet(component, self.lead)
        result, proof = roles.design(self.run_state, evidence, correct=component == "Assessment")
        self.assertEqual(len(proof), 7)
        self.assertEqual(len(set(row["session"] for row in proof.values())), 7)
        self.assertEqual(result["user-stories"], "Original user-stories")
        self.assertIn("Independent design review | 2", team.work_record(proof))
        record = dict(design=proof)
        policy = team.settings("native")["policy"]
        counts = audit.specialists(self.home, record, set(), skip=True, policy=policy)
        self.assertEqual(counts["architecture-reviewer"], 2)
        with self.assertRaisesRegex(ValueError, "policy mismatch"):
            audit.specialists(self.home, record, set(), skip=True, policy="changed")
        self.assertEqual(self.calls.count("user-stories"), 1)
        self.assertEqual(self.calls[-1], "review")
        self.assertEqual(self.calls.count("review"), 2)
        return result, proof

    def test_perception_preserves_stories_and_planning(self):
        result, proof = self.exercise("Perception", "design")
        self.assertEqual(result["delivery-planning"], "Original delivery-planning")
        self.assertEqual(result["infrastructure-design"], roles.NO_PLATFORM)
        self.assertNotIn("domain-design", result)
        self.assertIn("REVISED", result["functional-design"])
        self.assertIn("contract-design", proof["6-domain-design"]["stages"])
        self.assertIn("nfr-design", proof["6-domain-design"]["stages"])
        self.assertEqual(self.calls.count("infrastructure-design"), 0)

    def test_assessment_returns_only_delivery_to_its_author(self):
        result, _ = self.exercise("Assessment", "delivery")
        self.assertIn("REVISED", result["delivery-planning"])
        self.assertEqual(result["domain-design"], "Original domain-design")
        self.assertEqual(self.calls.count("domain-design"), 1)
        self.assertEqual(self.calls.count("delivery-planning"), 2)

    def test_reviewer_can_require_platform_after_lead_exclusion(self):
        result, _ = self.exercise("Assessment", "platform")
        self.assertEqual(self.calls.count("infrastructure-design"), 1)
        self.assertIn("REVISED", result["infrastructure-design"])

    def test_uncertain_platform_and_broad_return_keep_full_checks(self):
        self.lead["reason"] = "Platform impact: review"
        self.replies = ["RETURN\nRework: design\nRework: platform\nShared finding.", "PASS"]
        _, proof = roles.design(self.run_state, packet("Perception", self.lead))
        self.assertEqual(len(proof), 12)
        self.assertEqual(self.calls.count("infrastructure-design"), 2)

    def test_mixed_technical_return_reopens_platform_and_stories_after_clarification(self):
        self.replies = [
            "RETURN\nRework: full\nAddress a missing shared dependency and test.",
            "PASS",
        ]
        _, proof = roles.design(self.run_state, packet("Assessment", self.lead), correct=True)
        self.assertEqual(len(proof), 11)
        self.assertEqual(self.calls.count("user-stories"), 2)
        self.assertEqual(self.calls.count("infrastructure-design"), 1)
        self.assertIn("11-review", proof)

    def test_untrusted_or_changed_scope_cannot_skip_a_specialist(self):
        data = packet("Perception", self.lead)
        self.assertTrue(roles.platform_clear(self.run_state, data))
        for field, value in (
            ("base", "main"),
            ("operation", "edit"),
            ("files", ["core.py"]),
            ("component", "Assessment"),
        ):
            self.assertFalse(
                roles.platform_clear(
                    self.run_state, dict(data, scope=dict(data["scope"], **{field: value}))
                )
            )
        self.assertFalse(
            roles.platform_clear(self.run_state, dict(data, lead="Platform impact: none"))
        )
        self.lead["decision"] = "revise"
        self.assertFalse(roles.platform_clear(self.run_state, data))

    def test_second_return_replays_only_verified_receipts(self):
        evidence = packet("Perception", self.lead)
        self.replies = [
            "RETURN\nRework: design\nFix error mapping.",
            "RETURN\nContract still inconsistent.",
        ]
        with self.assertRaisesRegex(ValueError, "Unresolved technical"):
            roles.design(self.run_state, evidence)
        result, proof = roles.design(self.run_state, evidence, verify=True, correct=True)
        self.assertEqual(len(self.calls), len(proof))
        self.assertEqual(len(proof), 7)
        self.assertEqual(result["review"], "RETURN\nContract still inconsistent.")
        with self.assertRaises(ValueError):
            roles.design(
                self.run_state,
                dict(evidence, source={"core.py": "changed"}),
                verify=True,
                correct=True,
            )
        receipt = self.home / "roles/6-domain-design/receipt.json"
        receipt.write_text(json.dumps(dict(json.loads(receipt.read_bytes()), effort="low")))
        with self.assertRaises(ValueError):
            roles.design(self.run_state, evidence, verify=True, correct=True)
        self.assertEqual(len(self.calls), 7)

    def test_completed_route_cannot_restart_and_mixed_sessions_fail(self):
        self.replies = ["PASS"]
        evidence = packet("Assessment", self.lead)
        _, proof = roles.design(self.run_state, evidence)
        with self.assertRaisesRegex(ValueError, "cannot be retried"):
            roles.design(self.run_state, evidence, verify=True)
        self.assertEqual(len(self.calls), 5)
        with self.assertRaisesRegex(ValueError, "Repeated"):
            team.work_record(proof, [next(iter(proof.values()))])
        self.assertEqual(
            audit.advice(self.home / "roles/5-review", proof["5-review"], set()), "PASS"
        )

    def test_explicit_intent_conflict_stays_with_owner(self):
        self.replies = ["ESCALATE\nConflicting owner acceptance criteria."]
        with self.assertRaisesRegex(ValueError, "Design conflict"):
            roles.design(self.run_state, packet("Assessment", self.lead))
        self.assertEqual(self.calls.count("review"), 1)
