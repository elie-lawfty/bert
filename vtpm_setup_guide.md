# Virtual TPM — Setup Guide
**Complete this before starting the Claude Code session.**  
Estimated time: 45–60 minutes.

---

## Overview

You need to set up four things:
1. **Notion** — create the databases and get API credentials
2. **Google Calendar** — create API credentials
3. **Basecamp** — get a personal access token
4. **Your `.env` file** — collect all credentials in one place

At the end of this guide you'll have a completed `.env` file ready to drop into the project.

---

## Step 1 — Notion Setup (~20 min)

### 1a. Create a Notion integration

1. Go to https://www.notion.so/my-integrations
2. Click **+ New integration**
3. Name it `Virtual TPM`
4. Select your workspace
5. Under **Capabilities**, ensure these are checked:
   - Read content
   - Update content
   - Insert content
6. Click **Save**
7. Copy the **Internal Integration Token** — it looks like `secret_abc123...`

```
NOTION_API_KEY=secret_abc123...
```

---

### 1b. Create the Items database

1. In Notion, create a new page — title it **TPM Items**
2. Add a database (inline or full page — doesn't matter)
3. Add the following properties exactly as listed (delete any default properties Notion adds):

| Property name | Type | Options |
|---|---|---|
| `Title` | Title | *(default — keep it)* |
| `Type` | Select | Task, Blocker, Risk, Context |
| `Status` | Select | Open, In Progress, Done, Deferred, Waiting |
| `Owner` | Select | Elie, Bitty, FSM, Nathan, Todd, Andrew, Ken, Other |
| `Priority` | Select | P1, P2, P3 |
| `Due` | Date | *(no options needed)* |
| `Source` | Select | Meeting, Slack, Note, Basecamp, System |
| `Risk Flag` | Checkbox | *(no options needed)* |
| `Notes` | Text | *(no options needed)* |
| `Created` | Created time | *(no options needed)* |
| `Last edited` | Last edited time | *(no options needed)* |

4. **Get the database ID:**
   - Open the database as a full page
   - Copy the URL — it looks like: `https://www.notion.so/yourworkspace/abc123def456...?v=...`
   - The database ID is the long string between the last `/` and the `?` — 32 characters, with hyphens
   - Example: `abc123de-f456-7890-abcd-ef1234567890`

```
NOTION_ITEMS_DB_ID=abc123de-f456-7890-abcd-ef1234567890
```

---

### 1c. Create the Decisions database

1. Create a new Notion page — title it **TPM Decisions**
2. Add a database with these properties:

| Property name | Type | Options |
|---|---|---|
| `Title` | Title | *(default)* |
| `Status` | Select | Made, Needs input, Communicated, Deferred |
| `Made by` | Select | Elie, Elie + Todd, Team, FSM |
| `Date made` | Date | *(no options)* |
| `Communicate to` | Multi-select | Todd, Andrew, Marissa, Ken, Bitty, FSM, All |
| `Communicated` | Checkbox | *(no options)* |
| `Context` | Text | *(no options)* |
| `Outcome` | Text | *(no options)* |
| `Source` | Select | Meeting, Slack, Note, System |
| `Created` | Created time | *(no options)* |

3. Copy the database ID the same way as above.

```
NOTION_DECISIONS_DB_ID=abc123de-f456-7890-abcd-ef1234567890
```

---

### 1d. Create the Conversations database

1. Create a new Notion page — title it **TPM Conversations**
2. Add a database with these properties:

| Property name | Type | Options |
|---|---|---|
| `Title` | Title | *(default)* |
| `With` | Select | Todd, Andrew, Ken, Marissa, Bitty, FSM, Nathan, Other |
| `Status` | Select | Pending, Nudge sent, Happened, Deferred, Cancelled |
| `Priority` | Select | P1, P2, P3 |
| `Due by` | Date | *(no options)* |
| `Nudge date` | Date | *(no options)* |
| `Initiated` | Date | *(no options)* |
| `Outcome` | Text | *(no options)* |
| `Blocks` | Relation | → point to **TPM Items** database |
| `Notes` | Text | *(no options)* |
| `Source` | Select | Meeting, Slack, Note, System |
| `Created` | Created time | *(no options)* |

> **For the `Blocks` relation:** Click the property type → select "Relation" → search for and select your **TPM Items** database. You can leave "Show on TPM Items" off.

3. Copy the database ID.

```
NOTION_CONVERSATIONS_DB_ID=abc123de-f456-7890-abcd-ef1234567890
```

---

### 1e. Create the Project Context page

1. Create a new Notion page — title it **TPM Project Context**
2. Paste in this starter template and fill it out now (takes 5 minutes — this is the most important grounding context for the AI):

```
## Current project state
[2–4 sentences on where things stand overall with the Salesforce migration]

## What's on track
- 

## What's at risk
- 

## Key upcoming milestones
- [Date]: [Milestone]

## People and dynamics to be aware of
- FSM (Daniel, John, Matthew): external Salesforce integration partner
- IS team training planned for Q2
- [Any other relevant context]
```

3. **Get the page ID:**
   - Open the page
   - Click the `...` menu (top right) → **Copy link**
   - The page ID is the last part of the URL after the final `-`, 32 characters
   - Example URL: `https://www.notion.so/My-Page-Title-abc123def4567890abcdef1234567890`
   - Page ID: `abc123def4567890abcdef1234567890` (add hyphens if needed: `abc123de-f456-7890-abcd-ef1234567890`)

```
NOTION_CONTEXT_PAGE_ID=abc123de-f456-7890-abcd-ef1234567890
```

---

### 1f. Connect your integration to all four pages

For **each** of the four Notion pages/databases you just created:
1. Open the page
2. Click `...` (top right) → **Connections** → **Connect to**
3. Search for and select **Virtual TPM**

Without this step, the API key won't have access even though you created it.

---

## Step 2 — Google Calendar Setup (~15 min)

### 2a. Create a Google Cloud project

1. Go to https://console.cloud.google.com
2. Click the project dropdown (top left) → **New Project**
3. Name it `Virtual TPM` → **Create**
4. Make sure the new project is selected in the dropdown

### 2b. Enable the Calendar API

1. In the left sidebar → **APIs & Services** → **Library**
2. Search for **Google Calendar API**
3. Click it → **Enable**

### 2c. Create OAuth2 credentials

1. Left sidebar → **APIs & Services** → **Credentials**
2. Click **+ Create Credentials** → **OAuth client ID**
3. If prompted to configure consent screen:
   - Click **Configure consent screen**
   - Choose **External** → **Create**
   - Fill in App name: `Virtual TPM`, User support email: your email, Developer contact: your email
   - Click **Save and continue** through the remaining steps (no scopes needed here)
   - On the final screen, click **Back to dashboard**
   - Go back to **Credentials** → **+ Create Credentials** → **OAuth client ID**
4. Application type: **Desktop app**
5. Name: `Virtual TPM`
6. Click **Create**
7. Click **Download JSON** — save this file as `credentials.json`

> **Where to put `credentials.json`:** You'll place it in the project root when Claude Code creates the project. For now, just keep it somewhere you can find it.

```
GOOGLE_CALENDAR_CREDENTIALS_JSON=credentials.json
GOOGLE_CALENDAR_TOKEN_JSON=token.json
GOOGLE_CALENDAR_ID=primary
```

> `token.json` doesn't exist yet — it gets created automatically the first time you run the app and complete the browser-based OAuth flow. Just set the path now.

---

## Step 3 — Basecamp Setup (~5 min)

### 3a. Get your account ID

1. Log into Basecamp at https://basecamp.com
2. Look at the URL — it will be something like `https://3.basecamp.com/1234567/`
3. The number is your account ID

```
BASECAMP_ACCOUNT_ID=1234567
```

### 3b. Generate a personal access token

Basecamp uses OAuth2 for API access. For single-user personal use, the simplest path is their OAuth flow:

1. Go to https://launchpad.37signals.com/integrations
2. Click **Register one** to register a new integration
3. Fill in:
   - Name: `Virtual TPM`
   - Website: `http://localhost`
   - Redirect URI: `http://localhost:5000/basecamp/callback`
4. Note your **Client ID** and **Client Secret**
5. Open this URL in your browser (replace `YOUR_CLIENT_ID`):
   ```
   https://launchpad.37signals.com/authorization/new?type=web_server&client_id=YOUR_CLIENT_ID&redirect_uri=http://localhost:5000/basecamp/callback
   ```
6. Authorize the app — you'll be redirected to localhost (which won't load yet, but that's fine)
7. Copy the `code` parameter from the URL: `http://localhost:5000/basecamp/callback?code=COPY_THIS`
8. Run this curl command to exchange it for a token (replace values):
   ```bash
   curl -X POST https://launchpad.37signals.com/authorization/token \
     -d "type=web_server&client_id=YOUR_CLIENT_ID&client_secret=YOUR_CLIENT_SECRET&redirect_uri=http://localhost:5000/basecamp/callback&code=YOUR_CODE"
   ```
9. Copy the `access_token` from the response

```
BASECAMP_ACCESS_TOKEN=your_access_token_here
BASECAMP_USER_AGENT=VirtualTPM (your@email.com)
```

> Replace `your@email.com` with your actual email — Basecamp requires a contact email in the User-Agent header.

---

## Step 4 — Assemble Your `.env` File

Create a file called `.env` in a safe location (you'll copy it into the project once Claude Code creates it). Fill in all values from the steps above:

```bash
# Anthropic
ANTHROPIC_API_KEY=sk-ant-...

# Notion
NOTION_API_KEY=secret_...
NOTION_ITEMS_DB_ID=
NOTION_DECISIONS_DB_ID=
NOTION_CONVERSATIONS_DB_ID=
NOTION_CONTEXT_PAGE_ID=

# Google Calendar
GOOGLE_CALENDAR_CREDENTIALS_JSON=credentials.json
GOOGLE_CALENDAR_TOKEN_JSON=token.json
GOOGLE_CALENDAR_ID=primary

# Basecamp
BASECAMP_ACCOUNT_ID=
BASECAMP_ACCESS_TOKEN=
BASECAMP_USER_AGENT=VirtualTPM (your@email.com)

# Email (leave blank for MVP)
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=
SMTP_PASS=
RECIPIENT_EMAIL=

# App
FLASK_SECRET_KEY=pick-any-long-random-string-here
FLASK_PORT=5000
MORNING_BRIEF_HOUR=8
MORNING_BRIEF_MINUTE=30
EVENING_BRIEF_HOUR=17
EVENING_BRIEF_MINUTE=30
```

> For `FLASK_SECRET_KEY`, just type any long random string — e.g. `my-vtpm-secret-key-2026-lawfty`

---

## Step 5 — Verify Before Starting Claude Code

Before starting the Claude Code session, confirm:

- [ ] Notion: TPM Items database created with all 11 properties
- [ ] Notion: TPM Decisions database created with all 10 properties  
- [ ] Notion: TPM Conversations database created with all 12 properties
- [ ] Notion: TPM Project Context page created and filled out
- [ ] Notion: Virtual TPM integration connected to all four pages
- [ ] Notion: All four IDs copied into `.env`
- [ ] Google Calendar: `credentials.json` downloaded and ready
- [ ] Basecamp: Access token generated
- [ ] `.env` file complete with no empty required fields

---

## Step 6 — Starting the Claude Code Session

Once your `.env` is complete and the checklist above is done:

1. Open Claude Code in your WSL terminal
2. Paste the contents of `vtpm_implementation_spec.md` 
3. Use this opening prompt:

> "Implement the attached spec exactly as written. Follow the build order in section 0. Ask me before deviating from anything. Start by scaffolding the full project structure with stubbed files, then confirm before moving to step 2."

4. When Claude Code finishes scaffolding, copy your `.env` and `credentials.json` into the project root
5. Run `python main.py` — your browser will open for Google OAuth. Complete the flow.
6. The dashboard will be available at `http://localhost:5000`

---

## First Run Checklist

- [ ] `python main.py` runs without errors
- [ ] Browser opens for Google OAuth — complete it
- [ ] `http://localhost:5000` loads the dashboard
- [ ] `/api/status` returns green for all integrations
- [ ] Morning tab loads (may show empty state if no items in Notion yet)
- [ ] Brain dump: paste a test sentence, confirm Claude responds
- [ ] Notion: verify a test item appears in TPM Items database after brain dump

---

## Troubleshooting

**Notion returns 404:** The integration isn't connected to that page. Go to the page → `...` → Connections → add Virtual TPM.

**Google Calendar auth loop:** Delete `token.json` and re-run — the OAuth flow will restart.

**Basecamp 401:** Your access token may have expired (they last 2 weeks). Repeat Step 3b to get a new one.

**Flask won't start:** Check that port 5000 isn't in use: `lsof -i :5000` in WSL. Kill any process on that port.
