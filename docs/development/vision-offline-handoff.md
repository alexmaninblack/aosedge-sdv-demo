<!-- SPDX-FileCopyrightText: 2026 maninblack -->
<!-- SPDX-License-Identifier: MIT -->

# Vision Pilot offline handoff

The SDV Engineering Coordinator returns the outcome to the original chat.
The Vision Pilot Project Agent owns the task. The Verification Lead requests
the offline run. An Independent Reviewer checks the change. Only the project
decision owner can accept the exact report in Paperclip.

The installed coordinator can prepare a local regression candidate for
Assessment recovery. The existing QA and final decision tools operate on
separately enrolled runs. A passing test confirms only the selected check.
It cannot grant approval, sign commits, publish changes or operate the lab.

## Check the workflow on a laptop

Run the following command at the root of this repository with Python 3.12.
The tests substitute a local fixture for each external process and API.

```sh
python3.12 -B -m unittest discover -s tests -p 'test_vision_*.py' -v
```

The tests cover owner rejection, stale approval, changed Git identity,
failed checks, mismatched workspaces and retries after a lost response.
They create no accounts, issues or chat messages.

## Previously enrolled verification of an unchanged draft

This section describes the retained host path for an existing Perception
recheck. For a new request use the [project profile guide](project-profile.md).
The experiment-specific chat command has been retired in source.

For previously enrolled work the worker verifies the source interaction,
accepted packet, current draft and independent patch review. It checks the
original run before continuing a standalone Build and Test stage. QA
examines the result and native trace. The coordinator checks the authored
verdict and returns the existing task and evidence links. An unresolved
gap prevents closure. Rechecking an unchanged draft grants no authority
for a feature, release, owner approval, hardware access or deployment.

### Operating boundaries

The host uses [vision_recheck.py](../../scripts/engineering/vision_recheck.py)
and [vision_single.py](../../scripts/engineering/vision_single.py).
Keep the original registration, request digest, allowed timestamp and
unique task title for that assignment.
The host additionally pins the source task, decision, packet, candidate,
draft, conversation, evidence directory and separate workflow workspace.
Use a peer of the original workspace so relative checkout references still
resolve. Never redirect output to the completed feature's working directory.

Paperclip needs a maintained review path while the worker is verifying
the draft. Register the external service monitor in the same request
that sets the parent to **In review**. The first scheduled check is
15 minutes later. If the service stalls, Paperclip can escalate to the
Board. Match the private task ID and all unmasked monitor settings on
readback. Only a lost review path from this worker's own opening action
can be repaired automatically, before the native stage starts. Preserve
unrelated blockers and decisions.

Inspect `progress.json` in the recheck directory. A missing reply leaves
`waiting_for_chat` visible. A hold requires inspection of the original
request, journal and evidence. Do not retry an uncertain write, send a
second chat message or approve an interaction for the owner. The technical
route can never satisfy a required feature acceptance gate.

## From accepted code to a fresh offline result

This step covers the Perception publication recovery change in SDV-37.
It starts with an existing reviewed draft and an owner decision. It stops
at a **new Build and Test question**. The project owner can inspect the
results in Paperclip before choosing whether to proceed.

| What the operator sees | Who acts and what must match |
| --- | --- |
| **Review Code Generation** | The worker checks the owner, decision revision, original chat, native question and approved code packet. The published draft must still be open with the same head and base. The clean checkout, tree, patch and independent review must agree. |
| **Verify the Perception recovery change on the exact candidate** | After the same native session records the answer and starts Build and Test, the host creates one fresh assignment for the Verification Lead. The agent inspects the assignment and requests its offline run. |
| **Perception recovery · Offline verification** | The host runs the pinned suite, then waits for the assigned agent's successful run and matching verdict comment. The report links to that verdict, the separate patch review, raw log and machine-readable receipt. |
| **Review Build and Test** | The host supplies the new evidence to the same workflow without another approval. The observer checks the native result against the three evidence files, QA run and task, report revision and downloads before requesting the coordinator's assessment. |

The Verification Lead receives only a scoped operation. The host chooses
the interpreter, probe, candidate and checks. The original source must pass
54 tests. Overlaying the new tests must expose failures in eight methods.
The candidate must pass 64 tests, including ten focused tests repeated
three times. Other checks compare camera admission, model routing, payloads,
publication order and concurrent output. The suite uses synthetic inputs
on detached clones. Hardware behavior and release readiness remain open.

