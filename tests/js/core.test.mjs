// Unit tests for pure helpers in aitutor/static/core.js (Markdown escaping, highlighting, wording).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const SRC = readFileSync(new URL("../../aitutor/static/core.js", import.meta.url), "utf8");
const ctx = {
  document: { addEventListener() {} },
  sessionStorage: { getItem: () => null, setItem() {} },
  crypto: { randomUUID: () => "test-session" },
  Date,
};
vm.createContext(ctx);
// Top-level function declarations become properties of the sandbox global.
vm.runInContext(SRC, ctx);
const { renderMarkdown, highlight, plural, relDays, escapeHtml } = ctx;

test("raw HTML from PDFs or the model is escaped, never rendered", () => {
  const html = renderMarkdown('<script>alert(1)</script> <img src=x onerror="alert(2)">');
  assert.ok(!html.includes("<script"));
  assert.ok(!html.includes("<img"));
  assert.ok(html.includes("&lt;script&gt;"));
});

test("only http(s) links become anchors", () => {
  const html = renderMarkdown("[bad](javascript:alert(1)) [ok](https://example.com)");
  assert.ok(!html.includes('href="javascript'));
  assert.ok(html.includes('<a href="https://example.com" target="_blank" rel="noopener noreferrer">ok</a>'));
});

test("citations become clickable chips with lecture and page", () => {
  const html = renderMarkdown("Unit tests are isolated [Lecture 4: Testing, p. 12].");
  assert.match(html, /<button type="button" class="cite" data-label="Lecture 4: Testing" data-page="12"/);
});

test("'Beyond the lecture' content is wrapped so it is visually distinct", () => {
  const html = renderMarkdown("From the slides.\n\n**Beyond the lecture:** extra context");
  assert.match(html, /<div class="beyond">.*beyond-label/s);
});

test("code fences are highlighted and their content escaped", () => {
  const html = renderMarkdown('```python\ndef f():\n    return "<b>"\n```');
  assert.ok(html.includes('<pre class="code" data-lang="python">'));
  assert.ok(html.includes('<span class="tok-kw">def</span>'));
  assert.ok(html.includes("&quot;&lt;b&gt;&quot;"));
});

test("highlight() escapes every token", () => {
  assert.ok(!highlight('x = "<i>" // <b>', "js").includes("<i>"));
  assert.equal(escapeHtml(`<a href="x">'&'</a>`), "&lt;a href=&quot;x&quot;&gt;&#39;&amp;&#39;&lt;/a&gt;");
});

test("plural() wording", () => {
  assert.equal(plural(1, "card"), "1 card");
  assert.equal(plural(3, "card"), "3 cards");
  assert.equal(plural(2, "library", "libraries"), "2 libraries");
});

test("relDays() describes the next review", () => {
  const inDays = (d) => new Date(Date.now() + d * 86400000).toISOString();
  assert.equal(relDays(inDays(-1)), "now");
  assert.equal(relDays(inDays(0.25)), "in 6h");
  assert.equal(relDays(inDays(1)), "in 1d");
  assert.equal(relDays(inDays(90)), "in 3mo");
});
