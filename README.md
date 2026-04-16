# Virtual TPM

Single-tab web dashboard for managing the Salesforce CRM migration project. Handles triage, tracking, and prioritisation across Notion, Google Calendar, and Basecamp so you only see what requires attention today.

**Features:**
- **Morning / evening briefs** — Claude-generated daily summaries from all data sources, pre-built on a schedule and cached
- **Brain dump** — paste any meeting transcript, Slack thread, or note and have Claude extract and stage items, decisions, and conversations for one-click filing to Notion
- **Advisor** — multi-session AI chat with full project context; proposes and executes Notion writes with confirmation
- **Decisions tracker** — inline context summaries, archive action, mark-communicated flow
- **Weekly review** — Claude-synthesised weekly status across all open work
- **Roadmap overview** — 8-week forward view with Claude-grouped scope buckets
- **Stats header** — live attention count and bandwidth signal from Notion

---

## Prerequisites

- Python 3.12+
- Docker + Docker Compose (for containerised runs)
- A Google Cloud project with the Calendar API enabled
- A Notion integration with access to your workspace
- A Basecamp OAuth app (see Basecamp setup below)
- An Anthropic API key

---

## 1. Notion setup

### Create three databases and two pages

Create the following in your Notion workspace. Each database needs the exact properties listed — the API writes to them by name.

**Items database**

| Property | Type |
|---|---|
| Title | Title |
| Type | Select — Task · Blocker · Risk · Context |
| Status | Select — Open · In Progress · Done · Deferred · Waiting |
| Owner | Select — Elie · Bitty · FSM · Nathan · Todd · Andrew · Ken · Other |
| Priority | Select — P1 · P2 · P3 |
| Due | Date |
| Source | Select — Meeting · Slack · Note · Basecamp · System |
| Risk Flag | Checkbox |
| Notes | Rich Text |
| Created | Created time |
| Last edited | Last edited time |

**Decisions database**

| Property | Type |
|---|---|
| Title | Title |
| Status | Select — Made · Needs input · Communicated · Deferred · Archived |
| Made by | Select — Elie · Elie + Todd · Team · FSM |
| Date made | Date |
| Communicate to | Multi-select — Todd · Andrew · Marissa · Ken · Bitty · FSM · All |
| Communicated | Checkbox |
| Context | Rich Text |
| Outcome | Rich Text |
| Source | Select — Meeting · Slack · Note · System |
| Created | Created time |

**Conversations database**

| Property | Type |
|---|---|
| Topic | Title |
| With | Select — Todd · Andrew · Ken · Marissa · Bitty · FSM · Nathan · Other |
| Status | Select — Pending · Nudge sent · Happened · Deferred · Cancelled |
| Priority | Select — P1 · P2 · P3 |
| Due by | Date |
| Nudge date | Date |
| Initiated | Date |
| Outcome | Rich Text |
| Blocks | Relation → Items database |
| Notes | Rich Text |
| Source | Select — Meeting · Slack · Note · System |
| Created | Created time |

**Project Context page**

A regular Notion page (not a database). Update it weekly with sections for current project state, what's on track, what's at risk, key milestones, and people/dynamics context. Included verbatim in every Claude API call.

**Project Memory page**

A regular Notion page for persistent notes that survive brief regeneration: recurring meeting cadences, people context, standing assumptions. The Advisor can append to this page. Optional — if `NOTION_MEMORY_PAGE_ID` is not set, a placeholder is used instead.

### Create a Notion integration

