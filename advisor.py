"""
advisor.py — Advisor tab backend for Virtual TPM.

Manages a single-user session: fetches Notion context once per session,
handles conversational turns, parses proposed actions, and executes them
after user confirmation.

Public functions:
  - start_session()       : fetch fresh Notion data, reset state
  - send_message(text)    : process one user turn, return reply + pending action
"""

import json
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

import anthropic

import notion_client
import prompts

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Session state (module-level — single-user app)
# ---------------------------------------------------------------------------

_session: dict = {
    "notion_snapshot": None,   # dict: items, conversations, decisions, context_page
    "history": [],             # list of {role, content}
    "pending_action": None,    # action dict awaiting confirmation
}

# Keywords treated as confirmation or rejection of a pending action
_CONFIRM_WORDS = {"yes", "ok", "okay", "sure", "do it", "go ahead", "yep", "yeah", "confirm", "proceed"}
_REJECT_WORDS  = {"no", "nope", "cancel", "skip", "nevermind", "never mind", "stop", "don't", "abort"}


# ---------------------------------------------------------------------------
# Session management
# ---------------------------------------------------------------------------

def start_session() -> dict:
    """
    Fetch fresh Notion data and reset conversation state.

    Returns counts of loaded records so the frontend can display a context badge.
    """
    global _session

    logger.info("Advisor: starting new session — fetching Notion data...")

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
                logger.warning("Advisor session fetch failed for %s: %s", key, exc)
                data[key] = [] if key not in ("context_page", "memory_page") else "(unavailable)"

    _session = {
        "notion_snapshot": data,
        "history": [],
        "pending_action": None,
    }

    counts = {
        "items": len(data.get("items", [])),
        "conversations": len(data.get("conversations", [])),
        "decisions": len(data.get("decisions", [])),
    }
    logger.info("Advisor session ready: %s", counts)
    return {"status": "ready", "counts": counts}


# ---------------------------------------------------------------------------
# Message handling
# ---------------------------------------------------------------------------

def send_message(user_text: str) -> dict:
    """
    Process one user turn and return the assistant reply.

    If a pending action exists, checks whether the user confirmed or rejected it
    before calling Claude. Parses any <action> tag in Claude's response and
    stores it as the new pending action.

    Returns:
        {
          "message":        str,          # clean text to display
          "pending_action": str | null    # description of proposed action, or null
        }
    """
    snapshot = _session.get("notion_snapshot")
    if snapshot is None:
        return {
            "message": "No session loaded. Please start a new session.",
            "pending_action": None,
        }

    _session["history"].append({"role": "user", "content": user_text})

    # Pending action resolution
    pending = _session.get("pending_action")
    if pending:
        normalised = user_text.strip().lower().rstrip(".")
        if normalised in _CONFIRM_WORDS or any(normalised.startswith(w) for w in _CONFIRM_WORDS):
            _execute_action(pending)
            description = pending["description"]
            _session["pending_action"] = None
            ack = _generate_action_ack(description)
            _session["history"].append({"role": "assistant", "content": ack})
            return {"message": ack, "pending_action": None}
        elif normalised in _REJECT_WORDS:
            # Pure rejection — cancel immediately without calling Claude
            _session["pending_action"] = None
            ack = "Cancelled."
            _session["history"].append({"role": "assistant", "content": ack})
            return {"message": ack, "pending_action": None}
        elif any(normalised.startswith(w) for w in _REJECT_WORDS):
            # Starts with a reject word but has additional instructions (e.g. "don't re-assign, mark as deferred")
            # Cancel the proposed action and fall through to Claude so it can handle the redirect
            _session["history"].append({"role": "system", "content": "[Proposed action cancelled — user redirected with new instructions.]"})
            _session["pending_action"] = None
        # Otherwise pass through — user is clarifying or redirecting

    # Build history text for prompt
    history_text = ""
    for msg in _session["history"]:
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
    response = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=2048,
        system=prompts.SYSTEM_BASE,
        messages=[{"role": "user", "content": prompt_text}],
    )
    raw = response.content[0].text
    logger.debug("Advisor raw response: %s", raw)

    # Parse <action> tag if present
    action_match = re.search(r"<action>(.*?)</action>", raw, re.DOTALL)
    new_pending = None
    if action_match:
        try:
            action = json.loads(action_match.group(1).strip())
            _session["pending_action"] = action
            new_pending = action.get("description")
            logger.info("Advisor pending action: %s", new_pending)
        except json.JSONDecodeError as exc:
            logger.warning("Advisor: could not parse <action> tag: %s", exc)

    # Strip action tag from displayed message
    clean_message = re.sub(r"\s*<action>.*?</action>", "", raw, flags=re.DOTALL).strip()

    _session["history"].append({"role": "assistant", "content": clean_message})

    return {
        "message": clean_message,
        "pending_action": new_pending,
    }


# ---------------------------------------------------------------------------
# Streaming message handler
# ---------------------------------------------------------------------------

