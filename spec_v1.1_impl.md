# Virtual TPM v1.1 — Implementation Spec

> **Target version:** v1.1
> **Baseline:** v1 (tag `v1`, commit `ba2a7bd`)
> **Status:** Spec complete, implementation pending

## Build order

1. Notion client write extensions (new update functions)
2. Header stats API + frontend
3. Advisor backend (`advisor.py` + prompt + routes)
4. Advisor frontend (tab, chat UI, session management)

---

## Step 1 — Notion client write extensions

`notion_client.py` currently has narrow update helpers. Add generic patchers and the missing field operations the Advisor needs.

### New functions

```python
def update_item(page_id: str, changes: dict) -> None
```
Patches any combination of supported Item fields:
- `title` → Title (title prop)
- `status` → Status (select)
- `owner` → Owner (select)
- `priority` → Priority (select)
- `notes` → Notes (rich text)
- `due` → Due (date)
- `risk_flag` → Risk Flag (checkbox)

```python
def update_conversation(page_id: str, changes: dict) -> None
```
Patches Conversation fields:
- `title` → Topic (title prop)
- `status` → Status (select)
- `notes` → Notes (rich text)
- `nudge_date` → Nudge date (date)
- `outcome` → Outcome (rich text)

```python
def update_decision(page_id: str, changes: dict) -> None
```
Patches Decision fields:
- `status` → Status (select)
- `notes` → Context (rich text)
- `outcome` → Outcome (rich text)
- `communicated` → Communicated (checkbox)

Each function builds only the properties present in `changes` (skip keys that are absent), then calls `_patch("pages/{page_id}", {"properties": ...})`.

---

## Step 2 — Header stats

### Backend

**New route in `main.py`:**
```
GET /api/stats
```

Calls `notion_client.get_open_items()` (already exists — returns all open/in-progress/waiting items).

Computes and returns:
```json
{
  "attention_count": int,
  "attention_color": "green" | "amber" | "red",
  "total_count": int,
  "bandwidth_color": "green" | "amber" | "red"
}
```

**Logic:**

`total_count` — count of all items returned (status: Open, In Progress, Waiting).

`attention_count` — count of items where:
- priority == "P1" (any status), OR
- due date is set AND due date <= today (regardless of priority)

`attention_color`:
- Red if any P1 item has due date < today (overdue P1)
- Amber if any P1 exists (not overdue), OR any item has due date within 3 calendar days
- Green otherwise

`bandwidth_color` (based on total_count / 3 projected days):
- Green if total_count < 9
- Amber if 9 ≤ total_count < 18
- Red if total_count ≥ 18

### Frontend

Replace current status-bar content in `dashboard.html`:
```html
<div id="stats-bar">
  <span id="stat-attention" class="stat-badge" title="Items needing attention"></span>
  <span class="stat-sep">/</span>
  <span id="stat-total" class="stat-badge" title="Total open items"></span>
</div>
```

`loadStats()` in `app.js` calls `/api/stats` and sets:
- `stat-attention`: text = `attention_count`, class = `stat-badge stat-{attention_color}`
- `stat-total`: text = `total_count`, class = `stat-badge stat-{bandwidth_color}`

Stats load on page load (alongside existing `loadStatus()` call). No auto-polling.

Clicking the stats bar triggers a manual refresh.

**CSS additions in `style.css`:**
```css
.stat-badge { font-weight: 600; cursor: default; padding: 2px 6px; border-radius: 4px; }
.stat-badge.stat-green { color: var(--success); }
.stat-badge.stat-amber { color: var(--warning); }
.stat-badge.stat-red   { color: var(--danger); }
.stat-sep { color: var(--text-muted); margin: 0 2px; }
```
(Assumes `--success`, `--warning`, `--danger` CSS vars are defined or added.)

---

## Step 3 — Advisor backend

### New file: `advisor.py`

Owns the Advisor session state and message handling.

