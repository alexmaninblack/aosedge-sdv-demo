<!-- SPDX-FileCopyrightText: 2026 EPAM Systems, Inc. -->
<!-- SPDX-License-Identifier: MIT -->

# Rehearse a project change before a live trial

Use this offline check after changing intake, delegation or delivery.
The example follows the Assessment request from SDV-172. An operator
wants the position of the first AVAILABLE message after a capture gap.
The count stops there. Validation continues through the recording.
A truncated recording must indicate unconfirmed recovery.

The historical run reached a draft after several repairs. It establishes
the product result and the path after DCO. The later
[AutoSpeed trial](../planning/active/sdv-engineering-team.md#phase-12-acceptance)
demonstrated uninterrupted delivery for a new request.

## Acceptance contract

| From | Accountable role | Required evidence before the next step |
| --- | --- | --- |
| Owner message | Coordinator | Preserve the original language, text and message ID. Resolve the profile, component and trace. Reuse exactly one assignment on replay. |
| Scope proposal | Project Lead | Compare the pinned base, specification and open draft. Explain why the reference can be read independently. Stop on competing writes or changed inputs. |
| Native question | AI-DLC driver | Record one park event and preserve the unanswered question. Separate the native audit from delegated decisions. |
| Technical choice | Architect, Product and Product Lead | Resolve reversible details in separate sessions. Stop on a conflict with intent or authority. Keep the original text distinct from the English interpretation. |
| Returned design | Product, Architect and independent architecture reviewer | Revise both the requirement and design. Verify the replacement before the coordinator transfers the work. Preserve the earlier finding. |
| Reserved handoff | Delivery worker | Reconcile the original request, monitor, document revisions and reservation. A pending watchdog is a wait. Never start a second intent to recover the first. |
| Implementation | Engineer | Inspect all source pages, submit only the authorized files and demonstrate the failing control. Require a recorded failure before a distinct correction. |
| Unsigned verification | QA and independent reviewer | Check the same tree. A missing page, failed check or stale verdict cannot authorize signing. |
| Contribution | Owner | Only the addressed human can authorize the exact document revision, tree and scope. Repeated polls must preserve one request. Rejection stops delivery. |
| Signed verification | Worker, QA and independent reviewer | Check the parent, tree and trailer. Repeat baseline and candidate tests, then run QA and review on the same commit with fresh receipts. |
| Draft and return | Git adapter and Coordinator | Reconcile remote writes against the exact head. Verify the draft, report and log before closing. Confirm one reply on the originating chat and release the parked workspace. |

## Run the offline check

From the integration repository with Python 3.12, run

```sh
python3.12 -B -m unittest discover -s tests -p 'test_project_journey.py' -v
```

Use a fresh temporary directory for each case. The tests exercise the
registered Vision profile, worker and handoff code. An in-memory Board,
scripted agent replies, native process responses, source snapshots, test
runner and Git transport replace external systems. All decision identities
and Git objects are fixtures. No account, external checkout, device or
production queue is required. A simulated DCO has no authority outside
this test.

### Check a delayed native process

Run the journey suite above and the process checks from the same checkout.

```sh
python3.12 -B -m unittest discover -s tests -p 'test_project_handoff.py' -v
```

The lifetime tests use short deadlines and a local sleeping Python child.
The delayed success case retains the original process. The expiry case
requires the child to be reaped. The journey suite simulates a driver
loss with a late question, a partial turn, an unrelated blocker, a
mismatched final message and a timed-out child with residual output.
Only the verified question can proceed. Check for one intent, one park,
one DCO request and no stale pause announcement after recovery.

## Reproduce an incomplete design review

The source recovery case models the stop observed in SDV-181. The
coordinator had identified the right component. The product and design
sessions received different sets of files. A reviewer could read the
entry point but could not verify admission and recovery against the
component implementation. Repeating the review with the same inputs
could not supply that evidence.

Run the same suite above. Check these outcomes in
`test_returned_partial_sources_resume_at_the_authors_only`.

1. A recorded clarification, original design and two returned revisions
   refer to the original request. A changed review stops recovery before
   a new session starts.
2. With the original evidence restored, two recovery calls launch one
   continuation. Only the product author, architect and independent
   reviewer prepare the replacement. They see the additional sources
   and the unresolved finding. There is one native intent and one park.
3. The coordinator assesses the replacement. Engineering, QA and the
   reviewer receive the same references. Two polls produce a single
   pending sign-off request. No commit exists at that boundary.

The separate draft journey uses a simulated owner answer. It checks
the signed candidate, fresh verification, one draft and the chat reply.
Keep that evidence distinct from a live owner decision.

The check qualifies transitions and receipts. It cannot establish the
quality of a model's reasoning, server scheduling, product behavior or
hardware readiness. Keep the [live qualification](../planning/active/sdv-engineering-team.md#execution-checkpoints)
separate. Observe a new request from the owner, with DCO as the only
routine human action. Escalate unresolved conflicts with evidence and
options. Stop the live trial if a manual repair is required.
