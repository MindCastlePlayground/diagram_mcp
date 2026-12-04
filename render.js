import fs from "node:fs";
import path from "node:path";
import readline from "node:readline";
import { fileURLToPath } from "node:url";

import { BrowserPool, chromiumStatus } from "./render/browser.js";
import { renderExcalidraw } from "./render/excalidraw.js";
import { mermaidBundlePath, renderMermaid } from "./render/mermaid.js";

const root = path.dirname(fileURLToPath(import.meta.url));
const pool = new BrowserPool();

function packMessage(error) {
  if (error && (error.str || error.message)) {
    return String(error.str || error.message);
  }
  return String(error);
}

async function handle(payload) {
  if (!payload || typeof payload !== "object") {
    return { ok: false, message: "renderer received an invalid request" };
  }
  if (payload.action === "status") {
    const browser = chromiumStatus();
    return {
      ok: true,
      chromium: browser.chromium,
      chromiumPath: browser.chromiumPath,
      bundle: fs.existsSync(mermaidBundlePath(root)),
    };
  }
  if (payload.action === "excalidraw") {
    return renderExcalidraw(pool, payload);
  }
  if (payload.action === "mermaid" || payload.action === "compile") {
    return renderMermaid(pool, root, payload);
  }
  return { ok: false, message: `unknown renderer action ${payload.action}` };
}

async function runOneShot() {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  const text = Buffer.concat(chunks).toString("utf8").trim();
  if (!text) {
    process.stdout.write(JSON.stringify({ ok: false, message: "renderer received an empty request" }));
    return;
  }
  try {
    const payload = JSON.parse(text);
    const result = await handle(payload);
    process.stdout.write(JSON.stringify(result));
  } catch (error) {
    process.stdout.write(JSON.stringify({ ok: false, message: packMessage(error) }));
  } finally {
    await pool.close();
  }
}

async function runWorker() {
  const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
  for await (const rawLine of rl) {
    const line = rawLine.trim();
    if (!line) continue;
    let payload;
    try {
      payload = JSON.parse(line);
    } catch (error) {
      process.stdout.write(JSON.stringify({ ok: false, message: `invalid json: ${packMessage(error)}` }) + "\n");
      continue;
    }
    if (payload.action === "shutdown") {
      await pool.close();
      process.stdout.write(JSON.stringify({ id: payload.id, ok: true }) + "\n");
      break;
    }
    let result;
    try {
      result = await handle(payload);
    } catch (error) {
      result = { ok: false, repairable: false, message: packMessage(error) };
    }
    if (payload.id !== undefined) {
      result = { id: payload.id, ...result };
    }
    process.stdout.write(JSON.stringify(result) + "\n");
  }
  await pool.close();
}

const isWorker = process.argv.includes("--worker");
(isWorker ? runWorker() : runOneShot()).catch(async (error) => {
  await pool.close().catch(() => {});
  process.stdout.write(JSON.stringify({ ok: false, message: packMessage(error) }) + (isWorker ? "\n" : ""));
});
