# Virtual TPM v1.2 — High Level Spec

> **Target version:** v1.2
> **Baseline:** v1.1.2 (tag `v1.1.2`, commit `39daeb0`)
> **Status:** Spec complete, implementation pending

## Overview

Four features:

1. **Advisor UX** — action callout cards with Approve button, auto-scroll
2. **Weekly Review panel** — new tab for upcoming work and items needing clarification
3. **Bert** — configurable assistant name
4. **Layout** — constrained content width for readability

---

## Feature 1: Advisor UX

### Action callout cards
Proposed actions currently appear as a small muted note below the assistant message ("Pending: …"). Replace this with a visually distinct callout card that makes the proposed action impossible to miss and easy to act on.

The callout sits below the assistant message text and contains:
- A brief description of what will happen
- An **Approve** button (sends "yes" to the advisor)
- A **Dismiss** button (sends "no" to the advisor)

The callout disappears after either button is clicked and is replaced by the advisor's next response.

### Auto-scroll
Both Brain Dump and Advisor threads scroll to the bottom after every new message. Current implementation uses `thread.scrollTop = thread.scrollHeight` synchronously, which can fire before the DOM finishes painting the new content. Fix with `requestAnimationFrame`.

---

## Feature 2: Weekly Review panel

### Purpose
A dedicated tab for reviewing what's ahead and catching anything that needs more context before VTPM can properly account for it. Intended as a lightweight weekly hygiene check — not a brief, not a project view, but a focused "is everything in order?" surface.

### Tab placement
After Evening: **Morning · Brain Dump · Advisor · Evening · Weekly**

The Weekly tab gets a distinct accent color (teal/cyan, separate from the blue used elsewhere) to signal it's a different mode — review rather than action.

### Two sections

**Coming up (next 14 days)**
Items, conversations, and decisions that fall within the next 14 calendar days, based on due dates and nudge dates. Sorted chronologically. Goal: see what's actually on the horizon at a glance.

**Needs your input**
Claude reviews the full Notion snapshot and flags two categories:

*Ambiguous timeline* — items that don't have enough context to confirm they fall safely outside the 14-day window. If it's plausible that something could need to be tackled within 14 days but the data doesn't make that clear, it should surface here. The goal is to force a conscious decision: either confirm it's not near-term, or fold it into the timeline.

*Insufficient context* — items Claude can't confidently track or schedule regardless of timeline:
- No owner and no due date
- Vague or unclear title/scope
- Not touched in 14+ days with no resolution in sight
- Conversations with no nudge date and no recent activity
- Relevance to current project phase is unclear

For each flagged item Claude writes a 1-sentence explanation of what's missing or ambiguous.

### Session model
Same pattern as morning/evening briefs: generated on demand (button), cached to disk for the calendar day. "Refresh" button forces regeneration.

---

## Feature 3: Bert

Replace the hardcoded "Virtual TPM" label with a configurable name read from the `VTPM_NAME` environment variable (default: `"Virtual TPM"`).

Affected surfaces:
- Browser `<title>`
- Header `<h1>`
- System prompt persona line: "You are {name}, a technical project manager assistant…"

`VTPM_NAME=Bert` in `.env` is the desired configuration.

---

## Feature 4: Layout

### Content width
The main content area (`#content`) gets `max-width: 1024px` and is centered with `margin: 0 auto`. The header nav stays full width — only the content area is constrained.

### Chat bubbles
Chat bubble `max-width` reduced from `78%` to `75%`. At 1024px content width this gives ~768px max bubble width — comfortable reading line length.

---

## Out of scope for v1.2
- Streaming Claude responses (SSE refactor)
- Real-time backend status
- Integrations (Jira, Slack, Gmail, broader Notion search)
