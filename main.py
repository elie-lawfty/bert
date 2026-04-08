"""
main.py — Flask application entry point for Virtual TPM.

Serves the single-page dashboard and all API routes.
Starts the background scheduler on startup.

Routes:
  GET  /                        Serve dashboard.html
  GET  /api/morning             Return cached morning brief (generate if stale)
  GET  /api/evening             Return cached evening brief (generate if stale)
  GET  /api/refresh-morning     Force regenerate morning brief
  GET  /api/refresh-evening     Force regenerate evening brief
  POST /api/process             Brain dump: { content, input_type, extra_context, history }
  GET  /api/items               All open items from Notion
  GET  /api/conversations       All pending conversations from Notion
  GET  /api/decisions           All uncommunicated decisions from Notion
  PATCH /api/item/<id>          Update item status/priority
  PATCH /api/conversation/<id>  Update conversation status/outcome
  PATCH /api/decision/<id>      Mark decision as communicated
  GET  /api/calendar/today      Today's calendar events
  GET  /api/status              Health check: integration status for all sources
"""

import logging
import os
from datetime import date, timedelta

from dotenv import load_dotenv
import json as _json

from flask import Flask, Response, jsonify, render_template, request, send_from_directory, stream_with_context

load_dotenv()

APP_NAME = os.getenv("VTPM_NAME", "Virtual TPM")

import notion_client
import prompts
import calendar_client
import basecamp_client
import orchestrator
import scheduler
import advisor

_log_format = "%(asctime)s %(levelname)s %(name)s — %(message)s"
_file_handler = logging.FileHandler("vtpm.log")
_file_handler.setFormatter(logging.Formatter(_log_format))
_console_handler = logging.StreamHandler()
_console_handler.setFormatter(logging.Formatter(_log_format))

logging.basicConfig(level=logging.INFO, handlers=[_console_handler, _file_handler])
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "dev-secret-change-me")


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    """Serve the single-page dashboard."""
    return render_template("dashboard.html", app_name=APP_NAME)


@app.route("/favicon.ico")
def favicon():
    return send_from_directory(app.static_folder, "favicon.png", mimetype="image/png")


# ---------------------------------------------------------------------------
# Brief endpoints
# ---------------------------------------------------------------------------

def _brief_response(brief, ts):
    """Wrap a brief dict with its generation timestamp for the frontend."""
    result = dict(brief)
    result["_generated_at"] = ts.isoformat() if ts else None
    return jsonify(result)


