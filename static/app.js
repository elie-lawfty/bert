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

  document.getElementById("advisor-sidebar").style.display = tabName === "overview" ? "none" : "";

  if (tabName === "morning") loadMorningBrief(false);
  if (tabName === "evening") loadEveningBrief(false);
  if (tabName === "brain-dump") loadWaitingItems();
  if (tabName === "weekly") loadWeeklyReview(false);
  if (tabName === "overview") loadOverview(false);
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
  } else if (type === "overview") {
    label = "roadmap overview";
    refreshUrl = "/api/refresh-overview";
  } else {
    label = "evening brief";
    refreshUrl = "/api/refresh-evening";
  }
  panel.innerHTML = `
    <div class="empty-state brief-empty">
      <p>No ${label} for today yet.</p>
      <button class="btn btn-primary" onclick="${type === 'weekly' ? 'loadWeeklyReview(true)' : type === 'overview' ? 'loadOverview(true)' : `generateBrief('${type}')`}">Generate ${label}</button>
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

  // Meeting prep
  if (brief.meeting_prep?.length) {
    html += `<div class="list"><div class="list-header"><span class="list-header-title">Meeting prep</span><span class="list-header-count">${brief.meeting_prep.length}</span></div><div class="list-body">`;
    for (const m of brief.meeting_prep) {
      const attendees = (m.attendees || []).map(escapeHtml).join(" · ");
      const bullets = (m.notes || "").split("• ").filter(Boolean).map(b => `• ${b.trim()}`).join("  ");
      html += `
        <div class="list-row">
          <span class="badge badge-mtg">MTG</span>
          <span class="row-title">${escapeHtml(m.meeting)}</span>
          <span class="row-chip">${attendees}</span>
          <span class="row-date row-date-soon">${escapeHtml(m.time || "")}</span>
          <div class="row-actions"></div>
          ${bullets ? `<div class="row-note">${escapeHtml(bullets)}</div>` : ""}
        </div>`;
    }
    html += `</div></div>`;
  }

  // Today's priorities
  if (brief.priorities?.length) {
    html += `<div class="list"><div class="list-header"><span class="list-header-title">Today's priorities</span><span class="list-header-count">${brief.priorities.length}</span></div><div class="list-body">`;
    for (const item of brief.priorities) {
      const rowCls = item.urgency === "red" ? "row-overdue" : item.urgency === "orange" ? "row-today" : "";
      const dateCls = item.urgency === "red" ? "row-date-overdue" : item.urgency === "orange" ? "row-date-today" : "row-date-soon";
      const dueTxt = item.due ? fmtDate(item.due) : "";
      html += `
        <div class="list-row ${rowCls}" id="item-row-${escapeHtml(item.notion_id)}">
          <span class="badge badge-item">ITEM</span>
          <span class="row-title">${escapeHtml(item.title)}</span>
          <span class="row-chip">${escapeHtml(item.owner || "")}</span>
          <span class="row-date ${dateCls}">${dueTxt}</span>
          <div class="row-actions">
            <button class="btn btn-ghost btn-sm" onclick="markItemDone('${escapeHtml(item.notion_id)}')">Done</button>
            ${advisorBtn(`Re: "${item.title}": `)}
          </div>
          ${item.reason ? `<div class="row-note">${escapeHtml(item.reason)}</div>` : ""}
        </div>`;
    }
    html += `</div></div>`;
  }

  // Flags
  if (brief.flags?.length) {
    html += `<div class="list"><div class="list-header"><span class="list-header-title">Flags requiring attention</span><span class="list-header-count">${brief.flags.length}</span></div><div class="list-body">`;
    for (const flag of brief.flags) {
      const rowCls = (flag.type === "approaching_deadline" || flag.type === "stalled_conversation") ? "row-today" : "row-overdue";
      const note = [flag.detail, flag.blocks ? `Blocking: ${flag.blocks}` : ""].filter(Boolean).join(" · ");
      html += `
        <div class="list-row ${rowCls}">
          <span class="badge badge-risk">RISK</span>
          <span class="row-title">${escapeHtml(flag.title)}</span>
          <span class="row-chip"></span>
          <span class="row-date"></span>
          <div class="row-actions">${advisorBtn(`Re: "${flag.title}": `)}</div>
          ${note ? `<div class="row-note">${escapeHtml(note)}</div>` : ""}
        </div>`;
    }
    html += `</div></div>`;
  }

  // Uncommunicated decisions
  if (brief.uncommunicated_decisions?.length) {
    html += `<div class="list"><div class="list-header"><span class="list-header-title">Uncommunicated decisions</span><span class="list-header-count">${brief.uncommunicated_decisions.length}</span></div><div class="list-body">`;
    for (const d of brief.uncommunicated_decisions) html += renderDecisionRow(d);
    html += `</div></div>`;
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
    html += `<div class="list"><div class="list-header"><span class="list-header-title">What moved today</span><span class="list-header-count">${brief.moved_today.length}</span></div><div class="list-body">`;
    for (const m of brief.moved_today) {
      html += `
        <div class="list-row">
          <span></span>
          <span class="row-title">${escapeHtml(m.title)}</span>
          <span class="row-chip">${escapeHtml(m.from_status)}</span>
          <span class="row-date row-date-normal">→ ${escapeHtml(m.to_status)}</span>
          <span></span>
        </div>`;
    }
    html += `</div></div>`;
  }

  // Stalled P1s
  if (brief.stalled_p1s?.length) {
    html += `<div class="list"><div class="list-header"><span class="list-header-title">Stalled P1s</span><span class="list-header-count">${brief.stalled_p1s.length}</span></div><div class="list-body">`;
    for (const s of brief.stalled_p1s) {
      html += `
        <div class="list-row row-overdue">
          <span class="badge badge-risk">P1</span>
          <span class="row-title">${escapeHtml(s.title)}</span>
          <span class="row-chip">${s.days_open}d open</span>
          <span class="row-date row-date-overdue"></span>
          <div class="row-actions">${advisorBtn(`Re: "${s.title}": `)}</div>
          ${s.concern ? `<div class="row-note">${escapeHtml(s.concern)}</div>` : ""}
        </div>`;
    }
    html += `</div></div>`;
  }

  // Nudges needed
  if (brief.nudges_needed?.length) {
    html += `<div class="list"><div class="list-header"><span class="list-header-title">Conversations needing nudges</span><span class="list-header-count">${brief.nudges_needed.length}</span></div><div class="list-body">`;
    for (const n of brief.nudges_needed) {
      html += `
        <div class="list-row row-overdue" id="conv-row-${escapeHtml(n.notion_id)}">
          <span class="badge badge-conv">CONV</span>
          <span class="row-title">${escapeHtml(n.topic)}</span>
          <span class="row-chip">${escapeHtml(n.with)}</span>
          <span class="row-date row-date-overdue">${n.overdue_by_days}d overdue</span>
          <div class="row-actions">
            <button class="btn btn-ghost btn-sm" onclick="markNudgeSent('${escapeHtml(n.notion_id)}')">Mark nudge sent</button>
            ${advisorBtn(`Re: conversation "${n.topic}" with ${n.with}: `)}
          </div>
          ${n.blocks ? `<div class="row-note">Blocking: ${escapeHtml(n.blocks)}</div>` : ""}
        </div>`;
    }
    html += `</div></div>`;
  }

  // Uncommunicated decisions
  if (brief.uncommunicated_decisions?.length) {
    html += `<div class="list"><div class="list-header"><span class="list-header-title">Decisions to communicate</span><span class="list-header-count">${brief.uncommunicated_decisions.length}</span></div><div class="list-body">`;
    for (const d of brief.uncommunicated_decisions) html += renderDecisionRow(d);
    html += `</div></div>`;
  }

  // Tomorrow's plan
  if (brief.tomorrow_priorities?.length || brief.tomorrow_focus_summary) {
    const tCount = brief.tomorrow_priorities?.length || 0;
    html += `<div class="list"><div class="list-header"><span class="list-header-title">Tomorrow's plan</span>${tCount ? `<span class="list-header-count">${tCount}</span>` : ""}</div><div class="list-body">`;
    if (brief.tomorrow_focus_summary) {
      html += `
        <div class="list-row">
          <span></span>
          <span class="row-title" style="color:var(--accent)">${escapeHtml(brief.tomorrow_focus_summary)}</span>
          <span class="row-chip"></span>
          <span class="row-date"></span>
          <span></span>
        </div>`;
    }
    for (const t of (brief.tomorrow_priorities || [])) {
      html += `
        <div class="list-row">
          <span class="badge badge-item">ITEM</span>
          <span class="row-title">${escapeHtml(t.title)}</span>
          <span class="row-chip"></span>
          <span class="row-date row-date-normal"></span>
          <span></span>
          ${t.reason ? `<div class="row-note">${escapeHtml(t.reason)}</div>` : ""}
        </div>`;
    }
    html += `</div></div>`;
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

function renderWeeklyItem(item, urgency = "") {
  const canReschedule = item.date && item.type !== "decision";
  const safeId = escapeHtml(item.notion_id);
  const safeType = escapeHtml(item.type);
  const safeDate = escapeHtml(item.date || "");
  const today = new Date().toISOString().split("T")[0];
  const rowCls = urgency === "overdue" ? "row-overdue" : urgency === "today" ? "row-today" : "";
  const dateCls = urgency === "overdue" ? "row-date-overdue" : urgency === "today" ? "row-date-today" : "row-date-normal";
  const badgeCls = item.type === "conversation" ? "badge-conv" : item.type === "decision" ? "badge-dec" : "badge-item";
  const badgeLabel = (ENTITY_LABELS[item.type] || item.type).toUpperCase();
  const dateDisplay = item.date ? fmtDate(item.date) : "";

  return `
    <div class="list-row ${rowCls}" id="weekly-row-${safeId}">
      <span class="badge ${badgeCls}">${escapeHtml(badgeLabel)}</span>
      <span class="row-title">${escapeHtml(item.title)}</span>
      <span class="row-chip">${escapeHtml(item.owner || "")}</span>
      <span class="row-date ${dateCls}">${dateDisplay}</span>
      <div class="row-actions">
        ${canReschedule ? `<button class="btn btn-ghost btn-sm" onclick="toggleRescheduleForm('${safeId}')">Reschedule</button>` : ""}
        ${advisorBtn(`Re: "${item.title}": `)}
      </div>
      ${canReschedule ? `
        <div class="row-note reschedule-form" id="reschedule-form-${safeId}" style="display:none">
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
    html += `<div class="list"><div class="list-header list-header-danger"><span class="list-header-title">⚠ Needs your input</span><span class="list-header-count">${review.needs_input.length}</span></div><div class="list-body">`;
    for (const item of review.needs_input) {
      const badgeCls = item.type === "conversation" ? "badge-conv" : item.type === "decision" ? "badge-dec" : "badge-item";
      html += `
        <div class="list-row row-today" id="weekly-row-${escapeHtml(item.notion_id)}">
          <span class="badge ${badgeCls}">${escapeHtml((ENTITY_LABELS[item.type] || item.type).toUpperCase())}</span>
          <span class="row-title">${escapeHtml(item.title)}</span>
          <span class="row-chip"></span>
          <span class="row-date"></span>
          <div class="row-actions">${advisorBtn(`Re: "${item.title}": `)}</div>
          ${item.reason ? `<div class="row-note">${escapeHtml(item.reason)}</div>` : ""}
        </div>`;
    }
    html += `</div></div>`;
  }

  // Split coming_up into overdue vs upcoming
  const todayStr = new Date().toISOString().split("T")[0];
  const overdueItems = (review.coming_up || []).filter(i => i.date && i.date < todayStr);
  const upcomingItems = (review.coming_up || []).filter(i => !i.date || i.date >= todayStr);

  // Overdue
  if (overdueItems.length) {
    html += `<div class="list"><div class="list-header list-header-danger"><span class="list-header-title">⚠ Overdue</span><span class="list-header-count">${overdueItems.length}</span></div><div class="list-body">`;
    let lastDay = null;
    for (const item of overdueItems) {
      if (item.date !== lastDay) {
        html += `<div class="list-day-header">${escapeHtml(formatWeekDay(item.date || ""))}</div>`;
        lastDay = item.date;
      }
      html += renderWeeklyItem(item, "overdue");
    }
    html += `</div></div>`;
  }

  // Coming up — grouped by day
  if (upcomingItems.length) {
    html += `<div class="list"><div class="list-header"><span class="list-header-title">Coming up — next 14 days</span><span class="list-header-count">${upcomingItems.length}</span></div><div class="list-body">`;
    let lastDay = null;
    for (const item of upcomingItems) {
      if (item.date !== lastDay) {
        html += `<div class="list-day-header">${escapeHtml(formatWeekDay(item.date || ""))}</div>`;
        lastDay = item.date;
      }
      html += renderWeeklyItem(item);
    }
    html += `</div></div>`;
  } else if (!overdueItems.length) {
    html += `<div class="list"><div class="list-header"><span class="list-header-title">Coming up — next 14 days</span></div><div style="padding:16px;color:var(--text-muted);font-size:13px">Nothing due in the next 14 days.</div></div>`;
  }

  panel.innerHTML = html;
  attachAdvisorButtons(panel);
}

