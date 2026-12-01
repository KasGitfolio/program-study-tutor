// Browser check for the Display panel, driven over the Chrome DevTools Protocol (no npm packages).
// Usage: node display_panel.mjs <cdpPort> <appUrl>   → prints one JSON object with all measurements.
const [cdpPort, appUrl] = process.argv.slice(2);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let targets = [];
for (let i = 0; i < 50 && !targets.some((t) => t.type === "page"); i++) {
  try { targets = await (await fetch(`http://127.0.0.1:${cdpPort}/json/list`)).json(); } catch { /* not up yet */ }
  if (!targets.some((t) => t.type === "page")) await sleep(200);
}
const ws = new WebSocket(targets.find((t) => t.type === "page").webSocketDebuggerUrl);
await new Promise((r, j) => { ws.addEventListener("open", r, { once: true }); ws.addEventListener("error", j, { once: true }); });
let id = 0; const pending = new Map(); const errors = [];
ws.addEventListener("message", (m) => {
  const d = JSON.parse(m.data);
  if (d.method === "Runtime.exceptionThrown") errors.push(d.params.exceptionDetails.exception?.description || "error");
  if (d.id && pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
});
const send = (method, params = {}) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (expr) => (await send("Runtime.evaluate", { expression: expr, returnByValue: true })).result.result?.value;
await send("Page.enable"); await send("Runtime.enable");

// Everything measured in the page: the panel must be inside the viewport (and inside the sidebar on desktop),
// every control must be inside the panel, and the A−/A+ buttons must stay round.
const MEASURE = `(() => {
  const r = (el) => { const b = el.getBoundingClientRect(); return { l: b.left, t: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height }; };
  const panel = document.getElementById("display-panel"), side = document.querySelector(".sidebar");
  const P = r(panel), S = r(side), tol = 1;
  const outsidePanel = [...panel.querySelectorAll("button, input, label, output, legend, h2, p")]
    .filter((el) => { const e = r(el); return e.w && (e.l < P.l - tol || e.r > P.r + tol || e.t < P.t - tol || e.b > P.b + tol); })
    .map((el) => el.id || el.textContent.trim().slice(0, 20));
  const round = ["text-smaller", "text-larger"].map((i) => { const e = r(document.getElementById(i)); return Math.abs(e.w - e.h) <= 1; });
  return { visible: !panel.hidden, panel: P, sidebar: S, viewport: { w: innerWidth, h: innerHeight },
    inViewport: P.l >= 0 && P.t >= 0 && P.r <= innerWidth + tol && P.b <= innerHeight + tol,
    inSidebar: P.l >= S.l - tol && P.r <= S.r + tol,
    sidebarOverflow: getComputedStyle(side).overflow, outsidePanel, roundButtons: round.every(Boolean) };
})()`;

const results = [];
for (const [w, h, scale] of [[1440, 900, 1], [1280, 720, 1], [1280, 720, 1.3], [1280, 720, 1.5], [1024, 768, 0.85], [600, 900, 1]]) {
  await send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 1, mobile: false });
  await send("Page.navigate", { url: `${appUrl}/#/dashboard` }); await sleep(900);
  await ev(`localStorage.clear(); Prefs.setTheme("light"); Prefs.setScale(${scale})`);
  await send("Page.reload", { ignoreCache: true }); await sleep(1200);
  await ev(`document.getElementById("display-toggle").click()`); await sleep(250);
  results.push({ w, h, scale, ...(await ev(MEASURE)) });
}

// The controls actually work.
const controls = {};
await ev(`Prefs.setScale(1)`);
await ev(`document.getElementById("text-larger").click()`);
controls.largerScale = await ev(`Prefs.scale()`);
controls.rootFontPx = await ev(`parseFloat(getComputedStyle(document.documentElement).fontSize)`);
await ev(`document.getElementById("text-reset").click()`);
controls.resetScale = await ev(`Prefs.scale()`);
await ev(`document.querySelector('input[name="theme"][value="dark"]').click()`);
controls.darkTheme = await ev(`document.documentElement.dataset.theme`);
await ev(`document.querySelector('input[name="theme"][value="system"]').click()`);
controls.systemTheme = await ev(`document.documentElement.dataset.theme ?? null`);
await ev(`document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }))`);
controls.closedByEscape = await ev(`document.getElementById("display-panel").hidden`);

console.log(JSON.stringify({ results, controls, errors }));
ws.close();
