<!-- SPDX-FileCopyrightText: 2026 maninblack -->
<!-- SPDX-License-Identifier: MIT -->

# R-001 promotion capture implementation and handoff

Status: source implemented and development-Mac unit tested, 27 October 2026.
Review branch: `codex/promo-capture-r001`. The 12:08 implementation job runs no
M1/live qualification, installation, recording session, Test retirement/creation,
release signing, publication or assignment. The product candidate is unchanged.
New helper/runner installation and M1 qualification remain prerequisites.

## Accepted scope and exact product

The private promotion request, human shot list and morning feasibility report
were read first. R-001 v2.2 authorizes exactly two coordinate presses: Driving
Control External network OFF then ON in S6, each independently verified. All
other inputs use semantic controls. `brake_v3_before_vdp_v3` controls the two
accepted serial orders and defaults false; the current request sets true.
S2b/S2c retain both intermediate profiles. Unsupported dependency orders fail.

The request file acquired v2.3 metadata while this implementation was underway:
desktop widgets off, a later session go-ahead, and S7 recorded for Claude's brand
review without an approved route. These do not override this job's explicit
implementation-and-stop boundary. No desktop preference was changed here.

The [execution policy](../../governance/rapid-development-and-debugging.md) and
[Layered handoff](presenter-layered-streamlining.md) remain authoritative.
Only this repository has a writer; no product interface, package or producer pin
is changed. No binary is downloaded by the promotion scenario.

| Identity | Exact value |
| --- | --- |
| Version | `1.2.0-rc.4-presenter.3` |
| Product source | `ba43e23f4e2bc27ce8f388050fb530272f5f5cca` |
| Application manifest SHA-256 | `b52101995a45044d74e246c42ddd3cac18f13ba3a52e1e0ed6a29f1e449c9b8e` |
| M1 DMG SHA-256 | `79bee97b2eaced6a6403087b68452279b6b82caee3495a854952048c60fb6f9d` |
| DMG bytes | 14,161,585,913 |
| Presenter handoff | `7de17e82e521f011597ad1c6aeb4f69131d5fbe7` |

## Implemented behavior

- `promo_capture_campaign.py`: offline plan/default and explicit `--run-session`
  entry. `promo_session.py` owns preflight, exact current Test retirement through
  the normal lifecycle, fresh Factory 42 preparation, calibration, UI campaign,
  normal shutdown and independent exit checks, exports and delivery. Production
  Cloud/current OEM-SP pins and a Test-only journal are mandatory. Retirement,
  Create and publication are never retried after an uncertain response.
- `promo_ui.mjs`: armed, exact semantic Presenter operations; serial publications
  with independent checks; S0 through S7; holds and PNGs; installed compatibility
  before/after VDP3; actual controller exercise RUNNING/completion checks; moving
  first service delivery; exact offline queue-ID/backend join and record/time
  selection through bounded semantic pagination. No extra S7 publication.
- `NativeUIRunner.swift`, `ui_native_gate.py`: a closed promo stage allowlist.
  The sole canvas exception derives the network button from the pinned 520×600
  control geometry, checks semantic neighbor frames, exact PID/binary/candidate,
  current hit target and unchanged geometry, and dispatches each stage once.
  Callers cannot provide coordinates. ON/OFF effects are read independently.
- `PromoCapture.swift`: empty marker buffers do not count as video samples;
  actual samples require valid PTS at 1/30-second intervals. A real retimed final
  sample extends the master's track/media duration, including an idle desktop.
  H.264 stays at 24 Mbps; parts are at most 90 seconds on frame boundaries
  (270 MB nominal payload). Every encoded file must actually be under
  400,000,000 bytes; oversize fails rather than silently lowering motion quality.
