# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Replay authenticated coordinator and host boundaries with no live services."""

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ENG = Path(__file__).resolve().parents[1] / "scripts/engineering"
with patch.object(sys, "path", [str(ENG), str(Path(__file__).resolve().parent), *sys.path]):
    import test_project_change as fixture
    import install_project_change as installer
    import project_candidate as candidate
    import project_change as change
    import project_delegated as delegated
    import project_delivery as delivery
    import project_feature as feature
    import project_intake as intake
    import project_profile as profiles
    import project_sources as sources
    import project_transfer as transfer
    import verify_intake as rehearsal


DIAGNOSTIC = "Добавь диагностику доступности теневого плана."
DRAFT = " Подготовь черновой PR с офлайн-проверками."


def specification():
    draft = dict(requirements=[], useCases=[], design=[], testCases=[])
    for n in range(1, 9):
        # Deliberately use a different suffix for every linked card.
        link = str(10 - n)
        draft["requirements"].append(
            dict(
                id=f"VP-RQ-{n:02d}",
                component="Perception" if n < 3 else "Assessment",
                title="Behavior " + str(n),
                contract={"result": "Check the output."},
                useCases=["Use" + link],
                design=["Design" + link],
                testCase="Test" + link,
            )
        )
        for key, prefix in (("useCases", "Use"), ("design", "Design"), ("testCases", "Test")):
            draft[key].append({"id": prefix + link})
    return draft


