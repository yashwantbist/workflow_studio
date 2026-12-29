"use strict";
const ticket = location.hash.slice(1);
history.replaceState(null, "", location.pathname);
const byId = (id) => document.getElementById(id);
const allow = byId("allow"), deny = byId("deny");
const chosen = () => Array.from(document.querySelectorAll("input:checked"), (i) => i.value);

async function request(path, body) {
  const response = await fetch("/api/connections/" + path, {
    method: body ? "POST" : "GET",
    headers: { "Content-Type": "application/json", "X-Studio": "local" },
    body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw Error(data.detail || "Reconnect from your assistant.");
  return data;
}

function failed(error) {
  byId("status").textContent = error.message;
  byId("home").hidden = false;
  document.querySelector("section").hidden = true;
}

async function decide(approved) {
  allow.disabled = deny.disabled = true;
  try {
    const result = await request("decide", { ticket, allow: approved, workflows: chosen() });
    byId("status").textContent = "Returning to your assistant…";
    location.replace(result.redirect);
  } catch (error) {
    failed(error);
  }
}

async function review() {
  const data = await request("review?ticket=" + encodeURIComponent(ticket));
  byId("status").textContent = "A local assistant wants to manage recurring runs on this computer.";
  byId("client").textContent = data.name;
  byId("callback").textContent = "Return to " + data.callback;
  for (const flow of data.workflows) {
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.value = flow.id;
    input.onchange = () => { allow.disabled = !chosen().length; };
    label.append(input, flow.name + " · " + flow.kind);
    byId("choices").append(label);
  }
  if (!data.workflows.length) {
    byId("terms").textContent = "Enable unattended runs for a tested workflow in Studio, then start a new connection.";
    byId("home").hidden = false;
    allow.hidden = true;
  }
  allow.onclick = () => decide(true);
  deny.onclick = () => decide(false);
  document.querySelector("section").hidden = false;
}
review().catch(failed);
