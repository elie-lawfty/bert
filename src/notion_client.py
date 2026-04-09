"""
notion_client.py — Notion API wrapper for Virtual TPM.

Handles read/write for all four entities:
  - Items database
  - Decisions database
  - Conversations database
  - Project Context page

Uses requests directly (NOT the notion-client SDK, which has a known issue
silently dropping properties from database query responses).

All dates are handled as ISO strings (YYYY-MM-DD) at the caller boundary.
Conversion to/from Notion date objects happens inside this module.
"""

import os
import logging
from datetime import date, datetime, timedelta

import requests

logger = logging.getLogger(__name__)

NOTION_VERSION = "2022-06-28"

# ---------------------------------------------------------------------------
# Dry-run mode
# ---------------------------------------------------------------------------

_DRY_RUN = os.getenv("DRY_RUN", "false").lower() == "true"

if _DRY_RUN:
    logger.warning("DRY_RUN=true — all Notion writes are disabled and will be logged only")


def _dry_run_log(fn_name: str, **payload) -> None:
    """Log what would have been written to Notion in dry-run mode."""
    import json as _json
    logger.info("[DRY RUN] %s — payload: %s", fn_name, _json.dumps(payload, default=str))
BASE_URL = "https://api.notion.com/v1"


class NotionClientError(Exception):
    """Raised on any Notion API failure, with context about what was attempted."""


# ---------------------------------------------------------------------------
# Internal HTTP helpers
# ---------------------------------------------------------------------------

