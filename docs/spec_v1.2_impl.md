# Virtual TPM v1.2 — Implementation Spec

> **Target version:** v1.2
> **Baseline:** v1.1.2 (tag `v1.1.2`, commit `39daeb0`)
> **Status:** Spec complete, implementation pending

## Build order

1. Layout (CSS only — no risk, instant feedback)
2. Bert (env var plumbing — touches many files but no logic)
3. Advisor UX (callout cards + auto-scroll — frontend only)
4. Weekly Review (largest change — new prompt, new orchestrator function, new route, new tab)

---

## Step 1 — Layout

**`static/style.css`**

Add max-width constraint to content area only:
```css
#content {
  max-width: 1024px;
  margin: 0 auto;
  /* existing properties unchanged */
}
```

`#header` is not changed — it stays full width.

Change chat bubble max-width:
```css
.chat-message {
  max-width: 75%;   /* was 78% */
}
```

---

## Step 2 — Bert

### `.env.example`
Add:
```
VTPM_NAME=Bert     # display name for the assistant (default: Virtual TPM)
```

### `main.py`
Read the name at startup and pass it to `render_template`:
```python
APP_NAME = os.getenv("VTPM_NAME", "Virtual TPM")

@app.route("/")
def index():
    return render_template("dashboard.html", app_name=APP_NAME)
```

Also expose it via a new lightweight endpoint so the frontend can use it:
```
GET /api/config
→ { "app_name": str }
```

### `templates/dashboard.html`
Replace hardcoded strings:
```html
<title>{{ app_name }}</title>
<h1>{{ app_name }}</h1>
```

### `prompts.py`
Add `{app_name}` to `SYSTEM_BASE`:
```
You are {app_name}, a technical project manager assistant for a Salesforce CRM migration at Lawfty…
```

### `orchestrator.py` + `advisor.py`
Pass `app_name=os.getenv("VTPM_NAME", "Virtual TPM")` when formatting `SYSTEM_BASE` or any prompt that uses it.

Actually simpler: replace the `SYSTEM_BASE` string at module load time in `prompts.py`:
```python
import os
_APP_NAME = os.getenv("VTPM_NAME", "Virtual TPM")
SYSTEM_BASE = f"""You are {_APP_NAME}, a technical project manager assistant…"""
```
No callers need to change.

---

## Step 3 — Advisor UX

### Callout card (`static/app.js`)

In `appendAdvisorMessage`, replace the `pending-action-note` div with a full callout card when `pendingAction` is set:

```js
if (pendingAction) {
  const callout = document.createElement("div");
  callout.className = "action-callout";
  callout.innerHTML = `
    <div class="action-callout-description">${escapeHtml(pendingAction)}</div>
    <div class="action-callout-buttons">
      <button class="btn btn-primary btn-sm action-approve-btn">Approve</button>
      <button class="btn btn-ghost btn-sm action-dismiss-btn">Dismiss</button>
    </div>
  `;
  callout.querySelector(".action-approve-btn").addEventListener("click", () => {
    callout.remove();
    sendAdvisorMessage("yes");  // refactor sendAdvisorMessage to accept optional text param
  });
  callout.querySelector(".action-dismiss-btn").addEventListener("click", () => {
    callout.remove();
    sendAdvisorMessage("no");
  });
  div.appendChild(callout);
}
```

Refactor `sendAdvisorMessage()` to accept an optional `messageOverride` parameter so the buttons can inject "yes"/"no" without touching the textarea.

### Auto-scroll (`static/app.js`)

In both `appendMessage` and `appendAdvisorMessage`, replace:
```js
thread.scrollTop = thread.scrollHeight;
```
with:
```js
requestAnimationFrame(() => { thread.scrollTop = thread.scrollHeight; });
```

Weekly tab button gets a teal accent to distinguish it from the action tabs:
```css
--teal: #3ecfcf;

.tab-btn-weekly { color: var(--teal); }
.tab-btn-weekly.active {
  color: var(--teal);
  border-bottom-color: var(--teal);
}
```

### CSS (`static/style.css`)

```css
.action-callout {
  margin-top: 10px;
  padding: 12px 14px;
  background: rgba(108, 142, 245, 0.08);
  border: 1px solid rgba(108, 142, 245, 0.3);
  border-radius: var(--radius);
}

.action-callout-description {
  font-size: 13px;
  color: var(--text);
  margin-bottom: 10px;
}

.action-callout-buttons {
  display: flex;
  gap: 8px;
}
```

