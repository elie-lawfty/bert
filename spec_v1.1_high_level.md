# Virtual TPM v1.1 — High Level Spec

> **Target version:** v1.1
> **Baseline:** v1 (tag `v1`, commit `ba2a7bd`)
> **Status:** Spec complete, implementation pending

## Overview

Two features extending the existing dashboard:

1. **Advisor tab** — conversational interface for querying and updating Notion data
2. **Header stats** — live item count with urgency and bandwidth indicators

---

## Feature 1: Advisor Tab

### Purpose

A persistent chat interface where Elie can interrogate the project state and make updates conversationally, without having to open Notion directly. Distinct from Brain Dump, which is for ingesting raw content — the Advisor is for discussion and action.

### Session model

- Notion data (items, conversations, decisions, context page) is fetched fresh when the tab is first opened or "New Session" is clicked
- Fetched data is cached for the duration of that session — no re-fetches mid-conversation
- A "New Session" button resets both the conversation history and the Notion data cache

### Capabilities

**Querying**
- Natural language questions about current project state: "What's left on the Twilio front?", "What's blocking Ken?", "Any overdue P1s?"
- Claude answers using the session's Notion snapshot as grounding

**Proposing and confirming updates**
- Claude identifies affected records and proposes a specific action before executing
- User confirms, corrects, or redirects; Claude then executes or revises
- Multi-record flows: when a topic spans several items, Claude walks through them one at a time

**Supported write operations**
| Operation | Applies to |
|---|---|
| Update status | Items, Conversations, Decisions |
| Update title | Items, Conversations |
| Update notes | Items, Conversations, Decisions |
| Update owner | Items |
| Update priority | Items |
| Mark decision communicated | Decisions |
| Create new item | Items |
| Create new conversation | Conversations |
| Create new decision | Decisions |

### Interaction pattern

Claude proposes before it acts. Example flows:

```
User:  The omnichannel model data is already on Ken's plate and he's directly communicating with FSM.
VTPM:  I see a pending conversation "Ask FSM for data model for OmniChannel/ComLog". Should I mark it as Happened?
User:  Yes
VTPM:  Done.
```

```
User:  We're not using FCT teams anymore, it's all being handled by CaptureNow.
VTPM:  I found 2 items related to this:
       - "Middleware: add FCT eligibility determination (and thus CaptureNow routing)"
       - "Middleware routing decision for CaptureNow (CN or FCT) — overflow logic"
       Want to go through each one?
User:  Yes
VTPM:  "Middleware: add FCT eligibility determination..." is an open P2 item. CaptureNow is still in scope for April-May. I'd suggest renaming it to reflect CaptureNow rather than FCT. Want to rename it?
User:  Yes, rename it
VTPM:  Done. Next: "Middleware routing decision for CaptureNow (CN or FCT) — overflow logic" — is this redundant with the first, or does it cover different scope?
...
```

### What it does NOT do

- Does not access calendar or Basecamp (Notion only, for now)
- Does not auto-execute actions without user confirmation
- Does not replace Brain Dump — paste ingestion stays in its own tab

---

## Feature 2: Header Stats

### Format

```
[x] / [y]
```

- `x` = open items currently requiring attention (P1 open or overdue, any item past due date)
- `y` = total open items across the Items database

### Color coding

**x — urgency indicator**

| Color | Condition |
|---|---|
| Red | Any P1 item is overdue |
| Amber | P1 items exist but none overdue, or any item is within 3 days of its due date |
| Green | No P1s and no items approaching deadline |

**y — bandwidth indicator**

Based on an assumed throughput of ~3 items per day (midpoint of 2–4):

| Color | Projected days of work | Item count |
|---|---|---|
| Green | < 3 days | y < 9 |
| Amber | 3–5 days | 9 ≤ y < 18 |
| Red | 6+ days | y ≥ 18 |

### Refresh

- Stats are fetched on page load and when the header is clicked
- No auto-polling — lightweight enough to refresh manually

---

## Feature 3: Morning Brief Priority Color Coding

### Purpose

Each priority card in the morning brief is color-coded so urgency is immediately visible without reading the reason text.

### Color scale

| Color | Meaning | Criteria (Claude judges) |
|---|---|---|
| Green | Should be done today, no immediate consequence if it slips | Normal P2/P3 task, no due date pressure, not blocking anything critical |
| Orange | Critical to do today | Due today, or P1 with active dependencies, or blocking another team |
| Red | Overdue and a significant risk if not tackled today | Past due date AND (risk_flag set, or blocking a downstream item, or P1 that has already slipped) |

Claude makes the urgency call based on due date, priority, risk flag, and project context — not a mechanical formula. The goal is to surface genuine risk, not flag everything red.

### Scope

Morning brief only — the "Today's priorities" section. Evening brief tomorrow-priorities are not color-coded in this release.

---

## Out of scope for this extension

- Email / Slack notification integration
- Advisor access to calendar or Basecamp data
- Bulk operations (mass status update, etc.)
- Advisor conversation history persisting across sessions
