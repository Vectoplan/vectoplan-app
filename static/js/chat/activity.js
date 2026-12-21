// Standalone workspace adapter. Emits only a throttled pulse, never event data.
(() => {
  if (parent === window) return;
  let target = "", last = -Infinity;
  window.addEventListener("message", e => {
    if (e.source !== parent || e.data?.type !== "vp-time-watch" || e.origin === "null") return;
    const origin = new URL(e.origin);
    if (origin.hostname !== location.hostname || origin.protocol !== location.protocol) return;
    target = e.data.enabled ? e.origin : "";
  });
  const signal = event => {
    if (!target || !event.isTrusted || document.hidden ||
        (event.type === "pointermove" && !event.buttons && !document.pointerLockElement)) return;
    const now = performance.now();
    if (now - last < 1000) return;
    last = now;
    parent.postMessage({type:"vp-time-input"}, target);
  };
  for (const name of ["pointerdown","pointermove","keydown","input","wheel","touchmove"]) {
    document.addEventListener(name, signal, {capture:true, passive:true});
  }
})();