// ---------------------------------------------------------------------------
// Roadmap Overview
// ---------------------------------------------------------------------------

async function loadOverview(force = false) {
  const panel = document.getElementById("overview-panel");
  showLoading(panel);
  try {
    const overview = await api(force ? "/api/refresh-overview" : "/api/overview");
    if (overview.status === "no_cache") {
      renderBriefEmpty(panel, "overview");
      return;
    }
    renderOverview(overview);
  } catch (err) {
    panel.innerHTML = `<div class="empty-state">Failed to load overview: ${escapeHtml(err.message)}</div>`;
  }
}

function renderOverview(overview) {
  const panel = document.getElementById("overview-panel");
  if (overview.error) {
    panel.innerHTML = `<div class="empty-state">Error: ${escapeHtml(overview.error)}</div>`;
    return;
  }

  const weeks = overview.weeks || [];
  const buckets = overview.buckets || [];
  const generatedAt = overview._generated_at ? fmt(overview._generated_at) : "just now";
  const todayStr = new Date().toISOString().split("T")[0];

  // Determine which week column index is "current" (today falls within its range)
  const currentWeekIdx = weeks.findIndex(w => todayStr >= w.start && todayStr <= w.end);

  const statusLabel = { on_track: "On Track", at_risk: "At Risk", blocked: "Blocked" };

  // Build ruler
  let rulerCols = `<div class="ruler-bucket-col">Scope bucket</div>`;
  weeks.forEach((w, i) => {
    const cls = i === currentWeekIdx ? " week-current" : "";
    rulerCols += `<div class="ruler-week-col${cls}">${escapeHtml(w.label)}</div>`;
  });

  // Build swimlanes
  let lanesHtml = "";
  for (const bucket of buckets) {
    const status = bucket.status || "on_track";
    const fillCls = `fill-${status.replace("_", "-")}`;
    const dotCls = `dot-${status.replace("_", "-")}`;
    const badgeCls = `status-${status.replace("_", "-")}`;
    const counts = bucket.week_counts || Array(weeks.length).fill(0);

    // Grid lines
    let gridCols = "";
    weeks.forEach((_, i) => {
      const cls = i === currentWeekIdx ? " col-current" : "";
      gridCols += `<div class="lane-grid-col${cls}"></div>`;
    });

    // Bar cells — determine run start/end for rounded corners
    let barCells = "";
    counts.forEach((count, i) => {
      if (!count) {
        barCells += `<div class="bar-cell-empty"></div>`;
        return;
      }
      const prevEmpty = !counts[i - 1];
      const nextEmpty = !counts[i + 1];
      let roundCls = "";
      if (prevEmpty && nextEmpty) roundCls = "bar-fill-only";
      else if (prevEmpty) roundCls = "bar-fill-start";
      else if (nextEmpty) roundCls = "bar-fill-end";
      barCells += `
        <div class="bar-cell">
          <div class="bar-fill ${fillCls} ${roundCls}"></div>
          <span class="bar-dot ${dotCls}">${count}</span>
        </div>`;
    });

    // Bullets — bold the leading date prefix (text before the first colon)
    const bulletsHtml = (bucket.bullets || []).map(b => {
      const colon = b.indexOf(":");
      const text = colon > 0 && colon <= 25
        ? `<strong>${escapeHtml(b.slice(0, colon))}</strong>${escapeHtml(b.slice(colon))}`
        : escapeHtml(b);
      return `<div class="lane-bullet">${text}</div>`;
    }).join("");

    lanesHtml += `
      <div class="swimlane">
        <div class="lane-info">
          <div class="lane-name">${escapeHtml(bucket.name)}</div>
          <div class="lane-status-badge ${badgeCls}">
            <span class="lane-status-dot"></span>
            ${escapeHtml(statusLabel[status] || status)}
          </div>
          <div class="lane-count"><strong>${bucket.item_count || 0}</strong> items</div>
          <div class="lane-desc">${escapeHtml(bucket.description || "")}</div>
        </div>
        <div class="lane-timeline">
          <div class="lane-grid">${gridCols}</div>
          <div class="lane-bar-row">${barCells}</div>
          <div class="lane-bullets">${bulletsHtml}</div>
        </div>
      </div>`;
  }

  // Legend
  const legend = `
    <div class="overview-legend">
      <div class="legend-item">
        <span class="legend-swatch" style="background:rgba(76,175,130,0.3);border:1px solid rgba(76,175,130,0.5)"></span>
        On Track
      </div>
      <div class="legend-item">
        <span class="legend-swatch" style="background:rgba(230,169,58,0.28);border:1px solid rgba(230,169,58,0.5)"></span>
        At Risk
      </div>
      <div class="legend-item">
        <span class="legend-swatch" style="background:rgba(224,92,92,0.25);border:1px solid rgba(224,92,92,0.5)"></span>
        Blocked
      </div>
      <div style="width:1px;height:14px;background:var(--border);flex-shrink:0"></div>
      <div class="legend-item">
        <span style="display:inline-flex;align-items:center;justify-content:center;width:16px;height:16px;border-radius:50%;background:rgba(76,175,130,0.25);color:var(--green);font-size:9px;font-weight:700;flex-shrink:0">3</span>
        &nbsp;Items due that week
      </div>
    </div>`;

  panel.innerHTML = `
    <div class="overview-header">
      <div>
        <div class="overview-title">Roadmap Overview</div>
        <div class="overview-sub">8-week lookahead · ${weeks.length ? escapeHtml(weeks[0].label) + " – " + escapeHtml(weeks[weeks.length - 1].label) : ""}</div>
      </div>
      <div class="overview-meta">
        <span>Generated ${escapeHtml(generatedAt)}</span>
        <button class="btn btn-ghost btn-sm" onclick="loadOverview(true)">Refresh</button>
      </div>
    </div>
    <div class="timeline-container">
      <div class="timeline-ruler">${rulerCols}</div>
      <div class="lanes-wrap">${lanesHtml}</div>
    </div>
    ${legend}
  `;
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

  const thread = document.getElementById("chat-thread");
  const streamDiv = document.createElement("div");
  streamDiv.className = "chat-message assistant typing-indicator";
  streamDiv.id = "brain-streaming";
  streamDiv.innerHTML = `<span class="chat-spinner"></span>`;
  thread.appendChild(streamDiv);
  requestAnimationFrame(() => { thread.scrollTop = thread.scrollHeight; });

  let streamedText = "";
  let isJson = false;

  try {
    const response = await fetch("/api/process", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        content,
        input_type: state.inputType,
        extra_context: "",
        history: state.chatHistory.slice(0, -1),
      }),
    });

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const {done, value} = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, {stream: true});
      const parts = buffer.split("\n\n");
      buffer = parts.pop();
      for (const part of parts) {
        if (!part.startsWith("data: ")) continue;
        let event;
        try { event = JSON.parse(part.slice(6)); } catch { continue; }
        if (event.type === "token") {
          streamedText += event.text;
          // Detect JSON response early — keep spinner, don't stream raw JSON
          if (!isJson && streamedText.length > 5) {
            isJson = streamedText.trimStart().startsWith("[") || streamedText.includes("[{");
          }
          if (!isJson) {
            streamDiv.classList.remove("typing-indicator");
            streamDiv.innerHTML = typeof marked !== "undefined"
              ? marked.parse(streamedText, {breaks: true})
              : escapeHtml(streamedText);
            thread.scrollTop = thread.scrollHeight;
          }
        } else if (event.type === "done") {
          streamDiv.remove();
          const result = event.result;
          if (result.type === "items") {
            if (!result.items || result.items.length === 0) {
              appendMessage("assistant", "Nothing actionable found in that content.");
              state.chatHistory.push({ role: "assistant", content: "Nothing actionable found." });
            } else {
              renderStagingPanel(result.items);
            }
          } else {
            appendMessage("assistant", result.message);
            state.chatHistory.push({ role: "assistant", content: result.message });
          }
        } else if (event.type === "error") {
          streamDiv.remove();
          appendMessage("assistant", `Error: ${event.error}`);
        }
      }
    }
  } catch (err) {
    const el = document.getElementById("brain-streaming");
    if (el) el.remove();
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

function renderDecisionRow(d) {
  const id = escapeHtml(d.notion_id);
  const dateStr = d.date_made ? fmtDate(d.date_made) : "";
  const recipients = escapeHtml((d.communicate_to || []).join(", "));
  return `
    <div class="list-row" id="decision-row-${id}">
      <span class="badge badge-dec">DEC</span>
      <span class="row-title">${escapeHtml(d.title)}</span>
      <span class="row-chip">${recipients}</span>
      <span class="row-date row-date-normal">${dateStr}</span>
      <div class="row-actions">
        <button class="btn btn-ghost btn-sm" onclick="toggleDecisionContext('${id}', this)">Context ▾</button>
        <button class="btn btn-ghost btn-sm" onclick="markDecisionCommunicated('${id}')">Mark communicated</button>
        <button class="btn btn-ghost btn-sm" onclick="archiveDecision('${id}')">Not needed</button>
      </div>
      <div class="row-note" id="decision-context-${id}" style="display:none"></div>
    </div>
  `;
}

// Keep old renderDecisionCard as alias for any external usage
function renderDecisionCard(d) { return renderDecisionRow(d); }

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

async function markItemDone(id) {
  try {
    await api(`/api/item/${id}`, { method: "PATCH", body: JSON.stringify({ status: "Done" }) });
    const row = document.getElementById(`item-row-${id}`);
    if (row) row.remove();
  } catch (err) {
    alert(`Failed to update: ${err.message}`);
  }
}

async function markDecisionCommunicated(id) {
  try {
    await api(`/api/decision/${id}`, { method: "PATCH", body: JSON.stringify({ action: "communicated" }) });
    const row = document.getElementById(`decision-row-${id}`);
    if (row) row.remove();
  } catch (err) {
    alert(`Failed to update: ${err.message}`);
  }
}

function toggleRescheduleForm(id) {
  const form = document.getElementById(`reschedule-form-${id}`);
  if (form) form.style.display = form.style.display === "none" ? "flex" : "none";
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
    const row = document.getElementById(`decision-row-${id}`);
    if (row) row.remove();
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
    const row = document.getElementById(`conv-row-${id}`);
    if (row) row.remove();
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
// Advisor helpers (used by brief renderers)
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
// Advisor — multi-session state
// ---------------------------------------------------------------------------

const advisorState = {
  sessions: [],      // [{id, title, messages: [{role, content, pendingAction}], counts}]
  activeId: null,    // currently displayed session id
};

const ADVISOR_MAX_SESSIONS = 5;

// ── View management ──

function showAdvisorView(view) {
  // view: "session" | "history-list" | "history-detail"
  document.getElementById("advisor-session-view").style.display  = view === "session"        ? "" : "none";
  document.getElementById("advisor-history-list").style.display  = view === "history-list"   ? "" : "none";
  document.getElementById("advisor-history-view").style.display  = view === "history-detail" ? "" : "none";
  document.getElementById("advisor-history-btn").classList.toggle("active", view !== "session");
}

// ── Tab rendering ──

function renderAdvisorTabs() {
  const strip = document.getElementById("advisor-tabs-strip");
  strip.innerHTML = "";

  for (const session of advisorState.sessions) {
    const tab = document.createElement("div");
    tab.className = "advisor-tab" + (session.id === advisorState.activeId ? " active" : "");

    const nameSpan = document.createElement("span");
    nameSpan.className = "tab-name";
    nameSpan.textContent = session.title;

    const closeBtn = document.createElement("button");
    closeBtn.className = "tab-close";
    closeBtn.textContent = "✕";
    closeBtn.title = "Close";
    closeBtn.addEventListener("click", e => {
      e.stopPropagation();
      closeAdvisorSession(session.id);
    });

    tab.appendChild(nameSpan);
    tab.appendChild(closeBtn);
    tab.addEventListener("click", () => switchToAdvisorSession(session.id));
    strip.appendChild(tab);
  }

  const newBtn = document.getElementById("advisor-new-session-btn");
  const atMax = advisorState.sessions.length >= ADVISOR_MAX_SESSIONS;
  newBtn.disabled = atMax;
  newBtn.title = atMax ? `${ADVISOR_MAX_SESSIONS} sessions open (max)` : "New session";
}

// ── Session CRUD ──

async function createAdvisorSession() {
  if (advisorState.sessions.length >= ADVISOR_MAX_SESSIONS) return;
  try {
    const result = await api("/api/advisor/session", { method: "POST" });
    const session = { id: result.session_id, title: "New session", messages: [], counts: null };
    advisorState.sessions.push(session);
    switchToAdvisorSession(session.id);
  } catch (err) {
    console.error("Failed to create advisor session:", err);
  }
}

function switchToAdvisorSession(id) {
  advisorState.activeId = id;
  showAdvisorView("session");
  renderAdvisorTabs();
  renderAdvisorThread();
  updateAdvisorBadge();
}

function closeAdvisorSession(id) {
  const idx = advisorState.sessions.findIndex(s => s.id === id);
  if (idx === -1) return;
  advisorState.sessions.splice(idx, 1);

  if (advisorState.activeId === id) {
    const next = advisorState.sessions[Math.max(0, idx - 1)];
    if (next) {
      switchToAdvisorSession(next.id);
    } else {
      advisorState.activeId = null;
      document.getElementById("advisor-threads-container").innerHTML = "";
      updateAdvisorBadge();
      renderAdvisorTabs();
    }
  } else {
    renderAdvisorTabs();
  }
}

function getActiveSession() {
  return advisorState.sessions.find(s => s.id === advisorState.activeId) || null;
}

// ── Thread rendering ──

function renderAdvisorThread() {
  const container = document.getElementById("advisor-threads-container");
  container.innerHTML = "";
  const session = getActiveSession();
  if (!session) return;
  for (const msg of session.messages) {
    container.appendChild(buildMessageEl(msg.role, msg.content, msg.pendingAction));
  }
  requestAnimationFrame(() => { container.scrollTop = container.scrollHeight; });
}

function buildMessageEl(role, content, pendingAction = null) {
  const div = document.createElement("div");
  div.className = `chat-message ${role}`;
  if (role === "assistant" && typeof marked !== "undefined") {
    div.innerHTML = marked.parse(content, { breaks: true });
  } else {
    div.textContent = content;
  }
  if (pendingAction) attachActionCallout(div, pendingAction);
  return div;
}

function attachActionCallout(msgEl, pendingAction) {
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
  msgEl.appendChild(callout);
}

function appendAdvisorMessage(role, content, pendingAction = null) {
  const session = getActiveSession();
  if (session) session.messages.push({ role, content, pendingAction: pendingAction || null });

  const container = document.getElementById("advisor-threads-container");
  const el = buildMessageEl(role, content, pendingAction);
  container.appendChild(el);
  requestAnimationFrame(() => { container.scrollTop = container.scrollHeight; });
}

// ── Badge ──

function updateAdvisorBadge() {
  const badge = document.getElementById("advisor-context-badge");
  const session = getActiveSession();
  if (!session) { badge.textContent = "—"; return; }
  if (!session.counts) { badge.textContent = "New session — context loads on first message"; return; }
  const c = session.counts;
  badge.textContent = `${c.items} items · ${c.conversations} convs · ${c.decisions} decisions`;
}

// ── Send message ──

async function sendAdvisorMessage(messageOverride = null) {
  const session = getActiveSession();
  if (!session) return;

  const input = document.getElementById("advisor-input");
  const content = messageOverride !== null ? messageOverride : input.value.trim();
  if (!content) return;

  if (messageOverride === null) {
    input.value = "";
    input.style.height = "auto";
  }
  appendAdvisorMessage("user", content);

  // Auto-title on first real message
  if (session.title === "New session") {
    session.title = content.slice(0, 35) + (content.length > 35 ? "…" : "");
    renderAdvisorTabs();
  }

  const container = document.getElementById("advisor-threads-container");
  const streamDiv = document.createElement("div");
  streamDiv.className = "chat-message assistant";
  streamDiv.innerHTML = `<span class="chat-spinner"></span>`;
  container.appendChild(streamDiv);
  requestAnimationFrame(() => { container.scrollTop = container.scrollHeight; });

  try {
    const response = await fetch("/api/advisor/message", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({ session_id: session.id, message: content }),
    });

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const {done, value} = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, {stream: true});
      const parts = buffer.split("\n\n");
      buffer = parts.pop();
      for (const part of parts) {
        if (!part.startsWith("data: ")) continue;
        let event;
        try { event = JSON.parse(part.slice(6)); } catch { continue; }

        if (event.type === "loading") {
          document.getElementById("advisor-context-badge").textContent = event.message;
        } else if (event.type === "context_loaded") {
          session.counts = event.counts;
          updateAdvisorBadge();
        } else if (event.type === "token") {
          streamDiv.innerHTML = typeof marked !== "undefined"
            ? marked.parse(event.display, {breaks: true})
            : escapeHtml(event.display);
          container.scrollTop = container.scrollHeight;
        } else if (event.type === "done") {
          streamDiv.remove();
          appendAdvisorMessage("assistant", event.message, event.pending_action);
          if (!event.pending_action) loadStats();
        } else if (event.type === "error") {
          streamDiv.remove();
          appendAdvisorMessage("assistant", `Error: ${event.error}`);
        }
      }
    }
  } catch (err) {
    streamDiv.remove();
    appendAdvisorMessage("assistant", `Error: ${err.message}`);
  }
}

