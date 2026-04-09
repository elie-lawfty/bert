# Virtual TPM — Implementation Specification
**For:** Claude Code  
**Version:** 1.0 — Salesforce Migration MVP  
**Target runtime:** WSL/Ubuntu locally → Docker → EC2  

---

## 0. Instructions for Claude Code

Implement this spec exactly as written. Use the following build order:

1. Scaffold project structure and stub all files with docstrings
2. Implement `notion_client.py` (read/write for all four entities)
3. Implement `calendar_client.py` (Google Calendar integration)
4. Implement `basecamp_client.py` (assigned to-dos)
5. Implement `orchestrator.py` (core logic: process, morning, evening)
6. Implement `prompts.py` (all Claude API prompts as constants)
7. Implement `email_client.py` (stub — not used in MVP but wire it)
8. Implement Flask app in `main.py` (dashboard UI + API routes)
9. Write `docker-compose.yml` and `Dockerfile`
10. Write `README.md` with setup instructions

**Do not deviate from this spec without asking first.** If something is ambiguous, ask before implementing.

---

## 1. System Overview

A single-tab web dashboard that acts as an external brain for the Salesforce CRM migration project. The user keeps it pinned in their browser. It handles triage, tracking, and prioritization so the user only needs to respond to a filtered, prioritized view — not manage a document.

### Core design principles
- **Push over pull:** The dashboard must surface what needs attention. The user does not search or browse.
- **Zero maintenance by the user:** The user pastes raw content. The system does the organizing. The user never edits the Notion databases directly.
- **Friction-free input:** Pasting content and getting confirmation takes under 30 seconds.
- **Conversational clarification:** When the system needs more context, it asks via chat — no forms, no dropdowns.
- **Proactive risk flagging:** Blockers, stalled conversations, approaching deadlines are surfaced automatically — the user doesn't have to notice them.

---

## 2. Architecture

```
vtpm/
├── main.py                  # Flask app — routes + dashboard UI
├── orchestrator.py          # Core logic: process_input, morning_brief, evening_brief
├── notion_client.py         # Notion API wrapper (R/W for all entities)
├── calendar_client.py       # Google Calendar API wrapper
├── basecamp_client.py       # Basecamp API wrapper
├── email_client.py          # Email sending (stubbed for MVP)
├── prompts.py               # All Claude API prompts as constants
├── scheduler.py             # Background cron jobs
├── static/
│   ├── style.css
│   └── app.js
├── templates/
│   └── dashboard.html       # Single-page dashboard
├── .env                     # Secrets — gitignored
├── .env.example             # Template with all required keys
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
└── README.md
```

---

## 3. Environment Variables

```bash
# .env — all required unless marked optional

# Anthropic
ANTHROPIC_API_KEY=

# Notion
NOTION_API_KEY=
NOTION_ITEMS_DB_ID=
NOTION_DECISIONS_DB_ID=
NOTION_CONVERSATIONS_DB_ID=
NOTION_CONTEXT_PAGE_ID=        # The free-text Project Context page

# Google Calendar
GOOGLE_CALENDAR_CREDENTIALS_JSON=  # Path to credentials.json from Google Cloud Console
GOOGLE_CALENDAR_TOKEN_JSON=        # Path to token.json (generated on first auth)
GOOGLE_CALENDAR_ID=                # Usually 'primary'

# Basecamp
BASECAMP_ACCOUNT_ID=
BASECAMP_ACCESS_TOKEN=
BASECAMP_USER_AGENT=               # e.g. "VirtualTPM (your@email.com)"

# Email (stubbed — fill in for post-MVP)
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=                         # optional
SMTP_PASS=                         # optional
RECIPIENT_EMAIL=                   # optional

# App
FLASK_SECRET_KEY=                  # any random string
FLASK_PORT=5000
MORNING_BRIEF_HOUR=8               # 24h, local time
MORNING_BRIEF_MINUTE=30
EVENING_BRIEF_HOUR=17
EVENING_BRIEF_MINUTE=30
```

---

## 4. Notion Schema

### 4.1 Items Database

