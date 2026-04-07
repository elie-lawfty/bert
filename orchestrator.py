"""
orchestrator.py — Core logic for Virtual TPM.

Three public functions:
  - process_input()         : parse a brain dump and write to Notion
  - generate_morning_brief(): build and cache the morning brief
  - generate_evening_brief(): build and cache the evening brief

Brief results are cached in module-level variables and expire after 4 hours.
"""

import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta

import anthropic

import basecamp_client
import calendar_client
import notion_client
import prompts

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Brief cache
# ---------------------------------------------------------------------------

_morning_brief_cache: dict | None = None
_morning_brief_timestamp: datetime | None = None

_evening_brief_cache: dict | None = None
_evening_brief_timestamp: datetime | None = None

_weekly_review_cache: dict | None = None
_weekly_review_timestamp: datetime | None = None

_overview_cache: dict | None = None
_overview_timestamp: datetime | None = None

CACHE_TTL_HOURS = 4

_DISK_CACHE_FILES = {
    "morning": "brief_morning.json",
    "evening": "brief_evening.json",
    "weekly": "brief_weekly.json",
    "overview": "brief_overview.json",
}


def _cache_is_fresh(ts: datetime | None) -> bool:
    """Return True if `ts` is set and within the CACHE_TTL_HOURS window."""
    if ts is None:
        return False
    return datetime.utcnow() - ts < timedelta(hours=CACHE_TTL_HOURS)


def _disk_cache_is_today(ts: datetime | None) -> bool:
    """Return True if `ts` is from today (UTC calendar date)."""
    if ts is None:
        return False
    return ts.date() == datetime.utcnow().date()


def _save_brief_to_disk(name: str, brief: dict, ts: datetime) -> None:
    path = _DISK_CACHE_FILES[name]
    try:
        with open(path, "w") as f:
            json.dump({"brief": brief, "timestamp": ts.isoformat()}, f)
        logger.info("Saved %s brief to disk (%s).", name, path)
    except Exception as exc:
        logger.warning("Could not save %s brief to disk: %s", name, exc)


def _load_brief_from_disk(name: str) -> tuple[dict | None, datetime | None]:
    path = _DISK_CACHE_FILES[name]
    if not os.path.exists(path):
        return None, None
    try:
        with open(path) as f:
            data = json.load(f)
        ts = datetime.fromisoformat(data["timestamp"])
        return data["brief"], ts
    except Exception as exc:
        logger.warning("Could not load %s brief from disk: %s", name, exc)
        return None, None


# ---------------------------------------------------------------------------
# Claude API client
# ---------------------------------------------------------------------------

def _claude_client() -> anthropic.Anthropic:
    """Return an Anthropic client using ANTHROPIC_API_KEY from the environment."""
    return anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))


def _strip_code_fences(text: str) -> str:
    """
    Remove markdown code fences from a Claude response.

    Claude occasionally wraps JSON output in ```json ... ``` even when
    instructed not to. Strip these so json.loads() can parse the result.
    """
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        inner = [line for line in lines if not line.strip().startswith("```")]
        return "\n".join(inner).strip()
    return text


def _call_claude(system: str, messages: list[dict]) -> str:
    """
    Make a single Claude API call and return the text content of the response.

    Args:
        system:   The system prompt string.
        messages: List of {role, content} dicts forming the conversation.

    Returns:
        The assistant's reply as a string.
    """
    client = _claude_client()
    response = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=8192,
        system=system,
        messages=messages,
    )
    stop_reason = response.stop_reason
    if stop_reason == "max_tokens":
        logger.warning("_call_claude: response hit max_tokens limit — output may be truncated")
    return response.content[0].text


# ---------------------------------------------------------------------------
# process_input
# ---------------------------------------------------------------------------

