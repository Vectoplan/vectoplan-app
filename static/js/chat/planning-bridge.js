// The App keeps the authenticated session and only delegates a narrow command set.
(() => {
  const modes = new Map([["2d","cad"], ["structural_calculation","statik"],
    ["energy_calculation","energie"], ["sound_protection_calculation","schall"]]);
  const actions = new Set(["revision","save","calculate","pdf","saf","dossier","structure","bookprogress","bookdraft","acoustics","schallqs","energycosts","energyrates","bookread","booksave","bookpdf"]);
  actions.add("assemblylist");
  actions.add("assemblysave");
  async function request(project, discipline, operation, payload = {}, signal) {
    const response = await fetch("/ui/project/" + encodeURIComponent(project) + "/planning/" + discipline + "/" + operation, {
      method:"POST", credentials:"same-origin", cache:"no-store", redirect:"error",signal,
      headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload)
    });
    if (!response.ok) {
      const problem = await response.json().catch(() => ({}));
      throw new Error(problem.message || problem.error?.message || "Fachbereich nicht verfügbar (" + response.status + ").");
    }
    if (operation === "pdf" || operation === "saf" || operation === "dossier" || operation === "bookpdf") {
      return {file:await response.arrayBuffer(), storage:response.headers.get("X-Vectoplan-Filecloud")};
    }
    return response.json();
  }
  window.VPPlanning = ({frame, projectId, resolveCad, load, status, allowed, preload, loading, openCad}) => {
    let active, warm, serial = 0;
    async function planningUrl(project) {
      const url = new URL(await resolveCad(),location.href);
      if (!["http:","https:"].includes(url.protocol) || !url.searchParams.has("core_project_id") ||
          url.searchParams.get("project_public_id") !== project) return null;
      url.searchParams.set("planning","1");
      return url;
    }
    function prepare(project) {
      if (warm?.project===project && warm.frame===frame()) return;
      const task={project,frame:frame()};
      warm=task;
      task.url=planningUrl(project).then(url=>{
        if (!url || task!==warm || project!==projectId() || !allowed("2d")) return null;
        // Hold the model read-only until an authorized activation has arrived.
        url.searchParams.set("view","3d");
        task.origin=url.origin;
        if (!preload(url.href)) return null;
        task.frame=frame();
        return url;
      }).catch(()=>null).then(url=>{
        if (!url && warm===task) warm=null;
        return url;
      });
    }
    function send(session, type, context, wait = 10000) {
      return new Promise((resolve,reject) => {
        const channel = new MessageChannel();
        const timer = setTimeout(() => {
          channel.port1.close();
          reject(new Error("Modell antwortet nicht. Bitte Projekt neu öffnen."));
        },wait);
        channel.port1.onmessage = ({data}) => {
          clearTimeout(timer);
          channel.port1.close();
          if (data.error) reject(new Error(data.error));
          else resolve(type==="vp:statik-input" ? data.payload : data.ok === true);
        };
        session.frame.contentWindow.postMessage({type,project:session.project,context}, session.origin,[channel.port2]);
      });
    }
    async function precompute(event) {
      const session=active||warm,{project,revision}=event.data;
      function current() {
        // The authorized CAD frame can move from preload to the visible CAD
        // tab while the App checks the saved revision. Keep that request alive.
        const owner=active||warm;
        return session && owner?.project===project && session.project===project && project===projectId() &&
          session.frame===owner.frame && session.frame===frame() && session.origin===event.origin &&
          owner.origin===event.origin && session.frame?.contentWindow===event.source &&
          owner.context?.id!=="statik" && allowed("2d") && allowed("structural_calculation");
      }
      if(!current()||!/^\d+$/.test(revision)||session.preparing===revision)return;
      session.preparing=revision;
      try {
        const {book,model,project:ref}=await request(project,"statik","open");
        if(!current()||ref!==project||!book||model?.split("|")[0]!==revision)return;
        const payload=await send(session,"vp:statik-input",{project,revision,book,model},60000);
        if(!current()||session.preparing!==revision||payload?.model!==model||payload.version!==book.version||
            !payload.elements?.length)return;
        const intent=book.draft?.transfer&&book.draft.model===model&&active?.context?.id==="cad";
        const answer=await request(project,"statik","structure",{model,version:book.version,changes:payload.changes,
          elements:payload.elements,background:!intent});
        if(!intent||!current()||active?.context?.id!=="cad"||answer?.model!==model)return;
        // A late response cannot overwrite a new CAD revision or another edit.
        const latest=await request(project,"statik","open");
        if(!current()||!latest.edit||latest.model!==model||latest.book.draft?.token!==book.draft.token||
            latest.book.draftVersion!==book.draftVersion||active?.context?.id!=="cad")return;
        const ok=await send(session,"vp:statik-plan",{project,model,answer,changes:payload.changes},60000);
        if(!ok||!current())return;
        const fresh=await request(project,"statik","revision");
        const delta=Number(fresh.model.split("|")[0])-Number(revision);
        if(delta!==0&&delta!==1)return;
        await request(project,"statik","bookdraft",{...book.draft,model:fresh.model,transfer:false,
          draftVersion:book.draftVersion,version:book.version,token:crypto.randomUUID()});
      } catch {
        // Optional prefetch. The explicit view still validates and reports any errors.
      } finally {
        if(session.preparing===revision)session.preparing=null;
      }
    }
    // The iframe can issue its first command before the activation reply
    // arrives on the other MessagePort. Resolve that handover first.
    async function activate(session, context, mode, wait) {
      const job=send(session,"vp:activate",context,wait).then(ok=>{
        if (!ok || session!==active || job!==session.activating) return false;
        Object.assign(session,{context,mode,ready:true});
        return true;
      });
      session.activating=job;
      try { return await job; }
      finally { if(session.activating===job)session.activating=null; }
    }
    window.addEventListener("message", async event => {
      const session = active, data = event.data;
      if(data?.type==="vp:statik-ready")return precompute(event);
      if (!session || event.origin !== session.origin || event.source !== session.frame.contentWindow ||
          frame() !== session.frame || session.project !== projectId() || data?.project !== session.project) return;
      if (data.type === "vp:open-cad") {
        if (session.ready && !session.activating && session.context.id!=="cad" &&
            data.discipline===session.context.id && allowed("2d")) openCad?.();
        return;
      }
      if (data.type === "vp:ready") {
        if (session.activating || session.ready) return;
        try {
          if (!await activate(session,session.context,session.mode,60000)) status("Fachbereich konnte nicht aktiviert werden.");
        } catch (e) { if (session === active) status(e.message); }
        return;
      }
      const port = event.ports[0];
      if(port&&data.type==="vp:renew-cad"){
        // Only the active, authorised CAD frame may renew its existing grant.
        // Recheck the binding after the asynchronous embed request as well.
        const current=()=>session===active&&session.frame===frame()&&session.project===projectId()&&
          session.frame.contentWindow===event.source&&allowed("2d")&&allowed(session.mode);
        try{
          const previous=new URL(session.url);
          const url=current()&&await planningUrl(session.project);
          const access=url&&url.hash&&new URLSearchParams(url.hash.slice(1));
          const mode=new URLSearchParams(previous.hash.slice(1)).get("cad_access")?.split(".")[0];
          if(!current()||!access||url.origin!==session.origin||url.pathname!==previous.pathname||
              url.searchParams.get("core_project_id")!==previous.searchParams.get("core_project_id")||
              !mode||!access.get("cad_access")?.startsWith(mode+"."))throw Error();
          port.postMessage({access:access.get("cad_access"),publication:access.get("cad_publication")});
        }catch{port.postMessage({})}
        finally{port.close?.()}
        return;
      }
      if (!port || data.type !== "vp:command") return;
      let controller;
      try {
        if (session.activating && !await session.activating) throw Error("Fachbereich konnte nicht aktiviert werden.");
        if (session!==active || !session.ready || frame()!==session.frame || session.project!==projectId() ||
            data.discipline!==session.context.id || !allowed(session.mode) || !allowed("2d"))
          throw Error("Projekt oder Fachbereich hat gewechselt. Erneut öffnen und Zugriffsrechte prüfen.");
        if (!actions.has(data.operation)) throw Error("Diese Funktion benötigt eine aktuelle App. Bitte die Projektseite neu laden.");
        if ((data.operation==="structure" || data.operation==="acoustics") && data.ack===true) {
          controller=new AbortController();
          port.onmessage=e=>{if(e.data?.cancel)controller.abort();};
          port.postMessage({accepted:true});
        }
        const result = await request(session.project, data.discipline, data.operation, data.payload,controller?.signal);
        port.postMessage({result}, result.file ? [result.file] : []);
      } catch (error) { port.postMessage({error:error.message}); }
      finally {port.close?.();}
    });
    return async function navigate(mode) {
      const seq = ++serial, previous = active, project = projectId();
      const id = modes.get(mode);
      try {
        if (previous && previous.frame !== frame()) active = null;
        if (active?.ready && active.mode===mode && active.project===project) return active.url;
        if (active?.ready && !await send(active,"vp:leave",undefined,active.context.id==="energie"?70000:10000)) return false;
        if (seq !== serial) return false;
        if (id && !allowed("2d")) throw new Error("CAD ist für dieses Projekt nicht freigeschaltet.");
        if (!id) {
          if (preload && project && allowed("2d") && (mode==="3d" || allowed("structural_calculation"))) {
            if (active?.project===project && active.frame===frame()) {
              warm={project,frame:active.frame,origin:active.origin,url:Promise.resolve(new URL(active.url))};
            } else prepare(project);
          } else warm=null;
          active = null;
          return null;
        }
        const reuse=warm?.project===project && warm.frame===frame() ? warm : null;
        if (!(active?.project===project && active.ready) && !reuse) loading?.(id);
        const [scope, target]=await Promise.all([
          id === "cad" ? {project} : request(project,id,"open"),
          active?.project===project && active.ready ? null :
            reuse ? reuse.url.then(url=>url || planningUrl(project)) : planningUrl(project)
        ]);
        if (scope.project !== project) throw new Error("Projektzuordnung prüfen.");
        const context = {...scope,id};
        if (seq !== serial) return false;
        if (active?.project === project && active.ready) {
          if (!await activate(active,context,mode) || seq !== serial) return false;
          return active.url;
        }
        const url=target;
        if (!url) {
          if (id === "cad") return null;
          throw new Error("Kein freigegebenes CAD-Projekt. Bitte Projektkonfiguration prüfen.");
        }
        const warmed=reuse && reuse===warm && reuse.frame===frame();
        if (!warmed) {
          if (id !== "cad") url.searchParams.set("view","3d");
          if (!load(url.href,mode)) throw new Error("CAD konnte nicht geöffnet werden.");
        }
        warm=null;
        active = {url:url.href, project, frame:frame(), origin:url.origin, context, mode, ready:false};
        const opening=active;
        if (warmed) opening.frame.contentWindow.postMessage({type:"vp:request-ready",project},url.origin);
        setTimeout(()=>{
          if (opening===active && !opening.ready && opening.frame===frame())
            status("Modell lädt noch. Falls der Start fehlschlägt, CAD-Verbindung und Dienstversionen prüfen.");
        },30000);
        return url.href;
      } catch (error) {
        if (seq === serial) status(error.message);
        return false;
      } finally {
        if (seq===serial) loading?.(null);
      }
    };
  };
})();