### Enrollment and recovery

The handlers require explicit enrollment. Include
[vision_build.py](../../scripts/engineering/vision_build.py)
and [vision_recovery.py](../../scripts/engineering/vision_recovery.py)
with the matching decision host, observer, completion handler and role tools.
The runner preserves the checks from the private SDV-37 verification script
and requires macOS process isolation, Python 3.12 and NumPy 2.4.4.

Set `startBuildAndTest` and `watchNext` to true in the private decision route
**before issuing Code Generation**. The independent final decision option
is described below. An existing historical approval cannot start a run.
Use a private evidence root per approved change. Keep the matching
`execution.json`, the specialist tool's `recovery.json` with its parent,
request hash and approved plan revision, and the admission probe pinned by
`files.probe`. The two Code Generation documents must identify the same
commit, tree, base, draft URL and reviewer task. The code summary also
identifies the commit on its own list line and includes the patch digest.

The worker locks `<relayRoot>/<interaction>/build`. Check its
`progress.json` and the adjacent evidence root under `build-and-test`.

| State | Recovery behavior |
| --- | --- |
| `await_owner`, `request_revision` | Wait for the owner or observe the revised stage. No test starts. |
| `await_assignment`, `await_qa` | Reconcile the full task identity and live agent request. A saved private receipt can be delivered to that same run without executing tests again. |
| `reconcile_relay`, `reconcile_submission` | Read the native audit in the original session. Never infer acceptance from the launcher's exit status. |
| `hold_unknown_relay`, `hold_unknown_submission`, `hold_evidence` | Preserve all journals. Inspect the original action and evidence. A crash during execution without a durable result requires reconciliation. Never clear the claim to force another run. |
| `observe_build` | Check the result again before assessment. Recover an existing question by its event key. |

The offline restart scenario uses real source tests and isolated service
fixtures. A new live task is still needed to qualify routing, agent tool
callbacks and the native session together.

## Final approval for a Vision feature

This path covers the Perception recovery workflow exercised by SDV-37.
The project owner chooses **Approve stage** on the exact Build and Test
decision. The delivery worker resumes that question in the original AI-DLC
session, checks completion, then closes the task. Paperclip wakes the
coordinator. The worker only reads the reply. It never posts another chat
message. A request for changes returns to the existing revision observer.

**Finalization is opt-in.** Include
[vision_completion.py](../../scripts/engineering/vision_completion.py)
with the decision host, checkpoint observer and relay from the same
revision. Preserve the existing hook trust, private owner configuration,
role separation and the installation integrity checks.

Use `"finalizeBuildAndTest": true` in the operator-owned
`decision-route.json` for one authorized workflow with `watchNext`
enabled **before** the final decision is issued. Keep the existing
`relayStages` setting for the two inception stages. The new path expects
the final gate issued by the stage observer and does not use a legacy
`-final.json` enrollment. Never run two writers for the same decision.

The observer pins the native session and question with the decision
receipt. The worker checks the owner, task, project, original conversation,
current document revision and content, active intent and verification
packet. The handoff requires the following existing private evidence.

| Input | Check |
| --- | --- |
| `execution.json` and specialist slots | Same project and distinct agents. Both real runs succeeded and their authored decisions match the task and assignment. |
| `build-and-test/qa` under the parent of `relayRoot` | QA result, verdict and raw log match the approved test results. Only the expected control on the original code may fail. |
| `implementation` under that same parent | Publication and independent review folders use the first 12 commit characters. Verify the full commit, tree, base and open draft against the checkout and PR. |
| `build-and-test/report` | The report revision, body, QA links and attachment bytes match Paperclip. |
| Native audit | The final question belongs to this session. The human turn links to the approved native message, then stage, phase and workflow completion in order. |
| Original chat | A successful coordinator run for `chat_task_completed` carries the task, accepted revision and delivery ID. Its answer links to the PR, decision, report, full log, runner receipt and review. No wording match is required. |

### Recovery and verification

Each poll locks `<relayRoot>/<interaction>/completion`. Inspect
`progress.json` for the latest state. Preserve the intent and journal
files through restarts. The worker records an attempt before dispatch
and checks the actual native audit and board on subsequent polls.

