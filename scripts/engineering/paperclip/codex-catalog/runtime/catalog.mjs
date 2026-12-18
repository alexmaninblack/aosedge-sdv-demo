// SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
// SPDX-License-Identifier: Apache-2.0
import { execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdir, readFile, rename, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { promisify } from "node:util";

const run = promisify(execFile);
const idPattern = /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$/;
const validIds = ids => Array.isArray(ids) && ids.length > 0 && ids.length <= 512 &&
  ids.every(id => typeof id === "string" && idPattern.test(id)) &&
  new Set(ids).size === ids.length;

// Only expose values that Paperclip 2026.1202.0 can store and label.
const allowed = new Set(["minimal", "low", "medium", "high", "xhigh", "max", "ultra"]);
function validModels(models) {
  return Array.isArray(models) && validIds(models.map(m => m?.id)) &&
    models.every(({ reasoningEfforts: values }) => Array.isArray(values) &&
      values.every(value => allowed.has(value)) && new Set(values).size === values.length);
}

/** Only trust a newly fetched picker catalog. The CLI can also return bundled defaults offline. */
export function visibleModels(result, cache, started) {
  const fetched = Date.parse(cache.fetched_at);
  if (!Number.isFinite(fetched) || fetched < started - 1000 || fetched > Date.now() + 1000 ||
      !Array.isArray(cache.models) || !Array.isArray(result.models)) {
    throw new Error("Missing fresh Codex catalog");
  }
  const visible = rows => rows.filter(row => row.visibility === "list").map(row => ({
    id: row.slug, reasoningEfforts: row.supported_reasoning_levels?.map(level => level.effort),
  }));
  const models = visible(result.models);
  const remote = visible(cache.models);
  if (!validModels(models) || !validModels(remote) || models.length !== remote.length ||
      models.some(model => {
        const match = remote.find(row => row.id === model.id);
        return !match || match.reasoningEfforts.join() !== model.reasoningEfforts.join();
      })) {
    throw new Error("Incomplete Codex model or reasoning metadata");
  }
  return models;
}

/** Run only Codex metadata discovery inside Paperclip's disposable managed subscription home. */
export async function discover(managed, operator) {
  const home = managed.home;
  const provider = managed.config.env.CODEX_HOME;
  if (!home || provider !== join(home, "provider") || managed.accountOwnerUserId !== operator ||
      managed.config.managedAiRouting || managed.attribution.method !== "subscription") {
    throw new Error("A managed personal Codex subscription is required");
  }
  const file = join(provider, "models_cache.json");
  const started = Date.now();
  const { stdout } = await run("/usr/local/bin/codex", ["debug", "models"], {
    cwd: home, timeout: 12000, maxBuffer: 12 * 1024 * 1024,
    env: { HOME: home, CODEX_HOME: provider, PATH: "/usr/local/bin:/usr/bin:/bin" },
  });
  const cache = JSON.parse(await readFile(file, "utf8"));
  return visibleModels(JSON.parse(stdout), cache, started);
}

/** Update efforts for pinned IDs as well as additions. Preserve labels and pinned order. */
export function merge(pinned, discovered) {
  const existing = new Set(pinned.map(m => m.id));
  const levels = new Map(discovered.map(m => [m.id, m.reasoningEfforts]));
  const additions = discovered.filter(m => !existing.has(m.id)).map(({ id }) => ({ id, label: id }));
  return [...additions, ...pinned].map(model => {
    const reasoningEfforts = levels.get(model.id);
    return reasoningEfforts ? { ...model, reasoningEfforts } : model;
  });
}

/** One shared snapshot per Paperclip company. Reads never trigger discovery. */
export function catalog(file) {
  let pending;
  async function publish(probe) {
    // Paperclip must finish its managed credential cleanup before any publish.
    const models = await probe();
    if (!validModels(models)) throw new Error("Invalid Codex catalog");
    const snapshot = { version: 2, refreshedAt: new Date().toISOString(), models };
    await mkdir(dirname(file), { recursive: true, mode: 0o700 });
    const temp = file + "." + randomUUID();
    try {
      await writeFile(temp, JSON.stringify(snapshot, null, 2) + "\n", { flag: "wx", mode: 0o600 });
      await rename(temp, file);
    } finally {
      await rm(temp, { force: true });
    }
    return models;
  }
  return {
    async read(pinned) {
      try {
        const snapshot = JSON.parse(await readFile(file, "utf8"));
        if (snapshot.version === 2 && validModels(snapshot.models)) return merge(pinned, snapshot.models);
        // Old snapshots remain usable until the next explicit refresh.
        if (snapshot.version === 1 && validIds(snapshot.ids)) {
          return merge(pinned, snapshot.ids.map(id => ({ id })));
        }
      } catch (error) {
        if (error.code === "ENOENT") return pinned;
      }
      console.warn("SDV Codex catalog unavailable. Using pinned entries.");
      return pinned;
    },
    async refresh(pinned, operator, probe) {
      if (pending && pending.operator !== operator) throw new Error("Refresh already in progress");
      pending ??= { operator, result: publish(probe).finally(() => { pending = undefined; }) };
      return merge(pinned, await pending.result);
    },
  };
}
