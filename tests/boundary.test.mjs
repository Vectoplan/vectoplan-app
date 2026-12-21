import test from "node:test";
import assert from "node:assert/strict";
import {area,cleanRing,localFrame,match,transform} from "../static/js/chat/boundary-geometry.mjs";
import {readBoundary,dxf} from "../static/js/chat/boundary-reader.mjs";

const ring=[[0,0],[39,0],[39,17],[12,17],[8,25],[0,20]];
const distance=(p,q)=>Math.hypot(p[0]-q[0],p[1]-q[1]);
test("align a shifted, reversed and rotated survey without changing measured lengths",()=>{
  const cad=ring.map(([x,y])=>[5000000-y*1000,3400000+x*1000]).reverse();
  cad.push(cad.shift(),cad.shift());
  const fit=match(cad,ring,.001);
  const placed=transform(cad,fit);
  assert.ok(fit.error<.06, String(fit.error));
  for(const p of placed)assert.ok(ring.some(q=>distance(p,q)<.08));
  assert.ok(Math.abs(Math.abs(area(placed))-area(ring))<1e-5);
  const rough=ring.map(([x,y])=>[x*.8,y*1.1]);
  assert.ok(Math.abs(Math.abs(area(transform(cad,match(cad,rough,.001))))-area(ring))<1e-5);
});
test("mark ambiguous survey placement and reject intersections",()=>{
  const square=[[0,0],[60,0],[60,60],[0,60]];
  assert.equal(match(square,square).ambiguous,true);
  assert.equal(cleanRing([[0,0],[6,0],[2,4],[4,-1]]),null);
  assert.equal(cleanRing([[0,0],[1,1],[2,2]]),null);
  assert.deepEqual(cleanRing([...square,square[0]]),square);
});
test("project coordinates survive a map round trip",()=>{
  const frame=localFrame({longitude:13.408,latitude:52.52});
  for(const p of ring)assert.ok(distance(frame.project(frame.unproject(p)),p)<1e-7);
});
test("assemble DXF lines only on matching layers and respect INSUNITS",()=>{
  const start="0 SECTION 2 HEADER 9 $INSUNITS 70 4 0 ENDSEC 0 SECTION 2 ENTITIES ";
  const input=ring.map(([x,y],i)=>{
    const [u,v]=ring[(i+1)%ring.length];
    return ["0 LINE 8 Parcel 10",x,20,y,11,u,21,v].join(" ");
  }).join(" ");
  const fixture=(start+input+" 0 ENDSEC 0 EOF").replaceAll(" ","\r\n");
  const parsed=dxf(fixture);
  assert.equal(parsed.unit,.001);
  assert.deepEqual(parsed.rings[0].ring,ring);
  assert.throws(()=>dxf(fixture.replace("Parcel","Other")),/geschlossene/);
});
test("read old closed DXF and uncompressed WHIP paths",async()=>{
  const data="0 SECTION 2 ENTITIES 0 POLYLINE 70 1 0 VERTEX 10 0 20 0 0 VERTEX 10 40 20 0 0 VERTEX 10 20 20 20 0 SEQEND 0 ENDSEC 0 EOF";
  assert.equal(area(dxf(data.replaceAll(" ","\n")).rings[0].ring),400);
  const dwf=new TextEncoder().encode("(DWF V00.55)\nP 4 0,0 40,0 20,20 0,0\n");
  assert.equal(area((await readBoundary(dwf.buffer,"dwf")).rings[0].ring),400);
});
