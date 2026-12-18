<!-- SPDX-FileCopyrightText: 2026 maninblack -->
<!-- SPDX-License-Identifier: MIT -->

# Project profiles for SDV Lab

**Start here for a new project.** A profile tells the coordinator which
component owns a request, where its inputs live and which trusted tools can
handle it. The [Vision Pilot definition](../../scripts/engineering/profiles/vision-pilot.json)
is the first reference. On 17 December 2026 the local Paperclip host and
both MCP tools registered revision `7c7a1afe4b`. This is a digest of the
profile contents. Keep the software revision and the tested product commit
separate. A new installation requires its own identity checks.

## What to use

| Need | Entry point |
| --- | --- |
| Request a change | The Engineering Coordinator calls `delegate_project_change` once for the original owner message. |
| Inspect the selected component or check progress | `feature_progress` exposes the registered catalog or reads the existing assignment and verified links. |
| Define another component | Edit its owning profile and its specification together. Keep a distinct source root for each component. |
| Add another test framework | Supply a trusted adapter and offline fixtures for selection, overlap checks and result verification. |
| Add another execution environment | Register an explicit workflow handler on its host. The Vision installer accepts Vision only. |

The coordinator has one route for new product changes. The single-feature
Perception experiment, fixed coverage assignment and pinned replay launcher
are retired. Existing status queries, verification receipts and parked
workflows retain their original scope. The Vision Runner can still run a
separate offline protocol check. The Native Codex Test agent is retired.
Its historical runs remain available.

## Who does the work

| Responsibility | Vision Pilot binding | Deliverable |
| --- | --- | --- |
| Project Agent | Project lead | Scope decision and handoff |
| Requirements Engineer | Project lead | Use cases, affected requirements and measurable acceptance criteria |
| Software Architect | Project lead | Design, contracts and impact on shared types |
| Software Engineer | Component engineer | Bounded patch, tests and design note |
| Verification Engineer | Verification lead | Independent offline result and comparison |
| Independent Reviewer | Independent reviewer | Verdict on the exact candidate and QA evidence |

The first three responsibilities share one accountable lead. Separate
requirements and architecture sessions remain future work. The registered
coordinator, lead, engineer, QA, reviewer and runner must all have distinct
identities. Model and reasoning settings stay with each Paperclip agent.
A profile provides no credentials, signing authority or deployment access.

## What belongs in Git

| Fields | Meaning |
| --- | --- |
| `schemaVersion`, `id`, `name` | Select a reviewed definition by file stem. A change to its contents changes the profile digest. |
| `repository`, `branch` | Exact GitHub owner, repository and target branch. The primary Git workspace, target branch and Git origin must agree. The assigned agent may have a separate private working directory in the same project. |
| `specification`, `snapshotPrefix`, `contract` | Git specification path, Paperclip snapshot family and integration contract pin. The host checks both projections before review. |
| `components`, `sharedRoots` | Each entry identifies a source directory and reference files. Shared code is read-only for a bounded edit. |
| `testRoot`, `documentRoot` | New regression test and design note locations. Existing files and overlapping open work prevent registration. |
| `roles`, `runtime` | Accountable role bindings and the source of model settings. Machine-specific identities stay outside Git. |
| `adapter`, `verification` | Source selection, log parser, offline suite and dependency paths. Both files are pinned. The delivery limit is a draft PR after scoped authorization. |
| `workflow`, `deliveryLabel`, `branchSuffix` | Trusted host handler, completion message prefix and branch convention. Configuration cannot load code or grant additional tools. |

## How a request moves

1. The installer validates the [profile](../../scripts/engineering/project_profile.py)
   against the worker and both MCP bindings. Each receives the same local
   registration, covered by the installation manifest. The company, project,
   chat, workspace, owner and participating identities must match.
2. The [source reader](../../scripts/engineering/project_sources.py) pins
   Git objects, specification, contract, verification inputs and open work.
   The [coordinator tool](../../scripts/engineering/project_feature.py)
   publishes only the component names registered for that project.
   The source workspace ID is pinned independently of the task workspace.
   A missing primary, a second primary or a different repository on the
   agent workspace blocks source selection.
3. The [handoff](../../scripts/engineering/project_change.py) binds one
   message to a profile revision, a task and the requirement trace. The
   [Python adapter](../../scripts/engineering/project_python.py) checks one
   unique edit inside a function. The host rebuilds the selection from Git.
   The lead reviews the source, acceptance criteria, trace and open work.
4. The [delivery boundary](../../scripts/engineering/project_delivery.py)
   admits only a matching registered handler. The [Vision backend](../../scripts/engineering/vision_workflow.py)
   owns the native workflow, checkpoints and service-specific execution.
   An explicit bounded offline draft request uses the delegated correction
   path. It records trace, design, tests, QA, review and contribution
   decisions. Only a native session with stage receipts counts as a full
   AWS AI-DLC run. A different project cannot inherit these privileges.
5. The coordinator checks the original project, workspace, author, profile,
   candidate and QA revision, test counts, log hashes, review records and
   exact repository link before returning a result. A mismatch stops the
   handoff. Reconcile the original request before retrying.

## Verify from a development checkout

Run the following offline checks from the integration repository with
Python 3.12. They use local fixtures and simulated external responses.
An isolated copy needs the engineering modules and profiles, the two
test groups and the `contracts/vision-vm/` directory. The MCP packaging
test starts the tool in an isolated interpreter with a local test context.

```sh
python3.12 -B -m unittest discover -s tests -p 'test_project_*.py'
python3.12 -B -m unittest discover -s tests -p 'test_vision_*.py'
```

The [second-project fixture](../../tests/test_project_profile.py) uses a
meter, a different repository, branch, trace and directory layout. It
exercises the MCP boundary, deduplication, source inspection, handoff,
registration, receipt checks and refusal paths. It has no production
registration. A real second language, a complete AI-DLC run and hardware
qualification are separate [rollout milestones](../planning/active/sdv-engineering-team.md#rollout-and-progress).

Before any authorized activation, reconcile unfinished requests against
the outgoing worker. A request without the new profile marker cannot
silently acquire one. Keep the matching worker, registration, tool files,
agent instructions and manifest together when restoring a version.
