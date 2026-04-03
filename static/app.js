/**
 * app.js — Virtual TPM dashboard frontend logic.
 *
 * Handles:
 *   - Tab switching (Morning / Brain Dump / Evening)
 *   - Morning brief rendering
 *   - Brain Dump chat interface with session history
 *   - Evening brief rendering
 *   - Inline status updates (items, conversations, decisions)
 *   - Integration status display
 */

// ---------------------------------------------------------------------------
// State
// ---------------------------------------------------------------------------

const state = {
  activeTab: null,
  inputType: "Meeting transcript",
  chatHistory: [],   // [{ role: "user"|"assistant", content: str }]
  morningBrief: null,
  eveningBrief: null,
  contextItemId: null,  // notion_id of waiting item being addressed, if any
};

// ---------------------------------------------------------------------------
// Utilities
// ---------------------------------------------------------------------------

function fmt(isoStr) {
  if (!isoStr) return "—";
  const d = new Date(isoStr);
  if (isNaN(d)) return isoStr;
  return d.toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function fmtDate(isoStr) {
  if (!isoStr) return "—";
  const d = new Date(isoStr + "T00:00:00");
  if (isNaN(d)) return isoStr;
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function fmtTime(isoStr) {
  if (!isoStr) return "";
  const d = new Date(isoStr);
  if (isNaN(d)) return isoStr;
  return d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
}

function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str || "";
  return div.innerHTML;
}

function priorityBadge(p) {
  if (!p) return "";
  const cls = `badge-${p.toLowerCase()}`;
  return `<span class="badge ${cls}">${escapeHtml(p)}</span>`;
}

function showLoading(container) {
  container.innerHTML = `<div class="loading-spinner"><div class="spinner-icon"></div> Loading…</div>`;
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

// ---------------------------------------------------------------------------
// Tab management
// ---------------------------------------------------------------------------

function activateTab(tabName) {
  state.activeTab = tabName;

  document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });

  document.querySelectorAll(".tab-panel, #brain-dump-panel").forEach(panel => {
    panel.classList.toggle("active", panel.id === `${tabName}-panel`);
  });

  if (tabName === "morning") loadMorningBrief(false);
  if (tabName === "evening") loadEveningBrief(false);
  if (tabName === "brain-dump") loadWaitingItems();
  if (tabName === "weekly") loadWeeklyReview(false);
}

function autoSelectTab() {
  return "brain-dump";
}

// ---------------------------------------------------------------------------
// Morning brief
// ---------------------------------------------------------------------------

async function loadMorningBrief(force = false) {
  const panel = document.getElementById("morning-panel");
  if (!force && state.morningBrief) {
    renderMorningBrief(state.morningBrief);
    return;
  }
  showLoading(panel);
  try {
    const brief = await api(force ? "/api/refresh-morning" : "/api/morning");
    if (brief.status === "no_cache") {
      renderBriefEmpty(panel, "morning");
      return;
    }
    state.morningBrief = brief;
    renderMorningBrief(brief);
  } catch (err) {
    panel.innerHTML = `<div class="empty-state">Failed to load morning brief: ${escapeHtml(err.message)}</div>`;
  }
}

function renderBriefEmpty(panel, type) {
  let label, refreshUrl;
  if (type === "morning") {
    label = "morning brief";
    refreshUrl = "/api/refresh-morning";
  } else if (type === "weekly") {
    label = "weekly review";
    refreshUrl = "/api/refresh-weekly";
  } else {
    label = "evening brief";
    refreshUrl = "/api/refresh-evening";
  }
  panel.innerHTML = `
    <div class="empty-state brief-empty">
      <p>No ${label} for today yet.</p>
      <button class="btn btn-primary" onclick="${type === 'weekly' ? 'loadWeeklyReview(true)' : `generateBrief('${type}')`}">Generate ${label}</button>
    </div>
  `;
}

async function generateBrief(type) {
  const panel = document.getElementById(`${type}-panel`);
  showLoading(panel);
  try {
    const brief = await api(`/api/refresh-${type}`);
    if (type === "morning") {
      state.morningBrief = brief;
      renderMorningBrief(brief);
    } else {
      state.eveningBrief = brief;
      renderEveningBrief(brief);
    }
  } catch (err) {
    panel.innerHTML = `<div class="empty-state">Failed to generate brief: ${escapeHtml(err.message)}</div>`;
  }
}

