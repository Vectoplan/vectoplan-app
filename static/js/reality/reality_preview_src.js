import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';

// Owner: this project preview. One in-flight load, cancelled on replacement;
// rendering is event-driven, without an independent animation loop or worker.
const config=JSON.parse(document.getElementById('reality-config').textContent);
const canvas=document.getElementById('model-canvas'),stage=document.getElementById('stage');
const status=document.getElementById('status'),select=document.getElementById('variant');
const renderer=new THREE.WebGLRenderer({canvas,antialias:true});
renderer.setPixelRatio(Math.min(devicePixelRatio,1.5));
renderer.outputColorSpace=THREE.SRGBColorSpace;
const scene=new THREE.Scene();scene.background=new THREE.Color('#dce7ef');
const camera=new THREE.PerspectiveCamera(61,1,.03,1000);
const controls=new OrbitControls(camera,canvas);controls.enableDamping=false;controls.maxDistance=400;controls.minDistance=.08;
const loader=new GLTFLoader();
let object=null,requestId=0,abortController=null,disposed=false,wire=false,current=null,baselineVisible=true;
function render(){if(!disposed)renderer.render(scene,camera);}
function resize(){const w=stage.clientWidth,h=stage.clientHeight;renderer.setSize(w,h,false);camera.aspect=w/Math.max(h,1);camera.updateProjectionMatrix();render();}
const observer=new ResizeObserver(resize);observer.observe(stage);controls.addEventListener('change',render);
function release(root){if(!root)return;const textures=new Set(),materials=new Set(),geometries=new Set();root.traverse(item=>{
  if(item.geometry)geometries.add(item.geometry);
  for(const material of [item.material].flat().filter(Boolean)){materials.add(material);for(const value of Object.values(material))if(value?.isTexture)textures.add(value);}
});textures.forEach(texture=>{texture.image?.close?.();texture.dispose();});materials.forEach(m=>m.dispose());geometries.forEach(g=>g.dispose());}
function overview(){if(!object)return;const box=new THREE.Box3().setFromObject(object),center=box.getCenter(new THREE.Vector3()),size=box.getSize(new THREE.Vector3());
  const distance=Math.max(size.x,size.y,size.z)*1.35;camera.position.copy(center).add(new THREE.Vector3(distance,.65*distance,distance));controls.target.copy(center);controls.update();render();}
function facade(){if(!current?.camera){overview();return;}camera.position.fromArray(current.camera.position);controls.target.fromArray(current.camera.target);camera.up.set(0,1,0);controls.update();render();}
function validateBinary(raw){if(raw.byteLength>48*1024*1024)throw Error('Modell überschreitet das Ansichtsbudget.');
  const view=new DataView(raw);if(raw.byteLength<28||view.getUint32(0,true)!==0x46546c67||view.getUint32(8,true)!==raw.byteLength)throw Error('Ungültiges GLB.');
  const length=view.getUint32(12,true);if(length>2*1024*1024||20+length>raw.byteLength)throw Error('Ungültiger GLB-Kopf.');
  const document=JSON.parse(new TextDecoder().decode(new Uint8Array(raw,20,length)));
  if((document.images?.length||0)>12||(document.nodes?.length||0)>128)throw Error('Modell überschreitet das Ansichtsbudget.');
  if([...(document.images||[]),...(document.buffers||[])].some(x=>x.uri))throw Error('Diese Ansicht benötigt ein vollständig eingebettetes GLB.');
}
async function load(){const id=++requestId;abortController?.abort();abortController=new AbortController();
  current=config.variants.find(item=>item.id===select.value);document.getElementById('note').textContent=current.note;
  if(object){scene.remove(object);release(object);object=null;render();}
  const url=`/ui/project/${encodeURIComponent(config.projectId)}/reality/models/${encodeURIComponent(current.id)}.glb`;
  const download=document.getElementById('download');download.href=url;download.download=current.id+'.glb';
  status.textContent='Modell wird geladen…';
  try{const response=await fetch(url,{signal:abortController.signal,credentials:'same-origin'});if(!response.ok)throw Error(`Modellabruf fehlgeschlagen (${response.status}).`);
    const raw=await response.arrayBuffer();validateBinary(raw);if(id!==requestId||disposed)return;
    const gltf=await loader.parseAsync(raw,'');
    if(id!==requestId||disposed){release(gltf.scene);return;}
    object=gltf.scene;scene.add(object);wire=false;baselineVisible=true;
    object.traverse(item=>{if(item.isPoints){item.material.size=.08;item.material.sizeAttenuation=true;}});
    facade();let triangles=0,points=0;object.traverse(item=>{if(item.isMesh)triangles+=(item.geometry.index?.count||item.geometry.attributes.position.count)/3;if(item.isPoints)points+=item.geometry.attributes.position.count;});
    status.textContent=`${current.label} · ${Math.round(points||triangles).toLocaleString('de-DE')} ${points?'Punkte':'Dreiecke'}`;render();
  }catch(error){if(error.name!=='AbortError'&&id===requestId)status.textContent=error.message;}
}
select.addEventListener('change',load);document.getElementById('facade').addEventListener('click',facade);document.getElementById('overview').addEventListener('click',overview);
document.getElementById('wire').addEventListener('click',()=>{wire=!wire;object?.traverse(item=>{for(const material of [item.material].flat().filter(Boolean))if('wireframe' in material)material.wireframe=wire;});render();});
document.getElementById('baseline').addEventListener('click',()=>{baselineVisible=!baselineVisible;object?.traverse(item=>{if(item.name.startsWith('Unveränderte_LoD2')||item.name.startsWith('Unveränderte LoD2')||item.name.startsWith('LoD2-Referenz'))item.visible=baselineVisible;});render();});
canvas.addEventListener('keydown',event=>{const key=event.key.toLowerCase();if(!['w','a','s','d','q','e'].includes(key))return;event.preventDefault();
  const forward=camera.getWorldDirection(new THREE.Vector3()),right=new THREE.Vector3().crossVectors(forward,camera.up).normalize();
  const step=event.shiftKey?1:.2,delta=new THREE.Vector3();
  if(key==='w')delta.copy(forward);if(key==='s')delta.copy(forward).negate();if(key==='a')delta.copy(right).negate();if(key==='d')delta.copy(right);
  if(key==='q')delta.set(0,-1,0);if(key==='e')delta.set(0,1,0);delta.multiplyScalar(step);camera.position.add(delta);controls.target.add(delta);controls.update();render();});
window.addEventListener('pagehide',()=>{disposed=true;requestId++;abortController?.abort();observer.disconnect();controls.dispose();release(object);renderer.dispose();},{once:true});
resize();load();
