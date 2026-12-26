// Runs only in the dedicated task window. Input values stay out of the event stream.
(() => {
  if (window !== top) return;
  const controls =
    'a[href],button,select,textarea,input,summary,[role=button],[role=tab],[role=option],[role=menuitem],[role=link],[role=checkbox],[role=switch],[tabindex="0"]';
  const clean = (v) => (v || "").replace(/\s+/g, " ").trim().slice(0, 96);
  const sensitive = (el) =>
    el.matches("input,textarea") &&
    (![
      "text",
      "search",
      "number",
      "textarea",
      "checkbox",
      "radio",
      "button",
      "submit",
      "reset",
    ].includes(el.type) ||
      /pass|secret|token|credit|card|cc-|one-time|otp|auth|pin\b|ssn|cvv/i.test(
        [el.id, el.name, el.autocomplete, el.placeholder].join(" "),
      ));
  function features(el) {
    return {
      tag: el.tagName,
      role: el.getAttribute("role") || el.type || "",
      id: clean(el.id),
      test: clean(el.getAttribute("data-testid")),
      name: clean(el.getAttribute("name")),
      label: clean(
        el.getAttribute("aria-label") ||
          el.labels?.[0]?.innerText ||
          el.placeholder ||
          el.title ||
          (el.matches("input,textarea,select") ? "" : el.innerText),
      ),
    };
  }
  function visible(el) {
    const b = el.getBoundingClientRect();
    return (
      b.width > 0 &&
      b.height > 0 &&
      getComputedStyle(el).visibility === "visible" &&
      !el.disabled &&
      !sensitive(el)
    );
  }
  // Learn which features distinguish the demonstrated control from visible alternatives.
  // Smoothed inverse frequency gives unique features more weight than common ones.
  function train(el) {
    const target = features(el);
    const peers = [...document.querySelectorAll(controls)]
      .slice(0, 1200)
      .filter((x) => x !== el && x.tagName === el.tagName && visible(x))
      .map(features);
    target.weights = {};
    for (const key of ["label", "id", "test", "name"]) {
      const collisions = peers.filter((p) => p[key] === target[key]).length;
      target.weights[key] = Math.min(
        4,
        Math.log2((peers.length + 2) / (collisions + 2)),
      );
    }
    return target;
  }
  // Weighted nearest-neighbour classifier, with rejection for ambiguous matches.
  window.__studioLocate = (target) => {
    const score = (f) => {
      if (target.tag !== f.tag || target.role !== f.role) return -1;
      if (target.label && target.label !== f.label) return -1;
      return ["label", "id", "test", "name"].reduce(
        (s, k, i) =>
          s +
          (target[k] && target[k] === f[k]
            ? [6, 7, 8, 4][i] + (target.weights?.[k] || 0)
            : 0),
        0,
      );
    };
    const ranked = [...document.querySelectorAll(controls)]
      .filter(visible)
      .map((el) => ({ el, score: score(features(el)) }))
      .sort((a, b) => b.score - a.score);
    return ranked[0]?.score >= 4 &&
      ranked[0].score - (ranked[1]?.score ?? -1) >= 2
      ? ranked[0].el
      : null;
  };
  function pulse(x, y) {
    const dot = document.createElement("div");
    dot.style.cssText =
      "pointer-events:none;position:fixed;z-index:2147483647;border:3px solid #6548ff;background:#7055ff45;width:26px;height:26px;border-radius:50%;left:" +
      (x - 15) +
      "px;top:" +
      (y - 15) +
      "px";
    document.documentElement.appendChild(dot);
    dot.animate(
      [{ transform: "scale(.5)" }, { transform: "scale(1.6)", opacity: 0 }],
      { duration: 560, fill: "forwards" },
    );
    setTimeout(() => dot.remove(), 600);
  }
  window.__studioPulse = pulse;
  if (!window.__studioEvent) return;
  const send = (kind, el, extra = {}) =>
    window
      .__studioEvent({
        kind,
        target: el ? train(el) : null,
        path: location.pathname,
        ...extra,
      })
      .catch(() => {});
  addEventListener(
    "click",
    (e) => {
      if (!e.isTrusted) return;
      const el = e.target.closest(controls);
      if (e.target.closest("[data-studio-stop]")) return;
      pulse(e.clientX, e.clientY);
      if (
        !el ||
        sensitive(el) ||
        el.matches(
          "select,textarea,input[type=text],input[type=search],input[type=number],input:not([type])",
        )
      )
        return;
      send("click", el);
    },
    true,
  );
  addEventListener(
    "change",
    (e) => {
      const el = e.target;
      if (!e.isTrusted || !el.matches("input,textarea,select") || sensitive(el))
        return;
      if (el.matches("select"))
        send("select", el, { choice: clean(el.selectedOptions[0]?.label) });
      else if (!el.matches("[type=radio],[type=checkbox]")) send("fill", el);
    },
    true,
  );
  addEventListener(
    "keydown",
    (e) => {
      if (
        e.isTrusted &&
        e.key === "Enter" &&
        e.target.matches("input") &&
        !sensitive(e.target)
      ) {
        send("fill", e.target);
        send("enter", e.target);
      }
    },
    true,
  );
  let timer;
  addEventListener("scroll", () => {
    clearTimeout(timer);
    timer = setTimeout(
      () => send("scroll", null, { y: Math.round(scrollY) }),
      300,
    );
  });
  addEventListener("DOMContentLoaded", () => {
    const stop = document.createElement("button");
    stop.dataset.studioStop = "true";
    stop.style.cssText =
      "position:fixed;bottom:14px;right:14px;background:#171929;color:white;border:2px solid white;border-radius:30px;padding:12px 20px;z-index:2147483647;font:bold 14px system-ui;cursor:pointer;box-shadow:0 4px 20px #18113344";
    stop.textContent = "🔴  Recording  ·  Stop";
    stop.onclick = (e) => {
      if (e.isTrusted) send("stop");
    };
    document.documentElement.appendChild(stop);
  });
})();
