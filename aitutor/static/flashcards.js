"use strict";
/* Flashcards section: deck list (#/flashcards), deck page (#/flashcards/<lectureId>), card editor,
   AI generation form and the review-before-saving drafts screen. Also embedded in the lecture page. */

const DIFFICULTY_OPTS = [["basic", "Basic"], ["intermediate", "Intermediate"], ["advanced", "Advanced"]];
const TYPE_LABEL = { concept: "Concept", definition: "Definition", process: "Process", example: "Example",
  fact: "Fact", comparison: "Comparison", code: "Code" };

function cardStateLabel(c) {
  if (c.status === "draft") return h("span", { class: "badge" }, "Draft");
  if (!c.last_reviewed_at) return h("span", { class: "badge new" }, "New");
  if (new Date(c.due_at) <= new Date()) return h("span", { class: "badge due" }, "Due");
  return h("span", { class: "badge" }, `Next ${relDays(c.due_at)}`);
}

function sourceChip(c) {
  if (!c.source_page) return "";
  const label = lectureLabel({ number: c.lecture_number, title: c.lecture_title });
  return h("button", { type: "button", class: "cite", "data-label": label, "data-page": c.source_page,
    title: `Open ${label}, page ${c.source_page}` }, `p. ${c.source_page}`);
}

/* ------------------------------------------------------------------ deck list */

async function viewFlashcards(root, params) {
  const [data, courses, cfg] = await Promise.all([
    api(`/api/decks${params.get("q") ? `?q=${encodeURIComponent(params.get("q"))}` : ""}`),
    api("/api/courses"), api("/api/settings/flashcards")]);
  const s = data.summary;

  root.append(h("div", { class: "page-head" },
    h("div", {}, h("h1", {}, "Flashcards"), h("p", { class: "muted" }, "One deck per lecture. Open a deck to browse, add or generate cards.")),
    s.due ? h("a", { class: "btn", href: "#/review" }, `Review ${plural(s.due, "due card")}`) : ""));

  root.append(h("div", { class: "stats" },
    stat(s.due, "due now", s.due ? "#/review" : null, { icon: "due", tone: "amber" }),
    stat(s.total, "cards", null, { icon: "cards", tone: "indigo" }),
    stat(s.new, "not yet reviewed", s.new ? "#/flashcards?show=new" : null, { icon: "fresh", tone: "teal" }),
    stat(s.decks, "decks with cards", null, { icon: "decks", tone: "violet" }),
    s.drafts ? stat(s.drafts, "drafts to check", "#/flashcards?show=drafts", { icon: "drafts", tone: "coral" }) : ""));

  if (s.drafts) {
    const firstDraftDeck = data.decks.find((d) => d.drafts);
    root.append(h("div", { class: "notice" },
      h("span", {}, `${plural(s.drafts, "generated card")} ${s.drafts === 1 ? "is" : "are"} waiting for your check before ${s.drafts === 1 ? "it joins" : "they join"} your decks.`),
      h("a", { class: "btn secondary", href: `#/flashcards/${firstDraftDeck.lecture_id}?view=drafts` }, "Check drafts")));
  }

  // search + filters (client-side filtering on top of the server search)
  const q = h("input", { type: "search", placeholder: "Search decks, courses, tags or card text…", value: params.get("q") || "", "aria-label": "Search decks" });
  const courseSel = select("course", [["", "All courses"], ...courses.map((c) => [String(c.id), c.name])], params.get("course") || "");
  const showSel = select("show", [["", "All decks"], ["due", "With due cards"], ["new", "With unreviewed cards"],
    ["drafts", "With drafts to check"], ["empty", "Without cards"]], params.get("show") || "");
  const form = h("form", { class: "toolbar", role: "search", onsubmit: (e) => {
    e.preventDefault();
    const p = new URLSearchParams();
    if (q.value.trim()) p.set("q", q.value.trim());
    if (courseSel.value) p.set("course", courseSel.value);
    if (showSel.value) p.set("show", showSel.value);
    location.hash = `#/flashcards${p.toString() ? "?" + p : ""}`;
  } }, q, courseSel, showSel, h("button", { type: "submit", class: "secondary" }, "Search"));
  courseSel.addEventListener("change", () => form.requestSubmit());
  showSel.addEventListener("change", () => form.requestSubmit());
  root.append(form);

  let decks = data.decks;
  if (params.get("course")) decks = decks.filter((d) => String(d.course_id) === params.get("course"));
  const show = params.get("show");
  if (show === "due") decks = decks.filter((d) => d.due);
  if (show === "new") decks = decks.filter((d) => d.new);
  if (show === "drafts") decks = decks.filter((d) => d.drafts);
  if (show === "empty") decks = decks.filter((d) => !d.total && !d.drafts);

  if (!data.decks.length && !params.get("q")) {
    root.append(emptyState("No lectures yet",
      "Decks are created per lecture. Add a course and a lecture in the Library, upload its PDF, then generate cards.",
      h("a", { class: "btn", href: "#/library" }, "Go to Library")));
  } else if (!decks.length) {
    root.append(emptyState("No decks match", "Try a different search or filter.",
      h("a", { class: "btn secondary", href: "#/flashcards" }, "Clear filters")));
  } else {
    let lastCourse = null, grid = null;
    const list = h("div", { class: "deck-list" });
    for (const d of decks) {
      if (d.course_name !== lastCourse) {
        grid = h("div", { class: "deck-grid" });
        list.append(h("section", { class: "deck-group" }, h("h2", { class: "group-title" }, icon("book"), d.course_name), grid));
        lastCourse = d.course_name;
      }
      grid.append(deckRow(d));
    }
    root.append(list);
  }

  root.append(autoGenSettings(cfg));
}

