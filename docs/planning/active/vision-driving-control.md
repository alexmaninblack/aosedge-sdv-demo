<!-- SPDX-FileCopyrightText: 2026 maninblack -->
<!-- SPDX-License-Identifier: MIT -->

# Native Driving Control — Health and Vision Compositions

- Status: Operator-approved implementation packet, 2026-11-02
- Version: 0.6
- Parent: [Native Vision services](vision-services-native-delivery.md)
- Scope: the retained M4 Vision VM and host application; SSD builds only

## Product boundary

Keep the existing Brake/Tire Driving Control application name, bundle identity,
entry path, controls, telemetry/advisories and semantics. Its published package
and retained instance are not replaced by Vision work. Add a separate signed
Vision Driving Control target and explicit signed-host selection. There is no
runtime Health/Vision picker or automatic profile fallback.

The independent native target is `DrivingControlVision.app`, bundle identifier
`org.aosedge.sdvlab.driving-control.vision`. The explicit signed host successor
is 0.6.15 and Camera Access successor is 0.1.3. Keep the installed Vision rootfs
6.1.1-vision-camera.6 and both native applications 0.1.1 unchanged. The retained
bootstrap's manufacturing image provenance is not a request to reinstall it.

Use one source implementation of the control view, bridge lifecycle, Manual,
Autopilot, Safe Stop, focus-loss handling, bounded feed reader and split layout.
Health owns its existing telemetry/advisory composition. Vision owns matched
camera/overlay display and its basic vehicle-signal tab. The read-only Vision
panel receives no control writer. Shared changes require Health regressions;
source reuse does not authorize publishing a new Health package.

The existing native Presenter/WorkspaceService remains the sole desktop-layout
owner: header above, CARLA upper left, Driving Control lower left, Presenter
on the right. Preserve shared native action identifiers; scope automation by
exact profile, executable, process, instance and window identity.

## Native display contract

Reuse the existing same-UID Gateway assignment socket for one closed read-only
`vision-display` action. It is enabled only by the signed Vision service-host
composition. Add no TCP listener, browser mutation route, app credential,
resource, filesystem selector or actuator action. Existing assignment/status
request and response limits remain unchanged; the native display response has
its own explicit bound of 2 MiB and an absolute two-second deadline.

Gateway retains a separate host-only display cache: at most 16 JPEG frames,
8 MiB total, maximum one second capture-monotonic age. This does not enlarge
the Camera Access service's two-frame/8-MiB admission contract or its readers.
Clear the display cache on close, source/epoch change and frame regression.
Join by the complete trusted capture association and JPEG digest, never by
nearest time, arrival order or merely the current camera frame. A matched
native display JPEG is at most 1 MiB, fixed 1280x720; reject oversize display
input without changing inference, encoding or camera authority.

The existing Camera Access OEM exchange already possesses the exact accepted
Perception/Assessment pair. It may project bounded display annotations into a
versioned Gateway-return envelope: unchanged strict assessment v1 plus native
visualization metadata. It must verify exact producer/input, binding, frame,
calibration and validity before projecting the existing raw model outputs.
Do not change model algorithms, thresholds, native application privileges or
infer categories/lead-object associations absent from the result. Perception
and Assessment applications need not be rebuilt merely to copy display fields.

Native display supports path and object-layer toggles. Draw the evaluated path
in the original camera pixel convention, never as lane truth or an actuator
trajectory. Boxes come from model detections, not CARLA ground truth. Preserve
aspect ratio and letterboxing; reject nonfinite/out-of-range coordinates.
Missing/stale/mismatched input clears overlays; no previous valid marker may
remain on a newer image. Vision remains shadow-only.

No full identifiers, JPEGs or raw detections enter the browser/Presenter DTO.
The native read-only child feed can receive bounded associations and pixels;
credentials and unrestricted diagnostics cannot enter stdout, logs or reports.
The pipe reader has one decode owner and one coalesced main-thread delivery,
not a queue of images or UI jobs. The parent requests exactly one read-only
sample and includes its entire request-to-decode time in capture age, so a
scheduler stall or old pipe bytes cannot refresh an image. Feed writes have a 100-ms allowance included
in capture age; a blocked consumer closes the feed instead of replaying old
pictures. Native display work never writes the control bridge.

## Ordered implementation and gates

1. Separate shared native sources and Health/Vision build compositions. Compile
   both targets on SSD and run the existing Health/control semantic regressions.
