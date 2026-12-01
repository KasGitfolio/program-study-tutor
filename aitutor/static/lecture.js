"use strict";
/* Lecture page with tabs: Documents, Tutor, Flashcards, Refresh, Learn further. */

const LECTURE_TABS = [["documents", "PDFs"], ["tutor", "Tutor"], ["cards", "Flashcards"], ["refresh", "Refresh"], ["further", "Learn further"]];

async function viewLecture(root, params, lectureId, tab = "documents") {
  const lec = await api(`/api/lectures/${lectureId}`);
  const title = h("h1", {}, lectureLabel(lec));
  root.append(
    h("div", { class: "row spread" },
      h("div", {}, h("div", { class: "muted small" }, h("a", { href: "#/library" }, "Library"), ` / ${lec.course_name}`), title),
      h("div", { class: "row" },
        h("a", { class: "btn", href: `#/review?lecture_id=${lec.id}` }, "Review due cards"),
        h("a", { class: "btn secondary", href: `#/review?lecture_id=${lec.id}&study_now=1` }, "Practise"))),
    lectureMetaEditor(lec));

  const tablist = h("div", { class: "tabs", role: "tablist" }, LECTURE_TABS.map(([key, label]) =>
    h("button", { type: "button", role: "tab", "aria-selected": key === tab ? "true" : "false",
      onclick: () => { location.hash = `#/lecture/${lec.id}/${key}`; } }, label)));
  tablist.addEventListener("keydown", (e) => {
    const i = LECTURE_TABS.findIndex(([k]) => k === tab);
    if (e.key === "ArrowRight") location.hash = `#/lecture/${lec.id}/${LECTURE_TABS[(i + 1) % LECTURE_TABS.length][0]}`;
    if (e.key === "ArrowLeft") location.hash = `#/lecture/${lec.id}/${LECTURE_TABS[(i + LECTURE_TABS.length - 1) % LECTURE_TABS.length][0]}`;
  });
  const panel = h("div", { role: "tabpanel" });
  root.append(tablist, panel);

  if (tab === "documents") await documentsTab(panel, lec);
  else if (tab === "tutor") panel.append(chatPanel("lecture", lec.id));
  else if (tab === "cards") await deckPanel(panel, lec, params, (v) => `#/lecture/${lec.id}/cards${v ? `?view=${v}` : ""}`);
  else if (tab === "refresh" || tab === "further") await recapTab(panel, lec, tab === "refresh" ? "recap" : "further");
}

function lectureMetaEditor(lec) {
  const tags = h("input", { value: lec.tags.join(", "), "aria-label": "Tags", placeholder: "tags, comma-separated" });
  const titleIn = h("input", { value: lec.title, "aria-label": "Title", maxlength: 300 });
  const num = h("input", { type: "number", value: lec.number ?? "", "aria-label": "Lecture number", min: 0, max: 999 });
  const details = h("details", {}, h("summary", { class: "muted small" }, "Edit title / tags"),
    h("form", { class: "inline", onsubmit: async (e) => {
      e.preventDefault();
      try {
        await api(`/api/lectures/${lec.id}`, { method: "PATCH", body: { title: titleIn.value, number: num.value === "" ? null : +num.value, tags: tags.value.split(",") } });
        await refreshLectureIndex(); render();
      } catch (err) { showError(err); }
    } }, h("label", {}, "No.", num), h("label", {}, "Title", titleIn), h("label", {}, "Tags", tags),
    h("button", { type: "submit" }, "Save"),
    h("button", { type: "button", class: "danger", onclick: async () => {
      if (!confirm("Delete this lecture with its PDFs, chat history and flashcards?")) return;
      try { await api(`/api/lectures/${lec.id}`, { method: "DELETE" }); await refreshLectureIndex(); location.hash = "#/library"; } catch (err) { showError(err); }
    } }, "Delete lecture")));
  return h("div", { class: "row" }, lec.tags.map((t) => h("a", { class: "tag", href: `#/library?tag=${encodeURIComponent(t)}` }, t)), details);
}

/* ------------------------------------------------------------------ documents */

const STATUS_TEXT = { queued: "queued", processing: "processing…", ready: "ready", needs_ocr: "needs OCR", failed: "failed" };

