const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const code=fs.readFileSync(require.resolve("../static/js/chat/planning-bridge.js"),"utf8");

function fixture(options={}){
  const mounts=[],requests=[],errors=[],messages=[],bodies=[];
  const frame={contentWindow:{postMessage(data,origin,ports){
    messages.push({type:data.type,id:data.context?.id,origin});
    if(data.type==="vp:request-ready")return;
    if(data.type==="vp:statik-input"){
      ports[0].postMessage({payload:{model:data.context.model,version:0,changes:{},elements:[{id:"floor"}]}});
      return;
    }
    if(frame.waitOn===data.context?.id && frame.waitOn){
      frame.resume=()=>ports[0].postMessage({ok:true});
      return;
    }
    ports[0].postMessage({ok:frame.canLeave!==false});
  }}};
  const window={addEventListener:(_,fn)=>window.receive=fn};
  vm.runInNewContext(code,{window,URL,URLSearchParams,MessageChannel,AbortController,setTimeout(fn,ms){return setTimeout(fn,ms).unref()},clearTimeout,
    location:new URL("https://app.test/project=a"),
    async fetch(path,init) {
      bodies.push(JSON.parse(init.body));
      requests.push(path);
      return {ok:true,json:async()=>({project:"a",model:"2|xyz",book:{version:0,changes:{}},inputs:[],edit:true})};
    }});
  const navigate=window.VPPlanning({frame:()=>frame,projectId:()=>"a",
    resolveCad:()=>"https://cad.test/cad?core_project_id=c&project_public_id=a#cad_access=rw.fake",
    load:url=>mounts.push(url),status:text=>errors.push(text),allowed:()=>true,...options});
  function message(data,extra={}){
    return window.receive({source:frame.contentWindow,origin:"https://cad.test",ports:[],data:{project:"a",...data},...extra});
  }
  return {navigate,message,mounts,requests,errors,messages,frame,bodies};
}

test("CAD renewal is bound to the active frame, same origin, project and permission",async()=>{
  const initial="https://cad.test/cad?core_project_id=c&project_public_id=a#cad_access=rw.old";
  let url=initial;
  const t=fixture({resolveCad:()=>url});
  await t.navigate("2d");
  await t.message({type:"vp:ready"});
  const replies=[],ports=[{postMessage:data=>replies.push(data)}];
  const renew={type:"vp:renew-cad"};
  await t.message(renew,{ports,source:{}});
  await t.message(renew,{ports,origin:"https://other.example"});
  assert.equal(replies.length,0);
  for(url of [initial.replace("=c&","=d&"),initial.replace("cad.test","other.test"),
    initial.replace("rw.","ro."),initial.replace("=a#","=b#")]){
    await t.message(renew,{ports});
    assert.equal(replies.at(-1).access,undefined);
  }
  url=initial.replace(".old",".new")+"&cad_publication=publication";
  await t.message(renew,{ports});
  assert.equal(replies.at(-1).access,"rw.new");
  assert.equal(replies.at(-1).publication,"publication");
});

test("only the active discipline of the current project can open CAD",async()=>{
  let opened=0;
  const t=fixture({openCad:()=>opened++});
  await t.navigate("structural_calculation");
  await t.message({type:"vp:ready"});
  const request={type:"vp:open-cad",discipline:"statik"};
  await t.message({...request,project:"other"});
  await t.message(request,{origin:"https://other.example"});
  await t.message({...request,discipline:"schall"});
  assert.equal(opened,0);
  await t.message(request);
  assert.equal(opened,1);
});

test("structural preview waits for activation on the other port and gets an acknowledgement",async()=>{
  const t=fixture(),replies=[];
  await t.navigate("2d");
  await t.message({type:"vp:ready"});
  t.frame.waitOn="statik";
  const opening=t.navigate("structural_calculation");
  for(let i=0;i<50&&!t.frame.resume;i++)await new Promise(r=>setTimeout(r,2));
  assert.ok(t.frame.resume);
  const pending=t.message({type:"vp:command",operation:"structure",ack:true,discipline:"statik",payload:{}},
    {ports:[{postMessage:data=>replies.push(data)}]});
  assert.equal(t.requests.length,1);
  t.frame.resume();
  await Promise.all([opening,pending]);
  assert.equal(t.requests.at(-1),"/ui/project/a/planning/statik/structure");
  assert.equal(replies[0].accepted,true);
  assert.equal(replies[1].result.project,"a");
});

test("a stale or unknown action gets a response without a request",async()=>{
  const t=fixture(),replies=[];
  await t.navigate("2d");
  await t.message({type:"vp:ready"});
  for(const [discipline,operation] of [["statik","structure"],["cad","unknown"]]){
    await t.message({type:"vp:command",operation,discipline},{ports:[{postMessage:data=>replies.push(data)}]});
  }
  assert.equal(t.requests.length,0);
  assert.equal(replies.length,2);
  assert.ok(replies.every(r=>r.error));
});

test("all four disciplines share the signed project window and respect a blocked switch",async()=>{
  const t=fixture();
  await t.navigate("2d");
  await t.message({type:"vp:ready"});
  t.frame.canLeave=false;
  assert.equal(await t.navigate("structural_calculation"),false);
  assert.equal(t.requests.length,0);
  t.frame.canLeave=true;
  for (const mode of ["structural_calculation","energy_calculation","sound_protection_calculation","2d"]) await t.navigate(mode);
  assert.equal(t.mounts.length,1);
  assert.equal(new URL(t.mounts[0]).hash,"#cad_access=rw.fake");
  assert.deepEqual(t.messages.filter(m=>m.id).map(m=>m.id),["cad","statik","energie","schall","cad"]);
  assert.ok(t.messages.every(m=>m.origin==="https://cad.test"));
  assert.deepEqual(t.errors,[]);
});

