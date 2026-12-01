"use strict";
/* Dashboard, library/search, tutor and usage views. */

function barChart(items, valueKey, capFn, titleFn) {
  const max = Math.max(1, ...items.map((i) => i[valueKey]));
  return h("div", { class: "bars", role: "img", "aria-label": items.map(titleFn).join(", ") },
    items.map((i) => {
      const fill = h("div", { class: "fill", title: titleFn(i) });
      fill.style.height = `${(i[valueKey] / max) * 85}%`;
      return h("div", { class: "bar" }, fill, h("div", { class: "cap" }, capFn(i)));
    }));
}

function meter(ret, weak) {
  const m = h("div", { class: `meter${weak ? " weak" : ""}`, role: "meter", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": ret === null ? 0 : Math.round(ret * 100) },
    h("span"));
  m.firstChild.style.width = `${ret === null ? 0 : Math.round(ret * 100)}%`;
  return m;
}

function retentionTable(rows, nameFn) {
  if (!rows.length) return h("p", { class: "muted" }, "No reviews yet.");
  return h("div", { class: "table-wrap" }, h("table", {},
    h("thead", {}, h("tr", {}, h("th", {}, "Name"), h("th", {}, "Reviews (60d)"), h("th", {}, "Retention"), h("th", {}, ""))),
    h("tbody", {}, rows.map((r) => h("tr", {},
      h("td", {}, nameFn(r)), h("td", {}, r.reviews),
      h("td", {}, h("div", { class: "row" }, meter(r.retention, r.weak), fmtPct(r.retention))),
      h("td", {}, r.weak ? h("span", { class: "badge weak" }, "weak") : ""))))));
}

async function viewDashboard(root) {
  const d = await api("/api/dashboard");
  const f = d.flashcards;
  const weak = d.lectures.filter((l) => l.weak);
  const hour = new Date().getHours();
  const greeting = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";

  root.append(h("div", { class: "page-head" },
    h("div", {}, h("h1", {}, greeting), h("p", { class: "muted" }, new Date().toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" }))),
    h("div", { class: "row" },
      h("a", { class: "btn secondary", href: "#/tutor" }, icon("chat"), "Ask the tutor"),
      h("a", { class: "btn secondary", href: "#/library" }, icon("upload"), "Upload a PDF"))));

  // Primary action: review
  let hero;
  if (!LECTURE_INDEX.length) {
    hero = h("section", { class: "hero" },
      h("div", {}, h("h2", {}, "Welcome! Let's set up your first lecture"),
        h("ol", { class: "steps" }, h("li", {}, "Add a course and a lecture in the Library"), h("li", {}, "Upload the lecture PDF"),
          h("li", {}, "Generate flashcards, ask the tutor, and review every day"))),
      h("a", { class: "btn big", href: "#/library" }, "Go to Library"));
  } else if (!f.total) {
    hero = h("section", { class: "hero" },
      h("div", {}, h("h2", {}, f.drafts ? `${plural(f.drafts, "suggested card")} waiting for you` : "No flashcards yet"),
        h("p", { class: "muted" }, f.drafts ? "Check the AI's suggestions and accept the good ones to start reviewing."
          : "Create a deck from one of your lectures — the AI can suggest cards from the PDF.")),
      h("a", { class: "btn big", href: f.drafts ? "#/flashcards?show=drafts" : "#/flashcards" }, f.drafts ? "Check drafts" : "Create flashcards"));
  } else {
    hero = h("section", { class: "hero" },
      h("div", {}, h("h2", {}, f.due ? `${plural(f.due, "card")} to review today` : "You're all caught up"),
        h("p", { class: "muted" }, f.due ? `About ${Math.max(1, Math.round(f.due * 0.25))} min. Short daily reviews keep lectures from fading.`
          : `Next: ${plural(d.forecast[0].count, "card")} due tomorrow.`)),
      f.due ? h("a", { class: "btn big", href: "#/review" }, icon("play"), "Start reviewing")
        : h("a", { class: "btn big secondary", href: "#/review?study_now=1" }, "Practise anyway"));
  }
  root.append(hero);

  root.append(h("div", { class: "stats" },
    stat(f.due, "due today", "#/review", { icon: "due", tone: "amber" }),
    stat(f.total, "flashcards", "#/flashcards", { icon: "cards", tone: "indigo" }),
    stat(f.decks, f.decks === 1 ? "deck" : "decks", "#/flashcards", { icon: "decks", tone: "violet" }),
    f.drafts ? stat(f.drafts, "drafts to check", "#/flashcards?show=drafts", { icon: "drafts", tone: "coral" })
      : stat(f.new, "not yet reviewed", "#/flashcards?show=new", { icon: "fresh", tone: "teal" }),
    stat(`${d.streak} ${d.streak === 1 ? "day" : "days"}`, "study streak", null, { icon: "streak", tone: "green" })));

  // Continue studying + activity side by side
  const recent = d.recent.length
    ? h("ul", { class: "plain-list" }, d.recent.map((l) => h("li", { class: "list-row" },
      h("div", {}, h("a", { href: `#/lecture/${l.id}`, class: "strong-link" }, lectureLabel(l)),
        h("div", { class: "muted small" }, `${l.course_name} · ${fmtDate(l.last_studied_at)}`)),
      h("div", { class: "row" },
        l.due ? h("a", { class: "btn secondary small-btn", href: `#/review?lecture_id=${l.id}` }, `Review ${l.due}`) : "",
        h("a", { class: "btn ghost small-btn", href: `#/lecture/${l.id}` }, "Continue")))))
    : emptyState("Nothing studied yet", "Lectures you study will show up here so you can pick up where you left off.");
  const week = d.days.slice(-7);
  const activity = h("div", {},
    barChart(week, "reviews", (i) => new Date(i.day + "T12:00").toLocaleDateString(undefined, { weekday: "short" }),
      (i) => `${i.day}: ${i.reviews} cards reviewed, ${i.minutes} min`),
    h("p", { class: "muted small" }, `Today: ${plural(d.reviews_today, "card")} reviewed · ${d.minutes_today} min studied`));
  root.append(h("div", { class: "two-col" },
    h("section", { class: "card" }, h("h2", {}, "Continue studying"), recent),
    h("section", { class: "card" }, h("h2", {}, "This week"), activity)));

  root.append(h("section", { class: "card" }, h("h2", {}, "Coming up"),
    barChart(d.forecast, "count", (i) => new Date(i.day + "T12:00").toLocaleDateString(undefined, { weekday: "short" }),
      (i) => `${i.day}: ${i.count} cards due`),
    h("p", { class: "muted small" }, "Cards due on each of the next 7 days.")));

  if (weak.length) {
    root.append(h("section", { class: "card" }, h("h2", {}, "Needs attention"),
      h("ul", { class: "plain-list" }, weak.map((l) => h("li", { class: "list-row" },
        h("span", {}, lectureLabel(l), " ", h("span", { class: "badge weak" }, `${fmtPct(l.retention)} recall`)),
        h("span", { class: "row" },
          h("a", { class: "btn secondary small-btn", href: `#/review?lecture_id=${l.id}&study_now=1` }, "Practise"),
          h("a", { class: "btn ghost small-btn", href: `#/lecture/${l.id}/refresh` }, "Read recap")))))));
  }

  const tabs = [["By lecture", d.lectures.filter((l) => l.reviews), (r) => h("a", { href: `#/lecture/${r.id}` }, lectureLabel(r))],
    ["By course", d.courses, (r) => r.name], ["By topic", d.tags, (r) => r.name]];
  root.append(h("details", { class: "card" }, h("summary", {}, h("strong", {}, "Progress details")),
    h("p", { class: "muted small" }, "Recall = share of reviews in the last 60 days answered Hard, Knew it or Easy."),
    tabs.map(([title, rows, nameFn]) => [h("h3", {}, title), retentionTable(rows, nameFn)]),
    h("h3", {}, "Minutes studied (30 days)"), barChart(d.days, "minutes", () => "", (i) => `${i.day}: ${i.minutes} min`)));
}

function tile(num, label) {
  return h("div", { class: "card tile" }, h("div", { class: "num" }, num), h("div", { class: "label" }, label));
}

/* ------------------------------------------------------------------ library */

async function viewLibrary(root, params) {
  const [courses, tags] = await Promise.all([api("/api/courses"), api("/api/tags")]);
  root.append(h("h1", {}, "Library"));

  // search
  const q = h("input", { type: "search", name: "q", placeholder: "Search lectures and slide text…", value: params.get("q") || "", "aria-label": "Search" });
  const tagSel = select("tag", [["", "All tags"], ...tags.map((t) => [t.tag, `${t.tag} (${t.count})`])], params.get("tag") || "");
  const courseSel = select("course_id", [["", "All courses"], ...courses.map((c) => [String(c.id), c.name])], params.get("course_id") || "");
  const results = h("div");
  const searchForm = h("form", { class: "toolbar", role: "search", onsubmit: (e) => {
    e.preventDefault();
    const p = new URLSearchParams();
    if (q.value.trim()) p.set("q", q.value.trim());
    if (tagSel.value) p.set("tag", tagSel.value);
    if (courseSel.value) p.set("course_id", courseSel.value);
    location.hash = `#/library?${p}`;
  } }, q, tagSel, courseSel, h("button", { type: "submit" }, "Search"));
  root.append(h("section", { class: "card" }, searchForm, results));

  if (params.get("q")) {
    const sp = new URLSearchParams({ q: params.get("q") });
    if (params.get("tag")) sp.set("tag", params.get("tag"));
    if (params.get("course_id")) sp.set("course_id", params.get("course_id"));
    const r = await api(`/api/search?${sp}`);
    results.append(
      h("h3", {}, `Lectures (${r.lectures.length})`),
      r.lectures.length ? h("ul", {}, r.lectures.map((l) => h("li", {}, h("a", { href: `#/lecture/${l.id}` }, lectureLabel(l)), h("span", { class: "muted small" }, ` · ${l.course_name}`)))) : h("p", { class: "muted" }, "No lecture titles or tags match."),
      h("h3", {}, `Matches in slides (${r.hits.length})`),
      r.hits.length ? h("div", { class: "list" }, r.hits.map((hit) => {
        const snip = h("div", { class: "small" });
        snip.innerHTML = escapeHtml(hit.snippet).replace(/\[\[/g, "<mark>").replace(/\]\]/g, "</mark>");
        return h("div", { class: "card" },
          h("div", { class: "row spread" },
            h("a", { href: `#/lecture/${hit.lecture_id}` }, `${lectureLabel(hit)}, p. ${hit.page_number}`),
            h("button", { type: "button", class: "secondary small", onclick: () => openPagePreview(hit.lecture_id, hit.page_number, `${lectureLabel(hit)}, p. ${hit.page_number}`) }, "View page")),
          h("div", { class: "muted small" }, hit.course_name), snip);
      })) : h("p", { class: "muted" }, "No slide text matches."));
  } else if (params.get("tag") || params.get("course_id")) {
    const sp = new URLSearchParams();
    if (params.get("tag")) sp.set("tag", params.get("tag"));
    if (params.get("course_id")) sp.set("course_id", params.get("course_id"));
    const lecs = await api(`/api/lectures?${sp}`);
    results.append(h("ul", {}, lecs.map((l) => h("li", {}, h("a", { href: `#/lecture/${l.id}` }, lectureLabel(l))))));
  }

  // new course / lecture
  const cName = h("input", { name: "name", required: true, maxlength: 200 });
  root.append(h("section", { class: "card" }, h("h2", {}, "Add a course"),
    h("form", { class: "inline", onsubmit: async (e) => {
      e.preventDefault();
      try { await api("/api/courses", { method: "POST", body: { name: cName.value } }); render(); } catch (err) { showError(err); }
    } }, h("label", {}, "Course name", cName), h("button", { type: "submit" }, "Add course"))));

  if (courses.length) {
    const lCourse = select("course_id", courses.map((c) => [String(c.id), c.name]), String(courses[0].id), "Course");
    const lNum = h("input", { type: "number", name: "number", min: 0, max: 999, class: "num-input" });
    const lTitle = h("input", { name: "title", required: true, maxlength: 300 });
    const lTags = h("input", { name: "tags", placeholder: "testing, design patterns", list: "tag-list" });
    root.append(h("section", { class: "card" }, h("h2", {}, "Add a lecture"),
      h("form", { class: "inline", onsubmit: async (e) => {
        e.preventDefault();
        try {
          const lec = await api("/api/lectures", { method: "POST", body: {
            course_id: +lCourse.querySelector("select").value, title: lTitle.value,
            number: lNum.value === "" ? null : +lNum.value, tags: lTags.value.split(",") } });
          await refreshLectureIndex();
          location.hash = `#/lecture/${lec.id}`;
        } catch (err) { showError(err); }
      } }, lCourse, h("label", {}, "No.", lNum), h("label", {}, "Title", lTitle), h("label", {}, "Tags (comma-separated)", lTags),
      h("datalist", { id: "tag-list" }, ["algorithms", "testing", "design patterns", "databases", "networking", "operating systems", "security", "architecture", "requirements", "devops"].map((t) => h("option", { value: t }))),
      h("button", { type: "submit" }, "Add lecture"))));
  }

  // course list
  const lectures = await api("/api/lectures");
  for (const c of courses) {
    const lecs = lectures.filter((l) => l.course_id === c.id);
    root.append(h("section", { class: "card" },
      h("div", { class: "row spread" }, h("h2", {}, c.name),
        h("div", { class: "row" },
          h("a", { class: "btn secondary", href: `#/tutor?scope=course&id=${c.id}` }, "Ask about course"),
          h("a", { class: "btn secondary", href: `#/review?course_id=${c.id}` }, "Review deck"),
          h("button", { type: "button", class: "danger", onclick: async () => {
            if (!confirm(`Delete course "${c.name}" with all its lectures, PDFs, chats and cards?`)) return;
            try { await api(`/api/courses/${c.id}`, { method: "DELETE" }); render(); } catch (e) { showError(e); }
          } }, "Delete"))),
      lecs.length ? h("div", { class: "table-wrap" }, h("table", {},
        h("thead", {}, h("tr", {}, h("th", {}, "Lecture"), h("th", {}, "Tags"), h("th", {}, "PDFs"), h("th", {}, "Cards"), h("th", {}, "Last studied"))),
        h("tbody", {}, lecs.map((l) => h("tr", {},
          h("td", {}, h("a", { href: `#/lecture/${l.id}` }, lectureLabel(l))),
          h("td", {}, h("span", { class: "row" }, l.tags.map((t) => h("a", { class: "tag", href: `#/library?tag=${encodeURIComponent(t)}` }, t)))),
          h("td", {}, l.doc_count), h("td", {}, l.card_count), h("td", { class: "small" }, fmtDate(l.last_studied_at)))))))
        : h("p", { class: "muted" }, "No lectures yet.")));
  }
  if (!courses.length) root.append(h("p", { class: "muted" }, "Start by adding a course, then a lecture, then upload its PDF."));
}

/* ------------------------------------------------------------------ tutor */

async function viewTutor(root, params) {
  const [courses, lectures] = await Promise.all([api("/api/courses"), api("/api/lectures")]);
  const scope = params.get("scope") || "library";
  const id = params.get("id") || "";
  const opts = [["library:", "Whole library"],
    ...courses.map((c) => [`course:${c.id}`, `Course: ${c.name}`]),
    ...lectures.map((l) => [`lecture:${l.id}`, `${l.course_name} — ${lectureLabel(l)}`])];
  const sel = select("scope", opts, `${scope}:${scope === "library" ? "" : id}`, "Scope");
  sel.addEventListener("change", () => {
    const [s, i] = sel.querySelector("select").value.split(":");
    location.hash = s === "library" ? "#/tutor" : `#/tutor?scope=${s}&id=${i}`;
  });
  root.append(h("div", { class: "row spread" }, h("h1", {}, "Tutor"), sel));
  root.append(h("p", { class: "muted small" },
    scope === "lecture" ? "The whole lecture is given to the tutor (cached, so follow-ups are cheap)."
      : "The tutor searches your uploaded slides for each question and cites the pages it used."));
  root.append(chatPanel(scope, scope === "library" ? null : +id));
}

/* ------------------------------------------------------------------ usage */

async function viewUsage(root) {
  const u = await api("/api/usage");
  const monthly = h("input", { type: "number", min: 0, step: "0.5", value: u.budgets.monthly_budget_usd });
  const session = h("input", { type: "number", min: 0, step: "0.1", value: u.budgets.session_budget_usd });
  root.append(h("h1", {}, "Usage & cost"),
    h("div", { class: "stats" },
      stat(fmtUsd(u.month_spend_usd), `spent this month of ${fmtUsd(u.budgets.monthly_budget_usd)} cap`, null, { icon: "target", tone: "indigo" }),
      stat(fmtUsd(u.session.cost_usd), `this session (${u.session.calls} calls) of ${fmtUsd(u.budgets.session_budget_usd)} cap`, null, { icon: "time", tone: "teal" }),
      stat((u.session.cache_read_tokens || 0).toLocaleString(), "cached input tokens this session", null, { icon: "decks", tone: "green" }),
      stat(u.model, "model", null, { icon: "chat", tone: "violet" })),
    h("section", { class: "card" }, h("h2", {}, "Budget caps"),
      h("p", { class: "muted small" }, "Calls are blocked once a cap is reached. 0 means no cap. A session lasts until you close this tab."),
      h("form", { class: "inline", onsubmit: async (e) => {
        e.preventDefault();
        try {
          await api("/api/usage/budgets", { method: "PUT", body: { monthly_budget_usd: +monthly.value, session_budget_usd: +session.value } });
          toast("Budgets saved"); render();
        } catch (err) { showError(err); }
      } }, h("label", {}, "Monthly cap (USD)", monthly), h("label", {}, "Per-session cap (USD)", session), h("button", { type: "submit" }, "Save"))),
    h("section", { class: "card" }, h("h2", {}, "By feature"),
      h("div", { class: "table-wrap" }, h("table", {},
        h("thead", {}, h("tr", {}, ["Feature", "Calls", "Input", "Cache read", "Cache write", "Output", "Cost"].map((t) => h("th", {}, t)))),
        h("tbody", {}, u.by_purpose.map((p) => h("tr", {}, h("td", {}, p.purpose), h("td", {}, p.calls),
          h("td", {}, p.input_tokens.toLocaleString()), h("td", {}, p.cache_read_tokens.toLocaleString()),
          h("td", {}, p.cache_write_tokens.toLocaleString()), h("td", {}, p.output_tokens.toLocaleString()), h("td", {}, fmtUsd(p.cost_usd)))))))),
    h("section", { class: "card" }, h("h2", {}, "By day"),
      u.by_day.length ? barChart([...u.by_day].reverse(), "cost_usd", (d) => d.day.slice(5), (d) => `${d.day}: ${fmtUsd(d.cost_usd)}`)
        : h("p", { class: "muted" }, "No API calls yet.")));
}
