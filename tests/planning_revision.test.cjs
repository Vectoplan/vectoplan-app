const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const code=fs.readFileSync(require.resolve("../static/planning/workspace.js"),"utf8");

function fixture(){
  const timers=new Map(),scope={model:"132|etag"};
  const watchRevision=vm.runInNewContext(
    code.replace("window.VPWorkspace={mount};","window.VPWorkspace={mount,watchRevision};")+"window.VPWorkspace.watchRevision;",
    {window:{},document:{currentScript:{src:"workspace.js"}},clearTimeout:key=>timers.delete(key),
      setTimeout(fn,ms){timers.set(fn,ms);return fn}});
  const t={scope,timers,revision:"132|projection",reads:0,pulls:0};
  const host={revision:()=>t.revision,pullModel(){t.pulls++;t.pull?.()},refresh:()=>t.observe()};
  const watch=watchRevision(host,scope,async op=>{
    assert.equal(op,"revision");
    t.reads++;
    return t.request();
  });
  return Object.assign(t,{watch,observe(){t.confirmed=watch.observe(t.revision);return t.confirmed},
    async retry(){const [f]=timers.keys();assert.ok(f);timers.delete(f);await f()}});
}
const settle=()=>new Promise(resolve=>setImmediate(resolve));

test("an unchanged CAD view recovers from a transient App failure without a selection change",async()=>{
  const t=fixture();
  assert.equal(t.observe(),"132|etag");
  assert.equal(t.reads,0);
  t.revision="133|x";
  t.request=()=>{throw Error("offline")};
  assert.equal(t.observe(),null);
  await settle();
  assert.equal(t.confirmed,null);
  assert.match(t.watch.issue.title,/offline/);
  assert.equal(t.timers.size,1);
  t.request=()=>({model:"133|fresh"});
  await t.retry();
  assert.equal(t.confirmed,"133|fresh");
  assert.equal(t.reads,2);
  assert.equal(t.timers.size,0);
});

test("a newer server model triggers a CAD pull and is never paired with old geometry",async()=>{
  const t=fixture();
  t.request=()=>({model:"134|new"});
  t.scope.model=null;
  assert.equal(t.observe(),null);
  await settle();
  assert.equal(t.pulls,1);
  assert.equal(t.confirmed,null);
  t.pull=()=>t.revision="134|fresh";
  await t.retry();
  await settle();
  assert.equal(t.confirmed,"134|new");
  assert.equal(t.timers.size,0);
});

test("only the latest request may confirm the revision, including A to B to A",async()=>{
  const t=fixture(),waiting=[];
  t.request=()=>new Promise(resolve=>waiting.push(resolve));
  t.scope.model=null;
  for(const revision of ["132|projection","133|new","132|projection"]){
    t.revision=revision;
    assert.equal(t.observe(),null);
  }
  waiting[2]({model:"132|current"});
  await settle();
  waiting[0]({model:"132|old"});
  waiting[1]({model:"133|other"});
  await settle();
  assert.equal(t.confirmed,"132|current");
  assert.equal(t.scope.model,"132|current");
});

test("pending changes and switching disciplines cancel outstanding revision retries",async()=>{
  const t=fixture();
  t.request=()=>({model:"131|stale"});
  t.scope.model=null;
  t.observe();
  await settle();
  assert.equal(t.timers.size,1);
  assert.equal(t.pulls,0);
  t.revision=null;
  assert.equal(t.observe(),null);
  assert.equal(t.timers.size,0);
  t.revision="132|projection";
  t.observe();
  await settle();
  t.watch.cancel();
  assert.equal(t.timers.size,0);
});
