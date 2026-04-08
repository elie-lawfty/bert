"""
tests/test_orchestrator.py

Tests for orchestrator.py pure functions:
  - _cache_is_fresh
  - _disk_cache_is_today
  - _strip_code_fences
  - _compute_overview_weeks
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from datetime import datetime, timedelta, date
from unittest.mock import patch

import orchestrator


# ---------------------------------------------------------------------------
# _cache_is_fresh
# ---------------------------------------------------------------------------

class TestCacheIsFresh:
    def test_none_returns_false(self):
        assert orchestrator._cache_is_fresh(None) is False

    def test_just_now_returns_true(self):
        assert orchestrator._cache_is_fresh(datetime.utcnow()) is True

    def test_within_ttl_returns_true(self):
        ts = datetime.utcnow() - timedelta(hours=3)
        assert orchestrator._cache_is_fresh(ts) is True

    def test_exactly_at_ttl_boundary_is_stale(self):
        # TTL is 4 hours; exactly 4 hours old should be stale
        ts = datetime.utcnow() - timedelta(hours=4)
        assert orchestrator._cache_is_fresh(ts) is False

    def test_beyond_ttl_returns_false(self):
        ts = datetime.utcnow() - timedelta(hours=5)
        assert orchestrator._cache_is_fresh(ts) is False


# ---------------------------------------------------------------------------
# _disk_cache_is_today
# ---------------------------------------------------------------------------

class TestDiskCacheIsToday:
    def test_none_returns_false(self):
        assert orchestrator._disk_cache_is_today(None) is False

    def test_now_returns_true(self):
        assert orchestrator._disk_cache_is_today(datetime.utcnow()) is True

    def test_earlier_today_returns_true(self):
        ts = datetime.utcnow().replace(hour=0, minute=1, second=0, microsecond=0)
        assert orchestrator._disk_cache_is_today(ts) is True

    def test_yesterday_returns_false(self):
        ts = datetime.utcnow() - timedelta(days=1)
        assert orchestrator._disk_cache_is_today(ts) is False

    def test_tomorrow_returns_false(self):
        ts = datetime.utcnow() + timedelta(days=1)
        assert orchestrator._disk_cache_is_today(ts) is False


# ---------------------------------------------------------------------------
# _strip_code_fences
# ---------------------------------------------------------------------------

class TestStripCodeFences:
    def test_plain_text_unchanged(self):
        text = "just plain text"
        assert orchestrator._strip_code_fences(text) == "just plain text"

    def test_json_in_array(self):
        text = '[{"key": "value"}]'
        assert orchestrator._strip_code_fences(text) == '[{"key": "value"}]'

    def test_strips_json_fence(self):
        text = "```json\n[{\"key\": \"value\"}]\n```"
        result = orchestrator._strip_code_fences(text)
        assert result == '[{"key": "value"}]'

    def test_strips_bare_fence(self):
        text = "```\n[{\"key\": \"value\"}]\n```"
        result = orchestrator._strip_code_fences(text)
        assert result == '[{"key": "value"}]'

    def test_multiline_content_preserved(self):
        text = "```json\n[\n  {\"a\": 1},\n  {\"b\": 2}\n]\n```"
        result = orchestrator._strip_code_fences(text)
        assert result == '[\n  {"a": 1},\n  {"b": 2}\n]'

    def test_strips_leading_trailing_whitespace(self):
        text = "  [1, 2, 3]  "
        assert orchestrator._strip_code_fences(text) == "[1, 2, 3]"

    def test_empty_string(self):
        assert orchestrator._strip_code_fences("") == ""


# ---------------------------------------------------------------------------
# _compute_overview_weeks
# ---------------------------------------------------------------------------

def _monday(d: date) -> date:
    """Return the Monday of the week containing d."""
    return d - timedelta(days=d.weekday())


class TestComputeOverviewWeeks:
    def test_returns_eight_weeks_by_default(self):
        weeks = orchestrator._compute_overview_weeks()
        assert len(weeks) == 8

    def test_returns_n_weeks(self):
        for n in [1, 4, 12]:
            assert len(orchestrator._compute_overview_weeks(n)) == n

    def test_each_week_has_required_keys(self):
        for week in orchestrator._compute_overview_weeks():
            assert "label" in week
            assert "start" in week
            assert "end" in week

    def test_weeks_are_consecutive_mondays(self):
        weeks = orchestrator._compute_overview_weeks(4)
        for i in range(1, len(weeks)):
            prev_start = date.fromisoformat(weeks[i - 1]["start"])
            curr_start = date.fromisoformat(weeks[i]["start"])
            assert (curr_start - prev_start).days == 7

    def test_start_is_always_monday(self):
        for week in orchestrator._compute_overview_weeks():
            d = date.fromisoformat(week["start"])
            assert d.weekday() == 0, f"{d} is not a Monday"

    def test_end_is_always_friday(self):
        for week in orchestrator._compute_overview_weeks():
            d = date.fromisoformat(week["end"])
            assert d.weekday() == 4, f"{d} is not a Friday"

    def _patch_today(self, fake_today: date):
        """Patch datetime.date.today() as used inside _compute_overview_weeks."""
        import datetime as dt_module
        real_date = dt_module.date

        class FakeDate(real_date):
            @classmethod
            def today(cls):
                return fake_today

        return patch("datetime.date", FakeDate)

    def test_mon_to_wed_starts_this_week(self):
        a_monday = date(2026, 4, 6)  # Known Monday
        for offset in [0, 1, 2]:    # Mon, Tue, Wed
            fake_today = a_monday + timedelta(days=offset)
            with self._patch_today(fake_today):
                weeks = orchestrator._compute_overview_weeks(1)
            first_start = date.fromisoformat(weeks[0]["start"])
            assert first_start == a_monday, (
                f"On {fake_today}, expected {a_monday}, got {first_start}"
            )

    def test_thu_to_sun_starts_next_week(self):
        a_monday = date(2026, 4, 6)
        next_monday = a_monday + timedelta(days=7)
        for offset in [3, 4, 5, 6]:  # Thu, Fri, Sat, Sun
            fake_today = a_monday + timedelta(days=offset)
            with self._patch_today(fake_today):
                weeks = orchestrator._compute_overview_weeks(1)
            first_start = date.fromisoformat(weeks[0]["start"])
            assert first_start == next_monday, (
                f"On {fake_today}, expected {next_monday}, got {first_start}"
            )

    def test_same_month_label_format(self):
        # Week Apr 6–10 entirely within April
        a_monday = date(2026, 4, 6)
        with self._patch_today(a_monday):
            weeks = orchestrator._compute_overview_weeks(1)
        assert weeks[0]["label"] == "Apr 6–10"

    def test_cross_month_label_format(self):
        # Week Apr 27 – May 1 spans two months
        cross_monday = date(2026, 4, 27)
        with self._patch_today(cross_monday):
            weeks = orchestrator._compute_overview_weeks(1)
        assert weeks[0]["label"] == "Apr 27–May 1"