| Property | Notion Type | Values / Notes |
|---|---|---|
| `Title` | Title | Short action/task/risk name |
| `Type` | Select | Task · Blocker · Risk · Context |
| `Status` | Select | Open · In Progress · Done · Deferred · Waiting |
| `Owner` | Select | Elie · Bitty · FSM · Nathan · Todd · Andrew · Ken · Other |
| `Priority` | Select | P1 · P2 · P3 |
| `Due` | Date | Target date if known |
| `Source` | Select | Meeting · Slack · Note · Basecamp · System |
| `Risk Flag` | Checkbox | True = could block launch |
| `Notes` | Rich Text | Free-form context, 1–3 sentences |
| `Created` | Created time | Auto |
| `Last edited` | Last edited time | Auto |

### 4.2 Decisions Database

| Property | Notion Type | Values / Notes |
|---|---|---|
| `Title` | Title | Short decision name |
| `Status` | Select | Made · Needs input · Communicated · Deferred |
| `Made by` | Select | Elie · Elie + Todd · Team · FSM |
| `Date made` | Date | |
| `Communicate to` | Multi-select | Todd · Andrew · Marissa · Ken · Bitty · FSM · All |
| `Communicated` | Checkbox | Checked once stakeholders notified |
| `Context` | Rich Text | What led to this decision |
| `Outcome` | Rich Text | What was decided and why |
| `Source` | Select | Meeting · Slack · Note · System |
| `Created` | Created time | Auto |

### 4.3 Conversations Database

| Property | Notion Type | Values / Notes |
|---|---|---|
| `Topic` | Title | What the conversation is about |
| `With` | Select | Todd · Andrew · Ken · Marissa · Bitty · FSM · Nathan · Other |
| `Status` | Select | Pending · Nudge sent · Happened · Deferred · Cancelled |
| `Priority` | Select | P1 · P2 · P3 |
| `Due by` | Date | When this conversation needs to happen |
| `Nudge date` | Date | When to follow up if no response |
| `Initiated` | Date | When first raised |
| `Outcome` | Rich Text | Result once conversation happened |
| `Blocks` | Relation | → Items database (what this conversation is blocking) |
| `Notes` | Rich Text | Context, prep notes |
| `Source` | Select | Meeting · Slack · Note · System |
| `Created` | Created time | Auto |

### 4.4 Project Context Page

A single Notion page (not a database). Free-text. Updated manually by the user approximately weekly. The orchestrator reads this page verbatim and includes it in every Claude API call as grounding context.

Suggested structure (user maintains this):
```
## Current project state
[2–4 sentences on where things stand overall]

## What's on track
[Bullet list]

## What's at risk
[Bullet list]

## Key upcoming milestones
[Dates and what's due]

## People/dynamics to be aware of
[Any relevant context about FSM, stakeholders, etc.]
```

---

## 5. Core Logic — `orchestrator.py`

### 5.1 `process_input(content, input_type, extra_context, conversation_history)`

Called by the Flask route when the user submits something in the brain dump.

**Flow:**
1. Build Claude API prompt using `PROMPTS.PROCESS_INPUT`
2. Include full `conversation_history` (list of `{role, content}` dicts) to support back-and-forth
3. Claude returns either:
   - A JSON array of extracted items → write to Notion, return confirmation
   - A follow-up question string → return to UI for continued conversation
4. If Claude returns items, write each to the appropriate Notion database based on `type` field
5. Return a structured response:
```python
{
  "type": "items" | "question",
  "message": str,           # confirmation text or follow-up question
  "items_filed": list       # if type == "items", summary of what was filed
}
```

**Conversation termination:** Claude signals it has enough context by returning JSON. A plain string means it still has questions.

### 5.2 `generate_morning_brief()`

Called by the scheduler at morning time, and available on-demand via `/api/refresh-morning`.

**Data gathered (run in parallel where possible):**
- `notion_client.get_open_items()` — all non-Done items
- `notion_client.get_pending_conversations()` — Status = Pending or Nudge sent
- `notion_client.get_recent_decisions()` — Status = Made, Communicated = False
- `calendar_client.get_todays_events()` — today's meetings with duration
- `calendar_client.get_todays_notes()` — auto-retrieve meeting notes if available
- `basecamp_client.get_my_todos()` — assigned to-dos with due dates
- `notion_client.get_context_page()` — project context narrative

**Claude API call:** Pass all of the above as structured context. Claude returns a JSON object with sections (see Prompts section).

**Output:** Store result in a module-level variable `_morning_brief_cache` with timestamp. Dashboard reads from cache. Cache invalidates after 4 hours or on manual refresh.

### 5.3 `generate_evening_brief()`

Called by the scheduler at evening time, and available on-demand via `/api/refresh-evening`.

