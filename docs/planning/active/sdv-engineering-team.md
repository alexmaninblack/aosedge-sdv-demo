<!-- SPDX-FileCopyrightText: 2026 maninblack -->
<!-- SPDX-License-Identifier: MIT -->

# SDV Lab engineering team and rollout plan

- Status: Phase 1.4 closed for Vision Pilot offline changes. Phase 1.5 qualification is next.
- Version: 1.9
- Prepared: 2026-12-17
- Updated: 2026-12-26
- Owner: SDV Engineering Coordinator
- First reference project: Vision Pilot

**Decision.** Develop one engineering process for SDV Lab. Prove it first
on Vision Pilot, then apply it to a different language, a cockpit application,
a platform change and a system feature. Keep product knowledge in project
profiles and tools. Keep the rules for handoffs, independent verification,
recovery and escalation common to all teams.

**Current work.** [Reusable roles](#phase-14-reusable-roles) passed on
Perception and Assessment. The five project tabs now link six reviewed
proposals to their evidence. [Qualification](#phase-15-qualification)
will test whether the team can handle failures without operator repair.
Portability to another project remains open.

```mermaid
flowchart TD
    U["Engineering Owner"] --> C["Coordinator records one request"]
    C --> I["Assess impact against the selected baseline"]
    I --> P["Project team or teams"]
    I --> S["System team for shared contracts"]
    S --> P
    P --> E["Implement and run component checks"]
    E --> Q["Independent QA and review"]
    Q -->|Finding| E
    Q -->|Verified revision| R["Return evidence and authorized deliverables"]
    R -->|Separate scope| T["System integration and qualification"]
    I -->|Unresolved decision| X["Inbox with options and recommendation"]
    X -->|Decision recorded| C
```

| Reader question | Where to start |
| --- | --- |
| Which part of the product owns my request? | [Product structure](#product-structure) |
| Which other teams could be affected? | [System dependencies](#system-dependencies) |
| Who can decide and who must verify? | [Standard engineering team](#standard-engineering-team) |
| What does another project need to supply? | [Project profile](#project-profile) |
| How does a request reach an engineering result? | [Delivery and verification](#delivery-and-verification) |
| What is proven and what comes next? | [Vision Pilot](#phase-1-vision-pilot) and [rollout](#rollout-and-progress) |

This plan assigns engineering responsibilities. The [system architecture](../../architecture/high-level-architecture.md),
[requirements](../../requirements/system-requirements-and-traceability.md),
[component and interface register](../../requirements/component-decomposition-and-interface-register.md)
and [accepted baseline](../../qualification/current-baseline.md) retain
their authority. A proposed team boundary grants no runtime, publication
or deployment permission.

## Product structure

An SDV Lab **system capability** describes what a person can do across
the product. A **project** owns a coherent backlog, specifications and
verification responsibility. A **component** has an identifiable contract,
source and version. A **target** describes where an artifact runs. Several
components can share a project, repository or target.

The table maps 20 candidate areas. Create a separate Paperclip project when
independent decisions, release timing or verification justify an owner and
a backlog. Until then, keep distinct component records under the same lead.
Record an external platform as a dependency with an integration owner.
The map includes reference configurations and does not assert that every
component is installed on the same vehicle.

The [build definition](../../../workspace/build-definition.json) answers
a different question. Its 17 December check covered 21 build components
across three profiles. A team can own several build inputs. A system
verification responsibility may produce no installable artifact at all.

| Area | Owned scope or integration boundary | Representative verification |
| --- | --- | --- |
| **Compute Platform** | Pi and Jetson board support, Linux, bootloader, FIT and NVMe | Boot the selected image, identify it and exercise recovery |
| **Virtualization** | Xen, Zephyr Dom0, domain configuration and device allocation | Check guest isolation, startup order and recovery |
| **Service Domain** | DomD, Yocto, storage, clock, networking and relays | Reconnect a guest and check routes, time and service dependencies |
| **Software Management** | AosEdge, AosCore, AosCloud integration, identity, node managers and native update adapters | Interrupt an update and reconcile installed versions and recovery |
| **Vehicle Platform** | Vehicle Data Provider (VDP), KUKSA Databroker, access controls and resource contracts | Check types, units, timestamps and access restrictions |
| **Android Automotive** | AAOS, IVI Gateway, VHAL, CarService and platform applications | Verify property mapping and Android client behavior |
| **Google SDV Platform** | DomM, Vehicle Data Publisher, SDV Comms, Data Tunnel and Update Manager | Check message compatibility and consumer recovery |
| **Instrument Cluster** | HAR, Safety Monitor, DriverUI Proxy and instrument composition | Retain required indications when a contributing surface disappears |
| **Driver Experience** | DriverUI in DomA, media, navigation and Vision presentation | Check layout, visibility, stale content and frame timing |
| **Wireless CarPlay** | Receiver, RadioService, pairing, Bluetooth, Wi-Fi, projection and audio | Add, remove, reconnect and switch among up to five saved phones |
| **Vision Pilot** | Perception and Assessment | Replay valid, missing, duplicated and stale inputs and check recovery |
| **Camera & Video** | Capture, RTSP, frame context, annotation and video transport | Match frame identity and context across interruption and reconnection |
| **Brake Health** | Brake service and its cloud backend | Check advisory validity and expiry independently of Tire |
| **Tire Health** | Tire service and its cloud backend | Check that expiry preserves the current Brake advisory and deadline |
| **Vehicle Simulation** | CARLA, Unreal Engine, world, physics and sensors | Replay a controlled scene and check sensor output |
| **Vehicle Gateway** | Vehicle state, VSS mapping, VISS and advisory interface | Check signal semantics, freshness and permitted operations |
| **Driving Control** | Native controls, manual driving, autopilot and Safe Stop | Check motion authority and transition between modes |
| **Demo Experience** | Presenter, Setup, Demo Control and scenario orchestration | Reproduce an operator journey and recover after interruption |
| **SDV System Integration** | System use cases, architecture, compatible component sets and system qualification | Replay a cross-project scenario on a pinned configuration |
| **Engineering Infrastructure** | Paperclip, AWS AI-DLC, builders, toolchains, CI, recovery and evidence | Restore a clean environment and resume work without duplication |

For example, one platform lead can initially cover Compute Platform and
Virtualization. Brake and Tire can share a lead while retaining separate
contracts and verdicts. The [repository map](../../architecture/product-map.md)
identifies source owners. A change to a shared repository must identify
the affected paths and respect its single-writer rules.

## System dependencies

For each connection record the producer, consumer, contract revision,
failure behavior, owner and test. Track the exact variant and version
for the selected configuration. The following paths guide impact analysis.

| Path | Responsibility across boundaries | System question |
| --- | --- | --- |
| Startup | Pi boot chain → Xen → Zephyr Dom0 → DomD, DomA and DomM | Do the selected guests start with the expected resources and isolation? |
| Vehicle data | CARLA → Vehicle Gateway → VDP → KUKSA → telemetry bridge → Google Vehicle Data Publisher → Data Tunnel. One branch reaches HAR. The other reaches IVI Gateway, VHAL and AAOS clients. | Do the display and Android consumers agree on meaning, units and freshness? |
| Vision | Front camera and context on M4 → Perception on Jetson → Assessment → annotation → DomD relay → DriverUI on Pi, with a separate M4 preview | Does a fresh matching result reach the intended displays after interruption? |
| Phone projection | iPhone → CarPlay receiver in DomA → center display, media and navigation → DriverUI → cluster composition | Does switching a phone remove the previous session from every surface? |
| Software delivery | AosCloud → AosCore Main on Pi → local or secondary node manager → native installer → installed-version report | Does the actual installed set match the authorized selection after recovery? |
| Health | Vehicle data → independent Brake and Tire services and their cloud backends → advisory consumers | Does one advisory expire without changing the other or gaining motion authority? |

**Example for planning only.** A request to show the rear camera when
reverse gear is selected starts as a system use case. The System Requirements
Engineer defines the trigger, exit condition and unavailable-camera behavior.
The System Architect checks the existing gear signal and camera contracts.
Simulation, Gateway, Vehicle Platform, Google SDV, Camera & Video, Driver
Experience and Instrument Cluster each return a change or reuse decision.
Only affected owners receive implementation work. Integration pins the
resulting versions. System Verification checks entry, exit, unavailable
video and preservation of required indications. This example creates no
new product requirement.

## Standard engineering team

The human Engineering Owner can work through the SDV Engineering Coordinator
or speak directly to a project lead. Both routes preserve one request and
one accountable owner. Paperclip provides the conversation and assignment
history. AWS AI-DLC guides the engineering stages. Git retains accepted
engineering content. The execution tools record what actually ran.

### Organization responsibilities

| Shared role | Accountable decision or output |
| --- | --- |
| Engineering Coordinator | Understand intent, identify affected owners, delegate, reconcile and return one answer |
| System Requirements Engineer | Define user-visible system behavior, acceptance criteria and allocation to projects |
| System Architect | Assess interfaces, authority, architecture and compatibility across projects |
| System Integration Engineer | Select compatible revisions, sequence integration and resolve inter-project failures |
| System Verification Engineer | Independently assess end-to-end behavior, regression and required simulation or hardware evidence |
| Release & Configuration Manager | Maintain baseline manifests, provenance, release readiness and reproducibility |
| Platform Security Engineer | Review changes to trust, identities, access, signing and security controls |
| Engineering Infrastructure Engineer | Maintain project enrollment, AI-DLC integration, runners, evidence and restoration |

### Six roles in every project

These are LLM responsibilities. Project size determines how many agents
carry them. A project can share specialists and run isolated assignments
on demand. A project with several components can use several engineers.
The implementer cannot supply the independent QA or review decision.
QA and review use separate identities and runs.

| Role | May decide within the approved scope | Hands off |
| --- | --- | --- |
| Project Agent | Scope, sequencing, ownership, reuse and return of findings | A bounded change and an accountable owner |
| Requirements Engineer | Interpret existing obligations, define stories and propose measurable acceptance criteria | A readable behavior contract with trace links |
| Software Architect | Select a compatible design, evaluate failure paths and dependencies | Design decisions, contracts and affected units |
| Software Engineer | Choose an implementation and test method, write unit tests and correct defects | Candidate revision, change rationale and developer checks |
| Verification Engineer | Challenge coverage, choose independent tests and compare against baseline | QA verdict, gaps and reproducible evidence |
| Independent Reviewer | Evaluate the complete change, trace, risks, QA and remaining findings | A verdict bound to the exact candidate |

Configure the model, reasoning level, required skills, tools and access
per role in the profile. Record the effective model and effort for each
LLM run. A model change needs a recorded evaluation against representative
tasks. A deterministic runner has no model or reasoning setting.

### Execution tools

| Tool | Responsibility |
| --- | --- |
| AI-DLC workflow engine | Preserve stage state, decisions and resumable checkpoints |
| Build runner | Produce an identified artifact from pinned inputs |
| Unit test runner | Execute the approved component checks and retain raw results |
| Integration test runner | Exercise declared interfaces and configurations |
| Regression comparator | Compare baseline and candidate under equivalent conditions |
| Traceability validator | Find missing links, stale references and unverified obligations |
| Evidence publisher | Publish readable reports, logs and immutable run references |
| Git and PR automation | Check revision, contribution authority, branch and draft PR identity |
| Hardware lab controller | Reserve an authorized target, check identity and preserve recovery state |

An LLM can propose an action. The tool enforces scope and records the
outcome. An AI-DLC specialist can serve an existing team role at a stage.
Creating a permanent Paperclip agent for each stage is optional.

## Project profile

The project lead owns a versioned profile in Git. Its purpose is to let
another developer or agent run the same process from a clean checkout.
The table defines the information required and the first working example.
The [executable profile and offline checks](../../development/project-profile.md)
describe the first version. The local Paperclip installation uses the
Vision Pilot profile recorded in the [activation record](#local-profile-activation).

| Profile section | Vision Pilot example |
| --- | --- |
| Identity and ownership | Vision Pilot Project Agent owns Perception and Assessment in `vision-pilot-services`. Assign one owner per change. |
| Inputs and outputs | Perception receives camera pixels and matching context. Assessment interprets the upstream results over time. Both produce information only. Display on Pi and M4 belongs to system integration. |
| Source and dependencies | Pin the service revision, shared types, contract, upstream inputs and specification revision. Record the allowed read and write paths. Reassess both services for a shared-type change. |
| Specifications | Link use cases, requirements, readable designs, tests and results by stable identifier. Record the selected baseline and open defects separately. |
| Role bindings | Bind all six responsibilities to named agents or isolated sessions. Resolve each role's model, reasoning effort, skills, access and allowed tools. Keep QA and review independent. |
| Build and test | Pin Python, dependencies and the offline test entry point. Identify fixture data and injected inference sessions. Keep real models, GPU timing and native hardware in separate checks. |
| Execution policy | Declare supported change types, scope limits, checks, retry conditions and authorities. The initial route permits offline work only. |
| Evidence and recovery | Bind the request, profile revision, stage, attempt, source, environment and result. Resume from the last verified receipt. Retain the report, log, QA, review and delivery links. |

**Portability rule.** The common coordinator resolves a registered project
and its allowed operations. Project-specific adapters provide file selection,
build and test commands, parsers and artifact formats. A missing or
unsupported profile must produce a specific explanation. Never silently
select Vision or widen access. Keep secrets outside Git and resolve them
through approved local connections.

## Delivery and verification

### One request through Paperclip and AWS AI-DLC

| Step | Accountable role | Evidence required to continue |
| --- | --- | --- |
| Understand the request | Engineering Coordinator | User intent, affected projects, likely dependencies and requested outcome. An information request can end with an answer. |
| Establish the baseline | Project Agent | Selected versions, existing behavior, open work, defects and coverage. Use reverse engineering once for missing history and repeat only where evidence is incomplete. |
| Define behavior | Requirements Engineer | Use case, story, measurable requirement, scope and acceptance examples. System Requirements owns cross-project allocation. |
| Design and plan | Software Architect | Interfaces, failure behavior, implementation units, affected files and verification strategy. Consult System Architecture for shared contracts. |
| Implement | Software Engineer | Isolated candidate, implementation, unit tests and updated documentation. Preserve the baseline for comparison. |
| Verify and review | Verification Engineer and Independent Reviewer | Independent verdicts, regression comparison, findings and scope limits on the same candidate. Return defects to Engineering. |
| Submit an authorized change | Project Agent and Git tools | Exact contribution authority, sign-off and commit identity. Bind final checks, QA and review to that commit before opening an authorized draft PR. |
| Return the result | Engineering Coordinator | One reply in the original conversation with outcome, revision, report, log, PR when available and remaining limits. |
| Integrate and qualify when authorized | System Integration, System Verification and Release | Merge status, pinned system composition, system checks, target evidence and release decision recorded separately. |

Map the applicable AI-DLC stages to these responsibilities. Record omitted
stages and reasons. A shorter offline route must identify the stages it
actually executed. An existing stage result can be reused only when its
inputs, scope and evidence still match.

In Paperclip, display **Use Cases**, **Requirements**, **Design**,
**Test Cases** and **Test Results** as linked views of the selected
specification and evidence. Use Tasks for changes and investigations.
Keep decisions and prior baselines accessible through history. Explain
contracts and design in plain language. Provide test steps and expected
results alongside observations. Put implementation links in a separate
section. Keep documents, work records, reports and GitHub content in
English regardless of the user's chosen chat language.

### Human by exception

- Advance automatically when required evidence is complete, the delegated
  scope is unchanged and no decision is outstanding. Engineering and QA
  may agree on an equivalent test method while preserving acceptance criteria.
- For a failed check or review finding, preserve the failure. Engineering
  diagnoses and corrects it, QA reruns affected checks and the reviewer
  reassesses the revision. Invalidate stale verdicts. A retry needs a
  distinct reason and a bounded policy.
- When a decision changes intent, a trust boundary or accepted criteria,
  or the team exhausts supported remedies, the coordinator sends one
  Inbox question with evidence, options, trade-offs and a recommendation.
  A deferral parks only the affected work and retains the resume point.
- Keep authorization for DCO, publication, merge, hardware and deployment
  explicit and scoped. Passing tests cannot grant consent. On interruption,
  reconcile the external state before repeating an operation.

### Report the strongest supported claim

| Claim | Minimum proof |
| --- | --- |
| Implemented | Identifiable change and corresponding design and test updates |
| Component Verified | Required component checks and independent decisions on the exact candidate |
| Integration Verified | Interface checks with named dependency versions |
| System Verified | System acceptance scenarios on a recorded configuration |
| Hardware Verified | Observations from the required physical targets and versions |
| Release Qualified | Accepted release manifest, required checks and disposition of remaining risks |
| Deployed | Installation receipt and independent readback of the active versions |

Show merge state and each applicable verification result separately.
Record skipped, blocked and unknown checks. Compare regressions with the
baseline and report inherited failures even when no new failures appear.
A completed Paperclip assignment or a draft PR alone proves none of the
higher levels.

## Phase 1 Vision Pilot

### Execution checkpoints

Use these checkpoints to track progress through the migration. Keep
source evidence separate from approval to activate a service.

| Step | Exit evidence | Current scope |
| --- | --- | --- |
| 1.1 Source checkpoint | Engineering automation, team profile and component specification recovered from Git | Verified on the two published branches |
| 1.2 Request analysis | Coordinator infers ownership, trace, affected files and route from an ordinary request | [Closed for registered Vision Pilot requests](#phase-12-acceptance) on 23 December 2026 |
| 1.3 Specification integration | A reviewed change and verification result reach all five project tabs with links to the same revision | [Closed for four Vision Pilot candidates](#phase-13-specification-integration) on 25 December 2026 |
| 1.4 Reusable roles | Perception and Assessment use the same workflow with configured responsibilities | [Closed for SDV-233 and SDV-241](#phase-14-reusable-roles) on 26 December 2026 |
| 1.5 Qualification | Positive, negative, interruption and escalation scenarios prove human involvement by exception | [Next qualification campaign](#phase-15-qualification) |
| 1.6 Independent recovery | A clean installation from Git and a new Paperclip company reproduce the workflow | Planned |
| 1.7 Target qualification | An authorized bench run demonstrates deployment, test evidence, defect correction and rollback | Proposed separately |

### Phase 1.2 acceptance

**23 December 2026 · SDV Engineering Coordinator.** The owner requested
closure after the uninterrupted AutoSpeed trial. The six records below
each have one parent task for the original message, a separate scope
decision, one human DCO and one final reply with the PR, report and log.
Corrective assignments and progress updates remain part of that history.

| Request | Component and requirement | Verified candidate | Draft |
| --- | --- | --- | --- |
| SDV-164 · Shadow Plan availability | Assessment · VP-RQ-05 | `fa1f94c33` | [13](https://github.com/alexmaninblack/vision-pilot-services/pull/13) |
| SDV-172 · First available result after a gap | Assessment · VP-RQ-07 | `5991c7895` | [14](https://github.com/alexmaninblack/vision-pilot-services/pull/14) |
| SDV-181 · Duplicate and out-of-order results | Assessment · VP-RQ-06 | `db18eed27` | [15](https://github.com/alexmaninblack/vision-pilot-services/pull/15) |
| SDV-189 · Longest interval | Assessment · VP-RQ-08 | `0696f439b` | [16](https://github.com/alexmaninblack/vision-pilot-services/pull/16) |
| SDV-197 · Camera timing | Perception · VP-RQ-01 | `772491f78` | [17](https://github.com/alexmaninblack/vision-pilot-services/pull/17) |
| SDV-205 · AutoSpeed counts | Perception · VP-RQ-02 | `6f3e52a1a` | [18](https://github.com/alexmaninblack/vision-pilot-services/pull/18) |

**Recovery evidence.** SDV-172 reached a draft after repairs before DCO. The [local rehearsal](../../development/engineering-rehearsal.md)
covers the [intake rules](../../development/project-profile.md#phase-12-request-analysis),
handoff, review, DCO, publication and return. A simulated remote write
exposed a timeout that prevented reconciliation. The local fix checks
the remote state once without repeating the write.

SDV-181 exposed a missing source at the independent design review.
The [source recovery rehearsal](../../development/engineering-rehearsal.md#reproduce-an-incomplete-design-review)
now verifies the complete handoff, two returned revisions and a single
owner decision request. SDV-197 resumed after the catalog refresh and
paged PR comparison were repaired. These recoveries are distinct from
the uninterrupted trial below.

**Uninterrupted trial.** In SDV-205 the owner described the four counts,
empty results, unavailable data and invalid inputs without specifying
paths, requirement IDs or a workflow. The Coordinator mapped the request
to Perception, VP-UC-01, VP-RQ-02, the Perception design and VP-TC-02.
The Project Lead independently checked the overlap with
[PR 4](https://github.com/alexmaninblack/vision-pilot-services/pull/4)
in SDV-206. Both requests refer to the publication pipeline. The new
diagnostic reads a saved result and only adds its module, tests and
documentation. The team left the pipeline untouched.

Native AWS AI-DLC paused on an interface question. Paperclip recorded
the technical decision separately. SDV-210 identified test isolation
risk. SDV-211 corrected it. SDV-212 and SDV-213 passed the corrected tree.
The owner authorized only that tree. QA (SDV-214) and independent review
(SDV-215) passed the same [commit](https://github.com/alexmaninblack/vision-pilot-services/commit/6f3e52a1aafd3467257b1c9a51564e03b0e048a2).
The base passed 54 tests. The candidate and independent rerun each
passed 66. The Coordinator returned the result to the original chat.

**Limits.** The trial covers registered offline requests and draft
publication. The six PRs are separate candidates based on `9bc39eaf`.
Their results cannot be combined into an integrated verdict. A direct
write conflict and a retry of the same handoff are covered by
[offline tests](../../../tests/test_project_intake.py). Broader exception
qualification, the autonomy rate and a new installation remain open.

### Phase 1.3 specification integration

**25 December 2026 · SDV Engineering Coordinator.** Phase 1.3 closed for
four independent Vision Pilot proposals. The
[Paperclip plugin 0.8.0](https://github.com/alexmaninblack/vision-pilot-services/tree/b6f1883d53b80a4a3e60dfaca90a282cf327fb69/tools/paperclip-specification)
links each proposal to its Git revision and test run. The original
VP-TC-07 result and Baseline 1.0 review history remain separate.

**Reading a proposal.** Select SDV-205 in any tab to follow the saved
Perception result through the AutoSpeed count by class.

| Project tab | What a reader can check for SDV-205 |
| --- | --- |
| Use Cases | Why an engineer wants to inspect a saved result and distinguish an empty scene from unavailable detections. |
| Requirements | Which proposed diagnostic behavior depends on VP-RQ-02. Keep the published-message contract and the new counting rule distinct. |
| Design | How full validation precedes counting, how errors propagate and why the service is unchanged. Put implementation links in their own section. |
| Test Cases | How to exercise mixed classes, an empty scene, unavailable data and a malformed result. State expected outputs and the limits of synthetic checks. |
| Test Results | Which exact commit and test run passed. Expose the report, log, QA, review, prior finding and PR alongside the verification scope. |

**Recorded results.** Each row starts at product revision `9bc39eaf`
with 54 offline tests. The two counts show tests passed on the candidate
and in the independent rerun of that same commit.

| Request | Use case / requirement / test case | Draft and verified commit | Tests passed | QA / independent review |
| --- | --- | --- | --- | --- |
| SDV-205 · AutoSpeed counts | VP-UC-01 / VP-RQ-02 / VP-TC-02 | [18](https://github.com/alexmaninblack/vision-pilot-services/pull/18) · `6f3e52a1a` | 66 / 66 | SDV-214 / SDV-215 |
| SDV-197 · Camera time offset | VP-UC-01 / VP-RQ-01 / VP-TC-01 | [17](https://github.com/alexmaninblack/vision-pilot-services/pull/17) · `772491f78` | 66 / 66 | SDV-203 / SDV-204 |
| SDV-216 · Missing Assessment context | VP-UC-02 / VP-RQ-03 / VP-TC-03 | [19](https://github.com/alexmaninblack/vision-pilot-services/pull/19) · `403d32390` | 64 / 64 | SDV-222 / SDV-223 |
| SDV-224 · Perception FP32 input size | VP-UC-01 / VP-RQ-02 / VP-TC-02 | [20](https://github.com/alexmaninblack/vision-pilot-services/pull/20) · [13458247e](https://github.com/alexmaninblack/vision-pilot-services/commit/13458247e08cb82c9b44fc2af6841f69ae10cf88) | 58 / 58 | SDV-231 / SDV-232 |

**Exit evidence.** The first two records came from saved deliveries.
SDV-216 and SDV-224 exercised automatic updates. In SDV-224 all five
open tabs gained the proposal without a reload. Each linked to the other
four, giving 20 directed links. Two successive GitHub observations
updated the views while keeping the same commit and run identities.
All four draft heads matched at the checkpoint. Isolated checks of a
changed head and an unavailable lookup kept the earlier result attached
only to its verified revision.

**Recovery and limits.** SDV-216 required recovery of late analysis.
SDV-224 resumed after the Engineering Lead handoff was added for
conflicting design reviews. These cases demonstrate recovery. They
leave the autonomy target open. The [source checkpoint](../../development/engineering-checkpoint.md)
tests a new empty feed. A separate replay of retained evidence restored
the four records and left them unchanged on a second pass. Git alone
cannot restore private decisions. Each pass covers a specific offline
diagnostic. Full procedure coverage, integration, installation and
target acceptance remain open.

### Phase 1.4 reusable roles

**25 December 2026 · SDV Engineering Coordinator.** The
[role comparison](../../development/engineering-roles.md) covers
Assessment SDV-216 and Perception SDV-224 at engineering revision
`44fab5749`. Both used the same six registered identities and the same
offline addition route. QA and final review used separate assignments
and runs. The Project Agent handled the Perception design conflict in
a new assignment. Both histories required recovery.

**Local implementation.** The [team policy](../../development/engineering-roles.md#how-the-local-policy-works)
separates agent settings from the native launcher and six advisory
roles. Perception and Assessment exercised targeted returns with
independent review. A simulated delivery reached a draft and reply
after the QA challenge check. Reconstructing the earlier design inputs
required no new sessions. These checks used no live company or equipment.

**26 December 2026 · SDV Engineering Coordinator.** Close Phase 1.4 for
two bounded Vision Pilot additions. The [live comparison](../../development/engineering-roles.md#live-delivery-results)
verified the same six registered identities, profile `5259a615fa` and
team policy `d6731c3004`. Both changes used the same role assignments
and handoff rules. Product-specific requirements and files came from
the Vision profile and tools. Each draft starts from `9bc39eaf`.

| Component and owner task | Requirement and test | Draft and tested commit | Candidate / independent QA | Signed QA / review |
| --- | --- | --- | --- | --- |
| Perception SDV-233 | VP-RQ-02 and VP-TC-02 | [21](https://github.com/alexmaninblack/vision-pilot-services/pull/21) · [1e976bc2f](https://github.com/alexmaninblack/vision-pilot-services/commit/1e976bc2fea388b55d4f8974bd06688e39a98764) | 59 / 59 | SDV-239 / SDV-240 |
| Assessment SDV-241 | VP-RQ-04 and VP-TC-04 | [22](https://github.com/alexmaninblack/vision-pilot-services/pull/22) · [abbd34bb9](https://github.com/alexmaninblack/vision-pilot-services/commit/abbd34bb9e184537d5d8a0cd2bb85e19cf32e8e3) | 65 / 65 | SDV-247 / SDV-248 |

Both base runs passed 54 tests. Each owner authorized one contribution
tree. QA and review used different identities and fresh assignments
before and after signing. The coordinator returned the draft, report and
log to the original conversation. Each proposal resolved in five views
with 20 cross-links and a matching draft head. The evidence covers
separate offline diagnostics. Integration and target behavior remain open.

**Repairs and limits.** Perception completed without recorded support.
Assessment needed two repairs. Inline field names blocked intake until
the coordinator resumed from the original message. After delivery, the
specification monitor had to be restored. The host now supervises the
monitor and recovered the existing result without repeating work.
Both cases had a single DCO decision. Only one completed without manual
repair. Neither required technical arbitration. The earlier SDV-226
assignment and offline scenarios cover that route separately.
[Source recovery](../../development/engineering-checkpoint.md) and
private evidence replay answer different questions.

### Phase 1.5 qualification

**Next decision.** Can the team resolve a failure, retain valid work and
escalate only an unresolved decision? Start with isolated fixtures and
saved inputs. Record each attempt and the actual executor. Keep simulated
decisions separate from live receipts. Use new owner authority for any
real contribution. Exclude target access, merges and deployments.

| Scenario | Responsible role | Pass condition |
| --- | --- | --- |
| Direct request with inline field names, then a quoted example | Coordinator | Route the direct request once. Leave the example read-only. Replaying a message creates no second assignment. |
| Failed regression or QA challenge | Component Engineer and Verification Lead | Return the finding to Engineering. Verify the repaired revision and reject earlier verdicts or a sign-off tied to a different tree. |
| Conflicting technical advice | Project Agent acting as Engineering Lead | Retain unaffected work, correct the affected sections and obtain an independent review of the complete design. |
| Interrupted publication or a stale specification view | Engineering Infrastructure Engineer | Detect the missing result, restore one writer, preserve the last valid data and reconcile all five tabs with the exact revision. Avoid duplicate tests, signatures, drafts and chat replies. |
| Conflict with user intent or a deferral | Coordinator | Present choices, consequences and a recommendation in Inbox. Preserve deferred work and let an unrelated request proceed. |

Engineering Infrastructure owns the shared recovery checks. Start with
deterministic monitors and assign diagnosis when those checks cannot
resolve a fault. This responsibility does not require another permanent
agent for every project.

**Exit evidence.** Record faults, returns, final verdicts, repair effort,
elapsed time and any owner decision per scenario. Require independent
review of the evidence. Report the [autonomy measure](#rollout-and-progress)
separately. Two completed requests cannot establish a 95% rate.
A clean company and target tests remain separate in 1.6 and 1.7.

### Assign the work

The [observed assignments](../../development/engineering-roles.md#who-did-the-work)
qualify the initial mapping below. Confirm each actual assignment against
the installed configuration before enabling a new path.

| Responsibility | Initial mapping and remaining work |
| --- | --- |
| Project Agent | Vision Pilot Project Agent owns the request and its return to the SDV Engineering Coordinator. |
| Requirements Engineer | The lead owns interpretation. Native analysis and the attributed product session supply requirements and the story. |
| Software Architect | The lead owns impact. Separate architecture sessions cover contracts and behavior. Reassess shared interfaces when scope changes. |
| Software Engineer | Vision Pilot Component Engineer owns the implementation and developer tests. |
| Verification Engineer | SDV Verification Lead owns the independent comparison and QA decision. |
| Independent Reviewer | SDV Independent Reviewer checks the complete candidate and open findings. |

Keep the AI-DLC Vision Runner as an execution tool. Exclude the Native
Codex Test agent from the delivery chain. The first implementation must
show which role performed each step even when specialists share a pool.

### Starting evidence

On 17 December 2026 the team had a recorded example of a bounded offline
change. The following trace is a reference for migration, subject to the
original scope of the evidence.

| Record | Recorded result |
| --- | --- |
| Request | SDV-125, reset Assessment after malformed frame context |
| Trace | Assessment recovery and interfaces. Use cases `VP-UC-03` and `VP-UC-02`, requirements `VP-RQ-07` and `VP-RQ-03`, test cases `VP-TC-07` and `VP-TC-03` |
| Specification | Draft revision `edcc06124050cffb958028c3bc73b49324e85366` |
| Source baseline | `9bc39eaff04494c6a134a216b2a96f10bd4b23a2` with 54 offline tests |
| Candidate | `104ed6c47a54da41868187d2583b25e989908cfd` with 57 offline tests and a passing regression comparison |
| Independent evidence | QA repeated 57 tests on that commit. QA (SDV-130) and a separate reviewer (SDV-131) recorded passing decisions. |
| Delivery | [Vision Pilot draft PR 8](https://github.com/alexmaninblack/vision-pilot-services/pull/8) and a recorded return to the original conversation |

This example supports the bounded offline path. It leaves native AI-DLC
stage coverage, real inference, system timing, hardware, merge and deployment
unproven. Retain the deferred Assessment performance comparison as a
separate open item. Do not count it as a pass for this profile.

### Migration work and acceptance checks

| Order | Owner | Work and completion evidence |
| --- | --- | --- |
| 1. Capture the reference | Project Agent | **Recorded above.** Preserve the starting trace, revisions and limitations. Reconcile the current working tree and installed automation before changing either. |
| 2. Define the first executable profile | Engineering Infrastructure Engineer | **Active on the local host.** The Vision profile binds six responsibilities. The project lead covers requirements and design. Registration and refusal checks pass against local inputs. |
| 3. Separate execution tools | Software Architect and Software Engineer | **Verified offline for the common path.** A second Python fixture exercises intake, registration and result checks. Vision retains the only product execution backend. |
| 4. Exercise the full route | Project Agent and Verification Engineer | **Verified for delegated offline delivery.** SDV-205 reached one draft and one final reply with the owner's DCO as the only human decision. The native history ends at Requirements Analysis. |
| 5. Exercise exceptions | Independent Reviewer | Demonstrate a finding returned for correction, stale verdict rejection, interruption recovery, duplicate delivery protection, a genuine conflict and a deferral that leaves unrelated work runnable. |
| 6. Reproduce the result | Release & Configuration Manager | From a clean checkout restore the profile, roles, tools, evidence index and pinned dependencies with fresh local connections. Repeat the offline proof and report differences. |

**17 December 2026 · Engineering Infrastructure.** Replayed the stored
SDV-125 source selection against the Git baseline above. Both component
catalogs resolved. The original source pins, selected edit, regression
and design paths matched. Both saved 57-test logs passed the new parser.
The [profile tests](../../../tests/test_project_profile.py) exercise a
second fixture, duplicate requests and rejection of mismatched inputs.
An isolated source copy passed 180 project tests and 142 Vision tests
with the Vision VM contracts present. This checks local dependencies
and does not establish a fresh installation from a published revision.
This initial replay predates the local activation below.

### Local profile activation

On 17 December 2026 the delivery worker and both coordinator tools loaded
the same Vision Pilot profile, revision
`7c7a1afe4bc861158704df2947ddf002d04c396660a7ff0f557c1ef33f60f352`.
It identifies the configuration. Those changes were local at the time.
The offline infrastructure checks passed 183 project and 142 Vision tests.
The native test agent was retired. The old test and SDV-11 workspace
bindings were removed. The worker no longer polls the completed SDV-66
recheck. Recorded work and decisions remain available.

The coordinator registered SDV-132 against the baseline and specification
above. The request covers empty Perception frame lists in Assessment.
The trace links VP-UC-02 and VP-UC-03 to VP-RQ-03 and VP-RQ-07, the
interface and recovery designs, and VP-TC-03 and VP-TC-07. The project
lead checked scope in SDV-133. The engineer reproduced the original
`IndexError` and supplied the change in SDV-134. Independent QA passed
55 tests on tree `88eb0ec9e69db40bbb81900f10db046b26f024bb` in SDV-135.
The independent reviewer passed that same tree in SDV-136. Paperclip
records the two decisions in the pre-commit review on SDV-132. The
contribution request binds the exact tree and the human signatory.
A passing pre-commit review supplies no signing authority. This bounded
route does not establish a native AI-DLC stage history.

### Source checkpoint and target qualification

**18 December 2026.** The [Phase 1.1 source check](../../development/engineering-checkpoint.md)
covers the engineering workflow and Vision specification. It preserves
the existing native AI-DLC handoff and the separately recorded Paperclip
decisions. SDV-156 reached [draft PR 12](https://github.com/alexmaninblack/vision-pilot-services/pull/12).
Its offline results belong to the candidate in that PR. They do not
qualify the specification branch, the installed product or a new host.

**Proposed Phase 1.7, before scaling to Vehicle Gateway.** After the
offline workflow and independent recovery proof, qualify one complete
Vision change on an explicitly authorized test bench. Plan the test,
acceptance criteria, target manifest, evidence and rollback during design.
Keep the offline checks and defect return path executable in the meantime.

1. The release owner records the starting versions, target, rollback
   artifact, approved candidate commit and immutable package digest.
   A draft PR, DCO or offline pass grants no permission to deploy.
2. With separate bench authorization, the deployment operator installs
   the candidate, reads back the running versions and verifies basic health.
   On an unsafe state or version mismatch, stop and follow the approved
   recovery procedure.
3. QA runs the agreed Perception and Assessment scenarios and relevant
   regression tests. Capture inputs, expected and actual outcomes, target
   versions, run ID and logs. Keep display checks on Pi and M4 at system level.
4. Link each failure to its requirement, test case and exact run. The
   engineer reproduces it, adds coverage and fixes it. QA and the reviewer
   check the new commit independently. Keep the failed evidence. Repeat
   deployment only within authorization, then rerun the failing case
   and regression set on the corrected version.
5. The coordinator returns the versioned report and open defects to the
   requester. Require a demonstrated rollback and an independently
   checked retest before claiming the complete cycle. A controlled test
   fixture can exercise defect handling without shipping a known fault.

**Exit decision.** The coordinator records Phase 1 as complete only after
the six rows have linked evidence, independent assessment and an explicit
list of remaining limits. The next proof of portability belongs to Vehicle
Gateway. A fixture alone cannot establish that claim.

## Rollout and progress

| Phase | Project and proof | Initial state |
| --- | --- | --- |
| 1 | Vision Pilot. Establish the reusable team, workflow and independent offline result. | In progress |
| 2 | Vehicle Gateway. Add C++ and protocol tests through a profile and adapters, without editing the shared coordinator or transition logic. | Planned |
| 3 | Wireless CarPlay. Exercise Android and session behavior, including the boundary between offline fixtures and physical phones. | Planned |
| 4 | Virtualization and DomD. Exercise Yocto, image provenance, recovery and authorized target checks. | Planned |
| 5 | Cross-project change. Allocate one system request, integrate compatible revisions and return one independently verified system result. | Planned |

At every transfer, record changes needed to the common process. A
project-specific branch in the coordinator reopens the portability question.
Record each change to this plan with its date, owner, tested revision,
evidence, remaining gap and next action. Keep previous decisions accessible.

**Measure autonomy and quality together.** Target at least 95% of delivery
decisions resolved by the team. Count each substantive decision once per
parent request and revision. Divide team decisions by all decisions,
including escalations and mandatory owner approvals. Exclude polls, retries
and duplicate messages. Report raw counts for the last 20 completed changes
per project, the share requiring no follow-up, and open or deferred work.
Record manual repairs, elapsed time, duplicated work, stale approvals and
regressions found after acceptance. Never weaken a check to meet a target.
The current sample does not establish a project-wide autonomy rate.
