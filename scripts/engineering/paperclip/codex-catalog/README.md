<!-- SPDX-FileCopyrightText: 2026 EPAM Systems, Inc. -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Refresh Codex models in SDV Engineering

Open [SDV Engineering Coordinator](http://127.0.0.1:3120/SDV/agents/sdv-engineering-coordinator/runtime)
or another Codex agent. Under **Harness / Runtime**, open **Model** and click
**Refresh models** with an empty search field. New entries appear above the
pinned list. One click refreshes the company catalog for all local Codex agents
and Codex on Paperclip Runner. Open **Thinking effort** to see the choices
for the selected model. Reload any page opened before the extension update
once to load the new settings component.

The action does not save agent settings, start agent jobs, send prompts, run
model tests or change the saved effort. No scheduled job is installed.
Only entries visible to the operator's default personal Codex subscription
receive fresh metadata. Auto delegates the choice to Codex. The other
choices reflect the levels advertised by each model. A pinned entry absent
from that response keeps its original Paperclip choices. The subscription
has not confirmed those fallback choices.

## What the controller does

- A normal settings request reads the saved snapshot and the 20 model entries
  pinned in the Paperclip Compose environment.
- An explicit refresh requires a local, same-origin Board session with agent
  management permission. The service uses the current operator's managed
  OpenAI subscription. It has no fallback to another user's credentials.
- Paperclip supplies a disposable home to the installed Codex CLI. The probe
  runs `codex debug models` with a 12-second timeout. It requires a fresh
  provider cache consistent with the visible CLI entries. The extension saves
  only visible model IDs, their supported effort values, the format version
  and the refresh time. Each set of levels must match the fresh provider
  cache. An empty set leaves Auto as the only option. An invalid or unknown
  level rejects the refresh and preserves the previous snapshot.
- The extension publishes a complete snapshot by atomic rename after managed
  cleanup. Repeated clicks by one operator share a pending request. A failed
  refresh leaves the previous snapshot in place. If no valid file exists,
  ordinary reads fall back to the pinned menu.
- Each successful refresh replaces the discovered entries. Entries present
  only in a previous provider response can disappear from the menu. Pinned
  entries and agent assignments remain unchanged.
- The local file lives under
  `paperclip/instances/default/companies/<company-id>/model-catalog/codex.json`
  relative to the engineering root. Preserve it with the instance or use the
  button again to regenerate it. Version 1 snapshots still open with native
  effort choices. The next successful operator refresh writes version 2.

## Maintenance

The local Compose service mounts `runtime/` read-only under
`/opt/sdv-codex-catalog` and passes `--import` to its own Node process.
`SDV_CODEX_CATALOG_COMPANY` selects the SDV Engineering company UUID.
The integration is an in-memory adapter to the settings route in Paperclip
2026.1202.0, using Codex CLI 0.172.0. It is not a standard Paperclip plugin.
The image and source bundles on disk remain intact. No other adapter or
company is routed through the catalog handler.

The settings integration verifies the installed UI chunk, serves an
in-memory copy at a distinct content-addressed URL and maps the original
module to that URL in the HTML. Only the Codex settings dropdown and the
effort compatibility check on model changes use the additional metadata.
The chat composer and agent execution settings are outside this change.
Models with no additional metadata use the original behavior.

The adapter checks the server and UI SHA-256 digests and each integration point.
An unrecognized build retains Paperclip's native behavior. Before an upgrade,
inspect the request handler, operator checks, managed probe lifecycle, CLI
format and UI behavior. Prefer a native company-aware refresh hook if available.
Do not update the hash alone.

Run `node --test test.mjs` with Node 24.23 or newer. For the two bundle tests,
set `PAPERCLIP_TEST_BUNDLE=/app/server/dist-runtime/server.mjs` and
`PAPERCLIP_TEST_UI=/app/ui/dist` in the matching container test environment.
Check the following after any change.

1. Open a dropdown without clicking Refresh. The saved timestamp must stay
   unchanged.
2. Click Refresh once. Confirm that the timestamp advances and each newly
   discovered identifier appears once across all Codex menus.
3. Compare the selected model's Thinking effort choices with the provider
   response, including a model without Ultra when one is available.
4. Check that the selected model and effort are unchanged. Verify that the
   controller is healthy and the delivery worker is ready.

To disable this extension, remove only its Node command override, the scoped
company variable and the read-only catalog mount from the local Paperclip
service. Keep the pinned model catalog and the existing Runner transport
override. Recreate only the Paperclip service on its original pinned image.
The retained snapshot is inert when the extension is disabled.

Run the [offline catalog tests](test.mjs) with Node.js. The two checks
that depend on the pinned server and UI need separate local inputs.
Instance-specific verification reports stay with the operator.