def _headers() -> dict:
    """Return auth + versioning headers for every Notion request."""
    return {
        "Authorization": f"Bearer {os.getenv('NOTION_API_KEY')}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }


def _get(path: str) -> dict:
    """GET {BASE_URL}/{path}. Raises NotionClientError on failure."""
    try:
        r = requests.get(f"{BASE_URL}/{path}", headers=_headers())
        r.raise_for_status()
        return r.json()
    except requests.RequestException as exc:
        raise NotionClientError(f"GET {path} failed: {exc}") from exc


def _post(path: str, body: dict) -> dict:
    """POST {BASE_URL}/{path} with JSON body. Raises NotionClientError on failure."""
    try:
        r = requests.post(f"{BASE_URL}/{path}", headers=_headers(), json=body)
        if not r.ok:
            raise NotionClientError(
                f"POST {path} failed: {r.status_code} — {r.text}"
            )
        return r.json()
    except NotionClientError:
        raise
    except requests.RequestException as exc:
        raise NotionClientError(f"POST {path} failed: {exc}") from exc


def _patch(path: str, body: dict) -> dict:
    """PATCH {BASE_URL}/{path} with JSON body. Raises NotionClientError on failure."""
    try:
        r = requests.patch(f"{BASE_URL}/{path}", headers=_headers(), json=body)
        r.raise_for_status()
        return r.json()
    except requests.RequestException as exc:
        raise NotionClientError(f"PATCH {path} failed: {exc}") from exc


# ---------------------------------------------------------------------------
# Internal property helpers
# ---------------------------------------------------------------------------

def _prop_select(value: str | None) -> dict:
    """Build a Notion select property payload."""
    if value is None:
        return {"select": None}
    return {"select": {"name": value}}


def _prop_multi_select(values: list[str]) -> dict:
    """Build a Notion multi_select property payload."""
    return {"multi_select": [{"name": v} for v in (values or [])]}


def _prop_date(iso_str: str | None) -> dict:
    """Build a Notion date property payload from an ISO date string or None."""
    if not iso_str:
        return {"date": None}
    return {"date": {"start": iso_str}}


def _prop_checkbox(value: bool) -> dict:
    """Build a Notion checkbox property payload."""
    return {"checkbox": bool(value)}


def _prop_rich_text(text: str | None) -> dict:
    """Build a Notion rich_text property payload."""
    if not text:
        return {"rich_text": []}
    return {"rich_text": [{"type": "text", "text": {"content": text}}]}


def _prop_title(text: str) -> dict:
    """Build a Notion title property payload."""
    return {"title": [{"type": "text", "text": {"content": text}}]}


def _extract_select(prop: dict) -> str | None:
    """Extract the name from a Notion select property."""
    s = prop.get("select")
    return s.get("name") if s else None


def _extract_multi_select(prop: dict) -> list[str]:
    """Extract names from a Notion multi_select property."""
    return [item["name"] for item in prop.get("multi_select", [])]


def _extract_date(prop: dict) -> str | None:
    """Extract the start date string from a Notion date property."""
    d = prop.get("date")
    return d.get("start") if d else None


def _extract_rich_text(prop: dict) -> str:
    """Extract plain text from a Notion rich_text property."""
    return "".join(
        block.get("plain_text", "") for block in prop.get("rich_text", [])
    )


def _extract_title(prop: dict) -> str:
    """Extract plain text from a Notion title property."""
    return "".join(
        block.get("plain_text", "") for block in prop.get("title", [])
    )


def _extract_checkbox(prop: dict) -> bool:
    """Extract bool from a Notion checkbox property."""
    return bool(prop.get("checkbox", False))


# ---------------------------------------------------------------------------
# Page result → Python dict converters
# ---------------------------------------------------------------------------

def _parse_item_page(page: dict) -> dict:
    """Convert a raw Notion Items DB page result to a flat Python dict."""
    p = page.get("properties", {})
    return {
        "id": page["id"],
        "title": _extract_title(p.get("Title", {})),
        "type": _extract_select(p.get("Type", {})),
        "status": _extract_select(p.get("Status", {})),
        "owner": _extract_select(p.get("Owner", {})),
        "priority": _extract_select(p.get("Priority", {})),
        "due": _extract_date(p.get("Due", {})),
        "source": _extract_select(p.get("Source", {})),
        "risk_flag": _extract_checkbox(p.get("Risk Flag", {})),
        "notes": _extract_rich_text(p.get("Notes", {})),
        "created": p.get("Created", {}).get("created_time"),
        "last_edited": p.get("Last edited", {}).get("last_edited_time"),
    }


def _parse_decision_page(page: dict) -> dict:
    """Convert a raw Notion Decisions DB page result to a flat Python dict."""
    p = page.get("properties", {})
    return {
        "id": page["id"],
        "title": _extract_title(p.get("Title", {})),
        "status": _extract_select(p.get("Status", {})),
        "made_by": _extract_select(p.get("Made by", {})),
        "date_made": _extract_date(p.get("Date made", {})),
        "communicate_to": _extract_multi_select(p.get("Communicate to", {})),
        "communicated": _extract_checkbox(p.get("Communicated", {})),
        "context": _extract_rich_text(p.get("Context", {})),
        "outcome": _extract_rich_text(p.get("Outcome", {})),
        "source": _extract_select(p.get("Source", {})),
        "created": p.get("Created", {}).get("created_time"),
    }


def _parse_conversation_page(page: dict) -> dict:
    """Convert a raw Notion Conversations DB page result to a flat Python dict."""
    p = page.get("properties", {})
    blocks_rel = p.get("Blocks", {}).get("relation", [])
    return {
        "id": page["id"],
        "topic": _extract_title(p.get("Topic", {})),
        "with": _extract_select(p.get("With", {})),
        "status": _extract_select(p.get("Status", {})),
        "priority": _extract_select(p.get("Priority", {})),
        "due_by": _extract_date(p.get("Due by", {})),
        "nudge_date": _extract_date(p.get("Nudge date", {})),
        "initiated": _extract_date(p.get("Initiated", {})),
        "outcome": _extract_rich_text(p.get("Outcome", {})),
        "blocks": [rel["id"] for rel in blocks_rel],
        "notes": _extract_rich_text(p.get("Notes", {})),
        "source": _extract_select(p.get("Source", {})),
        "created": p.get("Created", {}).get("created_time"),
    }


# ---------------------------------------------------------------------------
# Pagination helper
# ---------------------------------------------------------------------------

def _query_database(db_id: str, filter_body: dict | None = None, sorts: list | None = None) -> list[dict]:
    """
    Query a Notion database, handling pagination automatically.

    Returns the full list of page results across all pages.
    """
    body: dict = {}
    if filter_body:
        body["filter"] = filter_body
    if sorts:
        body["sorts"] = sorts

    results = []
    while True:
        response = _post(f"databases/{db_id}/query", body)
        results.extend(response.get("results", []))
        if not response.get("has_more"):
            break
        body["start_cursor"] = response["next_cursor"]

    return results


# ---------------------------------------------------------------------------
# Public read functions
# ---------------------------------------------------------------------------

def get_open_items() -> list[dict]:
    """
    Return all Items DB entries where Status is not Done or Deferred.

    Includes all properties needed for morning/evening brief rendering.
    """
    db_id = os.getenv("NOTION_ITEMS_DB_ID")
    filter_body = {
        "and": [
            {"property": "Status", "select": {"does_not_equal": "Done"}},
            {"property": "Status", "select": {"does_not_equal": "Deferred"}},
        ]
    }
    pages = _query_database(db_id, filter_body=filter_body)
    return [_parse_item_page(p) for p in pages]


def _resolve_block_ids_to_titles(page_ids: list[str]) -> list[str]:
    """
    Fetch the title of each Notion page by ID.

    Used by get_pending_conversations() to resolve the Blocks relation to
    human-readable item titles for use in Claude prompts.
    Returns an empty list for any ID that fails to resolve.
    """
    titles = []
    for page_id in page_ids:
        try:
            page = _get(f"pages/{page_id}")
            props = page.get("properties", {})
            # Items DB title property is "Title"
            title = _extract_title(props.get("Title", {}))
            if title:
                titles.append(title)
        except NotionClientError as exc:
            logger.warning("Could not resolve block ID %s to title: %s", page_id, exc)
    return titles


def get_pending_conversations() -> list[dict]:
    """
    Return Conversations DB entries with Status = Pending or Nudge sent.

    The `blocks` field is resolved from Notion page IDs to item titles so
    downstream callers (Claude prompts, dashboard) can display them directly.
    """
    db_id = os.getenv("NOTION_CONVERSATIONS_DB_ID")
    filter_body = {
        "or": [
            {"property": "Status", "select": {"equals": "Pending"}},
            {"property": "Status", "select": {"equals": "Nudge sent"}},
        ]
    }
    pages = _query_database(db_id, filter_body=filter_body)
    conversations = [_parse_conversation_page(p) for p in pages]

    # Resolve block IDs → titles in-place
    for conv in conversations:
        block_ids = conv.get("blocks", [])
        if block_ids:
            conv["blocks"] = _resolve_block_ids_to_titles(block_ids)

    return conversations


def get_recent_decisions(days: int = 7) -> list[dict]:
    """
    Return Decisions DB entries with Date made within the last `days` days.
    """
    db_id = os.getenv("NOTION_DECISIONS_DB_ID")
    since = (date.today() - timedelta(days=days)).isoformat()
    filter_body = {
        "property": "Date made",
        "date": {"on_or_after": since},
    }
    pages = _query_database(db_id, filter_body=filter_body)
    return [_parse_decision_page(p) for p in pages]


def get_item(page_id: str) -> dict:
    """Fetch a single Items DB page by ID and return it as a flat dict."""
    page = _get(f"pages/{page_id}")
    return _parse_item_page(page)


def get_conversation(page_id: str) -> dict:
    """Fetch a single Conversations DB page by ID and return it as a flat dict."""
    page = _get(f"pages/{page_id}")
    return _parse_conversation_page(page)


def get_decision(page_id: str) -> dict:
    """Fetch a single Decisions DB page by ID and return it as a flat dict."""
    page = _get(f"pages/{page_id}")
    return _parse_decision_page(page)


def get_uncommunicated_decisions() -> list[dict]:
    """
    Return Decisions DB entries where Communicated = False and Status = Made.
    """
    db_id = os.getenv("NOTION_DECISIONS_DB_ID")
    filter_body = {
        "and": [
            {"property": "Communicated", "checkbox": {"equals": False}},
            {"property": "Status", "select": {"equals": "Made"}},
        ]
    }
    pages = _query_database(db_id, filter_body=filter_body)
    return [_parse_decision_page(p) for p in pages]


def get_items_modified_today() -> list[dict]:
    """
    Return Items DB entries whose Last edited timestamp is today (00:00 UTC onward).

    Note: Notion's last_edited_time filter uses the "timestamp" key, not "property".
    This is different from regular property filters.
    """
    db_id = os.getenv("NOTION_ITEMS_DB_ID")
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0).isoformat() + "Z"
    # Notion timestamp filter format (not the same as property filters)
    filter_body = {
        "timestamp": "last_edited_time",
        "last_edited_time": {"on_or_after": today_start},
    }
    pages = _query_database(db_id, filter_body=filter_body)
    return [_parse_item_page(p) for p in pages]