**Data gathered:**
- All items modified today (use `Last edited` filter)
- All conversations with `Nudge date` = today or overdue
- All decisions with `Communicated` = False
- Tomorrow's calendar events
- `basecamp_client.get_my_todos()` — for tomorrow's planning

**Claude API call:** Pass all context. Claude returns JSON with sections.

**Output:** Store in `_evening_brief_cache` with timestamp.

---

## 6. Flask Routes — `main.py`

```
GET  /                          # Serve dashboard.html
GET  /api/morning               # Return cached morning brief (or generate if stale)
GET  /api/evening               # Return cached evening brief (or generate if stale)
GET  /api/refresh-morning       # Force regenerate morning brief
GET  /api/refresh-evening       # Force regenerate evening brief
POST /api/process               # Brain dump: { content, input_type, extra_context, history }
GET  /api/items                 # All open items from Notion
GET  /api/conversations         # All pending conversations from Notion
GET  /api/decisions             # All uncommunicated decisions
PATCH /api/item/<id>            # Update item status/priority
PATCH /api/conversation/<id>    # Update conversation status/outcome
PATCH /api/decision/<id>        # Mark decision as communicated
GET  /api/calendar/today        # Today's events
GET  /api/status                # Health check: returns integration status for all sources
```

All API routes return JSON. Errors return `{ "error": str }` with appropriate HTTP status.

---

## 7. Dashboard UI — `dashboard.html` + `app.js`

### 7.1 Layout

Single-page app. Three tabs at the top: **Morning** · **Brain Dump** · **Evening**

The active tab is determined by time of day on page load:
- Before 12:00 → Morning tab active
- 12:00–16:00 → Brain Dump tab active  
- After 16:00 → Evening tab active

User can switch tabs manually at any time.

### 7.2 Morning Tab

Sections rendered from `morning_brief` API response:

**Header row:**
- Today's date
- Focus time estimate (e.g. "~3.5 hrs focus time today")
- "Refresh" button → calls `/api/refresh-morning`
- Last updated timestamp

**Today's meetings** (collapsible):
- List of calendar events with time and duration
- If notes were auto-retrieved: "Notes available — paste into Brain Dump?" with a copy button

**Today's priorities:**
- P1 items as cards: title, owner, due date, notes snippet
- Each card has a status dropdown (Open / In Progress / Done / Deferred)
- If focus time is limited (< 2 hrs): show warning "Limited focus time today — consider deferring P2 items"

**Flags requiring attention:**
- Risk-flagged items
- Conversations overdue for a nudge, with what they're blocking
- Items with due dates in ≤ 3 days that are still Open
- Basecamp to-dos due within the week

**Uncommunicated decisions:**
- Each decision card shows: topic, date made, who to communicate to
- "Mark communicated" button

### 7.3 Brain Dump Tab

**Input type selector** (pill buttons, not dropdown):
`Meeting transcript` · `Slack thread` · `Decision / note` · `Question / unknown` · `Other`

**Chat interface:**
- Message thread showing the conversation history
- User messages on the right, assistant on the left
- Input box at the bottom with a Send button (also triggered by Cmd/Ctrl+Enter)
- When user submits content, it appears as a user message
- Claude's response appears as an assistant message
- If Claude asks a follow-up question, the input box stays active for reply
- When Claude confirms items were filed, show a summary card:
  ```
  ✓ Filed 2 tasks, 1 blocker, 1 conversation
  → Items: [list of titles]
  → View in Notion [link]
  ```
- "New session" button clears the conversation history

**Below the chat, always visible:**
- Quick-add panel: "Recent items needing context" — items in Notion with `Status = Waiting` and no recent edit, surfaced as cards with a "Add context" button that pre-fills the chat

### 7.4 Evening Tab

Sections rendered from `evening_brief` API response:

**What moved today:**
- Items whose status changed to Done or In Progress today
- Decisions made today

**What didn't move:**
- P1 items that are still Open (unchanged since morning)
- Flagged as concerning if they've been P1 for 3+ days without movement

**Conversations needing nudges:**
- Status = Pending with `Nudge date` ≤ today
- Each shows: topic, person, what it's blocking
- "Mark nudge sent" button → updates Notion, sets new nudge date +3 days

**Decisions to communicate:**
- Same as morning tab — any uncommunicated decisions
- Shown here again as a forcing function before end of day

**Tomorrow's plan:**
- P1 items for tomorrow (generated by Claude based on current state)
- Tomorrow's calendar with estimated focus time
- Any Basecamp to-dos due tomorrow