function deckRow(d) {
  const counts = h("div", { class: "deck-counts" },
    h("span", {}, h("strong", {}, d.total), d.total === 1 ? " card" : " cards"),
    h("span", { class: d.due ? "c-due" : "" }, h("strong", {}, d.due), " due"),
    h("span", {}, h("strong", {}, d.new), " new"),
    d.drafts ? h("span", { class: "c-draft" }, h("strong", {}, d.drafts), " drafts") : "");
  let action;
  if (d.due) action = h("a", { class: "btn", href: `#/review?lecture_id=${d.lecture_id}` }, "Study due");
  else if (d.drafts) action = h("a", { class: "btn secondary", href: `#/flashcards/${d.lecture_id}?view=drafts` }, "Check drafts");
  else if (!d.total) action = h("a", { class: "btn secondary", href: `#/flashcards/${d.lecture_id}?view=generate` }, d.ready_docs ? "Create cards" : "Add cards");
  else action = h("a", { class: "btn secondary", href: `#/review?lecture_id=${d.lecture_id}&study_now=1` }, "Practise");
  const learned = d.total ? Math.round(((d.total - d.new) / d.total) * 100) : 0;
  const bar = h("div", { class: "deck-progress", role: "img", "aria-label": `${learned}% of cards studied at least once` }, h("span"));
  bar.firstChild.style.width = `${learned}%`;
  return h("article", { class: `deck${d.due ? " has-due" : ""}` },
    h("div", { class: "deck-main" },
      h("a", { class: "deck-title", href: `#/flashcards/${d.lecture_id}` }, lectureLabel(d)),
      h("div", { class: "muted small" }, d.course_name,
        d.last_reviewed_at ? ` · last studied ${fmtDate(d.last_reviewed_at)}` : (d.total ? " · not studied yet" : ""),
        d.tags.length ? " · " : "", d.tags.join(", ")),
      counts, d.total ? bar : ""),
    h("div", { class: "deck-actions" }, h("a", { class: "btn ghost", href: `#/flashcards/${d.lecture_id}` }, "Open"), action));
}

