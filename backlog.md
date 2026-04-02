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

*(none yet)*
