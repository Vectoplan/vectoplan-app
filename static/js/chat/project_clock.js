(() => {
  "use strict";
  const root = document.querySelector("main[data-project-public-id]");
  if (!root) return;
  const idleSeconds = 60 * 60;
  const viewer = () => {
    const plan = document.getElementById("planning-frame");
    return plan?.dataset.workspaceActive==="true" ? plan : document.getElementById("viewer-frame");
  };
  const frames = () => [viewer(), document.getElementById("editor-preload-frame")].filter(Boolean);
  const now = () => Math.floor(Date.now()/1000);
  const mode = () => root.dataset.workspaceMode || "project";
  const project = () => root.dataset.projectPublicId;
  const allowed = () => root.dataset.persistent === "true" && root.dataset.demoMode !== "true" &&
    root.dataset.publicViewer !== "true" && root.dataset.readOnly !== "true" &&
    project() && project() !== "new";
  const key = () => "vp-clock-paused:" + project();
  const active = frame => frame.classList.contains("is-workspace-active") &&
    frame.getAttribute("aria-hidden") !== "true";
  let paused = false, current = null, failed = false;
  const pending = new Set();

  function state(saved = false) {
    const status = failed ? "failed" : paused ? "paused" : current ? "running" : "ready";
    const label = {failed:"Zeit nicht gespeichert", paused:"Pausiert", running:"Erfassung aktiv", ready:"Bereit"}[status];
    const currentFrame = viewer();
    if (currentFrame?.src && new URL(currentFrame.src, location.href).origin !== location.origin) return;
    currentFrame?.contentWindow?.postMessage({type:"vp-time-status", status, label, paused, saved}, location.origin);
  }
  function watch() {
    for (const frame of frames()) {
      frame.contentWindow?.postMessage({type:"vp-time-watch",
        enabled:Boolean(allowed() && active(frame) && !paused && !document.hidden)}, "*");
    }
  }
  async function submit(item) {
    if (item.busy) return;
    item.busy = true;
    try {
      const response = await fetch(item.url, {method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify(item.body), keepalive:true});
      if (!response.ok || !response.headers.get("content-type")?.includes("application/json")) {
        if (response.status < 500) pending.delete(item);
        throw new Error();
      }
      pending.delete(item);
      failed = false;
      state(true);
    } catch {
      item.busy = false;
      failed = true;
      state();
    }
  }
  function flush(stop = false) {
    if (!current) return;
    const end = Math.min(now(), current.last + idleSeconds);
    if (end > current.start) {
      const item = {url:current.url, body:{kind:"activity", workspace:current.mode, start:current.start, end}};
      pending.add(item);
      submit(item);
      current.start = end;
    }
    if (stop || end >= current.last + idleSeconds) { current = null; state(); }
  }
  function pulse() {
    if (!allowed() || paused || document.hidden || !document.hasFocus()) return;
    const t = now();
    if (current && (t - current.last >= idleSeconds || current.mode !== mode() || current.project !== project())) flush(true);
    if (!current) {
      current = {start:t, last:t, project:project(), mode:mode(), url:"/v1/projects/" + encodeURIComponent(project()) + "/times"};
      state();
    }
    current.last = t;
  }
  function toggle() {
    flush(true);
    paused = !paused;
    try {sessionStorage.setItem(key(), paused ? "1" : "0");} catch {}
    watch();
    state();
  }
  function refresh() {
    // Switching tools keeps the project's idle deadline. Never carry it to another project.
    if (current && current.project === project() && allowed() && !document.hidden && document.hasFocus()) {
      if (current.mode !== mode()) {
        flush();
        if (current) current.mode = mode();
      }
    } else {
      flush(true);
    }
    try {paused = sessionStorage.getItem(key()) === "1";} catch {}
    watch();
    state();
  }
  // main.js replaces the normal frame on navigation. A captured load also covers new frames.
  root.addEventListener("load", event => {
    if (frames().includes(event.target)) { watch(); state(); }
  }, true);
  window.addEventListener("message", e => {
    if (!allowed()) return;
    if (e.data?.type === "vp-time-control" && e.source === viewer()?.contentWindow && e.origin === location.origin) {
      if (e.data.toggle && active(viewer())) toggle();
      else state();
    }
    if (e.data?.type === "vp-time-input" && e.origin !== "null" &&
        frames().some(f => e.source === f.contentWindow && active(f))) {
      const origin = new URL(e.origin);
      if (origin.hostname === location.hostname && origin.protocol === location.protocol) pulse();
    }
  });
  new MutationObserver(refresh).observe(root, {attributes:true,
    attributeFilter:["data-project-public-id","data-workspace-mode","data-read-only"]});
  new MutationObserver(changes => {
    if (changes.some(change => frames().includes(change.target))) watch();
  }).observe(root, {subtree:true, attributes:true, attributeFilter:["aria-hidden"]});
  document.addEventListener("visibilitychange", () => { if (document.hidden) flush(true); watch(); });
  window.addEventListener("pagehide", () => flush(true));
  window.addEventListener("blur", () => { if (!document.hasFocus()) flush(true); });
  setInterval(() => {
    for (const item of pending) {
      if (now() - item.body.start > 295) pending.delete(item);
      else submit(item);
    }
    flush(document.hidden || !document.hasFocus());
  }, 15000);
  refresh();
})();