function autoGenSettings(cfg) {
  const on = h("input", { type: "checkbox", checked: cfg.auto_generate });
  const count = h("input", { type: "number", min: 1, max: 40, value: cfg.auto_count, class: "num-input" });
  const diff = select("auto_difficulty", DIFFICULTY_OPTS, cfg.auto_difficulty);
  const save = h("button", { type: "submit", class: "secondary" }, "Save settings");
  return h("details", { class: "card settings", open: false },
    h("summary", {}, h("strong", {}, "Automatic card suggestions"), " ",
      h("span", { class: `badge ${cfg.auto_generate ? "ready" : ""}` }, cfg.auto_generate ? "On" : "Off")),
    h("p", { class: "muted small" }, "When on, each newly uploaded PDF gets a set of suggested cards once it has been processed. " +
      "They arrive as drafts for you to check. Re-processing a PDF never creates them again. Each run uses the API (see Usage)."),
    h("form", { class: "inline", onsubmit: async (e) => {
      e.preventDefault();
      await withBusy(save, "Saving…", async () => {
        try {
          const r = await api("/api/settings/flashcards", { method: "PUT", body: { auto_generate: on.checked, auto_count: +count.value, auto_difficulty: diff.value } });
          toast(`Automatic suggestions ${r.auto_generate ? "on" : "off"}`);
        } catch (err) { showError(err); }
      });
    } }, h("label", { class: "check" }, on, " Suggest cards for new PDFs"), h("label", {}, "Cards per PDF", count),
    h("label", {}, "Difficulty", diff), save));
}

/* ------------------------------------------------------------------ deck page */

async function viewDeck(root, params, lectureId) {
  const lec = await api(`/api/lectures/${lectureId}`);
  root.append(h("nav", { class: "crumbs", "aria-label": "Breadcrumb" }, h("a", { href: "#/flashcards" }, "Flashcards"), " / ", lec.course_name),
    h("div", { class: "page-head" }, h("h1", {}, lectureLabel(lec)),
      h("a", { class: "btn ghost", href: `#/lecture/${lec.id}` }, "Open lecture")));
  await deckPanel(root, lec, params, (view) => `#/flashcards/${lec.id}${view ? `?view=${view}` : ""}`);
}

/** Deck contents. hrefFor(view) builds the URL for a sub-view so the panel works on both pages. */
async function deckPanel(root, lec, params, hrefFor) {
  const view = params.get("view") || "cards";
  const [cards, drafts] = await Promise.all([api(`/api/cards?lecture_id=${lec.id}&status=active`), api(`/api/drafts?lecture_id=${lec.id}`)]);
  const due = cards.filter((c) => new Date(c.due_at) <= new Date()).length;
  const fresh = cards.filter((c) => !c.last_reviewed_at).length;
  const ready = lec.documents.some((d) => ["ready", "needs_ocr"].includes(d.status));

  root.append(h("div", { class: "deck-bar" },
    h("div", { class: "deck-counts" }, h("span", {}, h("strong", {}, cards.length), cards.length === 1 ? " card" : " cards"),
      h("span", { class: due ? "c-due" : "" }, h("strong", {}, due), " due"), h("span", {}, h("strong", {}, fresh), " new")),
    h("div", { class: "row" },
      due ? h("a", { class: "btn", href: `#/review?lecture_id=${lec.id}` }, `Study ${plural(due, "due card")}`) : "",
      cards.length ? h("a", { class: due ? "btn secondary" : "btn", href: `#/review?lecture_id=${lec.id}&study_now=1` }, "Practise all") : "")));

  const tabs = [["cards", `Cards (${cards.length})`], ["drafts", `Check drafts (${drafts.length})`], ["generate", "Generate with AI"], ["add", "Add a card"]];
  root.append(h("div", { class: "tabs", role: "tablist" }, tabs.map(([key, label]) =>
    h("a", { role: "tab", href: hrefFor(key === "cards" ? "" : key), "aria-selected": key === view ? "true" : "false", class: key === "drafts" && drafts.length ? "has-badge" : "" }, label))));
  const panel = h("div", { role: "tabpanel" });
  root.append(panel);

  if (view === "drafts") draftsReview(panel, lec, drafts, hrefFor);
  else if (view === "generate") generateForm(panel, lec, ready, hrefFor);
  else if (view === "add") panel.append(addCardForm(lec, () => { location.hash = hrefFor(""); }));
  else cardBrowser(panel, lec, cards, ready, hrefFor);
}

