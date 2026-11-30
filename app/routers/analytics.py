"""Anonymous visit tracking and the admin analytics report (visitors, sessions, sign-ups, campaigns)."""
import re
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..models import SiteVisit, User
from ..security import admin_user

router = APIRouter(tags=["analytics"])
BOT = re.compile(r"bot|crawl|spider|slurp|preview|headless|lighthouse|monitor", re.I)
_recent: dict[str, list[float]] = {}  # per-process flood guard: at most 30 hits a minute per visitor


class VisitIn(BaseModel):
    visitor_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    session_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    path: str = Field(max_length=200)
    source: str | None = Field(default=None, max_length=80)
    medium: str | None = Field(default=None, max_length=80)
    campaign: str | None = Field(default=None, max_length=120)
    referrer: str | None = Field(default=None, max_length=120)


def clean(value: str | None, limit: int = 80) -> str | None:
    value = (value or "").strip().lower()[:limit]
    return value or None


@router.post("/track", status_code=204)
async def track(data: VisitIn, request: Request, db: AsyncSession = Depends(get_db)):
    """Record one page view. No account, IP address or device details are stored."""
    if request.headers.get("dnt") == "1" or BOT.search(request.headers.get("user-agent", "")):
        return Response(status_code=204)
    now = time.time()
    hits = [t for t in _recent.get(data.visitor_id, []) if now - t < 60]
    if len(hits) >= 30:
        return Response(status_code=204)
    hits.append(now)
    if len(_recent) > 5000:
        _recent.clear()
    _recent[data.visitor_id] = hits
    db.add(SiteVisit(
        visitor_id=data.visitor_id, session_id=data.session_id, path=data.path.split("?")[0][:200],
        source=clean(data.source) or "direct", medium=clean(data.medium) or "none",
        campaign=clean(data.campaign, 120), referrer=clean(data.referrer, 120),
    ))
    await db.commit()
    return Response(status_code=204)


@router.get("/admin/analytics")
async def analytics(
    days: int = Query(30, ge=1, le=365), source: str | None = None, campaign: str | None = None,
    _: User = Depends(admin_user), db: AsyncSession = Depends(get_db),
):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    v = SiteVisit
    visit_where = [v.created_at >= since]
    user_where = [User.created_at >= since]
    if source:
        visit_where.append(v.source == source.lower()); user_where.append(User.signup_source == source.lower())
    if campaign:
        visit_where.append(v.campaign == campaign.lower()); user_where.append(User.signup_campaign == campaign.lower())

    page_views = await db.scalar(select(func.count(v.id)).where(*visit_where)) or 0
    visitors = await db.scalar(select(func.count(func.distinct(v.visitor_id))).where(*visit_where)) or 0
    sessions = await db.scalar(select(func.count(func.distinct(v.session_id))).where(*visit_where)) or 0
    first_seen = select(v.visitor_id, func.min(v.created_at).label("first")).group_by(v.visitor_id).subquery()
    new_visitors = await db.scalar(
        select(func.count(func.distinct(v.visitor_id))).join(first_seen, first_seen.c.visitor_id == v.visitor_id)
        .where(*visit_where, first_seen.c.first >= since)
    ) or 0

    day = func.date_trunc("day", v.created_at)
    series = {str(d.date()): {"date": str(d.date()), "visitors": a, "sessions": b, "page_views": c, "signups": 0}
              for d, a, b, c in (await db.execute(
                  select(day, func.count(func.distinct(v.visitor_id)), func.count(func.distinct(v.session_id)), func.count(v.id))
                  .where(*visit_where).group_by(day).order_by(day))).all()}
    user_day = func.date_trunc("day", User.created_at)
    for d, n in (await db.execute(select(user_day, func.count(User.id)).where(*user_where).group_by(user_day))).all():
        series.setdefault(str(d.date()), {"date": str(d.date()), "visitors": 0, "sessions": 0, "page_views": 0, "signups": 0})["signups"] = n

    signups_by_key = {(s or "direct", m or "none", c or ""): n for s, m, c, n in (await db.execute(
        select(User.signup_source, User.signup_medium, User.signup_campaign, func.count(User.id))
        .where(*user_where).group_by(User.signup_source, User.signup_medium, User.signup_campaign))).all()}
    sources = []
    seen = set()
    for s, m, c, vis, ses in (await db.execute(
        select(v.source, v.medium, v.campaign, func.count(func.distinct(v.visitor_id)), func.count(func.distinct(v.session_id)))
        .where(*visit_where).group_by(v.source, v.medium, v.campaign)
        .order_by(func.count(func.distinct(v.visitor_id)).desc()).limit(50))).all():
        key = (s, m, c or ""); seen.add(key)
        signups = signups_by_key.get(key, 0)
        sources.append({"source": s, "medium": m, "campaign": c or "", "visitors": vis, "sessions": ses, "signups": signups,
                        "conversion": round(min(signups / vis, 1) * 100, 1) if vis else 0})
    for (s, m, c), n in signups_by_key.items():
        if (s, m, c) not in seen:
            sources.append({"source": s, "medium": m, "campaign": c, "visitors": 0, "sessions": 0, "signups": n, "conversion": 0})

    signups_total = await db.scalar(select(func.count(User.id)).where(*user_where)) or 0
    verified = await db.scalar(select(func.count(User.id)).where(*user_where, User.is_email_verified.is_(True))) or 0
    registered_visitors = await db.scalar(
        select(func.count(func.distinct(User.signup_visitor_id))).where(*user_where, User.signup_visitor_id.is_not(None))) or 0
    return {
        "days": days,
        "totals": {"page_views": page_views, "visitors": visitors, "sessions": sessions, "new_visitors": new_visitors,
                   "returning_visitors": max(visitors - new_visitors, 0)},
        "registrations": {"total": signups_total, "verified": verified, "tracked": registered_visitors,
                          "visitors_not_registered": max(visitors - registered_visitors, 0),
                          "conversion": round(min(registered_visitors / visitors, 1) * 100, 1) if visitors else 0},
        "daily": [series[k] for k in sorted(series)],
        "sources": sources,
    }