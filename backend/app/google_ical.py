from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Occupancy, Professional

WEEKDAY_MAP = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
SYNC_INTERVAL = timedelta(minutes=5)
MAX_ICS_BYTES = 2_000_000


@dataclass(frozen=True)
class ExternalEvent:
    external_uid: str
    starts_at: datetime
    ends_at: datetime
    summary: str


def is_valid_google_ical_url(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname == "calendar.google.com"
        and parsed.path.startswith("/calendar/ical/")
        and parsed.path.endswith(".ics")
    )


def _unfold(text: str) -> list[str]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"\n[ \t]", "", normalized).split("\n")


def _parse_zone(tzid: str | None, fallback: ZoneInfo) -> ZoneInfo:
    if not tzid:
        return fallback
    try:
        return ZoneInfo(tzid)
    except (ZoneInfoNotFoundError, ValueError):
        return fallback


def _parse_ics_datetime(raw_key: str, raw_val: str, fallback_zone: ZoneInfo) -> datetime | None:
    params = {}
    for part in raw_key.split(";")[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            params[k.upper()] = v.strip('"')
    val = raw_val.strip()
    if params.get("VALUE") == "DATE" or (len(val) == 8 and val.isdigit()):
        try:
            d = date(int(val[:4]), int(val[4:6]), int(val[6:8]))
            return datetime.combine(d, time.min, fallback_zone).astimezone(UTC)
        except ValueError:
            return None
    match = re.fullmatch(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})(Z?)", val)
    if not match:
        return None
    year, month, day, hour, minute, second, zulu = match.groups()
    zone = UTC if zulu else _parse_zone(params.get("TZID"), fallback_zone)
    try:
        return datetime(
            int(year), int(month), int(day), int(hour), int(minute), int(second), tzinfo=zone
        ).astimezone(UTC)
    except ValueError:
        return None


def _parse_duration(raw: str) -> timedelta | None:
    match = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", raw.strip())
    if not match:
        return None
    days, hours, minutes, seconds = (int(x or 0) for x in match.groups())
    delta = timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds)
    return delta if delta > timedelta(0) else None


def _expand_rrule(
    start: datetime,
    duration: timedelta,
    rrule: str,
    exdates: set[datetime],
    window_start: datetime,
    window_end: datetime,
) -> list[tuple[datetime, datetime]]:
    parts = dict(item.split("=", 1) for item in rrule.split(";") if "=" in item)
    freq = parts.get("FREQ")
    if freq not in ("DAILY", "WEEKLY"):
        return [(start, start + duration)] if start + duration > window_start and start < window_end else []
    interval = max(1, int(parts.get("INTERVAL", "1")))
    count = int(parts["COUNT"]) if parts.get("COUNT", "").isdigit() else None
    until = None
    if "UNTIL" in parts:
        until = _parse_ics_datetime("UNTIL", parts["UNTIL"], UTC)
    byday = [WEEKDAY_MAP[d] for d in parts.get("BYDAY", "").split(",") if d in WEEKDAY_MAP]

    occurrences: list[tuple[datetime, datetime]] = []
    emitted = 0
    if freq == "DAILY":
        cur = start
        while cur < window_end and (until is None or cur <= until):
            if count is not None and emitted >= count:
                break
            emitted += 1
            if cur not in exdates and cur + duration > window_start:
                occurrences.append((cur, cur + duration))
            cur += timedelta(days=interval)
        return occurrences

    target_weekdays = sorted(set(byday)) if byday else [start.weekday()]
    week_monday = start - timedelta(days=start.weekday())
    while week_monday < window_end and (until is None or week_monday <= until):
        for wd in target_weekdays:
            cur = week_monday + timedelta(days=wd)
            if cur < start:
                continue
            if until is not None and cur > until:
                return occurrences
            if count is not None and emitted >= count:
                return occurrences
            emitted += 1
            if cur not in exdates and cur + duration > window_start and cur < window_end:
                occurrences.append((cur, cur + duration))
        week_monday += timedelta(weeks=interval)
    return occurrences


def parse_ics_events(
    ics_text: str,
    timezone_name: str,
    window_start: datetime,
    window_end: datetime,
) -> list[ExternalEvent]:
    fallback_zone = _parse_zone(timezone_name, UTC)
    events: list[ExternalEvent] = []
    current: dict[str, list[tuple[str, str]]] | None = None

    for line in _unfold(ics_text):
        if line == "BEGIN:VEVENT":
            current = {}
            continue
        if line == "END:VEVENT":
            if current is not None:
                events.extend(_build_events(current, fallback_zone, window_start, window_end))
            current = None
            continue
        if current is not None and ":" in line:
            raw_key, raw_val = line.split(":", 1)
            prop = raw_key.split(";", 1)[0].upper()
            current.setdefault(prop, []).append((raw_key, raw_val))
    return events


