const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const code=fs.readFileSync(require.resolve("../static/planning/workspace.js"),"utf8");
const {calculationCache}=vm.runInNewContext(
  code.replace("window.VPWorkspace={mount};","window.VPWorkspace={mount,calculationCache};")+"window.VPWorkspace;",
  {window:{},document:{currentScript:{src:"workspace.js"}}});

test("preview reuse is local to the frame, revision, inputs and discipline",async()=>{
  const wrap=calculationCache();
  for(const [id,op] of [["statik","structure"],["schall","acoustics"],["energie","calculate"]]){
    let count=0;
    const send=async()=>({run:++count,geometry:{hash:"wall"}});
    const scope={id,model:"1|a"},p={model:scope.model,version:1};
    if(id==="energie")Object.assign(p,{element:"A",fields:{x:1,y:2}});
    else p.changes={global:{x:1,y:2}};
    const first=await wrap(scope,send)(op,p);
    const run=wrap({...scope},send);
    const ordered=id==="energie"?{fields:{y:2,x:1}}:{changes:{global:{y:2,x:1}}};
    assert.equal(await run(op,{...p,...ordered}),first);
    assert.equal(count,1);
    assert.equal((await run(op,{...p,version:2})).run,2);
    const change=id==="energie"?{fields:{x:2,y:2}}:{changes:{global:{x:2,y:2}}};
    assert.equal((await run(op,{...p,...change})).run,3);
    const next=wrap({id,model:"2|b"},send);
    assert.equal((await next(op,{...p,model:"2|b"})).run,4);
    assert.equal((await calculationCache()(scope,send)(op,p)).run,5);
    await run("save",p);await run("save",p);
    assert.equal(count,7);
  }
});

test("cancelled, failed and incomplete acoustic responses cannot replace a full preview",async()=>{
  let n=0;
  const p={model:"1",version:2,changes:{}};
  const run=calculationCache()({id:"schall",model:p.model},async()=>{
    n++;
    if(n===1)throw new Error("offline");
    if(n===2)return {model:p.model};
    return {model:p.model,geometry:{hash:"g"}};
  });
  await assert.rejects(run("acoustics",p),/offline/);
  await run("acoustics",p);
  await run("acoustics",p,{aborted:true});
  assert.equal(run.lookup("acoustics",p),undefined);
  const x=await run("acoustics",p);
  assert.equal(n,4);
  assert.equal(await run("acoustics",{...p,known:"g"}),x);
});


test("CAD offers only committed snapshots and coalesces rapid saves without a mounted module",()=>{
  const signals=[],timers=new Map();
  let tick=0,revision="102|first";
  const window={parent:{postMessage:m=>signals.push(m)},addEventListener(){}};
  const document={currentScript:{src:"https://cad.test/workspace.js"},getElementById:()=>({})};
  vm.runInNewContext(code.replace("for (const id of modules) loadModule(id).catch(()=>{});",""),
    {window,document,URLSearchParams,location:{search:"?planning=1"},
      setTimeout(fn,delay){timers.set(++tick,{fn,delay});return tick;},clearTimeout:id=>timers.delete(id)});
  const workspace=window.VPWorkspace.mount({app:{querySelector:()=>({append(){}})},refresh(){},
    project:"abc",revision:()=>revision});
  function flush(delay){
    assert.equal(timers.size,1);
    const [job]=timers.values();
    assert.equal(job.delay,delay);
    timers.clear();job.fn();
  }
  workspace.ready();
  flush(0);
  workspace.sync({id:"selection"},revision);
  assert.equal(timers.size,0);
  workspace.sync(null,revision="103|second");
  workspace.sync(null,revision=null);
  assert.equal(timers.size,0);
  workspace.sync(null,revision="104|third");
  workspace.sync(null,revision="105|fourth");
  flush(2500);
  assert.deepEqual(signals.filter(m=>m.type==="vp:statik-ready").map(m=>m.revision),["102","105"]);
});