function renderMorningBrief(brief) {
  const panel = document.getElementById("morning-panel");
  if (brief.error) {
    panel.innerHTML = `<div class="empty-state">Error: ${escapeHtml(brief.error)}</div>`;
    return;
  }

  const now = new Date();
  const focusHours = parseFloat((brief.focus_time_summary || "").match(/[\d.]+/)?.[0] || 0);
  const limitedFocus = focusHours < 2;

  const generatedAt = brief._generated_at ? fmt(brief._generated_at) : "just now";
  let html = `
    <div class="brief-header">
      <span class="brief-date">${now.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" })}</span>
      <span class="focus-time">⏱ ${escapeHtml(brief.focus_time_summary || "—")}</span>
      <div class="brief-meta">
        <span>Generated ${escapeHtml(generatedAt)}</span>
        <button class="btn btn-ghost btn-sm" onclick="generateBrief('morning')">Refresh</button>
      </div>
    </div>
  `;

  if (limitedFocus) {
    html += `<div class="warning-banner">⚠ Limited focus time today — consider deferring P2 items</div>`;
  }

  if (brief.meeting_prep?.length) {
    html += `
      <div class="section">
        <div class="section-header">
          <span class="section-title">Meeting prep</span>
          <span class="section-count">${brief.meeting_prep.length}</span>
        </div>
    `;
    for (const m of brief.meeting_prep) {
      const bullets = (m.notes || "").split("• ").filter(Boolean).map(b =>
        `<li>${escapeHtml(b.trim())}</li>`
      ).join("");
      html += `
        <div class="card" style="border-left:3px solid var(--accent)">
          <div class="card-title">${escapeHtml(m.meeting)}</div>
          <div class="card-meta">
            <span>${escapeHtml(m.time || "")}</span>
            ${m.attendees?.length ? `<span>with ${m.attendees.map(escapeHtml).join(", ")}</span>` : ""}
          </div>
          ${bullets ? `<ul class="meeting-prep-notes">${bullets}</ul>` : `<div class="card-notes">${escapeHtml(m.notes || "")}</div>`}
        </div>
      `;
    }
    html += `</div>`;
  }

  // Today's priorities
  if (brief.priorities?.length) {
    html += `
      <div class="section">
        <div class="section-header">
          <span class="section-title">Today's priorities</span>
          <span class="section-count">${brief.priorities.length}</span>
        </div>
    `;
    for (const item of brief.priorities) {
      const urgencyClass = item.urgency === "red" ? "urgency-red"
                         : item.urgency === "orange" ? "urgency-orange"
                         : "urgency-green";
      html += `
        <div class="card urgency-card ${urgencyClass}" id="item-card-${item.notion_id}">
          <div class="card-title">${escapeHtml(item.title)}</div>
          <div class="card-meta">
            <span>${escapeHtml(item.owner || "")}</span>
            ${item.due ? `<span>Due ${fmtDate(item.due)}</span>` : ""}
          </div>
          <div class="card-notes">${escapeHtml(item.reason)}</div>
          <div class="card-actions">
            <select class="status-select" onchange="updateItemStatus('${item.notion_id}', this.value)">
              <option>Open</option>
              <option>In Progress</option>
              <option>Done</option>
              <option>Deferred</option>
              <option>Waiting</option>
            </select>
            ${advisorBtn(`Re: "${item.title}": `)}
          </div>
        </div>
      `;
    }
    html += `</div>`;
  }

  // Flags
  if (brief.flags?.length) {
    html += `
      <div class="section">
        <div class="section-header">
          <span class="section-title">Flags requiring attention</span>
          <span class="section-count">${brief.flags.length}</span>
        </div>
    `;
    for (const flag of brief.flags) {
      html += `
        <div class="card flag-card ${escapeHtml(flag.type || "")}">
          <div class="card-title">${escapeHtml(flag.title)}</div>
          <div class="card-notes">${escapeHtml(flag.detail)}</div>
          ${flag.blocks ? `<div class="card-meta" style="margin-top:6px">Blocking: ${escapeHtml(flag.blocks)}</div>` : ""}
          <div class="card-actions">${advisorBtn(`Re: "${flag.title}": `)}</div>
        </div>
      `;
    }
    html += `</div>`;
  }

  // Uncommunicated decisions
  if (brief.uncommunicated_decisions?.length) {
    html += `
      <div class="section">
        <div class="section-header">
          <span class="section-title">Uncommunicated decisions</span>
          <span class="section-count">${brief.uncommunicated_decisions.length}</span>
        </div>
    `;
    for (const d of brief.uncommunicated_decisions) html += renderDecisionCard(d);
    html += `</div>`;
  }

  panel.innerHTML = html;
  attachAdvisorButtons(panel);
}

// ---------------------------------------------------------------------------
// Evening brief
// ---------------------------------------------------------------------------

async function loadEveningBrief(force = false) {
  const panel = document.getElementById("evening-panel");
  if (!force && state.eveningBrief) {
    renderEveningBrief(state.eveningBrief);
    return;
  }
  showLoading(panel);
  try {
    const brief = await api(force ? "/api/refresh-evening" : "/api/evening");
    if (brief.status === "no_cache") {
      renderBriefEmpty(panel, "evening");
      return;
    }
    state.eveningBrief = brief;
    renderEveningBrief(brief);
  } catch (err) {
    panel.innerHTML = `<div class="empty-state">Failed to load evening brief: ${escapeHtml(err.message)}</div>`;
  }
}

