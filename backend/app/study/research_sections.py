"""INV-A item 5 (owner 12 Dec, from the Investing per-stock research report): two more sections of a saved study -
"Results" (the company's stored quarterly and annual figures) and "News" (the stored headlines that name the symbol).

Both are read when the study is saved, from what the platform already stores, as known at the study's time:
* Results: `app.fundamentals.pit` - per period, the latest version known by the study's time (the viewer
  organisation's own chain over the shared one). Figures are printed as stored; nothing is computed or judged.
* News: the news-events table (feed rows and cited manual rows; the shared ones and the organisation's own) whose
  affected symbols include the study's symbol, newest first. A feed row is marked "unverified feed".

Each read returns the section, or {"reason": <plain words>} - the study prints "Not available: <reason>". Research
only: nothing here places, changes or blocks an order, and nothing here is advice.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import NewsEventRecord, User

QUARTERS_SHOWN = 4                  # display length: the last four stored quarters
YEARS_SHOWN = 2                     # and the last two stored years
NEWS_SHOWN = 10                     # and the ten newest stored headlines
FIGURES_SHOWN: tuple[tuple[str, str], ...] = (("revenue", "Revenue"), ("ebitda", "EBITDA"), ("pat", "Profit after tax"), ("eps", "EPS"))
NOT_A_COMPANY = "results are kept for company shares only"
NO_RESULTS = "no results are stored for this company"
NO_NEWS = "no stored news names this symbol"


def _num(x: Any) -> float | None:
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None


def _iso(t: Any) -> str | None:
    if t is None:
        return None
    if isinstance(t, datetime):
        return (t if t.tzinfo else t.replace(tzinfo=UTC)).isoformat()
    return str(t)


def results_part(versions: Sequence[Any], when: datetime) -> dict[str, Any]:
    """The section from point-in-time versions (pure): per period the latest version known by `when`."""
    from app.fundamentals.pit import as_of
    known = as_of(list(versions), when)
    if not known:
        return {"reason": NO_RESULTS}

    def rows(kind: str, n: int) -> list[dict[str, Any]]:
        chosen = [v for v in known if str(v.period_type).upper() == kind][-n:][::-1]       # newest first
        return [{"period": v.period_label, "period_end": v.period_end.isoformat(), "known_from": _iso(v.known_from),
                 "restated": v.version > 1, **{k: _num(v.get(k)) for k, _ in FIGURES_SHOWN}} for v in chosen]
    out = {"quarters": rows("QUARTER", QUARTERS_SHOWN), "years": rows("ANNUAL", YEARS_SHOWN),
           "figures": [{"key": k, "label": label} for k, label in FIGURES_SHOWN], "as_of": _iso(when)}
    if not out["quarters"] and not out["years"]:
        return {"reason": NO_RESULTS}
    return out


async def results_read(session: AsyncSession, user: User, kind: str | None, symbol: str, when: datetime) -> dict[str, Any]:
    if str(kind or "").upper() != "EQ":
        return {"reason": NOT_A_COMPANY}
    from app.fundamentals.pit import load_versions
    versions = (await load_versions(session, [symbol], until=when, viewer=int(user.tenant_id))).get(symbol.strip().upper()) or []
    return results_part(versions, when)


def news_part(rows: Sequence[Mapping[str, Any]], symbol: str) -> dict[str, Any]:
    """The section from news rows (pure): those naming the symbol, newest first, at most NEWS_SHOWN."""
    want = symbol.strip().upper()
    hits = [r for r in rows if want in {str(s).strip().upper() for s in r.get("symbols") or []}]
    hits.sort(key=lambda r: (str(r.get("at") or ""), int(r.get("id") or 0)), reverse=True)
    if not hits:
        return {"reason": NO_NEWS}
    return {"items": [{"at": r.get("at"), "headline": str(r.get("headline") or "")[:300], "category": r.get("category"),
                       "source": r.get("source"), "unverified": bool(r.get("unverified"))} for r in hits[:NEWS_SHOWN]]}


async def news_read(session: AsyncSession, user: User, symbol: str, when: datetime) -> dict[str, Any]:
    from app.news_feed.sources import BY_ID
    want = symbol.strip().upper()
    q = (select(NewsEventRecord)
         .where(or_(NewsEventRecord.tenant_id.is_(None), NewsEventRecord.tenant_id == user.tenant_id),
                NewsEventRecord.created_at <= when, NewsEventRecord.affected_symbols_json.contains(f'"{want}"'))
         .order_by(NewsEventRecord.id.desc()).limit(NEWS_SHOWN * 5))
    rows = []
    for r in await session.scalars(q):
        try:
            symbols = json.loads(r.affected_symbols_json or "[]")
        except ValueError:
            continue
        feed = r.origin == "FEED"
        known = BY_ID.get(r.feed_id or "") if feed else None
        source = known.name if known is not None else ("Feed" if feed else "Cited entry")
        rows.append({"id": r.id, "at": _iso(r.published_at or r.created_at), "headline": r.headline, "category": r.category,
                     "symbols": symbols if isinstance(symbols, list) else [], "source": source, "unverified": feed and not r.verified})
    return news_part(rows, want)


__all__ = ["results_part", "results_read", "news_part", "news_read", "NOT_A_COMPANY", "NO_RESULTS", "NO_NEWS"]
