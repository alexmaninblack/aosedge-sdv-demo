<!-- SPDX-FileCopyrightText: 2026 EPAM Systems, Inc. -->
<!-- SPDX-License-Identifier: MIT -->

# Verify engineering sources and the Vision Pilot specification

Phase 1.4 adds the shared role policy, request handling for inline
field names and recovery of the five specification tabs after restart.
The Vision specification stays at version 0.8.0. Use two new
checkouts on the development SSD. Keep the
original evidence, secrets and active installation separate. This procedure
runs offline tests after checkout and dependency installation. It never
starts a server, requests a model, creates an issue or deploys software.

## Reproduce the check

Use Git, Python 3.12, an isolated virtual environment and Node.js. The
reference tools are Python 3.12.14 and Node.js 26.0.0. Use a fresh directory
and full history for each branch. The recovery test checks a source ancestor.

```sh
git clone --single-branch --branch codex/sdv-engineering-phase-1-4 \
  https://github.com/alexmaninblack/aosedge-sdv-demo.git
git clone --single-branch --branch codex/vision-specification-phase-1-3 \
  https://github.com/alexmaninblack/vision-pilot-services.git
python3.12 -m venv .check-env
.check-env/bin/python -m pip install --only-binary=:all: \
  -r vision-pilot-services/requirements-test.txt
.check-env/bin/python -IB aosedge-sdv-demo/scripts/engineering/verify_checkpoint.py \
  --vision vision-pilot-services
```

To reproduce Phase 1.3, select `codex/sdv-engineering-phase-1-3` in the
first command and retain the same Vision branch. For older checkpoints, select `codex/sdv-engineering-phase-1-1` or
`codex/sdv-engineering-phase-1-2` in the first clone command and follow
the instructions in that revision. Both use the old Vision specification.
Record the two printed commits. To repeat a recorded result, check out
those commits in detached mode first. The [reference file](../../scripts/engineering/paperclip/reference.json)
pins the Vision Git tree and canonical profile revision. A different
commit with identical contents can carry different authorship metadata.
A changed tree or dirty checkout fails before the tests start.

The [verification script](../../scripts/engineering/verify_checkpoint.py)
checks the component paths, the Python module map, the six team entries
and their tool references. Phase 1.2 maps 62 source files to 78 locations,
including the host and coordinator copies of the catalog transport.
Phase 1.3 adds the Engineering Lead handoff and two host feed helpers,
bringing the inventory to 65 source files at 81 locations.
Phase 1.4 adds the team policy reader for a total of 66
Python sources at 82 locations. The policy data travels separately.
The verifier checks all three use cases, eight requirement contracts,
three designs and eight test cases. The source
suite and the separate seven-check VP-TC-07 replay overlap. Only that
card has a dedicated receipt in this checkpoint. The verifier checks
the receipt against the clone revision and removes its scratch space.

A passing result requires both checkouts to stay clean. Two additional
catalog tests require installed server and UI bundles and are skipped.
The script checks version 0.8.0, JavaScript syntax, the plugin tests
and an empty feed with a synthetic project binding. It builds no JSX
bundle and installs no plugin. A source check does not verify a running
Paperclip instance, a real model connection, a bench or a release.