---

## 8. Prompts — `prompts.py`

All prompts are string constants. No logic in this file.

### 8.1 `SYSTEM_BASE`
```
You are a technical project manager assistant for a Salesforce CRM migration at Lawfty, a legal tech company. The project has approximately 8 weeks remaining to launch.

Your job: help the VP of Technology (Elie) maintain a clear picture of what needs to happen, surface risks proactively, and reduce cognitive overhead by handling triage and organization.

Key stakeholders:
- Elie — VP Technology (acting CTO), decision-maker on this project
- Bitty — Director of Engineering, day-to-day team operations
- Nathan — Principal Engineer
- FSM — External Salesforce integration partner (Daniel, John, Matthew)
- Todd — CEO, conflict-avoidant, needs BLUF communication
- Andrew — COO
- Ken — Director of Data, tends to engage late
- Marissa — Marketing, relationship is politically sensitive

Be specific. Be brief. Flag risks without being alarmist. When something is unclear, ask one focused question at a time.
```

### 8.2 `PROCESS_INPUT`
```
{SYSTEM_BASE}

PROJECT CONTEXT:
{context_page}

CONVERSATION SO FAR:
{conversation_history}

INPUT TYPE: {input_type}
ADDITIONAL CONTEXT FROM USER: {extra_context}

NEW CONTENT:
{content}

Your task: Extract everything actionable from this content and determine if you have enough information to file it correctly.

If you have enough information, return ONLY a valid JSON array — no preamble, no explanation outside the JSON:
[{
  "entity": "item" | "decision" | "conversation",
  "title": "short descriptive name",
  "type": "Task|Blocker|Risk|Context",          // items only
  "status": "Open|Pending|Made",                // appropriate default per entity
  "owner": "Elie|Bitty|FSM|Nathan|Todd|Andrew|Ken|Other",
  "priority": "P1|P2|P3",
  "due": "YYYY-MM-DD or null",
  "risk_flag": true|false,                       // items only
  "communicate_to": ["Todd","Andrew"],           // decisions only, empty array if none
  "with": "Todd|Andrew|Ken|...",                 // conversations only
  "nudge_date": "YYYY-MM-DD or null",           // conversations only
  "blocks": [],                                  // conversations only — titles of items blocked (matched to Notion later)
  "notes": "1-2 sentences of context"
}]

If you need more information to file something correctly, ask ONE focused question as a plain string (not JSON). Examples of good questions:
- "Who owns the follow-up on the API endpoint changes — Elie or Nathan?"
- "Is there a deadline on the IS training coordination, or is it open-ended?"
- "This sounds like it could block the IS team training — should I flag it as a blocker?"

Do not ask multiple questions at once. Do not explain your reasoning. Either return JSON or ask one question.
```

### 8.3 `MORNING_BRIEF`
```
{SYSTEM_BASE}

TODAY: {date} ({day_of_week})

PROJECT CONTEXT:
{context_page}

TODAY'S CALENDAR:
{calendar_events}
Estimated focus time: {focus_time_estimate}
Auto-retrieved meeting notes: {meeting_notes}

BASECAMP TO-DOS ASSIGNED TO ELIE:
{basecamp_todos}

OPEN ITEMS FROM NOTION:
{open_items}

PENDING CONVERSATIONS FROM NOTION:
{pending_conversations}

UNCOMMUNICATED DECISIONS:
{uncommunicated_decisions}

Generate a morning brief. Return ONLY valid JSON with this exact structure:
{
  "focus_time_summary": "X hrs Y min of focus time today (N meetings)",
  "priorities": [
    {
      "title": str,
      "notion_id": str,
      "reason": "1 sentence why this is today's priority",
      "owner": str,
      "due": str | null
    }
  ],
  "flags": [
    {
      "type": "risk" | "stalled_conversation" | "approaching_deadline" | "basecamp_due",
      "title": str,
      "detail": "1 sentence — what's the concern",
      "blocks": str | null
    }
  ],
  "uncommunicated_decisions": [
    {
      "title": str,
      "notion_id": str,
      "communicate_to": [str],
      "date_made": str
    }
  ],
  "calendar_note": str | null
}

Rules:
- priorities: max 5 items, calibrated to focus time (fewer items if limited time)
- flags: only genuine risks — do not pad this section
- calendar_note: only if meeting notes were retrieved and should be pasted into brain dump
- All notion_id fields must be the actual Notion page ID from the input data
```

