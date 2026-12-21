// Only served on temporary GET responses. Keep signed URLs unchanged.
(() => {
  const delays = [3, 5, 10, 15, 20, 20];
  const attempt = history.state?.workspaceAttempt || 0;
  if (!Number.isInteger(attempt) || !delays[attempt]) return;
  const link = document.querySelector("main a");
  if (link) link.insertAdjacentText("afterend", " · Automatische Prüfung in " + delays[attempt] + " Sekunden");
  setTimeout(() => {
    history.replaceState({...history.state, workspaceAttempt: attempt + 1}, "");
    location.reload();
  }, delays[attempt] * 1000);
})();
