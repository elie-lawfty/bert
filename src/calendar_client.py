"""
calendar_client.py — Google Calendar API wrapper for Virtual TPM.

Provides:
  - get_todays_events()     : list of today's calendar events
  - get_tomorrows_events()  : list of tomorrow's calendar events
  - estimate_focus_time()   : calculate available deep-work hours given meetings
  - get_meeting_notes()     : attempt to retrieve notes from an event

Auth uses OAuth2 with credentials.json from Google Cloud Console.
Token is persisted to token.json for automatic refresh on subsequent runs.

Required scope: https://www.googleapis.com/auth/calendar.readonly
"""

import os
import logging
from datetime import date, datetime, timedelta, timezone

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]

# Working day assumptions for focus time calculation
WORKING_HOURS_PER_DAY = 8.0
MEETING_BUFFER_MINUTES = 30  # transition/prep time added per meeting


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

def _get_credentials() -> Credentials:
    """
    Load OAuth2 credentials from token.json if available; otherwise run the
    browser-based OAuth flow using credentials.json and save the resulting token.

    Handles automatic token refresh when the token is expired.
    """
    creds_path = os.getenv("GOOGLE_CALENDAR_CREDENTIALS_JSON", "credentials.json")
    token_path = os.getenv("GOOGLE_CALENDAR_TOKEN_JSON", "token.json")

    creds = None
    if os.path.exists(token_path):
        creds = Credentials.from_authorized_user_file(token_path, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(creds_path, SCOPES)
            creds = flow.run_local_server(port=0)
        with open(token_path, "w") as f:
            f.write(creds.to_json())

    return creds


def _get_service():
    """Return an authenticated Google Calendar API service object."""
    creds = _get_credentials()
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _day_bounds_local(target_date: date) -> tuple[str, str]:
    """
    Return RFC 3339 strings for midnight-to-midnight of `target_date` in the
    local system timezone.

    Google Calendar's timeMin/timeMax parameters accept RFC 3339 with offset,
    so we include the local UTC offset rather than converting to UTC. This
    ensures "today" means the calendar day the user actually sees.
    """
    local_tz = datetime.now().astimezone().tzinfo
    start = datetime(target_date.year, target_date.month, target_date.day,
                     tzinfo=local_tz)
    end = start + timedelta(days=1)
    return start.isoformat(), end.isoformat()


def _parse_event(event: dict) -> dict:
    """
    Convert a Google Calendar API event resource to a flat dict used by
    the dashboard and orchestrator.

    All-day events (no dateTime field) are flagged with all_day=True and
    duration_minutes=0 so estimate_focus_time() can skip them — they are
    date reminders or OOO blocks, not actual time-blocking meetings.

    Returns:
        {
          title: str,
          start: str (ISO),
          end: str (ISO),
          duration_minutes: int,
          all_day: bool,
          meeting_id: str,
          has_notes: bool,
        }
    """
    start_raw = event.get("start", {})
    end_raw = event.get("end", {})

    # dateTime is present for timed events; date-only means all-day
    start_str = start_raw.get("dateTime") or start_raw.get("date", "")
    end_str = end_raw.get("dateTime") or end_raw.get("date", "")
    all_day = "dateTime" not in start_raw

    if all_day:
        duration_minutes = 0
    else:
        try:
            start_dt = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
            end_dt = datetime.fromisoformat(end_str.replace("Z", "+00:00"))
            duration_minutes = int((end_dt - start_dt).total_seconds() / 60)
        except (ValueError, TypeError):
            duration_minutes = 0

    description = event.get("description") or ""
    attachments = event.get("attachments") or []
    has_notes = bool(description.strip()) or bool(attachments)

    # Extract attendees excluding self (Elie)
    attendees = [
        a.get("displayName") or a.get("email", "")
        for a in (event.get("attendees") or [])
        if not a.get("self") and a.get("responseStatus") != "declined"
    ]

    return {
        "title": event.get("summary", "(No title)"),
        "start": start_str,
        "end": end_str,
        "duration_minutes": duration_minutes,
        "all_day": all_day,
        "meeting_id": event.get("id", ""),
        "has_notes": has_notes,
        "attendees": attendees,
    }


def _is_declined(event: dict) -> bool:
    """
    Return True if the authenticated user declined this event.

    Checks the attendees list for an entry with self=True and
    responseStatus="declined". Events with no attendees list (single-person
    events) are never declined.
    """
    for attendee in event.get("attendees") or []:
        if attendee.get("self") and attendee.get("responseStatus") == "declined":
            return True
    return False


def _fetch_events_for_date(target_date: date) -> list[dict]:
    """
    Fetch all calendar events for `target_date`, excluding declined and
    all-day events that don't represent actual meetings.

    Returns a list of parsed event dicts sorted by start time.
    """
    service = _get_service()
    calendar_id = os.getenv("GOOGLE_CALENDAR_ID", "primary")
    time_min, time_max = _day_bounds_local(target_date)

    try:
        result = service.events().list(
            calendarId=calendar_id,
            timeMin=time_min,
            timeMax=time_max,
            singleEvents=True,
            orderBy="startTime",
        ).execute()
        events = result.get("items", [])
        return [
            _parse_event(e) for e in events
            if not _is_declined(e)
        ]
    except Exception as exc:
        logger.error("Failed to fetch calendar events for %s: %s", target_date, exc)
        raise


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_todays_events() -> list[dict]:
    """
    Return a list of today's calendar events.

    Each event dict: { title, start, end, duration_minutes, meeting_id, has_notes }
    """
    return _fetch_events_for_date(date.today())


def get_tomorrows_events() -> list[dict]:
    """
    Return a list of tomorrow's calendar events.

    Each event dict: { title, start, end, duration_minutes, meeting_id, has_notes }
    """
    return _fetch_events_for_date(date.today() + timedelta(days=1))


def estimate_focus_time(events: list[dict]) -> float:
    """
    Estimate available deep-work hours given a list of meeting events.

    Formula: 8 working hours
             - total timed-meeting duration (hours)
             - 30-minute buffer per timed meeting (transition + prep)
    All-day events (holidays, OOO, date reminders) are excluded — they
    don't block calendar time in the same way.
    Returns a float >= 0.
    """
    timed = [e for e in events if not e.get("all_day")]
    total_meeting_minutes = sum(e.get("duration_minutes", 0) for e in timed)
    buffer_minutes = len(timed) * MEETING_BUFFER_MINUTES
    focus_minutes = (WORKING_HOURS_PER_DAY * 60) - total_meeting_minutes - buffer_minutes
    return max(0.0, focus_minutes / 60)


def get_meeting_notes(event_id: str) -> str | None:
    """
    Attempt to retrieve notes for a calendar event.

    Checks the event description field. Returns plain text if available,
    or None if no notes are attached.

    Note: Retrieving content from attached Google Docs requires the Drive API
    scope and is not implemented in the MVP. The has_notes flag signals that
    content may be available.
    """
    service = _get_service()
    calendar_id = os.getenv("GOOGLE_CALENDAR_ID", "primary")

    try:
        event = service.events().get(calendarId=calendar_id, eventId=event_id).execute()
        description = event.get("description", "").strip()
        return description if description else None
    except Exception as exc:
        logger.warning("Could not fetch notes for event %s: %s", event_id, exc)
        return None