def _build_events(
    props: dict[str, list[tuple[str, str]]],
    fallback_zone: ZoneInfo,
    window_start: datetime,
    window_end: datetime,
) -> list[ExternalEvent]:
    status = props.get("STATUS", [("", "")])[0][1].strip().upper()
    transp = props.get("TRANSP", [("", "")])[0][1].strip().upper()
    if status == "CANCELLED" or transp == "TRANSPARENT":
        return []
    uid_list = props.get("UID")
    dtstart_list = props.get("DTSTART")
    if not uid_list or not dtstart_list:
        return []
    uid = uid_list[0][1].strip()[:180]
    starts_at = _parse_ics_datetime(dtstart_list[0][0], dtstart_list[0][1], fallback_zone)
    if starts_at is None:
        return []
    ends_at = None
    if "DTEND" in props:
        ends_at = _parse_ics_datetime(props["DTEND"][0][0], props["DTEND"][0][1], fallback_zone)
    elif "DURATION" in props:
        delta = _parse_duration(props["DURATION"][0][1])
        if delta:
            ends_at = starts_at + delta
    if ends_at is None or ends_at <= starts_at:
        ends_at = starts_at + timedelta(hours=1)
    duration = ends_at - starts_at

    raw_summary = props.get("SUMMARY", [("", "")])[0][1].strip()
    summary_text = raw_summary.replace("\\,", ",").replace("\\;", ";").replace("\\n", " ").strip()
    label = f"Google Agenda: {summary_text}"[:120] if summary_text else "Google Agenda"

    exdates: set[datetime] = set()
    for raw_key, raw_val in props.get("EXDATE", []):
        for item in raw_val.split(","):
            parsed = _parse_ics_datetime(raw_key, item, fallback_zone)
            if parsed:
                exdates.add(parsed)

    if "RRULE" in props:
        spans = _expand_rrule(
            starts_at, duration, props["RRULE"][0][1].strip(), exdates, window_start, window_end
        )
    else:
        spans = (
            [(starts_at, ends_at)]
            if ends_at > window_start and starts_at < window_end and starts_at not in exdates
            else []
        )

    return [
        ExternalEvent(
            external_uid=f"gcal:{uid}:{int(s.timestamp())}"[:255],
            starts_at=s,
            ends_at=e,
            summary=label,
        )
        for s, e in spans
    ]


def sync_google_calendar(session: Session, tenant: Professional) -> dict[str, int]:
    if not tenant.google_ical_url or not is_valid_google_ical_url(tenant.google_ical_url):
        return {"synced": 0, "skipped_conflicts": 0}
    response = httpx.get(tenant.google_ical_url, timeout=5.0, follow_redirects=False)
    response.raise_for_status()
    ics_text = response.text[:MAX_ICS_BYTES]
    now = datetime.now(UTC)
    window_start = now - timedelta(days=1)
    window_end = now + timedelta(days=90)
    events = parse_ics_events(ics_text, tenant.timezone, window_start, window_end)

    desired = {ev.external_uid: ev for ev in events}
    existing = session.scalars(
        select(Occupancy).where(
            Occupancy.tenant_id == tenant.id,
            Occupancy.external_uid.is_not(None),
            Occupancy.cancelled.is_(False),
        )
    ).all()

    active_uids: set[str] = set()
    for row in existing:
        ev = desired.get(row.external_uid)
        if ev and row.starts_at == ev.starts_at and row.ends_at == ev.ends_at:
            row.external_summary = ev.summary
            active_uids.add(row.external_uid)
        else:
            row.cancelled = True

    session.flush()
    synced = len(active_uids)
    skipped = 0
    for uid, ev in desired.items():
        if uid in active_uids:
            continue
        try:
            with session.begin_nested():
                session.add(
                    Occupancy(
                        tenant_id=tenant.id,
                        starts_at=ev.starts_at,
                        ends_at=ev.ends_at,
                        kind="block",
                        cancelled=False,
                        status="confirmed",
                        source="google",
                        external_uid=ev.external_uid,
                        external_summary=ev.summary,
                    )
                )
                session.flush()
            synced += 1
        except IntegrityError:
            skipped += 1

    tenant.google_ical_synced_at = now
    session.flush()
    return {"synced": synced, "skipped_conflicts": skipped}


def maybe_sync_google_calendar(session: Session, tenant: Professional) -> None:
    if not tenant.google_ical_url:
        return
    now = datetime.now(UTC)
    if tenant.google_ical_synced_at and now - tenant.google_ical_synced_at < SYNC_INTERVAL:
        return
    try:
        sync_google_calendar(session, tenant)
    except (httpx.HTTPError, ValueError) as exc:
        # Never block availability or agenda listing if Google is unreachable.
        logging.getLogger(__name__).warning("Google iCal sync skipped: %s", type(exc).__name__)