For a separate read-only comparison with current GitHub work, follow the
[request rehearsal](project-profile.md#rehearse-without-paperclip).
That check requires GitHub access. Open PRs can change its routing results.

To inspect the expected five Codex agents, one process runner and host
sessions in the same checkout, run the following command.

```sh
.check-env/bin/python -IB aosedge-sdv-demo/scripts/engineering/project_team.py \
  --profile vision-pilot
```

The [role comparison](engineering-roles.md#repeat-the-comparison) requires
a separate private archive. An empty source checkout must pass without it.

## What belongs where

| Input | Location and use |
| --- | --- |
| Common delivery rules | [Delivery guide](sdv-agent-delivery.md), [workflow](../../scripts/engineering/project_workflow.py) and [handoff](../../scripts/engineering/project_handoff.py). Preserve the native AI-DLC record separately from delegated decisions. |
| Vision Pilot | [Project Profile](../../scripts/engineering/profiles/vision-pilot.json) and [registration rules](project-profile.md). Product changes still target main. The reference branch holds the specification snapshot. |
| Product specification | In the Vision clone, open `specification/component-requirements-draft.json`, the design and test cards beside it, and `tools/paperclip-specification`. Draft review status is preserved. |
| Team | The [team policy](../../scripts/engineering/paperclip/team.json) lists five Codex agents and a process runner under `agents`. The `sessions` section holds the native launcher and six advisory settings. For the coordinator and lead, append the named procedure beginning with its first second-level heading. Resolve environment names and personal connections locally. |
| Runtime | The [module map](../../scripts/engineering/paperclip/module-map.json) maps installed locations to source paths under `scripts/engineering`. Repeated locations can share a source file. |
| Service inputs | [Compose template](../../scripts/engineering/paperclip/compose.yml.template), [offline runner](../../scripts/engineering/paperclip/runner.Dockerfile), [runner configuration](../../scripts/engineering/paperclip/runner.yml) and [model catalog](../../scripts/engineering/paperclip/codex-catalog/README.md). Treat these as installation inputs. Do not start them in a checkout. |
| Third-party tools | Use the recorded AWS AI-DLC 2.11.5 release, Codex distribution and current provider. Verify the package digests in the reference file and runner recipe. The release archives, images and model credentials are separate inputs. |

## Restore the five project tabs

The [Vision plugin guide](https://github.com/alexmaninblack/vision-pilot-services/blob/b6f1883d53b80a4a3e60dfaca90a282cf327fb69/tools/paperclip-specification/README.md)
describes the viewer package, the pinned SDK image and the host index.
The source check above works without a project account, the private
delivery archive or GitHub credentials after dependencies are installed.
Use a private SSD staging directory for any replay. A new clone should
start with an empty delivery history.

On the reference Mac the module map places `monitor.py` and `refresh.py`
under `workspaces/vision-specification-0.8.0/feed` relative to the local
engineering home. Use the same layout for an isolated restore. Place
the Vision checkout's `specification` and `tools/paperclip-specification`
trees under `feed/source`. The two helpers expect the local delivery
worker heartbeat, the project's private `feed/index.json` and a matching
plugin snapshot. The offline source check never starts these processes.

### Recover the five specification tabs

The delivery host checks for the optional monitor after every healthy
poll, including its first poll after a direct restart, upgrade or rollback.
The workflow launcher can also request a start. Only one monitor can hold
`feed/projection.lock`. A leftover PID file alone cannot prevent recovery.
The monitor follows one host process and exits when that host goes away.
The replacement host checks again on its next healthy poll if an old
monitor is still finishing. The installer backs up both helpers when
upgrading a configured feed. A failed view update leaves delivery available.

The first scan reads the saved project records, including deliveries
completed during an outage. Subsequent scans run about 15 seconds after
the previous scan. The writer holds `feed/writer.lock` through the Node
process. A concurrent scan skips that turn. A failed validation preserves
the previous published generation. A scan never submits a chat message,
requests a signature or starts engineering, QA or review work.

Use `feed/status.json` to distinguish an unchanged result from a stopped
monitor. `checkedAt` records the most recent attempt, `lastSuccessAt` the
last successful scan and `changedAt` the last change in the result.
`waiting` means a prerequisite is unavailable. For `rejected`, check
the saved evidence and the project binding. Inspect `feed/projection.log`
and `deployment/vision-delivery/log/worker.log` if checks stop advancing.
Do not delete the lock files or resubmit the task. Confirm that the five
tabs link the same issue, verified commit and QA run. Check the displayed
PR HEAD independently of the scan status.

For archive recovery, use a copy of the complete coordinator evidence,
including the checked-out Git objects for each reviewed candidate.
Restore the matching project binding and original records separately.
Run the guide's one-shot sync against a private staging directory with
`checkPullHeads` disabled. Compare the receipt digests and run IDs with
the retained originals. Never copy decisions into a different company.
Live PR checks use the local operator's read access to GitHub. Start
only one writer for a given feed.

## Separate recovery and bench work

The deliverable excludes database rows, conversations, decision records,
credential values, local IDs, installed bundles, model weights, test logs
and mutable queues. Never copy a previous owner's credentials or replay
an old approval. Restore or create a separate instance, register its local
identities, reconcile the evidence index and repeat the workflow before
claiming fresh-host recovery. The [rollout plan](../planning/active/sdv-engineering-team.md)
separates that proof from the proposed bench, defect and retest cycle.