test("the project assembly catalog uses the active discipline in each workspace",async()=>{
  const t=fixture(),ports=[{postMessage(){}}];
  await t.navigate("2d");
  await t.message({type:"vp:ready"});
  for(const [mode,discipline] of [["2d","cad"],["structural_calculation","statik"],
    ["energy_calculation","energie"],["sound_protection_calculation","schall"]]){
    await t.navigate(mode);
    for(const operation of ["assemblylist","assemblysave"]){
      await t.message({type:"vp:command",operation,discipline,payload:{}},{ports});
      assert.equal(t.requests.at(-1),"/ui/project/a/planning/"+discipline+"/"+operation);
    }
  }
});

test("project commands require the exact frame, origin, project and active discipline",async()=>{
  const t=fixture();
  await t.navigate("structural_calculation");
  await t.message({type:"vp:ready"});
  const save={type:"vp:command",operation:"save",discipline:"statik",payload:{}};
  const ports=[{postMessage(){}}];
  for (const extra of [{source:{}},{origin:"https://wrong.test"}]) await t.message(save,{...extra,ports});
  for (const data of [{project:"b"},{discipline:"energie"},{operation:"unknown"}]) await t.message({...save,...data},{ports});
  assert.deepEqual(t.requests,["/ui/project/a/planning/statik/open"]);
  await t.message(save,{ports});
  assert.equal(t.requests.at(-1),"/ui/project/a/planning/statik/save");
});

test("3D preloads CAD only with access and reuses a signed workspace even when ready arrived early",async()=>{
  const warm=[];
  const t=fixture({preload:url=>warm.push(url)});
  await t.navigate("3d");
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(warm.length,1);
  assert.equal(new URL(warm[0]).searchParams.get("view"),"3d");
  assert.equal(t.requests.length,0);
  await t.message({type:"vp:ready"});
  await t.navigate("energy_calculation");
  assert.equal(t.messages[0].type,"vp:request-ready");
  await Promise.all([t.message({type:"vp:ready"}),t.message({type:"vp:ready"})]);
  await t.navigate("2d");
  await t.navigate("3d");
  await t.navigate("2d");
  await t.message({type:"vp:ready"});
  assert.deepEqual(t.messages.filter(m=>m.id).map(m=>m.id),["energie","cad","cad"]);
  assert.equal(t.mounts.length,0);
  assert.equal(warm.length,1);
  const denied=fixture({preload:url=>warm.push(url),allowed:mode=>mode!=="2d"});
  await denied.navigate("3d");
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(warm.length,1);
});

test("warm discipline changes keep the current workspace visible",async()=>{
  const visible=[],t=fixture({loading:id=>{if(id)visible.push(id)}});
  await t.navigate("2d");
  await t.message({type:"vp:ready"});
  for(const mode of ["structural_calculation","energy_calculation","sound_protection_calculation","2d"])
    await t.navigate(mode);
  assert.deepEqual(visible,["cad"]);
  assert.equal(t.requests.filter(url=>url.endsWith("/open")).length,3);
});


test("project overview precomputes only for the current authorized CAD snapshot",async()=>{
  const ready={type:"vp:statik-ready",revision:"2"};
  const t=fixture({preload:()=>true});
  await t.navigate("project");
  await new Promise(resolve=>setImmediate(resolve));
  await t.message(ready,{source:{}});
  await t.message(ready,{origin:"https://other.test"});
  await t.message({...ready,project:"other"});
  assert.equal(t.requests.length,0);
  await t.message({...ready,revision:"1"});
  assert.equal(t.messages.length,0);
  await Promise.all([t.message(ready),t.message(ready)]);
  assert.deepEqual(t.requests.map(r=>r.split("/").pop()),["open","open","structure"]);
  assert.deepEqual(t.bodies.at(-1),{model:"2|xyz",version:0,changes:{},elements:[{id:"floor"}],background:true});
  assert.equal(t.messages[0].type,"vp:statik-input");
  await t.navigate("structural_calculation");
  await t.message(ready);
  assert.equal(t.requests.length,4);
  const denied=fixture({preload:()=>true,allowed:id=>id!=="structural_calculation"});
  await denied.navigate("3d");
  await new Promise(resolve=>setImmediate(resolve));
  await denied.message(ready);
  assert.equal(denied.requests.length,0);
});


test("switching to CAD during preparation retains the same frame and preview",async()=>{
  const t=fixture({preload:()=>true});
  await t.navigate("project");
  await new Promise(resolve=>setImmediate(resolve));
  const send=t.frame.contentWindow.postMessage;
  let resume;
  t.frame.contentWindow.postMessage=(data,origin,ports)=>{
    if(data.type==="vp:statik-input")resume=()=>send(data,origin,ports);
    else send(data,origin,ports);
  };
  const pending=t.message({type:"vp:statik-ready",revision:"2"});
  await new Promise(resolve=>setImmediate(resolve));
  await t.navigate("2d");
  resume();
  await pending;
  assert.equal(t.bodies.at(-1).background,true);
});