### 8.4 `EVENING_BRIEF`
```
{SYSTEM_BASE}

TODAY: {date}
PROJECT CONTEXT:
{context_page}

ITEMS MODIFIED TODAY:
{modified_today}

ALL OPEN ITEMS (current state):
{open_items}

CONVERSATIONS WITH OVERDUE NUDGE DATES:
{overdue_nudges}

UNCOMMUNICATED DECISIONS:
{uncommunicated_decisions}

TOMORROW'S CALENDAR:
{tomorrow_calendar}
Estimated focus time tomorrow: {tomorrow_focus_time}

BASECAMP TO-DOS DUE THIS WEEK:
{basecamp_todos}

Generate an evening brief. Return ONLY valid JSON:
{
  "moved_today": [
    { "title": str, "from_status": str, "to_status": str, "notion_id": str }
  ],
  "stalled_p1s": [
    { "title": str, "notion_id": str, "days_open": int, "concern": str }
  ],
  "nudges_needed": [
    {
      "topic": str,
      "with": str,
      "notion_id": str,
      "overdue_by_days": int,
      "blocks": str | null
    }
  ],
  "uncommunicated_decisions": [
    { "title": str, "notion_id": str, "communicate_to": [str], "date_made": str }
  ],
  "tomorrow_priorities": [
    { "title": str, "notion_id": str, "reason": str }
  ],
  "tomorrow_focus_summary": str
}

Rules:
- moved_today: only status changes — do not include minor edits
- stalled_p1s: items that are still Open and unchanged, P1 priority — flag if 2+ days
- tomorrow_priorities: max 4 items, calibrated to tomorrow's focus time
- Be honest about stalled items — do not soften
```

---

## 9. Integration Clients

### 9.1 `notion_client.py`

Use `requests` directly — do NOT use the `notion-client` SDK (verified broken for
property reads in this environment). All calls follow this pattern:

```python
import requests, os

NOTION_VERSION = "2022-06-28"
BASE_URL = "https://api.notion.com/v1"

def _headers():
    return {
        "Authorization": f"Bearer {os.getenv('NOTION_API_KEY')}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }

def _get(path):
    r = requests.get(f"{BASE_URL}/{path}", headers=_headers())
    r.raise_for_status()
    return r.json()

def _post(path, body):
    r = requests.post(f"{BASE_URL}/{path}", headers=_headers(), json=body)
    r.raise_for_status()
    return r.json()

def _patch(path, body):
    r = requests.patch(f"{BASE_URL}/{path}", headers=_headers(), json=body)
    r.raise_for_status()
    return r.json()
```

**Functions to implement:**

```python
def get_open_items() -> list[dict]
# Query Items DB: Status != Done, Status != Deferred
# Returns list of item dicts with all properties

def get_pending_conversations() -> list[dict]
# Query Conversations DB: Status in [Pending, Nudge sent]
# Include blocks relation (resolve to item titles)

def get_recent_decisions(days=7) -> list[dict]
# Query Decisions DB: Date made >= today - days

def get_uncommunicated_decisions() -> list[dict]
# Query Decisions DB: Communicated = False, Status = Made

def get_items_modified_today() -> list[dict]
# Query Items DB: Last edited >= today 00:00

def get_context_page() -> str
# Fetch Project Context page, return as plain text

def create_item(item: dict) -> str
# Create page in Items DB, return Notion page ID

def create_decision(decision: dict) -> str
# Create page in Decisions DB, return Notion page ID

def create_conversation(conversation: dict) -> str
# Create page in Conversations DB, return Notion page ID
# Resolve 'blocks' field: search Items DB by title, link relation if found

def update_item_status(page_id: str, status: str) -> None
def update_conversation_status(page_id: str, status: str, outcome: str = None) -> None
def update_conversation_nudge_date(page_id: str, new_date: str) -> None
def mark_decision_communicated(page_id: str) -> None
```

**Date handling:** All dates stored as ISO strings (`YYYY-MM-DD`). Convert to/from Notion date objects in this module — callers always work with strings.

**Error handling:** Wrap all Notion calls in try/except. Log errors. Raise `NotionClientError` with context on failure.

### 9.2 `calendar_client.py`

Use `google-auth` and `googleapiclient` libraries.

