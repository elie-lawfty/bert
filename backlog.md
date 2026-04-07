# Virtual TPM — Backlog

Items are roughly ordered by priority within each section.

---

## v1.3 scope

- ~~Brain dump staging review~~ ✓
- ~~DRY_RUN mode~~ ✓
- ~~Project Memory page + Advisor "remember" command~~ ✓
- Uncommunicated decisions UX improvements

---

## Features

### Dashboard layout — explore alternatives to card view
The card layout uses too much vertical space and makes it difficult to scan information quickly, particularly in the weekly review and briefs. Explore denser alternatives: a table/list row layout (title + badges + meta inline), a timeline view for the weekly tab, or a hybrid where cards are used only for items needing action and rows for everything else. Goal: fit more context on screen, make it easier to parse at a glance without losing the ability to act inline.

### Roadmap overview tab
A new "Overview" tab that gives a high-level timeline view of the project — not a Gantt chart, but a lightweight week-by-week layout that groups items by category/scope bucket (e.g. "IS Training", "Data Mapping", "Go-Live Prep") and shows where each bucket lands across upcoming weeks.

Key elements:
- **Scope buckets**: items grouped by a high-level category derived from their titles/tags; the grouping logic can be Claude-assisted at generation time (same pattern as briefs)
- **Week columns**: horizontal bands for the next 4–8 weeks; each bucket shows roughly which week(s) its items are concentrated in
- **Blockers and dependencies**: items flagged as blocking other buckets get a visual indicator (e.g. a marker or highlighted row); dependencies between buckets surfaced as brief annotations
- **Stall signals**: overdue or stalled items within a bucket are visually distinct so it's obvious which buckets are at risk
- **No hard scheduling**: this is a read-only orientation view, not a scheduling tool — the goal is situational awareness ("we're in week 3 of the data mapping phase, go-live prep starts in 2 weeks, but IS training is blocked")

Generation pattern: a `/api/overview` endpoint that calls Claude with all items + conversations + context page, asking it to group into buckets, assign to week ranges, and surface cross-bucket blockers. Cached like briefs, refreshable on demand. Rendered client-side using the same dense list layout, with week headers as the primary grouping and scope buckets as sub-sections within each week.

### Expandable advisor column
An expand/collapse toggle icon in the top-left of the advisor sidebar. Clicking it widens the column to ~65% of the main layout container width (from its default fixed width), giving more room for longer conversations or dense responses. Clicking again collapses it back. No z-index overlay or drawer — just a CSS width transition on `#advisor-sidebar`, with the tab content area shrinking proportionally. State is ephemeral (resets on page load).

### Advisor conversation tabs and history
Allow multiple named advisor conversations to run in parallel, accessible via tabs within the sidebar. Each session is independent (separate message history, separate Notion context snapshot). A history panel lists past sessions by date/topic so Elie can hop back to a previous conversation without losing context. UX/tab design to be figured out at implementation time — key requirements: switching sessions is instant (no re-fetch), history is browsable, and the active session is always visible.

### Uncommunicated decisions UX improvements
Two changes to decision cards in Morning/Evening briefs:

1. **Actions**: Replace the single "Mark communicated" button with two: **Mark Communicated** and **Not Needed** (sets a new Notion status, e.g. "Cancelled" or "N/A"). This handles decisions that were logged but later determined not to need communication.

2. **Expand for context**: Add an expand/details button that calls the Advisor (or a dedicated `/api/decision/<id>/context` endpoint) to surface richer context about the decision — when/where/how it was made, who needs to know, what it impacts, whether it should be grouped with other communications. Helps Elie evaluate the right communication approach before marking it done.

### Project Memory page + Advisor "remember" command
A second Notion page (separate from the existing Project Context page) that acts as vTPM's persistent memory. Structure is human-readable with defined sections:

- **Recurring meetings** — per meeting: attendees, scope, what prep is/isn't relevant
- **People notes** — per stakeholder: role, communication style, ownership areas, relationship notes
- **Project assumptions** — things that are true about the project not obvious from item data

vTPM reads this page alongside the context page on every brief generation and in Advisor sessions, giving Claude the lens to produce contextually accurate output (e.g. "don't suggest Renee-focused prep — she has no SF ownership").

