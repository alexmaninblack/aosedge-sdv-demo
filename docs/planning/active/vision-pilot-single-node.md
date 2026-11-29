<!-- SPDX-FileCopyrightText: 2026 maninblack -->
<!-- SPDX-License-Identifier: MIT -->

# Single Node Vision Lab Implementation Plan

- Status: Draft
- Version: 0.2
- Prepared: 2026-10-28
- Owner: SDV Lab integration
- Architecture proposal: [ADR 0019](../../architecture/decisions/0019-vision-pilot-single-node-lab.md)
- Execution status: not started
- Authorization: planning only; no build, Cloud, installation or publication action

## Delivery outcome

Deliver a separate Vision Lab preview on `codex/vision-pilot-single-node`.
Its single Main Node runs two independently deployable Aos services and shows
camera-derived results in Driving Control. Preserve the current Brake/Tire
Lab and its operator delivery route. The topology, authority and ownership
decisions belong to ADR 0019; this plan allocates their implementation.

The intended operator journey is install Vision Lab, connect existing authorized
OEM/SP access, create the Vision controller, prepare its platform, deploy
Perception and Assessment, then drive in CARLA and inspect the Vision page.
No compiler, ROS2 installation, multi-node configuration or manual model-path
entry is part of that journey.

## Scope and working defaults

- One new Cloud Unit with one Main Node; no Secondary, MP or node-placement work.
- Two AI services in one proposed public `vision-pilot-services` repository.
- Existing pinned CARLA/Game and Main Factory are reused where compatible.
- Linux ARM64 CPU inference; INT8 is a candidate subject to output validation.
- Initial VM candidate: 4 vCPUs and 4 GiB RAM, not a capacity guarantee.
- Initial camera candidate: 1280 by 720, 10 simulated frames/s, approximately
  50-degree horizontal FOV, rigid centered forward mount; validate before freeze.
- Model inputs remain 1024 by 512 with the upstream-specific transformations.
- JPEG/MJPEG only; no H.264/H.265/WebRTC. ROS2 is not a required dependency.
- Live camera/rendering/encoding characterization precedes AI implementation.
- Native Vision page with frame-matched overlays; no AI vehicle actuation.
- No new analytics Cloud backend, raw-video history or recording by default.
- Sequential Lab operation on M1. A conflicting live owner blocks startup;
  stopping it preserves its Test/data and uses its normal owner, never a PID kill.

These starting defaults are reviewed and frozen at the relevant early gates.
They cannot be silently changed during final acceptance to convert a failure
into a pass. A real resource or architecture mismatch is reported once with
the measured alternatives, not hidden by another packaging iteration.

## ROS and controller image findings