function renderEveningBrief(brief) {
  const panel = document.getElementById("evening-panel");
  if (brief.error) {
    panel.innerHTML = `<div class="empty-state">Error: ${escapeHtml(brief.error)}</div>`;
    return;
  }

  const generatedAt = brief._generated_at ? fmt(brief._generated_at) : "just now";
  let html = `
    <div class="brief-header">
      <span class="brief-date">End of day wrap-up</span>
      <div class="brief-meta">
        <span>Generated ${escapeHtml(generatedAt)}</span>
        <button class="btn btn-ghost btn-sm" onclick="generateBrief('evening')">Refresh</button>
      </div>
    </div>
  `;

  // What moved today
  if (brief.moved_today?.length) {
    html += `
      <div class="section">
        <div class="section-header">
          <span class="section-title">What moved today</span>
          <span class="section-count">${brief.moved_today.length}</span>
        </div>
    `;
    for (const m of brief.moved_today) {
      html += `
        <div class="card">
          <div class="card-title">${escapeHtml(m.title)}</div>
          <div class="card-meta">
            <span class="badge badge-neutral">${escapeHtml(m.from_status)}</span>
            → <span class="badge badge-neutral">${escapeHtml(m.to_status)}</span>
          </div>
        </div>
      `;
    }
    html += `</div>`;
  }

  // Stalled P1s
  if (brief.stalled_p1s?.length) {
    html += `
      <div class="section">
        <div class="section-header">
          <span class="section-title">Stalled P1s</span>
          <span class="section-count">${brief.stalled_p1s.length}</span>
        </div>
    `;
    for (const s of brief.stalled_p1s) {
      html += `
        <div class="card flag-card">
          <div class="card-title">${escapeHtml(s.title)}</div>
          <div class="card-meta"><span>${s.days_open} day${s.days_open !== 1 ? "s" : ""} open</span></div>
          <div class="card-notes">${escapeHtml(s.concern)}</div>
          <div class="card-actions">${advisorBtn(`Re: "${s.title}": `)}</div>
        </div>
      `;
    }
    html += `</div>`;
  }

  // Nudges needed
  if (brief.nudges_needed?.length) {
    html += `
      <div class="section">
        <div class="section-header">
          <span class="section-title">Conversations needing nudges</span>
          <span class="section-count">${brief.nudges_needed.length}</span>
        </div>
    `;
    for (const n of brief.nudges_needed) {
      html += `
        <div class="card" id="conv-card-${n.notion_id}">
          <div class="card-title">${escapeHtml(n.topic)}</div>
          <div class="card-meta">
            <span>With ${escapeHtml(n.with)}</span>
            <span class="badge badge-risk">Overdue ${n.overdue_by_days}d</span>
            ${n.blocks ? `<span>Blocking: ${escapeHtml(n.blocks)}</span>` : ""}
          </div>
          <div class="card-actions">
            <button class="btn btn-ghost btn-sm" onclick="markNudgeSent('${n.notion_id}')">Mark nudge sent</button>
            ${advisorBtn(`Re: conversation "${n.topic}" with ${n.with}: `)}
          </div>
        </div>
      `;
    }
    html += `</div>`;
  }

  // Uncommunicated decisions
  if (brief.uncommunicated_decisions?.length) {
    html += `
      <div class="section">
        <div class="section-header">
          <span class="section-title">Decisions to communicate</span>
          <span class="section-count">${brief.uncommunicated_decisions.length}</span>
        </div>
    `;
    for (const d of brief.uncommunicated_decisions) html += renderDecisionCard(d);
    html += `</div>`;
  }

  // Tomorrow's plan
  if (brief.tomorrow_priorities?.length || brief.tomorrow_focus_summary) {
    html += `
      <div class="section">
        <div class="section-header">
          <span class="section-title">Tomorrow's plan</span>
        </div>
    `;
    if (brief.tomorrow_focus_summary) {
      html += `<div class="warning-banner" style="background:rgba(108,142,245,0.08);border-color:rgba(108,142,245,0.25);color:var(--accent)">${escapeHtml(brief.tomorrow_focus_summary)}</div>`;
    }
    for (const t of (brief.tomorrow_priorities || [])) {
      html += `
        <div class="card">
          <div class="card-title">${escapeHtml(t.title)}</div>
          <div class="card-notes">${escapeHtml(t.reason)}</div>
        </div>
      `;
    }
    html += `</div>`;
  }

  panel.innerHTML = html;
  attachAdvisorButtons(panel);
}

// ---------------------------------------------------------------------------
// Weekly Review
// ---------------------------------------------------------------------------

async function loadWeeklyReview(force = false) {
  const panel = document.getElementById("weekly-panel");
  showLoading(panel);
  try {
    const review = await api(force ? "/api/refresh-weekly" : "/api/weekly");
    if (review.status === "no_cache") {
      renderBriefEmpty(panel, "weekly");
      return;
    }
    renderWeeklyReview(review);
  } catch (err) {
    panel.innerHTML = `<div class="empty-state">Failed to load weekly review: ${escapeHtml(err.message)}</div>`;
  }
}

function formatWeekDay(isoDate) {
  if (!isoDate) return "No date";
  const d = new Date(isoDate + "T00:00:00");
  const today = new Date(); today.setHours(0,0,0,0);
  const diff = Math.round((d - today) / 86400000);
  if (diff === 0) return "Today";
  if (diff === 1) return "Tomorrow";
  return d.toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric" });
}

