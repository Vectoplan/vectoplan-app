import {mountBoundaryMap} from "./boundary-map.mjs";
import {area,cleanRing,localFrame,match,transform} from "./boundary-geometry.mjs";
const fmt=(x,n=1)=>x.toLocaleString("de-DE",{minimumFractionDigits:n,maximumFractionDigits:n});
const rad=Math.PI/180;
const minZoom=12, maxZoom=22, initialZoom=19;
const markup=`
  <header><div><small>PROJEKT · LAGEPLAN</small><h2 id="boundary-title">Grundstück festlegen</h2></div>
    <button type="button" data-map>Karte öffnen</button></header>
  <div class="boundary-work">
    <section class="boundary-map">
      <div class="boundary-tiles"></div>
      <svg aria-label="Grenzpunkte durch Klicken setzen, zum Verschieben ziehen"></svg>
      <div class="boundary-zoom"><button data-in aria-label="Vergrößern">+</button><button data-out aria-label="Verkleinern">−</button><button data-fit>Einpassen</button></div>
      <span class="boundary-scale"></span>
      <div class="boundary-notice"><span aria-live="polite"></span><button data-retry hidden>Erneut laden</button></div>
      <span class="boundary-credit">
        <a href="https://openfreemap.org/" target="_blank" rel="noopener">OpenFreeMap</a> ·
        <a href="https://www.openmaptiles.org/" target="_blank" rel="noopener">© OpenMapTiles</a> ·
        <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap</a>
      </span>
    </section>
    <aside>
      <div data-location hidden><h3>Projektposition</h3>
        <label>Längengrad<input name="lon" type="number" step="any"></label>
        <label>Breitengrad<input name="lat" type="number" step="any"></label>
        <button data-locate>Position anzeigen</button>
      </div>
      <h3>1 · Grobe Grenze</h3>
      <p>Mit dem Mausrad zoomen und die Karte durch Ziehen verschieben. Ecken anklicken und bei Bedarf ziehen. Die letzte Kante schließt automatisch.</p>
      <div class="boundary-actions"><button data-undo>Zurück</button><button data-clear>Neu zeichnen</button></div>
      <h3>2 · Zeichnung einpassen</h3>
      <p>Optional, auch später über „Optionen“ im CAD. Die Datei bleibt im Browser.</p>
      <button data-file>DXF, DWG oder DWF öffnen</button>
      <input type="file" accept=".dxf,.dwg,.dwf,.dwfx" hidden>
      <div data-match hidden>
        <label>Umriss<select name="ring"></select></label>
        <label>Einheit<select name="scale"><option value="0">Automatisch</option><option value="1">m</option><option value="1000">km</option><option value="0.1">dm</option><option value="0.01">cm</option><option value="0.001">mm</option><option value="0.3048">ft</option><option value="0.0254">in</option></select></label>
        <label>Drehung ± °<input name="angle" type="number" step="1" value="0"></label>
        <label>Ost ± m<input name="east" type="number" step="0.1" value="0"></label>
        <label>Nord ± m<input name="north" type="number" step="0.1" value="0"></label>
        <label data-distance hidden>Erste Kante · m<input name="length" type="number" step="any" min="0.001"></label>
        <p data-result></p>
        <label><input type="checkbox" name="confirm"> Lage und Maße geprüft</label>
        <button data-unload>Zeichnung verwerfen</button>
      </div>
      <p class="boundary-status" role="status"></p>
    </aside>
  </div>
  <footer><strong></strong><button data-cancel>Abbrechen</button><button data-save>Skizze übernehmen</button></footer>`;