function cardBrowser(panel, lec, cards, ready, hrefFor) {
  if (!cards.length) {
    panel.append(emptyState("This deck has no cards yet",
      ready ? "Let the AI suggest cards from the lecture PDF, or write your own." : "Upload the lecture PDF first, or write cards yourself.",
      ready ? h("a", { class: "btn", href: hrefFor("generate") }, "Generate with AI")
        : h("a", { class: "btn", href: `#/lecture/${lec.id}` }, "Upload PDF"),
      h("a", { class: "btn secondary", href: hrefFor("add") }, "Add a card")));
    return;
  }
  const q = h("input", { type: "search", placeholder: "Search cards…", "aria-label": "Search cards" });
  const filter = select("filter", [["", "All cards"], ["new", "Not yet reviewed"], ["due", "Due now"], ["learning", "Scheduled later"]], "");
  const list = h("div", { class: "card-list" });
  const count = h("p", { class: "muted small", role: "status" });
  const apply = () => {
    const term = q.value.trim().toLowerCase();
    const f = filter.value;
    const now = new Date();
    const shown = cards.filter((c) => {
      if (term && !`${c.front} ${c.back} ${c.topic || ""}`.toLowerCase().includes(term)) return false;
      if (f === "new") return !c.last_reviewed_at;
      if (f === "due") return new Date(c.due_at) <= now;
      if (f === "learning") return c.last_reviewed_at && new Date(c.due_at) > now;
      return true;
    });
    count.textContent = shown.length === cards.length ? plural(cards.length, "card") : `${shown.length} of ${cards.length} cards`;
    list.replaceChildren(...(shown.length ? shown.map((c) => cardItem(c, () => { cards.splice(cards.indexOf(c), 1); apply(); }))
      : [emptyState("No cards match", "Change the search or filter.")]));
  };
  q.addEventListener("input", apply);
  filter.addEventListener("change", apply);
  panel.append(h("div", { class: "toolbar" }, q, filter), count, list);
  apply();
}

/** One card in the browser: question, collapsible answer, meta, edit and delete. */
function cardItem(c, onDeleted) {
  const el = h("article", { class: "fc" });
  const renderView = () => {
    const answer = h("details", { class: "fc-answer" }, h("summary", {}, "Show answer"), mdEl(c.back));
    el.replaceChildren(
      h("div", { class: "fc-head" },
        h("div", { class: "row" }, cardStateLabel(c), c.card_type ? h("span", { class: "tag" }, TYPE_LABEL[c.card_type] || c.card_type) : "",
          c.topic ? h("span", { class: "muted small" }, c.topic) : "", sourceChip(c)),
        h("div", { class: "row" },
          h("button", { type: "button", class: "ghost", onclick: renderEdit, "aria-label": "Edit card" }, "Edit"),
          h("button", { type: "button", class: "ghost danger-text", "aria-label": "Delete card", onclick: async () => {
            const msg = c.last_reviewed_at ? "Delete this card? Its review history will be deleted too." : "Delete this card?";
            if (!confirm(msg)) return;
            try { await api(`/api/cards/${c.id}`, { method: "DELETE" }); toast("Card deleted"); onDeleted(); } catch (e) { showError(e); }
          } }, "Delete"))),
      mdEl(c.front, "fc-q"), answer);
  };
  const renderEdit = () => {
    el.replaceChildren(cardEditForm(c, (updated) => { Object.assign(c, updated); renderView(); toast("Card saved"); }, renderView));
    el.querySelector("textarea").focus();
  };
  renderView();
  return el;
}