def _fetch_page_as_text(page_id: str) -> str:
    """Fetch all blocks from a Notion page and return their text content joined by newlines."""
    all_blocks = []
    cursor = None
    while True:
        path = f"blocks/{page_id}/children"
        if cursor:
            path += f"?start_cursor={cursor}"
        response = _get(path)
        all_blocks.extend(response.get("results", []))
        if not response.get("has_more"):
            break
        cursor = response.get("next_cursor")

    lines = []
    for block in all_blocks:
        btype = block.get("type")
        block_data = block.get(btype, {})
        rich_text = block_data.get("rich_text", [])
        text = "".join(t.get("plain_text", "") for t in rich_text)
        if text:
            lines.append(text)

    return "\n".join(lines)


def get_context_page() -> str:
    """Fetch the Project Context Notion page and return its content as plain text."""
    page_id = os.getenv("NOTION_CONTEXT_PAGE_ID")
    return _fetch_page_as_text(page_id)


def get_memory_page() -> str:
    """
    Fetch the Project Memory Notion page and return its content as plain text.

    Returns a placeholder string if NOTION_MEMORY_PAGE_ID is not configured.
    """
    page_id = os.getenv("NOTION_MEMORY_PAGE_ID")
    if not page_id:
        return "(Memory page not configured — set NOTION_MEMORY_PAGE_ID)"
    return _fetch_page_as_text(page_id)


