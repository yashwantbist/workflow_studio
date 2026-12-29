"use strict";
const $ = (s) => document.querySelector(s),
  dlg = $("#dlg"),
  content = $("#content");
const icon = (n) =>
  `<svg class="ic" aria-hidden="true"><use href="/icons.svg#${n}"/></svg>`;
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
const btn = (act, label, symbol = "", cls = "", id = "") =>
  `<button class="${cls}" data-act="${act}" data-id="${esc(id)}">${symbol ? icon(symbol) : ""}${esc(label)}</button>`;
const flag = (label, cls = "", symbol = "") =>
  `<span class="flag ${cls}">${symbol ? icon(symbol) : ""}${esc(label)}</span>`;
const mark = (s) => `<div class="mark">${icon(s)}</div>`;
const fmt = (t) =>
  new Date(t).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
const duration = (t) =>
  [Math.floor(t / 60), Math.floor(t % 60)]
    .map((n) => String(n).padStart(2, "0"))
    .join(":");
const download = (item) =>
  `<a class="btn" href="/media/${item.video}" download="${esc(item.name.replace(/[^a-zA-Z0-9 _-]/g, "_"))}.${item.video.split(".").pop()}">${icon("download")}Download video</a>`;
const title = (name, desc, action = "") =>
  `<div class="title"><div><h1>${esc(name)}</h1><p>${esc(desc)}</p></div>${action}</div>`;
const actions = (html) =>
  `<div class="actions">${btn("close", "Cancel")}${html}</div>`;
const pages = {
  "Task agent": "sparkles",
  Workflows: "workflow",
  "Video library": "clapperboard",
  Schedules: "calendar-clock",
  "Run history": "history",
  "MCP connection": "plug",
};
const newBtn = btn("new", "New recording", "circle-dot", "primary");
let state = { flows: [], runs: [] },
  page = location.hash === "#connections" ? "MCP connection" : "Workflows",
  selected,
  watching = false,
  currentClip,
  busy = false,
  timeout;
const flow = (id) => state.flows.find((f) => f.id === (id || selected));
const item = (id) => flow(id) || state.runs.find((r) => r.id === id);
const working = (r) => ["Running", "Queued"].includes(r.status);
const stepName = (s) =>
  ({
    scroll: "Scroll to " + s.y + " px",
    fill: "Fill " + s.label,
    click: "Click " + s.label.replace(/ ⌄$/, ""),
    select: "Choose " + s.choice,
    enter: "Press Enter",
    scene: s.label,
    desktop:
      {
        left: "Click",
        right: "Right click",
        double: "Double click",
        wheel: "Scroll",
        drag: "Drag",
      }[s.action] +
      " · " +
      s.label +
      (s.value ? " + type" : s.needs_text ? " + text" : "") +
      (s.keys?.length ? " + " + s.keys.join(" ") : ""),
  })[s.kind];
const stepIcon = (s) =>
  ({
    click: "mouse-pointer-2",
    scroll: "scroll-text",
    enter: "keyboard",
    select: "list-checks",
    fill: "text-cursor-input",
    scene: "film",
    desktop: s.value ? "keyboard" : "mouse-pointer-click",
  })[s.kind];