| State | Operator action |
| --- | --- |
| `await_owner` or `request_revision` | Wait for a decision or a revised packet. An earlier approval cannot apply to the revision. |
| `reconcile_relay` or `reconcile_close` | Allow the worker to read back the effect. A lost response alone cannot authorize another attempt. |
| `hold_unknown_relay` or `hold_unknown_close` | Inspect the original session or task history. A late confirmation allows progress. Never delete the claim or replay an uncertain write. |
| `hold_evidence` | Reconcile the original decision, candidate and evidence before proceeding. |
| `waiting_for_chat` | Check the task completion delivery and agent run. Do not send a second prompt. |
| `complete` | The local receipt includes the verified delivery, run and comment IDs. Repeated polls cause no external effect. |

For a closed historical workflow, the native audit can establish the
prior outcome without a newly pinned question. This permits observation
only. A missing pin cannot authorize an approval or a task update.

Run the fixture suite above. The
[final handoff scenario](../../tests/test_vision_completion.py) exercises
the worker entry point, response loss, parallel polling, stale evidence,
owner rejection and delayed delivery. To verify an existing deployment,
compare its original task, native audit, PR, QA and reply in read-only
mode. Inject crashes only against independent copies with external writes
disabled. Keep actual records and API credentials outside Git.

## Ask about the delivery plan and source impact

The [delivery plan](sdv-agent-delivery.md) defines delegated decisions.
The [read-only adapter](../../scripts/engineering/vision_advisory.py) extends
the existing coordinator's MCP server. It needs the local owner-scoped
`context.py` and `coordinator_delivery.py` adapters and their existing
configuration. Allow only the registered tools in the project runtime.

- `sdv_delivery_plan` accepts no arguments. It reads the current plan
  document from the project task specified in the private manifest.
- `vision_impact` lists the available use cases, requirements and tests.
  An optional `requirement` argument selects one contract, its design,
  implementation references and associated tests. Shared design entries
  identify possible dependencies for investigation.

The private `advisory.json` manifest binds the owner chat, project task,
catalog digest, specification commit, observed Git references and the
verified comparison's requirement, revision and body digest. Keep it
outside Git. A changed comparison or catalog requires a new verification.
Refresh the Git snapshot before acting on a change. Neither tool can
authorize a write or an AI-DLC transition.

## Historical coverage assignment

The earlier VP-TC-07 exercise used a fixed set of seven cases. Its
launcher is retired. Use the [registered change route](project-profile.md)
for new changes. The following evidence describes historical assignments.

| Who | Evidence before passing work on |
| --- | --- |
| Vision Pilot Project Agent | The requested behavior, the existing contract and observable acceptance criteria agree. |
| Vision Pilot Component Engineer | The isolated clone contains just the seven existing cases in `tests/test_assessment.py`. The patch matches their recorded source. |
| SDV Verification Lead | The original suite, full candidate, two focused runs and a deliberate boundary fault all have the expected outcomes. |
| SDV Independent Reviewer | The reviewer sees the implementation, complete diff, previous decisions and raw QA evidence for that tree. |

Open **Assessment recovery verification** on the parent. The log separates
the deliberate fault in a disposable copy from the clean candidate. The
receipt identifies the source, tree, patch, checks and agent runs. A local
tree is uncommitted. A Done task here means the offline review finished.
Publication, formal acceptance and hardware qualification remain separate.

### Installation and recovery

- [The role tools](../../scripts/engineering/vision_execution.py) use the
  installed coordinator's context adapter. The coordinator retains
  `coverage_status` for prior results. Specialists may inspect their
  assignment and record their own verdict. Only engineering and QA may
  request the fixed staging and test operations, respectively.
- [The dispatcher](../../scripts/engineering/vision_dispatch.py) runs on the
  existing M5 delivery host. Its `tick(host, board)` entry point reuses the
  board session, journal, attachment and report helpers. The host checks
  installed file hashes at each poll. Keep the private role bindings,
  workspace IDs, owner chat, comparison revision and source pins outside Git.
- [The candidate checks](../../scripts/engineering/vision_candidate.py)
  require macOS, the offline Python environment, Git and read access to
  GitHub. Live repository and open PR checks need the network. Test processes
  have network access denied and write access only to a temporary directory.

Preserve the host journal and agent receipts together. Reconcile an
uncertain write against the existing task before retrying. An inspection
can be repeated before a command or verdict exists. A cancelled inspection
requires explicit host reconciliation against the identical evidence before
one replacement is allowed. Never treat a failed or missing verdict as a
pass. Check the original conversation for delivery of the report.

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