function renderWeeklyItem(item, showReschedule = true) {
  const entityClass = `filed-entity-${escapeHtml(item.type)}`;
  const canReschedule = showReschedule && item.date && item.type !== "decision";
  const safeId = escapeHtml(item.notion_id);
  const safeType = escapeHtml(item.type);
  const safeDate = escapeHtml(item.date || "");
  const today = new Date().toISOString().split("T")[0];

  return `
    <div class="weekly-row" id="weekly-row-${safeId}">
      <div class="weekly-row-main">
        <span class="filed-entity-badge ${entityClass}">${escapeHtml(ENTITY_LABELS[item.type] || item.type)}</span>
        <span class="weekly-row-title">${escapeHtml(item.title)}</span>
        ${item.owner ? `<span class="weekly-row-owner">${escapeHtml(item.owner)}</span>` : ""}
      </div>
      <div class="weekly-row-actions">
        ${canReschedule ? `<button class="btn btn-ghost btn-sm" onclick="toggleRescheduleForm('${safeId}')">Reschedule</button>` : ""}
        ${advisorBtn(`Re: "${item.title}": `)}
      </div>
      ${canReschedule ? `
        <div class="reschedule-form" id="reschedule-form-${safeId}" style="display:none">
          <input type="date" id="reschedule-date-${safeId}" value="${safeDate}" min="${today}">
          <input type="text" id="reschedule-reason-${safeId}" placeholder="Reason for rescheduling…">
          <div class="reschedule-form-actions">
            <button class="btn btn-primary btn-sm" onclick="submitReschedule('${safeId}', '${safeType}', '${safeDate}')">Confirm</button>
            <button class="btn btn-ghost btn-sm" onclick="toggleRescheduleForm('${safeId}')">Cancel</button>
          </div>
        </div>
      ` : ""}
    </div>
  `;
}

function renderWeeklyReview(review) {
  const panel = document.getElementById("weekly-panel");
  if (review.error) {
    panel.innerHTML = `<div class="empty-state">Error: ${escapeHtml(review.error)}</div>`;
    return;
  }

  const generatedAt = review._generated_at ? fmt(review._generated_at) : "just now";
  let html = `
    <div class="brief-header">
      <span class="brief-date">Weekly Review</span>
      <div class="brief-meta">
        <span>Generated ${escapeHtml(generatedAt)}</span>
        <button class="btn btn-ghost btn-sm" onclick="loadWeeklyReview(true)">Refresh</button>
      </div>
    </div>
  `;

  // Needs input — top, emphasized
  if (review.needs_input?.length) {
    html += `
      <div class="section weekly-needs-input-section">
        <div class="section-header">
          <span class="section-title">⚠ Needs your input</span>
          <span class="section-count">${review.needs_input.length}</span>
        </div>
    `;
    for (const item of review.needs_input) {
      const entityClass = `filed-entity-${escapeHtml(item.type)}`;
      html += `
        <div class="weekly-needs-input-row" id="weekly-row-${escapeHtml(item.notion_id)}">
          <div class="weekly-row-main">
            <span class="filed-entity-badge ${entityClass}">${escapeHtml(ENTITY_LABELS[item.type] || item.type)}</span>
            <span class="weekly-row-title">${escapeHtml(item.title)}</span>
          </div>
          <div class="weekly-needs-reason">${escapeHtml(item.reason)}</div>
          <div class="weekly-row-actions">${advisorBtn(`Re: "${item.title}": `)}</div>
        </div>
      `;
    }
    html += `</div>`;
  }

  // Split coming_up into overdue vs upcoming
  const todayStr = new Date().toISOString().split("T")[0];
  const overdueItems = (review.coming_up || []).filter(i => i.date && i.date < todayStr);
  const upcomingItems = (review.coming_up || []).filter(i => !i.date || i.date >= todayStr);

  // Overdue
  if (overdueItems.length) {
    html += `
      <div class="section weekly-overdue-section">
        <div class="section-header">
          <span class="section-title">⚠ Overdue</span>
          <span class="section-count">${overdueItems.length}</span>
        </div>
    `;
    let lastDay = null;
    for (const item of overdueItems) {
      const dayKey = item.date || "";
      if (dayKey !== lastDay) {
        if (lastDay !== null) html += `<div class="week-day-gap"></div>`;
        html += `<div class="week-day-header">${escapeHtml(formatWeekDay(dayKey))}</div>`;
        lastDay = dayKey;
      }
      html += renderWeeklyItem(item);
    }
    html += `</div>`;
  }

  // Coming up — grouped by day
  if (upcomingItems.length) {
    html += `
      <div class="section">
        <div class="section-header">
          <span class="section-title">Coming up — next 14 days</span>
          <span class="section-count">${upcomingItems.length}</span>
        </div>
    `;
    let lastDay = null;
    for (const item of upcomingItems) {
      const dayKey = item.date || "";
      if (dayKey !== lastDay) {
        if (lastDay !== null) html += `<div class="week-day-gap"></div>`;
        html += `<div class="week-day-header">${escapeHtml(formatWeekDay(dayKey))}</div>`;
        lastDay = dayKey;
      }
      html += renderWeeklyItem(item);
    }
    html += `</div>`;
  } else if (!overdueItems.length) {
    html += `<div class="section"><div class="empty-state" style="padding:16px">Nothing due in the next 14 days.</div></div>`;
  }

  panel.innerHTML = html;
  attachAdvisorButtons(panel);
}

// ---------------------------------------------------------------------------
// Brain Dump
// ---------------------------------------------------------------------------

function setInputType(type) {
  state.inputType = type;
  document.querySelectorAll(".type-pill").forEach(pill => {
    pill.classList.toggle("active", pill.dataset.type === type);
  });
}

const ENTITY_LABELS = { item: "Item", decision: "Decision", conversation: "Conversation" };
const STAKEHOLDERS = ["Elie", "Bitty", "FSM", "Nathan", "Todd", "Andrew", "Ken", "Marissa", "Other"];

