"""
basecamp_client.py — Basecamp Classic (BCX / v2) API wrapper for Virtual TPM.

This account uses Basecamp Classic (product=bcx), not Basecamp 3.
API reference: https://github.com/basecamp/bcx-api

Base URL:  https://basecamp.com/{account_id}/api/v1
Auth:      OAuth2 Bearer token
Key paths:
  GET /people/me.json                                      → current user
  GET /projects.json                                       → all projects
  GET /projects/{id}/todolists.json                        → todo lists in project
  GET /projects/{id}/todolists/{todolist_id}/todos.json    → todos in list

Fetches to-do items assigned to the authenticated user across all projects,
filtered to items due within 14 days (or with no due date).

Rate limits: 50 requests / 10 seconds.
"""

import os
import logging
import time
from datetime import date, timedelta

import requests

logger = logging.getLogger(__name__)

BCX_API_BASE = "https://basecamp.com"

# ---------------------------------------------------------------------------
# Rate limiting (50 req / 10 sec)
# ---------------------------------------------------------------------------

_REQUEST_TIMES: list[float] = []
_RATE_LIMIT_REQUESTS = 50
_RATE_LIMIT_WINDOW = 10.0


def _rate_limit() -> None:
    """Block until it is safe to make another Basecamp API request."""
    now = time.monotonic()
    cutoff = now - _RATE_LIMIT_WINDOW
    while _REQUEST_TIMES and _REQUEST_TIMES[0] < cutoff:
        _REQUEST_TIMES.pop(0)

    if len(_REQUEST_TIMES) >= _RATE_LIMIT_REQUESTS:
        sleep_for = _RATE_LIMIT_WINDOW - (now - _REQUEST_TIMES[0]) + 0.05
        if sleep_for > 0:
            logger.debug("Basecamp rate limit: sleeping %.2fs", sleep_for)
            time.sleep(sleep_for)

    _REQUEST_TIMES.append(time.monotonic())


# ---------------------------------------------------------------------------
# Internal HTTP helpers
# ---------------------------------------------------------------------------

def _headers() -> dict:
    return {
        "Authorization": f"Bearer {os.getenv('BASECAMP_ACCESS_TOKEN')}",
        "User-Agent": os.getenv("BASECAMP_USER_AGENT", "VirtualTPM"),
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _base() -> str:
    account_id = os.getenv("BASECAMP_ACCOUNT_ID")
    return f"{BCX_API_BASE}/{account_id}/api/v1"


def _get(url: str) -> dict | list:
    _rate_limit()
    r = requests.get(url, headers=_headers())
    r.raise_for_status()
    return r.json()


def _get_paginated(url: str) -> list:
    """GET with Link-header pagination."""
    results = []
    next_url: str | None = url
    while next_url:
        _rate_limit()
        r = requests.get(next_url, headers=_headers())
        r.raise_for_status()
        data = r.json()
        if isinstance(data, list):
            results.extend(data)
        else:
            results.append(data)
        next_url = None
        for part in r.headers.get("Link", "").split(","):
            part = part.strip()
            if 'rel="next"' in part:
                next_url = part.split(";")[0].strip().strip("<>")
                break
    return results


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def print_people() -> None:
    """
    Print all people in the account with their IDs.

    Run once to find BASECAMP_PERSON_ID:
        python3 -c "import basecamp_client; basecamp_client.print_people()"
    """
    try:
        people = _get_paginated(f"{_base()}/people.json")
        print(f"{'ID':<12} {'Name':<30} Email")
        print("-" * 70)
        for p in people:
            print(f"{p.get('id', ''):<12} {p.get('name', ''):<30} {p.get('email_address', '')}")
    except Exception as exc:
        print(f"Failed to fetch people: {exc}")


def _get_my_person_id() -> int | None:
    """
    Return the authenticated user's person ID.

    Uses BASECAMP_PERSON_ID env var if set (preferred — avoids an extra
    API call on every run). Falls back to GET /people/me.json.
    """
    from_env = os.getenv("BASECAMP_PERSON_ID")
    if from_env:
        return int(from_env)

    try:
        me = _get(f"{_base()}/people/me.json")
        person_id = me.get("id")
        if person_id:
            logger.info(
                "Basecamp: resolved person ID %s from /people/me.json — "
                "set BASECAMP_PERSON_ID=%s in .env to skip this call",
                person_id, person_id
            )
            return int(person_id)
    except Exception as exc:
        logger.error("Basecamp: failed to get current person: %s", exc)

    return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_my_todos() -> list[dict]:
    """
    Fetch all to-do items assigned to the authenticated user across all
    active Basecamp projects, filtered to items due within 14 days or
    with no due date.

    Returns a list of dicts:
        { id, title, due_on, project_name, url, overdue }

    BCX API traversal:
      1. /people/me.json or BASECAMP_PERSON_ID  → my person ID
      2. /projects.json                          → active projects
      3. /projects/{id}/todolists.json           → todo lists
      4. /projects/{id}/todolists/{id}/todos.json → todos assigned to me
    """
    today = date.today()
    cutoff = today + timedelta(days=14)

    my_person_id = _get_my_person_id()
    if not my_person_id:
        logger.error("Basecamp: cannot determine person ID — skipping todos")
        return []

    try:
        projects = _get_paginated(f"{_base()}/projects.json")
    except Exception as exc:
        logger.error("Basecamp: failed to fetch projects: %s", exc)
        return []

    todos: list[dict] = []

    for project in projects:
        if project.get("archived") or project.get("trashed"):
            continue

        project_id = project["id"]
        project_name = project.get("name", "Unknown project")

        try:
            todolists = _get_paginated(f"{_base()}/projects/{project_id}/todolists.json")
        except Exception as exc:
            logger.warning("Basecamp: failed to fetch todolists for project %s: %s",
                           project_id, exc)
            continue

        for tl in todolists:
            tl_id = tl.get("id")
            if not tl_id:
                continue

            try:
                raw_todos = _get_paginated(
                    f"{_base()}/projects/{project_id}/todolists/{tl_id}/todos.json"
                )
            except Exception as exc:
                logger.warning("Basecamp: failed to fetch todos for list %s in project %s: %s",
                               tl_id, project_id, exc)
                continue

            for todo in raw_todos:
                if todo.get("completed"):
                    continue

                # BCX assignee is a single field, not a list
                assignee_id = todo.get("assignee", {})
                if isinstance(assignee_id, dict):
                    assignee_id = assignee_id.get("id")

                if assignee_id != my_person_id:
                    continue

                due_on_str = todo.get("due_at")  # BCX uses due_at
                overdue = False

                if due_on_str:
                    try:
                        due_on = date.fromisoformat(due_on_str[:10])
                        overdue = due_on < today
                        if due_on > cutoff:
                            continue
                    except ValueError:
                        pass

                todos.append({
                    "id": todo.get("id"),
                    "title": todo.get("content", ""),
                    "due_on": due_on_str[:10] if due_on_str else None,
                    "project_name": project_name,
                    "url": todo.get("app_url", ""),
                    "overdue": overdue,
                })

    return todos
