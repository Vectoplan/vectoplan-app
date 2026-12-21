import test from "node:test";
import assert from "node:assert/strict";
import {boundaryMapUrl, mountBoundaryMap} from "../static/js/chat/boundary-map.mjs";

const renderer = "http://localhost:8190/map/terrain";
const page = "http://127.0.0.1:8103/project?extra=private";
test("boundary embeds the configured OpenLayer project without forwarding page parameters", () => {
  const url = boundaryMapUrl(renderer, "prj_123", page);
  assert.equal(url.href, "http://127.0.0.1:8190/map/terrain?view=boundary&map_project_id=prj_123");
  assert.equal(boundaryMapUrl(renderer, "?other", page).searchParams.has("map_project_id"), false);
  assert.throws(() => boundaryMapUrl("javascript:void(0)", "", page));
});

test("only the correct frame receives the current view, retry retains it and closing releases the frame", t => {
  let receiver, frame;
  const messages = [];
  global.window = {location:{href:page}, addEventListener(name, fn){receiver=fn}, removeEventListener(){receiver=null}};
  global.document = {createElement:()=>({
    setAttribute(){}, remove(){frame=null},
    contentWindow:{postMessage:(data, origin)=>messages.push({data, origin})}
  })};
  global.cancelAnimationFrame = ()=>{};

  const notice={}, retry={};
  const map=mountBoundaryMap({append(el){frame=el}},notice,retry,renderer,"prj_123");
  t.after(()=>{
    map.destroy();
    delete global.window;
    delete global.document;
    delete global.cancelAnimationFrame;
  });
  map.update({longitude:13,latitude:52},18,68,-10);
  const event=(type,source=frame.contentWindow,origin="http://127.0.0.1:8190")=>receiver({
    origin,source,data:{contract:"vectoplan-terrain-map.v1",type,provider:"openfreemap"}
  });
  const first=frame.contentWindow;
  event("viewport-ready",first,"https://wrong.example");
  event("viewport-ready",{});
  assert.equal(messages.length,0);
  event("viewport-ready");
  assert.equal(messages[0].origin,"http://127.0.0.1:8190");
  assert.equal(messages[0].data.dy,-10);
  event("viewport-loaded");
  assert.equal(notice.textContent,"");
  event("unavailable");
  assert.equal(frame,null);
  assert.equal(retry.hidden,false);
  retry.onclick();
  event("viewport-ready",first);
  assert.equal(messages.length,1);
  event("viewport-ready");
  assert.deepEqual(messages[0],messages[1]);
  map.destroy();
  assert.equal(frame,null);
  assert.equal(receiver,null);
});
