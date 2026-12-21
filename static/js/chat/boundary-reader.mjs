// File contents stay in a disposable module worker. Return only simple outlines.
import {cleanRing} from "./boundary-geometry.mjs";
const decoder=new TextDecoder();
const units={1:.0254,2:.3048,4:.001,5:.01,6:1,7:1000,14:.1};
const point=p=>[p.x,p.y];
function outlines(){
  const rings=[],net=new Map();
  let segments=0;
  function add(points,layer="",closed=false){
    if(!points.length||points.length>499||rings.length>=256)return;
    const key=p=>p.map(x=>Math.round(x*1e5)).join(":");
    if(closed||key(points[0])===key(points.at(-1))){
      const ring=cleanRing(points);
      if(ring)rings.push({ring,layer:String(layer||"Umriss").slice(0,80)});
    }else{
      // Only chain non-branching segments on the same layer.
      for(let i=1;i<points.length;i++){
        if(++segments>40000)throw Error("Zu viele Linien. Bitte den Grenzlayer einzeln exportieren.");
        const a=points[i-1],b=points[i],ka=layer+"/"+key(a),kb=layer+"/"+key(b);
        if(ka===kb)continue;
        for(const [from,to,p] of [[ka,kb,a],[kb,ka,b]]){
          if(!net.has(from))net.set(from,{p,layer,next:new Set()});
          net.get(from).next.add(to);
        }
      }
    }
  }
  function finish(unit){
    const used=new Set();
    for(const [start,node] of net){
      if(used.has(start))continue;
      let at=start,last=null;
      const path=[];
      while(!used.has(at)&&path.length<499){
        used.add(at);
        const item=net.get(at);
        if(item.next.size!==2)break;
        path.push(item.p);
        const next=[...item.next].find(v=>v!==last);
        last=at;at=next;
        if(at===start){add(path,node.layer,true);break}
      }
    }
    if(!rings.length)throw Error("Keine geschlossene, geradlinige Grenze mit 3 bis 498 Punkten gefunden. Bitte den Grenzlayer als 2D-DXF exportieren.");
    return {rings,unit:units[unit]||0};
  }
  return {add,finish};
}
export function dxf(text){
  const out=outlines(),lines=text.replace(/^\uFEFF/,"").trimStart().split(/\r\n?|\n/);
  let group=[],type="",poly,unit,section="";
  const one=k=>group.find(g=>g[0]===k)?.[1];
  function flush(){
    if(type==="SECTION")section=one(2);
    if(type==="ENDSEC")section="";
    if(section!=="ENTITIES"||one(67)==="1")return;
    const layer=one(8),closed=!!(Number(one(70))&1);
    const curved=group.some(([k,v])=>k===42&&Number(v)!==0);
    if(type==="LINE")out.add([[+one(10),+one(20)],[+one(11),+one(21)]],layer);
    if(type==="LWPOLYLINE"&&!curved){
      const ps=[];
      for(const [k,v] of group){
        if(k===10)ps.push([+v,NaN]);
        if(k===20&&ps.length)ps.at(-1)[1]=+v;
      }
      out.add(ps,layer,closed);
    }
    if(type==="POLYLINE")poly={layer,closed,ps:[]};
    if(type==="VERTEX"&&poly){
      if(curved)poly=null;else poly.ps.push([+one(10),+one(20)]);
    }
    if(type==="SEQEND"&&poly){out.add(poly.ps,poly.layer,poly.closed);poly=null}
  }
  for(let i=0;i<lines.length-1;i+=2){
    const k=Number(lines[i]),v=lines[i+1].trim();
    if(k===9&&v==="$INSUNITS")unit=Number(lines[i+3]);
    if(k===0){flush();group=[];type=v}
    else group.push([k,v]);
  }
  flush();return out.finish(unit);
}
async function dwg(buffer,binaryDxf){
  const {LibreDwg,Dwg_File_Type}=await import("../../vendor/libredwg-0.9.11/dist/libredwg-web.js");
  const reader=await LibreDwg.create(),out=outlines();
  const ptr=reader.dwg_read_data(buffer,binaryDxf?Dwg_File_Type.DXF:Dwg_File_Type.DWG);
  if(!ptr)throw Error("Die CAD-Datei konnte nicht gelesen werden.");
  try{
    const db=reader.convert(ptr);
    for(const e of db.entities){
      if(e.type==="LINE")out.add([point(e.startPoint),point(e.endPoint)],e.layer);
      if(e.vertices&&!e.vertices.some(v=>v.bulge)&&["LWPOLYLINE","POLYLINE","POLYLINE_2D","POLYLINE_3D"].includes(e.type)){
        out.add(e.vertices.map(v=>point(v.point||v)),e.layer,!!(e.flag&(e.type==="LWPOLYLINE"?512:1)));
      }
    }
    return out.finish(db.header?.INSUNITS);
  }finally{reader.dwg_free(ptr)}
}
async function unpack(data){
  const view=new DataView(data.buffer,data.byteOffset,data.length);
  const u16=i=>view.getUint16(i,true),u32=i=>view.getUint32(i,true);
  let end=data.length-22;
  while(end>=0&&end>data.length-66000&&u32(end)!==0x06054b50)end--;
  if(end<0||u32(end)!==0x06054b50)return [data];
  const pages=[];
  let budget=24*1024*1024;
  const count=u16(end+10),start=end-u32(end+12),base=start-u32(end+16);
  let at=start;
  for(let i=0;i<count&&i<1024;i++){
    if(u32(at)!==0x02014b50)throw Error("Ungültiges DWF-Archiv.");
    const len=u16(at+28),name=decoder.decode(data.subarray(at+46,at+46+len));
    const offset=base+u32(at+42),size=u32(at+20),method=u16(at+10);
    at+=46+len+u16(at+30)+u16(at+32);
    if(!/\.(?:w2d|fpage)$/i.test(name)||![0,8].includes(method))continue;
    const pos=offset+30+u16(offset+26)+u16(offset+28);
    let stream=new Blob([data.subarray(pos,pos+size)]).stream();
    if(method===8)stream=stream.pipeThrough(new DecompressionStream("deflate-raw"));
    const reader=stream.getReader(),chunks=[];
    while(true){
      const {done,value}=await reader.read();if(done)break;
      budget-=value.length;
      if(budget<0)throw Error("DWF-Zeichnung zu groß.");
      chunks.push(value);
    }
    pages.push(new Uint8Array(await new Blob(chunks).arrayBuffer()));
  }
  return pages;
}
async function dwf(bytes){
  const out=outlines();
  for(const [i,page] of (await unpack(bytes)).entries()){
    const data=decoder.decode(page),layer="DWF · Blatt "+(i+1);
    // ASCII WHIP polygon/polyline opcodes and absolute linear XPS paths.
    for(const m of data.matchAll(/(?:^|\s)([pP])\s+(\d{1,3})\s+((?:-?\d+,-?\d+\s*){3,499})/g)){
      const ps=m[3].trim().split(/\s+/).map(s=>s.split(",").map(Number));
      if(ps.length===+m[2])out.add(ps,layer,false);
    }
    for(const m of data.matchAll(/\bData\s*=\s*["']\s*(?:F[01]\s*)?M([0-9.,L +\t\r\n-]+)[zZ]\s*["']/g)){
      const coords=m[1].trim().split(/[,L\s]+/).map(Number);
      if(coords.length%2===0)out.add(coords.flatMap((x,k)=>k%2?[]:[[x,-coords[k+1]]]),layer,true);
    }
  }
  return out.finish();
}
export async function readBoundary(buffer,ext){
  const bytes=new Uint8Array(buffer);
  if(ext==="dwf"||ext==="dwfx")return dwf(bytes);
  if(ext==="dxf"&&!decoder.decode(bytes.subarray(0,22)).startsWith("AutoCAD Binary DXF"))return dxf(decoder.decode(bytes));
  if(ext==="dwg"||ext==="dxf")return dwg(buffer,ext==="dxf");
  throw Error("DXF, DWG oder DWF auswählen.");
}
if(typeof WorkerGlobalScope!=="undefined"&&self instanceof WorkerGlobalScope){
  self.onmessage=async({data})=>{
    try{postMessage(await readBoundary(data.buffer,data.ext))}
    catch(error){postMessage({error:error.message||"Bitte eine 2D-DXF verwenden."})}
  };
}