function buildFiledSummaryEl(filedSummary) {
  const newItems = filedSummary.filter(f => !f.skipped);
  const skipped  = filedSummary.filter(f => f.skipped);
  const counts = {};
  newItems.forEach(f => { counts[f.entity] = (counts[f.entity] || 0) + 1; });
  const countStr = Object.entries(counts).map(([k, v]) => `${v} ${k}(s)`).join(", ");

  const summary = document.createElement("div");
  summary.className = "filed-summary";

  let inner = `<div class="filed-title">✓ Filed ${escapeHtml(countStr || "0 items")}</div>`;
  inner += `<ul>${newItems.map(f => {
    const meta = [];
    if (f.priority) meta.push(f.priority);
    if (f.owner)    meta.push(f.owner);
    if (f.due)      meta.push(`Due ${fmtDate(f.due)}`);
    if (f.nudge_date) meta.push(`Nudge ${fmtDate(f.nudge_date)}`);
    if (f.with)     meta.push(`With ${escapeHtml(f.with)}`);
    if (f.communicate_to?.length) meta.push(`→ ${f.communicate_to.map(escapeHtml).join(", ")}`);
    return `
    <li>
      <span class="filed-entity-badge filed-entity-${escapeHtml(f.entity)}">${escapeHtml(ENTITY_LABELS[f.entity] || f.entity)}</span>
      ${escapeHtml(f.title)}
      ${meta.length ? `<span class="filed-meta">${meta.join(" · ")}</span>` : ""}
    </li>`;
  }).join("")}</ul>`;

  if (skipped.length > 0) {
    inner += `<div class="filed-skipped">Already in Notion (${skipped.length} skipped)</div>`;
  }

  summary.innerHTML = inner;
  return summary;
}

function appendMessage(role, content, filedSummary = null) {
  const thread = document.getElementById("chat-thread");
  const div = document.createElement("div");
  div.className = `chat-message ${role}`;

  if (filedSummary && filedSummary.length > 0) {
    div.appendChild(buildFiledSummaryEl(filedSummary));
  } else {
    div.textContent = content;
  }

  thread.appendChild(div);
  requestAnimationFrame(() => { thread.scrollTop = thread.scrollHeight; });
}

async function sendMessage() {
  const input = document.getElementById("chat-input");
  const content = input.value.trim();
  if (!content) return;

  input.value = "";
  input.style.height = "auto";

  appendMessage("user", content);
  state.chatHistory.push({ role: "user", content });

  // Show typing indicator
  const thread = document.getElementById("chat-thread");
  const typingDiv = document.createElement("div");
  typingDiv.className = "chat-message assistant typing-indicator";
  typingDiv.id = "typing-indicator";
  typingDiv.innerHTML = `<span class="chat-spinner"></span>`;
  thread.appendChild(typingDiv);
  requestAnimationFrame(() => { thread.scrollTop = thread.scrollHeight; });

  try {
    const result = await api("/api/process", {
      method: "POST",
      body: JSON.stringify({
        content,
        input_type: state.inputType,
        extra_context: "",
        history: state.chatHistory.slice(0, -1), // exclude the message we just added
      }),
    });

    typingDiv.remove();

    if (result.type === "items") {
      if (!result.items || result.items.length === 0) {
        appendMessage("assistant", "Nothing actionable found in that content.");
        state.chatHistory.push({ role: "assistant", content: "Nothing actionable found." });
      } else {
        renderStagingPanel(result.items);
        // history updated after user confirms filing
      }
    } else {
      appendMessage("assistant", result.message);
      state.chatHistory.push({ role: "assistant", content: result.message });
    }
  } catch (err) {
    typingDiv.remove();
    appendMessage("assistant", `Error: ${err.message}`);
  }
}

function newSession() {
  state.chatHistory = [];
  document.getElementById("chat-thread").innerHTML = "";
}