- Read-only dialog observations run at preflight and every 250 ms, starting
  from on-screen CG windows and querying only their owners. OCR observes consent
  wording and advice, including on the first frame. Under the accepted 14:03
  decision all dialog, OCR, missing Accessibility and target AX-error results are
  **warn-only**. They cannot reject frames, fail capture preflight or pause a
  segment. Own Screen Recording permission and signature remain required.
  Every scan retains owner, role/title, bounds, AX errors, M1 host time and video
  offset in JSONL evidence; delivered `report.md` maps it to the relevant part.
  Preflight observations have no video timestamp. Claude reviews every segment
  for actual dialogs and decides retakes. The helper never dismisses a dialog.
- The capture helper remains windowless: no activation, layout, keyboard/mouse,
  audio or Cloud API. The independent UI runner performs authorized demo input.
  Recommendation OCR is limited to the visible telemetry half of Driving
  Control, so backend wording cannot count as local advice. Absence in S6 is
  recorded with the authorized weaker edit wording.
- `promo_recorder.py`: unique per-part render requests, process-exit verification,
  guard heartbeat, immutable source/destination digest checks. `marks.json` uses
  M1 observed-effect receipt times from the verified Python mach clock minus
  recorder first-frame PTS and part trim offsets. Node hrtime is diagnostic only;
  neither SSH launch times nor click intents qualify. All marks get stills. Cleanup also
  runs after a failed export and preserves Docker Engine, Test and data.

Masters retain one directory per segment under the requested session master
folder. Flat edit copies, numbered parts, PNGs, `marks.json`, media receipts and
`report.md` go to the promotion session folder. Paused clips stay on the M1 and
are withheld from edit delivery. No successful frame/hold is fabricated if a
short transition, motion or queued record cannot be observed.

The session entry copies calibration and S0 PNGs to its owned `early/` folder
immediately after their first export; final delivery reuses those exports.
After a lab transition failure, verified cleanup precedes delivery of completed
clips; the incomplete clip stays preserved on M1 and no lab action is replayed.
The delivery owner, early export reuse and partial delivery have unit coverage
in the 133-test qualification suite. This changes no signed helper bytes.

The subsequent Python correction clears the retired Test identity before its
empty-journal post-read and before normal shutdown when no replacement exists.
An existing operation can use the worker's read-only reconciliation mode after
a verification failure, preserving its request ID without replaying input.
The bounded pre-capture static review checked fresh creation identity adoption,
release receipt/version use, VM/simulator startup and capture first-frame binding.
No further stale identity check was found. Phase changes write one-line UTC
status with visible-state context under the master session folder. Promotion
text delivery uses plain hyphens. These changes pass 136 Python and four promo
JavaScript unit tests; they change no native helper or product bytes.

The stopped no-Test attempt also exposed an unmounted Setup input: no subject
operation had dispatched. The promo plan can carry the existing campaign's
`dmg`, `remoteDmg` and `mediaRecords` fields. Preflight reuses its verified consumer
receipt, mounts the exact signed candidate read-only through `campaign.Media`,
and keeps that input available for subject setup and normal shutdown. Final
cleanup detaches only a mount owned by this run. It performs no installation,
download, rebuild or signing. The 137 Python unit tests include mount ownership
and detach behavior.

The first fresh-Factory capture exposed two harness assumptions: the pinned
unprovisioned UI correctly says `Service not observed`, and ScreenCaptureKit's
first PTS can be about 5 ms after the callback clock sample. S0 now accepts the
actual empty-slot wording while rejecting installed capability/release text.
The Python clock binding uses the unchanged native helper's absolute two-second
tolerance. These corrections pass 138 Python and five promo JavaScript unit
tests and require no native rebuild or signing. The calibration retained a real
macOS picker-bypass consent dialog for human review; the warn-only guard did not
stop recording.

The operator-authorized continuation of session `promo-20261027-1503` keeps its
fresh Factory Test and the original journal identity. Its bounded scenario
restores the stopped controller and simulator through normal owners, skips
Create and retirement, and restarts filming from calibration/S0. Continuation
preflight and layout reads bind the journal's current Test rather than the
original empty baseline. Delivery ownership is checked before reuse; prior
footage is preserved under `previous-takes/take01`, and a distinct capture
prefix prevents reuse of old recorder intents. The helper bytes are unchanged.
The development Mac promotion unit suite passes 43 tests, including the
preserved-Test layout read and isolated retake recorder roots.