def process_input(
    content: str,
    input_type: str,
    extra_context: str,
    conversation_history: list[dict],
) -> dict:
    """
    Parse a brain dump submission and either ask a clarifying question or
    write extracted items to Notion.

    Args:
        content:              Raw pasted content from the user.
        input_type:           One of: Meeting transcript, Slack thread,
                              Decision / note, Question / unknown, Other.
        extra_context:        Any additional context the user typed.
        conversation_history: List of {role, content} dicts from the current
                              chat session. Used to support back-and-forth
                              clarification without losing context.

    Returns:
        {
          "type":        "items" | "question",
          "message":     str,        # confirmation text or follow-up question
          "items_filed": list,       # populated when type == "items"
        }
    """
    # Fetch project context (best-effort — don't fail if Notion is down)
    try:
        context_page = notion_client.get_context_page()
    except Exception as exc:
        logger.warning("Could not fetch context page: %s", exc)
        context_page = "(Project context unavailable)"

    # Format conversation history for the prompt
    history_text = ""
    for msg in conversation_history:
        role = msg.get("role", "user").capitalize()
        history_text += f"{role}: {msg.get('content', '')}\n"

    # Build the full prompt text
    prompt_text = prompts.PROCESS_INPUT.format(
        SYSTEM_BASE=prompts.SYSTEM_BASE,
        today=datetime.now().strftime("%Y-%m-%d"),
        context_page=context_page,
        conversation_history=history_text or "(none)",
        input_type=input_type,
        extra_context=extra_context or "(none)",
        content=content,
    )

    # Pass only the new message — history is already embedded as text in
    # prompt_text via {conversation_history}. Prepending history as message
    # objects would cause Claude to see every prior turn twice.
    messages = [{"role": "user", "content": prompt_text}]

    raw = _call_claude(prompts.SYSTEM_BASE, messages)
    logger.debug("process_input raw Claude response: %s", raw)
    raw = _strip_code_fences(raw)

    # Determine if Claude returned JSON or a follow-up question.
    # Claude sometimes wraps JSON with a sentence before/after it, so we
    # extract the array by finding the outermost [ ... ] even if there is
    # surrounding prose.
    json_candidate = None
    if "[" in raw:
        start = raw.index("[")
        end = raw.rindex("]") + 1 if "]" in raw else -1
        if end > start:
            json_candidate = raw[start:end]

    if json_candidate:
        try:
            items = json.loads(json_candidate)
        except json.JSONDecodeError as exc:
            logger.error("Claude returned invalid JSON: %s\nRaw: %s", exc, raw)
            return {
                "type": "question",
                "message": "I had trouble parsing the response. Could you try again?",
                "items_filed": [],
            }

        if not items:
            return {
                "type": "items",
                "items": [],
            }

        # Return parsed items for frontend staging review — no Notion writes yet
        return {
            "type": "items",
            "items": items,
        }
    else:
        # Plain string — Claude needs more context
        return {
            "type": "question",
            "message": raw,
            "items_filed": [],
        }


def stream_input(
    content: str,
    input_type: str,
    extra_context: str,
    conversation_history: list[dict],
):
    """
    Streaming variant of process_input. Yields SSE event dicts.

    Yields:
        {"type": "token", "text": str}          — during Claude streaming
        {"type": "done",  "result": dict}        — final result (same shape as process_input)
    """
    try:
        context_page = notion_client.get_context_page()
    except Exception as exc:
        logger.warning("Could not fetch context page: %s", exc)
        context_page = "(Project context unavailable)"

    history_text = ""
    for msg in conversation_history:
        role = msg.get("role", "user").capitalize()
        history_text += f"{role}: {msg.get('content', '')}\n"

    prompt_text = prompts.PROCESS_INPUT.format(
        SYSTEM_BASE=prompts.SYSTEM_BASE,
        today=datetime.now().strftime("%Y-%m-%d"),
        context_page=context_page,
        conversation_history=history_text or "(none)",
        input_type=input_type,
        extra_context=extra_context or "(none)",
        content=content,
    )

    client = _claude_client()
    full_text = ""

    with client.messages.stream(
        model="claude-opus-4-6",
        max_tokens=8192,
        system=prompts.SYSTEM_BASE,
        messages=[{"role": "user", "content": prompt_text}],
    ) as stream:
        for text in stream.text_stream:
            full_text += text
            yield {"type": "token", "text": text}

    raw = _strip_code_fences(full_text)
    logger.debug("stream_input raw Claude response: %s", raw)

    json_candidate = None
    if "[" in raw:
        start = raw.index("[")
        end = raw.rindex("]") + 1 if "]" in raw else -1
        if end > start:
            json_candidate = raw[start:end]

    if json_candidate:
        try:
            items = json.loads(json_candidate)
        except json.JSONDecodeError as exc:
            logger.error("Claude returned invalid JSON: %s\nRaw: %s", exc, raw)
            yield {"type": "done", "result": {
                "type": "question",
                "message": "I had trouble parsing the response. Could you try again?",
                "items_filed": [],
            }}
            return
        yield {"type": "done", "result": {"type": "items", "items": items or []}}
    else:
        yield {"type": "done", "result": {"type": "question", "message": raw, "items_filed": []}}