function notice(msg) {
  if (dlg.open) {
    $("#error").textContent = msg;
    return;
  }
  clearTimeout(timeout);
  $("#toast").textContent = msg;
  timeout = setTimeout(() => ($("#toast").textContent = ""), 4500);
}
async function api(path, body, method = "POST", headers = {}) {
  const r = await fetch("/api/" + path, {
    method,
    headers: {
      "X-Studio": "local",
      "Content-Type": "application/json",
      ...headers,
    },
    body: body instanceof Blob ? body : JSON.stringify(body),
  });
  const data = await r.json();
  if (!r.ok)
    throw Error(
      typeof data.detail === "string"
        ? data.detail
        : "Check the form fields and try again.",
    );
  return data;
}
function modal(name, html, wide = false) {
  dlg.className = wide ? "wide" : "";
  dlg.innerHTML = `<div class="between"><h2>${esc(name)}</h2><button aria-label="Close" class="plain compact" data-act="close">${icon("x")}</button></div>${html}<div id="error" role="alert" class="error"></div>`;
  if (!dlg.open) dlg.showModal();
}
dlg.addEventListener("close", () => {
  if (!dlg.open) {
    dlg.replaceChildren();
    marks = [];
  }
});
function jump(p) {
  page = p;
  $("aside").classList.remove("show");
  render();
  window.scrollTo(0, 0);
}
function videoCard(f) {
  return `<div class="screen"><video preload="metadata" playsinline src="/media/${f.video}#t=0.6"></video>
    <button class="cover" data-act="play" aria-label="Play ${esc(f.name)}"><b>${icon("play")}</b><span>${f.kind === "clip" ? "Screen recording" : f.kind ? "Demonstration" : "Run video"}</span><em></em></button></div>`;
}
function scheduleText(f) {
  const s = f.schedule;
  if (!s)
    return f.auto ? "Available to MCP and schedules" : "Unattended runs off";
  return (
    (s.frequency === "hourly"
      ? "Hourly at :" + s.time.slice(3)
      : s.frequency === "daily"
        ? "Daily at " + s.time
        : "Weekdays at " + s.time) +
    " · " +
    s.zone
  );
}
function row(symbol, label, info, buttons) {
  return `<div class="entry">${mark(symbol)}<div class="info"><h3>${esc(label)}</h3><p>${esc(info)}</p></div>${buttons}</div>`;
}
function empty(msg, button = "") {
  return `<div class="empty panel"><p>${esc(msg)}</p>${button}</div>`;
}
function progress() {
  const c = state.capture;
  const active = state.runs.filter(
    (r) =>
      working(r) &&
      (!r.agent || (page !== "Task agent" && r.status === "Running")),
  );
  return (
    (c
      ? `<div class="panel progress between"><div><h3><i class="live rec"></i>${esc(c.status)} · ${esc(c.name)}</h3><p>${c.count} actions captured ${c.kind === "desktop" ? "· Press F9 to finish" : ""}</p></div><div class="row">${btn("discard", "Discard", "", "plain")}${btn("stop", "Finish", "square", "danger")}</div></div>`
      : "") +
    (currentClip
      ? `<div class="panel progress between"><h3><i class="live rec"></i>Recording screen · ${esc(currentClip.name)}</h3>${btn("finishClip", "Stop and save", "square", "danger")}</div>`
      : "") +
    active
      .map(
        (r) =>
          `<div class="panel progress between"><div><h3>${esc(r.name)} · ${r.status} · ${r.step} / ${r.total}</h3>${r.trace?.length ? "<p>" + esc(r.trace.at(-1).message) + "</p>" : ""}</div>${btn("cancelRun", "Stop", "circle-stop", "danger", r.flow)}</div>`,
      )
      .join("")
  );
}
function workflows() {
  const flows = state.flows.filter((f) =>
    ["browser", "desktop"].includes(f.kind),
  );
  if (!flows.find((f) => f.id === selected)) selected = flows[0]?.id;
  let html = title(
    "Workflows",
    "Record a task, review what Studio learned, then run it again.",
    newBtn,
  );
  html += taskLauncher();
  if (!flows.length)
    return (
      html +
      empty(
        "Teach a task in your desktop apps or browser.",
        btn("teach", "Teach a workflow", "plus", "primary"),
      )
    );
  const f = flow(),
    running = state.runs.find((r) => r.flow === f.id && working(r)),
    recent = state.runs.find((r) => r.flow === f.id && !working(r));
  if (flows.length > 1)
    html +=
      '<div class="tabs">' +
      flows
        .map((w) => btn("choose", w.name, "", w === f ? "tinted" : "", w.id))
        .join("") +
      "</div>";
  html += `<div class="panel">
   <div class="between paneltop"><div class="row">${mark("monitor-play")}<div><div class="row"><h2>${esc(f.name)}</h2>${f.id === "sample" ? flag("Sample", "purple") : ""}${f.approved ? flag("Ready", "green", "check") : flag("Needs review", "gold")}</div>
   <div class="meta"><span class="metasite">${icon(f.kind === "desktop" ? "monitor" : "globe")}${f.kind === "desktop" ? "Visual desktop" : f.url.includes("practice.studio.invalid") ? "Practice dashboard" : esc(new URL(f.url).hostname)}</span><span>· ${f.steps.length} steps</span><span>· ${fmt(f.created)}</span></div></div></div>
   <button aria-label="Workflow options" class="compact plain" data-act="options">${icon("ellipsis")}</button></div>
   ${importSummary(f)}
   ${f.kind === "desktop" && f.approved ? agentPanel(f, running || recent) : ""}<div class="viewer">${videoCard(f)}<div class="steps"><div class="between stephead"><h3 class="row">${icon("sparkles")}Learned steps</h3>${f.steps.length ? btn("review", "Edit", "pencil", "plain") : ""}</div>
   <div class="list">${f.steps.map((s, i) => `<button class="line" title="${esc(stepName(s))}" data-act="seek" data-id="${i}"><span class="stepicon">${icon(stepIcon(s))}</span><span>${esc(stepName(s))}</span><time>${duration(s.ms / 1000)}</time></button>`).join("") || "<p>No supported actions captured. Your video is saved.</p>"}</div></div></div>
   <div class="bar">${running ? btn("cancelRun", "Stop run", "square", "danger", f.id) : f.approved ? btn("run", "Run workflow", "play", "primary") : f.steps.length ? btn("review", "Review steps", "list-checks", "primary") : btn("teach", "Try again", "refresh-cw", "primary")}
   ${f.approved ? btn("schedule", f.schedule ? "Edit schedule" : "Schedule", "calendar-clock", "", f.id) : ""}${download(f)}</div></div>
   <h2 class="sub">Automation</h2><div class="panel">
   ${row("calendar-clock", f.schedule ? scheduleText(f) : "Scheduled runs", f.schedule ? "Next run · " + fmt(f.schedule.next) : "Choose when this workflow runs automatically.", btn("schedule", f.schedule ? "Manage" : "Set schedule", "", "compact", f.id))}
   ${row("plug", "MCP access", f.auto ? "Enabled for connected assistants" : "Control access from your AI assistant.", btn("access", f.auto ? "Disable" : "Enable", "", "compact", f.id))}</div>`;
  if (recent)
    html +=
      '<h2 class="sub">Latest run</h2><div class="panel">' +
      runRow(recent) +
      "</div>";
  return html;
}
function corrections(f) {
  return f.steps.flatMap((s, i) =>
    (s.variants || []).map((v) => ({ s, i, v })),
  );
}
function agentPanel(f, r) {
  const n = corrections(f).length;
  return `<div class="agentcard"><div class="row">${mark("scan-eye")}<div><h3>Adaptive agent</h3><p>${esc(r?.trace?.at(-1)?.message || "Checks live controls and pauses for uncertain changes.")}</p></div></div><div class="row">${r?.trace?.length ? btn("trace", "Activity", "history", "compact", r.id) : ""}${btn("memory", "Memory · " + n, "sparkles", "compact", f.id)}</div></div>`;
}
function showMemory(f) {
  const stored = corrections(f);
  modal(
    "Agent memory",
    `<p>${esc(f.name)} · Saved corrections apply only to their original step and app. Studio keeps up to three alternatives per step.</p>
  ${stored.map(({ s, i, v }) => `<div class="learned"><div class="between"><strong>${i + 1}. ${esc(stepName(s))}</strong>${btn("forget", "Forget", "trash-2", "danger compact", v.asset)}</div><div class="row"><div><p>Recorded</p><img src="/api/target/${s.asset}" alt="Original"></div><div><p>Learned · ${fmt(v.learned)}</p><img src="/api/target/${v.asset}" alt="Saved correction"></div></div></div>`).join("") || '<div class="notice">No saved corrections yet. Choose Learn and resume when the agent pauses on a changed control.</div>'}`,
  );
}
function showTrace(r) {
  modal(
    "Agent activity",
    `<p>${esc(r.name)} · ${esc(r.status)} · ${r.source}</p>
  <div class="decisions">${r.trace.map((t) => `<div><time>${new Date(t.at).toLocaleTimeString()}</time><strong>Step ${t.step}</strong><span>${esc(t.message)}</span></div>`).join("")}</div>
  ${r.error ? '<p class="notice warn">' + esc(r.error) + "</p>" : ""}${r.learned ? '<div class="notice">Saved ' + r.learned + " correction" + (r.learned === 1 ? "" : "s") + " for future runs.</div>" : ""}`,
  );
}
function runRow(r) {
  return row(
    "history",
    r.name,
    (r.agent ? "Task agent · " + r.position + "/" + r.count : r.source) +
      " · " +
      fmt(r.created) +
      " · " +
      r.step +
      "/" +
      r.total +
      " steps" +
      (r.error ? " · " + r.error : ""),
    flag(r.status, r.status === "Completed" ? "green" : "gold") +
      (r.trace?.length
        ? btn("trace", "Activity", "history", "compact", r.id)
        : "") +
      (r.video ? btn("watch", "Watch", "play", "compact", r.id) : "") +
      (!working(r)
        ? btn("deleteRun", "Delete", "trash-2", "plain compact danger", r.id)
        : ""),
  );
}
let pendingClip = null,
  matchWindows = [];