The Lab's ARM64 controller uses Yocto Linux with AosCore and KUKSA, not a
general Ubuntu/ROS development image. Read-only inspection of the retained
Factory 42 rootfs found no `/opt/ros`, ROS executable or core ROS/DDS libraries
in the standard directories. The pinned AosVM sources and project additions
also do not select ROS. Factory 41 has the same ROS-free declared base; this
review did not inspect its binary or start an installed guest. Sources and
the optional upstream ROS2 build are linked in
[the architecture proposal](../../architecture/decisions/0019-vision-pilot-single-node-lab.md#controller-image-and-compute).

Reuse the compatible clean image. Neither camera characterization nor the
initial two-service pipeline requires adding ROS to Factory or macOS.
Vision Pilot can build with its ROS2 interface disabled. If a later concrete
consumer justifies ROS, scope the adapter and runtime closure explicitly;
check the actual distribution, libraries, QoS, permissions and package costs
instead of treating a recipe, DDS library or SDK as a complete ROS install.
Do not rebuild Factory merely to satisfy an assumed middleware prerequisite.

## Repository allocation

All component branches start from explicitly recorded `main` commits. Use
separate SSD worktrees/checkouts rather than deleting the current workspace.
Create branches only where code changes; exact revisions, not matching names,
form the integration lock.

| Owner | Planned changes | Preserved boundary |
| --- | --- | --- |
| `aosedge-sdv-demo` | Vision source/producer locks, VM profile, fresh-Test scope, service preparation/publication/assignment, Setup, Presenter, qualification and this design chain | Current `main`, option A, release descriptors and Brake/Tire data |
| `carla-ego-runtime` | Owned RGB sensor, bounded host image/result interface, native Vision page and semantic UI identities | Existing tick/control owner, Safe Stop and advisory contracts |
| `aos-vehicle-platform` | Platform camera/result adapter, native resource/security integration and compatibility metadata; image delta only if proven necessary | No service algorithms or copied credentials; existing Main Factory retained |
| Proposed `vision-pilot-services` | Headless Perception and Assessment, shared DTOs, upstream pin, model/dependency manifests, two Aos packages and tests | Independent service releases; no CARLA/VISS control or Cloud producer keys |
| Brake/Tire service/backend repositories | No implementation changes | Their release lines, source and state remain intact |
| CARLA/Unreal repositories | No planned source or content rebuild | Retained standalone simulator and dependencies |

The proposed repository layout is not another integration repository:

```text
vision-pilot-services/
  apps/perception/
  apps/assessment/
  common/
  packaging/aos/perception/
  packaging/aos/assessment/
  dependencies/
  tests/
  docs/
```

Pin upstream source without Git submodules. Record the precise imported paths
and patch set; keep model weights and binary libraries out of source Git.
Use Apache-2.0 for original service files with the project copyright policy,
retain upstream notices and produce an SBOM for the runtime closure.

## Ordered delivery gates

| Gate | Deliverable | Completion condition |
| --- | --- | --- |
| V0 | Isolated source, installation and Cloud scope | No Vision selector or mutable path can adopt the retained Brake/Tire instance |
| V1 | Early live-camera feasibility on M1 | Actual RGB frames and measured rendering/readback/JPEG cost, with the retained workload unchanged |
| V2 | Architecture cascade and executable interfaces | Source/time/permission/compatibility contracts, calibrated input profile and negative fixtures are fixed |
| V3 | Two headless applications and bounded packages | Deterministic unit/contract gates pass and both ARM64 package layouts are verified |
| V4 | Real Aos deployment and replay characterization | Both services run under native Aos identity/quotas on M1 and meet the agreed measured envelope |
| V5 | Full live camera, VM delivery and result return | The combined CARLA/host/VM/AI workload fits and produces correlated interpreted results |
| V6 | Presenter and native Vision screens | Stable layout, honest states and semantic UI checks over real results |
| V7 | Signed standalone Vision DMG | Isolated install/repair/update entry works without developer paths or overwriting Main |
| V8 | Complete API and visible UI campaign | Exact candidate passes, independent SOTA works and retained Brake/Tire state is preserved |

Gates are execution checkpoints within one plan, not requests for permission
after each routine step. Once implementation is authorized, proceed until
completion or an actual scope/security/credential/fit boundary. Reuse successful
immutable outputs; fix the failing owner and rerun its gate, not the entire
build. Do not claim later gates from replay, fixtures or another DMG's evidence.

## V0 Isolate the Vision track

1. Record existing source commits, current operator descriptor and compact
   retained-instance identities/paths. Reuse artifact manifests; do not rehash
   large unchanged images or export private state into Git.
2. Create `codex/vision-pilot-single-node` worktrees on the development SSD for
   changed owners. Do not switch or clean the retained working installations.
3. Allocate a separate Vision product/bundle family, default private-instance
   and package-store roots, launcher/runtime selection, VM disks and release
   ledger. The proposed visible name is `AosEdge SDV Vision Lab`; exact bundle
   identifiers are frozen before signing and cannot alias the current app.
4. Define a new Vision Test Unit and distinct scoped Subject/Unit Set names.
   A proposed set title is `SDV Vision Tests`, not the current `Test Vehicles`
   title or its existing discovery suffix. Reuse authorized accounts, never
   their Unit identities or an unrelated existing object found only by name.
5. Reuse a shared Cloud model only when its metadata/configuration are
   identical. Otherwise create a versioned Vision-specific model/configuration;
   never patch the model currently used by Brake/Tire in place.
6. Make Vision build/preparation/resume resolve its own pinned sources and
   producer plan. Eliminate inherited defaults that download Main or reinstall
   its DMG. Main's public launcher, option A and catalogs remain unchanged.

Exit evidence: compact source/scope manifest, path- and identity-isolation
tests, and negative cases for wrong product, Unit, Subject, model or active owner.
No existing Test is retired to prepare this variant.

## V1 Measure the live camera before AI integration

This is the first runtime work after minimal source/owner isolation. It does
not wait for two AI packages, a new Cloud Unit, a ROS installation, a full
Vision UI, a Factory rebuild or a new DMG. Use the retained standalone CARLA
on M1 and a small owned camera probe; freeze its attachment/cleanup boundary
and isolated unit tests before live execution. Keep the same reference
controller, services and visible-window load in all comparison phases.
Their identities, software and persistent data are not modified by the probe.

Use the camera profile of the proposed V8 campaign entry, not a second test
framework or agent-directed camera steps. It checks
the actual installed CARLA/Python API, `sensor.camera.rgb` availability and
supported attributes, selects the existing ego actor through its normal
owner, then performs these modes over the same scene and driving workload:

| Mode | Added work | Question answered |
| --- | --- | --- |
| A | None; no additional RGB sensor | What does the existing complete reference workload cost? |
| B | One forward RGB sensor and bounded raw-frame callback; no JPEG or AI | Can this CARLA build deliver real images, and what does rendering/readback/capture add? |
| C | The same sensor plus one bounded JPEG encoder; no AI | What CPU, memory and delay does encoding add, and how large are real frames? |
| A repeat | Remove only the owned camera/encoder; restore the same baseline | Did performance recover, or did thermal/background drift affect comparison? |

Start at 1280 by 720 and `sensor_tick=0.1`, using the proposed rigid mount/FOV.
Use the same map, route/seed, traffic, weather, graphics, simulation/tick
configuration and visible windows throughout; record any unavoidable change.
The initial measurement budget is 15 seconds of warm-up plus 60 seconds of
observation per mode: about five minutes of measurement in one script.
Report startup and cleanup separately. Repeat only a classified invalid or
borderline comparison, not an unconditional lengthy soak. Do not change
physics, safety timeouts or the tick owner to get a pass.

Collect real image samples with advancing CARLA frame/time and verify content,
dimensions, color order and orientation; counting callbacks is insufficient.
Camera callbacks only offer frames into bounded storage. Encoding and slow
consumers must not block physics/control or accumulate every frame. Destroy
only the probe's sensor and close its own workers through normal cleanup.
Do not spawn a second vehicle, clock/tick producer or unauthenticated public
stream server. A sensor failure is investigated in the retained build before
proposing a targeted simulator delta; it is not grounds for speculative
Unreal or Factory rebuilding.

Measure the whole M1, not only guest CPU or nominal camera FPS:

- Simulation progress per wall second, tick/frame intervals and real delivered
  camera rate, including p95/p99 intervals, source gaps and capture-frame lag
  at callback arrival. Keep callback-to-encode timings in host monotonic time;
  do not subtract simulation seconds from a wall-clock timestamp.
- CARLA/rendering throughput and host process CPU; GPU utilization only where
  reliable instrumentation is available, otherwise mark it unmeasured.
- Host memory pressure, swap growth, process RSS and VM CPU/memory, with the
  same running VM/UI/background workload in every mode.
- Raw-frame handoff, JPEG encode p50/p95/p99, encoded size/rate, dropped frames,
  bounded queue occupancy and control/UI responsiveness.

The RGB API produces four-byte BGRA pixels. The proposed 720p profile is
3.69 MB/frame and 36.9 MB/s at ten frames per wall second, before copies;
JPEG savings apply after capture, not to the camera's rendering/readback.
Derive transport demand from measured JPEG sizes, not a guessed compression
ratio. `sensor_tick` is measured in simulation seconds, so a slow simulation
can satisfy that interval while delivering fewer real frames. Camera output
also arrives after capture; retain frame/time metadata through every stage.
Do not disable rendering for this proof: no-rendering mode returns empty GPU
sensor data, and off-screen rendering is not free rendering. Validate these
[sensor](https://carla.readthedocs.io/en/latest/ref_sensors/#rgb-camera) and
[rendering](https://carla.readthedocs.io/en/latest/adv_rendering_options/)
behaviors against the actual retained Mac build.

If an authorized bounded guest receiver is already available, add an explicit
mode D for JPEG delivery/decoding with the proposed Vision VM but no models.
Otherwise mark D NOT_RUN and complete it in V5; do not hold the first camera
measurement behind full platform integration. A/B/C do not prove VM delivery
or model throughput. Even loopback delivery shares host resources.

Exit evidence: one comparison report with actual host/build/profile, real-frame
samples, phase timings, counters and verified cleanup. The probe must have
responsive controls, advancing valid images and no growing queue/memory leak;
freeze quantitative regression tolerances before its run. Use the results to
select the capture/JPEG profile and remaining CPU/memory budget before V2/V3.
Do not equate the remaining budget with proof that three models will fit.
Any lower rate/resolution or changed optical geometry is an explicit profile
decision with corresponding calibration/model validation, not a silent retry.

## V2 Freeze interfaces and update the design chain

Apply the class-C cascade on the Vision branch: HLA, Scenario, Flows, system
requirements, component/interface allocation, relevant component packages and
D4 decisions. Keep stable IDs and unrelated expanded obligations. New Vision
requirements receive their own IDs and unit-test allocations at this gate.

Define versioned schemas and golden/negative fixtures for these boundaries:

| Interface | Producer to consumer | Required semantics |
| --- | --- | --- |
| Camera frame | Gateway/platform adapter to Perception | Selected source/epoch, camera and CARLA frame, simulation time, encoding, dimensions and calibration profile |
| Perception result | Perception to Assessment | Same frame, AutoDrive pair references, model/preprocessing versions, raw typed outputs, validity and timings |
| Vehicle dynamics | Authorized local KUKSA input to Assessment | Original sample time, speed units, source generation and freshness; no cached-value re-timestamping |
| Assessment result | Assessment through platform adapter to Gateway | Matched source/frame, interpreted path/lead estimates, validity, producer epoch and compatible service versions |
| Native/browser observation | Gateway/server to Driving Control/Presenter | Matching display frame, actual age, honest state and opaque browser references |

Freeze the native permission/mount/IPC mechanism before implementing it.
Prefer existing Aos-managed named resources and private local IPC; verify
UID/GID, peer identity, restart and replacement behavior. The existing KAC
session authenticates KUKSA access, not arbitrary camera access. Do not add a
parallel credential database, distribute VDP keys or grant broad sockets/files
to make a prototype connect.

Use a separate bounded image channel alongside telemetry. For the host-facing
candidate use standard MJPEG multipart framing with explicit frame metadata;
structured results use a separately typed message. Final endpoint/port names
and the native container-to-container transport are outputs of this gate,
not invented SM APIs or an operator-configurable URL field.

Proposed bounds for contract review are a 4-MiB encoded frame, a 64-KiB JSON
result, up to 128 detections and 64 path samples. Check dimensions before
allocation/decode. The live input buffer retains the latest valid frame pair,
not an unbounded FIFO. Bound the host display cache independently by count,
bytes and age; decide its final limits from the latency target and measured
frame sizes. Overflow must be counted and visible in diagnostics.

Temporal requirements distinguish two intervals:

- The capture interval inside AutoDrive's two-image input pair.
- The interval between processed outputs used by fusion/tracking.

When inference skips outputs, it may consume a newer valid capture pair; it
must not pair arbitrary distant images or continue fusion with a fictitious
100-ms step. Define reset behavior for source changes, frame gaps, teleport,
service restart and incompatible versions. Keep host latency measurements in
one clock domain; guest monotonic time is not directly subtractable from host
monotonic time.

Use nullable estimates plus explicit validity/presence. In particular, the
upstream maximum-distance sentinel is not a detected object at 150 metres.
Define pixel/world coordinate conventions, crop/resize reversal and units.

Use V1 measurements to select the source and encoding profile before freezing
the transport/cache bounds and camera calibration. Generate/validate the
camera-specific homography and preprocessing maps against known scene
geometry. A successful raw-camera probe does not validate model calibration.
Define how capture frames map to host tick/arrival times and bound the
measurement error. Ingress-to-display timing must not be mislabeled as full
capture-to-display latency when GPU readback delay was not included.

Exit evidence: machine-validated schemas and fixtures, compatibility table,
permission/transport design, allocated requirements/tests and passing docs-check.

## V3 Implement headless services and native packages

### Perception

- Extract the inference portion from upstream fusion/planning/display code.
  Keep model-specific preprocessing, including two-image AutoDrive input and
  the distinct normalization used by the other models.
- Provide a platform-camera source and an explicit engineering replay adapter.
  Replay never becomes an automatic fallback when live images fail.
- Load exact digest-bound models/calibration from the package or declared
  resource. Validate ONNX input/output shapes and the selected precision.
- Bound session thread pools and worker concurrency. Disable the optional
  upstream ROS2 interface and remove GUI, CAN and actuation dependencies from
  the entry point; do not install ROS, a Python training stack or CUDA merely
  to run CPU inference.

### Assessment

- Extract fusion/tracking and shadow planning into a second application.
- Join by capture identity and compatible schema/calibration, not arrival order.
  Read actual authorized vehicle speed with original source time.
- Do not invent valid estimates for missing/invalid/stale perception or speed.
  Track temporal reset with a producer epoch; do not preserve a stale track
  across a service restart as if it were a current observation.
- Publish interpreted display data only. There is no actuator writer, motion
  permission or new route through the Brake/Tire advisory targets.

### Build and package

Build two Linux ARM64 closures using an SSD-backed compatible build worker and
preserved caches. If shared Docker stores layers internally, do not use it for
heavy SSD-only builds or relocate/restart it as a side effect; select an
isolated SSD-backed builder. No fresh Yocto Builder is required by default.

Add two typed Vision profiles to preparation, signing, publication and assignment
in the Vision integration branch. Verify every file, library, internal link,
architecture, mode, model hash and license in the closure. Existing Brake/Tire
binary-only layouts and the 256-MiB guard are not a generic Ubuntu importer.
Measure the closure and propose a justified per-profile size bound if needed;
never disable path/digest/size validation globally.

Generate independent service versions, release metadata and resource requests.
Define compatibility so one service can update without an obligatory update
of the other. Initially bundle the selected weights with Perception; separate
model/runtime layers are outside this delivery. Do not copy private credentials
into rootfs, fixtures, argv or logs.

Exit evidence: deterministic unit/contract tests with isolated doubles, verified
ARM64 package manifests, SBOM/notices, and negative tests for wrong model,
precision, schema, path/link escape, malformed result and actuation attempts.
Real model execution and real platform integration belong to M1, not a new
live experiment on the development Mac.

## V4 Deploy on the Vision VM and characterize replay

1. Create an independent VM from the clean retained Main Factory using the
   new instance's normal manufacture/provisioning path and its own keys.
   Keep one Main Node; no change from `nodes_count=1` is required.
2. Verify actual guest CPU/RAM, reported capacity and native DMIPS mapping.
   A fixed node capacity value must not misrepresent the larger VM. Check
   filesystem, cgroups, required resources and SELinux with enforcing policy.
3. If a named resource/policy/configuration is missing, prove one bounded
   platform delta before making a Vision-specific image. Do not start a full
   Factory rebuild or change the retained image from a speculative symptom.
4. Use the explicitly selected Production Cloud domain with a Test-role Unit
   and the existing authorized OEM/SP accounts. No automatic staging fallback
   or Production-role vehicle is part of the pilot.
5. Sign, publish and deploy each package through normal Aos paths. Verify
   actual service identity, process, quota/cgroup binding and emitted data,
   rather than treating Cloud Running as functional proof.
6. Run real inference and Assessment against a bounded licensed recorded
   sequence with speed/time data. Reuse a suitable short V1 capture, or a
   separately declared licensed fixture. Bound recording duration/bytes in
   advance; no continuous raw-video recording. Simulation ground truth is
   evaluation data only. Label replay separately from live-camera proof.

Characterize FP32 versus INT8 output behavior and bounded threading. Measure
warm-up, per-stage CPU/wall time, RSS/peak memory, result rate, p50/p95/p99 age,
drop counts, throttling and process restarts. Compare output within tolerances
fixed from the reference, not bitwise equality for stochastic filtering.

The proposed interactive target for review is a 10-Hz source, at least five
complete results per wall-clock second and p95 camera-to-display age at most
500 ms during the representative daylight scene. Replay establishes a compute
budget, not that final live target. Freeze the accepted metric definition and
reference workload before V5/V8. An initial 180-second steady-state sample is
bounded characterization, not a long-soak or safety claim.

Exit evidence: two real Aos instances, resource/output records, measured VM fit
and a frozen performance profile. If the M1 budget does not fit, report the
measured choice between profile tuning and another compute target before
investing in final UI/DMG work. Do not quietly move live testing to the work Mac.

## V5 Connect the complete live pipeline on the same M1

In Gateway, attach one owned RGB sensor to the existing selected ego actor.
Preserve tick ownership and manual/Autopilot/Safe Stop behavior. Camera callbacks,
encoding and network writes must not block the physics/control loop. Encode
once and distribute bounded JPEG frames rather than recording continuously.
Destroy only the owned sensor at normal shutdown or source replacement.

Use the V1 measured capture/encoding profile and V2 validated homography and
preprocessing maps. Verify the actual rigid mount, image orientation, FOV,
crop, aspect and projection against that profile. Never retain another camera's
`H.yaml` just because the overlay looks plausible.

Extend the OEM VDP application with isolated bounded image/result workers using
the V2 contracts. Relay images without unnecessary pixel decoding in VDP.
Keep scalar KUKSA publication and existing source timestamps independent.
Validate returned results at the host Gateway for selected source, epoch,
frame, schema, calibration, size, finite values, rate and age. Refuse old,
cross-source, incompatible or unauthorized messages.

On source reset/replacement, clear the relevant frame references and temporal
state through the contracted generation change. Distinguish internet/Cloud
loss from local camera-link loss; preserve existing connectivity operations
instead of using an AI connection to bypass them.

Exit evidence: a live API observation correlates CARLA capture, both service
stages and returned output. Camera stop/freeze, duplicate/out-of-order frame,
wrong generation, wrong calibration, loss/reconnect and invalid credentials
produce the defined states. Neither valid nor malicious AI output can change
vehicle motion. Repeat the performance measurement with CARLA rendering active.

Before UI/DMG work, complete the camera-to-VM/decode measurement (mode D) and
the fully loaded mode E: CARLA/rendering, capture, encoding, VM, Perception,
Assessment and return transport all running on the same M1. Compare against
V1, including host memory pressure/swap, VM throttling, scene progress,
freshness, drop/queue counters and control response. Record separate stage
costs as well as total age; a fast encoder or replay does not imply a fast
live system. The macOS host and Linux VM compete for the same CPU, unified
memory and bandwidth. More vCPUs or guest RAM cannot manufacture host capacity
or expose the Apple GPU/Neural Engine to the current CPU-only guest.

Exit evidence also requires the complete live workload to fit the agreed
envelope without unbounded queues, false freshness or changed safety limits.
If it does not fit, resolve one measured profile/compute decision here before
packaging, rather than iterating installers around an unresolved resource gap.

## V6 Implement the Vision user interface

Keep the existing layered visual language and icons. In the Vision variant,
show the Vision controller/platform and Perception/Assessment rather than
unavailable Brake/Tire cards or unrelated maintenance/history controls.
Separate installed version, Aos service state, input availability and output
freshness. Full private joins remain on the server; the browser receives the
existing opaque identity projection.

Add a fixed-size native Vision page. Its processed-camera image carries the
predicted path, path-relative boxes and an estimated lead distance only when
valid. Frame lookup precedes overlay rendering. If the matched image expired,
show that fact rather than drawing an old result on a new image. Keep the
latest driving controls and physical speed distinguishable from capture-time
AI inputs and proposed motion values.

Use stable slots and dimensions for warming, live, delayed, unavailable and
incompatible states. Loss of a detection is not loss of the service. Display
`Analysis only` consistently. Reuse the V5 measured profile for age labels;
do not weaken a safety/service timeout to make the UI appear ready.

Add semantic Accessibility identities and browser selectors as part of the
implementation, not after recording coordinate-based test clicks. Reuse the
existing native runner only after its exact target/bundle allowlist is reviewed;
do not grant it general desktop-control authority.

Exit evidence: state/geometry fixtures, real API-to-UI correlation on M1,
matched-frame screenshots, no moving/resizing controls across transitions,
and readable source/time/model provenance without duplicated diagnostic clutter.
Repeat the loaded V5 measurement with the Vision page visible, including
native image decode/overlay/paint costs. A UI-disabled pass is not proof that
the final visible demonstration fits.

## V7 Package a standalone Vision DMG

Assemble only after the previous gates pass. Reuse CARLA/Game, QEMU, tools and
the compatible Factory. Rebuild only changed Gateway/Driving Control, platform
payload, Vision services, Presenter, orchestration and Setup targets. Reuse
successful outputs for unchanged source/dependencies. Include prepared inputs
so the operator does not compile services or locate model files.

Use a distinct signed Setup/launcher identity and defaults from V0. Prove that
installation, Launch Services selection, repair and package update cannot
overwrite/adopt the current Lab's launcher, selected version or private state.
Reuse an authorized signing identity; check Keychain/desktop access before the
long build. Any required OS secure input remains native, not an embedded password.

Audit operator-side Docker usage. Do not add a new host backend merely to reuse
the Brake/Tire journey. If the Vision runtime has no Docker dependency, remove
its backend-preparation prerequisite in this branch after verifying the complete
closure; developer build tools may still require Docker. Never stop or move
shared Docker Engine as installation cleanup.

Create one candidate receipt binding source locks, platform/Factory, both
services/models, installer signature and DMG digest. Use a readable Vision
preview filename and a separate release descriptor. The current public option
A and rc.4 media are not replaced or relabeled. Public upload/promotion is a
later explicitly scoped action, not the last automatic step of a test build.

Exit evidence: exact candidate available on M1, normal signed Setup installation,
successful Vision first launch with no development fallback, and unchanged
retained Main installation records. Verify large bytes at creation and consumer
boundaries, not repeated download/hash loops.

## V8 Run one complete API and visible UI campaign

Add one scenario entry using the existing qualification infrastructure. A
proposed name is `scripts/qualification/vision_campaign.py`; it does not exist
yet. Its private selection binds candidate, M1, selected Cloud domain/owners,
Vision Test, preserved Main scope, fixture/camera profile and evidence root.

The scenario owns preflight, preparation, ordered operations, independent
observations, timings, bounded failure capture, reconciliation and cleanup.
The agent starts it and investigates failures rather than performing routine
steps by conversation. Distinct replay/API/UI profiles may reuse its modules;
only the complete installed profile counts as the final campaign.

| Case | Required observation |
| --- | --- |
| Clean Vision install | Own installation, Unit/VM and defaults; Main retained |
| Native deployment | Both signed services execute under their actual Aos identities/quotas |
| Live drive | Fresh advancing CARLA frames produce matching API and native UI results |
| No lead object | Explicit no-detection state, not an object at a sentinel distance |
| Perception update | Compatible new release observed; Assessment remains the same deployed version |
| Assessment update | Compatible new release observed; Perception remains the same deployed version |
| Incompatible version | Defined unavailable/incompatible output; no fabricated continuity or implicit rollback |
| Camera freeze/loss | Stale/unavailable display and bounded buffers; controls remain responsive |
| Source reset | New generation, no old overlay/track accepted |
| Service restart | New producer epoch, defined warm-up and valid recovery |
| Cloud disconnect/reconnect | Honest Cloud state, observed local-data behavior and normal reconciliation |
| Resource contention | Native quota behavior, measured age/drop counters and responsive control |
| Malformed/foreign output | Rejected at contracted boundary; no motion or cross-Test effects |
| Shutdown and preservation | Owned processes/listeners stop; both Tests/data and shared infrastructure remain |

API verification precedes the complete visible UI journey. Show Presenter,
CARLA and Driving Control on M1. Use semantic actions and verify independent
effects; screenshots alone do not prove delivery, and an API pass is not a UI
pass. Validate service publication on the appropriate platform/service surface,
not only on the page where the action was requested.

Preflight must detect locked desktop, missing native grants/signing access,
network/storage problems, wrong product/Unit and conflicting owners before
costly work. Poll advancing state/events within existing operation budgets;
avoid fixed sleeps and blind retries. Persist intent before Cloud mutations;
after timeout/loss, reconcile the exact operation before any replay.

Report total wall time as well as preflight, build, transfer, install,
provisioning, model warm-up, API, UI, diagnostics and cleanup time. Long actions
show named progress. A failure report contains the exact gate/reason and
bounded redacted evidence; it must distinguish FAIL, BLOCKED and NOT_RUN.

At completion, close scenario-owned windows, simulator, Vision VM and helpers
through their owners, and verify exit. Do not retire either Test, delete review
data, stop Docker Engine or auto-restart the Brake/Tire demo. Preserve the
installed Vision candidate and compact evidence for the requested human review.

## Definition of completion

The implementation is complete when the accepted contract and source gates,
M1 compute/live-camera proof, standalone signed candidate, full API/visible UI
campaign, independent SOTA cases and Main-preservation checks all pass for the
same declared candidate. Readiness is not inferred from a green process alone.

Keep one current English architecture/implementation set and a compact linked
qualification receipt. Update Vision README/installation/build instructions
with the actual outcome, not a second history diary. No merge into Main,
replacement of its artifacts or public Vision publication occurs implicitly.

## Decisions to settle inside the early gates

The current scope is fixed to single-node, two services, CPU and JPEG/MJPEG.
V0/V2 still need the exact isolated bundle/default roots, compatible Cloud
model handling and native camera/IPC authorization mechanism. V1 establishes
the camera/rendering/encoding baseline before AI work; V2 freezes calibration
and interfaces. V4/V5 establish INT8 tolerance and the combined compute envelope;
V6 adds the real visible UI cost.
Resolve these once in their owning contracts before dependent implementation;
do not turn every routine compile, signing or test action into a new question.
