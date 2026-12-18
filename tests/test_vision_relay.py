# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline tests of the owner decision relay. No real API or Codex invocations."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import vision_relay as relay

sys.path.pop(0)


class Transfer(unittest.TestCase):
    def setUp(self):
        target = {"issueId": "parent", "revisionId": "two"}
        self.cfg = {
            "parent": "parent",
            "owner": "owner",
            "company": "lab",
            "scope": "scope",
            "relayStages": ["requirements-analysis"],
        }
        self.last = {
            "target": target,
            "stage": "requirements-analysis",
            "interaction": str(uuid4()),
            "digest": "digest",
            "event": "event",
        }
        self.q = {
            "id": self.last["interaction"],
            "issueId": "parent",
            "companyId": "lab",
            "kind": "request_confirmation",
            "status": "accepted",
            "result": {"outcome": "accepted"},
            "effectiveResolverPolicy": "human_only",
            "resolverPolicy": "human_only",
            "addresseeUserId": "owner",
            "resolvedByUserId": "owner",
            "resolvedAt": "time",
            "payload": {
                "target": target,
                "acceptLabel": "Approve requirements",
                "rejectLabel": "Request changes",
            },
            "idempotencyKey": "event",
            "continuationPolicy": "none",
        }

    def test_exact_owner(self):
        record = relay.authorize(self.cfg, self.last, self.q, [self.q])
        self.assertIn(self.q["id"], relay.prompt(record))
        for key in (
            "issueId",
            "resolvedByUserId",
            "addresseeUserId",
            "resolvedByAgentId",
            "kind",
            "status",
            "effectiveResolverPolicy",
            "companyId",
            "idempotencyKey",
            "id",
            "continuationPolicy",
        ):
            with patch.dict(self.q, {key: "other"}), self.assertRaises(ValueError):
                relay.authorize(self.cfg, self.last, self.q, [self.q])

    def test_no_stale_or_ambiguous_decision(self):
        with (
            patch.dict(self.q["payload"], target={"issueId": "parent", "revisionId": "old"}),
            self.assertRaises(ValueError),
        ):
            relay.authorize(self.cfg, self.last, self.q, [self.q])
        with self.assertRaises(ValueError):
            relay.authorize(self.cfg, self.last, self.q, [self.q, self.q])
        with self.assertRaises(ValueError):
            relay.authorize(self.cfg, self.last, self.q, [self.q, {"status": "pending"}])

    def test_does_not_invert_rejection(self):
        q = dict(
            self.q,
            status="rejected",
            result={"outcome": "rejected", "reason": "Please correct the scope"},
        )
        with self.assertRaises(ValueError):
            relay.prompt(relay.authorize(self.cfg, self.last, q, [q]))

    def test_claim_survives_poll_and_restart(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(relay.watch, "previous_receipt", return_value=self.last),
            patch.object(relay, "run") as run,
            patch.object(relay, "PROCESS") as proc,
        ):
            proc.poll.return_value = None
            self.cfg["relayRoot"] = tmp
            folder = Path(tmp) / self.q["id"]
            folder.mkdir()
            (folder / "claim.json").write_text("{}")
            self.assertTrue(relay.tick(Mock(), Mock(), self.cfg, Path(tmp)))
            with patch.object(relay, "PROCESS", None), self.assertRaises(ValueError):
                relay.tick(Mock(), Mock(), self.cfg, Path(tmp))
            (folder / "result.json").write_text("{}")
            self.assertFalse(relay.tick(Mock(), Mock(), self.cfg, Path(tmp)))
            run.assert_not_called()

    def test_relay_uses_persistent_session_and_private_workflow(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(relay.shutil, "which", return_value="/bin/codex"),
        ):
            args = relay.invocation(Path(tmp), {"mcp_servers": {"extra": {}}}, Path(tmp))
            self.assertNotIn("--ephemeral", args)
            self.assertIn("sandbox_workspace_write.network_access=false", args)
            self.assertIn('mcp_servers={"extra" = { enabled = false }}', args)
            self.assertEqual(args[args.index("--sandbox") + 1], "workspace-write")
            self.assertEqual(args[-1], "-")

    def test_approval_scope_stops_at_the_next_decision(self):
        accepted = relay.authorize(self.cfg, self.last, self.q, [self.q])
        self.assertIn("No Code Generation this turn", relay.prompt(accepted))
        plan = relay.prompt(dict(accepted, stage="user-stories"))
        self.assertIn("Do not implement", plan)
        for stage in ("code-generation", "build-and-test", "unknown"):
            with self.assertRaises(ValueError):
                relay.prompt(dict(accepted, stage=stage))

    def test_changed_native_packet_cannot_consume_acceptance(self):
        self.cfg.update(chat="thread", agent="agent")
        task = {"originIssueId": "thread", "createdByAgentId": "agent"}
        with (
            patch.object(relay.watch, "pending", return_value=self.last["stage"]),
            patch.object(relay.watch, "owner_context", return_value=(task, self.q, [self.q])),
            patch.object(relay.watch, "load_packet", return_value={"content": "replacement"}),
            self.assertRaises(ValueError),
        ):
            relay.receipt(Mock(), self.cfg, dict(self.last, packet="old fingerprint"))

    def test_pending_never_runs(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(relay.watch, "previous_receipt", return_value=self.last),
            patch.object(relay.watch, "pending", return_value="requirements-analysis"),
            patch.object(relay, "receipt", return_value=None),
            patch.object(relay, "run") as run,
        ):
            self.cfg["relayRoot"] = tmp
            self.assertFalse(relay.tick(Mock(), Mock(), self.cfg, Path(tmp)))
            run.assert_not_called()
