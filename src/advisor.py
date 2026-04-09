"""
advisor.py — Advisor tab backend for Virtual TPM.

Manages multi-session state: each session has independent history and Notion
context snapshot. Notion data is fetched lazily on the first message send.

Public functions:
  - start_session()              : create a new session, return session_id
  - stream_message(sid, text)    : stream one user turn as SSE events
  - list_sessions()              : metadata for all sessions (history panel)
  - get_session_history(sid)     : full history for one session (read-only viewer)
"""

import json
import logging
import os
import re
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

import anthropic

import notion_client
import prompts

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Session registry
# ---------------------------------------------------------------------------

_sessions: dict[str, dict] = {}

MAX_SESSIONS = 5

# Keywords treated as confirmation or rejection of a pending action
_CONFIRM_WORDS = {"yes", "ok", "okay", "sure", "do it", "go ahead", "yep", "yeah", "confirm", "proceed"}
_REJECT_WORDS  = {"no", "nope", "cancel", "skip", "nevermind", "never mind", "stop", "don't", "abort"}


# ---------------------------------------------------------------------------
# Session management
# ---------------------------------------------------------------------------

def start_session() -> dict:
    """
    Create a new session with a unique ID.

    Notion data is NOT fetched yet — it's loaded lazily on the first message.
    Returns {"session_id": str, "status": "created"}.
    """
    session_id = str(uuid.uuid4())
    _sessions[session_id] = {
        "notion_snapshot": None,   # fetched on first message
        "history": [],
        "pending_action": None,
        "title": None,             # set from first user message text
        "created_at": datetime.utcnow().isoformat(),
        "notion_counts": None,
    }
    logger.info("Advisor: created session %s", session_id)
    return {"session_id": session_id, "status": "created"}


def _ensure_snapshot(session: dict) -> dict:
    """
    Fetch Notion data for a session if not already loaded.
    Returns counts dict {items, conversations, decisions}.
    """
    if session["notion_snapshot"] is not None:
        return session["notion_counts"]

    logger.info("Advisor: fetching Notion snapshot...")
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
                logger.warning("Advisor snapshot fetch failed for %s: %s", key, exc)
                data[key] = [] if key not in ("context_page", "memory_page") else "(unavailable)"

    session["notion_snapshot"] = data
    counts = {
        "items": len(data.get("items", [])),
        "conversations": len(data.get("conversations", [])),
        "decisions": len(data.get("decisions", [])),
    }
    session["notion_counts"] = counts
    logger.info("Advisor snapshot ready: %s", counts)
    return counts


def list_sessions() -> list[dict]:
    """
    Return metadata for all sessions, newest first.
    Each entry: {id, title, created_at, message_count}
    """
    result = []
    for sid, session in _sessions.items():
        result.append({
            "id": sid,
            "title": session["title"] or "New session",
            "created_at": session["created_at"],
            "message_count": len([m for m in session["history"] if m["role"] in ("user", "assistant")]),
        })
    return sorted(result, key=lambda s: s["created_at"], reverse=True)


def get_session_history(session_id: str) -> dict | None:
    """Return full history for one session (for the read-only history viewer)."""
    session = _sessions.get(session_id)
    if not session:
        return None
    return {
        "id": session_id,
        "title": session["title"] or "New session",
        "created_at": session["created_at"],
        "history": [m for m in session["history"] if m["role"] in ("user", "assistant")],
    }


# ---------------------------------------------------------------------------
# Streaming message handler
# ---------------------------------------------------------------------------