def _item_meta(entity: str, item: dict) -> dict:
    """Extract display metadata from a Claude-parsed item for the filed summary."""
    if entity == "item":
        return {k: item[k] for k in ("priority", "owner", "due") if item.get(k)}
    if entity == "decision":
        return {k: item[k] for k in ("communicate_to",) if item.get(k)}
    if entity == "conversation":
        return {k: item[k] for k in ("with", "nudge_date") if item.get(k)}
    return {}


def file_items(items: list[dict]) -> list[dict]:
    """Write a confirmed/amended item list to Notion. Returns the filed summary."""
    return _write_items_to_notion(items)


def _write_items_to_notion(items: list[dict]) -> list[dict]:
    """
    Write each item from Claude's JSON output to the appropriate Notion database.

    Skips items whose title already exists in the target database (dedup by
    exact title match) to prevent duplicates when re-parsing the same document.

    Returns a list of dicts describing what was filed or skipped:
        [{ entity, title, notion_id, skipped }]
    """
    filed = []
    for item in items:
        entity = item.get("entity")
        title = item.get("title", "(untitled)")
        try:
            # Dedup check — skip if an exact title match already exists
            if entity == "item":
                existing_id = notion_client.find_duplicate_item(title)
            elif entity == "decision":
                existing_id = notion_client.find_duplicate_decision(title)
            elif entity == "conversation":
                existing_id = notion_client.find_duplicate_conversation(title)
            else:
                logger.warning("Unknown entity type '%s' — skipping", entity)
                continue

            meta = _item_meta(entity, item)

            if existing_id:
                logger.info("Skipping duplicate %s: '%s' (already exists as %s)", entity, title, existing_id)
                filed.append({"entity": entity, "title": title, "notion_id": existing_id, "skipped": True, **meta})
                continue

            if entity == "item":
                notion_id = notion_client.create_item(item)
            elif entity == "decision":
                notion_id = notion_client.create_decision(item)
            else:
                notion_id = notion_client.create_conversation(item)

            filed.append({"entity": entity, "title": title, "notion_id": notion_id, "skipped": False, **meta})
            logger.info("Filed %s: %s (%s)", entity, title, notion_id)
        except Exception as exc:
            logger.error("Failed to write %s '%s' to Notion: %s", entity, title, exc)

    return filed


# ---------------------------------------------------------------------------
# generate_morning_brief
# ---------------------------------------------------------------------------

def generate_morning_brief() -> dict:
    """
    Gather all data sources and ask Claude to generate the morning brief.

    Data is fetched in parallel where possible. The result is stored in
    `_morning_brief_cache` with a timestamp. The cache expires after 4 hours.

    Returns the brief as a dict with the structure defined in MORNING_BRIEF prompt.
    """
    global _morning_brief_cache, _morning_brief_timestamp

    logger.info("Generating morning brief...")

    # Parallel data fetch
    data = {}
    with ThreadPoolExecutor(max_workers=7) as executor:
        futures = {
            executor.submit(notion_client.get_open_items): "open_items",
            executor.submit(notion_client.get_pending_conversations): "pending_conversations",
            executor.submit(notion_client.get_uncommunicated_decisions): "uncommunicated_decisions",
            executor.submit(calendar_client.get_todays_events): "calendar_events",
            executor.submit(basecamp_client.get_my_todos): "basecamp_todos",
            executor.submit(notion_client.get_context_page): "context_page",
            executor.submit(notion_client.get_memory_page): "memory_page",
        }
        for future in as_completed(futures):
            key = futures[future]
            try:
                data[key] = future.result()
            except Exception as exc:
                logger.warning("Morning brief data fetch failed for %s: %s", key, exc)
                data[key] = [] if key not in ("context_page", "memory_page") else "(unavailable)"

    # Estimate focus time
    calendar_events = data.get("calendar_events", [])
    focus_hours = calendar_client.estimate_focus_time(calendar_events)
    focus_time_str = f"{focus_hours:.1f} hrs"

    # Attempt to retrieve notes for today's meetings
    meeting_notes_parts = []
    for event in calendar_events:
        if event.get("has_notes"):
            notes = calendar_client.get_meeting_notes(event["meeting_id"])
            if notes:
                meeting_notes_parts.append(f"[{event['title']}] {notes[:500]}")
    meeting_notes = "\n\n".join(meeting_notes_parts) or "(none)"

    # Build prompt
    now = datetime.now()
    prompt_text = prompts.MORNING_BRIEF.format(
        SYSTEM_BASE=prompts.SYSTEM_BASE,
        date=now.strftime("%Y-%m-%d"),
        day_of_week=now.strftime("%A"),
        context_page=data.get("context_page", ""),
        memory_page=data.get("memory_page", "(unavailable)"),
        calendar_events=json.dumps(calendar_events, indent=2),
        focus_time_estimate=focus_time_str,
        meeting_notes=meeting_notes,
        basecamp_todos=json.dumps(data.get("basecamp_todos", []), indent=2),
        open_items=json.dumps(data.get("open_items", []), indent=2),
        pending_conversations=json.dumps(data.get("pending_conversations", []), indent=2),
        uncommunicated_decisions=json.dumps(data.get("uncommunicated_decisions", []), indent=2),
    )

    raw = _call_claude(prompts.SYSTEM_BASE, [{"role": "user", "content": prompt_text}])
    logger.debug("generate_morning_brief raw Claude response: %s", raw)
    raw = _strip_code_fences(raw)

    try:
        brief = json.loads(raw)
    except json.JSONDecodeError as exc:
        logger.error("Morning brief: Claude returned invalid JSON: %s", exc)
        brief = {"error": "Failed to parse Claude response", "raw": raw}

    _morning_brief_cache = brief
    _morning_brief_timestamp = datetime.utcnow()
    _save_brief_to_disk("morning", brief, _morning_brief_timestamp)
    logger.info("Morning brief generated and cached.")
    return brief