2. Add exact display joining, memory/deadline/parser bounds and negative unit
   tests; keep camera admission and existing VISS interfaces unchanged.
3. Add the OEM annotation projection and independently version its compatible
   Camera Access package. Validate old strict application messages unchanged.
4. Add signed-host selection, read-only native feed and the Vision panel.
   The actual asynchronous reader must pass a short complete reply test without
   waiting for additional pipe bytes; parser-only units do not prove delivery.
   Test profile isolation, malformed JPEG/metadata, stale/loss/recovery,
   aspect-fit overlays, tab/frame rectangle stability and normal cleanup.
5. Execute one named M4 scenario with the retained Vision VM and no Main
   changes. First prove the smallest reversible candidate; then sign/package
   after known applicable rapid-debug blockers close. Preserve immutable
   failures and reuse successful phases; no blind retry or image rebuild.

CARLA, Unreal and Main Factory are not rebuilt. Keep current VM/Unit, store,
data, original disk/checkpoint, DMG, dependencies and caches. No campaigns,
account-right changes, Main merge/public release or VDP/Brake/Tire mutation.
An unrelated open native audit gate remains explicitly open; a visual review
does not turn it into a qualified full-E2E result.

## Review lifetime

### Presenter page startup and recovery

Serve and verify the read-only Vision page before Source start can restore its
saved native windows. The existing client-state response keeps exactly
`buildId`, `sessionId` and `canReload`. Only the closed mutation-free Vision
server supplies a process-scoped public UI generation (`ui_` plus 32 hex digits)
and `canReload=true`; this is neither a credential nor a VM/Cloud identity.
Main/native protected-operation guards and generic preview behavior stay
unchanged. Recovery still loads only the fixed local entry and never replays
an operation. Full Cloud/VM identifiers remain server-side.

Native page acceptance must inspect the real WKWebView's visible headings,
tabs and current status, not only HTTP responses, window geometry or Driving
Control. Exercise an unavailable page server followed by recovery while the
same Source, CARLA, Driving Control and VM continue; restore the normal layout
through WorkspaceService only. A missing/blank document cannot pass this gate.

### Operator-controlled review

An automated campaign still cleans up its owned processes. An explicitly
requested human review is different: end timed driving in physical Safe Stop,
but keep the native workspace until the operator ends review. Do not reuse the
old one-hour automatic window/VM shutdown as the human-review policy.

### Native text stability and live health

Vision-only text uses concrete fixed-font CoreText attributes, bounded layout
slots and main-thread drawing. It does not repeatedly bridge NSFont attributes
through NSString drawing. This removes the observed constant-title crash path;
the original intermittent internal font failure is not a deterministic unit
reproduction. Keep this distinction in qualification evidence.

The persistent pull/decode work item drains Foundation/ImageIO autoreleased
temporaries after each complete sample. Keep the latest decoded packet alive
through explicit Swift ownership, not by retaining the worker's temporary
objects for its entire session. Real large-JPEG memory regression must accompany
the parser/short-line tests; tiny unavailable messages do not cover this path.

Native pull requests follow the producer's existing five-Hz cadence. Wait
between completed reads, before starting the next request's monotonic clock;
do not issue the next request immediately into the previous producer sleep.
Continue counting the entire actual request/decode interval, producer write
allowance and main-thread delivery delay against the unchanged one-second age.
Late-frame regression covers both fresh delivery and deliberately delayed
rejection. No age subtraction, queue or stale-image grace is added.

Terminal feed diagnostics use the runner's existing captured stderr only:
closed stage names, bounded errno, child exit status/reason and terminal reader
EOF/limit/framing. Emit no packet, image, identity, path or exception text, and
add no file, browser field or listener. These observations distinguish
the cause of a lost display child; they do not make that loss acceptable.

Scan each newly received pipe chunk for the terminal newline exactly once.
Previously accepted chunks are already newline-free; rescanning the complete
accumulated prefix is quadratic and can exhaust the unchanged write allowance
even for an admitted JPEG. Preserve the same total response limit, strict
terminal-only newline, decoder, age accounting and one-sample ownership.
The synthetic actual-producer/reader regression covers the maximum 1-MiB JPEG
without recovery and fragmented/invalid framing separately. Removing this
measured reader cost is not proof that every live scheduling delay is closed;
the independent full-duration, zero-unexpected-recovery gate remains required.

### Bounded display-channel recovery

