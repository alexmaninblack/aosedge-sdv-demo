// SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
// SPDX-License-Identifier: Apache-2.0
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const original = "issue-detail-Cwo5wfbq.js";
const expected = "e9641ee38d68332889f3b62649488ef5bc0fc9db1b0ad185a6cf8b9755e65686";
const digest = value => createHash("sha256").update(value).digest("hex");

// In this build Es is the model array in AgentConfigForm and te denotes a
// Codex harness. Use the same metadata for the options and model-change guard.
const edits = [
  ['function iA(e,t="Default"){return[{value:"",label:t},...mG(e).map(',
   'function iA(e,t="Default",sdvLevels){return[{value:"",label:t},...(sdvLevels??mG(e)).map('],
  ['vr=te?iA(Sa,"Auto").map(',
   'vr=te?iA(Sa,"Auto",Es.find(m=>m.id===Sa)?.reasoningEfforts).map('],
  ['const Rt=nP(bt?de:Te,fe),$e=',
   'const Rt=(te?Es.find(m=>m.id===fe)?.reasoningEfforts:void 0)??nP(bt?de:Te,fe),$e='],
];

/** Return a versioned settings chunk, retaining native options for models without metadata. */
export function settingsChunk(bytes) {
  if (digest(bytes) !== expected) return null;
  let source = bytes.toString("utf8");
  for (const [before, after] of edits) {
    if (source.split(before).length !== 2) return null;
    source = source.replace(before, () => after);
  }
  return { path: "/assets/sdv-settings-" + digest(source).slice(0, 20) + ".js", source };
}

/** Route module imports to a distinct URL so the original immutable cache entry stays intact. */
export function registerSettings(router, uiDist) {
  let asset;
  try {
    asset = settingsChunk(readFileSync(join(uiDist, "assets", original)));
  } catch {
    // Serve native settings when the installed build uses a different asset.
  }
  if (!asset) {
    console.warn("SDV effort picker disabled for an unrecognized Paperclip UI.");
    return html => html;
  }
  router.get(asset.path, (_req, res) => {
    res.set("Cache-Control", "public, max-age=31536000, immutable");
    res.type("application/javascript").send(asset.source);
  });
  const map = JSON.stringify({ imports: { ["/assets/" + original]: asset.path } });
  const markup = '<script type="importmap">' + map + '</script>';
  return html => html.replace("<head>", "<head>" + markup);
}