def stream_message(user_text: str):
    """
    Streaming variant of send_message. Yields SSE event dicts.

    Yields:
        {"type": "token", "text": str}                         — during Claude streaming
        {"type": "done", "message": str, "pending_action": ?}  — final event
    """
    snapshot = _session.get("notion_snapshot")
    if snapshot is None:
        yield {"type": "done", "message": "No session loaded. Please start a new session.", "pending_action": None}
        return

    _session["history"].append({"role": "user", "content": user_text})

    # Pending action resolution
    pending = _session.get("pending_action")
    if pending:
        normalised = user_text.strip().lower().rstrip(".")
        if normalised in _CONFIRM_WORDS or any(normalised.startswith(w) for w in _CONFIRM_WORDS):
            _execute_action(pending)
            description = pending["description"]
            _session["pending_action"] = None
            ack = _generate_action_ack(description)
            _session["history"].append({"role": "assistant", "content": ack})
            yield {"type": "done", "message": ack, "pending_action": None}
            return
        elif normalised in _REJECT_WORDS:
            _session["pending_action"] = None
            ack = "Cancelled."
            _session["history"].append({"role": "assistant", "content": ack})
            yield {"type": "done", "message": ack, "pending_action": None}
            return
        elif any(normalised.startswith(w) for w in _REJECT_WORDS):
            _session["history"].append({"role": "system", "content": "[Proposed action cancelled — user redirected with new instructions.]"})
            _session["pending_action"] = None

    # Build prompt
    history_text = ""
    for msg in _session["history"]:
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
            # Strip action tags from what we show the user, but keep accumulating raw
            display_text = re.sub(r"<action>[\s\S]*", "", full_text).rstrip()
            yield {"type": "token", "text": text, "display": display_text}

    logger.debug("Advisor stream response: %s", full_text)

    # Parse <action> tag
    action_match = re.search(r"<action>(.*?)</action>", full_text, re.DOTALL)
    new_pending = None
    if action_match:
        try:
            action = json.loads(action_match.group(1).strip())
            _session["pending_action"] = action
            new_pending = action.get("description")
            logger.info("Advisor pending action: %s", new_pending)
        except json.JSONDecodeError as exc:
            logger.warning("Advisor: could not parse <action> tag: %s", exc)

    clean_message = re.sub(r"\s*<action>.*?</action>", "", full_text, flags=re.DOTALL).strip()
    _session["history"].append({"role": "assistant", "content": clean_message})

    yield {"type": "done", "message": clean_message, "pending_action": new_pending}


# ---------------------------------------------------------------------------
# Action execution
# ---------------------------------------------------------------------------

def _generate_action_ack(description: str) -> str:
    """
    Lightweight Claude call to acknowledge a completed action.

    Only passes the last few conversation turns — no Notion context — so Claude
    can surface any follow-up steps the user mentioned without having enough
    data to generate a full brief.  Falls back to a canned ack on failure.
    """
    recent = _session["history"][-8:]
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


def _execute_action(action: dict) -> None:
    """
    Dispatch a confirmed action to the appropriate Notion client call.
    Updates the in-session snapshot to reflect the change.
    """
    action_type = action.get("type")
    notion_id = action.get("notion_id")
    changes = action.get("changes", {})

    try:
        if action_type == "update_item":
            notion_client.update_item(notion_id, changes)
            _patch_snapshot("items", notion_id, changes)

        elif action_type == "update_conversation":
            notion_client.update_conversation(notion_id, changes)
            _patch_snapshot("conversations", notion_id, changes)

        elif action_type == "update_decision":
            notion_client.update_decision(notion_id, changes)
            _patch_snapshot("decisions", notion_id, changes)

        elif action_type == "create_item":
            new_id = notion_client.create_item(changes)
            changes["id"] = new_id
            _session["notion_snapshot"]["items"].append(changes)

        elif action_type == "create_conversation":
            new_id = notion_client.create_conversation(changes)
            changes["id"] = new_id
            _session["notion_snapshot"]["conversations"].append(changes)

        elif action_type == "create_decision":
            new_id = notion_client.create_decision(changes)
            changes["id"] = new_id
            _session["notion_snapshot"]["decisions"].append(changes)

        elif action_type == "remember":
            section = changes.get("section", "Project assumptions")
            content = changes.get("content", "")
            notion_client.append_memory_entry(section, content)
            # Refresh memory page snapshot so the new entry is visible in this session
            try:
                _session["notion_snapshot"]["memory_page"] = notion_client.get_memory_page()
            except Exception:
                pass

        else:
            logger.warning("Advisor: unknown action type '%s'", action_type)
            return

        logger.info("Advisor executed action: %s (%s)", action_type, notion_id or "new")

    except Exception as exc:
        logger.error("Advisor: failed to execute action %s: %s", action_type, exc)
        raise


def _patch_snapshot(collection: str, notion_id: str, changes: dict) -> None:
    """Update the in-session snapshot record matching `notion_id` with `changes`."""
    records = _session["notion_snapshot"].get(collection, [])
    for record in records:
        if record.get("id") == notion_id or record.get("notion_id") == notion_id:
            record.update(changes)
            return
