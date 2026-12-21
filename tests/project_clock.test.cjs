const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const script = name => fs.readFileSync(require.resolve("../static/js/chat/" + name + ".js"), "utf8");

function workspaceClock() {
  let time = 0, tick, changed;
  const posted = [], listeners = {}, storage = new Map();
  const addEventListener = (name, handler) => { listeners[name] = handler; };
  const state = {};
  const frame = {
    contentWindow:{postMessage(data) {
      if (data.type === "vp-time-status") Object.assign(state, data);
    }}, classList:{contains:() => true}, getAttribute:() => "false",
  };
  const root = {dataset:{projectPublicId:"a", persistent:"true", workspaceMode:"2d"}, addEventListener};
  const document = {
    addEventListener, hasFocus:() => true, hidden:false, getElementById:id => id === "viewer-frame" ? frame : null,
    querySelector:selector => selector.startsWith("main") ? root : null,
  };
  vm.runInNewContext(script("project_clock"), {
    document, window:{addEventListener}, URL, location:new URL("http://localhost:8103"),
    Date:{now:() => time*1000}, setInterval:fn => { tick = fn; },
    sessionStorage:{setItem:(k,v) => storage.set(k,v), getItem:k => storage.get(k)},
    MutationObserver:class {constructor(fn){changed ??= fn;} observe(){}},
    fetch:async (url, request) => {
      posted.push({url, ...JSON.parse(request.body)});
      return {ok:true, headers:{get:() => "application/json"}};
    },
  });
  return {
    document, posted, state,
    change:props => {Object.assign(root.dataset, props); changed();},
    pulse:(t, origin="http://localhost:8104", source=frame.contentWindow) => {
      time = t;
      listeners.message({origin, source, data:{type:"vp-time-input"}});
    },
    pause:t => {
      time = t;
      listeners.message({origin:"http://localhost:8103", source:frame.contentWindow,
        data:{type:"vp-time-control",toggle:true}});
    },
    tick:t => { time = t; tick(); },
  };
}

test("clock needs the focused project frame and stops only after 60 minutes without input", () => {
  const ui = workspaceClock();
  ui.pulse(1, "https://example.org");
  ui.pulse(2, undefined, {});
  ui.document.hidden = true;
  ui.pulse(3);
  ui.document.hidden = false;
  ui.tick(10);
  assert.equal(ui.posted.length, 0);
  ui.pulse(12);
  for (let t = 27; t < 3612; t += 15) ui.tick(t);
  ui.tick(3611);
  assert.equal(ui.state.status, "running");
  ui.tick(3626);
  ui.tick(3641);
  assert.equal(ui.posted.at(-1).end, 3612);
  assert.equal(ui.posted.reduce((sum,r) => sum + r.end-r.start,0), 3600);
  assert.equal(ui.state.status, "ready");
});

test("input extends the hour across workspace changes and leaving the project stops it", () => {
  const ui = workspaceClock();
  ui.pulse(0);
  for (let t = 15; t <= 3525; t += 15) ui.tick(t);
  ui.change({workspaceMode:"lv"});
  ui.tick(3540);
  ui.pulse(3545);
  for (let t = 3555; t <= 7155; t += 15) ui.tick(t);
  assert.equal(ui.posted.at(-1).end, 7145);
  assert.equal(ui.posted.at(-1).workspace, "lv");
  assert.equal(ui.posted.reduce((sum,r) => sum + r.end-r.start,0), 7145);
  ui.pulse(7200);
  ui.change({projectPublicId:"b"});
  ui.tick(7215);
  assert.equal(ui.state.status,"ready");
  assert.equal(ui.posted.at(-1).end,7145);
});

test("the rail no longer has a pause icon", () => {
  const shell = fs.readFileSync(require.resolve("../templates/chat_viewer.html"), "utf8");
  assert.doesNotMatch(shell, /data-project-clock/);
  assert.match(shell, /project_clock\.js/);
});

test("pause persists per project and completed time stays with the original project", () => {
  const ui = workspaceClock();
  ui.pulse(1);
  ui.pause(6);
  ui.change({workspaceMode:"map"});
  ui.pulse(10);
  ui.tick(25);
  ui.change({projectPublicId:"b"});
  ui.pulse(30);
  ui.tick(45);
  ui.change({projectPublicId:"a"});
  ui.pulse(60);
  ui.tick(75);
  assert.equal(ui.state.status, "paused");
  assert.deepEqual(ui.posted.map(r => [r.url, r.workspace, r.end-r.start]), [
    ["/v1/projects/a/times","2d",5], ["/v1/projects/b/times","map",15],
  ]);
});

test("adapter sends only a throttled input signal to the watching parent", () => {
  let time = 0;
  const events = {}, sent = [];
  const parent = {postMessage:(data,target) => sent.push([Object.keys(data),data.type,target])};
  const addEventListener = (name, fn) => {events[name] = fn;};
  vm.runInNewContext(script("activity"), {window:{addEventListener}, parent, document:{addEventListener},
    location:new URL("http://localhost:8104"), URL, performance:{now:() => time}});
  const watch = enabled => events.message({source:parent, origin:"http://localhost:8103",
    data:{type:"vp-time-watch", enabled}});
  const key = () => events.keydown({isTrusted:true, key:"A"});
  key();
  watch(true);
  events.keydown({isTrusted:false});
  events.pointermove({type:"pointermove",isTrusted:true, buttons:0});
  assert.equal(sent.length,0);
  key();
  time=500;
  key();
  time=2000;
  watch(false);
  key();
  assert.deepEqual(sent, [[["type"], "vp-time-input", "http://localhost:8103"]]);
});
