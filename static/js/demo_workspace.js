// Each document owns one in-memory CAD workspace. Switching tabs keeps its frame alive.
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const {cad, guest, mode, slug, name} = document.body.dataset;
  const frame = $("model");
  const url = new URL(cad + "/cad", location.href);
  url.search = new URLSearchParams({guest:1, sample:1, planning:1,
    design:slug === "demo_pavillon" ? "pavillon" : "1", view:"2d"});
  const tabs = [...document.querySelectorAll("body>nav [data-tab]")];
  const modules = {"2d":"cad","3d":"cad",structural_calculation:"statik",
    energy_calculation:"energie",sound_protection_calculation:"schall"};
  let active, ready = false, previous, port, timer;
  const state = new Map();
  function note(message) {
    $("status").textContent = message || "";
    $("status").hidden = !message;
  }
  function report() {
    window.parent.postMessage({type:"vectoplan:project:changed",
      detail:{projectPublicId:slug,workspace:active}}, "*");
  }
  function activate() {
    const id = modules[active];
    if (!id || !ready) return;
    if (previous === id && id === "cad") {
      frame.contentWindow.postMessage({type:"vp:demo-view",view:active},url.origin);
      return;
    }
    const fields = state.get(id) || {version:0,model:null,changes:{},stamps:{},draftVersion:0};
    state.set(id, fields);
    const context = {project:"",id,name,demo:true,
      edit:true,model:"0|",book:fields,inputs:[]};
    const channel = new MessageChannel();
    port = channel.port1;
    port.onmessage = ({data}) => {
      clearTimeout(timer);
      note(data.ok ? "" : "Bitte die aktuelle Bearbeitung abschließen und den Bereich erneut öffnen.");
      if (data.ok && id === "cad")
        frame.contentWindow.postMessage({type:"vp:demo-view",view:active},url.origin);
      if (data.ok) previous = id;
      channel.port1.close();
    };
    timer = setTimeout(()=>note("Fachbereich nicht verfügbar. Bitte erneut öffnen."),15000);
    frame.contentWindow.postMessage({type:"vp:activate",project:"",context},url.origin,[channel.port2]);
  }
  function show(key) {
    if (!tabs.some(b=>b.dataset.tab === key)) key = "2d";
    active = key;
    port?.close();
    clearTimeout(timer);
    note("");
    tabs.forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.tab === key)));
    document.querySelectorAll("main>iframe, main>section").forEach(el => {el.hidden = true});
    if (modules[key]) {
      frame.hidden = false;
      if (!frame.hasAttribute("src")) frame.src = url.href;
      if (ready) activate();
      else {
        note("Modell wird geladen …");
        timer = setTimeout(()=>note("Modell nicht verfügbar. Bitte neu laden."),30000);
      }
    } else if (key === "map" || key === "lv" || key === "mail") {
      if (!$(key)) {
        const panel = document.createElement("iframe");
        panel.id = key;
        panel.title = {map:"Karte",lv:"Leistungsverzeichnis",mail:"Projektpost"}[key];
        panel.src = key === "mail" ? "/ui/demo/" + encodeURIComponent(slug) + "/mail" :
          "/ui/project/" + encodeURIComponent(guest) + "/" + key;
        document.querySelector("main").append(panel);
      }
      $(key).hidden = false;
    } else $(key).hidden = false;
    report();
  }
  window.addEventListener("message",async event => {
    const {type,operation,discipline,payload} = event.data || {};
    if (event.source === window.parent && type === "vectoplan:platform:request-project") return report();
    if (event.source !== frame.contentWindow || event.origin !== url.origin) return;
    const reply = event.ports[0];
    if (type === "vp:demo-model" && reply) {
      if (slug === "demo_pavillon") return reply.postMessage({model:null});
      try {
        const response = await fetch("/ui/demo/" + encodeURIComponent(slug) + "/model",
          {cache:"no-store",redirect:"error"});
        if (!response.ok) throw Error();
        reply.postMessage(await response.json());
      } catch {
        clearTimeout(timer);
        note("Dieses Modell ist nicht mehr verfügbar. Bitte die Seite neu laden.");
        reply.postMessage({error:true});
      }
    }
    if (type === "vp:ready" && !ready) {
      ready = true;
      clearTimeout(timer);
      note("");
      activate();
    }
    if (type === "vp:command" && reply) {
      // No owner credentials, delivery, production calculations or persistence.
      const book = state.get(discipline);
      if (operation === "revision") return reply.postMessage({result:{model:"0|",version:book?.version||0}});
      if (operation === "bookread" && book) return reply.postMessage({result:book});
      if (operation === "assemblylist") return reply.postMessage({result:{items:[]}});
      if (operation === "bookdraft" && book) {
        book.draft = payload;
        return reply.postMessage({result:{version:++book.draftVersion}});
      }
      if (operation === "energycosts") return reply.postMessage({result:{documents:[]}});
      if (operation === "energyrates") return reply.postMessage({result:{rates:[]}});
      reply.postMessage({error:"Diese Funktion ist im Demoprojekt nicht verfügbar."});
    }
  });
  tabs.forEach(b=>b.onclick=()=>show(b.dataset.tab));
  document.querySelector("[data-go]").onclick=()=>show("2d");
  const sidebar = document.querySelector("[data-vp-project-sidebar]");
  const toggle = sidebar.querySelector("[data-project-sidebar-toggle]");
  function collapse(value) {
    sidebar.classList.toggle("is-collapsed", value);
    sidebar.classList.toggle("is-expanded", !value);
    sidebar.dataset.projectSidebarCollapsed = String(value);
    toggle.setAttribute("aria-expanded", String(!value));
    toggle.title = value ? toggle.dataset.labelCollapsed : toggle.dataset.labelExpanded;
    toggle.setAttribute("aria-label", toggle.title);
  }
  collapse(sidebar.classList.contains("is-collapsed"));
  toggle.onclick = () => {
    const collapsed = !sidebar.classList.contains("is-collapsed");
    collapse(collapsed);
    try { localStorage.setItem(sidebar.dataset.projectSidebarStorageKey, JSON.stringify({collapsed})); } catch {}
  };
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && sidebar.contains(event.target)) collapse(true);
  });
  function item(list,text) {
    const li = document.createElement("li"), remove = document.createElement("button");
    li.textContent = text;
    remove.textContent = "Entfernen";
    remove.onclick = ()=>li.remove();
    li.append(remove);
    $(list).prepend(li);
    return li;
  }
  $("upload").onchange = e => {
    for (const file of e.target.files) {
      const row = item("documents",file.name+" · "+Math.ceil(file.size/1024)+" KB");
      const save = document.createElement("button");
      save.textContent = "Herunterladen";
      save.onclick = () => {
        const link = document.createElement("a");
        link.href = URL.createObjectURL(file);
        link.download = file.name;
        link.click();
        setTimeout(()=>URL.revokeObjectURL(link.href),5000);
      };
      row.append(save);
    }
    e.target.value = "";
  };
  show(mode);
})();
