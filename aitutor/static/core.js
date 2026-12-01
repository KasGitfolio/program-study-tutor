"use strict";
/* Core helpers: API client, safe DOM builder, escaping Markdown renderer, code highlighter, toasts. */

const SESSION_ID = (() => {
  try {
    let id = sessionStorage.getItem("aitutor-session");
    if (!id) { id = crypto.randomUUID(); sessionStorage.setItem("aitutor-session", id); }
    return id;
  } catch { return crypto.randomUUID(); }
})();

class ApiError extends Error {
  constructor(message, status, retryable, data = {}) { super(message); this.status = status; this.retryable = retryable; this.data = data; }
}

async function api(path, { method = "GET", body, form } = {}) {
  const headers = { "X-Study-Session": SESSION_ID };
  let payload;
  if (form) payload = form;
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  let res;
  try {
    res = await fetch(path, { method, headers, body: payload });
  } catch {
    throw new ApiError("Cannot reach the Program Study Tutor server. Is it running?", 0, true);
  }
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    let msg = data.detail;
    if (Array.isArray(msg)) msg = msg.map((d) => d.msg).join("; ");
    throw new ApiError(msg || `Request failed (${res.status})`, res.status, !!data.retryable, data);
  }
  return data;
}

/** POST and read an NDJSON stream. onEvent receives each parsed event. */
async function apiStream(path, body, onEvent) {
  let res;
  try {
    res = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Study-Session": SESSION_ID },
      body: JSON.stringify(body),
    });
  } catch {
    onEvent({ type: "error", message: "Cannot reach the Program Study Tutor server.", retryable: true });
    return;
  }
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    onEvent({ type: "error", message: typeof data.detail === "string" ? data.detail : `Request failed (${res.status})`, retryable: false });
    return;
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  let sawEnd = false;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let nl;
    while ((nl = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, nl).trim();
      buf = buf.slice(nl + 1);
      if (!line) continue;
      const ev = JSON.parse(line);
      if (ev.type === "done" || ev.type === "error") sawEnd = true;
      onEvent(ev);
    }
  }
  if (!sawEnd) onEvent({ type: "error", message: "The connection closed before the answer finished.", retryable: true });
}

/** Safe element builder: strings become text nodes, never HTML. */
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v === null || v === undefined) continue;
    if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (k === "value") el.value = v;
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, String(v));
  }
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/* ------------------------------------------------------------------ syntax highlighting */

const KEYWORDS = new Set(("abstract and as assert async await boolean break case catch char class const continue def " +
  "default del do double elif else enum except export extends false final finally float for from func function go " +
  "if implements import in instanceof int interface is lambda let long new nil none not null or package pass private " +
  "protected public raise return self static string struct super switch this throw throws true try type var void " +
  "while with yield select insert update delete where join on group by order having into values create table " +
  "primary key foreign references begin commit rollback fn mut impl match pub use mod trait where").split(" "));

