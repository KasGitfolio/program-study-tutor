"""Dashboard statistics: due forecast, streak, activity, retention by lecture/course/tag."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from . import db
from .srs import retention_estimate

WEAK_THRESHOLD = 0.75
MIN_REVIEWS_FOR_WEAK = 5


def _local_day(iso: str) -> date:
    return datetime.fromisoformat(iso).astimezone().date()


def end_of_local_day_utc(d: date) -> str:
    local_end = datetime.combine(d + timedelta(days=1), datetime.min.time()).astimezone()
    return local_end.astimezone(timezone.utc).isoformat(timespec="seconds")


def streak(review_days: set[date], today: date) -> int:
    """Consecutive days with study activity ending today (or yesterday if nothing yet today)."""
    d = today if today in review_days else today - timedelta(days=1)
    n = 0
    while d in review_days:
        n += 1
        d -= timedelta(days=1)
    return n


def dashboard(conn) -> dict:
    today = datetime.now().astimezone().date()
    due_today = conn.execute("SELECT COUNT(*) FROM cards WHERE status='active' AND due_at <= ?",
                             (end_of_local_day_utc(today),)).fetchone()[0]
    forecast = []
    for i in range(1, 8):
        d = today + timedelta(days=i)
        n = conn.execute("SELECT COUNT(*) FROM cards WHERE status='active' AND due_at > ? AND due_at <= ?",
                         (end_of_local_day_utc(d - timedelta(days=1)), end_of_local_day_utc(d))).fetchone()[0]
        forecast.append({"day": d.isoformat(), "count": n})

    since = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat()
    reviews = db.rows(conn.execute(
        "SELECT r.rating, r.reviewed_at, r.duration_ms, c.lecture_id FROM reviews r JOIN cards c ON c.id=r.card_id "
        "WHERE r.reviewed_at >= ?", (since,)))
    per_day: dict[str, dict] = {}
    for r in reviews:
        k = _local_day(r["reviewed_at"]).isoformat()
        e = per_day.setdefault(k, {"reviews": 0, "review_seconds": 0})
        e["reviews"] += 1
        e["review_seconds"] += r["duration_ms"] // 1000
    activity = {a["day"]: a["seconds"] for a in db.rows(conn.execute("SELECT day, seconds FROM activity"))}
    days = []
    for i in range(29, -1, -1):
        d = (today - timedelta(days=i)).isoformat()
        e = per_day.get(d, {"reviews": 0, "review_seconds": 0})
        days.append({"day": d, "reviews": e["reviews"],
                     "minutes": round(max(activity.get(d, 0), e["review_seconds"]) / 60, 1)})
    active_days = {date.fromisoformat(d) for d, e in per_day.items() if e["reviews"]}
    active_days |= {date.fromisoformat(d) for d, s in activity.items() if s >= 60}

    # Retention per lecture from the last 60 days (extra-practice reviews included: they still show recall).
    lectures = db.rows(conn.execute(
        "SELECT l.id, l.title, l.number, l.course_id, c.name course_name, l.last_studied_at, "
        "(SELECT COUNT(*) FROM cards k WHERE k.lecture_id=l.id AND k.status='active') cards, "
        "(SELECT GROUP_CONCAT(tag, ',') FROM lecture_tags t WHERE t.lecture_id=l.id) tags "
        "FROM lectures l JOIN courses c ON c.id=l.course_id"))
    by_lecture: dict[int, list[str]] = {}
    for r in reviews:
        by_lecture.setdefault(r["lecture_id"], []).append(r["rating"])

    def bucket(groups: dict[str, list[str]]):
        out = []
        for name, ratings in groups.items():
            ret = retention_estimate(ratings)
            out.append({"name": name, "reviews": len(ratings), "retention": ret,
                        "weak": ret is not None and len(ratings) >= MIN_REVIEWS_FOR_WEAK and ret < WEAK_THRESHOLD})
        return sorted(out, key=lambda x: (x["retention"] is None, x["retention"] or 0))

    lec_rows, course_groups, tag_groups = [], {}, {}
    for lec in lectures:
        ratings = by_lecture.get(lec["id"], [])
        ret = retention_estimate(ratings)
        lec_rows.append({**lec, "reviews": len(ratings), "retention": ret,
                         "weak": ret is not None and len(ratings) >= MIN_REVIEWS_FOR_WEAK and ret < WEAK_THRESHOLD})
        course_groups.setdefault(lec["course_name"], []).extend(ratings)
        for t in (lec["tags"] or "").split(","):
            if t:
                tag_groups.setdefault(t, []).extend(ratings)
    lec_rows.sort(key=lambda x: (x["retention"] is None, x["retention"] or 0))

    recent = sorted([l for l in lectures if l["last_studied_at"]], key=lambda l: l["last_studied_at"],
                    reverse=True)[:5]
    now_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for l in recent:
        l["due"] = conn.execute("SELECT COUNT(*) FROM cards WHERE lecture_id=? AND status='active' AND due_at <= ?",
                                (l["id"], now_utc)).fetchone()[0]
    total_cards = conn.execute("SELECT COUNT(*) FROM cards WHERE status='active'").fetchone()[0]
    drafts = conn.execute("SELECT COUNT(*) FROM cards WHERE status='draft'").fetchone()[0]
    from .flashcards import summary as card_summary
    return {
        "flashcards": card_summary(conn),
        "due_today": due_today,
        "forecast": forecast,
        "streak": streak(active_days, today),
        "days": days,
        "minutes_today": days[-1]["minutes"],
        "reviews_today": days[-1]["reviews"],
        "total_cards": total_cards,
        "draft_cards": drafts,
        "lectures": lec_rows,
        "courses": bucket(course_groups),
        "tags": bucket(tag_groups),
        "recent": recent,
    }