function renderStagingPanel(items) {
  const thread = document.getElementById("chat-thread");

  const panel = document.createElement("div");
  panel.className = "staging-panel";

  const header = document.createElement("div");
  header.className = "staging-header";
  header.innerHTML = `
    <span class="staging-label">Review before filing</span>
    <span class="staging-hint">Uncheck to skip · click title to edit</span>
  `;
  panel.appendChild(header);

  const list = document.createElement("div");
  list.className = "staging-list";

  items.forEach((item, idx) => {
    const card = document.createElement("div");
    card.className = "staging-card";
    card.dataset.index = idx;

    const entityClass = `filed-entity-${item.entity}`;
    const entityLabel = ENTITY_LABELS[item.entity] || item.entity;

    // Field pills per entity type
    let pillsHtml = "";
    if (item.entity === "item") {
      const priorityOpts = ["", "P1", "P2", "P3"].map(p =>
        `<option value="${p}" ${(item.priority || "") === p ? "selected" : ""}>${p || "Priority…"}</option>`
      ).join("");
      const dueVal = escapeHtml(item.due || "");
      pillsHtml = `
        <select class="staging-select staging-field" data-field="priority">${priorityOpts}</select>
        <input type="date" class="staging-date staging-field" data-field="due" value="${dueVal}">
      `;
    } else if (item.entity === "conversation") {
      const withOpts = ["", ...STAKEHOLDERS].map(s =>
        `<option value="${s}" ${(item.with || "") === s ? "selected" : ""}>${s || "With…"}</option>`
      ).join("");
      const nudgeVal = escapeHtml(item.nudge_date || "");
      pillsHtml = `
        <select class="staging-select staging-field" data-field="with">${withOpts}</select>
        <input type="date" class="staging-date staging-field" data-field="nudge_date" value="${nudgeVal}">
      `;
    } else if (item.entity === "decision") {
      const commTo = Array.isArray(item.communicate_to)
        ? item.communicate_to.join(", ")
        : (item.communicate_to || "");
      pillsHtml = `
        <input type="text" class="staging-text staging-field" data-field="communicate_to"
          value="${escapeHtml(commTo)}" placeholder="Communicate to…">
      `;
    }

    card.innerHTML = `
      <label class="staging-check">
        <input type="checkbox" class="staging-checkbox" checked>
      </label>
      <div class="staging-card-body">
        <div class="staging-title-row">
          <span class="filed-entity-badge ${entityClass}">${escapeHtml(entityLabel)}</span>
          <span class="staging-title-text" contenteditable="true" spellcheck="false">${escapeHtml(item.title)}</span>
        </div>
        ${pillsHtml ? `<div class="staging-pills">${pillsHtml}</div>` : ""}
      </div>
    `;

    list.appendChild(card);
  });

  panel.appendChild(list);

  // Footer
  const footer = document.createElement("div");
  footer.className = "staging-footer";
  footer.innerHTML = `
    <button class="btn btn-primary staging-file-btn">File ${items.length} item${items.length !== 1 ? "s" : ""} →</button>
    <span class="staging-skip-count"></span>
  `;
  panel.appendChild(footer);

  // Checkbox → update count + dim card
  function updateCount() {
    const total = items.length;
    const checked = panel.querySelectorAll(".staging-checkbox:checked").length;
    const btn = footer.querySelector(".staging-file-btn");
    const skipEl = footer.querySelector(".staging-skip-count");
    btn.textContent = `File ${checked} item${checked !== 1 ? "s" : ""} →`;
    btn.disabled = checked === 0;
    const skipped = total - checked;
    skipEl.textContent = skipped > 0 ? `${skipped} excluded` : "";
  }

  panel.querySelectorAll(".staging-checkbox").forEach(cb => {
    cb.addEventListener("change", (e) => {
      e.target.closest(".staging-card").classList.toggle("staging-excluded", !e.target.checked);
      updateCount();
    });
  });

  // File button
  footer.querySelector(".staging-file-btn").addEventListener("click", async () => {
    const confirmedItems = [];

    panel.querySelectorAll(".staging-card").forEach((card) => {
      const cb = card.querySelector(".staging-checkbox");
      if (!cb.checked) return;

      const idx = parseInt(card.dataset.index, 10);
      const base = { ...items[idx] };

      // Read edited title
      const titleEl = card.querySelector(".staging-title-text");
      if (titleEl) base.title = titleEl.textContent.trim() || base.title;

      // Read field controls
      card.querySelectorAll(".staging-field").forEach(field => {
        const key = field.dataset.field;
        const val = field.value.trim();
        if (key === "communicate_to") {
          base[key] = val ? val.split(",").map(s => s.trim()).filter(Boolean) : [];
        } else {
          base[key] = val || null;
        }
      });

      confirmedItems.push(base);
    });

    if (!confirmedItems.length) return;

    const btn = footer.querySelector(".staging-file-btn");
    btn.disabled = true;
    btn.textContent = "Filing…";

    try {
      const result = await api("/api/file", {
        method: "POST",
        body: JSON.stringify({ items: confirmedItems }),
      });

      // Replace staging panel with success summary
      const summaryDiv = document.createElement("div");
      summaryDiv.className = "chat-message assistant";
      summaryDiv.appendChild(buildFiledSummaryEl(result.items_filed || []));
      panel.replaceWith(summaryDiv);

      requestAnimationFrame(() => { thread.scrollTop = thread.scrollHeight; });

      loadStats();

      if (state.contextItemId && result.items_filed?.length > 0) {
        try {
          await api(`/api/item/${state.contextItemId}`, {
            method: "PATCH",
            body: JSON.stringify({ status: "Open" }),
          });
        } catch (_) {}
        state.contextItemId = null;
        loadWaitingItems();
      }

      const newCount = (result.items_filed || []).filter(f => !f.skipped).length;
      state.chatHistory.push({ role: "assistant", content: `[Filed ${newCount} item(s) to Notion]` });

    } catch (err) {
      btn.disabled = false;
      updateCount();
      appendMessage("assistant", `Error filing items: ${err.message}`);
    }
  });

  thread.appendChild(panel);
  requestAnimationFrame(() => { thread.scrollTop = thread.scrollHeight; });
}

async function loadWaitingItems() {
  const container = document.getElementById("waiting-items");
  try {
    const items = await api("/api/items");
    const waiting = items.filter(i => i.status === "Waiting");
    if (!waiting.length) {
      container.innerHTML = `<div class="empty-state" style="padding:12px">No items waiting for context.</div>`;
      return;
    }
    container.innerHTML = waiting.map(item => `
      <div class="card" style="margin-bottom:6px">
        <div class="card-title">${escapeHtml(item.title)}</div>
        <div class="card-meta">${escapeHtml(item.owner || "")} ${item.due ? `· Due ${fmtDate(item.due)}` : ""}</div>
        <div class="card-actions">
          <button class="btn btn-ghost btn-sm prefill-btn" data-title="${escapeHtml(item.title)}" data-id="${escapeHtml(item.notion_id || item.id || "")}">Add context</button>
        </div>
      </div>
    `).join("");

    container.querySelectorAll(".prefill-btn").forEach(btn => {
      btn.addEventListener("click", () => prefillChat(btn.dataset.title, btn.dataset.id));
    });
  } catch (err) {
    container.innerHTML = `<div class="empty-state" style="padding:12px">Could not load waiting items.</div>`;
  }
}

