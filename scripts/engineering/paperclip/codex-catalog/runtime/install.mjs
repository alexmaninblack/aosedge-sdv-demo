// SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
// SPDX-License-Identifier: Apache-2.0
import { createHash } from "node:crypto";
import { registerHooks } from "node:module";

// Paperclip 2026.1202.0 has no company-aware model refresh plugin slot.
// Adapt the authorized models route and static settings UI for this build.
const entry = "file:///app/server/dist-runtime/server.mjs";
const expected = "d7337c498361101b8b64b27b77913d8f81330eb15b6774ebace0de2e2a56da45";
const anchor = "    const models5 = refresh ? await refreshAdapterModels(modelAdapterType) : await listAdapterModels(modelAdapterType);";
const route = new URL("./route.mjs", import.meta.url).href;
const settings = new URL("./settings.mjs", import.meta.url).href;
const compression = "      staticUi.use(staticUiCompression());";
const html = "readBrandedStaticIndexHtml(uiDist)";
const dispatch = [
  "    if (sdvCatalog.handles(companyId, type, provider)) {",
  "      return sdvCatalog.respond(req, res, refresh, {",
  "        db, listAdapterModels, withManagedAiProbe, assertBoardCanManageAgentsForCompany, forbidden, unprocessable",
  "      });",
  "    }",
].join("\n");

/** Incompatible bundles keep the native Paperclip model menu unchanged. */
export function integrate(source) {
  if (createHash("sha256").update(source).digest("hex") !== expected) return null;
  const code = Buffer.from(source).toString("utf8");
  if (code.split(anchor).length !== 2 || code.split(compression).length !== 2 ||
      code.split(".send(" + html + ")").length !== 2 ||
      code.split(".end(" + html + ")").length !== 2) return null;
  const setup = "const sdvIndex = sdvUi.registerSettings(staticUi, uiDist);";
  return "import * as sdvCatalog from " + JSON.stringify(route) + ";\n" +
    "import * as sdvUi from " + JSON.stringify(settings) + ";\n" +
    code.replace(anchor, dispatch + "\n" + anchor)
      .replace(compression, compression + "\n      " + setup)
      .replace(".send(" + html + ")", ".send(sdvIndex(" + html + "))")
      .replace(".end(" + html + ")", ".end(sdvIndex(" + html + "))");
}

registerHooks({
  load(url, context, nextLoad) {
    const original = nextLoad(url, context);
    if (url !== entry) return original;
    const source = integrate(original.source);
    if (!source) {
      console.warn("SDV Codex catalog disabled for an unrecognized Paperclip bundle.");
      return original;
    }
    console.info("SDV Codex catalog enabled for operator refresh.");
    return { ...original, source };
  },
});
