// The OpenLayer frame draws only the background. All editing stays in the parent SVG.
const contract = "vectoplan-terrain-map.v1";

export function boundaryMapUrl(rendererUrl, projectId, location) {
  if (!rendererUrl) throw Error("Missing OpenLayer URL");
  const page = new URL(location);
  const url = new URL(rendererUrl, page);
  if (!/^https?:$/.test(url.protocol)) throw Error("Invalid OpenLayer URL");
  const loopback = ["localhost", "127.0.0.1", "[::1]"];
  if (loopback.includes(page.hostname) && loopback.includes(url.hostname)) url.hostname = page.hostname;
  url.searchParams.set("view", "boundary");
  if (/^[A-Za-z0-9_-]{1,160}$/.test(projectId || "")) url.searchParams.set("map_project_id", projectId);
  return url;
}

export function mountBoundaryMap(host, notice, retry, rendererUrl, projectId) {
  let iframe, url, timer, tick, viewport, ready;
  function flush() {
    tick = null;
    if (ready && viewport) iframe.contentWindow.postMessage(viewport, url.origin);
  }
  function stop() {
    clearTimeout(timer);
    cancelAnimationFrame(tick);
    tick = null;
    ready = false;
    window.removeEventListener("message", receive);
    iframe?.remove();
    iframe = null;
  }
  function failed() {
    stop();
    notice.textContent = "OpenFreeMap nicht verfügbar. Rasterweite 10 m.";
    retry.hidden = false;
  }
  function receive(event) {
    if (event.source !== iframe.contentWindow || event.origin !== url.origin || event.data?.contract !== contract) return;
    if (event.data.type === "unavailable") return failed();
    if (event.data.type === "viewport-ready") {
      ready = true;
      notice.textContent = "OpenFreeMap wird geladen …";
      clearTimeout(timer);
      timer = setTimeout(failed, 60000);
      flush();
    }
    if (event.data.type === "viewport-loaded" && ready && event.data.provider === "openfreemap") {
      clearTimeout(timer);
      notice.textContent = "";
    }
  }
  function start() {
    stop();
    retry.hidden = true;
    notice.textContent = "OpenFreeMap wird geladen …";
    try {
      url = boundaryMapUrl(rendererUrl, projectId, window.location.href);
    } catch { failed(); return; }
    iframe = document.createElement("iframe");
    iframe.title = "OpenFreeMap · Lageplan";
    iframe.tabIndex = -1;
    iframe.setAttribute("aria-hidden", "true");
    iframe.referrerPolicy = "strict-origin-when-cross-origin";
    iframe.src = url.href;
    window.addEventListener("message", receive);
    timer = setTimeout(failed, 20000);
    host.append(iframe);
  }
  retry.onclick = start;
  start();
  return {
    update({longitude, latitude}, z, dx, dy) {
      viewport = {contract, type:"viewport", lon:longitude, lat:latitude, z, dx, dy};
      if (ready && tick == null) tick = requestAnimationFrame(flush);
    },
    destroy() {
      stop();
      notice.textContent = "";
      retry.hidden = true;
      retry.onclick = null;
    }
  };
}