function prefillChat(title, notionId = null) {
  const input = document.getElementById("chat-input");
  input.value = `Context on: ${title}\n\n`;
  input.focus();
  state.contextItemId = notionId || null;
}

// ---------------------------------------------------------------------------
// Inline update actions
// ---------------------------------------------------------------------------

async function updateItemStatus(id, status) {
  try {
    await api(`/api/item/${id}`, { method: "PATCH", body: JSON.stringify({ status }) });
  } catch (err) {
    alert(`Failed to update: ${err.message}`);
  }
}

function renderDecisionCard(d) {
  return `
    <div class="card" id="decision-card-${d.notion_id}">
      <div class="card-title">${escapeHtml(d.title)}</div>
      <div class="card-meta">
        <span>Made ${fmtDate(d.date_made)}</span>
        <span>→ ${escapeHtml((d.communicate_to || []).join(", "))}</span>
      </div>
      <div class="card-context" id="decision-context-${d.notion_id}" style="display:none"></div>
      <div class="card-actions">
        <button class="btn btn-ghost btn-sm" onclick="toggleDecisionContext('${d.notion_id}', this)">Context ▾</button>
        <button class="btn btn-ghost btn-sm" onclick="markDecisionCommunicated('${d.notion_id}')">Mark communicated</button>
        <button class="btn btn-ghost btn-sm" onclick="archiveDecision('${d.notion_id}')">Not needed</button>
      </div>
    </div>
  `;
}

const _decisionContextCache = {};

async function toggleDecisionContext(id, btn) {
  const contextEl = document.getElementById(`decision-context-${id}`);
  if (contextEl.style.display !== "none") {
    contextEl.style.display = "none";
    btn.textContent = "Context ▾";
    return;
  }
  contextEl.style.display = "block";
  btn.textContent = "Context ▴";
  if (_decisionContextCache[id]) {
    contextEl.innerHTML = _decisionContextCache[id];
    return;
  }
  contextEl.innerHTML = `<span class="text-muted">Loading…</span>`;
  try {
    const result = await api(`/api/decision/${id}/context`);
    const html = escapeHtml(result.context);
    _decisionContextCache[id] = html;
    contextEl.innerHTML = html;
  } catch (err) {
    contextEl.innerHTML = `<span class="text-muted">Failed to load context.</span>`;
  }
}

async function markDecisionCommunicated(id) {
  try {
    await api(`/api/decision/${id}`, { method: "PATCH", body: JSON.stringify({ action: "communicated" }) });
    const card = document.getElementById(`decision-card-${id}`);
    if (card) card.remove();
  } catch (err) {
    alert(`Failed to update: ${err.message}`);
  }
}

function toggleRescheduleForm(id) {
  const form = document.getElementById(`reschedule-form-${id}`);
  if (form) form.style.display = form.style.display === "none" ? "block" : "none";
}

async function submitReschedule(id, type, currentDate) {
  const newDate = document.getElementById(`reschedule-date-${id}`)?.value;
  const reason = document.getElementById(`reschedule-reason-${id}`)?.value.trim() || "";
  if (!newDate) return;
  try {
    await api("/api/reschedule", {
      method: "POST",
      body: JSON.stringify({ notion_id: id, type, current_date: currentDate, new_date: newDate, reason }),
    });
    loadWeeklyReview(true);
  } catch (err) {
    alert(`Failed to reschedule: ${err.message}`);
  }
}

async function archiveDecision(id) {
  try {
    await api(`/api/decision/${id}`, { method: "PATCH", body: JSON.stringify({ action: "archive" }) });
    const card = document.getElementById(`decision-card-${id}`);
    if (card) card.remove();
  } catch (err) {
    alert(`Failed to update: ${err.message}`);
  }
}