Accepted by the operator on 2026-11-03. This is a native read-only display
lifecycle, not Source, camera admission, VM, model or control recovery.
Driving Control Vision remains the only owner. A confirmed normal child exit
with status 1 and the exact closed `WRITE_DEADLINE` diagnostic may recreate
only that same signed helper/command and its pipes after the old owner exits.
Unknown exits, protocol/limit/decoder errors, access failures, ordinary valid
UNAVAILABLE packets and deliberate shutdown do not trigger automatic recovery.

Allow three recovery attempts during this native selected-Source session,
delayed 0.5, 2 and 5 seconds. Successful frames do not reset the budget. After
exhaustion retain Camera unavailable; only the explicit native Reconnect camera
action starts a new three-attempt series. It grants no Source selection or
control authority. Close cancels delayed attempts and suppresses late callbacks.

Immediately clear pixels/overlays on loss. Each attempt has fresh pipes and a
local delivery generation; reject callbacks from previous generations and do
not show a recovery frame older than or equal to the last displayed frame.
Preserve the full request/decode/delivery age, 100-ms write allowance, one-second
maximum age, five-Hz cadence and all memory/protocol bounds. Require actual old
helper exit before launching another; uncertain cleanup fails closed.

Use the existing fixed camera rectangle for Reconnecting camera and attempt
count, and Camera unavailable plus the explicit reconnect button on exhaustion.
Do not move/resize panels, switch tabs, steal focus or interrupt telemetry and
driving controls. Presenter model/Source status is not relabelled as a display
success. Record bounded recovery reasons/counts and transfer-stage timings in
the existing log, never pixels, identities, credentials or raw exception text.

First prove deterministic successful recovery, exhaustion/manual reset, no
overlap, no recovery on protocol/ordinary unavailable/close, generation and
frame replay rejection, bounded memory and unchanged Health controls. Then
verify the real signed native application on M4. Keep fault-injection recovery
proof separate from the uninterrupted three-hour run. Record every unexpected
recovery there as a finding rather than a clean stability PASS. The original
production scheduling/pipe-stall origin remains an independent investigation;
recovery alone does not establish its correction.

Readiness of a native-display Vision Source requires its exact Driving Control
child, simulator and runner plus the existing fresh controller observation.
Read-only Presenter projects live readiness rather than a RUNNING journal flag;
no new field, browser identity, lifecycle writer or automatic restart is added.
Human review observes these owners as well as Presenter and fails closed on
loss. A failed read must never retain old matched camera/analysis content.

The authorized stability scenario lasts at least three hours, beyond the
observed two-hour-21-minute crash interval. Retain the same Vision VM, Unit,
disk and data; no service/rootfs rebuild or Cloud mutation. Exercise API
observations, all three Presenter tabs, native Vision/Telemetry and Path/Objects
controls, bounded real Autopilot/Safe Stop cycles and normal shutdown. Record
actual duration, process identity, bounded memory, fresh/stale results, new
crashes and independently verified cleanup. Keep an explicit negative owner-loss
proof separate from the uninterrupted soak; do not call a shortened run PASS.

For a controlled red-to-green drive, resolve the traffic light in the current
`Town10HD_Opt` scene. Match stop waypoints on the reference or approach road
and the expected lane within 15 m of the validated stop reference. Require
exactly one matching light before engaging Autopilot or changing any signal.
Report zero or multiple matches; do not choose the closest among several.
The simulator's actor ID is recorded only for tracking the selected light
within that episode, not reused to select a light in another run.
Before enumeration, the fresh CARLA observer must receive a snapshot at least
as recent as the controller frame with the same ego. Wait at most two seconds
for the existing tick owner; the observer must never tick the simulator.
Qualify the new binding and controlled red-to-green drive in the same retained
session before starting the soak timer. A failed binding or drive must not
start the timer. After proof, keep the same owners and run the full window with
periodic drives under the normal signal cycle; do not count preflight time.

UI navigation/structure checks accept the actual closed Analysis-card state,
including truthful WARMING/UNAVAILABLE. They do not demand AVAILABLE at each
scheduled tab click. First functional availability, fresh matched-frame proof,
the independent sustained-outage limit and all memory/duration gates remain
separate requirements; a correctly displayed unavailable result is not a blank
or broken document and is never relabelled as available.

The native evidence reader selects the original DOM `state` group with
`AXApplicationStatus` semantics and reads its current text children in one
accessibility request. The page replaces those children at refresh; a saved
whole-tree text reference is not a stable status selector. Missing, duplicate
or unknown status groups still fail closed. This observer-only correction
changes neither the Presenter nor the independent analysis/freshness gates.
