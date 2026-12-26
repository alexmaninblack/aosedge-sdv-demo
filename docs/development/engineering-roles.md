<!-- SPDX-FileCopyrightText: 2026 EPAM Systems, Inc. -->
<!-- SPDX-License-Identifier: MIT -->

# Who delivers a Vision Pilot change?

**26 December 2026 · Phase 1.4 closed for offline additions.** Perception
and Assessment used the same team. See the [live delivery results](#live-delivery-results)
for the current assignments or the [earlier comparison](#what-the-two-requests-prove)
for the reasons behind the [role policy](#how-the-local-policy-works).

## Live delivery results

| Work | Perception · SDV-233 | Assessment · SDV-241 |
| --- | --- | --- |
| Observable behavior | Check both saved image shapes after JPEG decoding. | Classify a saved scene only after validating the complete Assessment. |
| Trace | VP-UC-01 → VP-RQ-02 → Perception input and models → VP-TC-02 | VP-UC-02 → VP-RQ-04 → Assessment interfaces → VP-TC-04 |
| Project scope / coordinator readiness | SDV-234 / SDV-235 | SDV-242 / SDV-243 |
| Implementation | SDV-236 | SDV-244 |
| Unsigned QA / independent review | SDV-237 / SDV-238 | SDV-245 / SDV-246 |
| Commit QA / independent review | SDV-239 / SDV-240 | SDV-247 / SDV-248 |
| QA challenge | Reject a height of 720.0 in either position. Check a valid pair after an invalid one. | Classify a clear road with an invalid path as LEAD_ONLY. Reject infinite timing before using either flag. Check recovery. |
| Result | [Draft 21](https://github.com/alexmaninblack/vision-pilot-services/pull/21) · 59 passing tests on `1e976bc2f`, repeated by QA | [Draft 22](https://github.com/alexmaninblack/vision-pilot-services/pull/22) · 65 passing tests on `abbd34bb9`, repeated by QA |

Each delivery had nine linked Paperclip runs. The coordinator took the
request, assessed readiness and returned the result. The lead checked
scope. The engineer implemented the change. QA and review each ran twice.
The five Codex agents used the configured models and reasoning levels.
The registered process runner remained available for protocol checks.
The delivery worker and the QA tool executed the candidate tests.

AWS AI-DLC parked at Requirements Analysis. Paperclip recorded subsequent
work separately. Each design used five delegated sessions. Product wrote
the story. One architect session covered domain, units and contracts.
Another covered functional and nonfunctional design. A planner sequenced
delivery and an independent reviewer assessed the complete design.
Both leads recorded no platform impact. No clarification, platform
consultation or arbitration was needed. These are launch records for the
specialists. The earlier requests needed more work and do not provide a
like-for-like cost comparison.

**Keep distinct decisions.** The coordinator owns routing. The lead owns
repository impact, including overlap with open drafts. Reuse that decision
unless the inputs or findings change. Keep mechanical digest checks in
tools. QA challenges coverage and the reviewer independently evaluates
the exact change. An additional permanent project agent is unnecessary
for these two paths.

**Track support separately.** Each tree required one owner DCO. The
Assessment count excludes the early rejected intake. A repair resumed
the original message. A second repair restored the missing specification
record after delivery. The [qualification plan](../planning/active/sdv-engineering-team.md#phase-15-qualification)
covers both failures.

## What the two requests prove

**Earlier comparison, 25 December 2026.** This section records the
pre-policy evidence from the [previous checkpoint](engineering-checkpoint.md).

| | Assessment · SDV-216 | Perception · SDV-224 |
| --- | --- | --- |
| User need | Tell whether a saved result lacks context. Reject malformed input before classifying it. | Tell whether a byte count fits one unpadded FP32 input. Reject invalid types and negative values. |
| Trace | VP-UC-02 → VP-RQ-03 → Assessment interfaces → VP-TC-03 | VP-UC-01 → VP-RQ-02 → Perception input and models → VP-TC-02 |
| Expected behavior | Only the valid unavailable result with the context-unavailable reason returns true. | Exactly 6,291,456 bytes fits. One byte either side gives a different label. |
| Change | One helper, one test file and a design note | One helper, one test file and a design note |
| Baseline / candidate / independent rerun | 54 / 64 / 64 tests passed | 54 / 58 / 58 tests passed |
| Reviewed revision | [403d32390](https://github.com/alexmaninblack/vision-pilot-services/commit/403d3239073762ccf36bdb0b303237011405e5d3) · [draft 19](https://github.com/alexmaninblack/vision-pilot-services/pull/19) | [13458247e](https://github.com/alexmaninblack/vision-pilot-services/commit/13458247e08cb82c9b44fc2af6841f69ae10cf88) · [draft 20](https://github.com/alexmaninblack/vision-pilot-services/pull/20) |

Both used the same registered [Vision profile](../../scripts/engineering/profiles/vision-pilot.json)
and [team](../../scripts/engineering/paperclip/team.json). The comparison
checks the original intake, assignment and final reply records. The
counts below refer to work linked directly to those decisions. They
exclude background activity and internal native engine operations.

## Who did the work

| Responsibility | Input and decision | Assessment | Perception | Output and fallback |
| --- | --- | --- | --- | --- |
| Engineering Coordinator | Read the original message and match its behavior to the catalog. | SDV-216 | SDV-224 | One parent with a proposed trace. Resolve ambiguity before assigning. |
| Project Agent | Inspect pinned source, contracts and open drafts. | SDV-217 | SDV-225 | Scope verdict. Return an overlap or boundary conflict. |
| Requirements Engineer | Define observable acceptance examples. The lead is accountable and product sessions supply the analysis. | Two clarification rounds and one story | One story in each of two design rounds | Preserve the customer criteria. Escalate a real change in meaning. |
| Software Architect | Resolve units, interfaces, error behavior, dependencies and verification strategy. | Validate the complete message before classification. | Local exact integer check and built-in ValueError. | A separate architecture review accepts the design or sends specific findings back. |
| Engineering Lead duty | Resolve a conflict within existing requirements. | No arbitration assignment | SDV-226, same Project Agent as SDV-225 in a fresh session | A revised design must pass a new review. The lead cannot approve their own correction. |
| Coordinator readiness check | Compare the proposal with the original message, scope and outstanding findings. | SDV-218 | SDV-227 | Return to the project. This decision grants no signing or release rights. |
| Software Engineer | Implement the bounded change and show that the added checks detect missing behavior on the base. | SDV-219, ten expected failures | SDV-228, four expected failures | Patch, tests and documentation. Repair defects in the assigned scope. |
| Verification Engineer / Independent Reviewer | Challenge coverage, review the exact unsigned tree and compare results. | SDV-220 / SDV-221 | SDV-229 / SDV-230 | Two verdicts. Return material gaps to Engineering. |
| Human owner | Authorize one contribution tree in Paperclip. | One DCO | One DCO | No reuse across trees. No merge or deployment authority. |
| Delivery worker and QA | Commit the authorized tree. Run baseline and candidate checks. QA reruns the candidate independently. | SDV-222 | SDV-231 | Test evidence and QA verdict for the exact commit. Hold on any mismatch. |
| Independent Reviewer | Inspect the commit, test evidence, signed-checks revision and QA opinion. | SDV-223 | SDV-232 | Independent verdict before draft publication. Recheck after a correction. |
| Publisher and Coordinator | Bind the draft head, report and log to the original request. | Draft 19 and chat reply | Draft 20 and chat reply | Reconcile existing records before retrying. Neither reply qualifies a release. |

## Where the agents actually run

Paperclip showed five Codex agents and one process. The 19 linked runs
comprised nine for Assessment and ten for Perception. Each run's model
in the usage record and effort in the invocation arguments matched the
configured values at inspection. Several chat runs had two invocation
events. Count each run once. QA, implementation and review used different
agents, tasks and sessions. The project lead and Engineering Lead used
one identity for different duties.

| Execution path | Configured model and effort | What controls it |
| --- | --- | --- |
| Coordinator | gpt-6.3-astra / max | Paperclip agent settings |
| Project Agent, Component Engineer, Verification Lead | gpt-6.2-sol / high | Separate Paperclip settings for each agent |
| Independent Reviewer | gpt-6.3-astra / high | Paperclip agent settings |
| Native Requirements Analysis | gpt-6.1-sol / medium | [Native command](../../scripts/engineering/vision_relay.py). Source setting only. The comparison did not recover an independent provider receipt. |
| Delegated AI-DLC specialists | gpt-6.2-sol / high | [Host role launcher](../../scripts/engineering/project_roles.py). The launch binding and retained receipt agree. These are isolated Codex sessions. |
| AI-DLC Vision Runner | No model | Registered process for separate protocol checks. The [delivery worker](../../scripts/engineering/project_finish.py) and the assigned QA tool ran the candidate checks here. |

Native AWS AI-DLC parked at Requirements Analysis in both histories.
Paperclip recorded the following work separately. The delegated opinions
are technical advice. They supply no native gate approvals.

| Delegated specialist | Assessment | Perception | Decision boundary |
| --- | --- | --- | --- |
| Product | 3 | 2 | Clarification and stories |
| Product lead | 2 | 0 | Review clarification against the original request |
| Architect | 4 | 5 | Domain, contract and functional design, plus directed corrections |
| Delivery | 1 | 2 | Sequence work and define evidence |
| Infrastructure | 1 | 2 | Check whether platform work applies |
| Architecture reviewer | 1 | 3 | Evaluate the proposed design independently |
| **Distinct advisory sessions** | **12** | **14** | **26 unique session receipts** |

## What to keep and what to change

1. **Keep one lead and clarify who decides.** The profile assigns project,
   requirements and architecture accountability to the same lead.
   The lead, product specialist and coordinator each revisit scope.
   Have the coordinator own routing, the lead own project impact and
   the requirements specialist own measurable behavior. Reopen scope
   only when the evidence changes. Treat the Engineering Lead as a duty
   with a fresh assignment. Route an unresolved product trade-off to
   the human with options and a recommendation.
2. **Return findings to the affected author.** In Assessment, late native
   analysis required recovery. The product lead returned incomplete
   malformed-input and boundary examples. In Perception two design
   reviews found conflicting validation rules. The first return repeated
   all six design sessions. After arbitration the architect revised the
   affected pages and a fresh architecture reviewer passed them. Use
   dependency checks before retaining unaffected work. Revisit stories,
   planning or infrastructure when their inputs change.
3. **Make infrastructure conditional.** Three infrastructure sessions
   found no platform work in these isolated requests. Record an explicit
   applicability decision. Ask a specialist about changed interfaces,
   permissions, dependencies, packaging or target behavior and any
   uncertain impact.
4. **Preserve independent checks.** The architecture reviewer checks a
   design. The final reviewer checks a concrete implementation. Unsigned
   review protects the signer. Post-signature verification protects the
   exact commit. A separate QA execution of the same suite does not
   establish independent test design. Record an additional QA challenge
   or a reasoned coverage assessment for each changed acceptance rule.
5. **Expose the actual team.** The [profile validator](../../scripts/engineering/project_profile.py)
   requires a fixed role map. Paperclip settings do not control the
   delegated roles or native launcher. Resolve each duty to its
   accountable agent, executing session or tool, allowed actions,
   model, effort, inputs and fallback. Retain the effective settings
   with the decision. Keep private identities outside Git.

## How the local policy works

Start with the [team policy](../../scripts/engineering/paperclip/team.json).
Run the following command at the repository root to see one row per
agent or session, its responsibility, executor, model and reasoning effort.

```sh
python3.12 -IB scripts/engineering/project_team.py --profile vision-pilot
```

The `agents` section describes the expected Paperclip configuration.
Check actual runs in Paperclip. The installer leaves agent models,
connections and thinking effort alone. The `sessions` section supplies
the native and delegated launchers. The host installer includes one
manifest-tracked copy of the policy. The [reader](../../scripts/engineering/project_team.py)
rejects conflicting copies, extra specialist commands and changes to
decision rights. A model change updates the team digest independently
of the product profile. Keep the corresponding policy with each archive.

The native intent records the requested settings. A delegated receipt
binds its instructions, evidence, session, output, responsibility, model,
effort and team digest. These are launch settings. A provider usage
record would be needed to confirm which model actually served the request.
The **Specialist work** table in Delegated engineering decisions and design
lists the recorded sessions for that decision. The responsible agent is
accountable for the duty. The host starts a separate read-only session.
The registered final reviewer still checks the signed implementation.

### When a reviewer returns work

The [router](../../scripts/engineering/project_roles.py) uses the project
lead's verified scope decision and the independent review. An isolated
module, test and document may skip the platform consultation only when the
lead explicitly rules out platform changes. Missing evidence, uncertainty
or a broader change keeps the consultation. The platform decision appears
in the design even when no specialist ran.

| Finding | Who acts next | What the next reviewer checks |
| --- | --- | --- |
| Inconsistent contract or behavior | Architect replaces the domain, contract, functional and nonfunctional design together. | All current sections, including the decision table and retained plan. |
| Delivery gap | Delivery specialist replaces the plan. | Owners, regression evidence and fit with the unchanged design. |
| Platform uncertainty | Platform specialist examines the impact, even after an earlier exclusion. | Isolation, dependencies, packaging and permissions. |
| Multiple areas or unclear return | Revisit the broader design. For delegated requirements use the existing product and architect revision route. | Complete scope, original intent and all findings. |
| Conflict with user intent or authority | Stop and preserve the finding for the owner. | No agent can widen scope, sign, merge or deploy. |

A narrow return needs an explicit single category and finding. The
reviewer must confirm that acceptance and other sections remain applicable.
The router preserves the previous texts and gives the next reviewer the
current design and outstanding finding. A second unresolved technical
return on the native requirements path uses the existing Engineering Lead
route. Recovery checks the exact receipts and their inputs before resuming.
An earlier pass, altered input or unexpected session blocks replay.

### What QA adds

New delegated additions bind the policy before implementation. At signed
QA, a rerun must pass and the QA engineer must address each affected
requirement. For example, an analysis of a proposed Perception test could read

```text
Challenge VP-RQ-02 | Boolean byte count | Reject before comparison | Coverage analysis finds a Boolean assertion
```

The [decision tool](../../scripts/engineering/vision_execution.py) and
[delivery worker](../../scripts/engineering/project_finish.py) check
the IDs and fields. The reviewer checks whether the evidence supports
the reasoning. A coverage argument does not count as another executed
test. Missing coverage goes back for correction. Older decisions keep
their original evidence requirements.

### Rehearse locally

```sh
python3.12 -B -m unittest discover -s tests -p 'test_project_*.py'
```

The [role scenarios](../../tests/test_project_team.py) supply synthetic
responses. Perception returns a design inconsistency. Assessment returns
a planning gap. Each uses five initial sessions and two more for correction
and review. A mixed finding with uncertain platform impact uses twelve.
These counts exclude clarification, native work and code verification.
The [delivery scenario](../../tests/test_project_journey.py) also checks
the handoff, missing QA challenge, independent review, simulated DCO,
draft and reply. It uses test doubles for external operations.

## Repeat the comparison

Use the [read-only verifier](../../scripts/engineering/verify_roles.py)
with a trusted private copy of the delivery configuration and the two
original change directories. The command needs Python 3.12 and no
account or server. Keep the inputs and output private.

```sh
python3.12 -IB scripts/engineering/verify_roles.py \
  --profile vision-pilot --config "$DELIVERY_CONFIG" \
  "$ASSESSMENT_CHANGE" "$PERCEPTION_CHANGE"
python3.12 -B -m unittest discover -s tests -p test_project_role_audit.py
```

The configuration directory supplies `execution.json` and
`project-registration.json`. Each change directory keeps its original
UUID name, native history, role receipts, unsigned and signed decisions,
and completion records. The verifier recognizes the observed offline
addition paths and receipt formats. It checks recorded attribution,
revision links, output digests and raw logs. It neither executes a new
delivery nor establishes authenticity of a substituted archive.
Paperclip run metadata, the owner interaction count and the original
chat messages were checked separately against the local board.

**Historical decision, 25 December 2026.** The earlier deliveries needed
intervention before signing. They prompted the two fresh requests recorded
in [live delivery results](#live-delivery-results). For the closure check
use the Phase 1.4 configuration and the SDV-241 and SDV-233 directories.
Use the earlier profile and its registration for the older comparison.
