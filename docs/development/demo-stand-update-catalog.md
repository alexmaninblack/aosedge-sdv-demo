<!-- SPDX-FileCopyrightText: 2026 EPAM Systems, Inc. -->
<!-- SPDX-License-Identifier: MIT -->

# Demo stand update catalog

The demo operator deploys prebuilt artifacts through AosEdge on the retained
Test Unit. Pi Main hosts the cockpit, and Jetson Orin Nano is its Secondary
Node. The artifact store supplies the local package files, and AosCloud
supplies the catalog, assignment and installed status.

## Installed inventory

Read on 23 November 2026. All six application entries matched real, ready
AosCloud versions. The Jetson instances were reported active, and each of
the six installed entries had an empty Pending field.

| Node | Item | AosCloud identity | Installed | Update package |
| --- | --- | --- | --- | --- |
| Pi Main, DomD | Vehicle Data Provider | Component `vehicle-data-provider` | `1.2.3` | OEM-signed Pi ARM64 VDP bundle |
| Pi Main, DomM | Google HAR | Component `har` | `15.0.0` | OEM-signed bundle with HAR APEX, versionCode 15 |
| Pi Main, DomA | CarPlay receiver | Component `carplay` | `1.0.2` | OEM-signed bundle with receiver APK, versionCode 23 |
| Pi Main, DomA | DriverUI | Component `driverui` | `0.0.3` | OEM-signed bundle with system-app APK, versionCode 3 |
| Jetson Secondary | Vision Perception Jetson TensorRT | Service `vision-perception-jetson-tensorrt` | `0.2.5` | AosEdge service version with ARM64 container payload |
| Jetson Secondary | Vision Assessment Jetson CPU | Service `vision-assessment-jetson-cpu` | `0.1.4` | AosEdge service version with ARM64 container payload |

The Pi runtime configuration exposes a fifth component, `rootfs`. Its
AosCloud version `0.0.0-sdv-pi.20261112T200533Z` is an inventory record.
No deployable version was returned for that identity, and OTA of the signed
NVMe DomD platform still needs qualification. The AAOS and SDV Media guest
images are installed platform dependencies with no independent registered
component runtime on this profile. Keep these three platform items visible
in the inventory with delivery disabled. The existing HAR entry applies
to the APEX. The two Jetson service entries establish deployment coverage.
Live RTSP and cluster output have their own functional acceptance.

## Brake and Tire

Apply the same prebuilt package workflow to the in-vehicle Brake Health
and Tire Health services for Pi Main, DomD. Both identities exist in the
Service Provider catalog. AosCloud returned ready versions up to
`111.0.0` for `brake-health-service` and `52.0.0` for
`tire-health-service`. The retained Test did not have either service
assigned at the time of the check. Cloud readiness alone does not
qualify those versions for Pi.

Prepare an independent versioned AosEdge service package for each
`linux/arm64` container, including the image layers and deployment
metadata. Verify the required VDP signal profile, KUKSA permissions
and resource limits against the Pi baseline before stocking a release.
The current VDP `1.2.3` baseline supplies cockpit and powertrain signals.
The planned VDP advisory path requires a separately qualified VDP
profile and matching Brake and Tire packages. Confirm both active
service versions on Pi and their expected outputs before including
their updates in the rehearsed demo.

## Artifact store

Use the Lab SSD workspace as the local store, with a dedicated
`demo-update-artifacts/` directory outside the board images and temporary
qualification runs. Keep the package files and their release receipts together.
A catalog entry binds a specific artifact to its AosCloud identity, package
type, target Node, assigned version, size, digest, required baseline and
compatibility checks. Android entries also record the package name, the
native version code and the expected signer. Service entries identify
the expected container layers and the permitted Test assignment.

Before a show, reserve the cloud and native versions, prepare the files,
apply the required signing, and verify the same bytes the show will use.
Put each prebuilt successor under its immutable version. Keep enough
successors for each planned update across both runs, including any version
consumed by resetting through AosEdge. For a reset that restores earlier
behavior through a forward update, prepare that behavior under its own
higher version. Preserve the store across a stand reset.

The APK and APEX version codes are embedded in the signed artifacts. The
VDP version is embedded in the archive metadata and provider configuration.
Select an already prepared successor for each. Reuse the established OEM
signature flow for Pi component bundles and the existing service publication
flow for Jetson. Keep credentials in their configured signing and cloud
credential stores.

## Operator command

The command takes the catalog item and optionally the exact prepared version.
It performs the same steps for each run.

1. Read the retained Test Unit, destination Node, active and pending versions,
   and the applicable AosCloud catalog. Select the next compatible prepared
   entry from the catalog's ordered versions. Check the declared baseline,
   native version, architecture, package identity, digest and signature.
   Stop before publication if the entry is missing or the assignment is
   unresolved. An empty Pending field alone does not establish the next version.
2. Use the existing cloud version if its package matches the prepared
   entry. Otherwise publish that version and verify package readiness.
   Where publication enables automatic assignment, verify the recipient
   scope before uploading. Use the OEM component path for Pi entries and
   the Service Provider path for Jetson entries. Scope delivery to the
   retained Test Unit and its intended Node.
3. Observe the normal runtime and Safe Stop behavior for the selected item.
   Record the effective installed version, health result, AosCloud installed
   state and cleared Pending field. Treat staged installation and accepted
   publication as progress. A failed or interrupted run retains the exact
   selection and reconciles any existing assignment before retrying.

The command consumes verified packages. Preparing it for demo use requires
connecting the existing package and cloud adapters to the catalog, stocking
both runs with signed successors, and rehearsing both runs on the same Test.
This inventory check used read-only AosCloud and Pi observations. No release
was published or deployed during the check.