class CoordinatorIntake(unittest.TestCase):
    def setUp(self):
        case = self.case = fixture.Handoff()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.draft = specification()
        self.profile = case.profile
        self.root = profiles.REGISTRATION.parent
        self.enterContext(patch.object(feature, "HERE", self.root / "tool"))
        self.enterContext(patch.dict(os.environ, PAPERCLIP_RUN_ID=case.run["id"]))
        feature.HERE.mkdir()
        (self.root / "sdv-coordinator").mkdir()
        (self.root / "sdv-coordinator/evidence.json").write_text(json.dumps({"draft": case.draft}))
        (feature.HERE / "binding.json").write_text(json.dumps(case.cfg))
        self.files = {}
        self.pins = {}
        components = {}
        for name, spec in case.profile["components"].items():
            entry = Path(spec["entry"])
            files = {
                str(entry.with_name(stem + ".py")): "def check():\n    return True\n"
                for stem in ("__main__", "core", "runtime", "preprocessing", "pipeline")
            }
            files.update({name: "# Registered source\n" for name in spec["references"]})
            files["tests/fixtures.py"] = "# Offline fixtures\n"
            files["common/vision_common/protocol.py"] = "# Input validation\n"
            pins = dict(
                profile=profiles.identity(case.profile),
                main="a" * 40,
                spec="b" * 40,
                existing=list(files),
                entry=str(entry),
                openWork=[],
                files={k: hashlib.sha256(v.encode()).hexdigest() for k, v in files.items()},
            )
            components[name] = intake.catalog_entry(pins, files, case.profile)
            self.pins[name], self.files[name] = pins, files
        self.catalog = dict(
            profile=profiles.identity(case.profile),
            specification=profiles.digest(case.draft),
            components=components,
        )
        self.context = SimpleNamespace(
            api=self.api,
            authorize=runpy.run_path(str(ENG / "paperclip/sdv-coordinator/context.py"))[
                "authorize"
            ],
        )
        self.args = dict(
            title="Check plan availability",
            outcome="Report the plan state.",
            acceptance="Distinguish a missing plan from an available one.",
            constraints="Preserve the offline contract.",
        )
        case.msg["body"] = DIAGNOSTIC

    def api(self, route, body=None):
        c = self.case
        routes = {
            "heartbeat-runs/" + c.run["id"]: c.run,
            "projects/" + c.cfg["project"]: c.project,
            "issues/" + c.cfg["chat"]: c.chat,
        }
        return routes[route] if route in routes else c.api(route, body)

    def call(self, name, **args):
        with patch.object(feature.catalogs, "refresh", return_value=self.catalog):
            return feature.execute(self.context, name, args)

    def preview(self, text=None, **extra):
        if text:
            self.case.msg["body"] = text
        return self.call(feature.STATUS, analyzeRequest=True, **extra)

    def send(self, result, **extra):
        return self.call(change.TOOL, **self.args, analysisId=result["analysisId"], **extra)

    def verify(self):
        c = self.case
        board = SimpleNamespace(
            user=c.cfg["owner"], call=lambda url: self.api(url.removeprefix("/api/"))
        )
        return delivery.verified(
            lambda b, uid: dict(c.run, status="succeeded"),
            board,
            c.cfg,
            c.draft,
            c.project,
            c.rows[0],
        )

    def brief(self, request):
        name = request["related"]["component"]
        return delivery.brief(
            self.case.rows[0],
            self.case.draft,
            request,
            self.pins[name],
            self.files[name],
            candidate.allowed,
        )

    def test_packaged_coordinator_tool_reads_only_bound_inputs(self):
        # Run the production MCP entry point and authorization with a fixture-only HTTP boundary.
        expected = self.preview()
        tool = feature.HERE
        c = self.case
        (tool / "project-registration.json").write_bytes(profiles.REGISTRATION.read_bytes())
        for name in installer.TOOL_MODULES:
            (tool / name).write_bytes((ENG / name).read_bytes())
        (tool / "feature.py").write_bytes((ENG / "project_feature.py").read_bytes())
        context = self.root / "sdv-coordinator"
        (context / "context.py").write_bytes(
            (ENG / "paperclip/sdv-coordinator/context.py").read_bytes()
        )
        routes = {
            "heartbeat-runs/" + c.run["id"]: c.run,
            "projects/" + c.cfg["project"]: c.project,
            "issues/" + c.cfg["chat"]: c.chat,
            "issues/" + c.cfg["chat"] + "/comments": c.messages,
        }
        (context / "fixture.json").write_text(json.dumps(routes))
        with (context / "context.py").open("a") as stream:
            stream.write(
                "\ndef api(route):\n    return json.loads(Path(__file__).with_name('fixture.json').read_bytes())[route]\n"
            )
        msg = dict(
            jsonrpc="2.0",
            id=1,
            method="tools/call",
            params=dict(name=feature.STATUS, arguments={"analyzeRequest": True}),
        )
        host, board = self.exchange()
        tool = feature.HERE
        stop = threading.Event()

        def poll():
            while not stop.wait(0.02):
                feature.catalogs.serve(host, board, c.cfg, self.profile)

        with patch.object(sources, "catalog", return_value=self.catalog) as collect:
            worker = threading.Thread(target=poll)
            worker.start()
            try:
                output = subprocess.check_output(
                    [sys.executable, "-IB", str(tool / "feature.py")],
                    cwd=self.root,
                    env={"PAPERCLIP_RUN_ID": c.run["id"]},
                    input=(json.dumps(msg) + "\n").encode(),
                    timeout=10,
                )
            finally:
                stop.set()
                worker.join()
            collect.assert_called_once()
            self.assertFalse(list(tool.glob("catalog-*")))
        result = json.loads(output)["result"]
        self.assertEqual(json.loads(result["content"][0]["text"]), expected)

    def exchange(self):
        agent = self.root / "paperclip/agent-tools"
        agent.mkdir(parents=True)
        feature.HERE.rename(agent / "vision-feature")
        (self.root / "sdv-coordinator").rename(agent / "sdv-coordinator")
        feature.HERE = agent / "vision-feature"
        host = SimpleNamespace(ROOT=self.root, audit=lambda *args: None)
        board = SimpleNamespace(
            user=self.case.cfg["owner"], call=lambda url: self.api(url.removeprefix("/api/"))
        )
        return host, board

    def test_refresh_is_bound_to_the_run_and_cannot_reuse_stale_catalogs(self):
        c = self.case
        host, board = self.exchange()

        def answer(_):
            feature.catalogs.serve(host, board, c.cfg, self.profile)

        with (
            patch.object(feature.catalogs.time, "sleep", answer),
            patch.object(
                sources, "catalog", side_effect=[self.catalog, ValueError("unavailable")]
            ) as build,
        ):

            def tool():
                return feature.catalogs.refresh(feature.HERE, c.run, c.msg)

            self.assertEqual(tool(), self.catalog)
            with self.assertRaisesRegex(ValueError, "refresh failed"):
                tool()
            with (
                patch.dict(c.run, status="succeeded"),
                self.assertRaisesRegex(ValueError, "refresh failed"),
            ):
                tool()
            self.assertEqual(build.call_count, 2)
            self.assertFalse(list(feature.HERE.glob("catalog-*")))

    def test_maintenance_observes_the_independent_driver_lock(self):
        (self.root / "evidence/coordinator").mkdir(parents=True)
        with installer.idle_transfer(self.root):
            with self.assertRaisesRegex(ValueError, "isolated project handoff"):
                installer.idle_transfer(self.root)
        with installer.idle_transfer(self.root) as free:
            self.assertFalse(free.closed)

    def test_analysis_only_stays_within_scope(self):
        res = self.preview()
        self.assertEqual(res["route"], "requirements-analysis")
        self.assertEqual(res["trace"]["testCases"], ["Test5"])
        self.assertEqual(res["contracts"][0]["contract"]["result"], "Check the output.")
        self.assertEqual(self.case.rows, [])
        self.assertEqual(self.send(res)["scope"], change.SCOPE)
        req = self.verify()
        self.assertFalse(intake.transfer(req))
        self.assertFalse(delegated.bind(None, None, None, None, None, req, None, None))
        self.assertNotIn("proposedScope", self.brief(req))
        self.assertNotIn(DIAGNOSTIC, self.case.rows[0]["description"])

    def test_offline_draft_replay_and_transfer(self):
        result = self.preview("Vision Pilot: " + DIAGNOSTIC + DRAFT)
        self.assertEqual(result["route"], "native-then-delegated")
        self.assertEqual(result["trace"]["design"], ["Design5"])
        self.assertEqual(self.send(result)["scope"], change.TRANSFER)
        self.assertTrue(self.send(result)["reused"])
        self.assertEqual(len(self.case.rows), 1)
        request = self.verify()
        self.assertEqual(request["brief"]["replyLanguage"], "Russian")
        self.assertTrue(intake.transfer(request))
        brief = self.brief(request)
        self.assertEqual(brief["coordinatorAnalysis"]["analysisId"], result["analysisId"])
        selected = transfer.proposal(self.pins["Assessment"], request["text"], request)
        self.assertEqual(
            selected["files"],
            [
                "apps/assessment/vision_assessment/plan_status.py",
                "tests/test_plan_status.py",
                "docs/plan-status.md",
            ],
        )
        self.assertNotIn("dco", selected)
        request["related"]["requirements"] = ["VP-RQ-06"]
        with self.assertRaises(ValueError):
            transfer.proposal(self.pins["Assessment"], request["text"], request)

    def test_scene_completeness_diagnostic_has_its_own_scope(self):
        request = (
            "Добавь в Vision Pilot Assessment отдельную офлайн-диагностику полноты оценки сцены. "
            "Учитывай одновременно path.valid и lead.valid. Открой черновой PR после DCO."
        )
        result = self.preview(request)
        self.assertEqual(result["route"], "native-then-delegated")
        self.assertEqual(result["trace"]["requirements"], ["VP-RQ-04"])
        self.assertEqual(result["trace"]["component"], "Assessment")
        self.assertEqual(
            result["proposedFiles"],
            [
                "apps/assessment/vision_assessment/scene_completeness_diagnostic.py",
                "tests/test_scene_completeness_diagnostic.py",
                "docs/scene-completeness-diagnostic.md",
            ],
        )
        self.assertEqual(
            intake.topics(self.profile, "Scene estimate completeness"), ["scene completeness"]
        )
        for topic, stem in (("path estimate", "path_status"), ("lead estimate", "lead_status")):
            self.assertEqual(intake.helper_stem(self.profile, topic, "offline diagnostic"), stem)

    def test_formatted_change_preserves_owner_text_and_reuses_one_assignment(self):
        body = (
            "**Добавь** в Vision Pilot Assessment отдельную офлайн-диагностику полноты "
            "оценки сцены по одному сохранённому результату. По флагам `path.valid` "
            "и `lead.valid` верни `BOTH`, `PATH_ONLY`, `LEAD_ONLY` или `NEITHER`.\n\n"
            "После DCO открой **черновой PR**. Ответь в чате на **английском**. "
            "Стенд и деплой не трогай."
        )
        plain = self.preview(body.replace("`", "").replace("**", ""))
        preview = self.preview(body)
        self.assertEqual(preview["route"], "native-then-delegated")
        for field in ("route", "trace", "topics", "proposedFiles"):
            self.assertEqual(preview[field], plain[field])
        self.assertNotEqual(plain["analysisId"], preview["analysisId"])
        with self.assertRaises(ValueError):
            self.send(plain)
        self.assertFalse(self.case.rows)
        self.assertEqual(self.send(preview)["scope"], change.TRANSFER)
        self.assertTrue(self.send(preview)["reused"])
        self.assertEqual(len(self.case.rows), 1)
        request = self.verify()
        self.assertEqual(request["text"], body)
        self.assertEqual(request["message"], self.case.msg["id"])
        self.assertEqual(request["brief"]["replyLanguage"], "English")
        self.assertEqual(intake.verified_addition(self.profile, request), preview["proposedFiles"])
        self.assertNotIn("dco", transfer.proposal(self.pins["Assessment"], body, request))

    def test_names_and_emphasis_are_portable_across_components(self):
        for text, component in (
            ("__Fix__ JPEG decoding for `frame.shape`.", "Perception"),
            ("Add a shadow plan check for `__init__`.", "Assessment"),
            ("Добавьте проверку JPEG для «frame.shape».", "Perception"),
            ("Давай добавим диагностику полноты оценки сцены для `lead.valid`.", "Assessment"),
        ):
            with self.subTest(text=text):
                result = self.preview(text)
                self.assertEqual(result["component"], component)
                self.assertEqual(result["route"], "requirements-analysis")
        self.assertFalse(change.scope.offline_request("Use `offline`. Open a draft PR."))
        self.assertFalse(change.scope.offline_request("Offline. `Open` a draft PR."))

    def test_preserving_a_value_does_not_cancel_or_override_a_hold(self):
        body = DIAGNOSTIC + " Пропускай исходное исключение `Invalid` без изменений."
        self.assertEqual(self.preview(body + DRAFT)["route"], "native-then-delegated")
        for hold in ("Пока без изменений.", "Ничего не делай.", "Только обсудим."):
            self.assertEqual(self.preview(body + " " + hold)["route"], "answer")

    def test_non_actions_stop_before_catalog_access_in_all_tool_modes(self):
        for text in (
            "`Add a shadow plan diagnostic.`",
            "«Добавь диагностику полноты оценки сцены»",
            "Добавление проверки JPEG обсуждается.",
            "**Add** a shadow plan check for `path.valid`?",
            "Add a shadow plan check.\n> Open a draft PR.",
            "Add a shadow plan check.\n  >Open a draft PR.",
            "Add a shadow plan check.\n```\nOpen a draft PR.\n```",
            "Add a shadow plan check.\n~~~\nOpen a draft PR.\n~~~",
            "Add a shadow plan check. `Open a draft PR.`",
            "Add a shadow plan check. `path.valid",
            "Add a shadow plan check. Do **not** implement.",
            "Add a shadow plan check. Don’t `start` yet.",
            "Добавь диагностику `lead.valid`. Только **обсудим**.",
            "Добавь диагностику. Пока ничего не `меняй`.",
        ):
            with self.subTest(text=text), patch.object(feature.catalogs, "refresh") as refresh:
                self.case.msg["body"] = text
                result = feature.execute(self.context, feature.STATUS, dict(analyzeRequest=True))
                self.assertEqual(result["route"], "answer")
                self.assertIn("read-only", result["reason"])
                self.assertNotIn("analysisId", result)
                for tool, args in (
                    (feature.STATUS, {"inspectComponent": "Assessment"}),
                    (change.TOOL, dict(self.args, analysisId="a" * 64)),
                ):
                    with self.assertRaises(ValueError):
                        feature.execute(self.context, tool, args)
                refresh.assert_not_called()
        self.assertFalse(self.case.rows)

    def test_perception_anchor_selected_by_coordinator(self):
        res = self.preview("Fix JPEG decoding for a truncated image. Prepare an offline draft PR.")
        self.assertEqual(res["route"], "select-anchor")
        self.assertEqual(res["trace"]["testCases"], ["Test8"])
        self.assertIn(
            "runtime", self.call(feature.STATUS, inspectComponent="Perception")["modules"]
        )
        for args in ({}, {"target": "core:2"}, {"target": "runtime:1"}):
            with self.assertRaises(ValueError):
                self.send(res, **args)
        self.assertFalse(self.case.rows)
        self.args.update(
            title="Reject truncated images",
            outcome="Reject a truncated image.",
            acceptance="Reject invalid JPEG and keep valid frames.",
        )
        self.send(res, target="runtime:2")
        request = self.verify()
        self.assertFalse(intake.transfer(request))
        self.assertEqual(self.brief(request)["proposedScope"]["target"], "runtime:2")

    def test_no_delegation_on_conflict_or_information_request(self):
        for text, route in (
            ("What happens during JPEG decoding?", "answer"),
            ("Добавь диагностику JPEG. Ничего не меняй.", "answer"),
            ("Show the current JPEG decoder behavior.", "answer"),
            ("Improve the user experience.", "clarify"),
            ("Fix JPEG and duplicate results.", "system-review"),
            ("Improve elapsed time and tracking reset.", "impact-review"),
            ("Add shadow plan status. Skip DCO.", "contract-review"),
            ("Add shadow plan diagnostics and deploy.", "contract-review"),
            ("Add shadow plan status on the bench.", "contract-review"),
        ):
            with self.subTest(text=text):
                result = self.preview(text)
                self.assertEqual(result["route"], route)
                self.assertNotIn("analysisId", result)
                with self.assertRaises(ValueError):
                    self.send(dict(analysisId="a" * 64))
        self.assertFalse(self.case.rows)

    def test_system_review_retains_both_traces_without_a_write(self):
        plan = self.preview("Fix JPEG and duplicate results.")
        self.assertEqual(plan["route"], "system-review")
        self.assertEqual([t["component"] for t in plan["traces"]], ["Perception", "Assessment"])
        self.assertEqual([t["id"] for t in plan["contracts"]], ["VP-RQ-02", "VP-RQ-06"])
        self.assertNotIn("analysisId", plan)
        self.assertFalse(self.case.rows)

    def test_open_work_and_existing_files(self):
        item = self.catalog["components"]["Assessment"]
        item["openWork"].append(dict(files=["tests/test_path_status.py"], number=12))
        res = self.preview("Я хочу, чтобы была видна доступность оценки траектории.")
        self.assertEqual(res["route"], "reconcile")
        self.assertTrue(res["links"][0].endswith("/pull/12"))
        self.assertNotIn("analysisId", res)
        item["existing"].append("docs/PLAN-status.md")
        self.assertEqual(self.preview(DIAGNOSTIC + DRAFT)["route"], "reconcile")

    def test_semantic_suggestion_never_grants_delivery(self):
        text = "Improve the check for the proposed maneuver. Open a draft PR. Offline only."
        self.assertEqual(self.preview(text)["route"], "clarify")
        res = self.preview(interpretation="shadow plan")
        self.assertEqual(res["route"], "requirements-analysis")
        with self.assertRaises(ValueError):
            self.send(res)
        self.send(res, interpretation="shadow plan")
        self.assertFalse(intake.transfer(self.verify()))
        for body, suggestion in ((DIAGNOSTIC, "lead estimate"), (text, "custom module")):
            with self.assertRaises(ValueError):
                self.preview(body, interpretation=suggestion)

    def test_no_grant_by_implication(self):
        for boundary in (
            " Do not open a draft PR. Offline only.",
            " Open a draft PR.",
            " Offline only. Open a draft PR. No publication.",
            " Не публикуй PR.",
        ):
            self.assertEqual(self.preview(DIAGNOSTIC + boundary)["route"], "requirements-analysis")

    def test_reject_bypass_and_wrong_actor(self):
        result = self.preview()
        with self.assertRaises(ValueError):
            self.call(change.TOOL, **self.args, requirements=result["requirements"])
        with self.assertRaises(ValueError):
            self.send(result, requirements=["VP-RQ-04"])
        self.case.msg["authorAgentId"] = fixture.uid()
        with self.assertRaises(ValueError):
            self.preview()
        self.assertFalse(self.case.rows)

    def test_stale_analysis_and_edited_card(self):
        result = self.preview()
        self.case.msg["body"] += DRAFT
        with self.assertRaises(ValueError):
            self.send(result)
        result = self.preview()
        self.catalog["components"]["Assessment"]["base"] = "f" * 40
        with self.assertRaises(ValueError):
            self.send(result)
        self.assertFalse(self.case.rows)
        self.catalog["components"]["Assessment"]["base"] = "a" * 40
        self.send(result)
        row = self.case.rows[0]
        row["description"] = row["description"].replace("plan_status.py", "overridden.py")
        with self.assertRaises(ValueError):
            self.verify()

    def test_fresh_host_rejects_changed_git_and_competing_pr(self):
        self.send(self.preview(DIAGNOSTIC + DRAFT))
        request = self.verify()
        pins = self.pins["Assessment"]
        for key, value in (
            ("spec", "c" * 40),
            ("main", "e" * 40),
            ("openWork", [dict(number=99, files=["docs/plan-status.md"])]),
        ):
            with (
                self.subTest(key=key),
                patch.dict(pins, {key: value}),
                self.assertRaises(ValueError),
            ):
                self.brief(request)

    def test_profile_and_specification_must_agree(self):
        bad = deepcopy(self.profile)
        bad["intake"]["shadow plan"]["diagnostic"] = "../outside"
        with self.assertRaises(ValueError):
            profiles.validate(bad)
        bad = deepcopy(self.profile)
        del bad["intake"]["elapsed time"]
        with self.assertRaises(ValueError):
            intake.outline(bad, self.case.draft, DIAGNOSTIC)
        self.catalog["specification"] = "c" * 64
        with self.assertRaises(ValueError):
            self.preview()

    def overlap(self):
        pins = self.pins["Assessment"]
        ref = "apps/assessment/vision_assessment/core.py"
        other = "tests/test_other.py"
        row = dict(number=72, base=pins["main"], head="d" * 40, files=[ref, other])
        pins["openWork"] = [row]
        diff = "@@ -1 +1 @@\n-old\n+new"
        files = [
            dict(filename=f, status="modified", patch=diff, additions=1, deletions=1)
            for f in row["files"]
        ]
        with patch.object(sources, "compare", return_value=files):
            pins["comparisons"] = sources.comparisons(
                self.profile, pins["entry"], pins["main"], [row]
            )
        data = intake.catalog_entry(pins, self.files["Assessment"], self.profile)
        self.catalog["components"]["Assessment"] = data
        self.args.update(
            title="Count messages until tracking resumes",
            outcome="Measure time to the first usable message.",
            acceptance="Count the initial message and report incomplete recovery at the end of the session.",
            constraints="PR #72 changes validation. This diagnostic only reads offline messages.",
        )
        text = "Добавь отдельную офлайн-диагностику восстановления после разрыва." + DRAFT
        return text, row, data, files

    def test_rehearsal_checks_large_read_only_comparisons_by_page(self):
        text, row, data, _ = self.overlap()
        draft = deepcopy(self.case.draft)
        contract = next(r for r in draft["requirements"] if r["id"] == "VP-RQ-07")
        card = next(t for t in draft["testCases"] if t["id"] == contract["testCase"])
        card["id"] = contract["testCase"] = "VP-TC-07"
        self.catalog["specification"] = profiles.digest(draft)
        patches = data["comparisons"]["72"]["patches"]
        for pages in (5, intake.MAX_PAGES - 1, intake.MAX_PAGES):
            # The other changed file needs one more page.
            patches[row["files"][1]] = "a" * (pages * intake.PAGE_CHARS)
            with self.subTest(pages=pages), patch("builtins.print"):
                rehearsal.preview(
                    self.profile, draft, self.catalog, "Separate offline diagnostic", text, 7
                )
        self.assertFalse(self.case.rows)

    def test_paged_comparison_requires_every_pinned_part_for_delegation(self):
        text, row, data, files = self.overlap()
        row["files"].insert(0, "README.md")
        files.insert(0, dict(files[0], filename="README.md"))
        patch_text = "@@ -0,0 +1,1 @@\n+" + "a" * 44915
        files[-1].update(patch=patch_text, additions=1, deletions=0, status="added")
        with patch.object(sources, "compare", return_value=files):
            comparison = sources.comparison(self.profile, row["base"], row)
        self.assertIsNotNone(comparison)
        data["comparisons"]["72"] = comparison
        self.pins["Assessment"]["comparisons"]["72"] = comparison
        plan = self.preview(text)
        self.assertNotIn("patches", plan["reviewedReferences"][0])
        indices = plan["comparisonPages"]
        self.assertGreater(len(indices), 3)

        def part(i):
            return self.call(feature.STATUS, analysisId=plan["analysisId"], comparisonPage=i)

        with self.assertRaises(ValueError):
            part(0)
        pages = [part(i)["content"] for i in indices[:-1]]
        with self.assertRaisesRegex(ValueError, "every comparisonPage"):
            self.send(plan)
        self.assertEqual(pages[0], part(1)["content"])
        pages.append(part(indices[-1])["content"])
        for path, body in comparison["patches"].items():
            self.assertEqual("".join(p["patch"] for p in pages if p["path"] == path), body)
        with patch.dict(row, head="b" * 40), self.assertRaises(ValueError):
            self.send(plan)
        self.assertFalse(self.case.rows)
        self.send(plan)
        brief = self.brief(self.verify())
        self.assertEqual(brief["pages"], pages)
        self.assertEqual(
            brief["coordinatorAnalysis"]["reviewedReferences"], plan["reviewedReferences"]
        )

    def test_reference_comparison_precedes_independent_lead_review(self):
        text, row, data, files = self.overlap()
        plan = self.preview(text)
        self.assertEqual(plan["route"], "native-then-delegated")
        self.assertEqual(plan["relatedPullRequests"], [72])
        self.assertEqual(plan["reviewedReferences"][0]["head"], row["head"])
        self.assertTrue(set(row["files"]).isdisjoint(plan["proposedFiles"]))
        self.assertFalse(self.send(plan)["reused"])
        self.assertTrue(self.send(plan)["reused"])
        request = self.verify()
        brief = self.brief(request)
        self.assertEqual(
            brief["coordinatorAnalysis"]["reviewedReferences"], plan["reviewedReferences"]
        )
        self.assertIn("Independently", brief["reviewInstructions"])
        proposal = transfer.proposal(self.pins["Assessment"], text, request)
        self.assertEqual(proposal["files"], plan["proposedFiles"])
        self.assertNotIn("dco", proposal)
        self.assertEqual(len(self.case.rows), 1)

    def test_review_packet_keeps_component_sources_separate_from_writes(self):
        text, _, _, _ = self.overlap()
        self.send(self.preview(text))
        request = self.verify()
        pins, files = self.pins["Assessment"], self.files["Assessment"]
        selected = transfer.proposal(pins, text, request)
        direct = self.brief(request)["inspectionSources"]
        required = set(self.profile["components"]["Assessment"]["references"]) | set(direct)
        self.assertTrue(required.issubset(selected["references"]))
        self.assertTrue(required.isdisjoint(selected["files"]))
        missing = "common/vision_common/temporal.py"
        del pins["files"][missing]
        with self.assertRaisesRegex(ValueError, "Incomplete project reference"):
            transfer.proposal(pins, text, request)
        pins["files"][missing] = "0" * 64
        with self.assertRaisesRegex(ValueError, "Changed project reference"):
            transfer.references(SimpleNamespace(pins=pins, files=files), selected)

    def test_reference_review_cannot_grant_an_edit_or_missing_pr(self):
        text, row, data, files = self.overlap()
        plan = self.preview(text)
        for constraints in ("Preserve the offline contract.", "See PR #720 for the change."):
            with patch.dict(self.args, constraints=constraints), self.assertRaises(ValueError):
                self.send(plan)
        with self.assertRaises(ValueError):
            self.send(plan, target="core:2")
        with patch.dict(data, comparisons={}):
            self.assertNotIn("analysisId", self.preview(text))
        with patch.dict(row, head="e" * 40):
            self.assertNotIn("analysisId", self.preview(text))
        with patch.dict(data["comparisons"]["72"]["patches"], {row["files"][0]: "changed"}):
            with self.assertRaises(ValueError):
                self.send(plan)
        self.assertFalse(self.case.rows)
        self.assertEqual(
            self.preview("Fix tracking recovery after a capture gap." + DRAFT)["route"], "reconcile"
        )
        self.assertNotIn("analysisId", self.preview(text + " Change the schema."))
        data["openWork"].append(dict(number=93, files=[plan["proposedFiles"][1].upper()]))
        self.assertEqual(self.preview(text)["route"], "reconcile")

    def test_decline_partial_evidence_and_unrelated_paths(self):
        text, row, data, files = self.overlap()
        with patch.object(sources, "compare", return_value=files):
            for bad in (dict(additions=3), dict(patch=""), dict(status="renamed")):
                with patch.dict(files[0], bad):
                    self.assertIsNone(sources.comparison(self.profile, row["base"], row))
            self.assertIsNone(
                sources.comparison(self.profile, row["base"], dict(row, files=["README.md"]))
            )
            self.assertIsNone(
                sources.comparison(self.profile, row["base"], dict(row, base="e" * 40))
            )

    def test_derive_standalone_module_from_another_registered_topic(self):
        text = "Add a standalone diagnostic for JPEG decoding. Prepare an offline draft PR."
        plan = self.preview(text)
        self.assertEqual(plan["component"], "Perception")
        self.assertTrue(plan["proposedFiles"][0].endswith("/jpeg_decoding_diagnostic.py"))
        self.assertEqual(
            self.preview("Fix JPEG decoding. Prepare an offline draft PR.")["route"],
            "select-anchor",
        )
        self.assertFalse(
            self.preview("Add a standalone diagnostic for JPEG decoding.")["proposedFiles"]
        )

    def test_registered_topic_label_is_an_explicit_signal(self):
        plan = self.preview(
            "Add a standalone diagnostic for tracking recovery. Prepare an offline draft PR."
        )
        self.assertEqual(plan["topics"], ["tracking recovery"])
        self.assertEqual(plan["requirements"], ["VP-RQ-07"])
        self.assertEqual(plan["route"], "native-then-delegated")
