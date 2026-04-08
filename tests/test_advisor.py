"""
tests/test_advisor.py

Tests for advisor.py session lifecycle and message handling.

Notion and Claude API calls are fully mocked — no external calls are made.
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
from unittest.mock import MagicMock, patch
from datetime import datetime

import advisor


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _clear_sessions():
    """Wipe the module-level session registry between tests."""
    advisor._sessions.clear()


def _fake_snapshot():
    return {
        "items": [],
        "conversations": [],
        "decisions": [],
        "context_page": "Project context",
        "memory_page": "Memory page",
    }


def _seed_session(session_id: str, title=None, with_snapshot=True):
    """Insert a ready-to-use session into the registry."""
    advisor._sessions[session_id] = {
        "notion_snapshot": _fake_snapshot() if with_snapshot else None,
        "history": [],
        "pending_action": None,
        "title": title,
        "created_at": datetime.utcnow().isoformat(),
        "notion_counts": {"items": 0, "conversations": 0, "decisions": 0} if with_snapshot else None,
    }


def _make_mock_stream(texts: list[str]):
    """Return a context-manager mock that yields the given text chunks."""
    mock_stream = MagicMock()
    mock_stream.__enter__ = MagicMock(return_value=mock_stream)
    mock_stream.__exit__ = MagicMock(return_value=False)
    mock_stream.text_stream = iter(texts)
    return mock_stream


@pytest.fixture(autouse=True)
def clean_sessions():
    """Clear sessions before every test."""
    _clear_sessions()
    yield
    _clear_sessions()


# ---------------------------------------------------------------------------
# Session creation
# ---------------------------------------------------------------------------

class TestStartSession:
    def test_returns_session_id(self):
        result = advisor.start_session()
        assert "session_id" in result
        assert len(result["session_id"]) > 0

    def test_returns_created_status(self):
        result = advisor.start_session()
        assert result["status"] == "created"

    def test_session_stored_in_registry(self):
        result = advisor.start_session()
        assert result["session_id"] in advisor._sessions

    def test_two_sessions_have_different_ids(self):
        id1 = advisor.start_session()["session_id"]
        id2 = advisor.start_session()["session_id"]
        assert id1 != id2

    def test_new_session_has_no_snapshot(self):
        sid = advisor.start_session()["session_id"]
        assert advisor._sessions[sid]["notion_snapshot"] is None

    def test_new_session_has_empty_history(self):
        sid = advisor.start_session()["session_id"]
        assert advisor._sessions[sid]["history"] == []

    def test_new_session_has_no_title(self):
        sid = advisor.start_session()["session_id"]
        assert advisor._sessions[sid]["title"] is None


# ---------------------------------------------------------------------------
# list_sessions
# ---------------------------------------------------------------------------

class TestListSessions:
    def test_empty_when_no_sessions(self):
        assert advisor.list_sessions() == []

    def test_returns_all_sessions(self):
        advisor.start_session()
        advisor.start_session()
        assert len(advisor.list_sessions()) == 2

    def test_session_metadata_shape(self):
        advisor.start_session()
        sessions = advisor.list_sessions()
        s = sessions[0]
        assert "id" in s
        assert "title" in s
        assert "created_at" in s
        assert "message_count" in s

    def test_untitled_session_shown_as_new_session(self):
        advisor.start_session()
        assert advisor.list_sessions()[0]["title"] == "New session"

    def test_titled_session_shows_title(self):
        sid = advisor.start_session()["session_id"]
        advisor._sessions[sid]["title"] = "Go-live planning"
        assert advisor.list_sessions()[0]["title"] == "Go-live planning"

    def test_newest_first_ordering(self):
        sid1 = advisor.start_session()["session_id"]
        sid2 = advisor.start_session()["session_id"]
        # Force sid1 to appear older by manipulating created_at
        advisor._sessions[sid1]["created_at"] = "2020-01-01T00:00:00"
        advisor._sessions[sid2]["created_at"] = "2025-01-01T00:00:00"
        sessions = advisor.list_sessions()
        assert sessions[0]["id"] == sid2
        assert sessions[1]["id"] == sid1

    def test_message_count_only_counts_user_and_assistant(self):
        sid = advisor.start_session()["session_id"]
        advisor._sessions[sid]["history"] = [
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi"},
            {"role": "system", "content": "[internal]"},
        ]
        assert advisor.list_sessions()[0]["message_count"] == 2


# ---------------------------------------------------------------------------
# get_session_history
# ---------------------------------------------------------------------------

class TestGetSessionHistory:
    def test_returns_none_for_unknown_id(self):
        assert advisor.get_session_history("nonexistent") is None

    def test_returns_data_for_known_id(self):
        _seed_session("abc-123", title="Test session")
        result = advisor.get_session_history("abc-123")
        assert result is not None
        assert result["id"] == "abc-123"
        assert result["title"] == "Test session"

    def test_history_only_includes_user_and_assistant(self):
        _seed_session("abc-123")
        advisor._sessions["abc-123"]["history"] = [
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi"},
            {"role": "system", "content": "[internal note]"},
        ]
        result = advisor.get_session_history("abc-123")
        assert len(result["history"]) == 2
        assert all(m["role"] in ("user", "assistant") for m in result["history"])

    def test_untitled_session_shown_as_new_session(self):
        _seed_session("abc-123", title=None)
        result = advisor.get_session_history("abc-123")
        assert result["title"] == "New session"


# ---------------------------------------------------------------------------
# stream_message — session validation
# ---------------------------------------------------------------------------

class TestStreamMessageValidation:
    def test_unknown_session_yields_error(self):
        events = list(advisor.stream_message("bad-id", "hello"))
        assert len(events) == 1
        assert events[0]["type"] == "error"
        assert "not found" in events[0]["error"].lower()


# ---------------------------------------------------------------------------
# stream_message — lazy Notion fetch
# ---------------------------------------------------------------------------

class TestStreamMessageLazyFetch:
    def test_loading_and_context_loaded_events_on_first_message(self):
        sid = advisor.start_session()["session_id"]

        mock_counts = {"items": 5, "conversations": 2, "decisions": 1}

        def fake_ensure(session):
            # Simulate what the real _ensure_snapshot does
            session["notion_snapshot"] = _fake_snapshot()
            session["notion_counts"] = mock_counts
            return mock_counts

        with patch.object(advisor, "_ensure_snapshot", side_effect=fake_ensure) as mock_fetch, \
             patch("anthropic.Anthropic") as MockAnthropic:
            mock_client = MockAnthropic.return_value
            mock_client.messages.stream.return_value = _make_mock_stream(["Hello there"])

            events = list(advisor.stream_message(sid, "What's the status?"))

        event_types = [e["type"] for e in events]
        assert "loading" in event_types
        assert "context_loaded" in event_types
        mock_fetch.assert_called_once()

    def test_no_loading_event_on_subsequent_messages(self):
        sid = advisor.start_session()["session_id"]
        _seed_session(sid, with_snapshot=True)  # already has snapshot

        with patch("anthropic.Anthropic") as MockAnthropic:
            mock_client = MockAnthropic.return_value
            mock_client.messages.stream.return_value = _make_mock_stream(["Hi"])

            events = list(advisor.stream_message(sid, "Follow-up question"))

        event_types = [e["type"] for e in events]
        assert "loading" not in event_types
        assert "context_loaded" not in event_types


# ---------------------------------------------------------------------------
# stream_message — auto-titling
# ---------------------------------------------------------------------------

class TestStreamMessageAutoTitle:
    def _stream_with_mock(self, sid, message, response_text="OK"):
        with patch("anthropic.Anthropic") as MockAnthropic:
            mock_client = MockAnthropic.return_value
            mock_client.messages.stream.return_value = _make_mock_stream([response_text])
            return list(advisor.stream_message(sid, message))

    def test_title_set_from_first_message(self):
        sid = advisor.start_session()["session_id"]
        _seed_session(sid)
        self._stream_with_mock(sid, "What is the project status?")
        assert advisor._sessions[sid]["title"] == "What is the project status?"

    def test_title_truncated_at_35_chars(self):
        sid = advisor.start_session()["session_id"]
        _seed_session(sid)
        long_msg = "A" * 50
        self._stream_with_mock(sid, long_msg)
        assert advisor._sessions[sid]["title"] == "A" * 35 + "…"

    def test_short_message_no_ellipsis(self):
        sid = advisor.start_session()["session_id"]
        _seed_session(sid)
        self._stream_with_mock(sid, "Short")
        assert advisor._sessions[sid]["title"] == "Short"

    def test_title_not_overwritten_on_second_message(self):
        sid = advisor.start_session()["session_id"]
        _seed_session(sid)
        self._stream_with_mock(sid, "First message")
        self._stream_with_mock(sid, "Second message that is different")
        assert advisor._sessions[sid]["title"] == "First message"


# ---------------------------------------------------------------------------
# stream_message — pending action resolution
# ---------------------------------------------------------------------------

class TestPendingActionResolution:
    def _set_pending(self, sid, description="Update item X"):
        advisor._sessions[sid]["pending_action"] = {
            "type": "update_item",
            "notion_id": "item-001",
            "description": description,
            "changes": {"status": "Done"},
        }

    def test_confirm_word_executes_action(self):
        sid = advisor.start_session()["session_id"]
        _seed_session(sid)
        self._set_pending(sid)

        with patch.object(advisor, "_execute_action") as mock_exec, \
             patch.object(advisor, "_generate_action_ack", return_value="Done!"):
            events = list(advisor.stream_message(sid, "yes"))

        mock_exec.assert_called_once()
        assert advisor._sessions[sid]["pending_action"] is None
        done_events = [e for e in events if e["type"] == "done"]
        assert len(done_events) == 1
        assert done_events[0]["message"] == "Done!"

    def test_reject_word_cancels_without_executing(self):
        sid = advisor.start_session()["session_id"]
        _seed_session(sid)
        self._set_pending(sid)

        with patch.object(advisor, "_execute_action") as mock_exec:
            events = list(advisor.stream_message(sid, "no"))

        mock_exec.assert_not_called()
        assert advisor._sessions[sid]["pending_action"] is None
        done_events = [e for e in events if e["type"] == "done"]
        assert done_events[0]["message"] == "Cancelled."

    def test_all_confirm_words_accepted(self):
        for word in ["yes", "ok", "okay", "sure", "yep", "yeah", "confirm", "proceed"]:
            _clear_sessions()
            sid = advisor.start_session()["session_id"]
            _seed_session(sid)
            self._set_pending(sid)

            with patch.object(advisor, "_execute_action"), \
                 patch.object(advisor, "_generate_action_ack", return_value="Done"):
                events = list(advisor.stream_message(sid, word))

            done = [e for e in events if e["type"] == "done"]
            assert len(done) == 1, f"Word '{word}' did not trigger confirmation"

    def test_all_reject_words_cancel(self):
        for word in ["no", "nope", "cancel", "abort"]:
            _clear_sessions()
            sid = advisor.start_session()["session_id"]
            _seed_session(sid)
            self._set_pending(sid)

            with patch.object(advisor, "_execute_action") as mock_exec:
                events = list(advisor.stream_message(sid, word))

            mock_exec.assert_not_called(), f"Word '{word}' should not execute action"

    def test_confirm_case_insensitive(self):
        sid = advisor.start_session()["session_id"]
        _seed_session(sid)
        self._set_pending(sid)

        with patch.object(advisor, "_execute_action"), \
             patch.object(advisor, "_generate_action_ack", return_value="Done"):
            events = list(advisor.stream_message(sid, "YES"))

        done = [e for e in events if e["type"] == "done"]
        assert len(done) == 1

    def test_reject_with_redirect_falls_through_to_claude(self):
        # "don't do that, instead mark as deferred" — starts with reject but has instructions
        sid = advisor.start_session()["session_id"]
        _seed_session(sid)
        self._set_pending(sid, description="Update item")

        with patch.object(advisor, "_execute_action") as mock_exec, \
             patch("anthropic.Anthropic") as MockAnthropic:
            mock_client = MockAnthropic.return_value
            mock_client.messages.stream.return_value = _make_mock_stream(["I'll mark it deferred instead."])
            events = list(advisor.stream_message(sid, "don't do that, mark as deferred"))

        mock_exec.assert_not_called()
        # Pending should be cleared
        assert advisor._sessions[sid]["pending_action"] is None
        # Claude was called (token events present)
        assert any(e["type"] == "token" for e in events)


# ---------------------------------------------------------------------------
# stream_message — done event shape
# ---------------------------------------------------------------------------

class TestStreamMessageDoneEvent:
    def test_done_event_has_message_and_pending_action(self):
        sid = advisor.start_session()["session_id"]
        _seed_session(sid)

        with patch("anthropic.Anthropic") as MockAnthropic:
            mock_client = MockAnthropic.return_value
            mock_client.messages.stream.return_value = _make_mock_stream(["Great question."])
            events = list(advisor.stream_message(sid, "Hello"))

        done = next(e for e in events if e["type"] == "done")
        assert "message" in done
        assert "pending_action" in done
        assert done["message"] == "Great question."
        assert done["pending_action"] is None

    def test_message_added_to_history(self):
        sid = advisor.start_session()["session_id"]
        _seed_session(sid)

        with patch("anthropic.Anthropic") as MockAnthropic:
            mock_client = MockAnthropic.return_value
            mock_client.messages.stream.return_value = _make_mock_stream(["My reply."])
            list(advisor.stream_message(sid, "My question"))

        history = advisor._sessions[sid]["history"]
        roles = [m["role"] for m in history]
        assert roles == ["user", "assistant"]
        assert history[0]["content"] == "My question"
        assert history[1]["content"] == "My reply."

    def test_action_tag_stripped_from_displayed_message(self):
        sid = advisor.start_session()["session_id"]
        _seed_session(sid)

        raw = 'Sure I can do that.<action>{"type":"update_item","notion_id":"x","description":"Update","changes":{}}</action>'

        with patch("anthropic.Anthropic") as MockAnthropic:
            mock_client = MockAnthropic.return_value
            mock_client.messages.stream.return_value = _make_mock_stream([raw])
            events = list(advisor.stream_message(sid, "Please update the item"))

        done = next(e for e in events if e["type"] == "done")
        assert "<action>" not in done["message"]
        assert done["message"] == "Sure I can do that."
        assert done["pending_action"] == "Update"