function analysisPanel(clip) {
  const a = clip.analysis;
  if (!a)
    return btn(
      "analyze",
      "Analyze recording",
      "sparkles",
      "tinted compact",
      clip.id,
    );
  if (a.status === "ready" && flow(a.draft))
    return btn("open", "View workflow", "workflow", "tinted compact", a.draft);
  if (["working", "queued"].includes(a.status))
    return `<div class="analyzing"><div class="between"><strong>${icon("sparkles")} ${esc(a.stage)}</strong><span>${a.percent}%</span></div><progress value="${a.percent}" max="100"></progress>${btn("cancelAnalysis", "Cancel analysis", "", "compact plain", clip.id)}</div>`;
  return `<p class="hint">${esc(a.stage)}</p>${btn("analyze", "Try again", "refresh-cw", "tinted compact", clip.id)}`;
}
function importSummary(f) {
  if (!f.insights) return "";
  const fields = f.steps.filter((s) => s.needs_text).length;
  const keys = f.steps.reduce((n, s) => n + (s.keys?.length || 0), 0);
  return `<div class="analysis-summary"><div class="row">${icon("sparkles")}<strong>${f.approved ? "Learned from video" : "AI draft"}</strong><span>${f.steps.length} pointer action${f.steps.length === 1 ? "" : "s"} · ${fields} text ${fields === 1 ? "entry" : "entries"} · ${keys} named key${keys === 1 ? "" : "s"}</span></div><p>${f.approved ? "Reviewed for desktop replay." : "Check inferred actions and text before replay. No desktop input has been sent."} ${f.insights.audio ? "Audio timing included." : "No audio cues available."}</p></div>`;
}
function drawOptions(sel, chosen) {
  sel.replaceChildren(new Option("Choose an open app…", ""));
  for (const [i, w] of matchWindows.entries()) {
    const op = new Option(w.app + " · " + w.title, String(i));
    op.selected = w.app === chosen?.app && w.title === chosen?.title;
    sel.add(op);
  }
}
async function refreshApps(f, matched = {}) {
  const selects = [...document.querySelectorAll("select[data-window]")];
  const chosen = selects.map((sel) =>
    sel.value !== "" ? matchWindows[Number(sel.value)] : null,
  );
  let windows = [];
  try {
    windows = await api("windows");
  } catch (e) {
    if ($("#matchnote")) $("#matchnote").textContent = e.message;
    return;
  }
  if (!dlg.open || !$("#matchnote")) return;
  matchWindows = windows;
  for (const [j, sel] of selects.entries()) {
    const i = sel.dataset.window;
    drawOptions(sel, matched[i] || chosen[j] || f.steps[i].scope);
  }
  const count = selects.filter((s) => s.value !== "").length;
  $("#matchnote").textContent = windows.length
    ? `${count} of ${selects.length} actions paired. Check the app for each step.`
    : "Open the apps from the recording and refresh this list.";
}
function scopeControls(s, i) {
  if (!s.detected) return "";
  return `<div class="signals">${flag(s.confidence, s.confidence === "Strong" ? "green" : "purple")}${esc(s.evidence.join(" · "))}</div>
  <div class="pair"><label>App window<select data-window="${i}" id="scope${i}"><option value="">Choose an open app…</option></select></label>
  <label>Mouse action<select id="action${i}">${[
    ["left", "Click"],
    ["double", "Double click"],
    ["right", "Right click"],
  ]
    .map(
      ([v, t]) =>
        `<option value="${v}" ${s.action === v ? "selected" : ""}>${t}</option>`,
    )
    .join("")}</select></label></div>`;
}
function connectApps(f) {
  if (!f.insights) return "";
  return `<div class="notice autoapps"><strong>Connect the recorded controls to your apps</strong>
 <p>Open the apps side by side. Match open apps compares one local screenshot after a four-second countdown. Move Studio aside so the controls are visible. The screenshot stays in memory.</p>
 <div class="row">${btn("match", "Match open apps", "scan-eye", "primary", f.id)}${btn("apps", "Refresh list", "refresh-cw", "", f.id)}</div><p id="matchnote" role="status">Reading available window titles…</p></div>`;
}