def get_morning_brief(force: bool = False) -> dict | None:
    """
    Return the morning brief if a fresh cache exists, else None.

    Checks memory cache first, then disk cache (valid for the same calendar
    day). Returns None if neither is available — callers should show a
    Generate button rather than auto-triggering a Claude call.

    Args:
        force: If True, regenerate regardless of cache state.
    """
    global _morning_brief_cache, _morning_brief_timestamp

    if force:
        return generate_morning_brief()

    if _cache_is_fresh(_morning_brief_timestamp):
        return _morning_brief_cache

    # Try disk cache — valid for the whole calendar day
    brief, ts = _load_brief_from_disk("morning")
    if brief is not None and _disk_cache_is_today(ts):
        _morning_brief_cache = brief
        _morning_brief_timestamp = ts
        logger.info("Loaded morning brief from disk (generated at %s).", ts)
        return brief

    return None


# ---------------------------------------------------------------------------
# generate_evening_brief
# ---------------------------------------------------------------------------

def generate_evening_brief() -> dict:
    """
    Gather all data sources and ask Claude to generate the evening brief.

    Data is fetched in parallel where possible. The result is stored in
    `_evening_brief_cache` with a timestamp. The cache expires after 4 hours.

    Returns the brief as a dict with the structure defined in EVENING_BRIEF prompt.
    """
    global _evening_brief_cache, _evening_brief_timestamp

    logger.info("Generating evening brief...")

    # Parallel data fetch
    data = {}
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {
            executor.submit(notion_client.get_items_modified_today): "modified_today",
            executor.submit(notion_client.get_open_items): "open_items",
            executor.submit(notion_client.get_pending_conversations): "pending_conversations",
            executor.submit(notion_client.get_uncommunicated_decisions): "uncommunicated_decisions",
            executor.submit(calendar_client.get_tomorrows_events): "tomorrow_calendar",
            executor.submit(basecamp_client.get_my_todos): "basecamp_todos",
            executor.submit(notion_client.get_context_page): "context_page",
            executor.submit(notion_client.get_memory_page): "memory_page",
        }
        for future in as_completed(futures):
            key = futures[future]
            try:
                data[key] = future.result()
            except Exception as exc:
                logger.warning("Evening brief data fetch failed for %s: %s", key, exc)
                data[key] = [] if key not in ("context_page", "memory_page") else "(unavailable)"

    tomorrow_events = data.get("tomorrow_calendar", [])
    tomorrow_focus = calendar_client.estimate_focus_time(tomorrow_events)
    tomorrow_focus_str = f"{tomorrow_focus:.1f} hrs"

    # Filter conversations with overdue nudge dates
    today_str = datetime.now().strftime("%Y-%m-%d")
    all_pending = data.get("pending_conversations", [])
    overdue_nudges = [
        c for c in all_pending
        if c.get("nudge_date") and c["nudge_date"] <= today_str
    ]

    # Build prompt
    prompt_text = prompts.EVENING_BRIEF.format(
        SYSTEM_BASE=prompts.SYSTEM_BASE,
        date=datetime.now().strftime("%Y-%m-%d"),
        context_page=data.get("context_page", ""),
        memory_page=data.get("memory_page", "(unavailable)"),
        modified_today=json.dumps(data.get("modified_today", []), indent=2),
        open_items=json.dumps(data.get("open_items", []), indent=2),
        overdue_nudges=json.dumps(overdue_nudges, indent=2),
        uncommunicated_decisions=json.dumps(data.get("uncommunicated_decisions", []), indent=2),
        tomorrow_calendar=json.dumps(tomorrow_events, indent=2),
        tomorrow_focus_time=tomorrow_focus_str,
        basecamp_todos=json.dumps(data.get("basecamp_todos", []), indent=2),
    )

    raw = _call_claude(prompts.SYSTEM_BASE, [{"role": "user", "content": prompt_text}])
    logger.debug("generate_evening_brief raw Claude response: %s", raw)
    raw = _strip_code_fences(raw)

    try:
        brief = json.loads(raw)
    except json.JSONDecodeError as exc:
        logger.error("Evening brief: Claude returned invalid JSON: %s", exc)
        brief = {"error": "Failed to parse Claude response", "raw": raw}

    _evening_brief_cache = brief
    _evening_brief_timestamp = datetime.utcnow()
    _save_brief_to_disk("evening", brief, _evening_brief_timestamp)
    logger.info("Evening brief generated and cached.")
    return brief


