# Virtual TPM

Single-tab web dashboard for managing the Salesforce CRM migration project. Handles triage, tracking, and prioritization across Notion, Google Calendar, and Basecamp so you only see what requires attention today.

---

## Prerequisites

- Python 3.12+
- Docker + Docker Compose (for containerised runs)
- A Google Cloud project with the Calendar API enabled
- A Notion integration with access to your workspace
- A Basecamp account with a personal access token

---

## 1. Notion setup

### Create three databases and one page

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
| Status | Select — Made · Needs input · Communicated · Deferred |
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

Create a regular Notion page (not a database). Update it weekly with sections for current project state, what's on track, what's at risk, key milestones, and people/dynamics context. The system reads this page verbatim and includes it in every Claude API call.

### Create a Notion integration

1. Go to [https://www.notion.so/my-integrations](https://www.notion.so/my-integrations)
2. Create a new integration, give it a name (e.g. "Virtual TPM")
3. Copy the **Internal Integration Token** — this is your `NOTION_API_KEY`
4. Share each of the three databases and the context page with the integration (open the page → Share → invite the integration by name)

### Copy database and page IDs

Open each database/page in Notion. The ID is the 32-character hex string in the URL:

```
https://www.notion.so/Your-Database-Title-<DATABASE_ID>?v=...
```

Copy these four IDs into `.env`:

```
NOTION_ITEMS_DB_ID=
NOTION_DECISIONS_DB_ID=
NOTION_CONVERSATIONS_DB_ID=
NOTION_CONTEXT_PAGE_ID=
```

---

## 2. Google Calendar setup

1. Go to [Google Cloud Console](https://console.cloud.google.com/) and create a project (or use an existing one)
2. Enable the **Google Calendar API** for the project
3. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID**
4. Application type: **Desktop app**
5. Download the credentials file and save it as `credentials.json` in the project root
6. Add your Google account as a test user under **OAuth consent screen → Test users**

The first time you run `python main.py`, a browser window opens for the OAuth flow. After you authorise, a `token.json` file is written to the project root and reused on all subsequent runs.

---

## 3. Basecamp setup

1. Log in to Basecamp
2. Go to [https://launchpad.37signals.com/integrations](https://launchpad.37signals.com/integrations) and generate a **Personal Access Token**
3. Find your **Account ID** — it's the number in your Basecamp URL: `https://3.basecamp.com/<ACCOUNT_ID>/`
4. Set a descriptive `BASECAMP_USER_AGENT` — Basecamp requires this, e.g. `VirtualTPM (your@email.com)`

---

## 4. Configure `.env`

Copy the template and fill in all values:

```bash
cp .env.example .env
```

Minimum required keys to start:

```bash
ANTHROPIC_API_KEY=        # from console.anthropic.com
NOTION_API_KEY=
NOTION_ITEMS_DB_ID=
NOTION_DECISIONS_DB_ID=
NOTION_CONVERSATIONS_DB_ID=
NOTION_CONTEXT_PAGE_ID=
GOOGLE_CALENDAR_CREDENTIALS_JSON=credentials.json
GOOGLE_CALENDAR_TOKEN_JSON=token.json
GOOGLE_CALENDAR_ID=primary
BASECAMP_ACCOUNT_ID=
BASECAMP_ACCESS_TOKEN=
BASECAMP_USER_AGENT=VirtualTPM (your@email.com)
FLASK_SECRET_KEY=<any random string>
```

---

## 5. First run (local)

```bash
pip install -r requirements.txt
python main.py
```

On first run:

1. A browser window opens for Google OAuth — authorise access to your calendar
2. `token.json` is written to the project root
3. The app starts on `http://localhost:5000`
4. Open the dashboard — the active tab is selected automatically by time of day

The morning brief is pre-generated at 08:30 and the evening brief at 17:30. Open the tab any time after that and the brief is already there. If it's stale or you want a fresh one, use the Refresh button.

---

## 6. Docker run

For Docker, place your OAuth credentials in the `google_credentials/` directory and update `.env` to point there:

```bash
mkdir -p google_credentials
cp credentials.json google_credentials/credentials.json
```

Update `.env`:

```bash
GOOGLE_CALENDAR_CREDENTIALS_JSON=google_credentials/credentials.json
GOOGLE_CALENDAR_TOKEN_JSON=google_credentials/token.json
```

**First run** (OAuth flow requires a browser — do this locally before deploying):

```bash
python main.py   # completes OAuth, writes google_credentials/token.json
```

Then build and start with Docker Compose:

```bash
docker compose up --build
```

The app is available at `http://localhost:5000`. The `google_credentials/` directory is mounted as a volume so `token.json` persists across container restarts and rebuilds.

---

## 7. EC2 deployment

1. Launch an EC2 instance (Amazon Linux 2 or Ubuntu). `t3.small` is sufficient.

2. Install Docker and Docker Compose:

   ```bash
   # Amazon Linux 2
   sudo yum update -y
   sudo yum install -y docker
   sudo service docker start
   sudo usermod -aG docker ec2-user
   # install compose plugin
   sudo mkdir -p /usr/local/lib/docker/cli-plugins
   sudo curl -SL https://github.com/docker/compose/releases/latest/download/docker-compose-linux-x86_64 \
     -o /usr/local/lib/docker/cli-plugins/docker-compose
   sudo chmod +x /usr/local/lib/docker/cli-plugins/docker-compose
   ```

3. Open port 5000 in the EC2 security group (inbound TCP 5000 from your IP, or 0.0.0.0/0 if you want it accessible from anywhere — restrict to your IP for security).

4. Copy the project to the instance (or clone from git):

   ```bash
   scp -r /path/to/vtpm ec2-user@<instance-ip>:~/vtpm
   ```

5. Copy your `.env` and `google_credentials/token.json` to the instance (the OAuth flow must be done locally first — see step 6 above):

   ```bash
   scp .env ec2-user@<instance-ip>:~/vtpm/.env
   scp -r google_credentials ec2-user@<instance-ip>:~/vtpm/google_credentials
   ```

6. On the instance:

   ```bash
   cd ~/vtpm
   docker compose up -d --build
   ```

7. Access the dashboard at `http://<instance-ip>:5000`

To keep the container running after logout and restart it on reboot, `restart: unless-stopped` is already set in `docker-compose.yml`.

---

## Architecture notes

- **No database** — all state lives in Notion. The app is stateless except for the in-memory brief cache (4-hour TTL).
- **Background scheduler** — a daemon thread runs `schedule` to trigger brief generation at the configured times. If the container restarts, the next scheduled time triggers a fresh generation.
- **Notion API** — uses `requests` directly, not the `notion-client` SDK (the SDK silently drops property values from database query responses).
- **Brief cache** — morning and evening briefs are stored in module-level variables and expire after 4 hours. Opening the dashboard tab does not trigger a generation — the brief must already be cached or you use the Refresh button.