function videos() {
  const list = [...state.flows, ...state.runs]
    .filter((v) => v.video)
    .sort((a, b) => b.created.localeCompare(a.created));
  return (
    title(
      "Video library",
      "Watch or download demonstrations, screen recordings and run videos.",
      newBtn,
    ) +
    (list.length
      ? '<div class="clipgrid">' +
        list
          .map(
            (
              f,
            ) => `<div class="panel">${videoCard(f)}<div class="inside"><h3>${esc(f.name)}</h3><p>${f.kind === "clip" ? "Screen" : f.kind ? "Training" : esc(f.source) + " run"} · ${fmt(f.created)}</p><div class="between">${btn("watch", "Open", "maximize-2", "compact", f.id)}
   ${f.kind === "clip" ? btn("delete", "Delete", "trash-2", "compact plain danger", f.id) : ""}</div>${f.kind === "clip" ? analysisPanel(f) : ""}</div></div>`,
          )
          .join("") +
        "</div>"
      : empty("Your recordings will appear here."))
  );
}
function schedules() {
  return (
    title(
      "Schedules",
      "Keep Studio running. Desktop tasks require an unlocked display and visible target windows.",
      btn("page", "Connect assistant", "plug", "", "MCP connection"),
    ) +
    `<div class="panel">${
      state.flows
        .filter((f) => ["browser", "desktop"].includes(f.kind))
        .map((f) =>
          row(
            "calendar-clock",
            f.name,
            scheduleText(f) +
              (f.schedule ? " · Next run " + fmt(f.schedule.next) : ""),
            btn(
              "schedule",
              f.schedule ? "Manage" : "Set schedule",
              "calendar-days",
              "compact",
              f.id,
            ),
          ),
        )
        .join("") || empty("Teach a workflow first.", newBtn)
    }</div>`
  );
}
function mcp() {
  const flows = state.flows.filter((f) => ["browser", "desktop"].includes(f.kind));
  const enabled = flows.filter((f) => f.auto && f.approved && f.tested);
  const clients = state.connections || [];
  const link = "vscode:mcp/install?" + encodeURIComponent(JSON.stringify({
    name: "workflow-studio-schedules", type: "http", url: state.schedule_url,
  }));
  const sample = clients.flatMap((c) => c.workflows).map((id) => flow(id)).find(Boolean);
  const prompt = sample
    ? "Schedule " + sample.name + " every weekday at 8 AM in " +
      (Intl.DateTimeFormat().resolvedOptions().timeZone || "America/Toronto") + "."
    : "List the workflows I can schedule.";
  return (
    title("MCP connection", "Manage recurring tasks from an assistant on this computer.",
      btn("page", "View schedules", "calendar-clock", "", "Schedules")) +
    `<div class="panel inside connect-card">
      <div class="between"><h2>Connect an assistant</h2>
        ${flag(clients.length ? clients.length + " connected" : "Local access", clients.length ? "green" : "", "shield-check")}</div>
      ${enabled.length ? `<p>Install the connection, start the server in your assistant, then choose which schedules to share in your browser.</p>
        <div class="row">
          <a class="btn primary" href="${esc(link)}">${icon("plug")}Continue with VS Code</a>
          ${btn("otherClient", "Use another app", "link-2")}
        </div>
        <p class="steps">You can change schedules by asking your assistant. Keep Studio running and your computer awake.</p>
        <div class="notice">Try asking “${esc(prompt)}”</div>` :
        `<p>First, enable unattended runs for a workflow you’ve tested. You’ll choose what to share when you connect.</p>
        <div class="row">${flows.length ? btn("pickWorkflow", "Choose a workflow", "workflow", "primary") : newBtn}</div>`}
    </div>
    ${clients.length ? `<h2 class="sub">Connected apps</h2><div class="panel">${clients.map((c) =>
      row("plug", c.name,
        (c.workflows.map((key) => flow(key)?.name).join(", ") || "No shared workflows") +
        " · Expires " + fmt(c.expires * 1000),
        btn("disconnect", "Disconnect", "", "compact", c.id))).join("")}</div>` : ""}
    <h2 class="sub">Unattended workflows</h2>
    <div class="panel">${flows.map((f) =>
      row("workflow", f.name, f.auto ? scheduleText(f) : f.tested ? "Ready to enable" : "Manual test required",
        btn("access", f.auto ? "Disable" : "Enable", "", "compact", f.id))
    ).join("") || empty("Teach a workflow first.", newBtn)}</div>
    <details class="panel inside legacy"><summary>Advanced · Local stdio connector</summary>
      <p>This separate connector can also run all enabled workflows immediately and retrieve video links. Disconnecting an app above does not disable stdio.</p>
      <p>${state.last_mcp ? "Last request " + fmt(state.last_mcp) : "Awaiting first request"}</p>
      <pre>${esc(JSON.stringify(state.config, null, 2))}</pre>${btn("copy", "Copy configuration", "copy")}
    </details>`
  );
}
function render() {
  $("#section").textContent = page;
  $("#nav").innerHTML =
    "<small>WORKSPACE</small>" +
    Object.entries(pages)
      .map(
        ([p, i], n) =>
          (p === "MCP connection" ? "<small>INTEGRATIONS</small>" : "") +
          btn("page", p, i, page === p ? "active" : "", p),
      )
      .join("");
  content.innerHTML =
    progress() +
    {
      "Task agent": taskPage,
      Workflows: workflows,
      Schedules: schedules,
      "Video library": videos,
      "Run history": () =>
        title("Run history", "Review each run and its output video.") +
        (state.runs.length
          ? '<div class="panel">' + state.runs.map(runRow).join("") + "</div>"
          : empty("Completed workflow runs will appear here.")),
      "MCP connection": mcp,
    }[page]();
  document.querySelectorAll(".screen video").forEach((v) => {
    v.onloadedmetadata = () => {
      const stamp = v.parentElement.querySelector("em");
      if (stamp && Number.isFinite(v.duration))
        stamp.textContent = duration(v.duration);
    };
    v.ontimeupdate = () => {
      if (v.closest(".viewer") && flow()) {
        const idx = flow().steps.findLastIndex(
          (s) => s.ms <= v.currentTime * 1000,
        );
        document
          .querySelectorAll(".line")
          .forEach((el, i) => el.classList.toggle("on", idx === i));
      }
    };
  });
}
async function refresh(force = false) {
  if (busy && !force) return;
  busy = true;
  try {
    const next = await api("state", undefined, "GET");
    $("#health").textContent = "Local engine online";
    $(".machine i").style.background = "";
    const changed = JSON.stringify(next) !== JSON.stringify(state);
    const finished = watching && !next.capture;
    const ended = state.runs.some(
      (r) => working(r) && next.runs.some((n) => n.id === r.id && !working(n)),
    );
    if (
      !force &&
      !finished &&
      [...document.querySelectorAll("video")].some((v) => !v.paused)
    )
      return;
    state = next;
    if (pendingClip) {
      const info = flow(pendingClip)?.analysis;
      if (info?.status === "ready" && !dlg.open) {
        if (page === "Video library") {
          selected = info.draft;
          page = "Workflows";
          window.scrollTo(0, 0);
        }
        pendingClip = null;
        notice("Your workflow draft is ready to review.");
      } else if (["cancelled", "failed", "empty"].includes(info?.status))
        pendingClip = null;
    }
    if (next.capture) watching = true;
    if (finished) {
      watching = false;
      if (next.result.error) notice(next.result.error);
      else if (next.result.flow) {
        selected = next.result.flow;
        page = "Workflows";
        notice("Saved. Review the learned steps before replay.");
      }
    }
    if (ended && page !== "Task agent")
      notice("Run finished. See Run history for the result.");
    if (force || changed || finished) render();
  } catch (e) {
    $("#health").textContent = "Engine offline";
    $(".machine i").style.background = "#fb6666";
    if (force) notice(e.message);
  } finally {
    busy = false;
  }
}
function newRecording() {
  if (currentClip || state.capture)
    return notice("Finish the current recording first.");
  modal(
    "New recording",
    `<p>Choose what you want to save.</p>
  <button data-act="desktop" class="choice"><span class="mark">${icon("monitor")}</span><div><h3>Teach a desktop workflow</h3><p>Learn visual targets across open apps. Replay mouse actions and approved keyboard input.</p></div></button>
  <button data-act="teach" class="choice">${mark("workflow")}<div><h3>Teach a browser workflow</h3><p>Learn clicks, choices and text fields in a dedicated Chromium window. Replay and schedule later.</p></div></button>
  <button data-act="import" class="choice">${mark("film")}<div><h3>Use an existing recording</h3><p>Automatically find clicks, visible typing and workflow steps in an MP4 or WebM.</p></div></button>
  <button data-act="clip" class="choice">${mark("video")}<div><h3>Record a screen guide</h3><p>Share a window, tab or screen. Save a silent video with scene markers, without automation.</p></div></button>`,
  );
}
function teach() {
  modal(
    "Teach a browser workflow",
    `<p>Show Studio a task in a fresh window. Click Stop there or return here to finish.</p>
   <label class="label">Workflow name<input id="name" maxlength="80" placeholder="Weekly sales report"></label>
   <label class="label">Starting page<select id="target"><option value="sample">Practice dashboard</option><option value="url">My own website</option></select></label>
   <input id="url" type="url" placeholder="https://example.com" hidden>
   <p class="hint" id="tip">Try Last 30 days → Last 7 days → All regions → Canada → Generate report.</p>
   <div class="notice warn">The video shows everything inside this window. Use non-sensitive data. Stay on the same site and avoid sign-ins, payments and irreversible actions. Maximum 15 minutes or 200 actions.</div>
   ${actions(btn("start", "Start recording", "circle-dot", "primary"))}`,
  );
  $("#target").onchange = () => {
    $("#url").hidden = $("#target").value === "sample";
    $("#tip").hidden = !$("#url").hidden;
  };
  $("#name").focus();
}
let marks = [];
async function teachVideo(v) {
  const windows = await api("windows");
  if (!windows.length)
    throw Error("Open the desktop apps in the recording first.");
  marks = [];
  modal(
    "Learn from a recording",
    `
    <p>Pause just before each action. Choose its open app, then click the corresponding control in the video. Add keyboard input during review.</p>
    <label class="label">Workflow name<input id="name" maxlength="80" value="${esc(v.name.slice(0, 65))} task"></label>
    <div class="row"><select aria-label="Target window" id="app">${windows.map((w, i) => `<option value="${i}">${esc(w.app + " · " + w.title)}</option>`).join("")}</select>
    <select aria-label="Action" id="action"><option value="left">Click</option><option value="double">Double click</option><option value="right">Right click</option></select></div>
    <video id="source" controls playsinline src="/media/${v.video}"></video>
    <div class="between"><p id="count">No targets yet</p>${btn("undo", "Undo last", "", "compact")}</div>
    ${actions(btn("learn", "Learn targets", "sparkles", "primary", v.id))}`,
    true,
  );
  const vid = $("#source");
  vid.addEventListener("click", (event) => {
    if (vid.readyState < 2 || !vid.paused) return;
    const r = vid.getBoundingClientRect();
    const scale = Math.min(
      r.width / vid.videoWidth,
      r.height / vid.videoHeight,
    );
    const x = Math.floor(
      (event.clientX - r.left - r.width / 2) / scale + vid.videoWidth / 2,
    );
    const y = Math.floor(
      (event.clientY - r.top - r.height / 2) / scale + vid.videoHeight / 2,
    );
    if (
      x < 0 ||
      y < 0 ||
      x >= vid.videoWidth ||
      y >= vid.videoHeight ||
      event.clientY > r.bottom - 43
    )
      return;
    event.preventDefault();
    if (marks.length >= 40) return notice("Up to 40 targets per clip.");
    const l = Math.max(0, x - 248),
      t = Math.max(0, y - 132);
    const c = document.createElement("canvas");
    c.width = Math.min(496, vid.videoWidth - l);
    c.height = Math.min(264, vid.videoHeight - t);
    c.getContext("2d").drawImage(vid, -l, -t);
    marks.push({
      scope: windows[Number($("#app").value)],
      action: $("#action").value,
      ms: Math.round(vid.currentTime * 1000),
      x: x - l,
      y: y - t,
      image: c.toDataURL().split(",")[1],
    });
    $("#count").textContent =
      marks.length + " targets · Last at " + duration(vid.currentTime);
    $("#error").textContent = "";
    setTimeout(() => vid.pause(), 10);
  });
}