def stream_message(session_id: str, user_text: str):
    """
    Stream one user turn as SSE event dicts.

    Yields:
        {"type": "loading", "message": str}            — Notion fetch in progress (first msg only)
        {"type": "context_loaded", "counts": dict}     — Notion data ready
        {"type": "token", "text": str, "display": str} — Claude streaming
        {"type": "done", "message": str, "pending_action": str|null}
        {"type": "error", "error": str}
    """
    session = _sessions.get(session_id)
    if session is None:
        yield {"type": "error", "error": "Session not found. Please start a new session."}
        return

    # Lazy Notion fetch on first message
    if session["notion_snapshot"] is None:
        yield {"type": "loading", "message": "Fetching project context…"}
        counts = _ensure_snapshot(session)
        yield {"type": "context_loaded", "counts": counts}

    # Auto-title from first user message
    if session["title"] is None:
        session["title"] = user_text[:35] + ("…" if len(user_text) > 35 else "")

    session["history"].append({"role": "user", "content": user_text})
    snapshot = session["notion_snapshot"]

    # Pending action resolution
    pending = session.get("pending_action")
    if pending:
        normalised = user_text.strip().lower().rstrip(".")
        if normalised in _CONFIRM_WORDS or any(normalised.startswith(w) for w in _CONFIRM_WORDS):
            _execute_action(session, pending)
            description = pending["description"]
            session["pending_action"] = None
            ack = _generate_action_ack(session, description)
            session["history"].append({"role": "assistant", "content": ack})
            yield {"type": "done", "message": ack, "pending_action": None}
            return
        elif normalised in _REJECT_WORDS:
            session["pending_action"] = None
            ack = "Cancelled."
            session["history"].append({"role": "assistant", "content": ack})
            yield {"type": "done", "message": ack, "pending_action": None}
            return
        elif any(normalised.startswith(w) for w in _REJECT_WORDS):
            session["history"].append({
                "role": "system",
                "content": "[Proposed action cancelled — user redirected with new instructions.]",
            })
            session["pending_action"] = None

    # Build prompt
    history_text = ""
    for msg in session["history"]:
        role = msg["role"].capitalize()
        history_text += f"{role}: {msg['content']}\n"

    prompt_text = prompts.ADVISOR.format(
        SYSTEM_BASE=prompts.SYSTEM_BASE,
        date=datetime.now().strftime("%Y-%m-%d"),
        context_page=snapshot.get("context_page", ""),
        memory_page=snapshot.get("memory_page", "(unavailable)"),
        items=json.dumps(snapshot.get("items", []), indent=2),
        conversations=json.dumps(snapshot.get("conversations", []), indent=2),
        decisions=json.dumps(snapshot.get("decisions", []), indent=2),
        history=history_text or "(none)",
    )

    client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    full_text = ""

    with client.messages.stream(
        model="claude-opus-4-6",
        max_tokens=2048,
        system=prompts.SYSTEM_BASE,
        messages=[{"role": "user", "content": prompt_text}],
    ) as stream:
        for text in stream.text_stream:
            full_text += text
            display_text = re.sub(r"<action>[\s\S]*", "", full_text).rstrip()
            yield {"type": "token", "text": text, "display": display_text}

    logger.debug("Advisor stream response: %s", full_text)

    # Parse <action> tag
    action_match = re.search(r"<action>(.*?)</action>", full_text, re.DOTALL)
    new_pending = None
    if action_match:
        try:
            action = json.loads(action_match.group(1).strip())
            session["pending_action"] = action
            new_pending = action.get("description")
            logger.info("Advisor pending action: %s", new_pending)
        except json.JSONDecodeError as exc:
            logger.warning("Advisor: could not parse <action> tag: %s", exc)

    clean_message = re.sub(r"\s*<action>.*?</action>", "", full_text, flags=re.DOTALL).strip()
    session["history"].append({"role": "assistant", "content": clean_message})

    yield {"type": "done", "message": clean_message, "pending_action": new_pending}


# ---------------------------------------------------------------------------
# Action execution
# ---------------------------------------------------------------------------

def _generate_action_ack(session: dict, description: str) -> str:
    recent = session["history"][-8:]
    history_text = "\n".join(f"{m['role'].capitalize()}: {m['content']}" for m in recent)

    client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    try:
        response = client.messages.create(
            model="claude-opus-4-6",
            max_tokens=150,
            system=(
                "You are a concise assistant. An action was just executed. "
                "Respond in 1–2 sentences: confirm what was done, and if the recent "
                "conversation shows the user had follow-up steps planned, ask for the next one. "
                "Do not generate summaries, briefings, or lists."
            ),
            messages=[{
                "role": "user",
                "content": (
                    f"Action just executed: {description}\n\n"
                    f"Recent conversation:\n{history_text}"
                ),
            }],
        )
        return response.content[0].text.strip()
    except Exception as exc:
        logger.warning("Advisor: ack generation failed: %s", exc)
        return f"Done — {description}."


def _execute_action(session: dict, action: dict) -> None:
    action_type = action.get("type")
    notion_id = action.get("notion_id")
    changes = action.get("changes", {})

    try:
        if action_type == "update_item":
            notion_client.update_item(notion_id, changes)
            _patch_snapshot(session, "items", notion_id, changes)

        elif action_type == "update_conversation":
            notion_client.update_conversation(notion_id, changes)
            _patch_snapshot(session, "conversations", notion_id, changes)

        elif action_type == "update_decision":
            notion_client.update_decision(notion_id, changes)
            _patch_snapshot(session, "decisions", notion_id, changes)

        elif action_type == "create_item":
            new_id = notion_client.create_item(changes)
            changes["id"] = new_id
            session["notion_snapshot"]["items"].append(changes)

        elif action_type == "create_conversation":
            new_id = notion_client.create_conversation(changes)
            changes["id"] = new_id
            session["notion_snapshot"]["conversations"].append(changes)

        elif action_type == "create_decision":
            new_id = notion_client.create_decision(changes)
            changes["id"] = new_id
            session["notion_snapshot"]["decisions"].append(changes)

        elif action_type == "remember":
            section = changes.get("section", "Project assumptions")
            content = changes.get("content", "")
            notion_client.append_memory_entry(section, content)
            try:
                session["notion_snapshot"]["memory_page"] = notion_client.get_memory_page()
            except Exception:
                pass

        else:
            logger.warning("Advisor: unknown action type '%s'", action_type)
            return

        logger.info("Advisor executed action: %s (%s)", action_type, notion_id or "new")

    except Exception as exc:
        logger.error("Advisor: failed to execute action %s: %s", action_type, exc)
        raise


def _patch_snapshot(session: dict, collection: str, notion_id: str, changes: dict) -> None:
    records = session["notion_snapshot"].get(collection, [])
    for record in records:
        if record.get("id") == notion_id or record.get("notion_id") == notion_id:
            record.update(changes)
            return
