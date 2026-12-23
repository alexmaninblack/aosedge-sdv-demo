# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline enrollment and delivery fixtures. No board, network or credentials."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

with patch.object(
    sys,
    "path",
    [str(Path(__file__).resolve().parents[1] / "scripts/engineering"), *sys.path],
):
    import install_project_change as installer
    import project_change as change
    import project_delivery as delivery
    import project_feature as feature
    import project_profile as profiles
    import project_scope as scope
    import project_sources as sources


def uid():
    return str(uuid4())


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def fixture():
    """An unrelated project with different checkout, layout, identifiers and workflow."""
    return dict(
        schemaVersion=1,
        id="sample-meter",
        name="Sample Meter",
        repository="example/sample-meter",
        branch="stable",
        specification="spec/requirements.json",
        snapshotPrefix="meter-docs",
        contract="inputs/pin.json",
        components={"Meter": dict(entry="source/gauge/start.py", references=["shared/unit.py"])},
        sharedRoots=["shared"],
        testRoot="checks",
        documentRoot="notes",
        roles=dict(
            projectAgent="lead",
            requirementsEngineer="lead",
            softwareArchitect="lead",
            softwareEngineer="engineer",
            verificationEngineer="qa",
            independentReviewer="reviewer",
        ),
        runtime="paperclip-agent-settings",
        adapter="python-unittest",
        verification=dict(
            mode="offline", suite="ci/unit.py", dependencies="ci/inputs.lock", deliveryLimit="draft"
        ),
        workflow="sample-offline",
        deliveryLabel="Meter worker",
        branchSuffix="gauge",
    )


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(
            patch.object(profiles, "REGISTRATION", self.root / "project-registration.json")
        )
        self.cfg = cfg = {key: uid() for key in profiles.BINDINGS}
        self.base = "b" * 40
        self.contract = self.root / "contract"
        self.contract.write_bytes(b"interface")
        cfg.update(source=str(self.root), spec="c" * 40, contract=str(self.contract))
        self.profile = fixture()
        self.record = profiles.registration(self.profile, cfg)
        write(profiles.REGISTRATION, self.record)
        self.draft = dict(
            requirements=[
                dict(
                    id="M-RQ-1",
                    component="Meter",
                    useCases=["M-UC-1"],
                    design=["units"],
                    testCase="M-TC-1",
                )
            ],
            useCases=[dict(id="M-UC-1")],
            design=[dict(id="units")],
            testCases=[dict(id="M-TC-1")],
        )
        self.host = SimpleNamespace(ROOT=self.root, HERE=self.root)
        self.project = dict(
            id=cfg["project"],
            companyId=cfg["company"],
            status="in_progress",
            leadAgentId=cfg["lead"],
            decisionOwnerUserId=cfg["owner"],
            workspaces=[
                dict(
                    id=cfg["workspace"],
                    isPrimary=True,
                    companyId=cfg["company"],
                    projectId=cfg["project"],
                    repoRef="stable",
                    repoUrl="https://github.com/example/sample-meter.git",
                )
            ],
        )
        self.entry = "source/gauge/start.py"
        self.files = {
            self.entry: b"from .logic import scale\n",
            "source/gauge/logic.py": b"def scale(n):\n    return n\n",
            "shared/unit.py": b"VALUE = 1\n",
            "checks/test_logic.py": b"pass\n",
        }
        self.open = []
        self.snapshot = (
            self.root / "paperclip/specification/plugins/meter-docs-ccccccc/dist/snapshot.json"
        )
        write(self.snapshot, dict(document=dict(draft=self.draft)))
        self.enterContext(patch.object(sources, "cmd", side_effect=self.read_source))
        self.owner = dict(
            id=uid(),
            authorUserId=cfg["owner"],
            issueId=cfg["chat"],
            createdAt="1",
            body="Fix the meter offline. Open a draft PR after DCO.",
        )
        self.run = dict(
            id=uid(),
            status="running",
            agentId=cfg["agent"],
            issueId=cfg["chat"],
            companyId=cfg["company"],
            contextSnapshot=dict(commentId=self.owner["id"], conversationSessionGeneration=0),
        )
        self.chat = dict(
            id=cfg["chat"],
            companyId=cfg["company"],
            conversationAgentId=cfg["agent"],
            assigneeAgentId=cfg["agent"],
            conversationUserId=cfg["owner"],
            workMode="standard",
            conversationSessionGeneration=0,
        )
        self.rows = []
        self.args = dict(
            requirements=["M-RQ-1"],
            title="Fix the meter scale",
            outcome="Preserve the expected units.",
            constraints="Only use local data.",
            acceptance="Zero and repeated input remain stable.",
            target="logic:2",
        )

    def read_source(self, cwd, tool, action, *args):
        self.assertEqual(cwd, str(self.root))
        if tool == "gh":
            if action == "api":
                self.assertEqual(args[0], "repos/example/sample-meter/commits/stable")
                return self.base.encode()
            self.assertEqual((action, args[0]), ("pr", "list"))
            self.assertIn("example/sample-meter", args)
            return json.dumps(self.open).encode()
        self.assertEqual(tool, "git")
        if action == "remote":
            return b"https://github.com/example/sample-meter.git"
        if action == "rev-parse":
            return self.base.encode()
        if action == "ls-tree":
            self.assertEqual(args[-4:], ("source/gauge", "shared", "checks", "notes"))
            return "\n".join(self.files).encode()
        self.assertEqual(action, "show")
        rev, name = args[0].split(":")
        if name == "spec/requirements.json":
            self.assertEqual(rev, self.cfg["spec"])
            return json.dumps(self.draft).encode()
        self.assertEqual(rev, self.base)
        if name in ("ci/unit.py", "ci/inputs.lock"):
            return b"fixture"
        if name == "inputs/pin.json":
            return json.dumps(
                dict(
                    sourceSha256=sources.digest(b"interface"),
                    projectionPath="projection.json",
                    projectionSha256=sources.digest(b"{}"),
                )
            ).encode()
        if name == "projection.json":
            return b"{}"
        return self.files[name]

    def api(self, url, body=None):
        if url.endswith("/comments"):
            return [self.owner]
        if "?projectId=" in url:
            return self.rows
        if body:
            self.assertEqual(url, "companies/" + self.cfg["company"] + "/issues")
            row = dict(
                body,
                id=uid(),
                companyId=self.cfg["company"],
                identifier="SDV-7",
                createdByAgentId=self.cfg["agent"],
                originRunId=self.run["id"],
                originIssueId=self.cfg["chat"],
                workMode="standard",
            )
            self.rows.append(row)
            return row
        if url == "issues/" + self.cfg["chat"]:
            return self.chat
        if url == "projects/" + self.cfg["project"]:
            return self.project
        if url == "heartbeat-runs/" + self.run["id"]:
            return self.run
        self.assertEqual(url, "issues/" + self.rows[0]["id"])
        return self.rows[0]

    def catalog(self):
        return sources.catalog(self.profile, self.host, self.cfg, self.draft, self.project)

    def test_second_project_from_mcp_to_reviewed_scope(self):
        path = self.root / "tool"
        self.enterContext(patch.object(feature.catalogs, "refresh", return_value=self.catalog()))
        write(path / "binding.json", self.cfg)
        write(self.root / "sdv-coordinator/evidence.json", dict(draft=self.draft))
        self.enterContext(patch.object(feature, "HERE", path))
        self.enterContext(patch.dict(os.environ, PAPERCLIP_RUN_ID=self.run["id"]))
        context = SimpleNamespace(api=self.api, authorize=Mock())
        tools = feature.tools(self.cfg)
        self.assertEqual(
            [t["name"] for t in tools], ["feature_progress", "delegate_project_change"]
        )
        self.assertEqual(
            tools[0]["inputSchema"]["properties"]["inspectComponent"]["enum"], ["Meter"]
        )
        data = feature.execute(context, feature.STATUS, dict(inspectComponent="Meter"))
        self.assertIn("2:     return n", data["modules"]["logic"])
        with self.assertRaises(ValueError):
            feature.execute(context, "delegate_vision_feature", {})
        for repeat in [False, True]:
            self.assertEqual(feature.execute(context, change.TOOL, self.args)["reused"], repeat)
        self.assertEqual(len(self.rows), 1)
        self.run["status"] = "succeeded"
        board = SimpleNamespace(
            user=self.cfg["owner"], call=lambda url: self.api(url.removeprefix("/api/"))
        )
        request = delivery.verified(
            lambda b, r: self.run,
            board,
            self.cfg,
            self.draft,
            self.project,
            self.rows[0],
        )
        pins, files = sources.sources(self.host, self.cfg, self.draft, self.project, "Meter")
        allow = Mock()
        lead = delivery.brief(self.rows[0], self.draft, request, pins, files, allow)
        selected = scope.registration(
            self.cfg,
            uid(),
            request,
            pins,
            files,
            dict(decision="pass", role="lead", agent=self.cfg["lead"]),
        )
        self.assertEqual(
            selected["files"],
            [
                "source/gauge/logic.py",
                "checks/test_fix_the_meter_scale.py",
                "notes/fix-the-meter-scale.md",
            ],
        )
        self.assertEqual(selected["files"], lead["proposedScope"]["files"])
        allow.assert_called_once_with(pins, selected["files"])
        self.assertEqual(selected["anchor"], "    return n")
        self.assertEqual(selected["limit"], "draft")
        self.assertNotRegex(json.dumps(lead).lower(), r"\bvision|assessment|perception")
        self.assertEqual(set(lead["trace"]), set(self.draft))

    def test_completion_cannot_substitute_repository_log_or_profile(self):
        uid1 = uid()
        prefix = "/SDV/issues/SDV-7#document-verification-"
        head = "f" * 40
        comment = dict(
            body="Meter worker · Verified "
            + head
            + " · [Draft PR](https://github.com/example/sample-meter/pull/42) · [Report]("
            + prefix
            + "report) · [Log]("
            + prefix
            + "log)",
            issueId=uid1,
            authorUserId=self.cfg["owner"],
        )
        path = "issues/" + uid1
        doc = path + "/documents/verification-"
        log = "Test\nRan 3 tests in 0.02s\n\nOK\n"
        run = dict(
            revision=head,
            tests=3,
            log=log,
            sha256=hashlib.sha256(log.encode()).hexdigest(),
        )
        rows = {
            path: dict(
                id=uid1,
                description=change.MARKER + " · Meter\n" + change.profile_marker(self.profile),
                identifier="SDV-7",
                companyId=self.cfg["company"],
                projectId=self.cfg["project"],
                projectWorkspaceId=self.cfg["workspace"],
                assigneeAgentId=self.cfg["lead"],
                createdByAgentId=self.cfg["agent"],
                status="done",
                originIssueId=self.cfg["chat"],
            ),
            path + "/comments": [comment],
            doc + "report": dict(
                body="## Verified candidate\n\n"
                + head
                + " on "
                + self.base
                + "\n[QA · Pass](qa) [REVIEWER · Pass](review)",
                latestRevisionId=uid(),
            ),
            doc + "log": dict(latestRevisionId=uid()),
        }

        def read():
            rows[doc + "log"]["body"] = (
                "~~~json\n"
                + json.dumps(
                    dict(
                        base=dict(revision=self.base),
                        candidate=run,
                        qa=dict(run, passed=True),
                    )
                )
                + "\n~~~"
            )
            return change.completion_result(rows.__getitem__, self.cfg, uid1)

        self.assertEqual(read()["revision"], head)
        for key, new in [
            ("example/sample-meter", "alexmaninblack/vision-pilot-services"),
            ("sample-meter", "sample-meter-other"),
            ("Meter worker", "Other worker"),
        ]:
            with patch.dict(comment, body=comment["body"].replace(key, new)):
                if key == "Meter worker":
                    self.assertIsNone(read())
                else:
                    with self.assertRaises(ValueError):
                        read()
        for bad in [dict(tests=10), dict(sha256="0" * 64), dict(revision="a" * 40)]:
            with patch.dict(run, bad), self.assertRaises(ValueError):
                read()
        rows[path]["description"] = change.MARKER + " · Meter"
        with self.assertRaises(ValueError):
            read()

    def test_deny_unavailable_backend_and_misbound_team_before_execution(self):
        write(self.root / "execution.json", self.cfg)
        board = SimpleNamespace(user=self.cfg["owner"])
        launch = Mock(return_value=4)
        with self.assertRaises(ValueError):
            delivery.tick(self.host, board, {"vision-aidlc": launch})
        launch.assert_not_called()
        self.assertEqual(delivery.tick(self.host, board, {"sample-offline": launch}), 4)
        launch.assert_called_once_with(self.host, board)
        for key in profiles.BINDINGS:
            with self.subTest(key=key), self.assertRaises(ValueError):
                profiles.registered(dict(self.cfg, **{key: uid()}))
        with self.assertRaises(ValueError):
            profiles.registration(self.profile, dict(self.cfg, reviewer=self.cfg["engineer"]))
        write(
            profiles.REGISTRATION,
            dict(self.record, profile=dict(self.profile, repository="example/unrelated")),
        )
        with self.assertRaises(ValueError):
            profiles.registered(self.cfg)
        profiles.REGISTRATION.unlink()
        with self.assertRaises(ValueError):
            profiles.registered(self.cfg)

    def test_reject_unknown_projects_components_paths_and_ambiguous_scopes(self):
        for name in ("", "unknown", "../../vision-pilot"):
            with self.assertRaises(ValueError):
                profiles.load(name)
        for field in (
            dict(schemaVersion=True),
            dict(verification=dict(self.profile["verification"], deliveryLimit="merge")),
            dict(verification=dict(self.profile["verification"], suite="source/gauge/start.py")),
            dict(branch="../trunk"),
            dict(sharedRoots=["source"]),
            dict(testRoot="SOURCE/Gauge"),
            dict(adapter="os.system"),
            dict(components={}),
            dict(specification="/other.json"),
            dict(repository="https://example/repo"),
            dict(roles=dict(self.profile["roles"], independentReviewer="engineer")),
            dict(
                components=dict(
                    self.profile["components"],
                    other=dict(entry="source/gauge/sub/x.py", references=[]),
                )
            ),
            dict(
                components={
                    "Other": dict(entry="other/main.py", references=["source/gauge/start.py"])
                }
            ),
            dict(command="untrusted"),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                profiles.validate(dict(self.profile, **field))
        with self.assertRaises(ValueError):
            json.loads('{"id":"meter","id":"other"}', object_pairs_hook=profiles.unique)
        with self.assertRaises(ValueError):
            sources.sources(self.host, self.cfg, self.draft, self.project, "Assessment")
        with self.assertRaises(ValueError):
            profiles.check_trace(profiles.load("vision-pilot"), self.draft)

    def test_stale_catalog_source_and_overlap_block_registration(self):
        catalog = self.catalog()
        for wrong in [dict(profile={}), dict(specification="bad"), dict(components={})]:
            with self.assertRaises(ValueError):
                change.catalog_component(self.profile, self.draft, dict(catalog, **wrong), "Meter")
        with (
            patch.dict(self.project["workspaces"][0], id=uid()),
            self.assertRaises(ValueError),
        ):
            self.catalog()
        with (
            patch.dict(
                self.project["workspaces"][0],
                repoUrl="https://github.com/example/misdirected.git",
            ),
            self.assertRaises(ValueError),
        ):
            self.catalog()
        with patch.dict(self.args, base=self.base, replyLanguage="English"):
            request = dict(
                brief=self.args,
                related=dict(component="Meter", requirements=["M-RQ-1"]),
                text=self.owner["body"],
            )
            pins, files = sources.sources(self.host, self.cfg, self.draft, self.project, "Meter")
            for bad in [
                dict(profile={}),
                dict(existing=["notes/fix-the-meter-scale.md"]),
                dict(openWork=[dict(files=["checks/test_fix_the_meter_scale.py"])]),
                dict(openWork=[dict(files=["source/gauge/logic.py"])]),
                dict(entry="source/unknown/main.py"),
            ]:
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    scope.proposal(request, dict(pins, **bad), files)
        self.contract.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.catalog()
        self.contract.write_bytes(b"interface")
        write(self.snapshot, dict(document=dict(draft={})))
        with self.assertRaises(ValueError):
            self.catalog()

    def test_only_the_obsolete_entry_is_removed(self):
        old = """[mcp_servers.sdv_feature]
enabled_tools = ["delegate_vision_feature", "feature_progress", "delegate_project_change"]
[mcp_servers.sdv_feature.tools.delegate_vision_feature]
approval_mode = "approve"
[mcp_servers.sdv_feature.tools.feature_progress]
approval_mode = "approve"
[mcp_servers.sdv_feature.tools.delegate_project_change]
approval_mode = "approve"
[mcp_servers.other]
enabled_tools = ["keep"]
"""
        new = installer.tool_config(old)
        self.assertEqual(installer.tool_config(new), new)
        self.assertNotIn("delegate_vision_feature", new)
        self.assertEqual(old.split("[mcp_servers.other]")[1], new.split("[mcp_servers.other]")[1])
        with self.assertRaises(ValueError):
            installer.tool_config(old.replace('"feature_progress"', '"unrelated"'))

    def test_reference_registration_has_six_roles_and_independent_qa(self):
        profile = installer.host_profile("vision-pilot")
        roles = profiles.roster(profile, self.cfg)
        self.assertEqual(len(roles), 6)
        self.assertEqual(
            len(
                {
                    roles[k]
                    for k in (
                        "softwareEngineer",
                        "verificationEngineer",
                        "independentReviewer",
                    )
                }
            ),
            3,
        )
        self.assertEqual(sorted(profile["components"]), ["Assessment", "Perception"])
        with (
            patch.object(profiles, "load", return_value=self.profile),
            self.assertRaises(ValueError),
        ):
            installer.host_profile("sample-meter")

    def test_isolated_mcp_tool_package(self):
        tool = self.root / "agent-tools/vision-feature"
        context = tool.parent / "sdv-coordinator"
        context.mkdir(parents=True)
        write(tool / "project-registration.json", self.record)
        write(tool / "binding.json", self.cfg)
        for name in installer.TOOL_MODULES:
            (tool / name).write_bytes((installer.HERE / name).read_bytes())
        entry = tool / "feature.py"
        entry.write_bytes((installer.HERE / "project_feature.py").read_bytes())
        (context / "context.py").write_text(
            "import json\n"
            "def dispatch(msg): raise AssertionError('Unexpected call')\n"
            "def main(): print(json.dumps(dispatch({'method': 'tools/list'})))\n"
        )
        output = subprocess.check_output(
            [sys.executable, "-I", "-B", str(entry)], cwd=self.root, env={}, timeout=10
        )
        tools = json.loads(output)["tools"]
        self.assertEqual(tools, feature.tools(self.cfg))
        self.assertNotIn("delegate_vision_feature", str(tools))

    def test_isolated_assignment_with_distinct_primary_source(self):
        source = self.project["workspaces"][0]
        agent = dict(source, isPrimary=False, repoUrl=None, repoRef=None)
        source["id"] = uid()
        self.project["workspaces"].append(agent)
        pins, _ = sources.sources(self.host, self.cfg, self.draft, self.project, "Meter")
        self.assertEqual(pins["sourceWorkspace"], source["id"])
        for row, fields in [
            (source, dict(repoRef="other")),
            (source, dict(companyId=uid())),
            (agent, dict(isPrimary=True)),
            (agent, dict(repoUrl="https://github.com/wrong/repo.git")),
            (agent, dict(projectId=uid())),
        ]:
            with patch.dict(row, fields), self.assertRaises(ValueError):
                self.catalog()

    def test_retired_instructions_and_commands(self):
        suffix = "## Project changes in Auto\n\nUse the registered route.\n"
        old = "# Owner\n\n## Enrolled local feature requests\n\ndelegate_vision_feature\n\n## Keep\n\nReview.\n"
        old += " Review independently. The paused Native Codex Test is experimental. Keep this.\n"
        new = installer.render_instructions(old, suffix)
        self.assertIn("Review independently. Keep this.", new)
        self.assertNotIn("Native Codex Test", new)
        self.assertIn("## Keep", new)
        self.assertNotIn("delegate_vision_feature", new)
        self.assertEqual(installer.render_instructions(new, suffix), new)

    def test_retire_completed_registered_recheck_only(self):
        key = "deployment/vision-delivery/recheck.json"
        path = self.root / key
        folder = "coordinator/SDV-AUTONOMY-007/run"
        write(path, dict(folder=folder))
        manifest = {key: hashlib.sha256(path.read_bytes()).hexdigest()}
        self.assertEqual(installer.retired_routes(self.root, manifest), {})
        receipt = self.root / "evidence" / folder / "completed.json"
        write(
            receipt,
            dict(
                task="SDV-66", delivery=dict(comment=uid()), links=dict(Task="/SDV/issues/SDV-66")
            ),
        )
        self.assertEqual(installer.retired_routes(self.root, manifest), {path: path.read_bytes()})
        self.assertTrue(receipt.is_file())
        with self.assertRaises(ValueError):
            installer.retired_routes(self.root, {})
        write(path, dict(folder="other/run"))
        self.assertEqual(
            installer.retired_routes(
                self.root, {key: hashlib.sha256(path.read_bytes()).hexdigest()}
            ),
            {},
        )