function teachDesktop() {
  modal(
    "Teach a desktop workflow",
    `<label class="label">Workflow name<input id="name" maxlength="80" placeholder="Prepare weekly report"></label>
 <div class="notice">Open trusted apps side by side on the primary display. After a four-second countdown, demonstrate the task. Keep the targets visible.</div>
 <p>Click a field and press <b>F8</b> before typing to mark a text step. Enter the replay text during review. Studio also remembers Tab and Enter after a click.</p>
 <p><b>F9</b> finishes recording. <b>Esc</b> or the upper-left corner stops control.</p>
 <p class="hint">For an offline example, open the practice apps. Click Prepare summary, click Draft title, press F8, type a sample title, then click Save draft.</p>
 ${btn("practice", "Open practice apps", "monitor-play", "tinted")}
 <label class="check"><input id="consent" type="checkbox">I consent to recording the entire primary screen, including visible text and window titles. I have hidden sensitive content.</label>
 ${actions(btn("startDesktop", "Start recording", "circle-dot", "primary"))}`,
  );
}
function desktopReview(f) {
  modal(
    "Review desktop actions",
    `<label class="label">Workflow name<input id="name" maxlength="80" value="${esc(f.name)}"></label>
 ${connectApps(f)}<p>Check each target and app. Uncheck unwanted actions to remove them. A dot marks the click location. Changes reset unattended access.</p>
 ${f.steps
   .map(
     (s, i) => `<div class="review visualrow"><div class="targets">${[s, s.end]
       .filter(Boolean)
       .map(
         (t) =>
           `<div class="patch"><img src="/api/target/${t.asset}" alt="Recorded control" data-x="${t.dx}" data-y="${t.dy}"><i></i></div>`,
       )
       .join("")}</div>
 <div class="fields"><label><input type="checkbox" class="keep" value="${i}" ${s.issue ? "disabled" : "checked"}><strong>${i + 1}. ${esc(stepName({ ...s, keys: [], value: "" }))}</strong></label>
 ${scopeControls(s, i)}<div class="hint">${esc(s.scope.app)} · ${duration(s.ms / 1000)} ${s.action === "wheel" ? " · " + s.amount + " notches" : ""}</div>
 ${
   s.issue
     ? `<p class="error">${esc(s.issue)} Excluded.</p>`
     : ["left", "double"].includes(s.action) || s.detected
       ? `<label class="deskfield">Type after click${s.detected && s.needs_text ? " · inferred, verify or clear" : s.needs_text ? " · required" : ""}<input id="value${i}" maxlength="250" autocomplete="off" value="${esc(s.value)}" placeholder="Non-sensitive text only"></label>
 <label class="deskfield">Then press keys<input id="keys${i}" value="${esc(s.keys.join(" "))}" placeholder="e.g. tab enter"></label>`
       : ""
 }<label class="deskfield">Verify after this step · optional<input id="expected${i}" maxlength="100" autocomplete="off" value="${esc(s.expected || "")}" placeholder="Exact line of text to wait for"></label></div></div>`,
   )
   .join("")}
 <p class="hint">Supported keys include Tab, Enter, Space, Home, End and arrow names. Separate up to eight names with spaces. Text and videos stay unencrypted on this computer.</p>
 <label class="check"><input id="consent" type="checkbox">I reviewed the targets, text and keys and authorize real desktop input for this workflow.</label>
 ${actions(btn("approve", "Save and approve", "check", "primary", f.id))}`,
    true,
  );
  if (f.insights) refreshApps(f);
  for (const img of document.querySelectorAll(".patch img")) {
    function position() {
      const dot = img.nextElementSibling;
      dot.style.left = (Number(img.dataset.x) / img.naturalWidth) * 100 + "%";
      dot.style.top = (Number(img.dataset.y) / img.naturalHeight) * 100 + "%";
    }
    img.onload = position;
    if (img.complete && img.naturalWidth) position();
  }
}
function review() {
  if (flow().kind === "desktop") return desktopReview(flow());
  const f = flow();
  modal(
    "Review learned steps",
    `<p class="wrap">${esc(f.url || "Primary display · visual desktop")}</p><label class="label">Workflow name<input id="name" maxlength="80" value="${esc(f.name)}"></label>
   <p class="hint">Uncheck unwanted actions to remove them permanently. Enter only non-sensitive values. Changes reset scheduling and MCP access.</p>
   ${f.steps.map((s, i) => `<div class="review"><label><input type="checkbox" class="keep" value="${i}" checked>${esc(stepName(s))}</label>${s.kind === "fill" ? `<input id="value${i}" type="text" autocomplete="off" maxlength="500" value="${esc(s.value)}" placeholder="Approved text to enter">` : ""}</div>`).join("")}
   ${actions(btn("approve", "Save and approve", "check", "primary"))}`,
  );
}
function grant(f, after) {
  if (f.auto && !after)
    return modal(
      "Disable unattended runs?",
      `<p>This removes the schedule, stops further steps and disables MCP access for ${esc(f.name)}.</p>${actions(btn("revoke", "Disable access", "", "danger", f.id))}`,
    );
  if (!f.tested || !f.approved)
    return modal(
      "Test this workflow first",
      `<p>Complete a manual run without a new correction or text-based fallback before enabling schedules or MCP.</p>${actions(btn("open", "Open workflow", "arrow-right", "primary", f.id))}`,
    );
  modal(
    "Allow unattended runs?",
    `<p>Allow the scheduler and local MCP clients to run <b>${esc(f.name)}</b> and change its schedule without further prompts.</p>
    <div class="notice warn">Only enable trusted workflows. Each run performs real actions and saves a video. ${f.kind === "desktop" ? "This allows control of the real mouse and keyboard and records your whole primary screen. Keep apps visible and the desktop unlocked." : ""} Do not enable sensitive tasks.</div>
    ${actions(btn(after ? "grantSchedule" : "grant", "Allow unattended runs", "shield-check", "primary", f.id))}`,
  );
}
function scheduleDialog(f) {
  if (!f.auto) return grant(f, true);
  const s = f.schedule || {
    frequency: "weekdays",
    time: "08:00",
    zone: Intl.DateTimeFormat().resolvedOptions().timeZone || "America/Toronto",
  };
  modal(
    "Schedule workflow",
    `<p>${esc(f.name)}</p><label class="label">Repeat<select id="freq"><option value="weekdays">Weekdays</option><option value="daily">Every day</option><option value="hourly">Every hour</option></select></label>
   <label class="label">Local time<input type="time" id="time" value="${esc(s.time)}"></label>
   <label class="label">Time zone<input id="zone" value="${esc(s.zone)}"></label>
   <div class="hint">Hourly schedules use the minute only. Keep Studio running and the computer awake. Missed runs are skipped.</div>
   <div class="actions">${f.schedule ? btn("unschedule", "Remove", "", "danger", f.id) : ""}${btn("saveSchedule", "Save schedule", "calendar-clock", "primary", f.id)}</div>`,
  );
  $("#freq").value = s.frequency;
}
async function screenGuide(name) {
  if (!navigator.mediaDevices?.getDisplayMedia || !window.MediaRecorder)
    throw Error("Use a desktop browser with screen sharing.");
  const stream = await navigator.mediaDevices.getDisplayMedia({
    video: { frameRate: 15 },
    audio: false,
  });
  const tracks = () => stream.getTracks().forEach((t) => t.stop());
  try {
    const mime = ["video/webm;codecs=vp8", "video/webm", "video/mp4"].find(
      (v) => MediaRecorder.isTypeSupported(v),
    );
    if (!mime) throw Error("No supported video format.");
    const recorder = new MediaRecorder(stream, {
      mimeType: mime,
      videoBitsPerSecond: 1800000,
    });
    const data = [],
      markers = [0],
      preview = document.createElement("video"),
      canvas = document.createElement("canvas");
    canvas.width = 32;
    canvas.height = 18;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    preview.muted = true;
    preview.srcObject = stream;
    await preview.play();
    const start = performance.now();
    let prev,
      bytes = 0,
      mean = 7,
      failed = false;
    const finish = () => {
      if (recorder.state !== "inactive") recorder.stop();
    };
    const timer = setInterval(() => {
      const elapsed = Math.round(performance.now() - start);
      if (elapsed >= 900000) return finish();
      ctx.drawImage(preview, 0, 0, 32, 18);
      const buf = ctx.getImageData(0, 0, 32, 18).data;
      if (prev) {
        let diff = 0;
        for (let i = 0; i < buf.length; i += 4)
          diff += Math.abs(buf[i + 1] - prev[i + 1]);
        diff /= 576;
        if (
          diff > Math.max(12, mean * 2.2) &&
          elapsed - markers.at(-1) > 2500 &&
          markers.length < 100
        )
          markers.push(elapsed);
        mean = 0.9 * mean + 0.1 * diff;
      }
      prev = buf;
    }, 450);
    recorder.ondataavailable = (e) => {
      if (e.data.size) {
        bytes += e.data.size;
        data.push(e.data);
        if (bytes >= 280 * 1024 ** 2) finish();
      }
    };
    stream.getVideoTracks()[0].onended = finish;
    recorder.onerror = () => {
      failed = true;
      finish();
    };
    recorder.onstop = async () => {
      clearInterval(timer);
      tracks();
      preview.srcObject = null;
      currentClip = null;
      const blob = new Blob(data, { type: mime.split(";")[0] });
      try {
        if (failed || !blob.size)
          throw Error("Recording stopped unexpectedly.");
        await api("clip?name=" + encodeURIComponent(name), blob, "POST", {
          "Content-Type": blob.type,
          "X-Markers": JSON.stringify(markers),
        });
        page = "Video library";
        await refresh(true);
        notice("Screen guide saved.");
      } catch (e) {
        render();
        if (blob.size) {
          const a = document.createElement("a");
          a.href = URL.createObjectURL(blob);
          a.download = "screen-guide." + blob.type.split("/")[1];
          a.click();
          setTimeout(() => URL.revokeObjectURL(a.href), 60000);
        }
        notice(e.message + " Check your downloads for a backup.");
      }
    };
    recorder.start(1000);
    currentClip = { name, finish };
    dlg.close();
    render();
  } catch (e) {
    tracks();
    throw e;
  }
}
async function act(action, id, el) {
  if (action.startsWith("agent")) return taskAction(action, id);
  let f = flow(id);
  switch (action) {
    case "menu":
      $("aside").classList.toggle("show");
      return;
    case "page":
      return jump(id);
    case "close":
      dlg.close();
      return;
    case "choose":
    case "open":
      selected = id;
      dlg.close();
      return jump("Workflows");
    case "new":
      return newRecording();
    case "import":
      return modal(
        "Import a recording",
        `<p>Choose a trusted MP4 or WebM up to 300 MB and 15 minutes. Studio analyzes frames, screen text and sound timing on this computer.</p><input id="file" type="file" accept="video/mp4,video/webm"><div class="notice"><strong>Automatic analysis</strong><p>Studio builds a draft from the recording. Visible text, media and learned targets are saved locally. Remove sensitive content before uploading. You approve all input before replay.</p></div>${actions(btn("upload", "Upload and analyze", "sparkles", "primary"))}`,
      );
    case "upload": {
      const file = $("#file").files[0];
      if (
        !file ||
        file.size > 300 * 1024 ** 2 ||
        !["video/webm", "video/mp4"].includes(file.type)
      )
        throw Error("Choose a WebM or MP4 up to 300 MB.");
      const v = await api(
        "clip?name=" + encodeURIComponent(file.name.slice(0, 80)),
        file,
        "POST",
        { "Content-Type": file.type },
      );
      pendingClip = v.id;
      page = "Video library";
      break;
    }
    case "analyze":
      await api("analyze/" + id);
      pendingClip = id;
      page = "Video library";
      break;
    case "cancelAnalysis":
      await api("analyze/" + id + "/cancel");
      pendingClip = null;
      break;
    case "apps":
      return refreshApps(f);
    case "match": {
      const note = $("#matchnote");
      for (let i = 4; i > 0; i--) {
        if (!dlg.open || !note.isConnected) return;
        note.textContent = "Move Studio aside. Comparing in " + i + " seconds…";
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
      if (!dlg.open || !note.isConnected) return;
      note.textContent = "Finding matching windows…";
      const matched = await api("match/" + id + "?consent=true");
      if (note.isConnected) await refreshApps(f, matched);
      return;
    }
    case "teachVideo":
      return teachVideo(f);
    case "undo":
      marks.pop();
      $("#count").textContent = marks.length + " targets";
      return;
    case "learn": {
      if (!marks.length)
        throw Error("Select a control in a paused video first.");
      const next = await api("learn/" + id, { name: $("#name").value, marks });
      selected = next.id;
      page = "Workflows";
      marks = [];
      await refresh(true);
      return desktopReview(next);
    }
    case "desktop":
      return teachDesktop();
    case "practice":
      await api("practice");
      el.textContent = "Practice apps requested";
      return;
    case "startDesktop": {
      const name = $("#name").value.trim();
      if (!name || !$("#consent").checked)
        throw Error("Enter a name and confirm screen recording.");
      await api("record", { name, desktop: true, recording_consent: true });
      watching = true;
      page = "Workflows";
      break;
    }
    case "teach":
      return teach();
    case "clip":
      return modal(
        "Record a screen guide",
        `<label class="label">Guide name<input id="name" maxlength="80" placeholder="How to prepare a report"></label><p>Choose a screen, window or tab. Hide private content and notifications first. Only the video is saved, with automatic scene markers.</p><div class="notice">No audio or action replay. Stop sharing to finish. Recording stops after 15 minutes or about 280 MB.</div>${actions(btn("share", "Choose screen", "monitor", "primary"))}`,
      );
    case "share":
    case "start": {
      const name = $("#name").value.trim();
      if (!name) throw Error("Enter a name first.");
      if (action === "share") return screenGuide(name);
      await api("record", {
        name,
        url: $("#url").hidden ? undefined : $("#url").value.trim(),
      });
      watching = true;
      page = "Workflows";
      break;
    }
    case "finishClip":
      currentClip.finish();
      return;
    case "discard":
    case "stop":
      await api("stop?discard=" + (action === "discard"));
      break;
    case "options":
      return modal(
        f.name,
        `<p class="wrap">${esc(f.url || "Primary display · visual desktop")}</p><div class="actions">${btn("delete", "Delete", "trash-2", "danger", f.id)}${f.steps.length ? btn("review", "Review steps", "pencil") : ""}</div>`,
      );
    case "delete":
      return modal(
        "Delete recording?",
        `<p>Delete ${esc(f.name)} and all its local videos, history and schedules? This cannot be undone.</p>${actions(btn("remove", "Delete permanently", "trash-2", "danger", id))}`,
      );
    case "deleteRun":
      return modal(
        "Delete run?",
        `<p>Remove this run and its video? This keeps your original workflow.</p>${actions(btn("removeRun", "Delete run", "trash-2", "danger", id))}`,
      );
    case "removeRun":
      await api("run/" + id, undefined, "DELETE");
      break;
    case "remove":
      await api("flow/" + id, undefined, "DELETE");
      break;
    case "review":
      return review();
    case "approve": {
      const keep = [...document.querySelectorAll(".keep:checked")].map((c) =>
        Number(c.value),
      );
      const values = Object.fromEntries(
        keep
          .filter((i) => $("#value" + i))
          .map((i) => [i, $("#value" + i).value]),
      );
      const keys = Object.fromEntries(
        keep
          .filter((i) => $("#keys" + i))
          .map((i) => [
            i,
            $("#keys" + i)
              .value.trim()
              .toLowerCase()
              .split(/\s+/)
              .filter(Boolean),
          ]),
      );
      const scopes = {},
        mouseActions = {};
      if (f.insights) {
        for (const i of keep) {
          const choice = $("#scope" + i).value;
          if (!choice)
            throw Error(
              "Match an app for step " + (i + 1) + " or exclude the step.",
            );
          scopes[i] = matchWindows[Number(choice)];
          mouseActions[i] = $("#action" + i).value;
        }
      }
      await api("review/" + f.id, {
        scopes,
        actions: mouseActions,
        expected:
          f.kind === "desktop"
            ? Object.fromEntries(keep.map((i) => [i, $("#expected" + i).value]))
            : {},
        name: $("#name").value,
        keep,
        values,
        keys,
        desktop_consent: !!$("#consent")?.checked,
      });
      break;
    }
    case "trace":
      return showTrace(item(id));
    case "memory":
      return showMemory(f);
    case "forget":
      return modal(
        "Forget this correction?",
        `<p>This removes the learned appearance and turns off scheduling and MCP access until you test again. The original target stays available.</p>${actions(btn("forgetNow", "Forget correction", "trash-2", "danger", id))}`,
      );
    case "forgetNow":
      await api("memory/" + selected + "/" + id, undefined, "DELETE");
      break;
    case "run":
      if (f.kind === "desktop")
        return modal(
          "Run on this desktop?",
          `<p>Restore the starting state in these visible windows.</p><div class="notice">${[...new Set(f.steps.map((s) => esc(s.scope.title)))].join("<br>")}</div>
      <label class="check"><input type="checkbox" id="assist" checked>Use the adaptive agent for this run</label>
      <p>When a control changes, Studio can read the live window and follow a unique matching button label. Uncertain changes pause for your input. Choose Learn and resume to save a correction after a successful run.</p>
      <label class="label">Pause for a correction<select id="correct"><option value="0">Only when unsure</option>${f.steps.map((s, i) => (["left", "right", "double"].includes(s.action) ? `<option value="${i + 1}">${i + 1}. ${esc(stepName(s))}</option>` : "")).join("")}</select></label>
      <p>During the four-second countdown, move Studio out of the way. The agent records your primary display and uses your mouse and keyboard.</p><p><b>Press Esc to stop.</b></p>${actions(btn("runDesktop", "Start countdown", "play", "primary", f.id))}`,
        );
      await api("run/" + f.id);
      break;
    case "runDesktop":
      if ($("#correct").value !== "0" && !$("#assist").checked)
        throw Error("Enable the adaptive agent to request a correction.");
      await api(
        "run/" +
          id +
          "?assist=" +
          !!$("#assist")?.checked +
          "&correct=" +
          $("#correct").value,
      );
      break;
    case "cancelRun":
      await api("cancel/" + id);
      break;
    case "access":
      return grant(f, false);
    case "revoke":
    case "grant":
    case "grantSchedule":
      await api("access/" + id + "?enabled=" + (action !== "revoke"));
      if (action === "grantSchedule") {
        await refresh(true);
        return scheduleDialog(flow(id));
      }
      break;
    case "schedule":
      return scheduleDialog(f);
    case "unschedule":
      await api("schedule/" + id, null);
      break;
    case "saveSchedule":
      await api("schedule/" + id, {
        frequency: $("#freq").value,
        time: $("#time").value,
        zone: $("#zone").value.trim(),
      });
      break;
    case "pickWorkflow":
      return modal("Choose a workflow", state.flows
        .filter((v) => ["browser", "desktop"].includes(v.kind))
        .map((v) => row("workflow", v.name, v.tested ? "Ready to enable" : "Manual test required",
          btn("access", "Select", "", "compact", v.id))).join(""));
    case "otherClient":
      return modal("Connect another app",
        `<p>In a desktop app with MCP over HTTP and OAuth support, add a server using this address.</p>
        <pre>${esc(state.schedule_url)}</pre>
        ${btn("copyUrl", "Copy server URL", "copy", "primary")}
        <p>Start the connection in your app. In the browser, check the app name, choose workflows and select <b>Allow access</b>.</p>
        <div class="hint">Requires a local callback and dynamic client registration. Cloud assistants cannot reach this address.</div>`);
    case "copyUrl":
      await navigator.clipboard.writeText(state.schedule_url);
      el.textContent = "Copied";
      return;
    case "disconnect": {
      const client = state.connections.find((c) => c.id === id);
      return modal("Disconnect this assistant?",
        `<p>${esc(client.name)} will lose schedule access. Existing schedules will keep running. Remove them in Schedules to stop future runs.</p>
        ${actions(btn("disconnectNow", "Disconnect", "", "danger", id))}`);
    }
    case "disconnectNow":
      await api("connections/" + id, undefined, "DELETE");
      break;
    case "copy":
      await navigator.clipboard.writeText(
        JSON.stringify(state.config, null, 2),
      );
      notice("Configuration copied.");
      return;
    case "watch": {
      const v = item(id);
      modal(
        v.name,
        `<video src="/media/${v.video}" autoplay controls playsinline></video>${v.kind === "clip" ? '<div class="tabs">' + v.steps.map((s) => btn("scene", duration(s.ms / 1000), "", "compact", s.ms)).join("") + "</div>" : ""}<div class="actions">${v.kind === "clip" ? btn("teachVideo", "Mark manually", "pencil", "compact", v.id) : ""}${download(v)}</div>`,
        true,
      );
      return;
    }
    case "scene":
      $("dialog video").currentTime = Number(id) / 1000;
      return;
    case "seek":
    case "play": {
      const screen = action === "play" ? el.parentNode : $(".viewer .screen");
      const v = screen.querySelector("video");
      screen.querySelector(".cover")?.remove();
      v.controls = true;
      v.currentTime =
        action === "play"
          ? 0
          : Math.max(0, flow().steps[Number(id)].ms / 1000 - 0.35);
      await v.play();
      return;
    }
    case "help":
      $("aside").classList.remove("show");
      return modal(
        "Getting started",
        `<h3>1. Try the sample</h3><p>Play the video, then select Run workflow. Check Run history for a new video.</p><br><h3>2. Teach a task</h3><p>Choose New recording and demonstrate a workflow. Review the learned controls, supply safe field values and run it once.</p><br><h3>3. Automate it</h3><p>Enable unattended access for a tested workflow. Set a schedule or connect your MCP client. Keep the local engine running.</p><div class="actions">${newBtn}</div>`,
      );
  }
  dlg.close();
  await refresh(true);
}
document.addEventListener("click", async (e) => {
  const el = e.target.closest("[data-act]");
  if ($("aside").classList.contains("show") && !e.target.closest("aside")) {
    $("aside").classList.remove("show");
    return;
  }
  if (!el || el.disabled) return;
  el.disabled = true;
  try {
    await act(el.dataset.act, el.dataset.id, el);
  } catch (err) {
    notice(err.message);
  } finally {
    el.disabled = false;
  }
});
window.addEventListener("beforeunload", (e) => {
  if (currentClip) {
    e.preventDefault();
    e.returnValue = "";
  }
});
refresh(true);
setInterval(() => refresh(), 1600);
