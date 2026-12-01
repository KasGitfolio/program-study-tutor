"use strict";
/* Welcome / setup screen and Settings page for the Anthropic API key.
   The key is typed into a password field and POSTed once to the local backend. It is never stored in the browser
   (no localStorage/sessionStorage, no URL), and the backend never sends it back — only "connected / not connected". */

let AI_STATUS = null;

async function refreshAiStatus() {
  try { AI_STATUS = await api("/api/ai/status"); } catch { AI_STATUS = null; }
  updateAiBanner();
  return AI_STATUS;
}

function updateAiBanner() {
  const banner = document.getElementById("banner");
  if (AI_STATUS && !AI_STATUS.configured) {
    banner.replaceChildren("The AI tutor isn't connected yet. Library, flashcards and reviews still work. ",
      h("a", { href: "#/settings" }, "Connect your Anthropic API key"));
    banner.hidden = false;
  } else {
    banner.hidden = true;
  }
}

/** Password field + Connect button. onDone(status) is called after a successful connect. */
function keyForm(onDone, { submitLabel = "Connect" } = {}) {
  const input = h("input", { type: "password", id: "api-key", name: "api-key", autocomplete: "off", spellcheck: "false",
    autocapitalize: "off", placeholder: "sk-ant-…", required: true, maxlength: 400, "aria-describedby": "api-key-help" });
  const show = h("input", { type: "checkbox" });
  show.addEventListener("change", () => { input.type = show.checked ? "text" : "password"; });
  const submit = h("button", { type: "submit" }, submitLabel);
  const msg = h("div", { role: "alert", "aria-live": "assertive" });
  const form = h("form", { class: "stack key-form", autocomplete: "off", onsubmit: async (e) => {
    e.preventDefault();
    msg.replaceChildren();
    const key = input.value.trim();
    if (!key) return;
    await withBusy(submit, "Checking key…", async () => {
      try {
        const st = await api("/api/ai/key", { method: "POST", body: { api_key: key } });
        input.value = "";  // never keep the key in the page longer than needed
        AI_STATUS = st;
        updateAiBanner();
        onDone(st);
      } catch (err) {
        msg.replaceChildren(h("div", { class: "notice error" }, err.message || "Couldn't connect."));
        input.focus();
        input.select();
      }
    });
  } },
  h("label", { for: "api-key" }, "Anthropic API key", input),
  h("label", { class: "check small" }, show, " Show key while typing"),
  h("p", { id: "api-key-help", class: "muted small" },
    "Your key is checked with a free request to Anthropic, then stored in Windows Credential Manager on this computer. ",
    "It is never saved in the browser and never shown again."),
  msg, h("div", { class: "row" }, submit));
  return form;
}

/* ------------------------------------------------------------------ welcome / setup screen */

async function viewSetup(root) {
  const st = AI_STATUS || await refreshAiStatus();
  if (st && st.configured) { location.hash = "#/dashboard"; return; }
  root.append(h("section", { class: "setup" },
    h("div", { class: "setup-hero" },
      h("span", { class: "brand-mark big", "aria-hidden": "true" }, icon("book")),
      h("h1", {}, "Welcome to Program Study Tutor"),
      h("p", {}, "Your study companion for software-engineering lectures. To use the AI tutor, flashcard generation and recaps, connect your Anthropic API key.")),
    h("div", { class: "card setup-card" },
      h("h2", {}, "Connect to Claude"),
      h("ol", { class: "setup-steps" },
        h("li", {}, "Open the ", h("a", { href: "https://console.anthropic.com/settings/keys", target: "_blank", rel: "noopener noreferrer" }, "Anthropic Console → API keys"), "."),
        h("li", {}, "Create a key and copy it."),
        h("li", {}, "Paste it below and press Connect.")),
      keyForm(() => { toast("Connected to Claude"); location.hash = "#/dashboard"; }),
      h("div", { class: "setup-skip" },
        h("button", { type: "button", class: "ghost small", onclick: () => {
          try { sessionStorage.setItem("aitutor-setup-skipped", "1"); } catch { /* fine */ }  // a flag, not the key
          location.hash = "#/dashboard";
        } }, "Skip for now"),
        h("span", { class: "muted small" }, "You can connect later in Settings.")))));
}

function setupSkipped() {
  try { return sessionStorage.getItem("aitutor-setup-skipped") === "1"; } catch { return false; }
}

/* ------------------------------------------------------------------ settings page */

async function viewSettings(root) {
  const st = await refreshAiStatus();
  root.append(h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Settings"),
    h("p", { class: "muted" }, "AI connection and app preferences."))));

  const card = h("section", { class: "card", "aria-labelledby": "ai-conn-title" });
  const render = (s) => {
    const connected = s && s.configured;
    const source = !s ? "" : s.source === "environment" ? "Using the ANTHROPIC_API_KEY environment variable"
      : s.source === "credential_store" ? "Saved in Windows Credential Manager" : "";
    card.replaceChildren(
      h("h2", { id: "ai-conn-title" }, icon("chat"), " AI connection"),
      h("div", { class: `conn-status ${connected ? "on" : "off"}`, role: "status" },
        h("span", { class: "conn-dot", "aria-hidden": "true" }),
        h("div", {},
          h("strong", {}, connected ? "Connected" : "Not connected"),
          h("div", { class: "muted small" },
            connected ? [source, s.verified_at ? ` · verified ${fmtDate(s.verified_at)}` : "", ` · model ${s.model}`]
              : (s && s.store_error) ? s.store_error : "Add your Anthropic API key to use the tutor, flashcard generation and recaps."))),
    );
    if (connected && s.source === "environment") {
      card.append(h("p", { class: "muted small" }, "To manage the key here instead, remove ANTHROPIC_API_KEY from your environment and restart the app."));
      return;
    }
    if (connected) {
      const replaceBox = h("div", { hidden: true }, keyForm((ns) => { toast("API key replaced"); render(ns); }, { submitLabel: "Replace key" }));
      card.append(
        h("div", { class: "row" },
          h("button", { type: "button", class: "secondary", onclick: () => { replaceBox.hidden = !replaceBox.hidden; if (!replaceBox.hidden) replaceBox.querySelector("input").focus(); } }, "Replace key"),
          h("button", { type: "button", class: "danger", onclick: async (e) => {
            if (!confirm("Remove the saved API key from this computer? The AI tutor and card generation will stop working until you add a key again.")) return;
            await withBusy(e.currentTarget, "Removing…", async () => {
              try { const ns = await api("/api/ai/key", { method: "DELETE" }); AI_STATUS = ns; updateAiBanner(); toast("API key removed"); render(ns); }
              catch (err) { showError(err); }
            });
          } }, "Remove key")),
        replaceBox);
    } else {
      card.append(keyForm((ns) => { toast("Connected to Claude"); render(ns); }));
    }
  };
  render(st);
  root.append(card);

  root.append(h("section", { class: "card" },
    h("h2", {}, icon("decks"), " Display"),
    h("p", { class: "muted" }, "Theme (light / dark / auto) and text size are in the Display panel at the bottom of the sidebar."),
    h("button", { type: "button", class: "secondary", onclick: () => { const t = document.getElementById("display-toggle"); t.click(); t.focus(); } }, "Open Display settings")));
}