The filming continuation uses a separate browser evidence path as well: the
browser owner's deterministic path must never collide with an earlier attempt.
Its report and observed-effect journal are included in delivery. Under Claude's
subsequent filming-only instruction, harness, evidence, verification and export
failures preserve the existing Presenter, controller, simulator, Test, native
runner and mounted input. Only capture is stopped for recovery. Exports precede
normal final cleanup, and the browser script leaves Stop-and-keep-data to the
scenario owner after successful delivery. Uncertain product state is retained
for operator classification rather than triggering an automatic teardown.
The promotion unit suite covers this retention policy and normal successful
cleanup order. Native helper bytes and signing are unchanged.

Warm recovery before S1 validates the exact completed publication and provision
request IDs, Cloud Online, Factory `0.0.0` installed and the expected v1 pending.
It then navigates to Vehicle and connects in Manual, skipping calibration, S0,
publication and provisioning. The current controller, simulator and Presenter
owners are reused. Completed calibration/S0 exports use their existing verified
receipts, avoiding another render submission. Their prior evidence is retained.

The qualified UI's guide offered only Cloud refresh after registration despite
the Gateway not yet being connected. Read-only reconciliation confirmed the
exact completed provisioning request, Cloud Online and v1 still pending. The
filming continuation used the existing normal `connect-test` preparation
operation once, then independently resolved the connected, fresh native owner.
S1 starts only with that operation's exact completed receipt; it does not replay
provisioning or publication. No product behavior or signed helper changed.

At 16:01 the operator replaced the remaining segment harness with one continuous
recording. `promo_continuous.py` is glue over the existing normal journey owner,
capture/export adapter and retained native runner. It performs S2-S7 on the
existing Test, reuses any already completed listed release, records M1 host-clock
action/end-state timeline lines, and holds observed end states for nine seconds.
`promo_continuous_view.mjs` navigates only read-only Presenter views and can open
the matching offline record. It submits no product mutations. The recorder runs
through the final normal Stop-and-keep-data, then exports the existing 90-second
H.264 parts under `continuous/`. A known failed operation has one normal retry;
uncertain outcomes are reconciled before any replay. Harness failure preserves
the recorder and demo for recovery. Preparation uses syntax sanity checks only,
as requested; no native build, signer or additional binary is introduced.

## Plan and execution inputs

Planning reads only the request and writes no record directory or remote state:

```sh
python3 -B scripts/qualification/promo_capture_campaign.py \
  --request /absolute/private/path/R-001-5by2.json --dry-run
```

The printed plan is preflight → exact owned Test retirement if present → fresh
Factory controller/simulator → 15-second calibration → S0 → VDP1 publication,
provisioning and Manual connection → S1 → S2 → S2b → S2c → S3a (option true) →
S3b → S4 → S5 → S6 → S7 → normal Stop-and-keep-data → owner/listener exit checks
→ CFR exports/digest-checked delivery → final helper exit check. Expected session
time is 60–90 minutes, excluding installation/manual permissions/export/transfer.
Traffic, Cloud and update transitions have bounded effect deadlines, not assumed
fixed completion times. S7 has 50 seconds of uninterrupted drive plus its marks.

Live execution additionally needs an exact private mode-0600 `--plan` with keys
`schemaVersion` (1), `scenario` (`promo-capture`), `mode` (`fresh`), `config`,
`journey`, `workspace`, `nativeBuild`, `nativeRunId`, `records`, `session`, and
`retireTest` (exact current owned Test UUID or null). Paths are absolute. Session
is `promo-YYYYMMDD-HHMM`; native run is `native-ui-live-YYYYMMDD-SUFFIX`.
The journey must select this manifest, Factory42, `aoscloud.io`, exact current
Cloud owners and no retainedTest. A new private evidence directory is required.
Use the signed native build receipt for the *current* runner source.
Existing compatible Node/Chrome tools are reused; missing Node blocks with no
download. The runner never rebuilds/signs/installs either helper implicitly.