**Session state (module-level, single-user):**
```python
_session = {
    "notion_snapshot": None,   # dict: items, conversations, decisions, context_page
    "history": [],             # list of {role, content}
    "pending_action": None,    # action dict awaiting user confirmation
}
```

**`start_session() -> dict`**

Fetches Notion data in parallel (ThreadPoolExecutor, same pattern as briefs):
- `get_open_items()` → `items`
- `get_pending_conversations()` → `conversations`
- `get_uncommunicated_decisions()` → `decisions`
- `get_context_page()` → `context_page`

Stores in `_session["notion_snapshot"]`, clears `history` and `pending_action`.

Returns `{"status": "ready", "counts": {"items": n, "conversations": n, "decisions": n}}`.

**`send_message(user_text: str) -> dict`**

Flow:

1. Append `{role: "user", content: user_text}` to history.

2. **Pending action resolution** — if `_session["pending_action"]` is set:
   - If user_text looks like a confirmation (`yes`, `ok`, `do it`, `go ahead`, `sure`, etc. — simple lowercase check): execute the action, then inject a system note into the history: `"[Action executed: {description}]"`. Clear `pending_action`.
   - If user_text looks like a rejection (`no`, `skip`, `cancel`, `nevermind`): inject `"[Action cancelled]"`, clear `pending_action`.
   - Otherwise: pass through to Claude with pending action context still visible in history.

3. Build prompt with full snapshot + conversation history and call Claude.

4. **Parse Claude's response** for an `<action>` tag:
   ```
   <action>{"type": "...", "notion_id": "...", "changes": {...}, "description": "..."}</action>
   ```
   Strip the tag from the displayed message. Store parsed action in `_session["pending_action"]`.

5. Append `{role: "assistant", content: clean_message}` to history.

6. Return:
   ```json
   {
     "message": "clean message text",
     "pending_action": {"description": "..."} | null
   }
   ```
   (Only the description is sent to the frontend — not the full action payload, which stays server-side.)

**`_execute_action(action: dict) -> None`**

Dispatches to the right Notion call based on `action["type"]`:

| type | call |
|---|---|
| `update_item` | `notion_client.update_item(notion_id, changes)` |
| `update_conversation` | `notion_client.update_conversation(notion_id, changes)` |
| `update_decision` | `notion_client.update_decision(notion_id, changes)` |
| `create_item` | `notion_client.create_item(changes)` |
| `create_conversation` | `notion_client.create_conversation(changes)` |
| `create_decision` | `notion_client.create_decision(changes)` |

After execution, updates the in-session snapshot to reflect the change (so subsequent questions in the same session see the updated state without a full re-fetch).

### New prompt: `prompts.ADVISOR`

```
{SYSTEM_BASE}

TODAY: {date}

PROJECT CONTEXT:
{context_page}

OPEN ITEMS:
{items}

PENDING CONVERSATIONS:
{conversations}

UNCOMMUNICATED DECISIONS:
{decisions}

CONVERSATION SO FAR:
{history}

You are in advisor mode. The user can ask questions about project state or request updates.

Rules:
- Answer questions directly using the data above. Be specific — reference item titles, owners, statuses.
- When the user asks you to make a change, identify the specific record(s) affected and propose the action before executing.
- Propose ONE action at a time. For multi-record flows, walk through them sequentially.
- When proposing an action, include it as a structured tag at the end of your response:
  <action>{"type": "update_item|update_conversation|update_decision|create_item|create_conversation|create_decision", "notion_id": "id or null for creates", "changes": {...}, "description": "one-line human description"}</action>
- Only include the <action> tag when proposing a specific, confirmed-ready action. Do not include it for questions or multi-step flows where you are still gathering intent.
- If you just executed an action (you will see [Action executed: ...] in the history), acknowledge it briefly and continue.
- Keep responses concise. No preamble.
```

### New routes in `main.py`

```
POST /api/advisor/session
```
Calls `advisor.start_session()`. Returns counts.

```
POST /api/advisor/message
```
Body: `{"message": str}`
Calls `advisor.send_message(message)`. Returns `{message, pending_action}`.