/** Edit form for an existing card. Only content changes — scheduling and review history are kept. */
function cardEditForm(c, onSaved, onCancel) {
  const front = h("textarea", { rows: 2, required: true, value: c.front });
  const back = h("textarea", { rows: 3, required: true, value: c.back });
  const page = h("input", { type: "number", min: 1, value: c.source_page ?? "", class: "num-input" });
  const topic = h("input", { value: c.topic || "", maxlength: 120 });
  const save = h("button", { type: "submit" }, "Save");
  return h("form", { class: "stack", onsubmit: async (e) => {
    e.preventDefault();
    await withBusy(save, "Saving…", async () => {
      try {
        const updated = await api(`/api/cards/${c.id}`, { method: "PATCH", body: {
          front: front.value, back: back.value, source_page: page.value === "" ? null : +page.value, topic: topic.value } });
        onSaved(updated);
      } catch (err) { showError(err); }
    });
  } },
  h("label", {}, "Question", front), h("label", {}, "Answer", back),
  h("div", { class: "row" }, h("label", {}, "Source page", page), h("label", { class: "grow" }, "Topic (optional)", topic)),
  c.status === "active" && c.last_reviewed_at ? h("p", { class: "muted small" }, "Your review history and schedule for this card are kept.") : "",
  h("div", { class: "row" }, save, h("button", { type: "button", class: "secondary", onclick: onCancel }, "Cancel")));
}

function addCardForm(lec, onAdded) {
  const front = h("textarea", { rows: 2, required: true, placeholder: "e.g. What does the Observer pattern decouple?" });
  const back = h("textarea", { rows: 3, required: true, placeholder: "The answer, short and clear" });
  const page = h("input", { type: "number", min: 1, class: "num-input" });
  const topic = h("input", { maxlength: 120, placeholder: "optional" });
  const save = h("button", { type: "submit" }, "Add card");
  const warn = h("div", { role: "alert" });
  let allowDuplicate = false;
  const form = h("form", { class: "card stack", onsubmit: async (e) => {
    e.preventDefault();
    await withBusy(save, "Adding…", async () => {
      try {
        await api("/api/cards", { method: "POST", body: { lecture_id: lec.id, front: front.value, back: back.value,
          source_page: page.value === "" ? null : +page.value, topic: topic.value || null, allow_duplicate: allowDuplicate } });
        toast("Card added to the deck");
        front.value = back.value = page.value = topic.value = "";
        allowDuplicate = false; warn.replaceChildren();
        onAdded();
      } catch (err) {
        if (err.status === 409 && err.data.duplicate_of) {
          warn.replaceChildren(h("div", { class: "notice warn" },
            h("div", {}, h("strong", {}, "A very similar card already exists: "), err.data.duplicate_of.front),
            h("button", { type: "button", class: "secondary", onclick: () => { allowDuplicate = true; form.requestSubmit(); } }, "Add anyway")));
        } else showError(err);
      }
    });
  } },
  h("p", { class: "muted small" }, "Keep the question specific and the answer short. Markdown and ``` code blocks work."),
  h("label", {}, "Question", front), h("label", {}, "Answer", back),
  h("div", { class: "row" }, h("label", {}, "Source page", page), h("label", { class: "grow" }, "Topic", topic)),
  warn, h("div", { class: "row" }, save));
  front.addEventListener("input", () => { allowDuplicate = false; warn.replaceChildren(); });
  return form;
}

/* ------------------------------------------------------------------ AI generation */

