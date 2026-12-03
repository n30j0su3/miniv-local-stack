#!/usr/bin/env node
// miniv-artifact-qa-dom.mjs <chrome-headless-shell> <file.html> <waitMs> [chrome flags...] — companion of miniv-artifact-qa.sh.
// Opens the artifact in chrome-headless-shell with the SAME flags as the screenshot pass and, after waitMs of real time,
// returns the text the user actually SEES: document.body.innerText (display:none / visibility:hidden subtrees are excluded),
// plus document.title. Why: a plain --dump-dom parse cannot see computed styles, so an error template hidden by a CSS rule
// (expert-cache artifact: <div id="fallback"> "WebGL2 no disponible ...") looked visible and failed the only true PASS,
// while a LARGE boot-failure card (flash-fast round 2b) passed the pixel bar with 58.61% non-black.
// CDP over Node's built-in WebSocket (Node >= 22); no npm dependencies. stdout: JSON {ok, title, text, state} | {ok:false, error}.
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
const guard = setTimeout(() => exit(2, { ok: false, error: "timeout waiting for the DevTools endpoint or the page probe" }), 75000);
proc.stderr.on("data", (d) => {
  buf += d.toString();
  const m = buf.match(/DevTools listening on (ws:\/\/[^\s]+)/);
  if (m && !wsUrl) { wsUrl = m[1]; main(); }
});
proc.on("exit", (code) => exit(2, { ok: false, error: `chrome exited rc=${code} before the DevTools endpoint` }));
proc.on("error", (e) => exit(2, { ok: false, error: `spawn failed: ${e.message}` }));

function main() {
  const ws = new WebSocket(wsUrl);
  let id = 0;
  const pending = new Map();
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
    }
  };
  ws.onerror = (e) => exit(2, { ok: false, error: `websocket error: ${e.message || "unknown"}` });
  ws.onopen = async () => {
    try {
      const { targetId } = await send("Target.createTarget", { url });
      const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
      await new Promise((r) => setTimeout(r, Number(waitMs)));
      const ev = await send("Runtime.evaluate", {
        expression: "JSON.stringify({title: document.title, state: document.readyState, text: ((document.body && document.body.innerText) || '').slice(0, 20000)})",
        returnByValue: true,
      }, sessionId);
      const val = JSON.parse(ev.result.value);
      clearTimeout(guard);
      exit(0, { ok: true, title: val.title, state: val.state, text: val.text });
    } catch (e) {
      clearTimeout(guard);
      exit(2, { ok: false, error: String((e && e.message) || e) });
    }
  };
}
