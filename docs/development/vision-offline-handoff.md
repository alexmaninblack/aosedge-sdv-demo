<!-- SPDX-FileCopyrightText: 2026 maninblack -->
<!-- SPDX-License-Identifier: MIT -->

# Vision Pilot offline handoff

The SDV Engineering Coordinator returns the outcome to the original chat.
The Vision Pilot Project Agent owns the task. The Verification Lead requests
the offline run. An Independent Reviewer checks the change. Only the project
decision owner can accept the exact report in Paperclip.

These tools cover two handoffs in an existing local installation. They do
not provision Paperclip, create tasks, implement changes, sign commits,
open PRs, merge, operate the lab or deploy software. A passed replay shows
that the selected source passed the checks again. It cannot grant approval.

## Check the workflow on a laptop

Run the following command at the root of this repository with Python 3.12.
The tests substitute a local fixture for each external process and API.

```sh
python3.12 -B -m unittest discover -s tests -p test_vision_delivery.py -v
```

The tests cover owner rejection, stale approval, changed Git identity,
failed checks, mismatched workspaces and retries after a lost response.
They create no accounts, issues or chat messages.

## Use an enrolled run

The host needs the local Paperclip board on loopback port 3120, its existing
private owner account file under `credentials`, the installed AI-DLC harness,
trusted Codex hooks, Git, an authenticated GitHub CLI and the local Vision
checkout. QA also needs the pinned ARM64 image, Docker, the test interpreter
and the existing candidate executor. The source suite runs on macOS with
network access denied. Protocol checks run in a networkless Linux container.
The GitHub and model clients still need their own connections.

Keep the installation root in `ROOT`. Set `QA` and `FINAL` to separate
absolute paths to operator-reviewed JSON files, owned by the operator
with mode 0600. Keep them outside version control and agent workspaces.
A trusted operator checks the pinned values against the signed candidate,
review record and planned test counts before using either tool. Never
derive authority from an agent message or accept enrollment from a PR.

### 1. Check the QA request

Use [vision_qa.py](../../scripts/engineering/vision_qa.py) after the owner
accepts Code Generation. A replay reads an existing completed assignment.
It creates a temporary local clone of the verified Vision repository,
checks out the exact commit, runs both suites and retains independent logs
under the selected output directory. The original comments, result slot
and attached report stay unchanged.

```sh
python3.12 -B scripts/engineering/vision_qa.py "$ROOT" "$QA" --replay
```

For a new approved assignment, first allocate a dedicated control directory
for the existing MCP tool. Do not share a slot with another assignment.
Start the following one-shot worker before the assigned QA agent calls
`verify_candidate`. It waits at most 240 seconds for that request.

```sh
python3.12 -B scripts/engineering/vision_qa.py "$ROOT" "$QA" --serve --wait 240
```

The worker checks the actual running heartbeat, issue, project, assignment,
workspace, approval revision, draft PR and candidate. Only a matching pass
can populate the empty result slot. A failure retains the logs for diagnosis.
A missing receipt after an attempted run requires inspection. Repeating the
command after publication cannot replace an existing result. Use a fresh
output directory for a new independent replay.

### 2. Check the final decision

After QA and review, publish the evidence and request a human-only decision
about the specific Build and Test report revision. Inspect the next action
with [vision_delivery.py](../../scripts/engineering/vision_delivery.py).

```sh
python3.12 -B scripts/engineering/vision_delivery.py "$ROOT" "$FINAL"
```

The inspection authenticates to read the board, checks GitHub and reads
native status. It makes no task, decision, workflow or chat changes.
The command below authorizes a bounded worker for that enrolled gate.
Its wait budget covers polling. External calls have individual timeouts.

```sh
python3.12 -B scripts/engineering/vision_delivery.py "$ROOT" "$FINAL" --apply --wait 600
```

| Result | Meaning |
| --- | --- |
| `await_owner` | Leave the task in review while the owner decides. |
| `request_revision` | The owner rejected the report. Prepare a new revision. |
| `relay` | The verified human decision can go to the installed AI-DLC harness. |
| `close` | Native completion is proven. The parent can move to Done. |
| `return_result` | The coordinator can receive a request to return the decision, report and log. |
| `waiting_for_chat` | A request is outstanding. Check the coordinator run before retrying. |
| `complete` | The exact decision, native completion, Done task and coordinator reply agree. |
| `Hold` | An input changed or a transition is uncertain. Inspect before acting. |

The worker rechecks evidence before each write. AI-DLC receives only the
confirmed final answer for the enrolled question. The host writes the task
update and coordinator request through the local owner session. A reply
counts only when the coordinator posts the matching commit and links after
approval. The journal lives under the evidence directory in
`handoff/<interaction>`. On restart, the worker observes authoritative state
before acting. Preserve the journal and receipts when investigating a hold.
After a new push, repeat verification and review for the new commit.

## Enrollment reference

| Fields | Source |
| --- | --- |
| `company`, `project`, `qaAgent` | Paperclip company, project and assigned Verification Lead IDs |
| `checkout`, `base`, `pullRequest` | Clean checkout under `workspaces`, full base commit and draft PR number |
| `source`, `linux`, `image` | Expected suite counts and immutable Linux image ID |
| QA `task`, `qaTask`, `issueId`, `workspaceId` | QA task UUID, display key, parent UUID and explicit project workspace ID |
| QA `sha`, `tree`, `approval`, `approvalRevision` | Full candidate object IDs and human Code Generation interaction and document revision |
| QA `generationSha256`, `runnerSha256` | Approved document body and installed `deployment/workflow/verify_vision_candidate.py` |
| QA `python`, `output` | Test interpreter beneath `workspaces` and existing private output directory beneath `evidence` |
| QA replay `archive`, `qaRun` | Completed QA directory beneath `evidence` and original run ID |
| QA service `control` | Dedicated MCP slot beneath `paperclip/agent-tools` |
| Final `issue`, `chat`, `coordinator`, `reviewAgent` | Parent display key, conversation UUID, coordinator and reviewer IDs |
| Final `workspace`, `intent`, `evidence` | Workflow under `workspaces`, active intent name and Build and Test directory under `evidence` |
| Final `gateSha256`, `reviewBindingSha256` | Exact bytes of `decision-request.json` and the adjacent parent directory's `review-binding.json` |
| Final `reviewRevision`, `reviewSha256`, `qaVerdictSha256` | Approved reviewer record revision, reviewed document body and QA agent comment body |

Hash document bodies and comments as UTF-8 after trimming surrounding
whitespace. Hash files as raw bytes. The existing host evidence producer
must supply the decision request with the target task, stage, question,
interaction, report revision and digest, commit and tree, QA assignment,
native artifact hashes and attachment links. Preserve both the live board
and its attachment store. A source clone alone does not restore this state.