function generateForm(panel, lec, ready, hrefFor) {
  if (!ready) {
    panel.append(emptyState("No lecture text yet", "Upload the lecture PDF and wait until it shows “ready”. Then come back here.",
      h("a", { class: "btn", href: `#/lecture/${lec.id}` }, "Upload PDF")));
    return;
  }
  const count = h("input", { type: "number", min: 1, max: 40, value: 12, class: "num-input" });
  const diff = select("difficulty", DIFFICULTY_OPTS, "intermediate");
  const scopeName = `scope-${lec.id}`;
  const radio = (value, label, checked) => h("label", { class: "check" }, h("input", { type: "radio", name: scopeName, value, checked }), ` ${label}`);
  const pFrom = h("input", { type: "number", min: 1, class: "num-input", "aria-label": "First page" });
  const pTo = h("input", { type: "number", min: 1, class: "num-input", "aria-label": "Last page" });
  const topics = h("input", { placeholder: "e.g. observer pattern, strategy pattern", "aria-label": "Topics" });
  const rangeRow = h("div", { class: "row indent" }, "Pages ", pFrom, " to ", pTo);
  const topicRow = h("div", { class: "row indent" }, topics);
  const go = h("button", { type: "submit" }, "Generate drafts");
  const out = h("div", { role: "status" });
  const syncScope = () => {
    const v = panel.querySelector(`input[name="${scopeName}"]:checked`).value;
    rangeRow.hidden = v !== "pages"; topicRow.hidden = v !== "topics";
  };
  const form = h("form", { class: "card stack", onsubmit: async (e) => {
    e.preventDefault();
    const scope = panel.querySelector(`input[name="${scopeName}"]:checked`).value;
    const body = { count: +count.value, difficulty: diff.value };
    if (scope === "pages") { body.page_from = pFrom.value ? +pFrom.value : null; body.page_to = pTo.value ? +pTo.value : null; }
    if (scope === "topics") body.topics = topics.value.split(",").map((t) => t.trim()).filter(Boolean);
    out.replaceChildren(loadingEl("Reading the lecture and writing cards… this usually takes 20–60 seconds."));
    await withBusy(go, "Generating…", async () => {
      try {
        const r = await api(`/api/lectures/${lec.id}/cards/generate`, { method: "POST", body });
        const bits = [`${plural(r.drafts.length, "new draft")} from ${plural(r.pages_used, "page")}`];
        if (r.skipped_duplicates) bits.push(`${plural(r.skipped_duplicates, "duplicate")} left out`);
        if (r.truncated) bits.push("the lecture is long, so only its first part was used — pick a page range for the rest");
        bits.push(`cost ${fmtUsd(r.usage.cost_usd)}`);
        if (r.drafts.length) { toast(bits.join(" · ")); location.hash = hrefFor("drafts"); }
        else out.replaceChildren(h("div", { class: "notice" }, `No new cards: ${bits.join(" · ")}. Try another page range, topic or difficulty.`));
      } catch (err) {
        out.replaceChildren(h("div", { class: "notice error", role: "alert" }, err.message, " ",
          err.retryable !== false ? h("button", { type: "button", class: "secondary", onclick: () => form.requestSubmit() }, "Try again") : ""));
      }
    });
  } },
  h("p", { class: "muted" }, "The AI reads this lecture only and suggests cards for its key concepts, definitions, processes, examples and facts. " +
    "Each card cites its page. Suggestions arrive as drafts — nothing is added to your deck until you accept it."),
  h("div", { class: "row" }, h("label", {}, "How many (max 40)", count), h("label", {}, "Difficulty", diff)),
  h("fieldset", {}, h("legend", {}, "Make cards from"),
    radio("all", "The whole lecture", true), radio("pages", "A page range", false), rangeRow,
    radio("topics", "Selected topics", false), topicRow),
  h("div", { class: "row" }, go), out);
  form.addEventListener("change", (e) => { if (e.target.name === scopeName) syncScope(); });
  panel.append(form);
  syncScope();
}

/* ------------------------------------------------------------------ review before saving */