@app.route("/api/morning")
def api_morning():
    """Return the cached morning brief, or {status: no_cache} if none exists today."""
    try:
        brief = orchestrator.get_morning_brief(force=False)
        if brief is None:
            return jsonify({"status": "no_cache"})
        return _brief_response(brief, orchestrator._morning_brief_timestamp)
    except Exception as exc:
        logger.error("/api/morning failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


@app.route("/api/evening")
def api_evening():
    """Return the cached evening brief, or {status: no_cache} if none exists today."""
    try:
        brief = orchestrator.get_evening_brief(force=False)
        if brief is None:
            return jsonify({"status": "no_cache"})
        return _brief_response(brief, orchestrator._evening_brief_timestamp)
    except Exception as exc:
        logger.error("/api/evening failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


@app.route("/api/refresh-morning")
def api_refresh_morning():
    """Force-regenerate the morning brief and return it."""
    try:
        brief = orchestrator.get_morning_brief(force=True)
        return _brief_response(brief, orchestrator._morning_brief_timestamp)
    except Exception as exc:
        logger.error("/api/refresh-morning failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


@app.route("/api/refresh-evening")
def api_refresh_evening():
    """Force-regenerate the evening brief and return it."""
    try:
        brief = orchestrator.get_evening_brief(force=True)
        return _brief_response(brief, orchestrator._evening_brief_timestamp)
    except Exception as exc:
        logger.error("/api/refresh-evening failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


@app.route("/api/weekly")
def api_weekly():
    """Return the cached weekly review, or {status: no_cache} if none exists today."""
    try:
        review = orchestrator.get_weekly_review(force=False)
        if review is None:
            return jsonify({"status": "no_cache"})
        return _brief_response(review, orchestrator._weekly_review_timestamp)
    except Exception as exc:
        logger.error("/api/weekly failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


@app.route("/api/refresh-weekly")
def api_refresh_weekly():
    """Force-regenerate the weekly review and return it."""
    try:
        review = orchestrator.get_weekly_review(force=True)
        return _brief_response(review, orchestrator._weekly_review_timestamp)
    except Exception as exc:
        logger.error("/api/refresh-weekly failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


@app.route("/api/overview")
def api_overview():
    """Return the cached roadmap overview, or {status: no_cache} if none exists today."""
    try:
        result = orchestrator.get_overview(force=False)
        if result is None:
            return jsonify({"status": "no_cache"})
        return _brief_response(result, orchestrator._overview_timestamp)
    except Exception as exc:
        logger.error("/api/overview failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


@app.route("/api/refresh-overview")
def api_refresh_overview():
    """Force-regenerate the roadmap overview and return it."""
    try:
        result = orchestrator.get_overview(force=True)
        return _brief_response(result, orchestrator._overview_timestamp)
    except Exception as exc:
        logger.error("/api/refresh-overview failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


# ---------------------------------------------------------------------------
# Brain dump
# ---------------------------------------------------------------------------

@app.route("/api/process", methods=["POST"])
def api_process():
    """
    Process a brain dump submission (streaming SSE).

    Expected JSON body:
      {
        "content":       str,   # raw pasted content
        "input_type":    str,   # e.g. "Meeting transcript"
        "extra_context": str,   # optional additional context
        "history":       list   # list of {role, content} dicts
      }

    Streams SSE events:
      data: {"type": "token", "text": str}
      data: {"type": "done",  "result": {"type": "items"|"question", ...}}
      data: {"type": "error", "error": str}
    """
    body = request.get_json(force=True, silent=True) or {}
    content = body.get("content", "")
    input_type = body.get("input_type", "Other")
    extra_context = body.get("extra_context", "")
    history = body.get("history", [])

    if not content.strip():
        return jsonify({"error": "content is required"}), 400

    def generate():
        try:
            for event in orchestrator.stream_input(content, input_type, extra_context, history):
                yield f"data: {_json.dumps(event)}\n\n"
        except Exception as exc:
            logger.error("/api/process SSE failed: %s", exc)
            yield f"data: {_json.dumps({'type': 'error', 'error': str(exc)})}\n\n"

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


@app.route("/api/file", methods=["POST"])
def api_file():
    """
    Write confirmed brain dump items to Notion after staging review.

    Expected JSON body:
      { "items": [ ...reviewed item dicts... ] }

    Returns:
      { "items_filed": [ { entity, title, notion_id, skipped, ...meta } ] }
    """
    body = request.get_json(force=True, silent=True) or {}
    items = body.get("items", [])
    if not items:
        return jsonify({"error": "items is required"}), 400
    try:
        filed = orchestrator.file_items(items)
        return jsonify({"items_filed": filed})
    except Exception as exc:
        logger.error("/api/file failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


# ---------------------------------------------------------------------------
# Notion data read endpoints
# ---------------------------------------------------------------------------

@app.route("/api/items")
def api_items():
    """Return all open items from Notion."""
    try:
        items = notion_client.get_open_items()
        return jsonify(items)
    except Exception as exc:
        logger.error("/api/items failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


@app.route("/api/conversations")
def api_conversations():
    """Return all pending conversations from Notion."""
    try:
        convs = notion_client.get_pending_conversations()
        return jsonify(convs)
    except Exception as exc:
        logger.error("/api/conversations failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


@app.route("/api/decisions")
def api_decisions():
    """Return all uncommunicated decisions from Notion."""
    try:
        decisions = notion_client.get_uncommunicated_decisions()
        return jsonify(decisions)
    except Exception as exc:
        logger.error("/api/decisions failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


# ---------------------------------------------------------------------------
# Notion data update endpoints
# ---------------------------------------------------------------------------

@app.route("/api/item/<item_id>", methods=["PATCH"])
def api_update_item(item_id: str):
    """
    Update an item's status or priority inline.

    Expected JSON body: { "status": str }
    """
    body = request.get_json(force=True, silent=True) or {}
    status = body.get("status")

    if not status:
        return jsonify({"error": "status is required"}), 400

    try:
        notion_client.update_item_status(item_id, status)
        return jsonify({"ok": True})
    except Exception as exc:
        logger.error("/api/item/%s PATCH failed: %s", item_id, exc)
        return jsonify({"error": str(exc)}), 500


@app.route("/api/conversation/<conv_id>", methods=["PATCH"])
def api_update_conversation(conv_id: str):
    """
    Update a conversation's status or outcome.

    Expected JSON body: { "status": str, "outcome": str (optional) }
    Special action "nudge": sets Status = Nudge sent and bumps nudge_date +3 days.
    """
    body = request.get_json(force=True, silent=True) or {}
    action = body.get("action")
    status = body.get("status")
    outcome = body.get("outcome")

    try:
        if action == "nudge":
            new_nudge = (date.today() + timedelta(days=3)).isoformat()
            notion_client.update_conversation_status(conv_id, "Nudge sent")
            notion_client.update_conversation_nudge_date(conv_id, new_nudge)
        elif status:
            notion_client.update_conversation_status(conv_id, status, outcome)
        else:
            return jsonify({"error": "status or action is required"}), 400
        return jsonify({"ok": True})
    except Exception as exc:
        logger.error("/api/conversation/%s PATCH failed: %s", conv_id, exc)
        return jsonify({"error": str(exc)}), 500


@app.route("/api/decision/<decision_id>", methods=["PATCH"])
def api_update_decision(decision_id: str):
    """
    Update a decision.

    Expected JSON body: { "action": "communicated" | "archive" }
    - communicated: sets Communicated = True
    - archive:      sets Status = Archived
    """
    body = request.get_json(force=True, silent=True) or {}
    action = body.get("action", "communicated")
    try:
        if action == "archive":
            notion_client.update_decision(decision_id, {"status": "Archived"})
        else:
            notion_client.mark_decision_communicated(decision_id)
        return jsonify({"ok": True})
    except Exception as exc:
        logger.error("/api/decision/%s PATCH failed: %s", decision_id, exc)
        return jsonify({"error": str(exc)}), 500


@app.route("/api/decision/<decision_id>/context")
def api_decision_context(decision_id: str):
    """
    Return a Claude-generated inline context summary for a decision card.

    Fetches the full decision record from Notion, then asks Claude to explain
    what was decided, why the recipients need to know, and how to communicate it.
    """
    try:
        decision = notion_client.get_decision(decision_id)
        context_page = notion_client.get_context_page()
        import json as _json
        from datetime import datetime as _dt
        prompt_text = prompts.DECISION_CONTEXT.format(
            SYSTEM_BASE=prompts.SYSTEM_BASE,
            date=_dt.now().strftime("%Y-%m-%d"),
            context_page=context_page,
            decision=_json.dumps(decision, indent=2, default=str),
        )
        import anthropic as _anthropic
        client = _anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        response = client.messages.create(
            model="claude-opus-4-6",
            max_tokens=512,
            system=prompts.SYSTEM_BASE,
            messages=[{"role": "user", "content": prompt_text}],
        )
        return jsonify({"context": response.content[0].text.strip()})
    except Exception as exc:
        logger.error("/api/decision/%s/context failed: %s", decision_id, exc)
        return jsonify({"error": str(exc)}), 500


# ---------------------------------------------------------------------------
# Reschedule
# ---------------------------------------------------------------------------

@app.route("/api/reschedule", methods=["POST"])
def api_reschedule():
    """
    Reschedule an item or conversation: update the due date and append a note.

    Expected JSON body:
      {
        "notion_id":    str,
        "type":         "item" | "conversation",
        "current_date": str,   # ISO date being replaced (for the note)
        "new_date":     str,   # ISO date to set
        "reason":       str    # optional reason text
      }

    Fetches the current record to preserve existing notes, appends a reschedule
    note in the format "[Rescheduled YYYY-MM-DD → YYYY-MM-DD: reason]", and
    writes back the new due date + updated notes.
    """
    body = request.get_json(force=True, silent=True) or {}
    notion_id = body.get("notion_id", "").strip()
    entity_type = body.get("type", "").strip()
    current_date = body.get("current_date", "")
    new_date = body.get("new_date", "").strip()
    reason = body.get("reason", "").strip()

    if not notion_id or not entity_type or not new_date:
        return jsonify({"error": "notion_id, type, and new_date are required"}), 400
    if entity_type not in ("item", "conversation"):
        return jsonify({"error": "type must be item or conversation"}), 400

    note_suffix = f"\n[Rescheduled {current_date} → {new_date}"
    if reason:
        note_suffix += f": {reason}"
    note_suffix += "]"

    try:
        if entity_type == "item":
            record = notion_client.get_item(notion_id)
            new_notes = (record.get("notes") or "") + note_suffix
            notion_client.update_item(notion_id, {"due": new_date, "notes": new_notes})
        else:
            record = notion_client.get_conversation(notion_id)
            new_notes = (record.get("notes") or "") + note_suffix
            notion_client.update_conversation(notion_id, {"due_by": new_date, "notes": new_notes})
        return jsonify({"ok": True})
    except Exception as exc:
        logger.error("/api/reschedule failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


# ---------------------------------------------------------------------------
# Calendar
# ---------------------------------------------------------------------------

@app.route("/api/calendar/today")
def api_calendar_today():
    """Return today's calendar events."""
    try:
        events = calendar_client.get_todays_events()
        return jsonify(events)
    except Exception as exc:
        logger.error("/api/calendar/today failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


@app.route("/api/config")
def api_config():
    return jsonify({"app_name": APP_NAME})


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

@app.route("/api/stats")
def api_stats():
    """
    Return item counts with urgency and bandwidth color coding for the header.

    Response:
      {
        "attention_count": int,   # P1 or overdue items
        "attention_color": "green"|"amber"|"red",
        "total_count":     int,   # all open items
        "bandwidth_color": "green"|"amber"|"red"
      }
    """
    try:
        items = notion_client.get_open_items()
        today = date.today()
        today_str = today.isoformat()
        in_three_days = (today + timedelta(days=3)).isoformat()

        attention_items = []
        any_p1_overdue = False
        any_p1 = False
        any_approaching = False

        for item in items:
            priority = item.get("priority", "")
            due = item.get("due")
            is_p1 = priority == "P1"
            is_overdue = bool(due and due < today_str)
            is_approaching = bool(due and today_str <= due <= in_three_days)

            if is_p1 or is_overdue:
                attention_items.append(item)

            if is_p1 and is_overdue:
                any_p1_overdue = True
            if is_p1:
                any_p1 = True
            if is_approaching:
                any_approaching = True

        if any_p1_overdue:
            attention_color = "red"
        elif any_p1 or any_approaching:
            attention_color = "amber"
        else:
            attention_color = "green"

        total = len(items)
        if total >= 18:
            bandwidth_color = "red"
        elif total >= 9:
            bandwidth_color = "amber"
        else:
            bandwidth_color = "green"

        return jsonify({
            "attention_count": len(attention_items),
            "attention_color": attention_color,
            "total_count": total,
            "bandwidth_color": bandwidth_color,
        })
    except Exception as exc:
        logger.error("/api/stats failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


# ---------------------------------------------------------------------------
# Advisor
# ---------------------------------------------------------------------------

@app.route("/api/advisor/session", methods=["POST"])
def api_advisor_session():
    """Create a new Advisor session (lazy — no Notion fetch until first message)."""
    try:
        result = advisor.start_session()
        return jsonify(result)
    except Exception as exc:
        logger.error("/api/advisor/session failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


@app.route("/api/advisor/message", methods=["POST"])
def api_advisor_message():
    """
    Send a message to the Advisor (streaming SSE).
    Body: { session_id: str, message: str }

    Streams SSE events:
      data: {"type": "loading",        "message": str}
      data: {"type": "context_loaded", "counts": dict}
      data: {"type": "token",          "text": str, "display": str}
      data: {"type": "done",           "message": str, "pending_action": str|null}
      data: {"type": "error",          "error": str}
    """
    body = request.get_json(force=True, silent=True) or {}
    session_id = body.get("session_id", "").strip()
    message = body.get("message", "").strip()
    if not session_id:
        return jsonify({"error": "session_id is required"}), 400
    if not message:
        return jsonify({"error": "message is required"}), 400

    def generate():
        try:
            for event in advisor.stream_message(session_id, message):
                yield f"data: {_json.dumps(event)}\n\n"
        except Exception as exc:
            logger.error("/api/advisor/message SSE failed: %s", exc)
            yield f"data: {_json.dumps({'type': 'error', 'error': str(exc)})}\n\n"

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


@app.route("/api/advisor/sessions")
def api_advisor_sessions():
    """Return metadata for all advisor sessions, newest first."""
    try:
        return jsonify(advisor.list_sessions())
    except Exception as exc:
        logger.error("/api/advisor/sessions failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


@app.route("/api/advisor/sessions/<session_id>")
def api_advisor_session_history(session_id: str):
    """Return full message history for one session (read-only viewer)."""
    try:
        data = advisor.get_session_history(session_id)
        if data is None:
            return jsonify({"error": "Session not found"}), 404
        return jsonify(data)
    except Exception as exc:
        logger.error("/api/advisor/sessions/%s failed: %s", session_id, exc)
        return jsonify({"error": str(exc)}), 500


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

@app.route("/api/status")
def api_status():
    """
    Return integration status for all data sources.

    Each source is marked "ok" or "error" with a brief message.
    Does not fail the endpoint — always returns 200 with per-source status.
    """
    status = {}

    # Notion
    try:
        notion_client.get_context_page()
        status["notion"] = {"ok": True}
    except Exception as exc:
        status["notion"] = {"ok": False, "error": str(exc)}

    # Google Calendar
    try:
        calendar_client.get_todays_events()
        status["calendar"] = {"ok": True}
    except Exception as exc:
        status["calendar"] = {"ok": False, "error": str(exc)}

    # Basecamp
    try:
        basecamp_client.get_my_todos()
        status["basecamp"] = {"ok": True}
    except Exception as exc:
        status["basecamp"] = {"ok": False, "error": str(exc)}

    # Anthropic API key present
    if os.getenv("ANTHROPIC_API_KEY"):
        status["anthropic"] = {"ok": True}
    else:
        status["anthropic"] = {"ok": False, "error": "ANTHROPIC_API_KEY not set"}

    return jsonify(status)


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    port = int(os.getenv("FLASK_PORT", "5000"))
    use_reloader = os.getenv("FLASK_RELOADER", "true").lower() == "true"

    # Flask's reloader runs the process twice (watcher + server child).
    # Only start the scheduler in the actual server process to avoid duplicates.
    if not use_reloader or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        scheduler.start_scheduler()

    logger.info("Virtual TPM starting on port %d (reloader: %s)", port, use_reloader)
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=use_reloader)
