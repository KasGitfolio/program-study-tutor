"use strict";
/* Tutor chat panel, reused for lecture, course and whole-library scopes. */

function chatPanel(scopeType, scopeId) {
  const prefsKey = "aitutor-chat-prefs";
  let prefs = { mode: "explain", depth: "intermediate" };
  try { prefs = { ...prefs, ...JSON.parse(localStorage.getItem(prefsKey) || "{}") }; } catch { /* ignore */ }

  const log = h("div", { class: "chat-log", role: "log", "aria-live": "polite", "aria-label": "Conversation" });
  const modeSel = select("mode", MODES, prefs.mode, "Mode");
  const depthSel = select("depth", DEPTHS, prefs.depth, "Depth");
  const input = h("textarea", { "aria-label": "Your question", placeholder: "Ask about the lecture… (Enter to send, Shift+Enter for a new line)" });
  const sendBtn = h("button", { type: "submit" }, "Send");
  const usageLine = h("div", { class: "muted small" });
  let busy = false;

  const savePrefs = () => {
    try { localStorage.setItem(prefsKey, JSON.stringify({ mode: modeSel.querySelector("select").value, depth: depthSel.querySelector("select").value })); } catch { /* ignore */ }
  };
  modeSel.addEventListener("change", savePrefs);
  depthSel.addEventListener("change", savePrefs);

  const scrollDown = () => { log.scrollTop = log.scrollHeight; };

  function addMessage(role, content, meta) {
    const el = role === "user"
      ? h("div", { class: "msg user" }, content)
      : h("div", { class: "msg assistant" }, mdEl(content));
    if (meta) el.append(h("div", { class: "meta" }, meta));
    log.append(el);
    scrollDown();
    return el;
  }

  async function loadHistory() {
    log.replaceChildren(h("div", { class: "muted small" }, h("span", { class: "spinner" }), " Loading history…"));
    try {
      const q = new URLSearchParams({ scope_type: scopeType });
      if (scopeId) q.set("scope_id", scopeId);
      const msgs = await api(`/api/chat?${q}`);
      log.replaceChildren();
      if (!msgs.length) {
        log.append(h("div", { class: "muted" },
          "No messages yet. Pick a mode and ask anything about the material. Answers cite pages like ",
          h("code", {}, "[Lecture 4: Testing, p. 12]"), " — click a citation to see the slide."));
      }
      for (const m of msgs) addMessage(m.role, m.content, m.role === "assistant" ? `${m.mode || ""} · ${m.depth || ""}` : null);
    } catch (e) { log.replaceChildren(h("div", { class: "msg error" }, e.message)); }
  }

  async function send(text) {
    if (busy || !text.trim()) return;
    busy = true; sendBtn.disabled = true;
    const mode = modeSel.querySelector("select").value;
    const depth = depthSel.querySelector("select").value;
    if (log.firstChild && log.firstChild.classList.contains("muted")) log.replaceChildren();
    const userEl = addMessage("user", text);
    const out = h("div", { class: "msg assistant" }, h("span", { class: "muted small" }, h("span", { class: "spinner" }), " Thinking…"));
    log.append(out); scrollDown();
    let acc = "", pending = false;
    const render = () => { pending = false; out.replaceChildren(mdEl(acc)); scrollDown(); };

    await apiStream("/api/chat/stream", { scope_type: scopeType, scope_id: scopeId, message: text, mode, depth }, (ev) => {
      if (ev.type === "start" && ev.context === "retrieval" && ev.sources && !ev.sources.length) {
        out.append(h("div", { class: "meta" }, "No matching pages found — the answer may rely on outside knowledge."));
      } else if (ev.type === "text") {
        acc += ev.text;
        if (!pending) { pending = true; requestAnimationFrame(render); }
      } else if (ev.type === "done") {
        render();
        const u = ev.usage;
        if (u) {
          out.append(h("div", { class: "meta" },
            `${mode} · ${depth} · ${u.input_tokens + u.cache_read_tokens + u.cache_write_tokens} in (${u.cache_read_tokens} cached) / ${u.output_tokens} out · ${fmtUsd(u.cost_usd)}`));
        }
        refreshUsage();
      } else if (ev.type === "error") {
        out.remove();
        userEl.remove();
        const retry = h("button", { type: "button", class: "secondary", onclick: () => { errEl.remove(); send(text); } }, "Retry");
        const errEl = h("div", { class: "msg error", role: "alert" }, ev.message, " ", retry);
        log.append(errEl);
        input.value = input.value || text;  // never lose the student's question
        scrollDown();
      }
    });
    busy = false; sendBtn.disabled = false;
  }

  async function refreshUsage() {
    try {
      const u = await api("/api/usage");
      usageLine.textContent = `Session: ${u.session.calls} calls · ${u.session.input_tokens + u.session.cache_read_tokens} input tokens (${u.session.cache_read_tokens} cached) · ${u.session.output_tokens} output · ${fmtUsd(u.session.cost_usd)} of ${fmtUsd(u.budgets.session_budget_usd)} session budget`;
    } catch { /* ignore */ }
  }

  const form = h("form", {
    class: "chat-input",
    onsubmit: (e) => { e.preventDefault(); const t = input.value; input.value = ""; send(t); },
  }, input, sendBtn);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
  });

  const clearBtn = h("button", {
    type: "button", class: "ghost small", onclick: async () => {
      if (!confirm("Clear this chat history?")) return;
      const q = new URLSearchParams({ scope_type: scopeType });
      if (scopeId) q.set("scope_id", scopeId);
      try { await api(`/api/chat?${q}`, { method: "DELETE" }); loadHistory(); } catch (e) { showError(e); }
    },
  }, "Clear history");

  loadHistory();
  refreshUsage();
  return h("section", { class: "chat" },
    h("div", { class: "row spread" }, h("div", { class: "row" }, modeSel, depthSel), clearBtn),
    log, form, usageLine);
}