def append_memory_entry(section: str, content: str) -> None:
    """
    Append a new memory entry under the matching section heading on the Project Memory page.

    Scans page blocks to find the heading whose text matches `section`, then inserts
    the new bullet after the last block in that section (before the next heading or
    end of page) using the Notion `after` parameter. Falls back to end of page if
    the section heading is not found.

    Args:
        section: One of "People notes", "Recurring meetings", "Project assumptions"
        content: The memory text to record
    """
    page_id = os.getenv("NOTION_MEMORY_PAGE_ID")
    if not page_id:
        raise NotionClientError("NOTION_MEMORY_PAGE_ID is not set")
    if _DRY_RUN:
        _dry_run_log("append_memory_entry", page_id=page_id, section=section, content=content)
        return

    # Fetch all page blocks to locate the target section
    all_blocks = []
    cursor = None
    while True:
        path = f"blocks/{page_id}/children"
        if cursor:
            path += f"?start_cursor={cursor}"
        response = _get(path)
        all_blocks.extend(response.get("results", []))
        if not response.get("has_more"):
            break
        cursor = response.get("next_cursor")

    # Walk blocks: find the section heading, then track last block in that section
    insert_after_id = None
    in_section = False
    _HEADING_TYPES = {"heading_1", "heading_2", "heading_3"}
    for block in all_blocks:
        btype = block.get("type", "")
        if btype in _HEADING_TYPES:
            heading_text = "".join(
                t.get("plain_text", "") for t in block.get(btype, {}).get("rich_text", [])
            ).strip()
            if heading_text == section:
                in_section = True
                insert_after_id = block["id"]
            elif in_section:
                # Hit the next section heading — stop scanning
                break
        elif in_section:
            insert_after_id = block["id"]

    entry_text = f"{content} ({date.today().isoformat()})"
    new_block = {
        "object": "block",
        "type": "bulleted_list_item",
        "bulleted_list_item": {
            "rich_text": [{"type": "text", "text": {"content": entry_text}}],
        },
    }
    body: dict = {"children": [new_block]}
    if insert_after_id:
        body["after"] = insert_after_id

    _patch(f"blocks/{page_id}/children", body)


