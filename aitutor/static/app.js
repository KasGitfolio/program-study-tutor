"use strict";
/* Router, theme, activity heartbeat. Loaded last. */

async function render() {
  const root = document.getElementById("view");
  const [path, query = ""] = (location.hash.slice(1) || "/dashboard").split("?");
  const params = new URLSearchParams(query);
  const parts = path.split("/").filter(Boolean);
  const section = parts[0] || "dashboard";

  document.querySelectorAll("[data-nav]").forEach((a) => {
    const navSection = section === "lecture" ? "library" : section === "setup" ? "settings" : section;
    if (a.dataset.nav === navSection) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  root.replaceChildren(loadingEl());
  const view = h("div");
  try {
    if (section === "dashboard") await viewDashboard(view);
    else if (section === "library") await viewLibrary(view, params);
    else if (section === "lecture" && parts[1]) await viewLecture(view, params, +parts[1], parts[2] || "documents");
    else if (section === "flashcards" && parts[1]) await viewDeck(view, params, +parts[1]);
    else if (section === "flashcards") await viewFlashcards(view, params);
    else if (section === "tutor") await viewTutor(view, params);
    else if (section === "review") await viewReview(view, params);
    else if (section === "usage") await viewUsage(view);
    else if (section === "settings") await viewSettings(view);
    else if (section === "setup") await viewSetup(view);
    else view.append(h("h1", {}, "Not found"), h("a", { href: "#/dashboard" }, "Go to dashboard"));
  } catch (e) {
    view.replaceChildren(h("div", { class: "msg error", role: "alert" }, e.message || String(e), " ",
      h("button", { type: "button", class: "secondary", onclick: render }, "Retry")));
  }
  root.replaceChildren(view);
  const heading = view.querySelector("h1");
  document.title = heading ? `${heading.textContent} · Program Study Tutor` : "Program Study Tutor";
}

/* Display panel: theme (light / dark / follow system) and text size. Values are applied by prefs.js. */
(function setupDisplayPanel() {
  const toggle = document.getElementById("display-toggle");
  const panel = document.getElementById("display-panel");
  const range = document.getElementById("text-size");
  const out = document.getElementById("text-size-value");
  const setOpen = (open) => { panel.hidden = !open; toggle.setAttribute("aria-expanded", String(open)); };
  toggle.addEventListener("click", () => setOpen(panel.hidden));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !panel.hidden) { setOpen(false); toggle.focus(); } });
  document.addEventListener("click", (e) => { if (!panel.hidden && !e.target.closest(".sidebar-foot")) setOpen(false); });

  for (const r of panel.querySelectorAll('input[name="theme"]')) {
    r.checked = r.value === Prefs.theme();
    r.addEventListener("change", () => { Prefs.setTheme(r.value); toast(`Theme: ${r.value === "system" ? "matches your system" : r.value}`); });
  }
  Object.assign(range, { min: Prefs.MIN, max: Prefs.MAX, step: Prefs.STEP });
  const show = (s) => { range.value = s; out.textContent = `${Math.round(s * 100)}%`; range.setAttribute("aria-valuetext", out.textContent); };
  const set = (s) => show(Prefs.setScale(s));
  show(Prefs.scale());
  range.addEventListener("input", () => set(parseFloat(range.value)));
  document.getElementById("text-smaller").addEventListener("click", () => set(Prefs.scale() - Prefs.STEP));
  document.getElementById("text-larger").addEventListener("click", () => set(Prefs.scale() + Prefs.STEP));
  document.getElementById("text-reset").addEventListener("click", () => set(1));
})();

document.getElementById("preview-close").addEventListener("click", () => document.getElementById("preview").close());

/* Time studied: count foreground minutes with recent interaction. */
let lastInteraction = Date.now();
["keydown", "pointerdown", "scroll"].forEach((ev) => addEventListener(ev, () => { lastInteraction = Date.now(); }, { passive: true }));
setInterval(() => {
  if (document.visibilityState === "visible" && Date.now() - lastInteraction < 120000) {
    api("/api/activity", { method: "POST", body: { seconds: 60 } }).catch(() => {});
  }
}, 60000);

addEventListener("hashchange", () => { render(); document.getElementById("view").focus({ preventScroll: true }); });

/* Start-up: first launch without a key shows the welcome/setup screen (unless skipped this session). */
(async function start() {
  const [status] = await Promise.all([refreshAiStatus(), refreshLectureIndex()]);
  const onSetupPages = /^#\/(setup|settings)/.test(location.hash);
  if (status && !status.configured && !setupSkipped() && !onSetupPages && location.hash !== "#/setup") {
    location.replace("#/setup");  // fires hashchange, which renders
    return;
  }
  render();
})();
