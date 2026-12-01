// Browser check of the API-key setup flow over the Chrome DevTools Protocol (no npm packages).
// Usage: node setup_flow.mjs <cdpPort> <appUrl> <goodKey> <badKey>  → prints one JSON object.
const [cdpPort, appUrl, goodKey, badKey] = process.argv.slice(2);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let targets = [];
for (let i = 0; i < 50 && !targets.some((t) => t.type === "page"); i++) {
  try { targets = await (await fetch(`http://127.0.0.1:${cdpPort}/json/list`)).json(); } catch { /* not up yet */ }
  if (!targets.some((t) => t.type === "page")) await sleep(200);
}
const ws = new WebSocket(targets.find((t) => t.type === "page").webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener("open", r, { once: true }));
let id = 0; const pending = new Map(); const errors = []; const requests = []; const extra = new Map();
ws.addEventListener("message", (m) => {
  const d = JSON.parse(m.data);
  if (d.method === "Runtime.exceptionThrown") errors.push(d.params.exceptionDetails.exception?.description || "error");
  if (d.method === "Network.requestWillBeSent") requests.push({ id: d.params.requestId, url: d.params.request.url, headers: { ...d.params.request.headers }, method: d.params.request.method });
  if (d.method === "Network.requestWillBeSentExtraInfo") extra.set(d.params.requestId, d.params.headers);
  if (d.id && pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
});
const send = (method, params = {}) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => (await send("Runtime.evaluate", { expression: e, returnByValue: true, awaitPromise: true })).result.result?.value;
const typeInto = async (selector, text) => {
  await ev(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); el.value = ""; el.focus(); })()`);
  await send("Input.insertText", { text });  // real keyboard-style input, like pasting
};
const waitFor = async (expr, ms = 8000) => { for (let t = 0; t < ms; t += 100) { if (await ev(expr)) return true; await sleep(100); } return false; };
// Everything the browser could have kept: DOM (incl. input values), storage, URL, cookies.
const leakProbe = (key) => `(() => {
  const k = ${JSON.stringify(key)};
  const inputs = [...document.querySelectorAll("input")].map((i) => i.value).join(" ");
  const store = (s) => { try { return Object.keys(s).map((x) => x + "=" + s.getItem(x)).join(" "); } catch { return ""; } };
  return [document.documentElement.outerHTML, inputs, store(localStorage), store(sessionStorage), location.href, document.cookie]
    .some((t) => t.includes(k));
})()`;

await send("Page.enable"); await send("Runtime.enable"); await send("Network.enable");
await send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
const out = {};

// 1) First launch without a key → welcome screen with a password field.
await send("Page.navigate", { url: `${appUrl}/` });
out.redirectedToSetup = await waitFor(`location.hash === "#/setup" && !!document.querySelector("#api-key")`);
out.inputType = await ev(`document.querySelector("#api-key").type`);
out.bannerShown = await ev(`!document.getElementById("banner").hidden`);

// 2) Invalid key → helpful error, still on setup, key not echoed.
await typeInto("#api-key", badKey);
await ev(`document.querySelector(".key-form button[type=submit]").click()`);
out.invalidError = await waitFor(`!!document.querySelector(".key-form .notice.error")`) &&
  await ev(`document.querySelector(".key-form .notice.error").textContent`);
out.stillOnSetup = await ev(`location.hash === "#/setup"`);
out.badKeyInErrorText = await ev(`document.querySelector(".key-form .notice.error").textContent.includes(${JSON.stringify(badKey)})`);

// 3) Valid key → dashboard; nothing about the key left in the browser.
await typeInto("#api-key", goodKey);
await ev(`document.querySelector(".key-form button[type=submit]").click()`);
out.wentToDashboard = await waitFor(`location.hash === "#/dashboard" && !!document.querySelector("h1")`);
out.bannerHiddenAfter = await ev(`document.getElementById("banner").hidden`);
out.goodKeyLeakedAfterConnect = await ev(leakProbe(goodKey));

// The browser's real POST carried our Origin (proves the Referrer-Policy/Origin guard works with real Chrome).
const keyPost = requests.find((r) => r.method === "POST" && r.url.endsWith("/api/ai/key"));
const sent = keyPost ? { ...keyPost.headers, ...(extra.get(keyPost.id) || {}) } : {};
out.postOrigin = sent.Origin || sent.origin || null;
out.keyInAnyUrl = requests.some((r) => r.url.includes(goodKey));

// 4) Restart: reload the page → goes straight to the dashboard (no setup screen).
await send("Page.navigate", { url: `${appUrl}/` });
await sleep(1500);
out.afterReloadHash = await ev(`location.hash`);

// 5) Settings shows "Connected" without any part of the key; Replace then Remove.
await send("Page.navigate", { url: `${appUrl}/#/settings` });
out.settingsConnected = await waitFor(`document.querySelector(".conn-status.on") !== null`);
out.settingsText = await ev(`document.querySelector(".conn-status").innerText`);
out.goodKeyLeakedOnSettings = (await ev(leakProbe(goodKey))) || (await ev(leakProbe(goodKey.slice(-8))));
await ev(`[...document.querySelectorAll("button")].find((b) => b.textContent === "Replace key").click()`);
const second = goodKey.replace("GOOD", "GOODTWO");
await typeInto("#api-key", second);
await ev(`document.querySelector(".key-form button[type=submit]").click()`);
out.replaced = await waitFor(`document.querySelector("#api-key")?.closest("[hidden]") !== null && document.querySelector(".conn-status.on") !== null && [...document.querySelectorAll(".toast")].some((t) => t.textContent === "API key replaced")`);
out.secondLeaked = await ev(leakProbe(second));
await send("Page.addScriptToEvaluateOnNewDocument", { source: "window.confirm = () => true;" });
await ev(`window.confirm = () => true`);
await ev(`[...document.querySelectorAll("button")].find((b) => b.textContent === "Remove key").click()`);
out.removed = await waitFor(`document.querySelector(".conn-status.off") !== null`);
out.bannerBackAfterRemove = await ev(`!document.getElementById("banner").hidden`);

out.errors = errors;
console.log(JSON.stringify(out));
ws.close();