def search_items_by_title(title: str) -> list[dict]:
    """
    Search Items DB for pages whose Title contains `title` (case-insensitive).

    Used by create_conversation() to resolve blocks relations.
    Returns a list of matching item dicts (may be empty).
    """
    db_id = os.getenv("NOTION_ITEMS_DB_ID")
    filter_body = {
        "property": "Title",
        "title": {"contains": title},
    }
    pages = _query_database(db_id, filter_body=filter_body)
    return [_parse_item_page(p) for p in pages]


def _find_exact_title(db_id: str, title: str, title_prop: str = "Title") -> str | None:
    """
    Return the Notion page ID of the first page in `db_id` whose `title_prop`
    exactly matches `title` (case-insensitive via Notion's equals filter).
    Returns None if not found.
    """
    filter_body = {
        "property": title_prop,
        "title": {"equals": title},
    }
    pages = _query_database(db_id, filter_body=filter_body)
    return pages[0]["id"] if pages else None


def find_duplicate_item(title: str) -> str | None:
    """Return the Notion page ID if an item with this exact title already exists."""
    return _find_exact_title(os.getenv("NOTION_ITEMS_DB_ID"), title)


def find_duplicate_decision(title: str) -> str | None:
    """Return the Notion page ID if a decision with this exact title already exists."""
    return _find_exact_title(os.getenv("NOTION_DECISIONS_DB_ID"), title)


def find_duplicate_conversation(title: str) -> str | None:
    """Return the Notion page ID if a conversation with this exact title already exists."""
    return _find_exact_title(os.getenv("NOTION_CONVERSATIONS_DB_ID"), title, title_prop="Topic")


# ---------------------------------------------------------------------------
# Public write functions
# ---------------------------------------------------------------------------

def create_item(item: dict) -> str:
    """
    Create a new page in the Items database.

    `item` keys: title, type, status, owner, priority, due, source,
                 risk_flag, notes.
    Returns the new Notion page ID.
    """
    if _DRY_RUN:
        _dry_run_log("create_item", db=os.getenv("NOTION_ITEMS_DB_ID"), **item)
        return "dry-run-id"
    db_id = os.getenv("NOTION_ITEMS_DB_ID")
    properties = {
        "Title": _prop_title(item.get("title", "")),
        "Type": _prop_select(item.get("type")),
        "Status": _prop_select(item.get("status", "Open")),
        "Owner": _prop_select(item.get("owner")),
        "Priority": _prop_select(item.get("priority")),
        "Due": _prop_date(item.get("due")),
        "Source": _prop_select(item.get("source", "System")),
        "Risk Flag": _prop_checkbox(item.get("risk_flag", False)),
        "Notes": _prop_rich_text(item.get("notes")),
    }
    body = {
        "parent": {"database_id": db_id},
        "properties": properties,
    }
    result = _post("pages", body)
    return result["id"]


VALID_DECISION_STATUSES = frozenset({"Made", "Needs input", "Communicated", "Deferred", "Archived"})
VALID_CONVERSATION_STATUSES = frozenset({"Pending", "Nudge sent", "Happened", "Deferred", "Cancelled"})


