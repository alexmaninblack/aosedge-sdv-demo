# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT

"""Acceptance tests for the deterministic documentation quality gate."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "scripts" / "docs-check"


class DocumentationCheckTests(unittest.TestCase):
    def run_check(self, root: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(CHECK), "--root", str(root)],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )

    def temporary_documentation(self) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        temporary = tempfile.TemporaryDirectory()
        workspace = Path(temporary.name)
        root = workspace / "aosedge-sdv-demo"
        root.mkdir()
        shutil.copy2(ROOT / ".gitignore", root / ".gitignore")
        shutil.copy2(ROOT / "README.md", root / "README.md")
        shutil.copy2(ROOT / "CONTRIBUTING.md", root / "CONTRIBUTING.md")
        shutil.copy2(ROOT / "THIRD_PARTY_NOTICES.md", root / "THIRD_PARTY_NOTICES.md")
        shutil.copy2(ROOT / "LICENSE", root / "LICENSE")
        shutil.copytree(ROOT / "workspace", root / "workspace")
        shutil.copy2(ROOT / "workspace" / "repositories.json", root / "workspace" / "repositories.json")
        shutil.copytree(ROOT / "contracts", root / "contracts")
        shutil.copytree(ROOT / "docs", root / "docs", ignore=shutil.ignore_patterns(".DS_Store"))
        for area in ("scripts", "components", "tests"):
            for source in (ROOT / area).rglob("*.md"):
                destination = root / source.relative_to(ROOT)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
        # Linked source files must exist even though this fixture only reads
        # documentation and never executes any of these tools or build recipes.
        for pattern in ("scripts/engineering/*.py", "tests/test_project_*.py", "tests/test_vision_*.py"):
            for source in ROOT.glob(pattern):
                destination = root / source.relative_to(ROOT)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
        for relative_path in (
            "scripts/engineering/profiles/vision-pilot.json",
            "scripts/engineering/paperclip/compose.yml.template",
            "scripts/engineering/paperclip/module-map.json",
            "scripts/engineering/paperclip/reference.json",
            "scripts/engineering/paperclip/runner.Dockerfile",
            "scripts/engineering/paperclip/runner.yml",
            "scripts/engineering/paperclip/team.json",
            "scripts/engineering/paperclip/codex-catalog/test.mjs",
            "lab", "scripts/prepare-macos.sh", "scripts/aosedge-sdv-lab.sh",
            "tests/upstream/cm-lock-harness/CMakeLists.txt",
            "tests/upstream/cm-lock-harness/probe.cpp",
            "tests/upstream/cm-lock-harness/run.py",
        ):
            destination = root / relative_path
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / relative_path, destination)
        shutil.copytree(
            ROOT / "apps", root / "apps",
            ignore=shutil.ignore_patterns(".DS_Store", ".venv", "node_modules", "build", "dist", "__pycache__", "*.egg-info"),
        )
        sibling_files = (
            ("carla-ego-runtime", "docs/carla-setup-macos.md"),
            ("carla-ego-runtime", "docs/standalone-fixtures.md"),
            ("carla-ego-runtime", "docs/brake-event-scenario.md"),
            ("carla-ego-runtime", "config/m6_2_town10hd_handover.json"),
            ("carla-ego-runtime", "docs/external-control-contract.md"),
            ("carla-ego-runtime", "docs/viss-profile.md"),
            ("carla-ego-runtime", "docs/telemetry-contract.md"),
            ("carla-ego-runtime", "config/brake_event_hybrid_town10hd.json"),
            ("carla-ego-runtime", "tests/brake_event_scenario_test.py"),
            ("carla-ego-runtime", "tests/external_control_protocol_test.py"),
            ("carla-ego-runtime", "tests/gnss_test.cpp"),
            ("carla-ego-runtime", "tests/m5_tools_test.py"),
            ("carla-ego-runtime", "tests/vehicle_state_test.cpp"),
            ("carla-ego-runtime", "tests/viss_protocol_test.cpp"),
            ("carla-ego-runtime", "tests/vss_projection_test.cpp"),
            ("aos-vehicle-platform", "docs/architecture.md"),
            (
                "aos-vehicle-platform",
                "contracts/vehicle-telemetry-profile/README.md",
            ),
            (
                "aos-vehicle-platform",
                "meta-aos-vehicle-platform/recipes-aos/aos-servicemanager/files/sm.cfg",
            ),
            ("brake-health-service", "docs/architecture.md"),
        )
        for repository, relative_path in sibling_files:
            source = ROOT.parent / repository / relative_path
            destination = workspace / repository / relative_path
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
        return temporary, root

    def test_current_documentation_passes(self) -> None:
        result = self.run_check(ROOT)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("Documentation quality gate: PASS", result.stdout)

    def test_historical_status_and_review_diaries_are_rejected(self) -> None:
        cases = (
            ("## Review Record for Version 0.12", "completed version-review diaries"),
            ("## Acceptance Record for Version 1.0", "completed version-review diaries"),
            ("Current implementation status (7 October 2026, Kit028 / Setup042):", "copied historical release status"),
            ("- D3 implementation snapshot (historical): `TARGET`", "historical D3 implementation snapshots"),
            ("Google Drive holds reviewed developer inputs.", "source-owned catalogs"),
            ("The next new candidate is `1.2.0-rc.1`.", "source-owned catalogs"),
        )
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = root / "contracts" / "release-reproduction" / "README.md"
        clean = target.read_text(encoding="utf-8")
        for extra, diagnostic in cases:
            with self.subTest(extra=extra):
                target.write_text(clean + "\n" + extra + "\n", encoding="utf-8")
                result = self.run_check(root)
                self.assertNotEqual(0, result.returncode)
                self.assertIn(diagnostic, result.stderr)

    def test_current_obligations_and_immutable_history_remain_allowed(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = root / "contracts" / "release-reproduction" / "README.md"
        target.write_text(
            target.read_text(encoding="utf-8")
            + "\n## Verification obligations\n\n"
            + "Full fresh-host reproduction remains unqualified. "
            + "The current catalog selects a candidate; Git preserves prior review records.\n",
            encoding="utf-8",
        )
        result = self.run_check(root)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_broken_anchor_is_rejected(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = root / "docs" / "getting-started" / "README.md"
        target.write_text(
            target.read_text(encoding="utf-8")
            + "\n[Broken test link](../README.md#missing-test-anchor)\n",
            encoding="utf-8",
        )
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("missing anchor", result.stderr)

    def test_broken_test_reference_document_is_rejected(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = root / "tests" / "upstream" / "cm-lock-harness" / "README.md"
        target.write_text(
            target.read_text(encoding="utf-8")
            + "\n[Broken fixture reference](missing-fixture-document.md)\n",
            encoding="utf-8",
        )
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("missing-fixture-document.md", result.stderr)

    def test_undefined_identifier_is_rejected(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = root / "docs" / "getting-started" / "README.md"
        target.write_text(
            target.read_text(encoding="utf-8")
            + "\nUndefined test requirement: `SYS-FAKE-999`.\n",
            encoding="utf-8",
        )
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("undefined identifier: SYS-FAKE-999", result.stderr)

    def test_component_requirement_and_unit_test_ids_are_checked(self) -> None:
        for identifier in ("REQ-FAKE-999", "UT-FAKE-999"):
            with self.subTest(identifier=identifier):
                temporary, root = self.temporary_documentation()
                self.addCleanup(temporary.cleanup)
                target = root / "docs" / "getting-started" / "README.md"
                target.write_text(
                    target.read_text(encoding="utf-8")
                    + f"\nUndefined component-level identifier: `{identifier}`.\n",
                    encoding="utf-8",
                )
                result = self.run_check(root)
                self.assertNotEqual(0, result.returncode)
                self.assertIn(f"undefined identifier: {identifier}", result.stderr)

    def test_orphan_document_is_rejected(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        (root / "docs" / "orphan.md").write_text(
            "<!-- SPDX-FileCopyrightText: 2026 maninblack -->\n"
            "<!-- SPDX-License-Identifier: MIT -->\n\n"
            "# Orphan Test Document\n",
            encoding="utf-8",
        )
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("document is not reachable", result.stderr)

    def test_unexplained_requirement_in_reader_view_is_rejected(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = root / "docs" / "requirements" / "component-decomposition-and-interface-register.md"
        text = target.read_text(encoding="utf-8")
        text = text.replace(
            "## Detailed Package Traceability",
            "Unexplained reader reference: SYS-SRC-001.\n\n## Detailed Package Traceability",
            1,
        )
        target.write_text(text, encoding="utf-8")
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("reader view contains unexplained system identifiers", result.stderr)

    def test_bare_requirement_in_traceability_is_rejected(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = root / "docs" / "requirements" / "component-decomposition-and-interface-register.md"
        text = target.read_text(encoding="utf-8")
        text = text.replace(
            "[Exact source-to-Unit binding (`SYS-SRC-001`)]"
            "(system-requirements-and-traceability.md#sys-src-001)",
            "`SYS-SRC-001`",
            1,
        )
        target.write_text(text, encoding="utf-8")
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("detailed package reference must use a named direct link", result.stderr)

    def test_component_requirement_without_linked_system_parent_is_rejected(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = root / "docs" / "requirements" / "components" / "vehicle-gateway.md"
        text = target.read_text(encoding="utf-8").replace(
            "[Fail-safe exclusive vehicle control (`SYS-CTRL-001`)]"
            "(../system-requirements-and-traceability.md#sys-ctrl-001)",
            "**missing parent for test**",
            1,
        )
        target.write_text(text, encoding="utf-8")
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn(
            "component requirement REQ-GATEWAY-006 must link at least one parent system requirement",
            result.stderr,
        )

    def test_uncovered_ui_interaction_is_rejected(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = (
            root
            / "docs"
            / "demo"
            / "mockups"
            / "aosedge-demo-interaction-specification.md"
        )
        text = target.read_text(encoding="utf-8").replace(
            "| `UI-INT-065` |", "| `UI-INT-064` |", 1
        )
        target.write_text(text, encoding="utf-8")
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("UI interaction is not covered: UI-INT-065", result.stderr)

    def test_ui_acceptance_case_without_interaction_is_rejected(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = (
            root
            / "docs"
            / "demo"
            / "mockups"
            / "aosedge-demo-interaction-specification.md"
        )
        text = target.read_text(encoding="utf-8").replace(
            "| `UI-INT-072` |", "| No interaction |", 1
        )
        target.write_text(text, encoding="utf-8")
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn(
            "UI acceptance case has no interaction coverage: UI-AT-043",
            result.stderr,
        )

    def test_missing_ui_traceability_register_row_is_rejected(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = (
            root
            / "docs"
            / "demo"
            / "mockups"
            / "aosedge-demo-ui-traceability-register.md"
        )
        lines = target.read_text(encoding="utf-8").splitlines()
        target.write_text(
            "\n".join(line for line in lines if "[`UI-INT-079`]" not in line) + "\n",
            encoding="utf-8",
        )
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("missing UI traceability row: UI-INT-079", result.stderr)

    def test_ui_traceability_row_requires_owner_surface_case_and_status(self) -> None:
        mutations = (
            (
                "[D4-026.8](../../requirements/d4-decision-register.md#d4-026-8), "
                "[`REQ-DEMO-022`](../../requirements/components/demo-orchestration.md#req-demo-022)",
                "No owner",
                "UI-INT-007 traceability row has no linked upstream owner",
            ),
            (
                "[`UI-I0-004`](README.md#ui-i0-004), "
                "[`UI-I0-005`](README.md#ui-i0-005), "
                "[`UI-I0-006`](README.md#ui-i0-006)",
                "No surface",
                "UI-INT-007 traceability row has no I0 surface",
            ),
            (
                "[`UI-AT-004`](aosedge-demo-interaction-specification.md#ui-at-004)",
                "No case",
                "UI-INT-007 traceability row has no acceptance case",
            ),
            (
                "| `DESIGNED` |\n| [`UI-INT-002`]",
                "| `UNKNOWN` |\n| [`UI-INT-002`]",
                "UI-INT-001 traceability row has invalid status",
            ),
        )
        for old, new, expected in mutations:
            with self.subTest(expected=expected):
                temporary, root = self.temporary_documentation()
                self.addCleanup(temporary.cleanup)
                target = (
                    root
                    / "docs"
                    / "demo"
                    / "mockups"
                    / "aosedge-demo-ui-traceability-register.md"
                )
                text = target.read_text(encoding="utf-8")
                self.assertIn(old, text)
                target.write_text(text.replace(old, new, 1), encoding="utf-8")
                result = self.run_check(root)
                self.assertNotEqual(0, result.returncode)
                self.assertIn(expected, result.stderr)

    def test_retired_mapping_does_not_retire_replacement_requirement(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = root / "docs" / "requirements" / "component-decomposition-and-interface-register.md"
        text = target.read_text(encoding="utf-8")
        prefix, details = text.split("## Detailed Package Traceability", 1)
        details = details.replace("SYS-TIRE-006", "SYS-TIRE-005")
        target.write_text(
            prefix + "## Detailed Package Traceability" + details,
            encoding="utf-8",
        )
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("system requirement is not allocated: SYS-TIRE-006", result.stderr)

    def test_stale_canonical_input_version_is_rejected(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = root / "docs" / "architecture" / "high-level-architecture.md"
        text, replacements = re.subn(
            r"^- Version: [0-9]+\.[0-9]+$", "- Version: 0.0",
            target.read_text(encoding="utf-8"), count=1, flags=re.MULTILINE,
        )
        self.assertEqual(1, replacements)
        target.write_text(text, encoding="utf-8")
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("label does not name target version 0.0", result.stderr)

    def test_stale_versioned_canonical_index_link_is_rejected(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = root / "docs" / "demo" / "README.md"
        text, replacements = re.subn(
            r"Scenarios [0-9]+\.[0-9]+", "Scenarios 0.0",
            target.read_text(encoding="utf-8"), count=1,
        )
        self.assertEqual(1, replacements)
        target.write_text(text, encoding="utf-8")
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("versioned canonical link label is stale", result.stderr)

    def test_local_obsidian_preferences_must_be_ignored(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = root / ".gitignore"
        text = target.read_text(encoding="utf-8").replace(".obsidian/\n", "", 1)
        target.write_text(text, encoding="utf-8")
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("must ignore local Obsidian preferences", result.stderr)

    def test_backup_document_artifact_is_rejected(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        source = root / "docs" / "getting-started" / "README.md"
        backup = root / "docs" / "getting-started" / "README.md.bak"
        shutil.copy2(source, backup)
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("unexpected documentation artifact type", result.stderr)

    def test_mermaid_semicolon_is_rejected(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = root / "docs" / "architecture" / "demo-scenario-architecture-flows.md"
        text = target.read_text(encoding="utf-8").replace(
            "AC->>VU: Install the selected service through SOTA 2",
            "AC->>VU: Install the selected service; through SOTA 2",
            1,
        )
        target.write_text(text, encoding="utf-8")
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("semicolon in sequenceDiagram source is prohibited", result.stderr)

    def test_mutable_non_main_workspace_github_link_is_rejected(self) -> None:
        temporary, root = self.temporary_documentation()
        self.addCleanup(temporary.cleanup)
        target = root / "docs" / "getting-started" / "README.md"
        target.write_text(
            target.read_text(encoding="utf-8")
            + "\n[Bad workspace link]"
            + "(https://github.com/alexmaninblack/carla-ego-runtime/blob/unreviewed/README.md)\n",
            encoding="utf-8",
        )
        result = self.run_check(root)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("workspace repository link must use a safe main documentation URL", result.stderr)


if __name__ == "__main__":
    unittest.main()