async function documentsTab(panel, lec) {
  const health = await api("/api/health").catch(() => ({ max_upload_mb: 50, max_pages: 600 }));
  const fileInput = h("input", { type: "file", accept: "application/pdf,.pdf", multiple: true, id: "pdf-input" });
  const status = h("div", { class: "small", role: "status" });
  const drop = h("div", { class: "dropzone" },
    h("p", {}, "Drop lecture PDFs here or "), h("label", { class: "btn secondary", for: "pdf-input" }, "choose files"),
    h("p", { class: "muted small" }, `PDF only · up to ${health.max_upload_mb} MB and ${health.max_pages} pages each${health.ocr ? " · OCR available" : " · OCR not installed (scanned pages will be flagged)"}`),
    status);
  fileInput.hidden = true;
  drop.append(fileInput);

  async function upload(files) {
    if (!files.length) return;
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    status.replaceChildren(h("span", { class: "spinner" }), ` Uploading ${files.length} file(s)…`);
    try {
      const r = await api(`/api/lectures/${lec.id}/documents`, { method: "POST", form });
      status.replaceChildren(
        r.accepted.length ? h("div", {}, `Uploaded: ${r.accepted.map((a) => a.name).join(", ")}. Processing…`) : "",
        ...r.rejected.map((x) => h("div", { class: "msg error" }, x.error)));
      loadDocs();
    } catch (e) { status.replaceChildren(h("div", { class: "msg error" }, e.message)); }
  }
  fileInput.addEventListener("change", () => { upload([...fileInput.files]); fileInput.value = ""; });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); upload([...e.dataTransfer.files]); });

  const list = h("div", { class: "list" });
  const pagesView = h("div");
  panel.append(drop, h("h2", {}, "Files"), list, pagesView);

  let timer = null;
  async function loadDocs() {
    clearTimeout(timer);
    if (!list.isConnected && timer) return;
    let docs;
    try { docs = (await api(`/api/lectures/${lec.id}`)).documents; } catch (e) { showError(e); return; }
    list.replaceChildren(...(docs.length ? docs.map(docRow) : [h("p", { class: "muted" }, "No PDFs yet.")]));
    if (docs.some((d) => d.status === "queued" || d.status === "processing" || d.autogen_status === "pending" || d.autogen_status === "running")) {
      timer = setTimeout(loadDocs, 2000);
    }
  }

  function docRow(d) {
    return h("div", { class: "card" },
      h("div", { class: "row spread" },
        h("div", {}, h("strong", {}, d.original_name), " ",
          h("span", { class: `badge ${d.status}` }, d.status === "processing" ? [h("span", { class: "spinner" }), " "] : "", STATUS_TEXT[d.status] || d.status),
          h("div", { class: "muted small" },
            `${(d.size_bytes / 1048576).toFixed(1)} MB · ${d.page_count ?? "?"} pages · ${d.figure_count} figures` +
            (d.ocr_used ? " · OCR used" : "") + ` · uploaded ${fmtDate(d.created_at)}`)),
        h("div", { class: "row" },
          ["ready", "needs_ocr"].includes(d.status) ? h("button", { type: "button", class: "secondary", onclick: () => showPages(d) }, "View pages") : "",
          h("button", { type: "button", class: "secondary", onclick: async () => {
            try { await api(`/api/documents/${d.id}/reprocess`, { method: "POST" }); loadDocs(); } catch (e) { showError(e); }
          } }, "Re-process"),
          h("button", { type: "button", class: "danger", onclick: async () => {
            if (!confirm(`Delete "${d.original_name}"? This also deletes its extracted text, search index, figures and the flashcards generated from it.`)) return;
            try { await api(`/api/documents/${d.id}`, { method: "DELETE" }); pagesView.replaceChildren(); loadDocs(); } catch (e) { showError(e); }
          } }, "Delete"))),
      d.error ? h("div", { class: d.status === "failed" ? "msg error" : "muted small", role: d.status === "failed" ? "alert" : null }, d.error) : "",
      autogenLine(d));
  }

  /** Status of the one-time automatic card suggestions for this PDF (only when it was uploaded with them on). */
  function autogenLine(d) {
    const s = d.autogen_status;
    if (!s) return "";
    if (s === "pending" || s === "running") {
      return h("div", { class: "muted small", role: "status" }, h("span", { class: "spinner", "aria-hidden": "true" }),
        d.status === "ready" || d.status === "needs_ocr" ? " Suggesting flashcards…" : " Flashcards will be suggested after processing.");
    }
    if (s === "done") {
      return h("div", { class: "small" }, "✓ Flashcards suggested. ",
        h("a", { href: `#/lecture/${lec.id}/cards?view=drafts` }, "Check the drafts"));
    }
    if (s === "skipped") return h("div", { class: "muted small" }, "No flashcards suggested: ", d.autogen_error || "no text found.");
    return h("div", { class: "notice error small", role: "alert" }, `Flashcard suggestions failed: ${d.autogen_error || "unknown error"} `,
      h("button", { type: "button", class: "secondary", onclick: async () => {
        try { await api(`/api/documents/${d.id}/generate-cards`, { method: "POST" }); loadDocs(); } catch (e) { showError(e); }
      } }, "Try again"));
  }

  async function showPages(d) {
    pagesView.replaceChildren(h("p", {}, h("span", { class: "spinner" }), " Loading pages…"));
    try {
      const r = await api(`/api/documents/${d.id}/pages`);
      pagesView.replaceChildren(h("h2", {}, `Pages — ${d.original_name}`),
        ...r.pages.map((p) => {
          const figs = r.figures.filter((f) => f.page_number === p.page_number);
          return h("section", { class: "card" },
            h("div", { class: "row spread" }, h("strong", {}, `Page ${p.page_number}`),
              h("span", { class: "row" },
                p.has_code ? h("span", { class: "badge" }, "code") : "",
                p.is_scanned ? h("span", { class: "badge needs_ocr" }, "scanned") : "",
                h("button", { type: "button", class: "secondary small", onclick: () => openPagePreview(lec.id, p.page_number, `${lectureLabel(lec)}, p. ${p.page_number}`) }, "View slide"))),
            p.text ? mdEl(p.text, "page-text") : h("p", { class: "muted" }, p.is_scanned ? "No text layer (scanned page)." : "No text on this page."),
            figs.length ? h("div", { class: "figures" }, figs.map((f) => h("img", { src: `/api/figures/${f.id}`, alt: `Figure on page ${p.page_number}`, loading: "lazy" }))) : "");
        }));
      pagesView.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (e) { pagesView.replaceChildren(h("div", { class: "msg error" }, e.message)); }
  }

  loadDocs();
}