**Advisor "remember" command:** When the user says something like "remember that Renee attends check-ins but has no SF tasks", the Advisor writes a structured entry to the memory page via Notion API — same action flow as item updates (propose → confirm). This requires a new `update_memory_page` action type in the Advisor action handler and a new `notion_client.append_memory_entry()` function. The memory page should remain editable directly in Notion for corrections.

### Activity changelog and History tab
Track all creates and updates made through vTPM in a local append-only JSONL log (`changelog.jsonl`). Each entry: `{ ts, action, entity, id, title, changes: {field: [old, new]} }`. Supplement with Notion's `last_edited_time` to catch direct Notion edits.

Two surfaces:
1. **Evening brief — "Today's activity"** section: filed X items, updated Y, decided Z. Collapsed by default, expandable. Merges with / replaces the existing "What moved today" section which currently only covers status changes.
2. **History tab** — reverse-chronological log grouped by day, entity badge + title + change summary (e.g. `status Open → Done`). Filterable by entity type. Pure data render, no Claude generation needed.

Local JSONL is the starting point; data can be migrated to a Notion DB later if needed.

### Brain dump staging review
Before writing anything to Notion, surface a review panel in the chat showing all proposed items as editable cards. Nothing is filed until the user explicitly confirms.

**Flow:**
1. User submits content → Claude parses as normal (no Notion writes yet)
2. Response renders a staging panel: one card per proposed item showing entity badge, editable title, and key field pills (priority, due date, with — each clickable to edit inline)
3. Each card has an include/exclude toggle (all on by default)
4. A single **"File X items →"** button submits all included items; excluded items are discarded
5. User can approve all in one click, uncheck items to skip, or edit fields inline before filing
6. On submit, the confirmed item list is POSTed to a new `/api/file` endpoint; same success summary as today

**Backend:** `/api/process` gains a `dry_run` mode (or becomes a parse-only step) returning parsed JSON without writing. A new `/api/file` endpoint accepts the reviewed/amended item list and writes to Notion. This also mitigates production risk: the write path only executes on the user-confirmed, potentially amended payload.

### DRY_RUN mode
A `DRY_RUN=true` env flag that makes all Notion write operations no-ops. Reads still go to production Notion. When active, each intercepted write logs at INFO level with a `[DRY RUN]` prefix and the full payload — entity type, all field values, target Notion DB ID — so the log shows exactly what would have been written. Useful for testing new write paths (Advisor actions, brain dump filing, status updates) without any risk to production data.

### Streaming Claude responses in chat (Brain Dump + Advisor)
Switch from waiting for the full Claude response to streaming tokens as they're generated. The Anthropic SDK supports this via `client.messages.stream()`. Frontend would use `EventSource` or chunked fetch to render words as they arrive — makes the chat feel much more responsive on long responses. Requires refactoring the affected endpoints to use Server-Sent Events (SSE) instead of a single JSON response.

### Real-time backend status during processing
Surface what the backend is doing while a request is in flight — e.g. "Fetching Notion context… Calling Claude… Writing to Notion…". Also requires SSE. Lower priority than streaming responses since the spinner already signals that work is happening; this would add granularity for debugging and transparency.

---

## Integrations

### Slack connector
Read recent messages from project-relevant channels to surface decisions, blockers, and follow-ups that never make it into Notion. Could feed the brain dump automatically (scheduled digest) or allow the Advisor to answer "what did we say about X in Slack last week?"

### Gmail connector
Surface email threads involving key stakeholders (FSM, Todd, Andrew) that contain decisions or action items. Same ingestion pattern as Slack — either scheduled digest into brain dump or on-demand search from the Advisor.

### Jira connector
Pull assigned tickets and sprint items into the morning brief and Advisor context. Map Jira statuses to Notion item statuses so brain dump ingestion can reference tickets without duplicating them. Useful for cross-referencing Basecamp todos against engineering tickets.

### Broader Notion workspace search (via REST `/v1/search`)
The Advisor currently only has access to the 3 project databases. Adding `search_workspace(query)` to `notion_client.py` would let it search across all Notion pages the integration has access to — meeting notes, planning docs, architecture decisions stored outside the databases. This uses the existing bearer token auth, no MCP required. MCP was evaluated and ruled out: it requires user-based OAuth and is designed for AI-native clients (Claude Desktop, Cursor), not a programmatic Flask backend.
