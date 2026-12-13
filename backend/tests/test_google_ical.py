from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from test_postgres import sample_profile

from app.google_ical import is_valid_google_ical_url, parse_ics_events
from app.schemas import ProfileInput


def test_google_ical_url_validation():
    valid = "https://calendar.google.com/calendar/ical/ana%40gmail.com/private-abc/basic.ics"
    assert is_valid_google_ical_url(valid)
    assert not is_valid_google_ical_url("http://127.0.0.1:8000/basic.ics")
    assert not is_valid_google_ical_url("https://evil.example.com/calendar/ical/a/basic.ics")

    base = sample_profile()
    assert ProfileInput(**base, google_ical_url=valid).google_ical_url == valid
    with pytest.raises(ValidationError):
        ProfileInput(**base, google_ical_url="https://example.com/agenda.ics")


def test_parse_ics_events_handles_timezones_all_day_and_rrule():
    ics = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:ev-utc\r\n"
        "DTSTART:20261215T150000Z\r\n"
        "DTEND:20261215T160000Z\r\n"
        "SUMMARY:Dentista\r\n"
        "END:VEVENT\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:ev-tz\r\n"
        "DTSTART;TZID=America/Sao_Paulo:20261216T100000\r\n"
        "DURATION:PT45M\r\n"
        "SUMMARY:Reunião\r\n"
        "END:VEVENT\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:ev-free\r\n"
        "DTSTART:20261215T170000Z\r\n"
        "DTEND:20261215T180000Z\r\n"
        "TRANSP:TRANSPARENT\r\n"
        "SUMMARY:Lembrete livre\r\n"
        "END:VEVENT\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:ev-weekly\r\n"
        "DTSTART:20261214T120000Z\r\n"
        "DTEND:20261214T130000Z\r\n"
        "RRULE:FREQ=WEEKLY;COUNT=3\r\n"
        "EXDATE:20261221T120000Z\r\n"
        "SUMMARY:Curso\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR"
    )
    start = datetime(2026, 12, 13, 0, 0, tzinfo=UTC)
    end = datetime(2027, 1, 10, 0, 0, tzinfo=UTC)
    events = parse_ics_events(ics, "America/Cuiaba", start, end)

    summaries = [e.summary for e in events]
    assert "Google Agenda: Dentista" in summaries
    assert "Google Agenda: Reunião" in summaries
    assert "Google Agenda: Lembrete livre" not in summaries
    # Weekly event had COUNT=3 with 1 EXDATE -> 2 occurrences
    assert summaries.count("Google Agenda: Curso") == 2
