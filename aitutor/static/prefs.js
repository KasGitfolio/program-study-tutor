"use strict";
/* Display preferences (theme + text size). Loaded in <head> WITHOUT defer so they apply before the first paint.
   Stored per browser in localStorage; every access is guarded so private windows still work. */
(function () {
  const THEME_KEY = "aitutor-theme";       // "light" | "dark" | "system"
  const SCALE_KEY = "aitutor-text-scale";  // number, 0.85 – 1.5
  const MIN = 0.85, MAX = 1.5, STEP = 0.05;
  const root = document.documentElement;

  const read = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
  const write = (k, v) => { try { localStorage.setItem(k, v); } catch { /* not persisted */ } };
  const clamp = (x) => Math.min(MAX, Math.max(MIN, Math.round(x / STEP) * STEP));

  function applyTheme(theme) {
    if (theme === "light" || theme === "dark") root.dataset.theme = theme;
    else delete root.dataset.theme;  // follow the operating system
  }
  function applyScale(scale) {
    root.style.setProperty("--text-scale", String(scale));
  }

  const initialTheme = read(THEME_KEY) || "system";
  const initialScale = clamp(parseFloat(read(SCALE_KEY)) || 1);
  applyTheme(initialTheme);
  applyScale(initialScale);

  window.Prefs = {
    MIN, MAX, STEP,
    theme: () => read(THEME_KEY) || "system",
    scale: () => clamp(parseFloat(read(SCALE_KEY)) || 1),
    isDark: () => root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches,
    setTheme(theme) { write(THEME_KEY, theme); applyTheme(theme); },
    setScale(scale) { const s = clamp(scale); write(SCALE_KEY, String(s)); applyScale(s); return s; },
  };
})();
