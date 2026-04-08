"""
tests/test_notion_client.py

Tests for notion_client.py property builders, extractors, and page parsers.
No Notion API calls are made — all tests operate on plain dicts.
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import notion_client as nc


# ---------------------------------------------------------------------------
# Property builders
# ---------------------------------------------------------------------------

class TestPropSelect:
    def test_none(self):
        assert nc._prop_select(None) == {"select": None}

    def test_value(self):
        assert nc._prop_select("Done") == {"select": {"name": "Done"}}


class TestPropMultiSelect:
    def test_empty(self):
        assert nc._prop_multi_select([]) == {"multi_select": []}

    def test_none_coerced(self):
        assert nc._prop_multi_select(None) == {"multi_select": []}

    def test_values(self):
        result = nc._prop_multi_select(["Alice", "Bob"])
        assert result == {"multi_select": [{"name": "Alice"}, {"name": "Bob"}]}


class TestPropDate:
    def test_none(self):
        assert nc._prop_date(None) == {"date": None}

    def test_empty_string(self):
        assert nc._prop_date("") == {"date": None}

    def test_iso_date(self):
        assert nc._prop_date("2024-04-01") == {"date": {"start": "2024-04-01"}}


class TestPropCheckbox:
    def test_true(self):
        assert nc._prop_checkbox(True) == {"checkbox": True}

    def test_false(self):
        assert nc._prop_checkbox(False) == {"checkbox": False}

    def test_truthy_coerced(self):
        assert nc._prop_checkbox(1) == {"checkbox": True}


class TestPropRichText:
    def test_none(self):
        assert nc._prop_rich_text(None) == {"rich_text": []}

    def test_empty_string(self):
        assert nc._prop_rich_text("") == {"rich_text": []}

    def test_text(self):
        result = nc._prop_rich_text("hello world")
        assert result == {"rich_text": [{"type": "text", "text": {"content": "hello world"}}]}


class TestPropTitle:
    def test_title(self):
        result = nc._prop_title("My Item")
        assert result == {"title": [{"type": "text", "text": {"content": "My Item"}}]}

    def test_empty(self):
        result = nc._prop_title("")
        assert result == {"title": [{"type": "text", "text": {"content": ""}}]}


# ---------------------------------------------------------------------------
# Property extractors
# ---------------------------------------------------------------------------

class TestExtractSelect:
    def test_missing(self):
        assert nc._extract_select({}) is None

    def test_null_select(self):
        assert nc._extract_select({"select": None}) is None

    def test_value(self):
        assert nc._extract_select({"select": {"name": "Open"}}) == "Open"


class TestExtractMultiSelect:
    def test_missing(self):
        assert nc._extract_multi_select({}) == []

    def test_empty(self):
        assert nc._extract_multi_select({"multi_select": []}) == []

    def test_values(self):
        prop = {"multi_select": [{"name": "Alice"}, {"name": "Bob"}]}
        assert nc._extract_multi_select(prop) == ["Alice", "Bob"]


class TestExtractDate:
    def test_missing(self):
        assert nc._extract_date({}) is None

    def test_null_date(self):
        assert nc._extract_date({"date": None}) is None

    def test_value(self):
        assert nc._extract_date({"date": {"start": "2024-04-01"}}) == "2024-04-01"


class TestExtractRichText:
    def test_missing(self):
        assert nc._extract_rich_text({}) == ""

    def test_empty(self):
        assert nc._extract_rich_text({"rich_text": []}) == ""

    def test_single_block(self):
        prop = {"rich_text": [{"plain_text": "hello"}]}
        assert nc._extract_rich_text(prop) == "hello"

    def test_multiple_blocks_concatenated(self):
        prop = {"rich_text": [{"plain_text": "hello "}, {"plain_text": "world"}]}
        assert nc._extract_rich_text(prop) == "hello world"


class TestExtractTitle:
    def test_missing(self):
        assert nc._extract_title({}) == ""

    def test_value(self):
        prop = {"title": [{"plain_text": "My Task"}]}
        assert nc._extract_title(prop) == "My Task"

    def test_multiple_blocks(self):
        prop = {"title": [{"plain_text": "My "}, {"plain_text": "Task"}]}
        assert nc._extract_title(prop) == "My Task"


class TestExtractCheckbox:
    def test_missing(self):
        assert nc._extract_checkbox({}) is False

    def test_false(self):
        assert nc._extract_checkbox({"checkbox": False}) is False

    def test_true(self):
        assert nc._extract_checkbox({"checkbox": True}) is True


# ---------------------------------------------------------------------------
# Page parsers — fixture helpers
# ---------------------------------------------------------------------------

def _make_item_page(
    page_id="item-001",
    title="Fix login bug",
    type_="Task",
    status="Open",
    owner="Elie",
    priority="P1",
    due="2024-04-10",
    source="System",
    risk_flag=False,
    notes="Some notes",
):
    return {
        "id": page_id,
        "properties": {
            "Title":       {"title": [{"plain_text": title}]},
            "Type":        {"select": {"name": type_}},
            "Status":      {"select": {"name": status}},
            "Owner":       {"select": {"name": owner}},
            "Priority":    {"select": {"name": priority}},
            "Due":         {"date": {"start": due}},
            "Source":      {"select": {"name": source}},
            "Risk Flag":   {"checkbox": risk_flag},
            "Notes":       {"rich_text": [{"plain_text": notes}]},
            "Created":     {"created_time": "2024-01-01T00:00:00.000Z"},
            "Last edited": {"last_edited_time": "2024-04-01T00:00:00.000Z"},
        },
    }


def _make_decision_page(
    page_id="dec-001",
    title="Use Postgres",
    status="Made",
    made_by="Elie",
    date_made="2024-04-01",
    communicate_to=None,
    communicated=False,
    context="We evaluated options",
    outcome="Chose Postgres for reliability",
    source="System",
):
    return {
        "id": page_id,
        "properties": {
            "Title":          {"title": [{"plain_text": title}]},
            "Status":         {"select": {"name": status}},
            "Made by":        {"select": {"name": made_by}},
            "Date made":      {"date": {"start": date_made}},
            "Communicate to": {"multi_select": [{"name": p} for p in (communicate_to or [])]},
            "Communicated":   {"checkbox": communicated},
            "Context":        {"rich_text": [{"plain_text": context}]},
            "Outcome":        {"rich_text": [{"plain_text": outcome}]},
            "Source":         {"select": {"name": source}},
            "Created":        {"created_time": "2024-01-01T00:00:00.000Z"},
        },
    }


def _make_conversation_page(
    page_id="conv-001",
    topic="Discuss timeline",
    with_="Alice",
    status="Pending",
    priority="P2",
    due_by="2024-04-15",
    nudge_date=None,
    initiated="2024-04-01",
    outcome="",
    blocks=None,
    notes="Follow up needed",
    source="System",
):
    return {
        "id": page_id,
        "properties": {
            "Topic":      {"title": [{"plain_text": topic}]},
            "With":       {"select": {"name": with_}},
            "Status":     {"select": {"name": status}},
            "Priority":   {"select": {"name": priority}},
            "Due by":     {"date": {"start": due_by}},
            "Nudge date": {"date": {"start": nudge_date} if nudge_date else None} if False else {"date": None},
            "Initiated":  {"date": {"start": initiated}},
            "Outcome":    {"rich_text": []},
            "Blocks":     {"relation": [{"id": b} for b in (blocks or [])]},
            "Notes":      {"rich_text": [{"plain_text": notes}]},
            "Source":     {"select": {"name": source}},
            "Created":    {"created_time": "2024-01-01T00:00:00.000Z"},
        },
    }


class TestParseItemPage:
    def test_all_fields_populated(self):
        page = _make_item_page()
        result = nc._parse_item_page(page)
        assert result["id"] == "item-001"
        assert result["title"] == "Fix login bug"
        assert result["type"] == "Task"
        assert result["status"] == "Open"
        assert result["owner"] == "Elie"
        assert result["priority"] == "P1"
        assert result["due"] == "2024-04-10"
        assert result["source"] == "System"
        assert result["risk_flag"] is False
        assert result["notes"] == "Some notes"

    def test_risk_flag_true(self):
        page = _make_item_page(risk_flag=True)
        assert nc._parse_item_page(page)["risk_flag"] is True

    def test_missing_optional_fields(self):
        page = {
            "id": "item-002",
            "properties": {
                "Title": {"title": [{"plain_text": "Minimal item"}]},
            },
        }
        result = nc._parse_item_page(page)
        assert result["title"] == "Minimal item"
        assert result["status"] is None
        assert result["due"] is None
        assert result["notes"] == ""


class TestParseDecisionPage:
    def test_all_fields_populated(self):
        page = _make_decision_page(communicate_to=["Alice", "Bob"])
        result = nc._parse_decision_page(page)
        assert result["id"] == "dec-001"
        assert result["title"] == "Use Postgres"
        assert result["status"] == "Made"
        assert result["made_by"] == "Elie"
        assert result["date_made"] == "2024-04-01"
        assert result["communicate_to"] == ["Alice", "Bob"]
        assert result["communicated"] is False
        assert result["context"] == "We evaluated options"
        assert result["outcome"] == "Chose Postgres for reliability"

    def test_communicated_true(self):
        page = _make_decision_page(communicated=True)
        assert nc._parse_decision_page(page)["communicated"] is True

    def test_no_recipients(self):
        page = _make_decision_page(communicate_to=[])
        assert nc._parse_decision_page(page)["communicate_to"] == []


class TestParseConversationPage:
    def test_all_fields_populated(self):
        page = _make_conversation_page(blocks=["item-001", "item-002"])
        result = nc._parse_conversation_page(page)
        assert result["id"] == "conv-001"
        assert result["topic"] == "Discuss timeline"
        assert result["with"] == "Alice"
        assert result["status"] == "Pending"
        assert result["priority"] == "P2"
        assert result["due_by"] == "2024-04-15"
        assert result["blocks"] == ["item-001", "item-002"]
        assert result["notes"] == "Follow up needed"

    def test_no_blocks(self):
        page = _make_conversation_page()
        assert nc._parse_conversation_page(page)["blocks"] == []