```python
def get_todays_events() -> list[dict]
# Returns: [{ title, start, end, duration_minutes, meeting_id, has_notes }]

def get_tomorrows_events() -> list[dict]
# Same structure

def estimate_focus_time(events: list[dict]) -> float
# Calculate: 8 working hours - sum(meeting durations) - 30min buffer per meeting
# Return hours as float, minimum 0

def get_meeting_notes(event_id: str) -> str | None
# Attempt to retrieve notes from event description or attached Google Doc
# Return plain text or None if unavailable
```

**Auth:** Use OAuth2 with `credentials.json` from Google Cloud Console. On first run, open browser for auth flow and save `token.json`. On subsequent runs, load from `token.json`. Handle token refresh automatically.

**Scope required:** `https://www.googleapis.com/auth/calendar.readonly`

### 9.3 `basecamp_client.py`

Use the Basecamp 3 API. Authentication: personal access token (simplest for single-user use).

```python
def get_my_todos() -> list[dict]
# Fetch all to-do items assigned to the authenticated user across all projects
# Returns: [{ title, due_on, project_name, url, overdue: bool }]
# Filter to items due within 14 days — exclude further out for MVP
```

**Basecamp API docs:** `https://github.com/basecamp/bc3-api`
**Rate limits:** 50 requests/10 seconds — implement simple rate limiting.

---

## 10. Scheduler — `scheduler.py`

Use the `schedule` library. Run in a background thread launched by `main.py` on startup.

```python
import schedule
import threading

def run_scheduler():
    schedule.every().day.at(f"{MORNING_BRIEF_HOUR:02d}:{MORNING_BRIEF_MINUTE:02d}").do(
        orchestrator.generate_morning_brief
    )
    schedule.every().day.at(f"{EVENING_BRIEF_HOUR:02d}:{EVENING_BRIEF_MINUTE:02d}").do(
        orchestrator.generate_evening_brief
    )
    while True:
        schedule.run_pending()
        time.sleep(30)

def start_scheduler():
    thread = threading.Thread(target=run_scheduler, daemon=True)
    thread.start()
```

---

## 11. Docker

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 5000
CMD ["python", "main.py"]
```

```yaml
# docker-compose.yml
version: '3.8'
services:
  vtpm:
    build: .
    ports:
      - "5000:5000"
    env_file: .env
    volumes:
      - ./google_credentials:/app/google_credentials  # for OAuth token persistence
    restart: unless-stopped
```

---

## 12. Requirements

```
flask>=3.0
anthropic>=0.25
google-auth>=2.28
google-auth-oauthlib>=1.2
google-api-python-client>=2.120
requests>=2.31
schedule>=1.2
python-dotenv>=1.0
```

> **Note:** Do NOT use the `notion-client` SDK. It has a known issue where it silently
> drops the `properties` field from database responses, making schema validation and
> property reads fail. Use `requests` for all Notion API calls directly, with the header:
> `{"Authorization": "Bearer {key}", "Notion-Version": "2022-06-28"}`
> This was verified working during setup. See `notion_client.py` section for the base
> request pattern to follow throughout.

---

## 13. README (to be generated)

The README must include:

1. Prerequisites (Python 3.12+, Docker, Google Cloud project)
2. Notion setup: create the three databases and context page, copy IDs to `.env`
3. Google Calendar setup: create OAuth2 credentials, download `credentials.json`
4. Basecamp setup: generate personal access token
5. First run: `python main.py` — opens browser for Google OAuth, then serves on `localhost:5000`
6. Docker run instructions
7. EC2 deployment notes (open port 5000, run with docker-compose)

---

## 14. MVP Scope Boundary

**In scope:**
- Everything in this spec

**Explicitly deferred — do not implement:**
- Slack API read (user copy-pastes Slack content manually)
- Gmail integration
- Jira integration
- User authentication / login
- Mobile layout
- Multi-project support
- Email notifications (stub the module, do not wire it up)

---

## 15. ADHD-Specific Non-Negotiables

These are UX requirements, not preferences:

1. **Confirmation is always explicit.** After every brain dump submission, the UI must show exactly what was filed and where. No silent success.
2. **The dashboard tells you what to do.** It never presents a list of everything — only what requires attention today.
3. **One question at a time.** Claude never asks multiple clarifying questions in the same message. Hard constraint in the prompt.
4. **Status updates are one click.** Item status changes happen inline on the dashboard — no navigation to Notion required.
5. **The morning tab is ready when the tab is opened.** Brief is pre-generated at 8:30am. Opening the tab does not trigger a loading spinner. If stale, show a "Refresh" button — don't auto-reload.