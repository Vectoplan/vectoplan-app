(() => {
  "use strict";
  const root = document.querySelector("[data-times-url]");
  if (!root) return;
  const url = root.dataset.timesUrl;
  const el = key => root.querySelector("[data-time-" + key + "]");
  const form = root.querySelector("form");
  const from = el("from"), to = el("to"), add = el("add"), toggle = el("toggle");
  const table = el("entries"), download = el("export"), message = el("message");
  const date = new Intl.DateTimeFormat("sv-SE", {timeZone:"Europe/Berlin"}).format(new Date());
  form.elements.day.max = form.elements.day.defaultValue = date;
  const duration = s => [Math.floor(s/3600), Math.floor(s/60)%60, s%60].map(n => String(n).padStart(2,"0")).join(":");
  const display = (key, text) => {
    const node = document.querySelector("[data-time-" + key + "]");
    if (node) node.textContent = text;
  };
  const report = text => { message.textContent = text; message.hidden = !text; };
  const send = async (target, method, data) => {
    const response = await fetch(target, {method, cache:"no-store", headers:{"Content-Type":"application/json"},
      body:data ? JSON.stringify(data) : undefined});
    const result = await response.json().catch(() => null);
    if (!response.ok || !result) throw new Error(result?.message || "Stundenliste nicht verfügbar.");
    return result;
  };
  let rows = [], sequence = 0, editing = null, requestId;
  function show() {
    const invalid = from.value && to.value && from.value > to.value;
    const visible = rows.filter(r => (!from.value || r.date >= from.value) && (!to.value || r.date <= to.value));
    const total = visible.reduce((n,r) => n + r.seconds, 0);
    const auto = visible.reduce((n,r) => n + (r.auto ? r.seconds : 0), 0);
    display("total", duration(total) + " h");
    display("breakdown", duration(auto) + " aktiv · " + duration(total - auto) + " manuell");
    display("sum", "Summe " + duration(total) + " h");
    el("reset").hidden = !from.value && !to.value;
    download.href = url + ".csv?" + new URLSearchParams({from:from.value, to:to.value});
    download.hidden = !visible.length;
    const fragment = document.createDocumentFragment();
    for (const r of visible) {
      const row = document.createElement("tr");
      row.insertCell().textContent = r.date.split("-").reverse().join(".");
      row.insertCell().textContent = r.person;
      row.insertCell().textContent = r.note || r.area;
      row.insertCell().textContent = duration(r.seconds);
      const actions = row.insertCell();
      if (r.editableId) {
        const edit = document.createElement("button");
        edit.type = "button";
        edit.textContent = "Titel ändern";
        edit.onclick = () => expand(true, r);
        actions.append(edit);
      }
      if (r.removableId) {
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "vp-time-remove";
        remove.textContent = "Löschen";
        remove.onclick = async () => {
          if (!confirm("Diesen manuellen Eintrag löschen?")) return;
          remove.disabled = true;
          try {
            await send(url + "/" + r.removableId, "DELETE", {});
            await load();
          } catch (e) {report(e.message); remove.disabled = false;}
        };
        actions.append(remove);
      }
      fragment.append(row);
    }
    if (!visible.length) {
      const row = document.createElement("tr"), cell = row.insertCell();
      cell.colSpan = 5;
      cell.textContent = invalid ? "Bitte den Zeitraum prüfen." : "Für diesen Zeitraum sind noch keine Zeiten erfasst.";
      fragment.append(row);
    }
    table.replaceChildren(fragment);
  }
  async function load() {
    const id = ++sequence;
    try {
      const data = await send(url, "GET");
      if (sequence !== id) return;
      rows = data.entries;
      display("scope", data.team ? "Gesamtes Projekt" : "Meine Zeiten");
      show();
    } catch (e) {
      report(e.message);
      display("breakdown", "Stundenliste nicht verfügbar");
    }
  }
  const submit = form.querySelector("button");
  function expand(open, entry = null) {
    report("");
    editing = entry;
    requestId = null;
    form.reset();
    add.setAttribute("aria-expanded", String(open));
    add.textContent = open ? "Abbrechen" : "+ Zeit nachtragen";
    form.hidden = !open;
    form.classList.toggle("is-editing", Boolean(entry));
    for (const label of form.querySelectorAll("[data-time-new]")) {
      label.hidden = Boolean(entry);
      label.querySelector("input").disabled = Boolean(entry);
    }
    const caption = "Titel oder Beschreibung";
    el("caption").textContent = entry ? caption + " · " + entry.date.split("-").reverse().join(".") : caption;
    submit.textContent = entry ? "Speichern" : "Eintragen";
    const note = form.elements.note;
    note.placeholder = entry?.area || "Planung";
    note.value = entry?.note || "";
    if (open) note.focus();
  }
  add.onclick = () => expand(form.hidden);
  for (const field of [from, to]) field.onchange = show;
  el("reset").onclick = () => { from.value = to.value = ""; show(); };
  form.oninput = () => { requestId = null; report(""); };
  form.onsubmit = async event => {
    event.preventDefault();
    if (submit.disabled) return;
    const f = form.elements, note = f.note.value.trim();
    const minutes = Number(f.hours.value)*60 + Number(f.minutes.value);
    if (!editing && (!minutes || minutes > 1440)) return report("Bitte die Dauer prüfen.");
    submit.disabled = add.disabled = true;
    try {
      if (editing) {
        await send(url, "POST", {kind:"title", entryId:editing.editableId, note});
      } else {
        requestId ||= crypto.randomUUID();
        await send(url, "POST", {kind:"manual", date:f.day.value, minutes, note, requestId});
        if (f.day.value < from.value || (to.value && f.day.value > to.value)) from.value = to.value = "";
      }
      expand(false);
      await load();
    } catch (e) {report(e.message);}
    finally {submit.disabled = add.disabled = false;}
  };
  const host = data => window.parent.postMessage({type:"vp-time-control", ...data}, location.origin);
  window.addEventListener("message", e => {
    if (e.source !== window.parent || e.origin !== location.origin || e.data?.type !== "vp-time-status") return;
    toggle.hidden = false;
    toggle.textContent = e.data.paused ? "Fortsetzen" : "Pausieren";
    display("state", e.data.label);
    el("state").dataset.status = e.data.status;
    if (e.data.saved) load();
  });
  toggle.onclick = () => host({toggle:true});
  if (parent !== window) host({});
  else display("state", "Automatik nur in der Projektansicht");
  load();
})();