def create_decision(decision: dict) -> str:
    """
    Create a new page in the Decisions database.

    `decision` keys: title, status, made_by, date_made, communicate_to,
                     context, outcome, source.
    Returns the new Notion page ID.
    """
    if _DRY_RUN:
        _dry_run_log("create_decision", db=os.getenv("NOTION_DECISIONS_DB_ID"), **decision)
        return "dry-run-id"
    db_id = os.getenv("NOTION_DECISIONS_DB_ID")
    raw_status = decision.get("status", "Made")
    status = raw_status if raw_status in VALID_DECISION_STATUSES else "Made"

    properties = {
        "Title": _prop_title(decision.get("title", "")),
        "Status": _prop_select(status),
        "Made by": _prop_select(decision.get("made_by") or decision.get("owner")),
        "Date made": _prop_date(decision.get("date_made") or date.today().isoformat()),
        "Communicate to": _prop_multi_select(decision.get("communicate_to", [])),
        "Communicated": _prop_checkbox(False),
        "Context": _prop_rich_text(decision.get("notes")),
        "Outcome": _prop_rich_text(decision.get("outcome")),
        "Source": _prop_select(decision.get("source", "System")),
    }
    body = {
        "parent": {"database_id": db_id},
        "properties": properties,
    }
    result = _post("pages", body)
    return result["id"]


def create_conversation(conversation: dict) -> str:
    """
    Create a new page in the Conversations database.

    `conversation` keys: topic, with, status, priority, due_by, nudge_date,
                         initiated, outcome, blocks (list of item titles),
                         notes, source.

    The `blocks` list is resolved: each title is searched in the Items DB
    and linked as a relation if found.
    Returns the new Notion page ID.
    """
    if _DRY_RUN:
        _dry_run_log("create_conversation", db=os.getenv("NOTION_CONVERSATIONS_DB_ID"), **conversation)
        return "dry-run-id"
    db_id = os.getenv("NOTION_CONVERSATIONS_DB_ID")

    # Resolve blocks: title strings → Notion page IDs
    block_ids = []
    for title in (conversation.get("blocks") or []):
        matches = search_items_by_title(title)
        if matches:
            block_ids.append({"id": matches[0]["id"]})

    raw_status = conversation.get("status", "Pending")
    status = raw_status if raw_status in VALID_CONVERSATION_STATUSES else "Pending"

    properties = {
        "Topic": _prop_title(conversation.get("topic") or conversation.get("title", "")),
        "With": _prop_select(conversation.get("with")),
        "Status": _prop_select(status),
        "Priority": _prop_select(conversation.get("priority")),
        "Due by": _prop_date(conversation.get("due_by") or conversation.get("due")),
        "Nudge date": _prop_date(conversation.get("nudge_date")),
        "Initiated": _prop_date(date.today().isoformat()),
        "Notes": _prop_rich_text(conversation.get("notes")),
        "Source": _prop_select(conversation.get("source", "System")),
        "Blocks": {"relation": block_ids},
    }
    body = {
        "parent": {"database_id": db_id},
        "properties": properties,
    }
    result = _post("pages", body)
    return result["id"]


def update_item_status(page_id: str, status: str) -> None:
    """Update the Status property of an Items DB page."""
    if _DRY_RUN:
        _dry_run_log("update_item_status", page_id=page_id, status=status)
        return
    _patch(f"pages/{page_id}", {"properties": {"Status": _prop_select(status)}})


def update_conversation_status(page_id: str, status: str, outcome: str | None = None) -> None:
    """Update Status (and optionally Outcome) of a Conversations DB page."""
    if _DRY_RUN:
        _dry_run_log("update_conversation_status", page_id=page_id, status=status, outcome=outcome)
        return
    properties: dict = {"Status": _prop_select(status)}
    if outcome is not None:
        properties["Outcome"] = _prop_rich_text(outcome)
    _patch(f"pages/{page_id}", {"properties": properties})