async function markNudgeSent(id) {
  try {
    await api(`/api/conversation/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ action: "nudge" }),
    });
    const card = document.getElementById(`conv-card-${id}`);
    if (card) card.remove();
  } catch (err) {
    alert(`Failed to update: ${err.message}`);
  }
}

// ---------------------------------------------------------------------------
// Header stats
// ---------------------------------------------------------------------------

async function loadStats() {
  try {
    const s = await api("/api/stats");
    const bar = document.getElementById("stats-bar");
    bar.innerHTML = `
      <span class="stat-badge stat-${s.attention_color}" title="Items needing attention">${s.attention_count}</span>
      <span class="stat-sep">/</span>
      <span class="stat-badge stat-${s.bandwidth_color}" title="Total open items">${s.total_count}</span>
    `;
  } catch {
    // best-effort
  }
}

// ---------------------------------------------------------------------------
// Integration status
// ---------------------------------------------------------------------------

async function loadStatus() {
  try {
    const status = await api("/api/status");
    const bar = document.getElementById("status-bar");
    const sources = ["notion", "calendar", "basecamp", "anthropic"];
    bar.innerHTML = sources.map(s => {
      const ok = status[s]?.ok;
      return `<span class="status-dot ${ok ? "ok" : "error"}" title="${s}: ${ok ? "OK" : (status[s]?.error || "error")}"></span>`;
    }).join("") + `<span style="margin-left:4px">${sources.filter(s => status[s]?.ok).length}/${sources.length} sources</span>`;
  } catch {
    // status check is best-effort
  }
}

// ---------------------------------------------------------------------------
// Advisor helpers
// ---------------------------------------------------------------------------

function focusAdvisorWithContext(context) {
  const input = document.getElementById("advisor-input");
  input.value = context;
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 160) + "px";
  input.focus();
  input.setSelectionRange(input.value.length, input.value.length);
}

function attachAdvisorButtons(panel) {
  panel.querySelectorAll(".advisor-btn").forEach(btn => {
    btn.addEventListener("click", () => focusAdvisorWithContext(btn.dataset.context));
  });
}

function advisorBtn(context) {
  const safe = escapeHtml(context).replace(/"/g, "&quot;");
  return `<button class="btn btn-ghost btn-sm advisor-btn" data-context="${safe}">To advisor →</button>`;
}

// ---------------------------------------------------------------------------
// Advisor

const advisorState = {
  sessionLoaded: false,
};

async function initAdvisorSession() {
  const badge = document.getElementById("advisor-context-badge");
  const thread = document.getElementById("advisor-thread");
  badge.textContent = "Loading context…";
  thread.innerHTML = "";
  advisorState.sessionLoaded = false;

  try {
    const result = await api("/api/advisor/session", { method: "POST" });
    const c = result.counts;
    badge.textContent = `${c.items} items · ${c.conversations} conversations · ${c.decisions} decisions`;
    advisorState.sessionLoaded = true;
  } catch (err) {
    badge.textContent = "Failed to load context";
  }
}

function appendAdvisorMessage(role, content, pendingAction = null) {
  const thread = document.getElementById("advisor-thread");
  const div = document.createElement("div");
  div.className = `chat-message ${role}`;
  if (role === "assistant" && typeof marked !== "undefined") {
    div.innerHTML = marked.parse(content, { breaks: true });
  } else {
    div.textContent = content;
  }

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
      sendAdvisorMessage("yes");
    });
    callout.querySelector(".action-dismiss-btn").addEventListener("click", () => {
      callout.remove();
      sendAdvisorMessage("no");
    });
    div.appendChild(callout);
  }

  thread.appendChild(div);
  requestAnimationFrame(() => { thread.scrollTop = thread.scrollHeight; });
}

async function sendAdvisorMessage(messageOverride = null) {
  const input = document.getElementById("advisor-input");
  const content = messageOverride !== null ? messageOverride : input.value.trim();
  if (!content) return;

  if (messageOverride === null) {
    input.value = "";
    input.style.height = "auto";
  }
  appendAdvisorMessage("user", content);

  const thread = document.getElementById("advisor-thread");
  const typingDiv = document.createElement("div");
  typingDiv.className = "chat-message assistant typing-indicator";
  typingDiv.id = "advisor-typing";
  typingDiv.innerHTML = `<span class="chat-spinner"></span>`;
  thread.appendChild(typingDiv);
  requestAnimationFrame(() => { thread.scrollTop = thread.scrollHeight; });

  try {
    const result = await api("/api/advisor/message", {
      method: "POST",
      body: JSON.stringify({ message: content }),
    });
    typingDiv.remove();
    appendAdvisorMessage("assistant", result.message, result.pending_action);
    // Refresh stats if an action was just confirmed and executed (no pending action means it ran)
    if (!result.pending_action) loadStats();
  } catch (err) {
    typingDiv.remove();
    appendAdvisorMessage("assistant", `Error: ${err.message}`);
  }
}

function initAdvisorInput() {
  const input = document.getElementById("advisor-input");
  input.addEventListener("input", () => {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 160) + "px";
  });
  input.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      sendAdvisorMessage();
    }
  });
}

// ---------------------------------------------------------------------------
// Chat input auto-resize and keyboard shortcut
// ---------------------------------------------------------------------------

function initChatInput() {
  const input = document.getElementById("chat-input");
  input.addEventListener("input", () => {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 160) + "px";
  });
  input.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      sendMessage();
    }
  });
}

// ---------------------------------------------------------------------------
// Init
// ---------------------------------------------------------------------------

document.addEventListener("DOMContentLoaded", () => {
  // Tab buttons
  document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.addEventListener("click", () => activateTab(btn.dataset.tab));
  });

  // Input type pills
  document.querySelectorAll(".type-pill").forEach(pill => {
    pill.addEventListener("click", () => setInputType(pill.dataset.type));
  });

  // Brain dump send + new session
  document.getElementById("send-btn").addEventListener("click", sendMessage);
  document.getElementById("new-session-btn").addEventListener("click", newSession);
  initChatInput();

  // Advisor send + new session
  document.getElementById("advisor-send-btn").addEventListener("click", () => sendAdvisorMessage());
  document.getElementById("advisor-new-session-btn").addEventListener("click", initAdvisorSession);
  initAdvisorInput();

  // Load header stats and integration status
  loadStats();
  loadStatus();

  // Init advisor session in sidebar on page load
  initAdvisorSession();

  // Auto-select tab
  activateTab(autoSelectTab());

  // Set first input type pill as active
  setInputType(state.inputType);
});