// ── History ──

async function openHistoryList() {
  showAdvisorView("history-list");
  const container = document.getElementById("advisor-history-list-items");
  container.innerHTML = `<div class="text-muted" style="padding:12px 14px;font-size:12px">Loading…</div>`;
  try {
    const sessions = await api("/api/advisor/sessions");
    container.innerHTML = "";
    if (!sessions.length) {
      container.innerHTML = `<div class="text-muted" style="padding:12px 14px;font-size:12px">No past sessions yet.</div>`;
      return;
    }

    // Group by today vs older
    const todayPrefix = new Date().toISOString().slice(0, 10);
    const todaySessions = sessions.filter(s => s.created_at.startsWith(todayPrefix));
    const olderSessions = sessions.filter(s => !s.created_at.startsWith(todayPrefix));

    function addGroup(label, items) {
      if (!items.length) return;
      const divider = document.createElement("div");
      divider.className = "advisor-history-date-divider";
      divider.textContent = label;
      container.appendChild(divider);
      for (const s of items) {
        const item = document.createElement("div");
        item.className = "advisor-history-item";
        const date = new Date(s.created_at).toLocaleDateString("en-US", { month: "short", day: "numeric" });
        item.innerHTML = `
          <div class="advisor-history-item-title">${escapeHtml(s.title)}</div>
          <div class="advisor-history-item-meta">${date} · ${s.message_count} messages</div>
        `;
        item.addEventListener("click", () => openHistoryDetail(s.id));
        container.appendChild(item);
      }
    }

    addGroup("Today", todaySessions);
    addGroup("Earlier", olderSessions);
  } catch (err) {
    container.innerHTML = `<div class="text-muted" style="padding:12px 14px;font-size:12px">Failed to load history.</div>`;
  }
}

