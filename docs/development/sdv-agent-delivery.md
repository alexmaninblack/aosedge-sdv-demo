<!-- SPDX-FileCopyrightText: 2026 maninblack -->
<!-- SPDX-License-Identifier: MIT -->

# SDV Lab delivery plan

**Owner** · SDV Engineering Coordinator

**First project** · Vision Pilot

**Decision recorded** · 15 December 2026

**Target** · Start with a request in ordinary language and return an independently reviewed draft PR, or a verified explanation of why a change is unnecessary.

## Progress

| Step | State | Exit condition |
| --- | --- | --- |
| 1. Understand the system | In progress | Given an ordinary request, identify the affected use cases, contracts, implementation, dependencies, tests and open work. Prove the result on Vision and one cross-project request. |
| 2. Delegate decisions | In progress | Apply the policy below to one compatible request, a conflicting request and an ambiguous request. Only unresolved decisions reach the owner. |
| 3. Execute through Paperclip and AI-DLC | In progress | The coordinator issues one assignment. Implementation, QA and independent review leave evidence on the same candidate. A lost response cannot cause duplicate work. |
| 4. Prove autonomous delivery | Verified for the Vision offline route | SDV-205 reached a reviewed draft with a single human DCO. The team resolved an interface choice and returned a finding for correction. See the [acceptance record](../planning/active/sdv-engineering-team.md#phase-12-acceptance). |
| 5. Reproduce and expand | Open | Restore the board and evidence on a separate installation. Add another project without changing Vision responsibilities. Verify access separation and system-level regression coverage. |

**Vision checkpoint · 15 December 2026**

- A question about camera interruptions led to VP-UC-03, VP-RQ-07 and VP-TC-07. It created no assignment. The existing one-second continuity rule remains unchanged.
- Codex Desktop relayed a separate request for missing recovery tests without naming a component or requirement. The coordinator mapped it to Assessment and delegated one local candidate. The project lead checked the contract. Engineering staged the test file. QA ran the checks and a different agent reviewed the diff and results.
- The baseline at `9bc39ea` passed 54 tests. The candidate tree `22b5a89` reused seven cases from `f2bf11c` and passed 61 tests. A deliberate boundary fault failed the exact one-second test. A fresh clone reproduced the candidate tree from the patch.
- One intervention was necessary. The first lead verdict exceeded the tool limit. A scheduled retry stalled. Codex Desktop repaired the tool and retired that inspection before execution. The worker assigned a new inspection on unchanged inputs. Engineering and QA each executed once. The owner made no routine stage decisions.
- The result covers a local test change using simulated inputs and a fusion stub. The specification remains a draft. Production fusion, downstream expiry and hardware are unverified. No new native AI-DLC run, commit, PR, integration or deployment occurred.

**Next proof for Vision Pilot.** Connect the reviewed SDV-205 candidate
to the five [specification views](../planning/active/sdv-engineering-team.md#phase-13-specification-integration).
Keep the broader conflict, interruption and cross-project checks open.

## Decision authority

The owner delegates routine engineering choices within a clear request, existing contracts and accepted architecture. The coordinator records the reason for each decision. Human review time should go to choices that change the product or its risk.

| Situation | Expected action |
| --- | --- |
| A question about existing behavior | Explain it in the chat with links. Create no task. |
| Existing implementation satisfies the request | Check the relevant evidence. Return the result. Propose only the missing tests or documentation. |
| A clear change within scope | Route it to the project agent. Derive acceptance criteria, update design and tests, then implement in isolation. No routine human checkpoint is needed where delegation is enabled. |
| A failed check | Preserve the failure. Diagnose, correct within scope and run the relevant checks again. Invalidate previous verdicts when the source changes. |
| Missing access, missing evidence or conflicting source versions | Reconcile authoritative records using approved tools. Keep the affected step on hold if the facts cannot be established. |
| Unclear product intent, incompatible contracts, an architecture exception or residual risk | Present the smallest decision, available options, their impact and a recommendation. Continue independent work. |

Automatic progression must use supported workflow settings. A human-only decision requires its actual resolver. The team cannot sign for someone, waive a mandatory check, merge, operate the stand or deploy without the applicable authority. A request to explain behavior grants no implementation permission.

## Send an ordinary change request

Open the SDV Engineering Coordinator conversation in Auto. Describe what
should change, when the user should see it and what must stay the same.
Russian and English requests are supported. Ask and Plan are read-only.
There is no need to specify a requirement number, branch or agent.

1. The coordinator looks up existing contracts and proposes an English
   outcome, acceptance criteria and constraints. The registered project
   supplies the owner, lead, workspace and specification. The tool follows
   the actual references to use cases, designs and tests. A reference marks
   affected behavior, not proof that the new behavior is already specified.
2. The parent task links to the original message. The project lead receives
   a scope review with the source entry point, open PRs, proposed behavior
   and related requirements. A different owner, revision, component or
   contradictory request requires reconciliation before execution.
3. A successful lead run and a matching agent-authored verdict allow the
   worker to create a fresh native intent. The worker verifies Git again
   before launching Requirements Analysis. A prior incomplete intent keeps
   the shared workspace busy unless a matched owner deferral, native park,
   unchanged history, backlog label and coordinator receipt all agree.
   Creating a new intent preserves the parked intent and its decisions.
4. If the engine asks questions before drafting the requirements, the
   coordinator assesses the options and links the proposal to the request.
   Open **Requirements questions and proposed answers** on the parent task.
   In Inbox, **Confirm answers** authorizes only the displayed proposal for
   this intent. **Revise answers** leaves the proposal on hold. The worker
   checks the resolver, document revision, native question and source pins.
   Only a matching confirmation may resume the same Requirements Analysis.
   Further questions require reconciliation. Do not start a second intent.
5. Review the current document on the parent task. **Approve requirements**
   advances the project to User Stories. **Approve stage** advances one
   supported step in the active AI-DLC plan. **Request changes** returns
   feedback to the same stage. The parent stays open throughout.
6. In Units Generation the workflow can ask for a decomposition decision.
   Read the unit boundaries, dependencies and proposed kinds. **Approve
   plan** authorizes generation of the unit documents only. **Revise plan**
   returns the proposal for revision. Review the generated work separately.

### Read an offline review in Paperclip

Open the request in Inbox and select the document link. The decomposition
review shows the full `units-generation-questions.md` from the saved AI-DLC
packet. Its navigation opens the referenced documents in the same task.
Use **Approve plan** or **Revise plan** in Inbox. Leave the answer line
in the source file untouched.

The project publisher resolves registered Markdown files to issue documents
and shows references to included material inline. It checks each document
or comment through the owner's Paperclip API session before requesting a
decision. A successful response from the web application alone cannot
confirm a document exists. Keep links in inline Markdown format. Unknown
paths, remote URLs, images and unsupported link forms block publication for
inspection. Code examples stay literal. The worker never serves files from
the workspace or follows a network address found in generated text.

The shared publisher displays the AI-DLC field `[Answer]:` as **Answer**
in Paperclip. It checks every active link in the answer and preserves the
original question file, audit and review. If rendering stops after a
completed turn, verify the saved answer, session, review and open stage
question before resuming publication from the same transition. Check for
an existing document or Inbox request first. Keep the original launch
receipt and reconcile the publication without starting another turn.

To replace a pending summary, an operator can call
`project_stages.refresh_plan(host, board, task, folder, scope, interaction)`
with the registered task, evidence directory, active intent and original
pending interaction ID. Verify ownership and an idle worker first. The
function checks the original packet and revision, saves a new revision
and confirms that Paperclip expired the old request. It posts one human
decision for the new revision. The original receipts remain in `next/`.
Inspect `next/refresh-<interaction UUID>/` and the parent checkpoint after
a lost response. Reconcile using the same ID. Never reuse an earlier vote
or restart AI-DLC to correct a link.

### Automatic offline stage transitions

The project worker polls the registered parent in Paperclip. The owner
responds in Inbox. No second message to the coordinator is required. The
worker checks the actual human resolver, issue, target revision, document
digest, native question and source pins. It resumes the specific Codex
session that displayed the gate. The approved stage, active intent and
next executable stage must agree with the native audit and plan.

### Vision change route and acceptance criteria

The coordinator owns intake and the return to chat. The project lead
checks the request against the use cases, behavior, specification, design,
tests, source snapshot and competing work. The host checks identity and
evidence. The AWS AI-DLC session owns the native workflow. The project
owner answers protected questions in Inbox.

The installed plan for SDV-69 is Standard, classic, serial and unit-major,
with a single service unit. It ends at Build and Test. The host follows
the emitted question and stage. A unit directive can precede the change
of current stage in the state file. Routine completion follows the engine's
policy. A protected decision requires its own recorded answer. The
legacy four-stage pilot remains separate.

| Boundary | Previously missing or ambiguous | What permits progress |
|---|---|---|
| Requirements Analysis → User Stories → Domain Design → Units Generation | A plan can be mistaken for completed work | Separate proposal and stage decisions with authenticated document revisions |
| Contract Design | The previous allowlist stopped after decomposition | Contract summary, preserved external interfaces, native sensor result and independent review |
| Delivery Planning | Delivery artifacts and phase evidence live in different folders | Bolt plan, team allocation, dependencies, risks, questions and the Inception phase check |
| Functional Design → NFR Requirements → NFR Design → Infrastructure Design | Looking only at the stage directory misses the actual unit | Unit directory, applicable trace and reviewer records, open questions and the exact verification command |
| Code Generation | An approved decomposition cannot authorize edits | Explicit implementation plan decision, isolated source export, local checks and native unit verification. The host excludes changes to files already in open PRs |
| Build and Test | The earlier QA and review flows used pilot-specific assignments | Preserve the native results. Review the exact patch and identity, then authorize a local signed-off commit separately. Execute the baseline and signed candidate, obtain fresh QA and independent review on that commit |
| Draft submission | A passing suite grants no publication authority | Review the report, log, branch and commit, then explicitly select **Open draft PR**. Recheck main, the other drafts and the resulting PR head |
| Final approval → Done → chat | A completed task alone cannot prove delivery | Record the final stage decision, verify Construction and workflow completion, then match the coordinator's actual completion wake, decision revision, report and log links |

The project host presents **Submit answer** for an open native question,
**Approve command** for the displayed unit check, **Approve plan** for
isolated implementation, and **Approve unit** for a verified unit. Read
the document before choosing. **Request changes** applies only to the
displayed item. **Keep local** stops submission. The contribution decision
is valid only for the displayed identity and patch. No decision permits a
merge, release, hardware operation or deployment.

Use **My answer** to enter a response in your own words. Paperclip can
return the text alone or include the field ID. The worker accepts both
forms only for the original owner's question with one free text field.
It preserves the text and resumes the same session. A blank answer or
a suggested choice combined with custom text stops the handoff. An
answer never approves a stage, a verification command or a plan.

For a diagnostic format question, the adapter can offer a comparable
convention from the other component's pinned draft README. Only a
single matching reference produces this option. The worker keeps the
document hash and branch revision with the question. A draft can inform
the choice. Only the owner's selection supplies an answer. The separate
verification command remains a host suggestion until approved.

### Evidence and failure handling

The worker keeps private evidence under
`evidence/coordinator/changes/<parent UUID>/` on the engineering SSD.
Hold notices live under `notices/<interaction UUID>/`. Reporting a
failure before dispatch must leave `transitions/<interaction UUID>/`
absent. An existing transition requires reconciliation before recovery,
even when its launch receipt is missing. Compare the
checkpoint, owner record, event count, session and next packet to recover
a lost response. An Inception document can be complete without a
traceability file. A unit checkpoint must have its engine verification
receipt. A pending question cannot substitute for a completed stage.
The native open-question list can retain a prior plan ID. Accept a turn
only when it contains the selected ID once and each extra ID has its own
earlier answer in the same session. An unknown ID stops the handoff.

For **Continue automatically**, match the native `AUTONOMY_MODE_SET`
receipt to the original question, session, mode and owner message. The
choice covers ordinary completion checkpoints only. It cannot authorize
an implementation plan, verification command, signature or publication.
Check the unit audit and independent reviews to see which design steps
finished. The overall stage cursor can lag the unit in serial execution.

The worker separates Codex event output from diagnostics. When checking
older mixed logs it ignores non-event lines and still requires the
original session, final completed turn and recorded summary. A successful
process exit alone cannot establish that the engine accepted a report.

Use the stage and unit from the active directive for every unit report.
In the registered single-service workflow, a final explicit rejection of
an Infrastructure Design skip for a missing unit can be corrected once.
The host verifies the current directive, applicability evidence, previous
reviews and unchanged inputs. It reserves `unit-resume/` under the original
transition before resuming the same session. Confirm one `UNIT_SKIPPED`
receipt and the next native question. Leave an uncertain claim in place.
Never replay the original answer or clear a claim to force progress.
If the engine retains the autonomy question after recording the mode,
check that the single closure uses the original message ID, exact answer
and original stage. The continuation itself has no approval authority.

Before offering **Approve plan**, the worker checks the files in
**Ordered implementation steps** against the component boundaries and the
pinned file lists of open PRs. List every file to edit in inline code with
a path relative to the repository. Keep read-only references in a separate
section. The plan must cover component code, tests and documentation under
`docs/`. A conflict shows the affected files and PRs in Inbox. Enter
revision instructions and choose **Request changes**. Only a corrected
plan can be approved. The worker checks scope again before preparing the
export and checks the actual diff before signing.

Code Generation can ask a follow-up question after plan approval. Inbox
shows the current options and **My answer**. Select one and choose
**Submit answer**. When the preceding action approved the plan, the
question links to that original document. The native form, earlier
answers and approval fingerprints stay in the pinned evidence. Changing
them invalidates the decision. A publication retry uses the original
question and document key without replaying the native turn.

Authorizing a revision only permits preparing a corrected plan. Review
the new plan separately before implementation. The worker keeps the
original decision and records each revised approval separately. It can
reuse the isolated export only while it matches the clean pinned clone.

The working export lives under `changes/<task>/candidate` inside the
workflow workspace. The private Git clone and immutable patch are in
`signed/` outside the generator's workspace. The component, tests and
English documentation constitute the permitted patch. Use a separate
review if shared code, specifications in another repository, additional
units, a different command, swarm execution or new interfaces are needed.
Only the designated Vision owner may use the displayed sign-off identity.

For the SDV-69 performance criterion, the proposed test adapter is
`tests/assessment_replay.py`. Confirm the method in the design and plan
before execution. Each arm uses the same isolated interpreter, replay
script and synthetic workload. Keep ordered payload and validity parity
evidence. The host keeps one private file of raw observations per run.
The host computes nearest-rank p95 latency and results per second after
warm-up. Each run needs at least 30 seconds of warm-up, 120 seconds of
measurement and 1,000 validated acknowledgements. Alternate the first
arm across 20 pairs. The minimum measurement budget is 100 minutes.

Use paired Student t bounds with 19 degrees of freedom, with each one-sided
97.5% bound at the mean difference plus or minus 2.093024054408263 times
the standard error. Use base minus candidate for throughput and candidate
minus base for p95. Both upper bounds must be at most zero. A strictly
positive lower bound means regression. Other non-passing results are
inconclusive. Missing data, mismatched workload or output, inadequate
duration, failed checks and requests for revision block publication.
The unit smoke check alone cannot establish this result.

Inspect `hold.json` before recovery. Never remove an uncertain launch
claim or repeat a push. Reconcile against the original native audit,
branch or Inbox entry. The completion record and `returned.json` are
separate so a missing chat reply remains visible.

### What the rehearsal proves

Run `python3.12 -B -m unittest discover -s tests -p 'test_project_*.py'`
and the equivalent command with `test_vision_*.py`. The rehearsal uses
isolated records and doubles for external operations. Check every stage,
lost Inbox response, altered evidence, role separation, refusal of stale
Git inputs, performance thresholds and duplicate terminal events.
It cannot establish a product pass. Live acceptance requires the actual
native receipts, signed commit, runner logs, QA and independent decisions,
PR, owner acceptance, completed parent and matching coordinator reply.

For each transition, inspect `transitions/<interaction UUID>/` in the
parent evidence directory. The worker claims a decision before starting
the command. A restart can observe a completed turn and recover an already
created document or Inbox interaction. Compare `owner.json`, `start.json`,
`launch.json`, the native audit and `next/checkpoint.json` if interrupted.
A missing launch receipt, conflicting document or unexpected native question
requires reconciliation. Do not retry an uncertain launch.

The [project profile guide](project-profile.md) defines the active source
interfaces, the Vision reference and the scope of the second-project fixture.
New requests have one change entry point. The worker retains the records
and recovery paths of previously enrolled workflows.

### Operating the extension

For a separately authorized installation, reconcile unfinished requests
and wait for the Vision worker and agents to be idle. The command below
updates the running environment. Offline profile checks do not require it.
Use a new private evidence directory on the SSD for each installation.

```sh
python3.12 -I -B scripts/engineering/install_project_change.py \
  "$ENGINEERING_ROOT" "$EVIDENCE_DIRECTORY" vision-pilot
```

The installer checks existing file hashes, backs up the affected files and
instruction revisions, updates only the scoped tools and restarts the
delivery worker. Preserve the backup for rollback. No live credentials
or worker state belong in Git.

The worker journals each mutation under
`evidence/coordinator/changes/<parent UUID>`. Reconcile the original chat
message, parent, lead verdict and active native intent after interruption.
An uncertain launch must not be repeated. Inspect the recorded hold and
the current task before taking further action. A repeated tool call for
the same message must return the original task.

### Assessment handoff on 15–16 December 2026

The original Russian message led to one change (SDV-69), a scope decision
by the project lead (SDV-70) and a clarification assessment by the
coordinator (SDV-71). The new native intent compared 22 input file digests.
It asked about outage boundaries, result eligibility and performance
evidence. The coordinator proposed answers in a single Inbox confirmation.

Operator interventions included correcting an unpublished field limit,
resuming the original message after verifying that no task existed,
handling truncated issue previews and restoring observation after the
engine returned questions. The obsolete disposition retry was cancelled
and the pending review restored.

On 16 December the owner selected **Confirm answers** at 08:25:20 UTC.
The worker resumed the same SDV-69 intent 7.6 seconds later without an
operator restart. The three recorded answers matched the reviewed document
verbatim. The audit contains one answer event for the combined proposal.
All 22 source files still matched the captured Git inputs. The owner's
confirmation covers these answers only.

At 08:32:23 UTC the worker returned the first requirements review. The
owner superseded an accidental approval and requested changes. The second
revision addressed R-01 with FR8 and FI-DIAG-01. The Product Lead marked
the finding fixed. The owner approved this revision and then User Stories.
Both transitions still needed a manual relay.

Domain Design retained the supplemental links from FR2 to US1.6 and FR8
to US1.7. Its independent review recorded READY with no findings. The
worker previously skipped formal decisions before reading their responses.
The installed project extension now routes them to the session at the open
gate. Its first live acceptance case is Domain Design to Units Generation.
No runtime verification, QA, sign-off or publication follows from these
document decisions.

### SDV-69 technical decision on 16 December

The worker resumed the approved Code Generation plan. It encountered
a mismatch between project-wide discovery and the planned Assessment
Unit scope. The previous free-text receipt lacked a message identifier.
The host recovered its exact text from the earlier completed turn and
preserved the accepted plan. The recovery required a worker correction.

Vision Pilot Component Engineer selected named modules in SDV-72. SDV
Verification Lead independently concurred in SDV-73. The planned six
modules include the recovery integration cases. The worker checked the
unchanged eight stories and 29 criteria and continued the original session
once with a technical response. The engine rejected an unnecessary unit
argument on the intent-wide question. The session corrected that request
before publication. One command request reached Inbox at 14:29:46 UTC.
No new plan decision was needed. No product tests ran during selection.

Before that request, Paperclip recorded eleven acceptances, four answers,
one rejection and an expired card. These include corrections and mandatory
engine checkpoints. They are interaction counts. There is no complete
decision denominator for this historical task. Do not report a percentage
from the number of cards, agents or tool calls.

## How the Vision decision pilot works

The M5 delivery worker watches one enrolled Requirements Analysis revision. Its input identifies the original owner decision, parent assignment, active intent, requirement text, native review receipt, verification record, baseline and fixed admission probe. The worker stops if any of these inputs changes.

1. The SDV Independent Reviewer reads the revised specification and records an opinion on each prior finding. A missing native review remains visible as a separate gap.
2. The SDV Engineering Coordinator reads the same evidence and the independent opinion. It decides whether the technical work is supported, needs repair or presents an unresolved choice.
3. Supported technical work can repeat the ten synthetic admission checks on a clean pinned baseline. The worker disables network and file writes and compares the entire log with the retained result. The check cannot qualify candidate code.
4. Correctable omissions return to the project lead. Conflicts and scope changes require an owner decision. The installed AI-DLC Inception workflow also requires a real human response at its formal checkpoint. Only the decision owner can answer in Inbox.

Each child task records a technical assessment. Completion of a child never approves its parent. The worker checks the assignment, successful run and agent-authored comment. A second attempt must inspect the evidence again. An uncertain write requires reconciliation before any retry.

The feature route follows one enrolled intent. It recognizes formal holds in Requirements Analysis, User Stories, Code Generation and Build and Test. Before assessing another checkpoint it checks the preceding owner decision, document revision and actual native stage. A rejection permits a revised assessment of the same stage. Acceptance permits the next planned stage. Content changes during an assessment stop that attempt.

### Returning an owner decision to AI-DLC

The local delivery worker handles confirmed acceptance at Requirements Analysis and User Stories. It verifies the human resolver, addressee, interaction, linked document revision, evidence and matching active intent. It accepts no free-form approval, agent verdict or earlier approval. For a rejection it leaves the feedback for revision.

The [offline handoff guide](vision-offline-handoff.md) covers the optional Code Generation and Build and Test handlers. The first requires fresh offline QA on the reviewed draft. The second requires a separate final decision on that evidence. An unchanged draft can also receive an independent standalone recheck. That route uses a scoped technical assessment and can only close the verification task. It cannot grant an owner acceptance or alter the feature's history.

The worker records the interaction ID before launching the native command. The first handoff may produce stories. The second may prepare the implementation plan. Neither grants authority for a new plan, a sign-off, publication, integration or deployment. The owner still decides formal checkpoints. Local verification uses the installed trusted hooks, network-disabled commands and a saved parent session so an independent reviewer can load its context.

An accepted Paperclip interaction alone does not prove a transition. Check the matching AI-DLC audit event, completed stage and next stage. Monitor the transfer receipt and the coordinator's assessment in the same assignment. A recorded launch with an unknown outcome requires reconciliation using the original receipt and native audit. Do not remove the claim to force a retry. The native run log and owner identifiers stay in private evidence storage.

### Reviewing a code plan

The worker checks the native plan question against the active intent, audit entry, plan, test instructions and questions file. The coordinator can return a technical omission to the project agent. The worker preserves the original and submits the clarification for a second assessment. If the remaining problem changes scope or cannot be resolved, stop for a decision.

The owner reads the resulting plan and clarification together on the parent task. Answer the two questions separately. Approving the plan allows implementation within that scope. Only an explicit personal contribution attestation for this change permits the named sign-off. A local-only choice withholds that authority. The observer records the human response against the original question ID, exact document revision and native content. A receipt alone does not run code generation or publish a change.

Run the isolated handoff checks from the repository root with `python3.12 -B -m unittest discover -s tests -p 'test_vision_*.py'`. These tests use fixtures. A live acceptance check also requires the matching independent review and next owner interaction in Paperclip.

The live Requirements Analysis exercise produced one independent opinion, one coordinator recommendation, ten matching baseline results and one owner request. The native reviewer session failed twice. Its missing verdict remains open as R-03. Recovery required an adjustment to the field limit, a fresh inspection on the same task after a stalled retry and support for the parent waking on child completion.

The owner accepted the revised requirements with R-03 visible. The native User Stories review completed independently. It covered six stories and 29 acceptance criteria. The next acceptance reached Code Generation. The coordinator flagged an ambiguous replay assertion. The project agent clarified that both publication paths must attempt all eight inputs exactly once, accept five in order and never replay any of the three failed payloads. The coordinator checked the clarification before the worker presented the plan. These findings qualify the handoffs only.

Keep the protected configuration and evidence with the private board backup. Test routing offline from the repository root with `python3.12 -B -m unittest discover -s tests -p 'test_vision_decisions.py'`.

### Starting the approved Perception change

The host verifies the answered owner interaction, the submitted document revision and the matching AI-DLC question. Compare the native question ID and content fingerprint if a new session displays it again. Deliver the recorded answer in the session holding that question. Check for one native approval event and an approved plan before allowing implementation. A refusal requires investigation. Never edit workflow receipts or substitute an agent's decision.

The specialist description must begin with `Vision regression delivery v1`, as required by the installed agent instructions. A separate enrollment binds Perception work to its parent, approved revision, request digest, project, role, workspace and evidence. The earlier Assessment test-only route retains its original checks. A retired assignment cannot keep an active input or execution request.

The engineer's dispatch verdict confirms launch only. The assigned AI-DLC developer writes the isolated candidate. Inspect the complete diff before signing. Keep automatic session files and logs in private evidence storage. Use a fresh clone of the exact signed candidate for offline verification. Compare the original behavior with the new checks, exercise both publication paths and retain the separate admission matrix. The reviewer must see the actual diff, QA verdict and logs for the same head and tree. Invalidate those verdicts if the revision changes.

For a long review, send the patch, both publishing loops, the client and the QA log in numbered parts. The reviewer must inspect every part in the same execution before recording a pass. A request for changes stops publication. If the task update fails, retain the original reviewer's comment and recorded verdict, reconcile the task status and return the findings to the developer. A status repair cannot grant approval. Run QA and independent review again on the replacement commit.

Paperclip allows a specialist to name only itself as the unblock owner when requesting changes. The project lead coordinates corrections. The specialist retains ownership of its finding. Preserve a blocked inspection when requesting fresh verification and use a distinct assignment for the new evidence. Check the returned task ID and evidence reference before waking an agent because Paperclip can reuse a recent open task with the same title.

## Who owns each handoff

### Decision authority across SDV Lab

The owner supplies intent and constraints once. The coordinator keeps one
parent task and returns the outcome in the original conversation. Direct
questions to project agents use the same parent and decision history.
Use the following division of work when configuring each project. A role
does not gain a tool or permission merely by appearing in this table.

| Accountable role | May decide within the approved scope | Must refer or stop |
| --- | --- | --- |
| SDV Engineering Coordinator · shared LLM | Route the request, identify affected projects, order dependencies and consolidate the response with links | Send unresolved conflicts between projects, priorities or system contracts to the owner |
| Project Agent · project LLM | Map use cases, requirements and design to code and tests. Allocate tasks, reconcile existing work and return local defects to the engineer | Refer changed behavior, acceptance criteria, architecture exceptions or ambiguous intent to the coordinator |
| Component Engineer · project LLM | Choose implementation details, propose the smallest compatible change, select an approved test method and fix local findings | Ask QA to challenge the method. Refer new dependencies, expanded write scope and changes to interfaces to the lead |
| Verification Lead · shared QA LLM | Independently assess scope and coverage, challenge omissions, require boundary and failure checks and request a correction | Reject weaker criteria, missing evidence and inconclusive results. Never accept a risk on behalf of the owner |
| Independent Reviewer · shared LLM | Review the complete diff, requirements, design, checks, revision and QA evidence. Return actionable findings to the team | Stop on a stale verdict, unresolved defect or incompatible design. Never review one's own work |
| AI-DLC session · project execution | Follow the authorized stage, produce artifacts, preserve traceability and stop at protected questions | Never manufacture an owner reply, signature, measurement or approval |
| Vision Runner and delivery worker · deterministic tools | Verify identity and hashes, deduplicate, route approved actions, run only authorized checks and preserve receipts | Stop on mismatched inputs or uncertain execution. No business decisions or waiver of tests |
| Engineering Owner · human | Set the outcome, choose material trade-offs, approve exceptions and grant explicit authority when needed | An engineering decision cannot grant DCO rights, publication, integration, hardware access or deployment |

### Route a decision once

1. Compare the request and current evidence against the accepted behavior,
   architecture, requirements, criteria and allowed files. Preserve the
   baseline and the identity of the original request.
2. Delegate a reversible, compatible choice to the accountable role. Keep
   technical options and corrections on the child tasks. QA checks the
   consequences independently. A deterministic tool validates both records.
3. If an implementation or test fails, preserve the failure and return it
   to Engineering. Invalidate affected verdicts before evaluating a new
   revision. Stop repeated attempts with identical inputs and no new evidence.
4. Separate technical faults from product choices. Reconcile a lost receipt
   from the original history. Do not send an approval request as a substitute
   for fixing a routing fault. Keep an ambiguous mutation on hold.
5. Escalate only what the team cannot resolve within the mandate. State
   the affected behavior, evidence, options, consequences, recommendation
   and what will continue independently. Keep mandatory authorization
   requests distinct from a request to choose a technical method.

### Delegated Unit verification in Vision Pilot

The implemented route covers an approved single service Unit with deferred
Python unittest selection and explicit test files. The worker verifies
the upstream requirement and story files, acceptance IDs, approved plan,
test instructions, isolated export and open PR exclusions. Engineering
chooses named modules or explicit files. QA independently checks the choice.
The host derives both commands from a closed list of files. Neither specialist
can supply arbitrary shell text. Their static inspection does not run tests.

When selection is still open after plan approval, the worker can ask the
specialists before implementation. At an existing readiness question, it
can continue the same session with their joint technical answer. Preserve
the original plan and the prior decision. Record the method and both run IDs
under `unit-method/`. A technical continuation has its own receipt under
`method-turn/`. Verify earlier answers without native message IDs against
the completed originating turn, the pinned question, exact response and
document revision. Never infer an answer from a stale open-question list.

The selected method names the entire planned Unit set, including its
integration tests. It uses isolated Python, disables bytecode and places
temporary files under the candidate. Temporary directory settings do not
isolate arbitrary filesystem access. Preserve the existing execution sandbox.
Keep the full regression and any required paired comparison separate.
The installed checkpoint protocol requires the owner to approve the exact
command once per intent and again if it changes. The worker must not convert
technical agreement into that permission. A changed requirement, test
obligation or criterion invalidates the method decision.

### Human by exception

The coordinator owns progress. After a verified pass, continue to the next
authorized step. A reporting gap is a task for the team. A technical
verdict cannot grant a signature, change a requirement, authorize a release
or permit access to hardware.

| Observation | Responsible role | Next action |
|---|---|---|
| Current check passed | Coordinator | Advance within the existing plan |
| Expected evidence missing | QA | Run the registered check and retain a receipt |
| Test or fixture failed | Engineering | Diagnose, repair within scope and hand the new revision to QA |
| Corrected revision | QA and Independent Reviewer | Verify the exact change and its regression evidence |
| Uncertain previous execution | Delivery worker | Reconcile the original operation before considering a retry |
| Required authority missing or material conflict unresolved | Coordinator | Present the owner with the specific decision, consequences and evidence |

For Vision, the QA agent requests the pinned Python source gate in fresh
offline copies of the baseline and reviewed candidate. Verify the identities
of the tests, status, skips, logs, interpreter, approved inputs and complete
candidate. A missing original test blocks progress even when the count rises.
For Assessment recovery, compare the same 1,024 synthetic inputs including
two outages. Check payloads, ordering, waits and existing diagnostics. Keep
the finite result separate from the signed 20-pair timing experiment.

Keep receipts under `offline-regression/<verification-id>/`. On resume and
before committing, compare the saved pass with the original suite logs,
reviewed pages, agent decisions and published document revisions. Do this
without waking agents again. An interrupted run without a result requires
investigation. Reuse an existing approval and the exact proof. If Build and
Test requested a failure disposition solely
because signed host evidence was unavailable, preserve the native decision,
withdraw only the worker's unanswered notification and request DCO authority
for the exact patch after successful QA and review. Never answer the native
question as a person. Keep hardware, publication, deployment and completion
out of this authorization. Return signed results to Build and Test before
considering publication. A failing check belongs with Engineering. A repair
that would invalidate an accepted Unit requires a new reviewed revision.

### Diagnose a completed performance comparison

The worker routes a valid inconclusive result or a measured regression
to the project team on the same parent. The original signed comparison
remains authoritative. A passing result retains the normal signed QA and
review route. Missing, damaged or conflicting evidence requires reconciliation.
The host never repeats an uncertain run.

| Assignment | Evidence and responsibility |
|---|---|
| Engineering | Inspect the changed path and the measurement adapter. Separate a possible cause from a demonstrated one |
| QA | Inspect the audit of every original run, the paired differences and the decision bounds |
| Independent review | Read every evidence page, challenge the explanations and identify any conflict |
| Project lead | Resolve the findings, name the next action, responsible role and stop condition |

For these assignments, `run_assignment` reads existing evidence. The
specialist records `investigate`, `repair` or `escalate` with a reason.
Investigation and correction remain with Engineering. Escalation needs
both the reviewer and the project lead to identify a decision outside
the delegated scope. The parent records the findings and a linked report.
Completing the children grants no authority to alter NFR2, rerun a sample,
approve delivery, publish a PR or access hardware.

The host pins the source, suite logs, comparison, original sample hashes,
approval document and role identities in `signed/performance-review/`.
On restart it reconciles the recorded assignments, run IDs and comments.
It checks the raw files at entry and before reporting. A previously signed
local run may enter this read-only route with its matching authorization,
commit and measurement receipts. Only after completing that analysis can
the worker withdraw its own redundant sign-off request. No owner reply
is recorded and this path cannot sign another commit.

An `investigate` decision schedules one bounded follow-up on the serial
Assessment adapter. Engineering examines the time between publications.
QA checks all pairs and the reviewer evaluates attribution. Subtract the
sum of receipt-to-acknowledgement latencies from elapsed time for each
run. Divide by the number of acknowledgements minus one. The first
receipt and last acknowledgement bound exactly that many gaps. The
average includes other loop work and cannot identify the cost of a
specific call. Unknown timing boundaries stop this calculation.

The follow-up ends with `unverified` when attribution is unsupported
or `repair` when all three roles identify a remedy. Neither outcome
changes the measured result. The host preserves the original review and
the follow-up independently. It cannot schedule a third analysis of the same records.

### Return a performance decision to the coordinator

The worker assigns the unresolved result to the SDV Engineering Coordinator.
The coordinator sees the exact revision, limits, original comparison and all
specialist findings. The worker verifies the assigned agent, successful run
and authored decision. A completed investigation alone cannot retire the work.
Natural language never authorizes a command. An offline procedure must match
the decision, evidence and protocol fingerprints before the host may use it.

For the Assessment guard experiment, Engineering and QA each request the
complete suites and a finite replay in separate network-denied processes.
Both verify the unchanged control and a disposable variant. Only the guard
after a validated publish acknowledgement differs. Each agent must independently
confirm readiness before measurement. Retain the signed source unchanged.

The host reserves one diagnostic comparison before launch. It alternates
control first and guard first for 20 pairs using the unchanged adapter.
For each arm divide elapsed time less total receipt-to-acknowledgement
latency by the number of results minus one. For each pair subtract the
control mean interval from the guard mean interval. A proposal requires
equivalent behavior, a strictly negative one-sided 97.5% paired Student
t upper bound with 19 degrees of freedom, QA and independent review.
The coordinator records the outcome on the original issue. This contrast
cannot establish NFR2 against the product baseline or sign a revision.
If execution disappears, preserve the partial data and investigate without
restarting the comparison. A worker restart observes the same reserved run.

A coordinator decision to return work to the project keeps the worker
active until it verifies the project lead's own task, run and comment.
The lead identifies any distinct engineering action. An independent
reviewer checks a proposed authority exception. The host links the
follow-up to the original issue and retains its decision fingerprint.
The project receipt closes the handoff only. The product remains in review.

An investigation of the retained Assessment results rechecks the signed
comparison, all 40 raw observation streams and both sets of authenticated
findings. It joins the original throughput and latency evidence with the
latency sums for the same runs. Reuse requires matching agent identity,
task, successful execution, review pages and original comment. The worker
reports what the data can establish without creating duplicate tasks or
treating a second reading of the records as new measurements.

### Escalate an exhausted performance investigation

The first inconclusive comparison stays with Engineering. If the bounded
experiment yields no supported proposal and the project has reconciled the
original results without resolving the gate, the worker requests a decision
brief from the SDV Engineering Coordinator. A confirmed authority conflict
also qualifies. A pending technical review or supported remedy takes priority.

Open **Inbox** and select the parent issue. The NFR2 question presents
the coordinator's recommendation, its rationale, options and a link to the
original evidence. The owner can defer the notice, request a broader design
proposal, request a review of the performance requirement or give a custom
direction. No choice accepts the candidate or grants a waiver.

The coordinator writes the assessment on a child issue. The local delivery
worker publishes it on the parent because Paperclip binds an agent's question
to its own issue. The worker checks the run and comment before publication.
One stable key binds the question to the evidence and recommendation.
On restart it reuses the same interaction and honors only the registered
owner's answer against the same document revision. The answer is recorded
under `signed/performance-review/resolution/exception/`.
It cannot resume the native sign-off step, launch tests, publish or deploy.

### Defer the Assessment notice

Only the registered owner's **Defer the recovery notice** option starts
this path. A recommendation, a free-text answer and the other options
cannot trigger it. The handler verifies the original candidate, evidence
and document revision. It relays the exact option label to AI-DLC with
the Inbox interaction ID as its relay session. A matching human turn and
one `WORKFLOW_PARKED` event must preserve the previous history. The native
park markers take precedence over the underlying Running stage status.

In **Tasks**, look for **Deferred** in **Backlog**. This Paperclip version
uses the backlog state and a label. Open the decision document for the
reason, original evidence and conditions for reconsideration. The same
issue, project, assignment and history remain available. No review or
acceptance gate is passed by deferral.

The worker sends an explicitly identified automation notice through the
owner's original chat. A stable request ID prevents duplicate messages.
It records `deferred` only after a successful coordinator run returns the
decision and evidence links. Receipts live in the `defer/` subdirectory
of the owner decision. On restart a matching audit or issue update is
reused. An ambiguous native write requires reconciliation before retry.
Reactivation requires a separate owner request. A deferred issue must
never be processed as a new backlog request.

### Delegate a bounded offline bug fix

In the Engineering Coordinator chat, request the observable behavior, state
the offline boundary and explicitly request a draft. For example, “Fix
Vision Pilot recovery after invalid input. Verify offline. Open a draft PR
after DCO. Reply in Russian.” The equivalent Russian draft instruction and
both response languages are supported. A chat language preference affects
only the acknowledgement and result. Keep **all documentation in English**,
including tasks, decisions, design notes, tests, reports and GitHub content.
Link the original message. Retain it unchanged as private provenance.

The coordinator maps the request to existing requirements and inspects a
read-only component catalog with feature_progress. It proposes one statement
or short line range through delegate_project_change. The host refreshes Git
main and open work on demand at preview and handoff. Large comparisons
require separate page reads by the coordinator and project lead. See the
[comparison rules](project-profile.md#compare-open-work-before-delegation).
The worker independently checks the owner message, run, project, Git revision,
source digest, open PRs, proposed files and lead pass. Only then does it
register the bounded scope, keyed by the chat request UUID or the immutable
comment ID when that UUID is absent. A replay must reproduce the same scope.
The task shows the selected files under **Offline change and acceptance
criteria**. A conflict or stale selection stops registration.

This route is separate from native AI-DLC approvals. A technical review
cannot grant DCO. Existing explicitly enrolled requests retain their original
scope. Other changes keep the native workflow. Never infer permission to
merge, deploy or access hardware.

1. Retain the source request, acceptance criteria, trace and lead decision.
   The host admits only an idle or verifiably parked predecessor. It registers
   the Paperclip external monitor when opening review. Only this monitor and
   its idle execution state can accompany a delegated request. An active
   assignment or unrelated recovery action cannot authorize another run.
2. The component engineer submits one anchored edit, a new regression module
   and a design note through the assigned tool. Each isolated preview must
   reproduce the failure on unchanged source before the full suite passes.
   Failed previews permit up to two distinct corrections.
   The runner accepts a leading SPDX comment before the Markdown title.
   If the previous validator rejected that comment before testing, the host
   verifies the original agent, proposal and revision decision. A separate
   engineering assignment can recheck those same bytes. The first attempt
   stays in the history and grants no verification credit.
   Anchored replacements must stay under 2,000 characters. For a new
   standalone module the 14,000-character limit applies to the complete
   proposal including tests and the design note. A recheck of an earlier
   module length rejection verifies the original page receipts and tests
   the saved bytes first. The engineer must read every page again.
   A recorded failure permits up to two distinct corrections.
3. Keep the candidate local pending DCO. QA and the reviewer can assess the
   frozen tree while waiting. The owner must confirm submission rights and
   sign-off separately for this scope. Never infer consent from tests.
   Open **Inbox** and select **Contribution and DCO** to inspect the exact
   patch, report and log. **Authorize sign-off** applies only to that tree.
   **Keep local** with a reason stops publication. During the wait, the
   worker keeps a scheduled review path in Paperclip. It renews the daily
   check within an hour of expiry. Once the owner responds, the worker
   verifies the owner, document revision, tree and outcome. An accepted
   decision replaces that schedule with the verification timer in one update.
   If a previous worker cleared the timer and Paperclip blocked the task,
   recovery requires the exact consumed interaction and a successful
   corrective run for that same task and lead. The worker restores both
   status and timer together. An unrelated blocker, missing decision or
   changed candidate stops the transition. Never resubmit the owner decision.
4. With authority, pin the commit and compare clean baseline and candidate
   checkouts. QA reruns the exact revision and an independent reviewer reads
   the full diff and evidence. A failed gate stops publication.
   The signed checks report records the commit, tree, DCO trailer and test
   logs before QA. Both specialists inspect every page of the patch with
   the assertions and documentation. A prior incomplete evidence package
   remains in the history. Its finding follows the unchanged commit to a
   fresh QA run. Only a new pass with the complete evidence can supersede it.
   The reviewer receives both the finding and the new QA result.
   Include the signed checks report body and the original Git commit body
   alongside their identifiers. The worker verifies the document revision,
   digest, Git object ID, tree and trailer before dispatch. An isolated
   reviewer can inspect those inputs without repository or host access.
   When an earlier packet lacked those objects, keep the original finding
   and bind the new review to the same patch, commit and passing QA run.
5. Only an explicit draft grant allows a new branch and draft PR after a
   fresh check of the target and competing work. Check the remote head,
   attach the report and log and reconcile the coordinator reply. Done
   describes delivery of the draft. No merge or deployment is included.
   The coordinator reads the completed handoff using `feature_progress`.
   The worker checks the actual reply for the issue and exact report,
   log and PR destinations. If the first completion reply lacks links,
   it posts one identified automation notice in the originating private
   chat. Only a successful coordinator reply tied to that notice counts.
   A retry cannot reopen the task or republish the branch or PR.

   If the Git push or draft creation command times out, preserve the
   journal and read back the remote result. Continue only after confirming
   the exact branch and commit for a push, or one open draft on the
   intended repository, base and head for PR creation. Missing, ambiguous
   or inconsistent evidence stops delivery. Never repeat the write to
   discover whether it succeeded. Run the [offline rehearsal](engineering-rehearsal.md)
   before trying this path on a live request.

The protected host enrollment directory under
`evidence/coordinator/delegations/<client request ID>/` contains the scope,
single parent binding and separate DCO record. A chat message alone cannot
create a grant. Reuse the same request ID when reconciling a lost response.
Never use an automation event as a human decision in AI-DLC.

Install on an idle delivery worker. After restart the worker may already
be processing a saved assignment. A ready worker with active assignments
is healthy. Keep its existing task and run identity.

### Return a delegated change before signing

The original request, project, commit, file list, acceptance criteria and
draft limit stay fixed. The engineer receives the pinned component entry
point, runtime, protocol and offline fixtures as read-only evidence where
available. Tests must use local fakes at external boundaries. No new
production dependency or permission follows from a finding.

| Observed event | Worker action | Evidence retained |
| --- | --- | --- |
| QA or independent review requests a revision | Verify the actual child, assigned specialist, inspected packet, successful run and matching comment. Check any QA receipt against the sealed tree. | Original decision, test output and patch |
| Valid return before contribution | Recheck Git and specification pins. Start a fresh attempt under the same parent from the last successful proposal. | Revision history and original source hashes |
| Engineering proposes a correction | Accept only the enrolled anchor, test module and note. Reject unchanged or previously rejected file sets. Reproduce the original failure and run the offline suite again. | Distinct preview and candidate tree |
| Corrected candidate | Run independent QA and review again. Retire the earlier blocked check only after both pass. | Links to every previous finding and current verdict |
| Verified tree | Present one contribution decision for the final tree. Repeat tests and both reviews on the resulting commit before draft publication and chat delivery. | Decision, commit, signed checks, report, log, PR and chat receipt |
| Two returns still leave a finding | Block the parent with the outstanding task and recommended scope review. | Unresolved decision and prior attempts |

Each attempt lives under the previous attempt's `revision/` directory.
The worker follows a revision only after the final `feedback.json` receipt
matches its parent, tree, patch digest and enrollment. Partial preparation
does not advance the pointer. The original issue owns all contribution
decisions and the final reply. A changed input, missing proof, unrelated
hold or prior contribution authority prevents an automatic return.
A signed candidate cannot silently acquire new code under old consent.
The registered timer can be extended once for a review cycle. Reconcile
the Board policy before repeating any interrupted operation.

### Resolve review findings and accept an ordinary Unit

Read the individual findings as well as the review verdict. A READY
advisory review can still report an uncovered acceptance criterion. The
worker separates file corrections, evidence questions and conflicts. The
registered Vision workflow supports one serial service Unit with an approved
test selection. A correction can cover multiple findings on up to three
reviewed implementation, test, replay or documentation files named in the
plan. The I1 coverage gap retains its narrower single-method procedure.
Critical, ambiguous or out-of-scope work, conflicting requirements, changes
to acceptance or the plan and unresolved review decisions stop automation.

1. Bind the finding to the native review, original proof, input hashes,
   registered Unit and approved plan. Route a matching finding before
   publishing the Unit question. For an existing request, withdraw only
   the original unanswered card made by this worker. Preserve its history.
2. The engineer supplies exact replacements using the assignment format.
   The host checks unique anchors, file scope, function signatures, imports
   and retention of existing assertions. The tool allows up to three
   different isolated previews. An uncertain attempt stops the process.
3. QA reads the correction and runs the same command in a fresh copy. A
   separate reviewer inspects the finding, code and both results. Require
   three independent authenticated runs and the same source hashes.
4. Apply only the reviewed edits to the working candidate. Refresh the
   AI-DLC checkpoint in the existing session and follow any required
   native recheck. A verification observation on the code summary goes
   to Engineering, QA and an independent reviewer with the existing proof.
   Each must identify every finding and distinguish the Unit result from
   deferred checks. Reading a receipt never launches another test.
5. Before accepting a Unit, recheck the autonomous grant, the current
   native status, command, source, plan and review dispositions. Require
   a verified ordinary Unit with no remaining conflicts. Keep a required
   human decision, skeleton or unfinished review outside this path.
   Withdraw only a superseded, unanswered request issued by this worker.
   Record the automatic decision through the AI-DLC checkpoint command
   without a person response. Never resolve a Board interaction as accepted.
6. Publish the automatic acceptance, linked decisions, log and remaining
   limits in the parent task. Resume the original session for Build and
   Test. Signing, paired comparison, publication and deployment keep
   their existing authorization boundaries.

The private evidence is retained under `review-returns/<interaction>/`.
When AI-DLC retains the checkpoint fingerprint, require a new verification
ID and a native change receipt before verification. Recompute the original
and corrected source listings and match both digests. Keep the independent
review and new proof linked in `source-proof.json`.
On restart reconcile each existing assignment, preview and checkpoint.
Stop on a stale proof, disagreement or a missing receipt. A Unit check
does not replace full regression, the performance comparison or hardware
verification.

Automatic decisions live in `automatic-units/<interaction>/`. The worker
records intent before calling the engine. After interruption it requires
exactly one matching autonomous approval receipt with the same verification
ID, fingerprint and command digest. A missing or ambiguous receipt requires
reconciliation. Never resend an uncertain approval or restart a stage.

The candidate export contains the repository's original files. AI-DLC may
report these as outside the Unit when the export arrived after the stage
started. Accept one such notice only when the complete listing matches
the unchanged Git blobs at the pinned base, the manifest names exactly
the reviewed changes and the full candidate still matches QA. Check the
native digest over every path, including any omitted by the display limit.
Keep the reconciliation in `unchanged-export.json`.

### Recover a missing comparison input

The worker accepts a verification command only when the Board interaction,
document revision, native question, session, response message, exact command
and SHA-256 agree. It consumes one receipt and preserves the earlier approval.
Reconcile a missing or ambiguous receipt before proceeding. Never resend it.

If Assessment I3 stops for unavailable baseline source, keep the approved
plan, verification command, criteria and draft. Read the original Assessment
and common Python packages from the pinned Git objects. The host checks a
read-only copy under `.tmp/verification-base/<commit>` in the candidate
before and after the handoff. No Git metadata is copied. Only the exact
verified files are excluded from the patch. An unexpected file remains
visible to the scope check. The signed candidate suite uses the same input.

Engineering selects how to isolate the two real source trees. QA separately
reviews source identity, state isolation, equal stimuli, complete payloads
and existing diagnostic behavior. Inspect both decisions under the parent
issue and the host receipts under `unit-parity/`. Agreement allows one
technical reply to the paused Unit in the original session. Disagreement or
changed inputs stop the handoff. These reviews do not establish a test pass,
waive the paired performance comparison or grant signing or publication rights.

## How to measure progress

The operating target is at least 95% of delivery decisions resolved by
the team without a person. Keep a second measure for the proportion of
requests completed without any follow-up question. One request with many
automatic steps can still impose repeated interruptions.

Count one decision per parent, decision type and substantive revision.
Count Engineering plus QA on one method as one team decision. Count
technical escalations, product decisions and mandatory owner approvals
separately. Include all three human categories in the denominator. The
initial request, status reads, retries, expired cards, duplicate answers,
tool calls and log entries do not add decisions. Record manual repairs
and pauses separately so failures cannot improve the reported outcome.
Report unknown coverage and incomplete requests alongside the rate.
For each project, review the last 20 completed changes and the raw counts
before drawing conclusions. Never remove a control to meet the target.

For each request, retain one chain from user intent through use case, requirement, architecture, design, implementation, test case, observed result and review. A link to source code cannot replace a readable contract or design decision.

Record elapsed time, routine handoffs made by a person, escalations with reasons, work repeated after restart, failed checks and regressions found after acceptance. Target zero routine handoffs, zero duplicate assignments and zero reused verdicts after a candidate changes. Treat missing evidence as unknown.

Update a step only when its exit condition has supporting evidence. Record the date, owner, tested revision, result, remaining gap and next action. Preserve earlier decisions and their original report revisions. Keep the pilot evidence, approved configuration and recovery instructions together.

## Native analysis with delegated delivery

The Vision Pilot experiment starts with one owner request to the
Engineering Coordinator. Its first supported addition is an offline
Python helper, a matching unit test and one design note. Existing files,
other branches and the running system must remain untouched. This route
is separate from the existing line-based repair flow.

With a registered [Phase 1.2 profile](project-profile.md#phase-12-request-analysis),
describe the behavior directly. If a draft is intended, state the offline
boundary and the publication request. The coordinator derives the scope.
For example, a request to add a shadow plan availability diagnostic can
include “Prepare an offline draft PR.” The owner still signs off on the
exact contribution separately.

The earlier explicit format remains supported for requests that already
include all three paths, trace, native stop and draft instruction. Preserve
those records on resumption. Never add those instructions on the owner's
behalf or supply a fictitious source location.

| Where to look | What counts as evidence |
| --- | --- |
| Coordinator chat and project lead assignment | One source message and lead decision, a registered profile, pinned source files and the open draft list |
| Native requirements and independent review | The gate, passing sensors, independent product review and the exact native documents, followed by a conductor park without any human response |
| Delegated engineering decisions and design | Separate read-only AI-DLC role sessions covering stories, design, planning and review, followed by a Paperclip coordinator assessment |
| Offline change and acceptance criteria | Exact file list, base revision, acceptance checks and delivery limits |
| Pre-commit review | Failing baseline control, passing proposal, QA and separate review of the proposed tree |
| Inbox, Contribution and DCO | The owner's only routine decision, bound to the exact tree, patch and document revision |
| Verification report, log and coordinator chat | New checks and two specialist verdicts on the signed commit, one draft with that head and a verified reply |

The native ledger stops at Requirements Analysis. The conductor never
submits an answer or credits a role opinion to the owner. Advisory roles
use the installed AI-DLC methods in isolated Codex sessions. They do not
create native lifecycle entries. Engineering, QA and independent review
remain assigned Paperclip tasks. A conflict, incomplete evidence or an
unexpected owner interaction stops the transfer. Resolve the specific
blocker before resuming the saved intake.

### Unanswered technical questions

A native stop to ask a question is different from a reviewed stage. The
[question handler](../../scripts/engineering/project_questions.py) recognizes
a running Requirements Analysis stage with a recorded answer-mode prompt
and an unanswered question file. It pins the native session, question,
audit and documents. It rejects a partially answered question set, a failed
review, an unexpected transition or a changed source snapshot. The conductor
parks the original session without writing an answer. Its history stays
incomplete and available for inspection.

For a new offline addition within the reviewed scope, the architect chooses
an interface, the product agent translates it into measurable requirements
and an independent product lead checks them. The team can use comparable
helpers from pinned draft heads as examples. Drafts cannot override the
accepted requirements. The project records delegated requirements and
reviews separately from the native ledger. The coordinator still checks
readiness for engineering.

### Return a finding to its authors

The independent product lead checks the clarification. The independent
architecture reviewer checks the design. A `RETURN` sends the latest finding
and earlier findings back to the product and architecture roles. The
authors replace the affected text, explain which clauses resolve each
finding and retain the original acceptance criteria. The reviewer checks
the replacement in a separate session. Only a `PASS` can advance the work.

Each clarification or delegated design correction allows four evaluations
including the initial review. A repeated finding (ignoring case, spacing
and punctuation) or an exhausted budget pauses delivery. The coordinator
chat receives a link to the technical finding. No routine approval is
requested. The coordinator's own readiness check allows one correction.

For an offline addition with completed native requirements, a technical
conflict after two full rounds of design review goes to the project's
registered Engineering Lead. The worker checks the same request, source
and draft revisions, published requirements and all twelve advisory
receipts. It opens one child under the original task. A separate receipt
binds the lead's decision to the inspected pages, agent run and comment.
Replaying the poll cannot create a second assignment or continuation.

The architect replaces conflicting clauses in one current design. The
architecture reviewer checks that replacement independently. The team
can make up to three attempts and must stop on a repeated finding. Only
a passing review can return to the coordinator for readiness assessment.
The original intake and advisory sessions stay intact. A blocked lead,
changed evidence or a missing receipt cannot authorize engineering.
Clarification, owner conflict and interrupted execution retain their own
recovery paths. The lead cannot grant a signature or change the scope.

An explicit `ESCALATE` signals a conflict over intent, contract, behavior,
risk or authority. The worker attaches the evidence and publishes one
owner question in Inbox, tied to that document revision. The owner can
retain scope and defer the conflict or request an impact analysis. The
answer records direction for a subsequent review. Delivery stays paused.
Only the separate DCO action can authorize signing the exact contribution.

### Keep the evidence consistent between roles

For a diagnostic addition selected by the registered profile, the host
derives the read set from the inspected module, component references,
entry point, validator and test fixtures. It includes applicable runtime
and test files from the same Git snapshot. The host checks membership,
content hashes and page capacity before delegation. No reference can
be a proposed write. A draft diff remains advisory.

The product and architecture roles, the independent design reviewer
and the coordinator receive these sources. The transfer records the
path and hash of each reference. Engineering and both verification
rounds read the same files from the isolated candidate. QA and the
reviewer inspect the patch and the source pages before passing a tree.
An earlier opinion cannot establish a test result on a new tree.

### Delayed or interrupted native intake

The handoff keeps the original Requirements Analysis process under
supervision. After 30 minutes it records `native-wait.json` and waits
up to another 30 minutes for that same process. A successful exit still
requires the original task, source, intent and stage checks. At the final
deadline the driver stops the private process group it launched and waits
for its child to exit. `native-exit.json` distinguishes a completed turn,
a failed exit and an expired deadline. An expired or failed attempt cannot
authorize a handoff, even if a partial answer remains on disk.

On an interrupted transfer the worker preserves the hold, records
`native_hold` and queues a factual coordinator notice. An idle assignment
can move from Backlog to Blocked through a Board-owned status update.
The update does not assign a repair to the lead. A reviewer's recorded
conflict follows its existing review and Inbox route. A transient hard
link to the handoff reservation still denotes exclusive work in progress.
The worker skips an unsent pause notice once its matching hold has cleared.

For an automatically routed first analysis, the worker can reconcile
one late answer after both original processes have stopped. The saved
process identity, completed transcript, exact final message, unanswered
native question, original owner request, lead review and source pins must
agree. The worker shares the operator's recovery lock and records the
attempt in `native-intake/reconcile.json`. It resumes the same question.
It never sends a signal using a saved PID, launches a second analysis,
answers for the owner or accepts an unrelated blocker. Missing proof,
later work or an uncertain launch leaves the original request on hold.

An isolated handoff can be running while the polling worker reports
zero active jobs. The installer checks the driver's lock before stopping
the worker and holds it during file replacement.
The coordinator reports status in the requested chat language. The
task, decision records and evidence remain in English. A status message
grants no authority to retry a write, sign a commit or change the bench.

### Restore a paused intake

Use the [recovery tool](../../scripts/engineering/project_recovery.py)
for a verified question stop or a reserved offline handoff. Use
the registered task UUID, the existing service environment and the same
worker installation. Run the read-only check first. Use resume only when
the operator has authorized continuing the task.

```sh
python3.12 -IB "$worker/project_recovery.py" "$task_id" check
python3.12 -IB "$worker/project_recovery.py" "$task_id" resume
```

The check binds the original chat, assignment, scope review, unchanged Git
inputs and native stop. Both previous processes must have exited. A pending
owner decision or unrelated recovery action prevents resumption. A scheduled
monitor replaces an unowned wait and Paperclip must confirm the new review
path before the driver proceeds. Its journal preserves the old hold and the
new process identity. Never remove a hold, retry a launch with an unknown
outcome or submit a native answer to repair a technical interruption.

For a historical clarification that stopped after two distinct returns,
the check reconstructs the six role inputs and verifies the recorded
events, outputs, session identities and receipts. Both independent
findings must match the saved record. Any signed work, later delivery
step, pending decision, missing evidence or changed input stops recovery.
The first new session belongs to the architect. The original six sessions,
unanswered question and native park remain intact. Repeating resume
reuses the existing handoff receipt.

For a historical review with incomplete sources, check the exact inputs
of the old clarification, design and both returned revisions. The driver
only accepts a complete history with a matching published requirements
revision. The expanded packet must supply a missing reference cited by
the reviewer. Preserve the old decisions and send the returned design
to its authors for a replacement and fresh independent review. An
accepted verdict, partial history, changed review, competing write,
owner interaction or changed baseline prevents this route.

If a driver stopped after the coordinator accepted the design, the same
command checks the reservation against its original task and message.
It verifies the parked history, source hashes and registered scope. The
continuation checks the original owner request and published document
revisions again before passing control to engineering. The reservation
stays in place during offline verification. The worker releases it only
after QA and independent review accept the same tree.

The driver waits for active work. A restored task can retain a scheduled
repair for an action Paperclip already cancelled when it installed the
monitor. Only a matching system retry with no start time, a successful
source run and the cancellation event for that exact action qualifies
for retirement. The driver checks the live state again, records one
cancellation attempt and waits for Paperclip to release the task. An
unrelated retry, checkout or owner interaction cannot be cancelled by
this path. Inspect the retained receipts if the outcome is uncertain.

A legacy cancellation can move the task to Blocked. The adapter restores
the scheduled review monitor only when the system action, task version,
original assignee and cancellation receipt match. Both run events must
be lifecycle events with no evidence of provider activity. A start time,
process, tool event, session, usage, new task activity or dependency
prevents this recovery. The cancelled retry stays cancelled. No provider
work is replayed. A new monitor receipt records the outcome.

Look in the original coordinator chat for progress and pause notices. Each
notice has its own request ID. A busy chat delays delivery. The task carries
the technical decision, the reviewed scope and subsequent evidence. DCO is
still required on the exact candidate before a commit or draft publication.

The delivery worker starts the [adapter](../../scripts/engineering/project_handoff.py)
under a workspace lock. It journals the coordinator message and the
native intent once. Subsequent worker polls observe that launch without
repeating the scope review or Git discovery. The adapter rechecks the
pinned sources at each delivery boundary. Its [transfer checks](../../scripts/engineering/project_transfer.py)
verify the parked journal, project scope, documents, review receipts and
candidate. The adapter reserves only the current issue through pre-commit
review. Its release returns control to the installed DCO handler. A hold
belonging to another process must never be cleared. A pending launch
with no receipt needs reconciliation, never another launch. A complete
receipt is reusable only with the same request, inputs and role outputs.

The coordinator registers the addition without a line selection. Before
creating a task, the tool checks the original three paths against the
component entry point and the requested trace. It copies the exact paths
into the English criteria if the summary omits them. The host checks both
Git and open work again. The isolated adapter loads the same pinned delivery
and QA modules as the worker. If the client omits a valid transport UUID,
the verified message UUID identifies the request.

Keep the worker, profile, tool and adapter versions together. Local
qualification against an existing host does not install a new version.
For a split intake on an older host, retain both the delivery request
and the coordinator's analysis assignment. Count that run separately
from a clean single-message qualification. No merge or deployment follows.