/* ------------------------------------------------------------------ refresh / learn further */

async function recapTab(panel, lec, kind) {
  const data = await api(`/api/lectures/${lec.id}/recaps`);
  const current = data[kind];
  const depth = select("depth", DEPTHS, current ? current.depth : "intermediate", "Depth");
  const body = h("div", { class: "card" });
  const genBtn = h("button", { type: "button" }, current ? "Regenerate" : "Generate");
  const meta = h("div", { class: "muted small" });

  const intro = kind === "recap"
    ? h("p", { class: "muted" }, "A one-page refresher: key ideas, terms, formulas and code patterns, with page citations.")
    : h("div", { class: "beyond" }, h("strong", { class: "beyond-label" }, "Outside your lecture material. "),
      "Related concepts, next topics and optional reading, suggested by the tutor beyond what the slides cover.");

  function showContent(rec) {
    body.replaceChildren(rec ? mdEl(rec.content) : h("p", { class: "muted" }, "Not generated yet."));
    meta.replaceChildren(rec ? `Generated ${fmtDate(rec.created_at)} (${rec.depth})` : "",
      kind === "recap" ? ` · Last reviewed: ${fmtDate(data.recap_reviewed_at)}` : "");
  }

  genBtn.addEventListener("click", async () => {
    genBtn.disabled = true;
    let acc = "";
    body.replaceChildren(h("span", { class: "spinner" }), " Writing…");
    await apiStream(`/api/lectures/${lec.id}/recaps/stream`, { kind, depth: depth.querySelector("select").value }, (ev) => {
      if (ev.type === "text") { acc += ev.text; body.replaceChildren(mdEl(acc)); }
      else if (ev.type === "done") {
        if (ev.usage) toast(`Done · ${fmtUsd(ev.usage.cost_usd)}`);
        api(`/api/lectures/${lec.id}/recaps`).then((d) => { Object.assign(data, d); showContent(d[kind]); });
      } else if (ev.type === "error") {
        body.replaceChildren(h("div", { class: "msg error", role: "alert" }, ev.message, " ",
          h("button", { type: "button", class: "secondary", onclick: () => genBtn.click() }, "Retry")));
      }
    });
    genBtn.disabled = false; genBtn.textContent = "Regenerate";
  });

  const actions = h("div", { class: "row" }, depth, genBtn);
  if (kind === "recap") {
    actions.append(h("button", { type: "button", class: "secondary", onclick: async () => {
      try { const r = await api(`/api/lectures/${lec.id}/recaps/reviewed`, { method: "POST" }); data.recap_reviewed_at = r.recap_reviewed_at; showContent(data.recap); toast("Marked as reviewed"); }
      catch (e) { showError(e); }
    } }, "Mark reviewed"));
  }
  showContent(current);
  panel.append(intro, h("div", { class: "row spread" }, actions, meta), body);
}
