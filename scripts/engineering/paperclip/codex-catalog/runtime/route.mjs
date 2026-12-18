// SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
// SPDX-License-Identifier: Apache-2.0
import { join } from "node:path";
import { catalog, discover } from "./catalog.mjs";

const company = process.env.SDV_CODEX_CATALOG_COMPANY;
const store = /^[0-9a-f-]{36}$/.test(company ?? "") && catalog(join(
  process.env.PAPERCLIP_HOME, "instances", process.env.PAPERCLIP_INSTANCE_ID,
  "companies", company, "model-catalog", "codex.json",
));

/** Keep all other companies, adapter types and Runner providers on the original code path. */
export function handles(id, type, provider) {
  return Boolean(store && id === company && (type === "codex_local" ||
    (type === "paperclip_runner" && (!provider || provider === "codex"))));
}

/** The stock dropdown sends a same-origin GET with refresh=true on a button click. */
export function operatorRequest(req) {
  const site = req.get("sec-fetch-site");
  const origin = req.get("origin");
  const dest = req.get("sec-fetch-dest");
  const local = ["127.0.0.1:3120", "localhost:3120"].includes(req.get("host"));
  return local && req.actor.type === "board" && req.actor.source === "session" &&
    Boolean(req.actor.userId) && (!site || site === "same-origin") &&
    (!dest || dest === "empty") && (!origin || origin === "http://" + req.get("host")) &&
    (site === "same-origin" || Boolean(origin));
}

/** Reuse Paperclip authorization, default connection resolution and managed cleanup. */
export async function respond(req, res, refresh, api) {
  res.set("Cache-Control", "private, no-store");
  const pinned = await api.listAdapterModels("codex_local");
  if (!refresh) return res.json(await store.read(pinned));
  if (!operatorRequest(req)) throw api.forbidden("Refresh models from a signed-in operator session.");
  await api.assertBoardCanManageAgentsForCompany(req, company);
  const operator = req.actor.userId;
  const input = {
    companyId: company, responsibleUserId: operator, adapterType: "codex_local",
    agentId: "", config: {},
    binding: { mode: "responsible_user", provider: "openai", method: "subscription" },
  };
  try {
    const models = await store.refresh(pinned, operator, () =>
      api.withManagedAiProbe(api.db, input, managed => discover(managed, operator)));
    return res.json(models);
  } catch {
    // Never return CLI output, secret paths or provider error bodies to the browser.
    throw api.unprocessable("Codex could not refresh the shared model list. Check your default OpenAI subscription and retry. The saved list is unchanged.");
  }
}