def get_evening_brief(force: bool = False) -> dict | None:
    """
    Return the evening brief if a fresh cache exists, else None.

    Checks memory cache first, then disk cache (valid for the same calendar
    day). Returns None if neither is available.

    Args:
        force: If True, regenerate regardless of cache state.
    """
    global _evening_brief_cache, _evening_brief_timestamp

    if force:
        return generate_evening_brief()

    if _cache_is_fresh(_evening_brief_timestamp):
        return _evening_brief_cache

    brief, ts = _load_brief_from_disk("evening")
    if brief is not None and _disk_cache_is_today(ts):
        _evening_brief_cache = brief
        _evening_brief_timestamp = ts
        logger.info("Loaded evening brief from disk (generated at %s).", ts)
        return brief

    return None


# ---------------------------------------------------------------------------
# generate_weekly_review
# ---------------------------------------------------------------------------

def generate_weekly_review() -> dict:
    """
    Gather Notion data and ask Claude to generate the weekly review.
    Cached to disk as brief_weekly.json, valid for the same calendar day.
    """
    global _weekly_review_cache, _weekly_review_timestamp

    logger.info("Generating weekly review...")

    data = {}
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {
            executor.submit(notion_client.get_open_items): "items",
            executor.submit(notion_client.get_pending_conversations): "conversations",
            executor.submit(notion_client.get_uncommunicated_decisions): "decisions",
            executor.submit(notion_client.get_context_page): "context_page",
            executor.submit(notion_client.get_memory_page): "memory_page",
        }
        for future in as_completed(futures):
            key = futures[future]
            try:
                data[key] = future.result()
            except Exception as exc:
                logger.warning("Weekly review data fetch failed for %s: %s", key, exc)
                data[key] = [] if key not in ("context_page", "memory_page") else "(unavailable)"

    prompt_text = prompts.WEEKLY_REVIEW.format(
        SYSTEM_BASE=prompts.SYSTEM_BASE,
        date=datetime.now().strftime("%Y-%m-%d"),
        context_page=data.get("context_page", ""),
        memory_page=data.get("memory_page", "(unavailable)"),
        items=json.dumps(data.get("items", []), indent=2),
        conversations=json.dumps(data.get("conversations", []), indent=2),
        decisions=json.dumps(data.get("decisions", []), indent=2),
    )

    raw = _call_claude(prompts.SYSTEM_BASE, [{"role": "user", "content": prompt_text}])
    logger.debug("generate_weekly_review raw Claude response: %s", raw)
    raw = _strip_code_fences(raw)

    try:
        review = json.loads(raw)
    except json.JSONDecodeError as exc:
        logger.error("Weekly review: Claude returned invalid JSON: %s", exc)
        review = {"error": "Failed to parse Claude response", "raw": raw}

    _weekly_review_cache = review
    _weekly_review_timestamp = datetime.utcnow()
    _save_brief_to_disk("weekly", review, _weekly_review_timestamp)
    logger.info("Weekly review generated and cached.")
    return review


