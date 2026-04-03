# Virtual TPM — Backlog

Ideas and features deferred for future versions. Not prioritized.

---

## Integrations

### Jira connector
Pull assigned tickets and sprint items into the morning brief and Advisor context. Map Jira statuses to Notion item statuses so brain dump ingestion can reference tickets without duplicating them. Useful for cross-referencing Basecamp todos against engineering tickets.

### Slack connector
Read recent messages from project-relevant channels to surface decisions, blockers, and follow-ups that never make it into Notion. Could feed the brain dump automatically (scheduled digest) or allow the Advisor to answer "what did we say about X in Slack last week?"

### Gmail connector
Surface email threads involving key stakeholders (FSM, Todd, Andrew) that contain decisions or action items. Same ingestion pattern as Slack — either scheduled digest into brain dump or on-demand search from the Advisor.

### Broader Notion workspace search (via REST `/v1/search`)
The Advisor currently only has access to the 3 project databases. Adding `search_workspace(query)` to `notion_client.py` would let it search across all Notion pages the integration has access to — meeting notes, planning docs, architecture decisions stored outside the databases. This uses the existing bearer token auth, no MCP required. MCP was evaluated and ruled out: it requires user-based OAuth and is designed for AI-native clients (Claude Desktop, Cursor), not a programmatic Flask backend.

---

## Features

### Advisor UX — markdown rendering, action callouts, approve button, auto-scroll
The Advisor returns markdown-formatted responses (bold, lists, headers) but they're rendered as plain text. Add a lightweight markdown renderer (e.g. `marked.js`) to chat messages in both Brain Dump and Advisor. Additionally, proposed action messages should stand out visually — suggested approach is a callout card with a distinct background color and border (similar to a notification or diff block) rather than inline text, so the user can immediately identify what's being proposed vs. what's being explained. Alongside this, add an inline "Approve" button directly on the callout so confirmation is one click rather than typing "yes". The button would POST to `/api/advisor/message` with `{"message": "yes"}` — no backend change needed. Finally, both chat threads (Brain Dump and Advisor) should auto-scroll to the bottom when a new message is appended — currently the thread doesn't reliably scroll after the response renders, requiring manual scrolling to see the answer. Fix with `requestAnimationFrame` to ensure scroll runs after the DOM has fully painted the new content.

### Weekly Review panel
A dedicated tab for end-of-week or start-of-week review. Two sections:
1. **Coming up** — items, conversations, and decisions slated for the near term (next 1–2 weeks), grouped by owner or workstream, so the week ahead is visible at a glance.
2. **Needs clarification** — items VTPM has low confidence about: unclear scope, no due date and no owner, orphaned items with no workstream context, or anything that hasn't been touched in a while and may be stale. Claude synthesizes this list from the Notion snapshot and project context, flagging anything it can't confidently place on the timeline. Goal is to use this as a weekly hygiene check to keep the database clean and well-contextualised.

### Configurable assistant name ("Bert")
Replace the hardcoded "Virtual TPM" label throughout the UI with a configurable name read from an env var (`VTPM_NAME`, defaulting to "Virtual TPM"). Desired name: **Bert**. Affects: page title, header `<h1>`, browser tab title, and any references in the system prompt. The system prompt persona could also be lightly adjusted to match — e.g. "You are Bert, a technical project manager assistant…"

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

### Streaming Claude responses in chat (Brain Dump + Advisor)
Switch from waiting for the full Claude response to streaming tokens as they're generated. The Anthropic SDK supports this via `client.messages.stream()`. Frontend would use `EventSource` or chunked fetch to render words as they arrive — makes the chat feel much more responsive on long responses. Requires refactoring the affected endpoints to use Server-Sent Events (SSE) instead of a single JSON response.

### Real-time backend status during processing
Surface what the backend is doing while a request is in flight — e.g. "Fetching Notion context… Calling Claude… Writing to Notion…". Also requires SSE. Lower priority than streaming responses since the spinner already signals that work is happening; this would add granularity for debugging and transparency.