Remove the old `.pending-action-note` rule.

---

## Step 4 — Weekly Review

### New prompt: `prompts.WEEKLY_REVIEW`

```
{SYSTEM_BASE}

TODAY: {date}

PROJECT CONTEXT:
{context_page}

ALL OPEN ITEMS:
{items}

PENDING CONVERSATIONS:
{conversations}

UNCOMMUNICATED DECISIONS:
{decisions}

Generate a weekly review. Return ONLY valid JSON:
{
  "coming_up": [
    {
      "type": "item" | "conversation" | "decision",
      "title": str,
      "notion_id": str,
      "date": str,          // due date or nudge date
      "date_label": str,    // e.g. "Due Mon Apr 7" or "Nudge by Wed Apr 9"
      "owner": str | null
    }
  ],
  "needs_input": [
    {
      "type": "item" | "conversation" | "decision",
      "title": str,
      "notion_id": str,
      "reason": str   // 1 sentence: why this needs attention
    }
  ]
}

Rules:
- coming_up: include all items/conversations/decisions with a due date or nudge date
  in the next 14 days from today. Sort chronologically. No cap on count.
- needs_input: flag two categories —
    1. Ambiguous timeline: items where it is plausible they could need to be tackled
       within 14 days, but there is not enough information to confirm they won't.
       The absence of a due date is not itself disqualifying — flag it if the scope or
       dependencies suggest it could be near-term. Err on the side of surfacing it.
    2. Insufficient context: items that cannot be confidently tracked regardless of
       timeline — no owner, no due date, vague title, stale with no resolution,
       conversations with no nudge date, or unclear relevance to the current project phase.
  For each flagged item write a 1-sentence reason naming specifically what's missing
  or ambiguous. Do not flag well-defined items just because they lack a due date.
- Do not include Done, Deferred, or Cancelled items.
```

### New orchestrator functions (`orchestrator.py`)

Same pattern as morning/evening briefs:

```python
_weekly_review_cache: dict | None = None
_weekly_review_timestamp: datetime | None = None

def generate_weekly_review() -> dict: ...
def get_weekly_review(force: bool = False) -> dict | None: ...
```

Data fetched (parallel, same pattern):
- `notion_client.get_open_items()`
- `notion_client.get_pending_conversations()`
- `notion_client.get_uncommunicated_decisions()`
- `notion_client.get_context_page()`

Disk cache file: `brief_weekly.json`
Cache validity: same calendar day (same `_disk_cache_is_today` check).

### New routes (`main.py`)

```
GET  /api/weekly          → get_weekly_review(force=False), returns {status: "no_cache"} if none
GET  /api/refresh-weekly  → get_weekly_review(force=True)
```

Same `_brief_response(brief, ts)` wrapper to include `_generated_at`.

### New tab (`templates/dashboard.html`)

Add tab button after Evening:
```html
<button class="tab-btn tab-btn-weekly" data-tab="weekly">Weekly</button>
```

Add panel:
```html
<div class="tab-panel" id="weekly-panel">
  <!-- Populated by app.js -->
</div>
```

### Frontend (`static/app.js`)

`loadWeeklyReview(force)` — same pattern as `loadMorningBrief`:
- Calls `/api/weekly` or `/api/refresh-weekly`
- If `status === "no_cache"` → renders empty state with Generate button
- Else calls `renderWeeklyReview(brief)`

`renderWeeklyReview(brief)`:

**Header:**
```
Generated {time}    [Refresh]
```

**Coming up section:** table or card list, sorted by date.
Each entry shows: colored type badge (same entity badge style as filed summary), title, date label, owner.

**Needs your input section:** card per item with the reason as body text. Same card style as morning brief flags.

Tab activation: calls `loadWeeklyReview(false)` on first activation (same pattern as morning/evening).

---

## Files changed summary

| File | Change |
|---|---|
| `static/style.css` | Content max-width, bubble width, action callout styles, remove pending-action-note |
| `templates/dashboard.html` | Jinja `app_name` vars, Weekly tab + panel |
| `prompts.py` | `SYSTEM_BASE` uses `VTPM_NAME` env var; add `WEEKLY_REVIEW` prompt |
| `main.py` | `APP_NAME` var, pass to template, `/api/config`, weekly routes |
| `orchestrator.py` | Weekly review cache + generate/get functions |
| `static/app.js` | Action callout cards, auto-scroll fix, weekly review load/render, tab activation |
| `.env.example` | Add `VTPM_NAME` |
