#!/usr/bin/env node
// artifact-qa-dom.mjs <chrome-headless-shell> <file.html> <waitMs> [chrome flags...] — companion of scripts/artifact-qa.sh (v3).
// Opens the artifact in chrome-headless-shell with the SAME flags as the screenshot pass and reports, as one JSON object:
//   text/title : what the user actually SEES (document.body.innerText + document.title; display:none subtrees are excluded)
//   errors     : uncaught exceptions and console/log errors captured over CDP from navigation on (Runtime + Log domains).
//                Why: `--enable-logging=stderr` does print sync script errors but MISSED a deliberate `throw` inside a
//                setTimeout (timer-born uncaught exception) — the artifact that passed round 2b shipped `throw 'SELFTEST …'`.
//   motion     : two full-page captures `motionMs` apart (default 1200 ms) must differ; a page that draws one frame and dies
//                (the human reviewer's report: "renders but does not work, FPS 0, sliders dead") is byte-identical.
// CDP over Node's built-in WebSocket (Node >= 22); no npm dependencies. stdout: JSON {ok, …} | {ok:false, error}.
import { spawn } from "node:child_process";

const [chrome, file, waitMs, ...flags] = process.argv.slice(2);
if (!chrome || !file || !waitMs) {
  console.error("usage: miniv-artifact-qa-dom.mjs <chrome-headless-shell> <file.html> <waitMs> [chrome flags...]");
  process.exit(2);
}
if (typeof WebSocket === "undefined") {
  console.log(JSON.stringify({ ok: false, error: "Node without global WebSocket (need Node >= 22)" }));
  process.exit(2);
}
const MOTION_MS = Number(process.env.QA_MOTION_MS || 1200);
const url = file.startsWith("file://") ? file : "file://" + file;
const proc = spawn(chrome, ["--headless=new", "--no-sandbox", "--disable-gpu-sandbox", "--window-size=1280,720", "--hide-scrollbars",
  "--remote-debugging-port=0", ...flags, "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
let wsUrl = null;
let buf = "";
let done = false;
const exit = (code, obj) => {
  if (done) return;
  done = true;
  try { proc.kill("SIGKILL"); } catch {}
  if (obj) console.log(JSON.stringify(obj));
  process.exit(code);
};
const guard = setTimeout(() => exit(2, { ok: false, error: "timeout waiting for the DevTools endpoint or the page probe" }), 80000);
proc.stderr.on("data", (d) => {
  buf += d.toString();
  const m = buf.match(/DevTools listening on (ws:\/\/[^\s]+)/);
  if (m && !wsUrl) { wsUrl = m[1]; main(); }
});
proc.on("exit", (code) => exit(2, { ok: false, error: `chrome exited rc=${code} before the DevTools endpoint` }));
proc.on("error", (e) => exit(2, { ok: false, error: `spawn failed: ${e.message}` }));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const hash = (s) => { let h = 5381; for (let i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) >>> 0; return h.toString(16); };

function main() {
  const ws = new WebSocket(wsUrl);
  let id = 0;
  const pending = new Map();
  const errors = [];
  const send = (method, params = {}, sessionId) => new Promise((res, rej) => {
    const i = ++id;
    pending.set(i, { res, rej });
    ws.send(JSON.stringify({ id: i, method, params, ...(sessionId ? { sessionId } : {}) }));
  });
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      const p = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) p.rej(new Error(msg.error.message)); else p.res(msg.result);
      return;
    }
    const p = msg.params || {};
    if (msg.method === "Runtime.exceptionThrown") {
      const d = p.exceptionDetails || {};
      const desc = (d.exception && (d.exception.description || d.exception.value)) || d.text || "exception";
      errors.push({ kind: "exception", text: String(desc).slice(0, 400), line: (d.lineNumber ?? -1) + 1 });
    } else if (msg.method === "Runtime.consoleAPICalled" && (p.type === "error" || p.type === "assert")) {
      errors.push({ kind: "console." + p.type, text: (p.args || []).map((a) => String(a.value ?? a.description ?? "")).join(" ").slice(0, 400) });
    } else if (msg.method === "Log.entryAdded" && p.entry && p.entry.level === "error") {
      errors.push({ kind: "log", text: String(p.entry.text || "").slice(0, 400), url: p.entry.url || "", line: (p.entry.lineNumber ?? -1) + 1 });
    }
  };
  ws.onerror = (e) => exit(2, { ok: false, error: `websocket error: ${e.message || "unknown"}` });
  ws.onopen = async () => {
    try {
      // about:blank first so Runtime/Log are enabled BEFORE any page script runs (exceptions are not replayed).
      const { targetId } = await send("Target.createTarget", { url: "about:blank" });
      const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
      await send("Runtime.enable", {}, sessionId);
      await send("Log.enable", {}, sessionId);
      await send("Page.navigate", { url }, sessionId);
      await sleep(Number(waitMs));
      const a = (await send("Page.captureScreenshot", { format: "png" }, sessionId)).data;
      await sleep(MOTION_MS);
      const b = (await send("Page.captureScreenshot", { format: "png" }, sessionId)).data;
      const ev = await send("Runtime.evaluate", {
        expression: "JSON.stringify({title: document.title, state: document.readyState, text: ((document.body && document.body.innerText) || '').slice(0, 20000)})",
        returnByValue: true,
      }, sessionId);
      const val = JSON.parse(ev.result.value);
      clearTimeout(guard);
      // Dedupe by kind+text (a per-frame exception repeats hundreds of times).
      const seen = new Set();
      const uniq = errors.filter((e) => { const k = e.kind + "|" + e.text; if (seen.has(k)) return false; seen.add(k); return true; });
      exit(0, { ok: true, title: val.title, state: val.state, text: val.text, errorCount: errors.length, errors: uniq.slice(0, 12),
        motion: { changed: a !== b, bytesA: a.length, bytesB: b.length, hashA: hash(a), hashB: hash(b), motionMs: MOTION_MS } });
    } catch (e) {
      clearTimeout(guard);
      exit(2, { ok: false, error: String((e && e.message) || e) });
    }
  };
}
