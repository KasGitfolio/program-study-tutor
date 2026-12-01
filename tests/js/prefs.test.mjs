// Unit tests for aitutor/static/prefs.js (theme + text size). Run: node --test tests/js
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const SRC = readFileSync(new URL("../../aitutor/static/prefs.js", import.meta.url), "utf8");

/** Load prefs.js in a fresh sandbox with a fake browser. */
function load({ stored = {}, storageThrows = false, systemDark = false } = {}) {
  const store = { ...stored };
  const props = {};
  const documentElement = { dataset: {}, style: { setProperty: (k, v) => { props[k] = v; } } };
  const localStorage = {
    getItem: (k) => { if (storageThrows) throw new Error("blocked"); return k in store ? store[k] : null; },
    setItem: (k, v) => { if (storageThrows) throw new Error("blocked"); store[k] = String(v); },
  };
  const window = {};
  vm.runInNewContext(SRC, { window, document: { documentElement }, localStorage, matchMedia: () => ({ matches: systemDark }) });
  return { Prefs: window.Prefs, store, props, root: documentElement };
}

test("defaults: follow system theme, 100% text", () => {
  const { Prefs, props, root } = load();
  assert.equal(Prefs.theme(), "system");
  assert.equal(Prefs.scale(), 1);
  assert.equal(root.dataset.theme, undefined);
  assert.equal(props["--text-scale"], "1");
});

test("saved preferences are applied before first paint", () => {
  const { props, root } = load({ stored: { "aitutor-theme": "dark", "aitutor-text-scale": "1.25" } });
  assert.equal(root.dataset.theme, "dark");
  assert.equal(props["--text-scale"], "1.25");
});

test("setTheme persists and applies; 'system' removes the override", () => {
  const { Prefs, store, root } = load();
  Prefs.setTheme("dark");
  assert.equal(root.dataset.theme, "dark");
  assert.equal(store["aitutor-theme"], "dark");
  assert.equal(Prefs.isDark(), true);
  Prefs.setTheme("light");
  assert.equal(root.dataset.theme, "light");
  assert.equal(Prefs.isDark(), false);
  Prefs.setTheme("system");
  assert.equal(root.dataset.theme, undefined);
  assert.equal(store["aitutor-theme"], "system");
});

test("isDark follows the operating system when no override is set", () => {
  assert.equal(load({ systemDark: true }).Prefs.isDark(), true);
  assert.equal(load({ systemDark: false }).Prefs.isDark(), false);
});

test("text size is clamped to 85%–150% and snapped to 5% steps", () => {
  const { Prefs, props, store } = load();
  assert.equal(Prefs.setScale(2), 1.5);
  assert.equal(props["--text-scale"], "1.5");
  assert.equal(Prefs.setScale(0.3), 0.85);
  assert.ok(Math.abs(Prefs.setScale(1.12) - 1.1) < 1e-9);
  assert.equal(store["aitutor-text-scale"], String(Prefs.scale()));
});

test("bad stored values fall back safely", () => {
  const { Prefs, props, root } = load({ stored: { "aitutor-theme": "neon", "aitutor-text-scale": "huge" } });
  assert.equal(root.dataset.theme, undefined);
  assert.equal(Prefs.scale(), 1);
  assert.equal(props["--text-scale"], "1");
});

test("blocked storage (private mode) still works for the session", () => {
  const { Prefs, root, props } = load({ storageThrows: true });
  assert.equal(Prefs.theme(), "system");
  Prefs.setTheme("dark");
  assert.equal(root.dataset.theme, "dark");
  assert.equal(Prefs.setScale(1.3), 1.3);
  assert.equal(props["--text-scale"], "1.3");
});