async function openHistoryDetail(sessionId) {
  showAdvisorView("history-detail");
  document.getElementById("advisor-history-view-title").textContent = "Loading…";
  document.getElementById("advisor-history-view-meta").textContent = "";
  document.getElementById("advisor-history-thread").innerHTML = "";
  try {
    const data = await api(`/api/advisor/sessions/${sessionId}`);
    document.getElementById("advisor-history-view-title").textContent = data.title;
    const date = new Date(data.created_at).toLocaleDateString("en-US", { month: "short", day: "numeric" });
    document.getElementById("advisor-history-view-meta").textContent =
      `${date} · ${data.history.length} msgs`;

    const thread = document.getElementById("advisor-history-thread");
    for (const msg of data.history) {
      thread.appendChild(buildMessageEl(msg.role, msg.content));
    }
    requestAnimationFrame(() => { thread.scrollTop = thread.scrollHeight; });
  } catch (err) {
    document.getElementById("advisor-history-view-title").textContent = "Failed to load";
  }
}

// ── Input setup ──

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

  // Advisor — send, new session, expand, history
  document.getElementById("advisor-send-btn").addEventListener("click", () => sendAdvisorMessage());
  document.getElementById("advisor-new-session-btn").addEventListener("click", createAdvisorSession);
  document.getElementById("advisor-history-btn").addEventListener("click", openHistoryList);
  document.getElementById("advisor-history-list-back").addEventListener("click", () => showAdvisorView("session"));
  document.getElementById("advisor-history-view-back").addEventListener("click", () => showAdvisorView("history-list"));
  document.getElementById("advisor-expand-btn").addEventListener("click", () => {
    const sidebar = document.getElementById("advisor-sidebar");
    const btn = document.getElementById("advisor-expand-btn");
    const expanded = sidebar.classList.toggle("expanded");
    btn.classList.toggle("active", expanded);
    btn.title = expanded ? "Collapse" : "Expand";
  });
  initAdvisorInput();

  // Create initial session on load
  createAdvisorSession();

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
