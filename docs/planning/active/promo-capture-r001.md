<!-- SPDX-FileCopyrightText: 2026 maninblack -->
<!-- SPDX-License-Identifier: MIT -->

# R-001 promotion capture implementation and bounded handoff

Status: partial implementation, blocked at helper signing and full-session UI
coverage, 27 October 2026. Review branch: `codex/promo-capture-r001`; no main or
public promotion. The operator authorized tooling installation and an isolated
15-second capture test in this job. The recording session, fresh Test, retirement,
release signing/publication/assignment and other lab actions are **NOT RUN**.

## Accepted inputs and ownership

The private promotion project's R-001 JSON, human shot list and morning
feasibility report were read before implementation. Initially both request
files were v1. The updated JSON is v2.1, recording Alex's 10:44 decision to
publish Brake v3 on VDP v2, then VDP v3. That later explicit decision supersedes
the earlier sequence and stale human table. S2b/S2c retain the intermediate
profiles; there is no Brake v1-to-v3 migration. The option defaults false when
absent. No product UI or service contract is changed.

The [repository execution policy](../../governance/rapid-development-and-debugging.md)
and [Layered handoff](presenter-layered-streamlining.md)
remain authoritative. Only this repository's qualification tooling and this
record are changed. No other repository receives a writer.

## Pinned product and observed preflight

| Identity | Exact value |
| --- | --- |
| Version | `1.2.0-rc.4-presenter.3` |
| Product source | `ba43e23f4e2bc27ce8f388050fb530272f5f5cca` |
| Application manifest SHA-256 | `b52101995a45044d74e246c42ddd3cac18f13ba3a52e1e0ed6a29f1e449c9b8e` |
| M1-team DMG SHA-256 | `79bee97b2eaced6a6403087b68452279b6b82caee3495a854952048c60fb6f9d` |
| DMG size | 14,161,585,913 bytes |
| Presenter handoff | `7de17e82e521f011597ad1c6aeb4f69131d5fbe7` |

The final Presenter recovery report and preservation receipt confirm completed
handoff. Fresh read-only checks independently verified the selected manifest,
M1 reachability, console ownership and unlocked desktop. Demo processes and
listeners are zero; Docker Engine is retained with zero running containers.
Home is on the internal Data volume, with about 110 GiB free. Display metadata
reports 1800×1169 points and 3600×2338 backing pixels; the recorder's actual
native output is still unqualified. No display settings or windows were changed.
No large DMG was rehashed or transferred for this status check.

## Implemented boundary and results

- `scripts/qualification/native/PromoCapture.swift`: background-only
  ScreenCaptureKit display recorder, HEVC master, 30-fps maximum capture cadence,
  first-frame PTS/host-clock receipt, bounded stop and completion evidence.
  No app window, activation request, input injection, audio or Cloud connection.
  Native AVFoundation export preserves resolution and real elapsed time,
  duplicates idle frames to 30-fps CFR, independently verifies encoded sample
  cadence/H.264/dimensions/size below 400,000,000 bytes, and extracts PNG stills.
- `promo_capture_build.py`: affected-target ARM64 compile with network disabled,
  owned workspace `.tmp`, bundle construction and immutable source/binary receipt.
- `promo_capture_install.py`: one M1 preflight/build/install/permission scenario;
  explicit read-only signature reconciliation never repeats signing. A failed
  signature cannot launch the ad-hoc candidate. Bounded stage and closure receipts
  distinguish success, blocked work and unconfirmed cleanup.
- `promo_recorder.py`: exact owned recording job, SSH launch through Launch
  Services in the logged-in GUI session with background/hidden flags, no replay,
  verified exit, creation/transfer digest checks and named-file delivery.
- `promo_capture_campaign.py`: v2 input gate, configurable segment/publication
  plan, hold-name reconciliation, observed-effect-to-video clock mapping, and
  isolated capture-test scenario with preflight/capture/export/delivery/cleanup.
  The **full fresh-Test/UI segment executor is not implemented**: its preflight
  reports the S6 blocker before any mutation. A declarative plan is not a live
  campaign or acceptance result.
- `test_promo_capture_campaign.py`: 18 development-Mac unit tests pass, including
  refusal before capture, no replay, cleanup failures, signature reconciliation,
  optional order, effect-versus-click and clock/trim rejection.

ARM64 compilation passed on the development Mac, then the final helper compiled
on M1. Source SHA-256 is
`33d07ec5a8dcd26b12e436f0747dca429bd3b6c2416d19cfeef8a1cc8bc9d620`.
No live/UI/simulator test ran on the development Mac. First capture, repeat,
functional media export, restart, actual cadence/legibility and concurrent
automation-impact qualification are **NOT RUN**.

## Signing handoff and capture-test disposition

M1 Apple Development signing returned `errSecInternalComponent`. Independent
signature inspection confirms `Signature=adhoc`, `TeamIdentifier=not set`:
the selected Apple Development signature did not apply. No keychain setting,
private-key export, password capture or further signing attempt was made.

The exact compiled helper is preserved on M1 under:

```text
~/SDV-Qualification/promo-capture/helper-33d07ec5a8dcd26b/output/
```

Alex must run `Sign AosEdge Promo Capture.command` there in the M1's logged-in
Terminal session and complete any macOS keychain authorization it requests.
It verifies the retained binary before signing with the already selected
identity and verifies that exact app's signature afterward. Do not rebuild or
run another signing command after an unknown result; reconcile the signature.

The same install entry's `--reconcile-signature` mode checks the exact signer
and unchanged source, then checks Screen Recording without starting a capture.
If a grant is needed, add **AosEdge Promo Capture** in **System Settings →
Privacy & Security → Screen & System Audio Recording**, selecting the app in
the directory above, and enable it. That permission requirement has **not yet
been observed** because the signed launch gate is closed.

The 15-second capture test is **NOT RUN**, so no master/edit/still or requested
capture-test delivery folder exists. Its implemented entry uses M1 internal
storage first, then delivers the master to the requested SDV-Dev destination
and H.264/PNG/report to the promotion session folder. It cannot create a Test,
call Cloud, publish or start the demo. The demo was stopped at handoff and is
preserved in that state.

Latest private evidence is under the development workspace's
`.local/remote-qualification/promo-capture-20261027-1011-final-handoff/`.
Earlier failures remain separate evidence. The first preflight failed because
`diskutil info` requires the mountpoint; the corrected check explicitly binds
Home to the internal Data volume. An initial build wrapper lost the underlying
signing diagnostic; the successor separated compilation from signing, retained
the compiled app and classified the signature failure without replaying it.
Final independent checks confirm zero helper/build processes. Build scratch
payloads were removed; final compiled bytes, source receipts, private evidence,
Test/data, package inputs and caches remain preserved.

## Bounded full-session change request

The pinned `carla-ego-runtime/tools/KeyboardControl.swift` exposes semantic
Accessibility elements only for Safe Stop, Autopilot, Brake maneuver, Tire
maneuver and Return to road. Its External network rectangle has a mouse handler
but no semantic element. The signed native runner likewise has no network action.
S6 therefore cannot satisfy the mandatory unattended semantic-UI policy using
the unchanged qualified candidate. Coordinate clicks or a vehicle RPC would
be an unapproved substitution.

Before implementing/running the full segment executor, the owner must select
a separate packet for that owning native-control repository and its successor
qualification, or explicitly authorize another observation/input boundary.
This job does neither. The remaining fresh-Test choreography, serial segment
execution, holds/effect checks/stills, per-segment exports and verified normal
Stop-and-keep-data campaign remain incomplete; the implemented capture and
timing primitives do not claim those gates.