---

## Step 4 — Advisor frontend

### `dashboard.html`

Add tab button:
```html
<button class="tab-btn" data-tab="advisor">Advisor</button>
```

Add tab panel (after brain-dump-panel):
```html
<div class="tab-panel" id="advisor-panel">
  <div class="advisor-toolbar">
    <span id="advisor-context-badge">Loading…</span>
    <button class="btn btn-ghost btn-sm" id="advisor-new-session-btn">New session</button>
  </div>
  <div class="chat-container">
    <div class="chat-thread" id="advisor-thread"></div>
    <div class="chat-input-row">
      <textarea id="advisor-input" placeholder="Ask about the project, or say what needs to change. Press Cmd+Enter to send."></textarea>
      <button class="btn btn-primary" id="advisor-send-btn">Send</button>
    </div>
  </div>
</div>
```

### `app.js`

**`initAdvisorSession()`**
- Shows "Loading context…" in badge
- POSTs to `/api/advisor/session`
- Updates badge: "N items · N conversations · N decisions"
- Clears `advisor-thread`

**`sendAdvisorMessage()`**
- Appends user message to thread
- Shows typing indicator
- POSTs to `/api/advisor/message`
- Removes indicator, appends assistant message
- If `pending_action` in response: appends a subtle inline note below the message: `Pending: {description}` styled differently from the message text

**Tab activation:** when Advisor tab is activated for the first time in a page load, auto-calls `initAdvisorSession()`. Subsequent activations within the same page load do not re-fetch (session persists).

**New session button:** calls `initAdvisorSession()`, clears thread.

**Keyboard shortcut:** Cmd+Enter in `advisor-input` sends message (same handler pattern as brain dump).

---

## Step 5 — Morning brief priority color coding

### Prompt change (`prompts.py` — `MORNING_BRIEF`)

Add `urgency` to the priorities array schema:

```json
"priorities": [
  {
    "title": str,
    "notion_id": str,
    "reason": "1 sentence why this is today's priority",
    "owner": str,
    "due": str | null,
    "urgency": "green" | "orange" | "red"
  }
]
```

Add to the Rules section of the prompt:
```
- urgency: judge each priority item based on its due date, priority level, risk flag, and whether it blocks other work.
  red   = overdue AND significant risk (risk_flag set, blocks another team, or P1 that has already slipped)
  orange = critical today (due today, P1 with active dependencies, or blocking another team)
  green  = should be done today but can slip a day without serious consequence
  Default to green when uncertain. Do not inflate urgency.
```

### Frontend change (`app.js` — `renderMorningBrief`)

Each priority card gets a left-border color based on `item.urgency`:

```js
const urgencyClass = item.urgency === "red" ? "urgency-red"
                   : item.urgency === "orange" ? "urgency-orange"
                   : "urgency-green";

html += `<div class="card urgency-card ${urgencyClass}" ...>`;
```

### CSS additions (`style.css`)

```css
.urgency-card { border-left: 3px solid transparent; }
.urgency-card.urgency-green  { border-left-color: var(--success); }
.urgency-card.urgency-orange { border-left-color: var(--warning); }
.urgency-card.urgency-red    { border-left-color: var(--danger); }
```

No other visual change — the colored left border is the only indicator. No icons or badges needed.

---

## Files changed summary

| File | Change |
|---|---|
| `notion_client.py` | Add `update_item()`, `update_conversation()`, `update_decision()` |
| `advisor.py` | New file — session state, message handling, action dispatch |
| `prompts.py` | Add `ADVISOR` prompt constant |
| `main.py` | Add `/api/stats`, `/api/advisor/session`, `/api/advisor/message` |
| `dashboard.html` | Add Advisor tab button + panel, update header stats markup |
| `app.js` | Add advisor session/message/render logic, stats loading |
| `style.css` | Add stat badge styles, pending action note style, urgency card border colors |
| `prompts.py` | Add `urgency` field to `MORNING_BRIEF` priorities schema + judgment rules |
