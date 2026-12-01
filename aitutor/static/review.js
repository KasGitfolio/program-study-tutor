"use strict";
/* Flashcard study session. One card at a time; click the card or press Space to reveal the answer, then
   say how well you knew it (1-4). Scheduling is done server-side by SM-2 (unchanged). */

let reviewKeyHandler = null;

const RATING_UI = [
  { rating: "again", key: "1", label: "Didn't know", hint: "Show it again soon" },
  { rating: "hard", key: "2", label: "Hard", hint: "Knew it, with effort" },
  { rating: "good", key: "3", label: "Knew it", hint: "Recalled correctly" },
  { rating: "easy", key: "4", label: "Easy", hint: "Instant, no effort" },
];

async function viewReview(root, params) {
  const [courses, tags, lectures] = await Promise.all([api("/api/courses"), api("/api/tags"), api("/api/lectures")]);
  const studyNow = params.get("study_now") === "1";
  const deckKey = params.get("lecture_id") ? `lecture_id=${params.get("lecture_id")}`
    : params.get("course_id") ? `course_id=${params.get("course_id")}`
      : params.get("tag") ? `tag=${encodeURIComponent(params.get("tag"))}` : "";
  const deckLecture = params.get("lecture_id") ? lectures.find((l) => String(l.id) === params.get("lecture_id")) : null;

  const deckSel = select("deck", [["", "All decks"],
    ...courses.map((c) => [`course_id=${c.id}`, `Course: ${c.name}`]),
    ...lectures.map((l) => [`lecture_id=${l.id}`, lectureLabel(l)]),
    ...tags.map((t) => [`tag=${encodeURIComponent(t.tag)}`, `Topic: ${t.tag}`])], deckKey, "Deck");
  const modeSel = select("mode", [["due", "Due cards"], ["study", "Practise (extra, doesn't change schedule)"]], studyNow ? "study" : "due", "Cards");
  const go = () => {
    const d = deckSel.querySelector("select").value;
    const s = modeSel.querySelector("select").value === "study" ? "study_now=1" : "";
    location.hash = `#/review?${[d, s].filter(Boolean).join("&")}`;
  };
  deckSel.addEventListener("change", go);
  modeSel.addEventListener("change", go);
  const practiseHref = `#/review?${[deckKey, "study_now=1"].filter(Boolean).join("&")}`;

  root.append(h("div", { class: "page-head" },
    h("div", {}, h("h1", {}, studyNow ? "Practise" : "Review"),
      h("p", { class: "muted" }, [deckLecture ? lectureLabel(deckLecture) : "All decks", studyNow ? " · extra practice, your schedule doesn't change" : " · cards due today"].join(""))),
    h("div", { class: "row" }, deckSel, modeSel)));

  const qs = new URLSearchParams(deckKey);
  if (studyNow) { qs.set("study_now", "true"); qs.set("limit", "20"); }
  const queue = await api(`/api/review/queue?${qs}`);
  const area = h("div", { class: "review" });
  root.append(area);

  if (!queue.length) {
    const s = (await api("/api/decks")).summary;
    area.append(studyNow
      ? emptyState("No cards in this deck yet", "Add or generate cards first.", h("a", { class: "btn", href: "#/flashcards" }, "Go to Flashcards"))
      : emptyState("You're all caught up", s.total ? "No cards are due right now. Come back later, or practise anyway — practice doesn't change your schedule."
        : "You don't have any flashcards yet.",
      s.total ? h("a", { class: "btn", href: practiseHref }, "Practise anyway") : h("a", { class: "btn", href: "#/flashcards" }, "Create flashcards"),
      h("a", { class: "btn secondary", href: "#/dashboard" }, "Dashboard")));
    return;
  }

  let idx = 0, shown = false, startedAt = 0, saving = false;
  const sessionStart = performance.now();
  const tally = { again: 0, hard: 0, good: 0, easy: 0 };
  const missed = new Map();
  const uniqueCards = new Set(queue.map((c) => c.id)).size;

  function progress() {
    const left = queue.length - idx;
    const bar = h("div", { class: "progress", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": queue.length, "aria-valuenow": idx,
      "aria-label": `${idx} of ${queue.length} done` }, h("span"));
    bar.firstChild.style.width = `${(idx / queue.length) * 100}%`;
    return h("div", { class: "progress-row" },
      h("span", {}, h("strong", {}, `Card ${idx + 1} of ${queue.length}`), h("span", { class: "muted" }, ` · ${plural(left, "card")} left`)),
      bar);
  }

  function show() {
    const c = queue[idx];
    shown = false; startedAt = performance.now();
    const face = h("button", { type: "button", class: "flash-face", onclick: reveal, "aria-label": "Question. Press Space or click to show the answer." },
      h("span", { class: "flash-meta" }, lectureLabel(c), c.topic ? ` · ${c.topic}` : ""),
      mdEl(c.front, "flash-q"),
      h("span", { class: "flash-hint" }, "Click or press ", h("kbd", {}, "Space"), " to show the answer"));
    area.replaceChildren(progress(), h("section", { class: "flash", "aria-live": "polite" }, face));
    face.focus();
  }

  function reveal() {
    if (shown) return;
    shown = true;
    const c = queue[idx];
    const flash = area.querySelector(".flash");
    flash.replaceChildren(
      h("div", { class: "flash-face open" },
        h("span", { class: "flash-meta" }, lectureLabel(c), c.topic ? ` · ${c.topic}` : ""),
        mdEl(c.front, "flash-q"),
        h("div", { class: "flash-answer" }, h("div", { class: "qa-label" }, "Answer"), mdEl(c.back)),
        h("div", { class: "row small" }, c.source_page ? ["Source: ", sourceChip(c)] : "",
          h("button", { type: "button", class: "ghost small", onclick: editCurrent }, "Edit card (E)"))),
      h("p", { class: "rate-q" }, "How well did you know it?"),
      h("div", { class: "rate", role: "group", "aria-label": "How well did you know it?" },
        RATING_UI.map((r) => h("button", { type: "button", class: `rate-${r.rating}`, onclick: () => rate(r.rating),
          title: `${r.hint} (key ${r.key})` },
        h("span", { class: "rate-label" }, r.label), h("span", { class: "rate-when" }, `next: ${c.preview[r.rating] === "0m" ? "now" : c.preview[r.rating]}`),
        h("kbd", {}, r.key)))));
    flash.querySelector(".rate-good").focus();
  }

  async function rate(rating) {
    if (!shown || saving) return;
    saving = true;
    const c = queue[idx];
    const duration = Math.min(600000, Math.round(performance.now() - startedAt));
    try {
      await api(`/api/review/${c.id}`, { method: "POST", body: { rating, duration_ms: duration, extra_practice: studyNow } });
    } catch (e) {
      showError(e);  // stay on the card so the answer isn't lost
      saving = false;
      return;
    }
    saving = false;
    tally[rating]++;
    if (rating === "again") {
      missed.set(c.id, c);
      if (!studyNow) queue.push(c);  // see it again later in this session
    }
    idx++;
    if (idx >= queue.length) finish(); else show();
  }

  function editCurrent() {
    const c = queue[idx];
    const flash = area.querySelector(".flash");
    if (!flash || flash.querySelector("form")) return;
    flash.replaceChildren(cardEditForm(c, (u) => { Object.assign(c, u); shown = false; reveal(); toast("Card saved"); },
      () => { shown = false; reveal(); }));
    flash.querySelector("textarea").focus();
  }

  async function finish() {
    document.removeEventListener("keydown", reviewKeyHandler);
    const total = Object.values(tally).reduce((a, b) => a + b, 0);
    const known = tally.good + tally.easy + tally.hard;
    const mins = Math.max(1, Math.round((performance.now() - sessionStart) / 60000));
    let remaining = null;
    try { remaining = (await api("/api/decks")).summary.due; } catch { /* optional */ }
    area.replaceChildren(h("section", { class: "card summary" },
      h("h2", {}, "Session complete"),
      h("div", { class: "stats" },
        stat(uniqueCards, uniqueCards === 1 ? "card studied" : "cards studied", null, { icon: "cards", tone: "indigo" }),
        stat(`${Math.round((known / Math.max(1, total)) * 100)}%`, "answered correctly", null, { icon: "target", tone: "green" }),
        stat(missed.size, "to revisit", null, { icon: "retry", tone: "coral" }),
        stat(`${mins} min`, "time", null, { icon: "time", tone: "teal" })),
      h("p", { class: "muted" }, `Knew it ${tally.good} · Easy ${tally.easy} · Hard ${tally.hard} · Didn't know ${tally.again}`,
        studyNow ? " · Practice doesn't change your schedule." : ""),
      missed.size ? h("details", {}, h("summary", {}, `Cards you didn't know (${missed.size})`),
        h("ul", {}, [...missed.values()].map((c) => h("li", {}, mdEl(c.front), c.source_page ? sourceChip(c) : "")))) : "",
      remaining !== null ? h("p", {}, remaining ? `${plural(remaining, "card")} still due across all decks.` : "Nothing else is due today. Nice work.") : "",
      h("div", { class: "row" },
        remaining ? h("a", { class: "btn", href: "#/review" }, "Review remaining due cards") : h("a", { class: "btn", href: "#/dashboard" }, "Back to dashboard"),
        h("a", { class: "btn secondary", href: practiseHref }, "Practise more"),
        deckLecture ? h("a", { class: "btn ghost", href: `#/flashcards/${deckLecture.id}` }, "Open deck") : "")));
    area.querySelector(".btn").focus();
  }

  if (reviewKeyHandler) document.removeEventListener("keydown", reviewKeyHandler);
  reviewKeyHandler = (e) => {
    if (!area.isConnected) { document.removeEventListener("keydown", reviewKeyHandler); return; }
    if (e.target.closest("input, textarea, select, dialog") || e.ctrlKey || e.metaKey || e.altKey) return;
    if (!shown && (e.key === " " || e.key === "Enter")) { e.preventDefault(); reveal(); }
    else if (shown && ["1", "2", "3", "4"].includes(e.key)) { e.preventDefault(); rate(RATING_UI[+e.key - 1].rating); }
    else if (shown && e.key.toLowerCase() === "e") { e.preventDefault(); editCurrent(); }
  };
  document.addEventListener("keydown", reviewKeyHandler);
  show();
}