const TOKEN_RE = /(\/\/[^\n]*|#[^\n]*|--[^\n]*|\/\*[\s\S]*?\*\/)|("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)|(\b\d+(?:\.\d+)?\b)|([A-Za-z_][A-Za-z0-9_]*)/g;

function highlight(code, lang) {
  const hashComments = !lang || ["python", "py", "bash", "sh", "ruby", "yaml", "r"].includes(lang);
  const dashComments = lang === "sql";
  let out = "", last = 0, m;
  TOKEN_RE.lastIndex = 0;
  while ((m = TOKEN_RE.exec(code))) {
    out += escapeHtml(code.slice(last, m.index));
    const [tok, com, str, num, word] = m;
    let cls = null;
    if (com) {
      if ((tok.startsWith("#") && !hashComments) || (tok.startsWith("--") && !dashComments)) {
        // not a comment in this language: emit the first char and continue scanning after it
        out += escapeHtml(tok[0]); last = m.index + 1; TOKEN_RE.lastIndex = last; continue;
      }
      cls = "tok-com";
    } else if (str) cls = "tok-str";
    else if (num) cls = "tok-num";
    else if (word && KEYWORDS.has(lang === "sql" ? word.toLowerCase() : word)) cls = "tok-kw";
    out += cls ? `<span class="${cls}">${escapeHtml(tok)}</span>` : escapeHtml(tok);
    last = m.index + tok.length;
  }
  return out + escapeHtml(code.slice(last));
}

function codeBlockHtml(code, lang) {
  const safeLang = (lang || "").replace(/[^a-z0-9+#-]/gi, "").slice(0, 20);
  return `<pre class="code"${safeLang ? ` data-lang="${safeLang}"` : ""}><code>${highlight(code, safeLang.toLowerCase())}</code></pre>`;
}

/* ------------------------------------------------------------------ markdown (escape first, then format) */

const CITE_RE = /\[([^\[\]]{1,160}?),\s*pp?\.\s*(\d{1,4})(?:\s*[-–]\s*\d{1,4})?\]/g;

function inlineMd(escaped) {
  const codes = [];
  let s = escaped.replace(/`([^`]+)`/g, (_, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
  s = s.replace(CITE_RE, (all, label, page) =>
    `<button type="button" class="cite" data-label="${label}" data-page="${page}" title="Show page">${label}, p. ${page}</button>`);
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
  s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  s = s.replace(/<strong>Beyond the lecture:?<\/strong>:?/g, '<strong class="beyond-label">Beyond the lecture:</strong>');
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[+i]}</code>`);
}

function renderMarkdown(src) {
  const parts = [];
  const fence = /```([^\n`]*)\n?([\s\S]*?)(```|$)/g;
  let last = 0, m;
  while ((m = fence.exec(src))) {
    if (m.index > last) parts.push({ text: src.slice(last, m.index) });
    parts.push({ code: m[2].replace(/\n$/, ""), lang: m[1].trim() });
    last = fence.lastIndex;
    if (m[0].length === 0) break;
  }
  if (last < src.length) parts.push({ text: src.slice(last) });

  let html = "", inBeyond = false;
  for (const p of parts) {
    if (p.code !== undefined) { html += codeBlockHtml(p.code, p.lang); continue; }
    let list = null, para = [];
    const flushPara = () => { if (para.length) { html += `<p>${para.join("<br>")}</p>`; para = []; } };
    const closeList = () => { if (list) { html += `</${list}>`; list = null; } };
    for (const raw of p.text.split("\n")) {
      const line = raw.replace(/\s+$/, "");
      if (/beyond the lecture/i.test(line) && !inBeyond && /^\s*(\*\*|#+|>)?\s*\**beyond the lecture/i.test(line)) {
        flushPara(); closeList(); html += '<div class="beyond">'; inBeyond = true;
      }
      let mm;
      if (!line.trim()) { flushPara(); closeList(); continue; }
      if ((mm = line.match(/^(#{1,4})\s+(.*)$/))) {
        flushPara(); closeList();
        const lvl = Math.min(5, mm[1].length + 2);
        html += `<h${lvl}>${inlineMd(escapeHtml(mm[2]))}</h${lvl}>`;
      } else if ((mm = line.match(/^\s*[-*•]\s+(.*)$/))) {
        flushPara(); if (list !== "ul") { closeList(); html += "<ul>"; list = "ul"; }
        html += `<li>${inlineMd(escapeHtml(mm[1]))}</li>`;
      } else if ((mm = line.match(/^\s*\d+[.)]\s+(.*)$/))) {
        flushPara(); if (list !== "ol") { closeList(); html += "<ol>"; list = "ol"; }
        html += `<li>${inlineMd(escapeHtml(mm[1]))}</li>`;
      } else if ((mm = line.match(/^>\s?(.*)$/))) {
        flushPara(); closeList();
        html += `<blockquote>${inlineMd(escapeHtml(mm[1]))}</blockquote>`;
      } else {
        closeList(); para.push(inlineMd(escapeHtml(line)));
      }
    }
    flushPara(); closeList();
  }
  if (inBeyond) html += "</div>";
  return html;
}

/** Build a container with rendered markdown. Content is escaped inside renderMarkdown. */
function mdEl(src, cls = "") {
  const div = h("div", { class: `md ${cls}` });
  div.innerHTML = renderMarkdown(src || "");
  return div;
}

/* ------------------------------------------------------------------ misc UI */

function toast(msg, isError = false) {
  const el = h("div", { class: `toast${isError ? " error" : ""}`, role: isError ? "alert" : "status" }, msg);
  document.getElementById("toasts").append(el);
  setTimeout(() => el.remove(), isError ? 7000 : 3500);
}

function showError(e) { toast(e && e.message ? e.message : String(e), true); }

/** Friendly placeholder for empty lists. actions: elements (links/buttons). */
function emptyState(title, text, ...actions) {
  return h("div", { class: "empty" }, h("p", { class: "empty-title" }, title),
    text ? h("p", { class: "muted" }, text) : "", actions.length ? h("div", { class: "row center" }, actions) : "");
}

function loadingEl(text = "Loading…") {
  return h("p", { class: "muted loading", role: "status" }, h("span", { class: "spinner", "aria-hidden": "true" }), " ", text);
}

/** Run fn while btn shows a busy label; restores the button afterwards. */
async function withBusy(btn, busyLabel, fn) {
  const label = btn.textContent;
  btn.disabled = true;
  btn.setAttribute("aria-busy", "true");
  btn.replaceChildren(h("span", { class: "spinner", "aria-hidden": "true" }), ` ${busyLabel}`);
  try { return await fn(); }
  finally { btn.disabled = false; btn.removeAttribute("aria-busy"); btn.textContent = label; }
}

function plural(n, word, pluralWord) { return `${n} ${n === 1 ? word : (pluralWord || word + "s")}`; }

function relDays(iso) {
  if (!iso) return "";
  const days = (new Date(iso) - Date.now()) / 86400000;
  if (days <= 0) return "now";
  if (days < 0.8) return `in ${Math.max(1, Math.round(days * 24))}h`;
  if (days < 45) return `in ${Math.round(days)}d`;
  return `in ${Math.round(days / 30)}mo`;
}

function fmtDate(iso) {
  if (!iso) return "never";
  const d = new Date(iso);
  return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) +
    " " + d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}
function fmtUsd(x) { return `$${(x || 0).toFixed(x >= 1 ? 2 : 4)}`; }
function fmtPct(x) { return x === null || x === undefined ? "—" : `${Math.round(x * 100)}%`; }
function lectureLabel(l) {
  const num = l.number ?? l.lecture_number;
  const title = l.title ?? l.lecture_title;
  return num !== null && num !== undefined ? `Lecture ${num}: ${title}` : title;
}

function select(name, options, value, label) {
  const s = h("select", { name }, options.map(([v, t]) => h("option", { value: v, selected: v === value }, t)));
  return label ? h("label", {}, label, s) : s;
}

const MODES = [["explain", "Explain"], ["socratic", "Socratic"], ["quiz", "Quiz me"], ["summarize", "Summarize"], ["deeper", "Go deeper"]];
const DEPTHS = [["beginner", "Beginner"], ["intermediate", "Intermediate"], ["advanced", "Advanced"]];

/* Citation chips -> page preview. Lectures are looked up by their label. */
let LECTURE_INDEX = [];
async function refreshLectureIndex() {
  try { LECTURE_INDEX = await api("/api/lectures"); } catch { /* non-fatal */ }
}
function findLectureByLabel(label) {
  const norm = (s) => s.toLowerCase().replace(/\s+/g, " ").trim();
  const n = norm(label);
  return LECTURE_INDEX.find((l) => norm(lectureLabel(l)) === n) ||
    LECTURE_INDEX.find((l) => n.includes(norm(l.title)));
}
function openPagePreview(lectureId, page, title) {
  const dlg = document.getElementById("preview");
  const img = document.getElementById("preview-img");
  document.getElementById("preview-title").textContent = title;
  img.alt = title;
  img.onerror = () => { dlg.close(); toast("That page could not be found in the uploaded PDFs.", true); };
  img.src = `/api/lectures/${lectureId}/page-image?page=${encodeURIComponent(page)}`;
  dlg.showModal();
}
document.addEventListener("click", (e) => {
  const btn = e.target.closest("button.cite");
  if (!btn) return;
  const lec = findLectureByLabel(btn.dataset.label);
  if (!lec) { toast("Couldn't match that citation to a lecture.", true); return; }
  openPagePreview(lec.id, btn.dataset.page, `${lectureLabel(lec)}, p. ${btn.dataset.page}`);
});

/* ------------------------------------------------------------------ icons & stat tiles */

const ICONS = {
  due: "M12 7v5l3 2|M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z",
  cards: "M8 3h12v14H8z|M4 7v12a2 2 0 0 0 2 2h12",
  decks: "M12 3 3 8l9 5 9-5-9-5Z|M3 13l9 5 9-5|M3 17.5l9 5 9-5",
  drafts: "M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8L12 3Z|M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15Z",
  streak: "M12 22c4 0 7-3 7-7 0-4.5-4-6.5-4-11-2.5 1.5-4 4-4 6.5C9 9 8 8 8 6c-2 2-3 4.5-3 7 0 5 3 9 7 9Z",
  fresh: "M12 5v14|M5 12h14",
  check: "M20 6 9 17l-5-5",
  target: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z|M12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10Z|M12 13a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z",
  retry: "M3 12a9 9 0 1 0 2.6-6.4|M3 4v5h5",
  time: "M12 7v5l3 2|M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z",
  book: "M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2V5Z|M4 19a2 2 0 0 1 2-2h13",
  chat: "M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12Z",
  upload: "M12 16V4|m7 9 5-5 5 5|M4 20h16",
  play: "M7 4v16l13-8L7 4Z",
};

/** Inline SVG icon (stroke style). Built with DOM APIs, so it is CSP-safe. */
function icon(name, cls = "ico") {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", cls);
  svg.setAttribute("aria-hidden", "true");
  for (const d of (ICONS[name] || "").split("|").filter(Boolean)) {
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", d);
    svg.append(p);
  }
  return svg;
}

/** Stat tile. opts: { icon, tone } where tone is one of indigo | teal | amber | coral | violet | green. */
function stat(value, label, href, opts = {}) {
  const tone = opts.tone || "indigo";
  const inner = [
    opts.icon ? h("span", { class: "stat-icon" }, icon(opts.icon)) : "",
    h("span", { class: "stat-body" }, h("span", { class: "stat-num" }, value), h("span", { class: "stat-label" }, label)),
  ];
  return href ? h("a", { class: `stat tone-${tone}`, href }, inner) : h("div", { class: `stat tone-${tone}` }, inner);
}