## Results, prerequisites and review limits

The earlier capture test `promo-20261027-1155-capture-test` is accepted by Claude:
3600×2338, 450 frames/15 seconds, H.264 30-fps CFR. Its sparse HEVC master had
57 source frames and a short media track; the old verifier counted zero-sample
AVFoundation marker buffers. Alex signed the old helper and granted Screen &
System Audio Recording. Its first seven seconds contained the missed consent
dialog; do not reuse that section as clean footage. Existing delivered files
and analysis remain unchanged in both requested capture-test folders.

Development-Mac checks pass: 126 Python tests, 50 JavaScript tests, the
documentation gate, and native unit suites. They cover offline
ARM64 helper/runner compilation, pure native request guards, and synthetic media
fixtures. The latter skip interleaved zero-sample markers, reject bad real PTS,
write a sparse two-frame HEVC master with the terminal hold, and export 450 CFR
frames/PNG. Installed Homebrew ffprobe independently confirms both fixture files
are exactly 15 seconds and the edit is H.264, 30/1 declared/average fps. Fixture
pixels are 64×64; this is a media unit test, not native-resolution/M1 acceptance.
Owned scratch is removed. Compact results and the full printed plan are under
`.local/remote-qualification/promo-r001-implementation-20261027/`.

The updated helper and runner have not been installed or live-qualified here.
On a later authorized execution, install/sign their exact new source selections
through the existing entries, reconcile signatures, then grant **AosEdge Promo
Capture** in **System Settings → Privacy & Security → Accessibility** as well as
**Screen & System Audio Recording** if requested. Keep M1 unlocked, powered, and
its usual layout; close Settings/Terminal before the scenario. Do not move windows
or provide input during filming. Dialogs are recorded as warnings for subsequent
frame review and retakes. Review calibration text at 100%/2× and S7 for brand billboards.
Moving CARLA cadence/quality, guard performance/coverage, small text and full
fresh-session effects remain M1 qualification gates, not inherited unit passes.

## Menu-bar guard correction and signing boundary

The authorized 27 October guard diagnosis found one false positive: the system
MenuBarAgent exposes an untitled, non-modal `AXWindow` with subrole `AXDialog`
covering the menu-bar strip, even when its CG window is absent from the on-screen
list. The accepted correction exempts only owner `MenuBarAgent`, bundle
`com.apple.MenuBarAgent`, that exact role/subrole, an empty title, an explicitly
false modal flag, and bounds equal to the main display's menu-bar strip. The
strip is derived from the display and its normal screen work area; unavailable
geometry grants no exemption. Child sheets are still inspected. Since the 14:03
decision, all these classifications are retained as warnings and none blocks.

Development-Mac ARM64 compilation and the pure `--guard-self-test` pass the exact
case and reject changed owner, bundle, role, subrole, title, modal state and
geometry. All 131 qualification Python unit tests pass, including missing AX
permission, target-query errors, warning-only preflight and exact report offsets.
Native guard fixtures retain synthetic on-screen dialogs, sheets and alerts as
non-blocking observations. These are unit checks;
the new helper requires M1 signing and read-only permission/guard reconciliation
before recording. The product candidate and Native UI Runner remain unchanged.

The existing helper-install entry now supports `--prepare-signing`: it compiles
on M1, prepares the exact operator `.command`, and stops without signing or
launching the new helper. This avoids another SSH key-use attempt when operator
signing is required. `--reconcile-signature` keeps its read-only signature and
permission behavior. Accessibility and dialog observations are reported, never
installation or capture blockers. No recording session runs in this rebuild job.