1. Go to [https://www.notion.so/my-integrations](https://www.notion.so/my-integrations)
2. Create a new integration and copy the **Internal Integration Token** — this is your `NOTION_API_KEY`
3. Share each of the three databases and both pages with the integration (open the page → Share → invite the integration by name)

### Copy database and page IDs

Open each database/page in Notion. The ID is the 32-character hex string in the URL:

```
https://www.notion.so/Your-Database-Title-<DATABASE_ID>?v=...
```

---

## 2. Google Calendar setup

1. Go to [Google Cloud Console](https://console.cloud.google.com/) and enable the **Google Calendar API**
2. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID**
3. Application type: **Desktop app**
4. Download the credentials file and save it as `credentials.json` in the project root
5. Add your Google account as a test user under **OAuth consent screen → Test users**

The first time you run `python3 main.py`, a browser window opens for the OAuth flow. After authorising, `token.json` is written to the project root and reused on all subsequent runs.

---

## 3. Basecamp setup

Basecamp requires an OAuth app — personal access tokens work initially but expire after two weeks. The app handles token refresh automatically.

1. Go to [https://launchpad.37signals.com/integrations](https://launchpad.37signals.com/integrations) and register a new application
2. Set the redirect URI to `http://localhost:5000/basecamp/callback`
3. Note your **Client ID** and **Client Secret**
4. Complete the OAuth authorization code flow to obtain an **access token** and **refresh token**:

   ```bash
   # Step 1 — open this URL in a browser and authorize:
   https://launchpad.37signals.com/authorization/new?type=web_server&client_id=<CLIENT_ID>&redirect_uri=http://localhost:5000/basecamp/callback

   # Step 2 — exchange the code from the redirect for tokens:
   curl -X POST https://launchpad.37signals.com/authorization/token \
     -d "type=web_server&client_id=<CLIENT_ID>&client_secret=<CLIENT_SECRET>&redirect_uri=http://localhost:5000/basecamp/callback&code=<CODE>"
   ```

5. Find your **Account ID** — it's the number in your Basecamp URL: `https://3.basecamp.com/<ACCOUNT_ID>/`
6. Find your **Person ID** by running (after configuring `.env`):

   ```bash
   python3 -c "import sys; sys.path.insert(0,'src'); import basecamp_client; basecamp_client.print_people()"
   ```

When the access token expires, the app automatically refreshes it using the refresh token and writes the new tokens back to `.env`.

---

## 4. Configure `.env`

```bash
cp .env.example .env
```

All required keys:

```bash
# Anthropic
ANTHROPIC_API_KEY=

# Notion
NOTION_API_KEY=
NOTION_ITEMS_DB_ID=
NOTION_DECISIONS_DB_ID=
NOTION_CONVERSATIONS_DB_ID=
NOTION_CONTEXT_PAGE_ID=
NOTION_MEMORY_PAGE_ID=        # optional

# Google Calendar
GOOGLE_CALENDAR_CREDENTIALS_JSON=credentials.json
GOOGLE_CALENDAR_TOKEN_JSON=token.json
GOOGLE_CALENDAR_ID=primary

# Basecamp
BASECAMP_ACCOUNT_ID=
BASECAMP_ACCESS_TOKEN=
BASECAMP_REFRESH_TOKEN=
BASECAMP_CLIENT_ID=
BASECAMP_CLIENT_SECRET=
BASECAMP_REDIRECT_URI=http://localhost:5000/basecamp/callback
BASECAMP_USER_AGENT=VirtualTPM (your@email.com)
BASECAMP_PERSON_ID=           # optional, saves one API call per run

# App
VTPM_NAME=Virtual TPM         # display name shown in the dashboard header
FLASK_SECRET_KEY=             # any random string
DRY_RUN=false                 # set to true to log Notion writes without executing them
```

---

## 5. First run (local)

```bash
pip install -r requirements.txt
python3 main.py
```

On first run:

1. A browser window opens for Google OAuth — authorise access to your calendar
2. `token.json` is written to the project root
3. The app starts on `http://localhost:5000`

The morning brief is pre-generated at 08:30 and the evening brief at 17:30 (configurable via `MORNING_BRIEF_HOUR` etc. in `.env`). If neither has been generated yet, use the Refresh button on the relevant tab.

---

## 6. Docker run

Place your OAuth credentials in `google_credentials/` and update `.env`:

```bash
mkdir -p google_credentials
cp credentials.json google_credentials/credentials.json
```

```bash
# .env
GOOGLE_CALENDAR_CREDENTIALS_JSON=google_credentials/credentials.json
GOOGLE_CALENDAR_TOKEN_JSON=google_credentials/token.json
```

Complete the Google OAuth flow locally first (writes `google_credentials/token.json`), then:

```bash
docker compose up --build
```

The `google_credentials/` directory is volume-mounted so `token.json` persists across container restarts.

---

## 7. EC2 deployment

1. Launch an EC2 instance (`t3.small` is sufficient — Amazon Linux 2 or Ubuntu)

2. Install Docker:

   ```bash
   sudo yum update -y && sudo yum install -y docker
   sudo service docker start && sudo usermod -aG docker ec2-user
   sudo mkdir -p /usr/local/lib/docker/cli-plugins
   sudo curl -SL https://github.com/docker/compose/releases/latest/download/docker-compose-linux-x86_64 \
     -o /usr/local/lib/docker/cli-plugins/docker-compose
   sudo chmod +x /usr/local/lib/docker/cli-plugins/docker-compose
   ```

3. Open port 5000 in the EC2 security group (restrict to your IP)

4. Copy the project and secrets:

   ```bash
   scp -r /path/to/vtpm ec2-user@<instance-ip>:~/vtpm
   scp .env ec2-user@<instance-ip>:~/vtpm/.env
   scp -r google_credentials ec2-user@<instance-ip>:~/vtpm/google_credentials
   ```

5. Start:

   ```bash
   cd ~/vtpm && docker compose up -d --build
   ```

`restart: unless-stopped` is already set in `docker-compose.yml`.

---

## 8. Running tests

```bash
pip install -r requirements.txt
python3 -m pytest
```

104 tests covering `notion_client`, `orchestrator`, and `advisor` pure functions and session lifecycle. No Notion/Anthropic credentials required — all external calls are mocked.

---

## Repository structure

```
vtpm/
├── main.py               # Flask entry point
├── src/                  # Python modules
│   ├── advisor.py        # Multi-session AI advisor
│   ├── basecamp_client.py
│   ├── calendar_client.py
│   ├── notion_client.py
│   ├── orchestrator.py   # Brief generation, brain dump processing
│   ├── prompts.py        # All Claude prompt templates
│   └── scheduler.py      # Background brief scheduler
├── static/               # CSS, JS, favicon
├── templates/            # Jinja2 HTML template
├── tests/                # pytest test suite
├── docs/                 # Specs and backlog
├── assets/               # Source images/icons
├── mockups/              # HTML mockups for UI features
├── cache/                # Generated brief JSON (gitignored)
└── logs/                 # vtpm.log (gitignored)
```

---

## Architecture notes

- **No database** — all persistent state lives in Notion. The app is stateless between restarts except for the brief disk cache.
- **Brief cache** — four brief types (morning, evening, weekly, overview) are generated by Claude and stored in `cache/` as JSON. Memory cache has a 4-hour TTL; disk cache is valid for the calendar day. Opening the dashboard never triggers a generation — briefs are pre-built on a schedule or via the Refresh button.
- **Background scheduler** — a daemon thread runs `schedule` to trigger brief generation at the configured times. Restarts simply wait for the next scheduled time.
- **Streaming** — brain dump and Advisor responses stream tokens via SSE so the UI is responsive during long Claude calls.
- **Notion API** — uses `requests` directly, not the `notion-client` SDK (the SDK silently drops property values from database query responses).
- **Dry-run mode** — set `DRY_RUN=true` to log all Notion writes without executing them. Useful for testing prompts without polluting the workspace.