export function boundaryDialog({save,goMap,rendererUrl,projectId}){
  const dialog=document.createElement("dialog");
  dialog.className="site-boundary";dialog.setAttribute("aria-labelledby","boundary-title");
  dialog.innerHTML=markup;
  document.body.append(dialog);
  const el=s=>dialog.querySelector(s),field=k=>el('[name="'+k+'"]');
  const svg=el("svg"),tiles=el(".boundary-tiles"),apply=el("[data-save]"),status=el('[role="status"]');
  let required,coordinate,frame,zoom,center,points,revision,drag,reader,busy=false;
  let rings=[],matchList=[],precise=null;
  const scale=()=>156543.03392804097*Math.cos(coordinate.latitude*rad)/2**zoom;
  const pos=([x,y])=>[(x-center[0])/scale()+svg.clientWidth/2,(center[1]-y)/scale()+svg.clientHeight/2];
  const zoomIn=el("[data-in]"),zoomOut=el("[data-out]");
  let wheelPixels=0,lastWheel=0;
  let map;
  function releaseMap(){
    map?.destroy();
    map=null;
  }
  dialog.onclose=()=>{if(!dialog.open)releaseMap()};
  function tileView(){
    zoomIn.disabled=!frame||zoom>=maxZoom;
    zoomOut.disabled=!frame||zoom<=minZoom;
    if(!frame||!dialog.open)return;
    map ||= mountBoundaryMap(tiles,el(".boundary-notice span"),el("[data-retry]"),rendererUrl,projectId);
    map.update(coordinate,zoom,center[0]/scale(),center[1]/scale());
    const [x,y]=pos([0,0]);
    tiles.style.backgroundPosition=x+"px "+y+"px";
    tiles.style.backgroundSize=10/scale()+"px "+10/scale()+"px";
    const length=[0.1,0.2,0.5,1,2,5,10,20,50,100,200,500,1000,2000].find(x=>x/scale()>54)||2000;
    el(".boundary-scale").style.width=length/scale()+"px";el(".boundary-scale").textContent=length+" m";
  }
  function fit(){
    if(!frame)return;
    const all=[...points,...(precise||[])];
    center=[0,0];zoom=initialZoom;wheelPixels=0;
    if(all.length){
      const ext=[0,1].map(k=>[Math.min(...all.map(p=>p[k])),Math.max(...all.map(p=>p[k]))]);
      center=ext.map(([a,b])=>(a+b)/2);
      while(zoom>minZoom&&all.some(p=>pos(p).some((v,i)=>v<22||v>[svg.clientWidth,svg.clientHeight][i]-22)))zoom--;
    }
    tileView();draw();
  }
  function draw(){
    const sketch=cleanRing(points);
    const chosen=matchList.find(o=>o.id===Number(field("ring").value));
    if(chosen){
      const f=chosen.fit;
      precise=transform(chosen.ring,f,+field("angle").value,+field("east").value,+field("north").value);
      el("[data-result]").textContent="Türkis · CAD-Grenze. Blau · Skizze. Maßstab "+fmt(f.scale,6)+" m je Einheit. Automatische Drehung "+fmt(f.angle/rad)+"°. Mittlere Abweichung (RMS) "+fmt(f.error,2)+" m. "+(f.ambiguous?"Mehrere Ausrichtungen möglich. ":"")+(f.discrepancy>.2?"Einheit und Maßstab prüfen. ":"")+"Lage vor Übernahme prüfen, keine Vermessung.";
    }
    const ring=precise||sketch;
    const valid=!!frame&&!!sketch&&!!ring&&Math.abs(area(ring))>=1&&ring.every(p=>frame.unproject(p).every((x,k)=>Math.abs(x)<[180,85][k]));
    apply.disabled=busy||!valid||!!dialog.querySelector("input:invalid")||!!chosen&&!field("confirm").checked;
    el("[data-undo]").disabled=!points.length||!!precise||busy;
    el("[data-file]").disabled=!sketch||busy;
    el("[data-clear]").disabled=!frame||busy;
    el("[data-match]").hidden=!chosen;
    apply.textContent=precise?"CAD-Grenze übernehmen":"Skizze übernehmen";
    el("footer strong").textContent=points.length+" Punkte"+(valid?" · "+fmt(Math.abs(area(ring)))+" m²":points.length>=3?" · Umriss prüfen":" · mindestens 3 erforderlich");
    svg.replaceChildren();
    function shape(tag,attrs){
      const node=document.createElementNS(svg.namespaceURI,tag);
      for(const [k,v] of Object.entries(attrs))node.setAttribute(k,v);
      svg.append(node);
    }
    if(!frame)return;
    const line=ps=>ps.map(p=>pos(p).join(",")).join(" ");
    const [x,y]=pos([0,0]);
    shape("path",{d:"M"+(x-8)+" "+y+"h16M"+x+" "+(y-8)+"v16",stroke:"#193c63","stroke-width":2});
    if(points.length){
      shape("polygon",{points:line(points),fill:"#307df229",stroke:"#125ed4","stroke-width":2,"stroke-dasharray":precise?"6 4":"none"});
      if(!precise)points.forEach((p,i)=>{
        const [cx,cy]=pos(p);
        shape("circle",{cx,cy,r:5,fill:"white",stroke:"#125ed4","stroke-width":2,"data-index":i});
      });
    }
    if(precise)shape("polygon",{points:line(precise),fill:"#008b7645",stroke:"#007765","stroke-width":3});
  }
  function resetImport(){
    precise=null;rings=[];matchList=[];
    field("ring").replaceChildren();field("scale").value="0";status.textContent="";
    field("length").value="";field("confirm").checked=false;
    for(const k of ["angle","north","east"])field(k).value="0";
  }
  function align(keep=false){
    const previous=field("ring").value;
    field("confirm").checked=false;
    const length=+field("length").value;
    matchList=rings.map(({ring,layer},id)=>{
      const unit=length>0?length/Math.hypot(ring[0][0]-ring[1][0],ring[0][1]-ring[1][1]):+field("scale").value;
      return {id,ring,layer,fit:match(ring,points,unit)};
    }).sort((a,b)=>a.fit.error-b.fit.error);
    field("ring").replaceChildren(...matchList.map(({layer,id,fit})=>new Option(layer+" · "+fmt(fit.error,2)+" m",id)));
    if(keep)field("ring").value=previous;
    for(const k of ["angle","north","east"])field(k).value="0";
    draw();fit();
  }
  function finishRead(){
    if(reader){reader.terminate();reader=null}
    busy=false;
  }
  async function read(file){
    if(!file||busy||!cleanRing(points))return;
    if(file.size>12*1024*1024){status.textContent="Maximal 12 MB. Bitte Grenzlayer einzeln exportieren.";return}
    busy=true;status.textContent="Zeichnung wird gelesen …";draw();
    try{
      const worker=reader=new Worker(new URL("./boundary-reader.mjs",import.meta.url),{type:"module"});
      const buffer=await file.arrayBuffer();
      const result=await new Promise((resolve,reject)=>{
        const timer=setTimeout(()=>reject(Error("Zeitlimit überschritten. Bitte Grenzlayer einzeln exportieren.")),20000);
        worker.onmessage=({data})=>{clearTimeout(timer);if(data.error)reject(Error(data.error));else resolve(data)};
        worker.onerror=()=>{clearTimeout(timer);reject(Error("Datei nicht lesbar. Bitte als 2D-DXF exportieren."))};
        worker.postMessage({ext:file.name.split(".").at(-1).toLowerCase(),buffer},[buffer]);
      });
      if(reader!==worker)return;
      resetImport();rings=result.rings;
      field("scale").value=String(result.unit);
      el("[data-distance]").hidden=!!result.unit;
      status.textContent=result.unit?"":"Dateieinheit unbekannt. Bitte die vorgeschlagene Skalierung prüfen.";
      align();
    }catch(error){status.textContent=error.message}
    finally{finishRead();draw()}
  }
  svg.onpointerdown=e=>{
    if(!frame||busy||e.button!==0||drag)return;
    svg.setPointerCapture(e.pointerId);
    drag={x:e.clientX,y:e.clientY,index:e.target.dataset.index,center};
  };
  svg.onpointermove=e=>{
    if(!drag)return;
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
    if(!drag.moved&&Math.hypot(dx,dy)<4)return;
    drag.moved=true;
    if(drag.index!==undefined)points[drag.index]=cursor(e);
    else {center=[drag.center[0]-dx*scale(),drag.center[1]+dy*scale()];tileView()}
    draw();
  };
  function cursor(e){
    const rect=svg.getBoundingClientRect();
    return [center[0]+(e.clientX-rect.x-rect.width/2)*scale(),center[1]-(e.clientY-rect.y-rect.height/2)*scale()];
  }
  svg.onpointerup=e=>{
    if(drag&&!precise&&!drag.moved&&drag.index===undefined&&points.length<498)points.push(cursor(e));
    drag=null;draw();
  };
  svg.onpointercancel=()=>{drag=null};
  function zoomBy(step,anchor=center){
    if(!frame||busy||drag)return;
    const next=Math.max(minZoom,Math.min(maxZoom,zoom+step));
    if(next===zoom)return;
    // Keep the same ground point under the pointer. The sketch stays in metres.
    center=center.map((v,i)=>anchor[i]+(v-anchor[i])*2**(zoom-next));
    zoom=next;
    tileView();draw();
  }
  svg.addEventListener("wheel",e=>{
    if(!frame||!e.deltaY)return;
    e.preventDefault();
    if(busy||drag)return;
    // Accumulate small trackpad deltas, but never skip several levels in one notch.
    const dy=e.deltaY*(e.deltaMode===1?20:e.deltaMode===2?svg.clientHeight:1);
    if(e.timeStamp-lastWheel>200||dy*wheelPixels<0)wheelPixels=0;
    lastWheel=e.timeStamp;
    wheelPixels+=dy;
    if(Math.abs(wheelPixels)<48)return;
    zoomBy(-Math.sign(wheelPixels),cursor(e));
    wheelPixels=0;
  },{passive:false});
  zoomIn.onclick=()=>zoomBy(1);
  zoomOut.onclick=()=>zoomBy(-1);
  el("[data-fit]").onclick=fit;
  el("[data-undo]").onclick=()=>{points.pop();draw()};
  el("[data-clear]").onclick=()=>{points=[];resetImport();draw()};
  el("[data-unload]").onclick=()=>{resetImport();fit()};
  const file=el("[type=file]");
  el("[data-file]").onclick=()=>file.click();
  file.onchange=()=>{void read(file.files[0]);file.value=""};
  field("scale").onchange=()=>{field("length").value="";align(true)};
  field("length").onchange=()=>{field("scale").value="0";align(true)};
  field("confirm").onchange=draw;
  field("ring").onchange=()=>{field("length").value="";align(true)};
  for(const name of ["angle","east","north"])field(name).oninput=()=>{field("confirm").checked=false;draw()};
  el("[data-locate]").onclick=()=>{
    const longitude=field("lon").valueAsNumber,latitude=field("lat").valueAsNumber;
    if(!(Math.abs(longitude)<180&&Math.abs(latitude)<85&&Math.max(Math.abs(longitude),Math.abs(latitude))>=.01)){
      status.textContent="Projektposition in Dezimalgrad angeben.";return;
    }
    coordinate={longitude,latitude};frame=localFrame(coordinate);el("[data-location]").hidden=true;fit();
  };
  apply.onclick=async()=>{
    if(apply.disabled)return;
    busy=true;draw();
    try{
      const polygon=cleanRing(precise||points).map(frame.unproject);
      polygon.push(polygon[0]);
      const parcel={parcelId:"site:boundary",datasetId:"vectoplan-sketch",
        geometry:{type:"Polygon",coordinates:[polygon]},
        properties:{source:precise?"cad":"sketch",sketch:points.map(frame.unproject)}};
      await save(parcel,coordinate,revision);
      dialog.close();
    }catch(error){status.textContent=error.message}
    finally{busy=false;draw()}
  };
  el("[data-cancel]").onclick=()=>{if(!busy&&!required)dialog.close()};
  function leave(){
    if(busy)return;
    dialog.close();goMap();
  }
  el("[data-map]").onclick=leave;
  dialog.oncancel=e=>{if(required||busy){e.preventDefault();leave()}};
  const observer=new ResizeObserver(()=>{if(dialog.open){tileView();draw()}});
  observer.observe(svg);
  return {
    close:()=>{if(!busy)dialog.close()},
    open(selection){
      if(dialog.open)return;
      revision=selection.revision;required=!selection.parcels.length;
      el("[data-cancel]").hidden=required;
      coordinate=selection.projectCoordinate;
      frame=coordinate?localFrame(coordinate):null;
      resetImport();drag=null;
      const parcel=selection.parcels[0];
      points=frame&&parcel?(parcel.properties?.sketch||parcel.geometry.coordinates[0].slice(0,-1)).map(frame.project):[];
      if(frame&&parcel?.properties?.source==="cad")precise=parcel.geometry.coordinates[0].slice(0,-1).map(frame.project);
      el("[data-location]").hidden=!!frame;
      if(precise)status.textContent="Aktuelle CAD-Grenze in Türkis. Erneut importieren oder Skizze neu zeichnen.";
      releaseMap();
      if(!frame)el(".boundary-scale").textContent="";
      dialog.showModal();fit();draw();
    }
  };
}
