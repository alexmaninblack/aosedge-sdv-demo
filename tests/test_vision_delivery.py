# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Replay a synthetic final gate with no external commands, accounts or network."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "engineering"))
import vision_delivery as vd  # noqa: E402
import vision_qa as qa  # noqa: E402

sys.path.pop(0)


def uid(n):
    return str(UUID(int=n))


def encode(value):
    return json.dumps(value).encode()


class OfflineScenario(unittest.TestCase):
    """Run the production observer and writer against isolated test doubles."""

    user = uid(1)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        work = self.root / "workspaces"
        self.intent = work / "workflow/aidlc/spaces/default/intents/offline"
        stage = self.intent / "construction" / vd.STAGE
        self.evidence = self.root / "evidence/vision/run"
        self.journal = self.root / "attempts"
        for directory in (work / "candidate", work / "workflow/.codex", stage,
                          self.intent / "audit", self.evidence / "qa",
                          self.evidence / "host", self.journal):
            directory.mkdir(parents=True)
        self.enterContext(patch.dict(os.environ, {"CODEX_HOME": str(self.root)}))
        self.enterContext(patch.object(vd, "command", self.command))
        code = '[hooks.state.local]\ntrusted_hash = "trusted"\n'
        (work / "workflow/.codex/trust-seed.toml").write_text(code)
        (self.root / "config.toml").write_text(code)
        (self.intent.parent / "active-intent").write_text("offline")
        for name in vd.FILES:
            (stage / name).write_bytes(b"test artifact")
        self.audit = self.intent / "audit/log.md"
        self.checkpoint = (
            "**Event**: STAGE_AWAITING_APPROVAL\n**Stage**: build-and-test\n"
            "**Next Stage**: none\n**Open Decisions**: 0\n**Question Id**: abcde123\n"
        )
        self.audit.write_text(self.checkpoint)
        self.phase = "Awaiting your approval on Build and Test"
        sha, tree, base = "a" * 40, "b" * 40, "c" * 40
        self.pr = dict(headRefOid=sha, baseRefOid=base, isDraft=True, state="OPEN")
        self.gate = dict(stage=vd.STAGE, document="results", documentId=uid(2),
                         revision=uid(3), issueId=uid(4), interaction=uid(5), sha=sha,
                         tree=tree, qaRun=uid(6), qaTask="SDV-103", nativeQuestion="abcde123",
                         artifacts={n: vd.digest(b"test artifact") for n in vd.FILES}, links={})
        self.cfg = dict(company=uid(7), project=uid(8), coordinator=uid(9),
                        chat=uid(10), qaAgent=uid(11), reviewAgent=uid(12),
                        reviewRevision=uid(13), pullRequest=99, base=base, source=3, linux=1,
                        image="pinned", issue="SDV-101", workspace="workflow", intent="offline",
                        checkout="candidate", evidence="vision/run")
        dispatch = dict(issueId=uid(14), agentId=uid(11), runId=uid(6), candidate=sha)
        binding = dict(run=uid(6), issueId=uid(14), agentId=uid(11), commit=sha,
                       tree=tree, comment=uid(15))
        review = dict(run=uid(16), docRevision=uid(13), tree=tree, authorAgent=uid(12),
                      head=sha, comment=uid(17), testSha256="tested")
        (self.evidence.parent / "review-binding.json").write_bytes(encode(review))
        self.cfg["reviewBindingSha256"] = vd.digest(encode(review))
        self.cfg["reviewSha256"] = vd.digest(b"Independent pass")
        self.cfg["qaVerdictSha256"] = vd.digest(b"QA pass")
        self.source = b"Ran 3 tests in 0.1s\n\nOK\n"
        linux = b"Ran 1 test in 0.1s\n\nOK\n"
        self.checks = dict(
            macosArm64Source=dict(tests=3, exitCode=0, passed=True,
                                  logSha256=vd.digest(self.source),
                                  network="denied by macOS sandbox"),
            linuxArm64Protocol=dict(tests=1, exitCode=0, passed=True, imageId="pinned",
                                    logSha256=vd.digest(linux), network="disabled"))
        self.receipt = dict(candidate=sha, tree=tree, result="passed", checks=self.checks,
                            repository=f"https://github.com/{vd.REPO}.git")
        identity = dict(commit=sha, tree=tree, worktreeClean=True, remoteHead=sha)
        data = {
            "source": ("qa/vision-source-macos-arm64.txt", self.source),
            "linux": ("qa/vision-protocol-linux-arm64.txt", linux),
            "receipt": ("qa/vision-candidate-receipt.json", encode(self.receipt)),
            "dispatch": ("qa/request.json", encode(dispatch)),
            "binding": ("qa/qa-binding.json", encode(binding)),
            "log": ("offline-run.log.txt", b"full log"),
            "sensor": ("final-trace.json", encode({"pass": True, "uncovered": [],
                                                   "coverage": [{"covered": True}]})),
            "id": ("identity-check.json", encode(dict(qaRun=uid(6), before=identity,
                                                      during=identity, after=identity))),
            "host-receipt": ("host/receipt.json", encode(dict(
                sourceHead=sha, tree=tree, testSha256="tested", base=base,
                runs=[{"asExpected": True}]))),
        }
        self.rows = {}
        self.paths = {}
        for index, (label, (name, value)) in enumerate(data.items(), 50):
            self.gate["links"][label] = f"/api/attachments/{uid(index)}/content"
            self.paths[label] = self.evidence / name
            self.attach(label, value)
        body = " ".join(f"[{k}]({v})" for k, v in self.gate["links"].items())
        self.gate["contentSha256"] = vd.digest(body.encode())
        self.cfg["gateSha256"] = vd.digest(encode(self.gate))
        (self.evidence / "decision-request.json").write_bytes(encode(self.gate))
        self.issue = "/api/issues/" + uid(4)
        self.thread = "/api/issues/" + uid(10) + "/comments"
        self.question = dict(
            id=uid(5), kind="request_confirmation", addresseeUserId=self.user,
            resolverPolicy="human_only", effectiveResolverPolicy="human_only",
            status="accepted", result=dict(outcome="accepted"), resolvedByUserId=self.user,
            createdAt="2026-01-01", resolvedAt="2026-01-02",
            payload=dict(acceptLabel="Approve", prompt="Approve Build and Test aaaaaaa?",
                         target=dict(type="issue_document", issueId=uid(4), documentId=uid(2),
                                     key="results", revisionId=uid(3))))
        self.rows.update({
            "/api/projects/" + uid(8): dict(companyId=uid(7), decisionOwnerUserId=self.user),
            self.issue: dict(companyId=uid(7), projectId=uid(8), status="in_review",
                             identifier="SDV-101", id=uid(4)),
            "/api/issues/" + uid(10): dict(companyId=uid(7), conversationUserId=self.user,
                                           conversationAgentId=uid(9)),
            self.thread: [],
            self.issue + "/documents/results": dict(id=uid(2), latestRevisionId=uid(3), body=body),
            self.issue + "/interactions": [self.question],
            self.issue + "/documents/review-aaaaaaa": dict(latestRevisionId=uid(13),
                                                          body="Independent pass"),
        })
        for task, actor, run, comment, text in (
                (14, 11, 6, 15, "QA pass"), (18, 12, 16, 17, "Independent pass")):
            path = "/api/issues/" + uid(task)
            self.rows[path] = dict(parentId=uid(4), id=uid(task), projectId=uid(8), status="done",
                                   assigneeAgentId=uid(actor), identifier=f"SDV-{task+89}")
            self.rows[path + "/comments"] = [dict(id=uid(comment), authorAgentId=uid(actor),
                                                  body=text)]
            self.rows["/api/heartbeat-runs/" + uid(run)] = dict(
                id=uid(run), agentId=uid(actor), status="succeeded",
                contextSnapshot=dict(issueId=uid(task)))
        self.rows["/api/issues/SDV-103"] = self.rows["/api/issues/" + uid(14)]
        self.effects = []
        self.failure = None
        self.delay = False

    def attach(self, label, content):
        self.rows[self.gate["links"][label]] = content
        self.paths[label].write_bytes(content)

    def effect(self, step):
        self.effects.append(step)
        if self.failure == step:
            raise TimeoutError("Lost acknowledgement")

    def call(self, path, method="GET", body=None, raw=False):
        if method == "GET":
            value = self.rows[path]
            self.assertEqual(raw, isinstance(value, bytes))
            return value
        if path == self.issue and method == "PATCH":
            self.assertEqual(body["status"], "done")
            self.rows[path]["status"] = "done"
            self.effect("close")
        elif path == self.thread and method == "POST":
            self.rows[path].append(body)
            if not self.delay:
                self.reply()
            self.effect("return_result")
        else:
            self.fail(f"Unexpected write to {path}")

    def reply(self):
        self.rows[self.thread].append(dict(authorAgentId=uid(9), createdAt="2026-01-03",
                                           body="Done aaaaaaa " + self.delivery.result))

    def command(self, *args, **kwargs):
        if args[0] == "git":
            return {"origin": f"https://github.com/{vd.REPO}.git", "--untracked-files=all": "",
                    "HEAD": "a" * 40, "HEAD^{tree}": "b" * 40}[args[-1]]
        if args[0] == "gh":
            return json.dumps(self.pr)
        if args[-2:] == ("engine", "status"):
            return "Status: " + self.phase
        self.assertEqual(args[0], "codex")
        for token in ("abcde123", uid(5), uid(3), "a" * 40):
            self.assertIn(token, args[-1])
        self.assertIn("sandbox_workspace_write.network_access=false", args)
        self.phase = "Completed"
        self.audit.write_text(self.checkpoint + "\n---\n**Event**: GATE_APPROVED\n"
                              "**Stage**: build-and-test\n**User Input**: Approve\n"
                              + args[-1] + "\n---\n**Event**: STAGE_COMPLETED\n"
                              "\n---\n**Event**: PHASE_VERIFIED\n\n---\n"
                              "**Event**: WORKFLOW_COMPLETED\n")
        self.effect("relay")
        return ""

    def execute(self, apply=True):
        self.delivery = vd.Delivery(self.root, self.cfg, self)
        return vd.reconcile(self.delivery.observe, self.delivery.mutate, self.journal, apply)

    def test_preview_then_apply_then_repeat(self):
        self.assertEqual(self.execute(False), "relay")
        self.assertEqual(list(self.journal.iterdir()), [])
        self.assertEqual(self.effects, [])
        self.assertEqual(self.execute(), "complete")
        self.assertEqual(self.execute(), "complete")
        self.assertEqual(self.effects, ["relay", "close", "return_result"])

    def test_lost_reply_after_relay(self):
        self.restart_at("relay")

    def test_lost_reply_after_close(self):
        self.restart_at("close")

    def test_lost_reply_after_chat(self):
        self.restart_at("return_result")

    def restart_at(self, step):
        self.failure = step
        with self.assertRaises(TimeoutError):
            self.execute()
        self.assertEqual(self.execute(), "complete")
        self.assertEqual(self.effects, ["relay", "close", "return_result"])

    def test_ambiguous_request_is_not_replayed(self):
        vd.journal(self.journal, "relay", "started")
        self.assertHeld()

    def test_delayed_coordinator_reply_even_without_request_id(self):
        self.delay = True
        self.assertEqual(self.execute(), "waiting_for_chat")
        self.rows[self.thread].clear()
        self.assertEqual(self.execute(), "waiting_for_chat")
        self.reply()
        self.rows[self.thread][-1]["authorAgentId"] = uid(12)
        self.assertEqual(self.execute(), "waiting_for_chat")
        self.reply()
        self.assertEqual(self.execute(), "complete")
        self.assertEqual(self.effects, ["relay", "close", "return_result"])

    def test_pending_then_rejected(self):
        self.question["status"] = "pending"
        self.assertEqual(self.execute(), "await_owner")
        self.question.update(status="rejected", result=dict(outcome="rejected"))
        self.assertEqual(self.execute(), "request_revision")
        self.assertEqual(self.effects, [])

    def assertHeld(self):
        with self.assertRaises(vd.Hold):
            self.execute()
        self.assertEqual(self.effects, [])

    def test_wrong_owner(self):
        self.question["resolvedByUserId"] = uid(43)
        self.assertHeld()

    def test_agent_cannot_approve(self):
        self.question["resolvedByAgentId"] = uid(9)
        self.assertHeld()

    def test_superseded_decision(self):
        self.rows[self.issue + "/interactions"].append(
            dict(self.question, id=uid(44), createdAt="2026-02-01"))
        self.assertHeld()

    def test_changed_report_revision(self):
        self.rows[self.issue + "/documents/results"]["latestRevisionId"] = uid(44)
        self.assertHeld()

    def test_rewritten_report_body(self):
        self.rows[self.issue + "/documents/results"]["body"] += " altered"
        self.assertHeld()

    def test_changed_pr(self):
        for key, value in (("headRefOid", "f" * 40), ("baseRefOid", "1" * 40),
                           ("isDraft", False), ("state", "CLOSED")):
            with self.subTest(key=key), patch.dict(self.pr, {key: value}):
                self.assertHeld()

    def test_wrong_native_question(self):
        self.audit.write_text(self.checkpoint.replace("abcde123", "wrong"))
        self.assertHeld()

    def test_native_completion_without_approval(self):
        self.phase = "Completed"
        self.assertHeld()

    def test_changed_stage_artifact(self):
        (self.intent / "construction" / vd.STAGE / vd.FILES[0]).write_text("edited")
        self.assertHeld()

    def test_changed_attachment(self):
        self.paths["log"].write_bytes(b"edited")
        self.assertHeld()

    def test_wrong_candidate_receipt(self):
        self.attach("receipt", encode(dict(self.receipt, tree="f" * 40)))
        self.assertHeld()

    def test_runner_failed(self):
        self.rows["/api/heartbeat-runs/" + uid(6)]["status"] = "failed"
        self.assertHeld()

    def test_bad_log_even_if_receipt_matches(self):
        raw = b"FAIL: failed check\nRan 3 tests in 0.1s\n\nOK\n"
        self.checks["macosArm64Source"]["logSha256"] = vd.digest(raw)
        self.attach("source", raw)
        self.attach("receipt", encode(self.receipt))
        self.assertHeld()

    def test_reviewer_comment_changed(self):
        self.rows["/api/issues/" + uid(18) + "/comments"][0]["body"] = "Reject"
        self.assertHeld()

    def test_premature_close(self):
        self.rows[self.issue]["status"] = "done"
        self.assertHeld()

    def test_stale_hook(self):
        (self.root / "config.toml").write_text('[hooks.state.local]\ntrusted_hash = "old"\n')
        self.assertHeld()

    def prepare_qa(self):
        approval = dict(self.question, payload=dict(
            acceptLabel="Approve", target=dict(type="issue_document", issueId=uid(4),
                                               documentId=uid(2), revisionId=uid(3),
                                               key="generation-review")))
        self.rows[self.issue + "/interactions"] = [approval]
        self.rows[self.issue + "/documents/generation-review"] = dict(
            id=uid(2), latestRevisionId=uid(3), body="Candidate aaaaaaa")
        self.cfg.update(task=uid(14), issueId=uid(4), workspaceId=uid(45),
                        approval=uid(5), approvalRevision=uid(3),
                        generationSha256=vd.digest(b"Candidate aaaaaaa"),
                        sha="a" * 40, tree="b" * 40, qaTask="SDV-103", qaRun=uid(6),
                        python="test/bin/python", output="output", control="slot",
                        runnerSha256=vd.digest(b"runner"))
        self.task = self.rows["/api/issues/SDV-103"]
        self.task.update(status="in_progress", workspaceSelection=dict(
            source="explicit", selection=dict(kind="configured_source",
                                              projectWorkspaceId=uid(45))))
        self.run_record = self.rows["/api/heartbeat-runs/" + uid(6)]
        self.run_record.update(startedAt="2026-01-03", status="running")
        self.run_record["contextSnapshot"].update(projectId=uid(8),
                                                  paperclipWorkspace=dict(workspaceId=uid(45)))
        self.slot = self.root / "paperclip/agent-tools/slot"
        self.slot.mkdir(parents=True)
        (self.root / "evidence/output").mkdir()
        runner = self.root / "deployment/workflow/verify_vision_candidate.py"
        runner.parent.mkdir(parents=True)
        runner.write_bytes(b"runner")
        python = self.root / "workspaces/test/bin/python"
        python.parent.mkdir(parents=True)
        python.touch()
        (self.slot / "request.json").write_bytes(self.paths["dispatch"].read_bytes())
        (self.slot / "manifest.json").write_bytes(encode(dict(
            issueId=uid(14), agentId=uid(11), projectId=uid(8),
            candidate="a" * 40, tree="b" * 40)))
        self.enterContext(patch.object(qa, "command", self.qa_command))

    def qa_command(self, *args, **kwargs):
        if args[0] == "docker":
            return "pinned arm64"
        if args[0] == "git":
            return "Test signer" if "log" in args else ""
        self.assertEqual(args[0], sys.executable)
        self.assertEqual(args[4], "a" * 40)
        output = Path(args[-1])
        output.mkdir()
        for key in ("source", "linux", "receipt"):
            (output / self.paths[key].name).write_bytes(self.paths[key].read_bytes())
        self.effect("qa")
        return ""

    def test_scoped_qa_after_lost_response(self):
        self.prepare_qa()
        self.failure = "qa"
        with self.assertRaises(TimeoutError):
            qa.execute(self.root, self.cfg, self, False, 0)
        self.assertFalse((self.slot / "result.json").exists())
        for _ in range(2):
            self.assertEqual(qa.execute(self.root, self.cfg, self, False, 0), "result_delivered")
        self.assertEqual(self.effects, ["qa"])
        self.assertEqual(vd.read(self.slot / "result.json")["receipt"], self.receipt)

    def test_no_qa_for_wrong_workspace(self):
        self.prepare_qa()
        self.cfg["workspaceId"] = uid(46)
        with self.assertRaises(vd.Hold):
            qa.execute(self.root, self.cfg, self, False, 0)
        self.assertEqual(self.effects, [])

    def test_no_qa_for_stale_generation_approval(self):
        self.prepare_qa()
        self.rows[self.issue + "/documents/generation-review"]["latestRevisionId"] = uid(33)
        with self.assertRaises(vd.Hold):
            qa.execute(self.root, self.cfg, self, False, 0)
        self.assertEqual(self.effects, [])

    def test_no_qa_for_finished_task(self):
        self.prepare_qa()
        self.task["status"] = "done"
        with self.assertRaises(vd.Hold):
            qa.execute(self.root, self.cfg, self, False, 0)
        self.assertEqual(self.effects, [])

    def test_never_overwrite_another_receipt(self):
        self.prepare_qa()
        (self.slot / "result.json").write_bytes(b"{}")
        with self.assertRaises(vd.Hold):
            qa.execute(self.root, self.cfg, self, False, 0)
        self.assertEqual(self.effects, [])
        self.assertEqual(vd.read(self.slot / "result.json"), {})

    def test_unrelated_or_negative_answer_cannot_close_chat(self):
        self.delay = True
        self.assertEqual(self.execute(), "waiting_for_chat")
        self.reply()
        msg = self.rows[self.thread][-1]
        msg["body"] = "Not yet done " + msg["body"]
        self.assertEqual(self.execute(), "waiting_for_chat")
        msg["body"] = "Done aaaaaaa"
        self.assertEqual(self.execute(), "waiting_for_chat")
        self.assertEqual(self.effects, ["relay", "close", "return_result"])


if __name__ == "__main__":
    unittest.main()
