"""Tools the travel agents can use. Each returns plain text for the agent's own context.

- calendar: the owner's real calendar (iCal file or URL), read-only.
- web_search: OpenAI Responses API web search (live, with sources).
- browse: a real Notte cloud browser, read-only. Every step is proposed first (dry run) and anything that
  looks like reserving, booking or paying is refused before it runs.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from .. import llm
from ..config import get_settings

log = logging.getLogger("continuum.travel.tools")

# ------------------------------------------------------------------ calendar


def _tz() -> ZoneInfo:
    return ZoneInfo(get_settings().continuum_tz)


def today() -> dt.date:
    return dt.datetime.now(_tz()).date()


async def _ics_text() -> str:
    src = get_settings().continuum_calendar_ics.strip()
    if not src:
        raise LookupError("No calendar configured (CONTINUUM_CALENDAR_ICS).")
    if src.startswith("https://"):
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(src)
            resp.raise_for_status()
            return resp.text
    return Path(src).expanduser().read_text(encoding="utf-8", errors="replace")


def _parse_dt(params: str, value: str) -> tuple[dt.datetime, bool]:
    """Returns (local datetime, all_day)."""
    tz = _tz()
    if "VALUE=DATE" in params and "T" not in value:
        d = dt.datetime.strptime(value[:8], "%Y%m%d")
        return d.replace(tzinfo=tz), True
    if value.endswith("Z"):
        return dt.datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.UTC).astimezone(tz), False
    m = re.search(r"TZID=([^;:]+)", params)
    zone = ZoneInfo(m.group(1)) if m else tz
    return dt.datetime.strptime(value[:15], "%Y%m%dT%H%M%S").replace(tzinfo=zone).astimezone(tz), False


def parse_events(ics: str) -> list[dict]:
    raw = re.sub(r"\r?\n[ \t]", "", ics.replace("\r\n", "\n"))
    events = []
    for block in re.findall(r"BEGIN:VEVENT\n(.*?)END:VEVENT", raw, re.DOTALL):
        start = re.search(r"^DTSTART([^:]*):(\S+)", block, re.MULTILINE)
        if not start:
            continue
        end = re.search(r"^DTEND([^:]*):(\S+)", block, re.MULTILINE)
        summary = re.search(r"^SUMMARY[^:]*:(.*)$", block, re.MULTILINE)
        s, all_day = _parse_dt(start.group(1), start.group(2))
        if end:
            e, _ = _parse_dt(end.group(1), end.group(2))
        else:
            e = s + (dt.timedelta(days=1) if all_day else dt.timedelta(hours=1))
        events.append(
            {"start": s, "end": e, "all_day": all_day, "title": (summary.group(1).strip() if summary else "Busy")[:60]}
        )
    return events


async def calendar_free_days(start: str, end: str) -> str:
    """Per-day view of the owner's calendar between start and end (inclusive)."""
    d0, d1 = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    if (d1 - d0).days > 31:
        d1 = d0 + dt.timedelta(days=31)
    events = parse_events(await _ics_text())
    tz = _tz()
    lines, free = [], []
    day = d0
    while day <= d1:
        day_start = dt.datetime.combine(day, dt.time(7, 0), tz)
        day_end = dt.datetime.combine(day, dt.time(21, 0), tz)
        busy = [ev for ev in events if ev["start"] < day_end and ev["end"] > day_start]
        label = day.strftime("%a %Y-%m-%d")
        if busy:
            blocks = ", ".join(
                ("all day" if ev["all_day"] else f"{ev['start']:%H:%M}-{ev['end']:%H:%M}") + f" {ev['title']}"
                for ev in busy
            )
            lines.append(f"{label}: busy ({blocks})")
        else:
            free.append(day.isoformat())
            lines.append(f"{label}: free 07:00-21:00")
        day += dt.timedelta(days=1)
    return "\n".join(lines) + f"\nFREE_DAYS={free}"


# ------------------------------------------------------------------ web search


async def web_search(query: str, metrics=None) -> str:
    resp = await llm.client().responses.create(
        model=llm.model_for("smart"),
        tools=[{"type": "web_search"}],
        input=(
            "Answer for a travel planner. Be specific (numbers, dates, prices, names) and include source URLs. "
            f"Query: {query}"
        ),
    )
    if metrics is not None:
        metrics.llm_calls += 1
    return (resp.output_text or "")[:3500]


# ------------------------------------------------------------------ browse (Notte, read-only)

_WRITE = re.compile(
    r"\b(reserve|reservation|book(ing)? now|complete (booking|reservation)|confirm|pay|payment|purchase|"
    r"checkout|check out|place order|submit order|buy)\b",
    re.IGNORECASE,
)


def _browse_sync(url: str, task: str, extract: str, max_steps: int) -> dict:
    from notte_sdk import NotteClient

    client = NotteClient(api_key=get_settings().notte_api_key, max_retries=0)
    steps: list[str] = []
    blocked = None
    with client.Session(idle_timeout_minutes=5, max_duration_minutes=12) as session:
        viewer = None
        try:
            viewer = session.status().viewer_url
        except Exception:  # noqa: BLE001
            pass
        session.execute(type="goto", url=url)
        instruction = (
            f"{task}. Read-only: search and view results only. Never reserve, book, pay, check out or "
            "enter personal or payment details."
        )
        for _ in range(max_steps):
            proposal = session.act(instruction, dry_run=True, raise_on_failure=False)
            if proposal.status != "proposed" or proposal.action is None:
                steps.append(f"stop: {proposal.status}")
                break
            described = proposal.action.model_dump_json(exclude_none=True)[:400]
            if _WRITE.search(described):
                blocked = described
                steps.append("GATE: refused a write-like action")
                break
            session.execute(proposal.action)
            steps.append(described)
        scraped = session.scrape(instructions=extract)
    text = getattr(scraped, "markdown", None) or getattr(scraped, "data", None) or scraped
    return {"steps": steps, "blocked": blocked, "text": str(text)[:3500], "viewer": viewer}


async def browse(url: str, task: str, extract: str, *, hints: list[str] | None = None, max_steps: int = 14) -> dict:
    if not get_settings().continuum_travel_browse or not get_settings().notte_api_key:
        raise LookupError("The browser tool is disabled; use web_search instead.")
    if not url.startswith("https://"):
        url = "https://" + url.removeprefix("http://")
    if hints:
        task = task + ". Steps that worked last time on this site: " + "; ".join(hints[:8])
    return await asyncio.wait_for(asyncio.to_thread(_browse_sync, url, task, extract, max_steps), timeout=300)