function draftsReview(panel, lec, drafts, hrefFor) {
  if (!drafts.length) {
    panel.append(emptyState("No drafts to check", "Generated cards appear here first so you can check them before they join your deck.",
      h("a", { class: "btn", href: hrefFor("generate") }, "Generate with AI")));
    return;
  }
  const list = h("div", { class: "card-list" });
  const head = h("div", { class: "toolbar spread" });
  const remaining = new Map(drafts.map((d) => [d.id, d]));

  const refreshHead = () => {
    const ds = [...remaining.values()];
    const suitable = ds.filter((d) => !d.duplicate_of);
    if (!ds.length) {
      panel.replaceChildren(emptyState("All drafts checked", "Accepted cards are now in your deck.",
        h("a", { class: "btn", href: hrefFor("") }, "View deck"), h("a", { class: "btn secondary", href: `#/review?lecture_id=${lec.id}` }, "Start studying")));
      return;
    }
    const acceptAll = h("button", { type: "button", disabled: !suitable.length }, `Accept all suitable (${suitable.length})`);
    acceptAll.addEventListener("click", () => withBusy(acceptAll, "Accepting…", () => decide(suitable.map((d) => d.id), "accept")));
    const rejectAll = h("button", { type: "button", class: "secondary" }, `Reject all (${ds.length})`);
    rejectAll.addEventListener("click", () => {
      if (confirm(`Reject all ${ds.length} drafts? Rejected questions won't be suggested again for this lecture.`)) decide(ds.map((d) => d.id), "reject");
    });
    head.replaceChildren(h("p", { class: "muted" }, `${plural(ds.length, "draft")} to check.`,
      ds.length > suitable.length ? ` ${ds.length - suitable.length} look like cards you already have.` : ""),
    h("div", { class: "row" }, acceptAll, rejectAll));
  };

  async function decide(ids, action) {
    if (!ids.length) return;
    try {
      const r = await api(`/api/cards/${action}`, { method: "POST", body: { ids } });
      const done = action === "accept" ? r.accepted : ids;
      for (const id of done) { remaining.delete(id); list.querySelector(`[data-id="${id}"]`)?.remove(); }
      if (action === "accept") {
        toast(`${plural(r.accepted.length, "card")} added to ${lectureLabel(lec)}`);
        for (const s of r.skipped || []) {
          const d = remaining.get(s.id);
          if (d) { d.duplicate_of = d.duplicate_of || { id: s.duplicate_of, front: "an existing card" }; list.querySelector(`[data-id="${s.id}"]`)?.replaceWith(draftItem(d)); }
        }
        if (r.skipped?.length) toast(`${plural(r.skipped.length, "draft")} skipped because ${r.skipped.length === 1 ? "it duplicates" : "they duplicate"} existing cards`, true);
      } else toast(`${plural(done.length, "draft")} rejected`);
      refreshHead();
    } catch (e) { showError(e); }
  }

  function draftItem(d) {
    const el = h("article", { class: `fc draft${d.duplicate_of ? " dup" : ""}`, "data-id": d.id });
    const renderView = () => {
      const accept = h("button", { type: "button", onclick: async () => {
        if (d.duplicate_of && !confirm("This looks like a card you already have. Add it anyway?")) return;
        try {
          const r = await api("/api/cards/accept", { method: "POST", body: { ids: [d.id], allow_duplicates: !!d.duplicate_of } });
          if (r.accepted.length) { remaining.delete(d.id); el.remove(); toast("Card accepted"); refreshHead(); }
        } catch (e) { showError(e); }
      } }, "Accept");
      el.replaceChildren(
        h("div", { class: "fc-head" },
          h("div", { class: "row" }, d.card_type ? h("span", { class: "tag" }, TYPE_LABEL[d.card_type] || d.card_type) : "",
            d.topic ? h("span", { class: "muted small" }, d.topic) : "", sourceChip(d))),
        h("div", { class: "qa" },
          h("div", {}, h("div", { class: "qa-label" }, "Question"), mdEl(d.front, "fc-q")),
          h("div", {}, h("div", { class: "qa-label" }, "Answer"), mdEl(d.back))),
        d.duplicate_of ? h("div", { class: "notice warn small" }, h("strong", {}, "Possible duplicate of: "), d.duplicate_of.front) : "",
        h("div", { class: "row" }, accept,
          h("button", { type: "button", class: "secondary", onclick: () => {
            el.replaceChildren(cardEditForm(d, (u) => { Object.assign(d, u); renderView(); toast("Draft updated"); }, renderView));
            el.querySelector("textarea").focus();
          } }, "Edit"),
          h("button", { type: "button", class: "ghost danger-text", onclick: () => decide([d.id], "reject") }, "Reject")));
    };
    renderView();
    return el;
  }

  list.append(...drafts.map(draftItem));
  panel.append(h("p", { class: "muted small" }, "Check each suggestion against the lecture (click the page chip to see the slide). " +
    "Edit anything unclear, accept the good ones and reject the rest."), head, list);
  refreshHead();
}