def get_weekly_review(force: bool = False) -> dict | None:
    """
    Return the weekly review if a fresh cache exists (same calendar day), else None.
    """
    global _weekly_review_cache, _weekly_review_timestamp

    if force:
        return generate_weekly_review()

    if _cache_is_fresh(_weekly_review_timestamp):
        return _weekly_review_cache

    review, ts = _load_brief_from_disk("weekly")
    if review is not None and _disk_cache_is_today(ts):
        _weekly_review_cache = review
        _weekly_review_timestamp = ts
        logger.info("Loaded weekly review from disk (generated at %s).", ts)
        return review

    return None


# ---------------------------------------------------------------------------
# generate_overview
# ---------------------------------------------------------------------------

def _compute_overview_weeks(n: int = 8) -> list[dict]:
    """
    Return n consecutive Mon–Fri week dicts starting from the current or next Monday.

    If today is Mon–Wed, starts from this week's Monday.
    If today is Thu–Sun, starts from next Monday (current week is mostly done).
    """
    from datetime import date as _date
    today = _date.today()
    days_since_monday = today.weekday()          # 0 = Mon, 6 = Sun
    this_monday = today - timedelta(days=days_since_monday)
    start = this_monday if days_since_monday <= 2 else this_monday + timedelta(days=7)

    weeks = []
    monday = start
    for _ in range(n):
        friday = monday + timedelta(days=4)
        if monday.month == friday.month:
            label = f"{monday.strftime('%b %-d')}–{friday.day}"
        else:
            label = f"{monday.strftime('%b %-d')}–{friday.strftime('%b %-d')}"
        weeks.append({"label": label, "start": monday.isoformat(), "end": friday.isoformat()})
        monday += timedelta(days=7)
    return weeks


def generate_overview() -> dict:
    """
    Gather Notion data and ask Claude to group work into scope buckets for
    the roadmap overview. Cached to disk as brief_overview.json, valid for
    the same calendar day.
    """
    global _overview_cache, _overview_timestamp

    logger.info("Generating roadmap overview...")

    weeks = _compute_overview_weeks(8)

    data = {}
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {
            executor.submit(notion_client.get_open_items): "items",
            executor.submit(notion_client.get_pending_conversations): "conversations",
            executor.submit(notion_client.get_uncommunicated_decisions): "decisions",
            executor.submit(notion_client.get_context_page): "context_page",
            executor.submit(notion_client.get_memory_page): "memory_page",
        }
        for future in as_completed(futures):
            key = futures[future]
            try:
                data[key] = future.result()
            except Exception as exc:
                logger.warning("Overview data fetch failed for %s: %s", key, exc)
                data[key] = [] if key not in ("context_page", "memory_page") else "(unavailable)"

    prompt_text = prompts.OVERVIEW.format(
        SYSTEM_BASE=prompts.SYSTEM_BASE,
        date=datetime.now().strftime("%Y-%m-%d"),
        weeks=json.dumps(weeks, indent=2),
        context_page=data.get("context_page", ""),
        memory_page=data.get("memory_page", "(unavailable)"),
        items=json.dumps(data.get("items", []), indent=2),
        conversations=json.dumps(data.get("conversations", []), indent=2),
        decisions=json.dumps(data.get("decisions", []), indent=2),
    )

    raw = _call_claude(prompts.SYSTEM_BASE, [{"role": "user", "content": prompt_text}])
    logger.debug("generate_overview raw Claude response: %s", raw)
    raw = _strip_code_fences(raw)

    try:
        result = json.loads(raw)
    except json.JSONDecodeError as exc:
        logger.error("Overview: Claude returned invalid JSON: %s", exc)
        result = {"error": "Failed to parse Claude response", "raw": raw}

    result["weeks"] = weeks

    _overview_cache = result
    _overview_timestamp = datetime.utcnow()
    _save_brief_to_disk("overview", result, _overview_timestamp)
    logger.info("Roadmap overview generated and cached.")
    return result


def get_overview(force: bool = False) -> dict | None:
    """Return the overview if a fresh cache exists (same calendar day), else None."""
    global _overview_cache, _overview_timestamp

    if force:
        return generate_overview()

    if _cache_is_fresh(_overview_timestamp):
        return _overview_cache

    result, ts = _load_brief_from_disk("overview")
    if result is not None and _disk_cache_is_today(ts):
        _overview_cache = result
        _overview_timestamp = ts
        logger.info("Loaded overview from disk (generated at %s).", ts)
        return result

    return None
