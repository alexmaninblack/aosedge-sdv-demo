// SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import { test, after } from "node:test";
import { mkdtemp, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { catalog, visibleModels, merge } from "./runtime/catalog.mjs";
import { registerSettings, settingsChunk } from "./runtime/settings.mjs";
import { spawnSync } from "node:child_process";
import { integrate } from "./runtime/install.mjs";

const dir = await mkdtemp(join(tmpdir(), "model-tests-"));
after(() => rm(dir, { recursive: true, force: true }));
const company = "cccccccc-1111-2222-3333-444444444444";
process.env.SDV_CODEX_CATALOG_COMPANY = company;
process.env.PAPERCLIP_HOME = dir;
process.env.PAPERCLIP_INSTANCE_ID = "test";
const { handles, operatorRequest, respond } = await import("./runtime/route.mjs");
const pinned = [{ id: "pinned", label: "Pinned" }];
const operator = { type: "board", source: "session", userId: "test" };
function request(headers = {}, actor = operator) {
  return { actor, get: k => ({ host: "127.0.0.1:3120", "sec-fetch-site": "same-origin", ...headers })[k] };
}
const res = { set() {}, json: body => body };
const listAdapterModels = async () => pinned;
const api = { listAdapterModels, forbidden: Error, unprocessable: Error };

test("only SDV Codex agent settings and Codex Runner use this catalog", () => {
  assert.ok(handles(company, "codex_local"));
  assert.ok(handles(company, "paperclip_runner", "codex"));
  assert.ok(!handles("different", "codex_local"));
  assert.ok(!handles(company, "paperclip_runner", "claude_managed"));
  assert.ok(!handles(company, "process"));
});

test("opening the dropdown does not perform discovery or access credentials", async () => {
  assert.deepEqual(await respond(request(), res, false, api), pinned);
});

test("refresh requires an operator session, same origin and company management rights", async () => {
  assert.ok(operatorRequest(request()));
  for (const req of [
    request({}, { ...operator, type: "agent" }), request({}, { ...operator, source: "board_key" }),
    request({ "sec-fetch-site": "cross-site" }), request({ origin: "https://other.invalid" }),
    request({ "sec-fetch-dest": "image" }), request({ host: "bad.invalid" }),
    request({ "sec-fetch-site": undefined }),
  ]) await assert.rejects(respond(req, res, true, api), /signed-in operator/);
  await assert.rejects(respond(request(), res, true, { ...api,
    assertBoardCanManageAgentsForCompany: async () => { throw Error("not permitted"); },
  }), /not permitted/);
});

test("subscription errors are sanitized and never replace the saved list", async () => {
  await assert.rejects(respond(request(), res, true, { ...api,
    assertBoardCanManageAgentsForCompany: async () => {},
    withManagedAiProbe: async (_db, input) => {
      if (input.responsibleUserId !== operator.userId) return [];
      throw Error("private provider response");
    },
  }), e => /saved list is unchanged/.test(e.message) && !e.message.includes("private"));
  assert.deepEqual(await respond(request(), res, false, api), pinned);
});

test("only visible IDs from a fresh matching subscription catalog are accepted", () => {
  const started = Date.now();
  const models = [
    { slug: "pinned", visibility: "list", supported_reasoning_levels: [{ effort: "max" }] },
    { slug: "new", visibility: "list", supported_reasoning_levels: [{ effort: "high" }] },
    { slug: "reserved", visibility: "hide" }];
  const cache = { models, fetched_at: new Date().toISOString() };
  const entries = visibleModels({ models }, cache, started);
  assert.deepEqual(merge(pinned, entries), [
    { id: "new", label: "new", reasoningEfforts: ["high"] },
    { id: "pinned", label: "Pinned", reasoningEfforts: ["max"] },
  ]);
  assert.deepEqual(pinned, [{ id: "pinned", label: "Pinned" }]);
  const mismatch = structuredClone(cache);
  mismatch.models[0].supported_reasoning_levels.push({ effort: "ultra" });
  assert.throws(() => visibleModels({ models }, mismatch, started));
  assert.throws(() => visibleModels({ models }, {}, started));
  assert.throws(() => visibleModels({ models }, { ...cache, fetched_at: "2001-01-01" }, started));
  assert.throws(() => visibleModels({ models: [models[0]] }, cache, started));
  assert.throws(() => visibleModels({ models: [...models, models[0]] }, cache, started));
});

test("double clicks share one probe and reloads read one durable result", async () => {
  const path = join(dir, "snapshot", "codex.json");
  const shared = catalog(path);
  let count = 0;
  let finish;
  const gate = new Promise(resolve => { finish = resolve; });
  const probe = async () => { count++; await gate; return [{ id: "new", reasoningEfforts: ["low"] }]; };
  const first = shared.refresh(pinned, "A", probe);
  const next = shared.refresh(pinned, "A", probe);
  await assert.rejects(shared.refresh(pinned, "B", probe), /already in progress/);
  assert.deepEqual(await shared.read(pinned), pinned);
  finish();
  assert.deepEqual(await first, await next);
  assert.equal(count, 1);
  assert.deepEqual(await catalog(path).read(pinned), await first);
  assert.deepEqual(await shared.refresh(pinned, "A", probe), await first);
  assert.deepEqual(await readdir(dirname(path)), ["codex.json"]);
});

test("invalid results, offline CLI or failed cleanup keep the previous file byte for byte", async () => {
  const file = join(dir, "recovery.json");
  const shared = catalog(file);
  await shared.refresh(pinned, "A", async () => [{ id: "new", reasoningEfforts: ["low"] }]);
  const previous = await readFile(file);
  const item = { id: "new", reasoningEfforts: ["high"] };
  for (const result of [null, [], [item, item], [null], [{ ...item, id: "bad id" }],
    [{ ...item, reasoningEfforts: ["high", "high"] }], [{ ...item, reasoningEfforts: ["unknown"] }],
    [{ ...item, reasoningEfforts: null }]]) {
    await assert.rejects(shared.refresh(pinned, "A", async () => result));
  }
  await assert.rejects(shared.refresh(pinned, "A", async () => { throw Error("offline"); }));
  assert.deepEqual(await readFile(file), previous);
  await writeFile(file, "{broken");
  assert.deepEqual(await shared.read(pinned), pinned);
});

test("an unknown upstream build is left unchanged", () => {
  assert.equal(integrate("different build"), null);
  assert.equal(settingsChunk(Buffer.from("different build")), null);
});

test("installed controller has the expected catalog and settings integration points",
  { skip: !process.env.PAPERCLIP_TEST_BUNDLE }, async () => {
    const source = integrate(await readFile(process.env.PAPERCLIP_TEST_BUNDLE));
    assert.equal(source.split("sdvCatalog.respond(").length, 2);
    assert.ok(source.includes("await refreshAdapterModels(modelAdapterType)"));
    assert.equal(source.split("sdvIndex(readBrandedStaticIndexHtml(uiDist))").length, 3);
  });

test("one explicit action upgrades a v1 menu and later refreshes replace effort metadata", async () => {
  const file = join(dir, "transition.json");
  const shared = catalog(file);
  const old = JSON.stringify({ version: 1, ids: ["new", "pinned"] });
  await writeFile(file, old);
  assert.deepEqual(await shared.read(pinned), [{ id: "new", label: "new" }, ...pinned]);
  assert.equal(await readFile(file, "utf8"), old);
  const first = await shared.refresh(pinned, "A", async () => [
    { id: "pinned", reasoningEfforts: ["high", "max", "ultra"] },
    { id: "new", reasoningEfforts: ["high", "max"] },
  ]);
  assert.deepEqual(first[0].reasoningEfforts, ["high", "max"]);
  assert.deepEqual(first[1].reasoningEfforts, ["high", "max", "ultra"]);
  assert.deepEqual(await catalog(file).read(pinned), first);
  const next = await shared.refresh(pinned, "A", async () => [
    { id: "new", reasoningEfforts: [] },
  ]);
  assert.deepEqual(next, [{ id: "new", label: "new", reasoningEfforts: [] }, ...pinned]);
  assert.deepEqual(await catalog(file).read(pinned), next);
});

test("installed UI loads a versioned chunk with native per-model choices and fallback",
  { skip: !process.env.PAPERCLIP_TEST_UI }, () => {
    let path, serve, source;
    const index = registerSettings({ get: (url, handler) => { path = url; serve = handler; } },
      process.env.PAPERCLIP_TEST_UI);
    assert.match(path, /^\/assets\/sdv-settings-[a-f0-9]+\.js$/);
    const html = index('<head><script type="module"></script></head>');
    assert.ok(html.includes(path));
    assert.ok(html.indexOf("importmap") < html.indexOf('type="module"'));
    serve({}, { set() {}, type: () => ({ send: text => { source = text; } }) });
    assert.ok(source.includes("Es.find(m=>m.id===Sa)?.reasoningEfforts"));
    assert.ok(source.includes("Es.find(m=>m.id===fe)?.reasoningEfforts"));
    assert.ok(source.includes("sdvLevels??mG(e)"));
    const syntax = spawnSync(process.execPath, ["--input-type=module", "--check"], { input: source });
    assert.equal(syntax.status, 0);
  });
