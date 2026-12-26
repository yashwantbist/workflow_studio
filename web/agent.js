"use strict";
const task = {
  prompt: "",
  draft: null,
  choices: {},
  fields: {},
  review: false,
  loading: false,
  remember: false,
  assist: true,
  model: false,
  group: "",
  error: "",
};
function taskLauncher() {
  return `<button class="launchTask" data-act="page" data-id="Task agent">${icon("sparkles")}<b>Ask the agent</b><span>Describe a task to run your learned workflows</span>${icon("arrow-right")}</button>`;
}
function taskPage() {
  const catalog = state.flows.filter(
    (f) =>
      f.approved && f.steps.length && ["desktop", "browser"].includes(f.kind),
  );
  const live = state.runs.find((r) => r.agent && working(r));
  const group = live?.agent || task.group;
  const runs = state.runs
    .filter((r) => r.agent && r.agent === group)
    .sort((a, b) => a.position - b.position);
  const head = title(
    "Task agent",
    "Describe the outcome. Review the steps before Studio takes control.",
    newBtn,
  );
  if (runs.length) {
    const completed = runs.filter((r) => r.status === "Completed").length;
    const running = runs.find(working);
    return (
      head +
      `<div class="taskHead between"><h2>${running ? "Running plan" : completed === runs.length ? "Plan completed" : "Plan stopped"}</h2>${running ? btn("cancelRun", "Stop plan", "circle-stop", "danger", running.flow) : btn("agentReset", "New task", "plus", "primary")}</div><div class="panel">${runs.map((r) => `<div class="taskStatus">${runRow(r)}${working(r) ? `<progress value="${r.step}" max="${r.total}"></progress>` : ""}${r.trace?.length ? `<p>${esc(r.trace.at(-1).message)}</p>` : ""}</div>`).join("")}</div><p class="hint">${completed} of ${runs.length} workflows completed. ${running ? "Keep the apps visible. Press Esc during desktop replay to stop." : "Check each run video before relying on the result."}</p>`
    );
  }
  const d = task.draft;
  return (
    head +
    `<div class="taskBox panel"><div class="between"><label for="goal" class="row">${icon("sparkles")} What should I do?</label>${flag(catalog.length + " approved", "purple")}</div>
  <textarea id="goal" rows="2" maxlength="800" placeholder="Generate the weekly sales report, then save a draft in Notes titled &quot;Friday review&quot;." ${task.loading ? "disabled" : ""}>${esc(task.prompt)}</textarea>
  <div class="between taskTools"><div class="row">${state.model_available ? `<label class="row"><input type="checkbox" id="taskModel" ${task.model ? "checked" : ""}>Use local language model</label>` : `${icon("hard-drive")} Local matching`} <span>·</span> <span>Use “then” to link tasks</span></div>
  ${btn("agentPlan", task.loading ? "Planning…" : "Plan task", "arrow-right", "primary")}</div></div>
  <p class="taskError" role="alert">${esc(task.error)}</p>
  <div id="agentBody">${d ? (d.ready && !task.review ? planReview(d) : resolvePlan(d)) : agentExamples(catalog)}</div>`
  );
}
function agentExamples(catalog) {
  if (!catalog.length)
    return empty(
      "Review a recorded workflow to make it available here.",
      btn("page", "Open workflows", "workflow", "primary", "Workflows"),
    );
  const examples = catalog.slice(0, 6);
  const phrase = (f) => 'Run "' + f.name.replace(/"/g, "") + '"';
  return `<div class="between taskHead"><h2>Try a learned workflow</h2><span>Choose one to fill the prompt</span></div>
  <div class="examples">${examples.map((f) => `<button data-act="agentExample" data-id="${esc(phrase(f))}">${mark(f.kind === "desktop" ? "monitor" : "globe")}<span><b>${esc(f.name)}</b><small>${f.kind === "desktop" ? "Desktop" : "Browser"} · ${f.steps.length} steps</small></span>${icon("arrow-right")}</button>`).join("")}</div>
  <div class="notice"><strong>One task, several apps</strong><p>Connect requests with “then”. For a one-time text value, add <b>titled "Friday review"</b> to a workflow with a recorded text field. Keep sensitive information out of prompts.</p></div>
  ${catalog
    .filter((f) => f.phrases?.length)
    .map(
      (f) =>
        `<div class="between wording"><div><b>${esc(f.name)}</b><p>${f.phrases.map(esc).join(" · ")}</p></div>${btn("agentForget", "Forget phrases", "trash-2", "compact", f.id)}</div>`,
    )
    .join("")}`;
}
function resolvePlan(d) {
  return `<div class="between taskHead"><h2>Check the matches</h2>${flag("Nothing has run", "gold")}</div>
  <p>${esc(d.warning || "Choose an approved workflow for each request, or revise the prompt above. If you need a new action, record it first.")}</p>
  <div class="panel resolve">${d.parts
    .map((r) => {
      const selected = task.choices[r.index] ?? r.selected;
      const f = flow(selected);
      const inputs =
        f?.steps
          .map((s, i) => ({ s, i }))
          .filter(
            ({ s }) =>
              s.kind === "fill" ||
              (s.kind === "desktop" &&
                (s.value || s.needs_text) &&
                ["left", "double"].includes(s.action)),
          ) || [];
      return `<div><label><b>${r.index + 1}. ${esc(r.goal)}</b> · ${esc(r.reason)}
    <select data-goal="${r.index}"><option value="">Select a workflow…</option>${r.options
      .filter((id) => flow(id))
      .map(
        (id) =>
          `<option value="${esc(id)}" ${id === selected ? "selected" : ""}>${esc(flow(id).name)} · ${flow(id).kind} · ${flow(id).steps.length} steps${r.suggestion === id ? " · suggested" : ""}</option>`,
      )
      .join("")}</select></label>
    ${r.value !== null && f ? `<label>Use “${esc(r.value)}” for this run<select data-slot="${r.index}"><option value="">${inputs.length ? "Choose a text field…" : "This workflow has no text field"}</option>${inputs.map(({ s, i }) => `<option value="${i}" ${(task.fields[r.index] ?? (inputs.length === 1 ? i : r.field)) === i ? "selected" : ""}>Step ${i + 1} · ${esc(s.label)}</option>`).join("")}</select></label>` : ""}</div>`;
    })
    .join(
      "",
    )}<div class="actions">${btn("agentRematch", "Review plan", "list-checks", "primary")}</div></div>`;
}
function planReview(d) {
  const count = d.items.reduce((n, x) => n + x.steps.length, 0);
  const desktop = d.items.some((x) => x.kind === "desktop");
  return `<div class="between taskHead"><h2>Proposed plan</h2>${btn("agentAdjust", "Change matches", "pencil", "compact")}</div>
  ${d.warning ? `<p>${esc(d.warning)}</p>` : ""}
  <div class="planGrid"><div class="panel planList">${d.items
    .map(
      (w, i) => `<section>
  <div class="row"><span class="num">${i + 1}</span><div><h3>${esc(w.name)}</h3><p class="apps">${w.apps.map(esc).join(" → ")}</p></div></div>
  <ol>${w.steps.map((s, n) => `<li><div>${esc(s.text)} ${w.temporary.includes(n) ? flag("This run only", "purple") : ""}<small>${esc(s.window)}</small></div>${s.asset ? `<img src="/api/target/${s.asset}" alt="Recorded target">` : ""}</li>`).join("")}</ol></section>`,
    )
    .join("")}</div>
  <div class="panel execution"><h3>Review & run</h3><p>${d.items.length} workflow${d.items.length === 1 ? "" : "s"} · ${count} actions</p>
  <p>${desktop ? "Open the listed apps and move Studio aside during the countdown. This uses your real mouse and keyboard and records your primary screen." : "Studio will run the recorded actions in dedicated browser windows and save a video for each workflow."}</p>
  ${d.items.length > 1 ? "<p>Runs in order. A failure stops the remaining workflows. Data is not copied between workflows.</p>" : ""}
  ${desktop ? `<label class="check"><input type="checkbox" id="taskAssist" ${task.assist ? "checked" : ""}>Allow adaptive recovery</label>` : ""}
  ${d.expanded ? "" : `<label class="check"><input type="checkbox" id="taskLearn" ${task.remember ? "checked" : ""}>Remember this wording after success</label>`}
  ${btn("agentStart", "Approve and run", "play", "primary")}${btn("agentReset", "Discard plan", "", "plain")}
  </div></div>`;
}
function resetTask(prompt = "") {
  Object.assign(task, {
    prompt,
    draft: null,
    error: "",
    review: false,
    remember: false,
    choices: {},
    fields: {},
    group: "",
  });
}
async function taskAction(action, id) {
  if (task.loading) return;
  if (action === "agentExample") {
    resetTask(id);
    render();
    $("#goal").focus();
    return;
  }
  if (action === "agentReset") {
    resetTask();
    render();
    return;
  }
  if (action === "agentAdjust") {
    task.review = true;
    render();
    return;
  }
  if (action === "agentForget") {
    return modal(
      "Forget learned phrases?",
      `<p>This removes saved wording for ${esc(flow(id).name)}. Its actions stay available.</p>${actions(btn("agentForgetYes", "Forget phrases", "trash-2", "danger", id))}`,
    );
  }
  if (action === "agentForgetYes") {
    await api("agent/phrases/" + id, undefined, "DELETE");
    dlg.close();
    await refresh(true);
    return;
  }
  if (action === "agentStart") {
    if (
      !task.draft?.ready ||
      task.review ||
      $("#goal").value.trim() !== task.prompt.trim()
    )
      throw Error("Plan this request again.");
    const result = await api("agent/start", {
      token: task.draft.token,
      approve: true,
      remember: task.remember,
      assist: task.assist,
    });
    resetTask();
    task.group = result.id;
    await refresh(true);
    window.scrollTo(0, 0);
    return;
  }
  if (!$("#goal").value.trim()) throw Error("Describe a task first.");
  if (action === "agentRematch") {
    for (const sel of document.querySelectorAll("[data-goal]")) {
      if (!sel.value) throw Error("Select a match for each request.");
      task.choices[sel.dataset.goal] = sel.value;
    }
    for (const sel of document.querySelectorAll("[data-slot]")) {
      if (!sel.value)
        throw Error("Select a recorded field for the temporary text.");
      task.fields[sel.dataset.slot] = Number(sel.value);
    }
  } else {
    resetTask($("#goal").value);
  }
  task.loading = true;
  task.error = "";
  task.draft = null;
  render();
  try {
    task.draft = await api("agent/plan", {
      prompt: task.prompt,
      choices: task.choices,
      fields: task.fields,
      model: task.model,
    });
    task.review = false;
  } catch (e) {
    task.error = e.message;
  } finally {
    task.loading = false;
    if (page === "Task agent") render();
  }
}
document.addEventListener("input", (e) => {
  if (e.target.id === "goal") {
    if (task.draft || task.error) {
      resetTask(e.target.value);
      $("#agentBody").innerHTML = "";
      $(".taskError").textContent = "";
    }
    task.prompt = e.target.value;
  }
});
document.addEventListener("change", (e) => {
  const t = e.target;
  if (t.id === "taskLearn") task.remember = t.checked;
  if (t.id === "taskAssist") task.assist = t.checked;
  if (t.id === "taskModel") {
    task.model = t.checked;
    resetTask(task.prompt);
    render();
  }
  if (t.dataset.goal !== undefined) {
    task.choices[t.dataset.goal] = t.value;
    delete task.fields[t.dataset.goal];
    render();
  }
  if (t.dataset.slot !== undefined)
    task.fields[t.dataset.slot] = Number(t.value);
});
document.addEventListener("keydown", (e) => {
  if (
    e.target.id === "goal" &&
    e.key === "Enter" &&
    !e.shiftKey &&
    !e.isComposing
  ) {
    e.preventDefault();
    document.querySelector('[data-act="agentPlan"]').click();
  }
});
