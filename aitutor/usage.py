"""Token/cost ledger and budget caps."""
from __future__ import annotations

from datetime import datetime, timezone

from . import db
from .config import Settings, price_for
from .llm import LLMError, Usage


class BudgetExceeded(LLMError):
    pass


def cost_of(u: Usage, fallback_model: str) -> float:
    p = price_for(u.model or fallback_model)
    return round(
        (u.input_tokens * p["input"] + u.output_tokens * p["output"]
         + u.cache_read_tokens * p["cache_read"] + u.cache_write_tokens * p["cache_write"]) / 1_000_000,
        6,
    )


def get_budgets(conn, settings: Settings) -> dict:
    vals = {r["key"]: r["value"] for r in db.rows(conn.execute("SELECT key, value FROM settings"))}
    return {
        "monthly_budget_usd": float(vals.get("monthly_budget_usd", settings.monthly_budget_usd)),
        "session_budget_usd": float(vals.get("session_budget_usd", settings.session_budget_usd)),
    }


def set_budgets(conn, monthly: float | None, session: float | None) -> None:
    for key, val in (("monthly_budget_usd", monthly), ("session_budget_usd", session)):
        if val is not None:
            if val < 0:
                raise ValueError("budget must be >= 0")
            conn.execute("INSERT INTO settings(key, value) VALUES (?, ?) "
                         "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(val)))
    conn.commit()


def month_spend(conn) -> float:
    start = datetime.now(timezone.utc).strftime("%Y-%m-01")
    r = conn.execute("SELECT COALESCE(SUM(cost_usd),0) FROM usage WHERE created_at >= ?", (start,)).fetchone()
    return float(r[0])


def session_spend(conn, session_id: str | None) -> float:
    if not session_id:
        return 0.0
    r = conn.execute("SELECT COALESCE(SUM(cost_usd),0) FROM usage WHERE session_id = ?", (session_id,)).fetchone()
    return float(r[0])


def check_budget(conn, settings: Settings, session_id: str | None) -> None:
    """Raise BudgetExceeded before making a paid call if a cap is already reached. A cap of 0 = no cap."""
    b = get_budgets(conn, settings)
    if b["monthly_budget_usd"] > 0 and month_spend(conn) >= b["monthly_budget_usd"]:
        raise BudgetExceeded(f"Monthly budget of ${b['monthly_budget_usd']:.2f} reached. Raise it on the Usage page.")
    if b["session_budget_usd"] > 0 and session_spend(conn, session_id) >= b["session_budget_usd"]:
        raise BudgetExceeded(f"Session budget of ${b['session_budget_usd']:.2f} reached. Raise it on the Usage page "
                             "or start a new session by opening the app in a new browser tab.")


def record(conn, settings: Settings, u: Usage, purpose: str, session_id: str | None) -> dict:
    cost = cost_of(u, settings.model)
    conn.execute(
        "INSERT INTO usage(session_id, purpose, model, input_tokens, output_tokens, cache_read_tokens, "
        "cache_write_tokens, cost_usd, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (session_id, purpose, u.model or settings.model, u.input_tokens, u.output_tokens,
         u.cache_read_tokens, u.cache_write_tokens, cost, db.now_iso()),
    )
    conn.commit()
    return {"input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
            "cache_read_tokens": u.cache_read_tokens, "cache_write_tokens": u.cache_write_tokens,
            "cost_usd": cost, "model": u.model or settings.model}


def summary(conn, settings: Settings, session_id: str | None) -> dict:
    by_purpose = db.rows(conn.execute(
        "SELECT purpose, COUNT(*) calls, SUM(input_tokens) input_tokens, SUM(output_tokens) output_tokens, "
        "SUM(cache_read_tokens) cache_read_tokens, SUM(cache_write_tokens) cache_write_tokens, "
        "ROUND(SUM(cost_usd), 4) cost_usd FROM usage GROUP BY purpose ORDER BY cost_usd DESC"))
    by_day = db.rows(conn.execute(
        "SELECT substr(created_at,1,10) day, ROUND(SUM(cost_usd),4) cost_usd, SUM(input_tokens+output_tokens) tokens "
        "FROM usage GROUP BY day ORDER BY day DESC LIMIT 30"))
    s = db.row(conn.execute(
        "SELECT COALESCE(SUM(input_tokens),0) input_tokens, COALESCE(SUM(output_tokens),0) output_tokens, "
        "COALESCE(SUM(cache_read_tokens),0) cache_read_tokens, COALESCE(SUM(cost_usd),0) cost_usd, COUNT(*) calls "
        "FROM usage WHERE session_id = ?", (session_id or "",)))
    return {
        "budgets": get_budgets(conn, settings),
        "month_spend_usd": round(month_spend(conn), 4),
        "session": s,
        "by_purpose": by_purpose,
        "by_day": by_day,
        "model": settings.model,
    }
