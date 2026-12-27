// App-owned studio shell. Each versioned module describes its own data and actions.
(() => {
  const script = document.currentScript.src;
  const byId = id => document.getElementById(id);
  const modules = new Set(["cad","statik","energie","schall"]);
  const tones = {fail:"#cc2533",pass:"#12855c",open:"#bd6900",info:"#1563c8"};
  function node(tag,text,cls) {
    const n=document.createElement(tag);
    if (text != null) n.textContent=text;
    if (cls) n.className=cls;
    return n;
  }
  function button(title,action,pressed) {
    const n=node("button",title);
    n.type="button"; n.onclick=action; n.title=title;
    if (pressed!==undefined) n.setAttribute("aria-pressed",String(pressed));
    return n;
  }
  // Owned by one project frame. Never persist data or bypass open/revision or write checks.
  function calculationCache() {
    const groups=new Map();
    function key(id,op,p) {
      // Only sort input dictionaries. Ordered geometry is significant and can be large.
      const sorted=value=>Object.fromEntries(Object.keys(value||{}).sort().map(k=>[k,value[k]]));
      const inputs=p.changes?Object.entries(sorted(p.changes)).map(([k,v])=>[k,sorted(v)]):sorted(p.fields);
      return JSON.stringify([id,op,p.model,p.version,p.element,inputs,p.elements,p.catalog,p.structuralVersion]);
    }
    return function wrap(scope,send) {
      const id=scope.id;
      const bucket=groups.get(id)||new Map();
      groups.set(id,bucket);
      function remember(op,p,data) {
        if(p.fields?.documentPreview)return; // Avoid retaining photo-rich PDF previews in the calculation cache.
        const k=key(id,op,p);
        bucket.delete(k);
        bucket.set(k,data);
        if(bucket.size>(id==="energie"?16:2))bucket.delete(bucket.keys().next().value);
      }
      function lookup(op,p) {
        return bucket.get(key(id,op,p));
      }
      async function run(op,p,signal) {
        const preview=op==="structure"||op==="acoustics"||op==="calculate";
        if(!preview||p.fields?.documentPreview||p.wallTrial||!p.model||p.model!==scope.model)return send(op,p,signal);
        const hit=lookup(op,p);
        if(hit)return hit;
        const data=await send(op,p,signal);
        if(data&&!data.pending&&!signal?.aborted&&scope.model===p.model&&(!data.model||data.model===p.model)){
          if(op!=="acoustics"||data.geometry)remember(op,p,data);
        }
        return data;
      }
      return Object.assign(run,{lookup,remember,invalidateAcoustics(){if(id==="schall")bucket.clear()}});
    };
  }
  // CAD exposes a projection fingerprint, the App a quantity ETag. Only the
  // revision number is shared. Recheck the App whenever the projection changes.
  function watchRevision(host,scope,request){
    let seen,serial=0,timer,attempt=0,checking=false,issue=null;
    const matches=(a,b)=>!!a&&!!b&&a.split("|")[0]===b.split("|")[0];
    function cancel(){
      clearTimeout(timer);
      serial++;
      checking=false;issue=null;
    }
    async function check(){
      if(!seen||host.revision()!==seen)return;
      cancel();
      const ticket=serial;
      checking=true;
      const current=()=>ticket===serial&&host.revision()===seen;
      try{
        const data=await request("revision",{});
        if(!current())return;
        if(matches(seen,data.model)){
          scope.model=data.model;
          attempt=0;
          return;
        }
        if(Number(data.model?.split("|")[0])>Number(seen.split("|")[0]))await host.pullModel?.();
        if(!current())return;
        throw Error("Projekt und Ansicht haben unterschiedliche Versionen.");
      }catch(error){
        if(!current())return;
        scope.model=null;
        issue={label:"Projektstand wird erneut geprüft",title:error.message,action:"Jetzt prüfen",retry:check};
        timer=setTimeout(check,Math.min(30000,750*2**attempt++));
      }finally{
        if(ticket===serial){checking=false;host.refresh()}
      }
    }
    return {cancel,get issue(){return issue},get checking(){return checking},
      observe(revision){
        if(seen!==revision){
          const first=seen===undefined;
          cancel();seen=revision;attempt=0;
          if(!scope.demo&&revision&&(!first||!matches(revision,scope.model)))void check();
        }
        return !scope.demo&&!checking&&matches(revision,scope.model)?scope.model:null;
      }};
  }
  function mount(host) {
    const cached=calculationCache();
    let command;
    const {app,project}=host;
    const actions=byId("vp-actions"), tools=byId("vp-tools"), panel=byId("vp-fields");
    const notice=byId("vp-announcement");
    app.querySelector(".workspace").append(tools);
    host.refresh();
    if (window.parent===window || new URLSearchParams(location.search).get("planning")!=="1") return;
    // Share module downloads while CAD loads the project. Only the active module mounts. The App can request a read-only structural snapshot.
    const imports=new Map();
    function loadModule(id) {
      if (!imports.has(id)) imports.set(id,import(new URL(id+".js?v=__PLANNING_VERSION__",script))
        .catch(error=>{imports.delete(id);throw error;}));
      return imports.get(id);
    }
    for (const id of modules) loadModule(id).catch(()=>{});
    let ready=false;
    const signalReady=()=>window.parent.postMessage({type:"vp:ready",project},"*");
    let extension, scope, mod, origin, item, model, current, page=0, busy=false, loading=0, timer, loadCase="all";
    const records=new Map();
    const dirty=()=>!!extension?.dirty() || (!extension?.handlesPositions && [...records.values()].some(r=>r.dirty));
    function announce(text,problem=false) {
      notice.textContent=text;
      notice.hidden=false;
      notice.classList.toggle("vp-problem",problem);
      clearTimeout(timer);
      timer=setTimeout(()=>notice.hidden=true,problem ? 8500 : 3500);
    }
    function send(operation,payload,signal) {
      const preview=operation==="structure" || operation==="acoustics",discipline=mod.id;
      let duration=operation==="revision"?15000:65000;
      if(discipline==="statik"){
        const settings=payload?.changes?.global;
        const iterative=(settings?.sizing??(payload?.version===0?"adaptive":"fixed"))!=="fixed" ||
          Object.values(payload?.changes||{}).some(e=>["adaptive","thickness"].includes(e?.sizing));
        duration=(settings?.analysis==="shell"?210000:100000)*(iterative?(payload?.elements?.length>=200?8:2):1)+15000;
        if(settings?.designMode==="envelope")duration=Math.max(duration,3615000);
        if(operation==="bookprogress")duration=7000;
      }
      return new Promise((resolve,reject)=>{
        let timer,port,attempt=0;
        function close(cancel=false) {
          clearTimeout(timer);
          if(cancel && preview)port?.postMessage({cancel:true});
          port?.close();
          signal?.removeEventListener("abort",abort);
        }
        function abort(){
          close(true);
          reject(new DOMException("Vorschau ersetzt","AbortError"));
        }
        function send() {
          if(signal?.aborted)return abort();
          const channel=new MessageChannel();
          port=channel.port1;
          signal?.addEventListener("abort",abort,{once:true});
          let accepted=false;
          function expired(){
            close(true);
            // Only replay an unacknowledged, read-only preview.
            if(preview && !accepted && attempt++===0)return send();
            const reason=preview ? accepted ?
              "Die Berechnung dauert zu lange. Bitte den Rechenstand prüfen und erneut versuchen." :
              "Keine Verbindung zur Projektseite. Bitte die gesamte Seite neu laden." :
              "Zeitüberschreitung. Speicherstand vor erneutem Versuch prüfen.";
            reject(new Error(reason));
          }
          timer=setTimeout(expired,preview?4000:duration);
          port.onmessage=({data})=>{
            if(port!==channel.port1)return;
            if(preview && data.accepted) {
              accepted=true;clearTimeout(timer);timer=setTimeout(expired,duration);return;
            }
            close();
            if (data.error) reject(new Error(data.error));
            else resolve(data.result);
          };
          try {
            window.parent.postMessage({type:"vp:command",project,discipline,operation,payload,ack:preview},origin,[channel.port2]);
          } catch(error) {close();reject(error);}
        }
        send();
      });
    }
    function overlays() {
      if (extension?.main() || mod.live) return;
      const markings=[];
      for (const [key,row] of records) {
        if (!row.result || row.model!==model || !model) continue;
        const target=row.item || host.resolve(key);
        if (!target) continue;
        const cases=row.result.cases?.filter(c=>loadCase==="all"||c.load_case_id===loadCase);
        markings.push({...target,color:tones[row.result.tone],
          arrows:row===current && loadCase!=="off" && cases?.some(c=>c.value>0)});
      }
      host.paint(markings);
    }
    // Do not export geometry on selection or while a local edit is pending.
    let offered=null,scheduled=null,warmTimer;
    function offer(revision,initial=false) {
      if(!ready||revision===scheduled)return;
      clearTimeout(warmTimer);
      scheduled=revision;
      if(!revision||revision===offered||mod?.id==="statik")return;
      warmTimer=setTimeout(()=>{
        if(mod?.id==="statik"||host.revision()!==revision)return;
        offered=revision;
        window.parent.postMessage({type:"vp:statik-ready",project,revision:revision.split("|")[0]},origin||"*");
      },initial?0:2500);
    }
    let observed,checking=false,watch,lastIssue;
    host.modelStatus=()=>watch?.issue||host.syncIssue?.();
    host.modelNotice=()=>{
      const issue=host.modelStatus(),box=node("div",null,"vp-heading");
      box.setAttribute("role","status");
      box.append(node("strong",issue?.label||"Modell wird geladen …"));
      if(issue?.title)box.append(node("small",issue.title));
      if(issue?.action)box.append(button(issue.action,issue.retry||host.resolveIssue));
      return box;
    };
    function sync(next,revision) {
      offer(revision);
      if (!mod || mod.id==="cad") return;
      observed=revision;
      const confirmed=watch.observe(revision);
      checking=watch.checking;
      const issue=host.modelStatus(),statusChanged=lastIssue!==issue;
      lastIssue=issue;
      extension?.sync(next,confirmed);
      panel.inert=actions.inert=busy||checking;
      if (item?.element===next?.element && confirmed===model && !statusChanged) { host.repaint(); return; }
      item=next;
      model=confirmed;
      current=item && records.get(item.element);
      if (item && !current) {
        current={version:0,model,fields:{label:item.label,floor:item.floor,...mod.defaults(item,scope,host)}};
        records.set(item.element,current);
      }
      if (current) {
        current.item=item;
        if (current.model!==model && model) {
          current.result=null;
          current.fields.confirmed="";
        }
      }
      extension?.position?.(current);
      page=0; render(); overlays();
    }
    function setBusy(value) {
      busy=value;
      app.classList.toggle("vp-busy",value);
      for (const group of [panel,tools,actions]) group.inert=value;
    }
    function invalidate(row) {
      row.dirty=true;
      if(mod.id==="statik")row.model=model;
      extension?.editPosition?.(row);
      row.result=null;
      extension?.position?.(row);
      overlays();
      updateActions();
    }
    function readyRows() {
      return [...records].filter(([,r])=>r.version && !r.dirty && r.model===model && mod.review?.(r.fields));
    }
    async function review() {
      if (busy || !model || checking || !mod.review) return;
      const rows=readyRows(), start=model;
      if (!rows.length) {announce("Keine gespeicherten und bestätigten Positionen im aktuellen Stand.",true);return;}
      setBusy(true);
      try {
        let done=0;
        for (const [element,r] of rows) {
          if (checking || start!==model || observed!==host.revision()) throw new Error("Modell während des Prüflaufs geändert.");
          announce("Prüflauf · "+(++done)+" / "+rows.length+" · "+r.fields.label);
          const data=await command("calculate",{element,version:r.version,model:start,fields:r.fields});
          if (model===start && !checking) r.result=mod.result(data);
        }
        page=-1;
        announce("Prüflauf abgeschlossen · "+done+" bestätigte Positionen");
      } catch(error) {announce(error.message,true);}
      finally {setBusy(false);render();overlays();}
    }
    function updateActions() {
      actions.replaceChildren(node("strong",mod.title));
      extension?.toolbar();
      const compatible=current && model && current.model===model;
      if (!extension?.flush) {
        const save=button(dirty()?"Speichern *":"Speichern",()=>run("save"));
        save.disabled=!scope.edit || !compatible || (!current.dirty && current.version>0);
        actions.append(save);
      }
      if (!mod.live) {
        const calculate=button(mod.calculate,()=>run("calculate"));
        calculate.className="vp-main";
        calculate.disabled=!compatible;
        actions.append(calculate);
      }
      if (mod.review) {
        const all=button("Alle prüfen",review);
        all.title="Alle bestätigten, gespeicherten Positionen dieses Modellstands berechnen";
        all.disabled=!model || !readyRows().length;
        actions.append(all);
      }
      for (const [action,title] of mod.exports || []) {
        const exportButton=button(title,()=>run(action));
        exportButton.disabled=!compatible || !scope.edit || !current.result || current.dirty || !current.version;
        if (exportButton.disabled) exportButton.title="Zuerst Position speichern und berechnen";
        actions.append(exportButton);
      }
      if (mod.exports && current?.result?.cases) {
        const select=node("select");
        select.setAttribute("aria-label","Lastfall im Modell");
        for (const [id,label] of [["all","Alle Lasten"],...current.result.cases.map(c=>[c.load_case_id,c.load_case_id+" · "+c.value.toLocaleString("de-DE")+" "+c.unit]),["off","Pfeile aus"]]) {
          select.add(new Option(label,id));
        }
        select.value=loadCase;
        select.onchange=()=>{loadCase=select.value;overlays();};
        actions.append(select);
      }
    }
    function inputs(group) {
      const wrapper=node("div",null,"vp-controls");
      for (const [key,label,unit,,scale=1] of group.fields) {
        const row=node("label",label), select=Array.isArray(unit);
        const control=node(select?"select":"input");
        control.name=key;
        if (select) {
          control.add(new Option("Auswählen …",""));
          for (const choice of unit) {
            const [value,name]=Array.isArray(choice)?choice:[choice,choice];
            control.add(new Option(name,value));
          }
        } else {
          control.type=unit==="text" ? "text" : "number";
          control.maxLength=120;
          control.step="any";
          if (unit!=="text") control.min="0";
        }
        const raw=current.fields[key]??"";
        control.value=scale!==1 && raw!=="" ? raw/scale : raw;
        control.disabled=!scope.edit;
        control.oninput=()=>{
          current.fields[key]=control.type==="number"&&control.value!==""?control.valueAsNumber*scale:control.value;
          const rebuild=mod.change?.(current.fields,key,scope,panel);
          if (key!=="confirmed" && panel.querySelector("[name=confirmed]")) panel.querySelector("[name=confirmed]").value=current.fields.confirmed || "";
          invalidate(current);
          if (rebuild) render();
        };
        row.append(control);
        if (!select && unit!=="text") row.append(node("small",unit));
        wrapper.append(row);
      }
      return wrapper;
    }
    function render() {
      if (!mod || mod.id==="cad") return;
      if (extension?.main()) {extension.render();return;}
      updateActions();
      const tabs=mod.tabs.map((title,i)=>button(title,()=>{page=i;render();},i===page));
      const positions=button("Positionen",()=>{page=-1;render();},page===-1);
      panel.replaceChildren();
      if (extension?.rail) extension.rail(current,page,tabs,positions);
      else tools.replaceChildren(...tabs,button("Fokus",host.focus),positions);
      const position=node("div",null,"vp-heading");
      position.append(node("strong",item?.label || "Bauteil auswählen"),node("small",
        [scope.name,item?.floor,scope.demo?"":model?"Stand "+model.split("|")[0]:"Abgleich offen",scope.edit?"":"Lesezugriff"].filter(Boolean).join(" · ")));
      panel.append(position);
      if (!item || page===-1) {
        if (host.hasModel?.()!==false)
          panel.append(node("p","Im 3D-Modell oder in der Objektliste ein Bauteil auswählen."));
        if (mod.legend) panel.append(node("p",mod.legend));
        const saved=[...records].filter(([,r])=>r.version||r.dirty);
        if (saved.length) panel.append(node("h3","Positionen"));
        for (const [element,row] of saved) {
          const status=row.dirty?"Entwurf":row.model!==model?"Veraltet":row.result?.title||"Eingaben";
          const jump=button(row.fields.label+" · "+row.fields.floor+" · "+status,()=>{
            if (row===current) {page=0;render();} else host.locate(element);
          });
          panel.append(jump);
        }
        return;
      }
      if (!model) panel.append(node("p","Der aktuelle CAD-Stand ist noch nicht mit Core abgeglichen.","vp-warning"));
      else if (current.model!==model) {
        panel.append(node("p","Modell geändert. Zuordnung, Geometrie und Fachwerte vor Verwendung erneut prüfen.","vp-warning"));
        if (scope.edit) panel.append(button("Eingaben als Entwurf übernehmen",()=>{
          current.model=model;
          current.fields.floor=item.floor;
          invalidate(current);render();
        }));
        return;
      }
      const groups=mod.groups(current.fields,scope);
      if (page<groups.length) {
        if (!page) {
          extension?.summary?.(panel,current);
          panel.append(inputs({fields:[["label","Position","text"]]}));
        }
        panel.append(node("p",groups[page].note),inputs(groups[page]));
        if (page+1<groups.length) panel.append(button("Weiter · "+mod.tabs[page+1],()=>{page++;render();}));
      } else {
        const result=current.result;
        if (!result) {panel.append(node("p","Für diesen Stand liegt kein Ergebnis vor."));return;}
        const heading=node("h3",result.title);
        heading.style.color=tones[result.tone];
        panel.append(heading,node("strong",result.headline,"vp-headline"),node("p",result.note));
        const values=node("dl");
        for (const [label,text] of result.rows) values.append(node("dt",label),node("dd",text));
        panel.append(values);
        if (result.cases) panel.append(node("small","Lastpfeile schematisch · PDF und SAF nach Speichern verfügbar."));
        for (const [label,text] of result.details || []) {
          const detail=node("details");
          detail.append(node("summary",label),node("p",text));panel.append(detail);
        }
        const change=mod.transfer?.(current.fields,item);
        if (change && scope.edit && !current.dirty && current.version) panel.append(button(change.title,async ()=>{
          if (busy || checking || !confirm("CAD-Dicke auf "+(change.height/10).toLocaleString("de-DE")+" cm ändern? Die Berechnung wird dadurch veraltet.")) return;
          const target=item, old=model;
          setBusy(true);
          try {
            const fresh=await command("revision",{});
            if (target!==item || !old || fresh.model!==old || old!==model || host.revision()!==observed)
              throw new Error("Modellstand inzwischen geändert. Bitte erneut prüfen.");
            const saved=await host.transfer(target,change);
            if (!saved) throw new Error("Änderung nicht bestätigt. CAD-Entwurf und Verbindungsstatus prüfen.");
            announce("Dicke in CAD gespeichert. Erneute Berechnung erforderlich.");
          } catch(error) {announce(error.message,true);}
          finally {setBusy(false);host.refresh();}
        }));
      }
      panel.parentElement.scrollTop=0;
    }
    async function run(operation) {
      const row=current;
      if (busy || checking || !row || !model || observed!==host.revision() || row.model!==model) return;
      const fields={...row.fields};
      if (operation!=="save") {
        for (const [index,group] of mod.groups(fields,scope).entries()) {
          for (const [key,label,unit,optional] of group.fields) {
            const value=fields[key];
            if (optional && (value==null || value==="")) continue;
            const valid=Array.isArray(unit)?unit.some(v=>(Array.isArray(v)?v[0]:v)===value):
              unit==="text"?typeof value==="string"&&value.trim():Number.isFinite(value)&&value>=0;
            if (!valid) {
              page=index;render();announce("Bitte prüfen · "+label,true);
              panel.querySelector('[name="'+key+'"]')?.focus();return;
            }
          }
        }
      }
      if (!String(fields.label||"").trim()) {announce("Positionsname fehlt.",true);return;}
      const payload={element:row.item.element,model,version:row.version,fields};
      if (operation==="dossier") {
        const eligible=readyRows();
        const ignored=[...records.values()].filter(r=>r.version).length-eligible.length;
        if (dirty()) {announce("Offene Fachwerte zuerst speichern.",true);return;}
        if (!confirm("PDF mit "+eligible.length+" bestätigten Positionen im aktuellen Modellstand erstellen? Ausgelassene ältere oder unbestätigte Positionen · "+ignored)) return;
        payload.versions=Object.fromEntries(eligible.map(([element,r])=>[element,r.version]));
      }
      setBusy(true);
      try {
        if (operation==="save" && mod.id==="statik") payload.plan=host.plan(row.item);
        const response=operation==="calculate" && mod.local ? mod.local(fields) : await command(operation,payload);
        if (operation==="save") {
          const calculated=command.lookup("calculate",payload);
          row.version=response.version;row.dirty=false;
          extension?.savedPosition?.(row);
          if(calculated)command.remember("calculate",{...payload,version:row.version},calculated);
          extension?.position?.(row);
          announce("Fachwerte gespeichert · Version "+row.version);
        } else if (checking || model!==payload.model || observed!==host.revision()) {
          announce("Modell während der Bearbeitung geändert. Bitte erneut prüfen.",true);
        } else if (operation==="calculate") {
          row.result=mod.result(response);
          if (current===row) page=mod.tabs.length-1;
        } else {
          const url=URL.createObjectURL(new Blob([response.file]));
          const link=node("a");link.href=url;
          link.download=operation==="dossier"?"Statik-Positionen.pdf":"Statik-"+fields.label.replace(/[^\w.-]/g,"_")+(operation==="pdf"?".pdf":".xlsx");
          link.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
          const stored=["created","updated","moved","unchanged"].includes(response.storage);
          announce(stored?"Ausgabe in Projektablage gespeichert.":"Download gestartet. Projektablage nicht bestätigt.",!stored);
        }
      } catch (error) {announce(error.message,true);}
      finally {setBusy(false);render();overlays();}
    }
    async function canLeave() {
      if (busy || extension?.busy() || !host.canLeave()) {announce("Laufenden Vorgang zuerst abschließen.",true);return false;}
      if(extension?.flush) {
        try {await extension.flush();return !dirty()&&!extension?.busy();}
        catch(e){announce("Bereich bleibt geöffnet. "+e.message,true);return false;}
      }
      return !dirty() || confirm("Ungespeicherte Fachwerte verwerfen und Bereich wechseln?");
    }
    window.addEventListener("beforeunload",event=>{
      if ((dirty() && !extension?.checkpoint?.()) || busy || extension?.busy()) {event.preventDefault();event.returnValue="";}
    });
    window.addEventListener("message",async event=>{
      const {type,project:ref,context}=event.data||{},port=event.ports[0];
      if (event.source!==window.parent || ref!==project || (origin && origin!==event.origin)) return;
      if (type==="vp:request-ready" && ready) signalReady();
      if (!port) return;
      if(type==="vp:statik-input") {
        const revision=host.revision();
        const current=()=>ready&&revision&&context?.project===project&&mod?.id!=="statik"&&
          revision.split("|")[0]===context.revision&&revision===host.revision();
        try {
          if(!current()){port.postMessage({payload:null});return;}
          const [module]=await Promise.all([loadModule("statik"),host.waitForRoofs?.()]);
          port.postMessage({payload:current()?module.default.prepare(context,host.geometry()):null});
        } catch {port.postMessage({payload:null});}
        return;
      }
      if(type==="vp:statik-plan"){
        try{
          const {model,answer,changes}=context;
          const adapter=(await loadModule("statik")).default;
          if(!origin||mod?.id!=="cad"||host.revision()?.split("|")[0]!==model.split("|")[0]||
             answer.model!==model||context.project!==project)throw Error("CAD-Stand geändert.");
          const edits=adapter.planEdits(host.geometry(),answer,changes);
          if(edits.length)await host.applyStructure(edits,model);
          announce(edits.length?edits.length+" CAD-Positionen aus der Statik übernommen.":"CAD und Statik abgeglichen.");
          port.postMessage({ok:true});
        }catch(e){announce("Statikentwurf gesichert. "+e.message,true);port.postMessage({ok:false});}
        return;
      }
      if (type==="vp:leave") {port.postMessage({ok:await canLeave()});return;}
      if (type!=="vp:activate" || !modules.has(context?.id) || context.project!==project) return;
      const run=++loading;
      try {
        const {default:next}=await loadModule(context.id);
        if (next.version!==1 || next.id!==context.id || loading!==run || busy || (extension?.flush && dirty()) || extension?.busy() || !host.canLeave()) {
          port.postMessage({ok:false});return;
        }
        const resumeTransfer=extension?.wantsTransfer?.();
        watch?.cancel();lastIssue=null;
        extension?.destroy();extension=null;
        origin=event.origin;scope=context;mod=next;
        command=cached(scope,send);
        watch=watchRevision(host,scope,command);
        observed=undefined;checking=false;panel.inert=actions.inert=false;
        notice.hidden=true;
        records.clear();current=null;item=null;model=null;page=0;loadCase="all";
        host.paint([]);
        for (const row of scope.inputs||[]) records.set(row.element,row);
        tools.hidden=actions.hidden=panel.hidden=mod.id==="cad";
        app.classList.toggle("vp-hide-site",!!mod.hideSite);
        if (mod.id==="cad"){
          mod.activate(host);
          // Resume a pending transfer even when CAD itself has not changed.
          if(resumeTransfer||!offered){offered=scheduled=null;offer(host.revision());}
        }
        else {
          host.setDiscipline(mod.id);
          extension=mod.mount?.({host,app,actions,panel,tools,scope,command,node,button,announce,records,mod,
            refresh(){render();overlays();}});
          render();
        }
        host.refresh();
        port.postMessage({ok:true});
      } catch (error) {
        announce("Fachmodul konnte nicht geladen werden.",true);
        port.postMessage({error:"Fehler beim Öffnen des Fachmoduls."});
      }
    });
    return {sync,ready(){ready=true;signalReady();offer(host.revision(),true);},
      openCad(){
        if(origin&&mod&&mod.id!=="cad")window.parent.postMessage({type:"vp:open-cad",project,discipline:mod.id},origin);
      }};
  }
  window.VPWorkspace={mount};
})();