def update_conversation_nudge_date(page_id: str, new_date: str) -> None:
    """Update the Nudge date property of a Conversations DB page."""
    if _DRY_RUN:
        _dry_run_log("update_conversation_nudge_date", page_id=page_id, new_date=new_date)
        return
    _patch(f"pages/{page_id}", {"properties": {"Nudge date": _prop_date(new_date)}})


def mark_decision_communicated(page_id: str) -> None:
    """Set Communicated = True on a Decisions DB page."""
    if _DRY_RUN:
        _dry_run_log("mark_decision_communicated", page_id=page_id)
        return
    _patch(f"pages/{page_id}", {"properties": {"Communicated": _prop_checkbox(True)}})


# ---------------------------------------------------------------------------
# Generic update helpers (used by Advisor)
# ---------------------------------------------------------------------------

def update_item(page_id: str, changes: dict) -> None:
    """
    Patch any combination of Item fields.

    Supported keys in `changes`:
        title, status, owner, priority, notes, due, risk_flag
    Only keys present in `changes` are sent — absent keys are left untouched.
    """
    _FIELD_MAP = {
        "title":     lambda v: ("Title",     _prop_title(v)),
        "status":    lambda v: ("Status",    _prop_select(v)),
        "owner":     lambda v: ("Owner",     _prop_select(v)),
        "priority":  lambda v: ("Priority",  _prop_select(v)),
        "notes":     lambda v: ("Notes",     _prop_rich_text(v)),
        "due":       lambda v: ("Due",       _prop_date(v)),
        "risk_flag": lambda v: ("Risk Flag", _prop_checkbox(v)),
    }
    if _DRY_RUN:
        _dry_run_log("update_item", page_id=page_id, **changes)
        return
    properties = {}
    for key, val in changes.items():
        if key in _FIELD_MAP:
            prop_name, prop_val = _FIELD_MAP[key](val)
            properties[prop_name] = prop_val
    if properties:
        _patch(f"pages/{page_id}", {"properties": properties})


def update_conversation(page_id: str, changes: dict) -> None:
    """
    Patch any combination of Conversation fields.

    Supported keys in `changes`:
        title, status, notes, nudge_date, outcome
    """
    if _DRY_RUN:
        _dry_run_log("update_conversation", page_id=page_id, **changes)
        return
    _FIELD_MAP = {
        "title":      lambda v: ("Topic",       _prop_title(v)),
        "status":     lambda v: ("Status",      _prop_select(v)),
        "notes":      lambda v: ("Notes",       _prop_rich_text(v)),
        "nudge_date": lambda v: ("Nudge date",  _prop_date(v)),
        "due_by":     lambda v: ("Due by",      _prop_date(v)),
        "outcome":    lambda v: ("Outcome",     _prop_rich_text(v)),
    }
    properties = {}
    for key, val in changes.items():
        if key in _FIELD_MAP:
            prop_name, prop_val = _FIELD_MAP[key](val)
            properties[prop_name] = prop_val
    if properties:
        _patch(f"pages/{page_id}", {"properties": properties})


def update_decision(page_id: str, changes: dict) -> None:
    """
    Patch any combination of Decision fields.

    Supported keys in `changes`:
        status, notes, outcome, communicated
    """
    if _DRY_RUN:
        _dry_run_log("update_decision", page_id=page_id, **changes)
        return
    _FIELD_MAP = {
        "status":      lambda v: ("Status",      _prop_select(v)),
        "notes":       lambda v: ("Context",     _prop_rich_text(v)),
        "outcome":     lambda v: ("Outcome",     _prop_rich_text(v)),
        "communicated": lambda v: ("Communicated", _prop_checkbox(v)),
    }
    properties = {}
    for key, val in changes.items():
        if key in _FIELD_MAP:
            prop_name, prop_val = _FIELD_MAP[key](val)
            properties[prop_name] = prop_val
    if properties:
        _patch(f"pages/{page_id}", {"properties": properties})
