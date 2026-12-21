// A presentation-only relay. Identity, project access and media never come from postMessage.
export function installMobileDeviceRelay({parents,children,context,frames}) {
  if(new URL(location.href).searchParams.get('client_source')!=='mobile'||parent===window)return;
  const origins=values=>new Set((Array.isArray(values)?values:String(values||'').split(/[\s,]+/)).flatMap(value=>{
    try {const u=new URL(value);return ['http:','https:'].includes(u.protocol)?[u.origin]:[];}catch{return [];}}));
  const allowedParents=origins(parents),allowedChildren=origins(children);allowedParents.add(location.origin);allowedChildren.add(location.origin);
  // Public localhost aliases refer to the same explicitly configured dev service.
  for(const set of [allowedParents,allowedChildren])for(const origin of [...set]){const u=new URL(origin);if(['127.0.0.1','localhost'].includes(u.hostname)){u.hostname=u.hostname==='localhost'?'127.0.0.1':'localhost';set.add(u.origin);}}
  let host=null,nonce=null,publication=null;const peers=new WeakMap();
  window.addEventListener('message',event=>{
    const m=event.data;if(!m||m.protocol!=='vectoplan-mobile-device/1')return;
    if(event.source===parent && allowedParents.has(event.origin)){
      if(m.type==='hello' && typeof m.nonce==='string' && /^[a-f0-9-]{36}$/.test(m.nonce)){
        if(nonce!==m.nonce)publication=null;
        host=event.origin;nonce=m.nonce;const ctx=context();
        parent.postMessage({protocol:m.protocol,type:'context',nonce,...ctx},host);
        for(const frame of frames())if(frame?.contentWindow && ['map','3d'].includes(frame.dataset.mode|| (frame.id==='editor-preload-frame'?'3d':ctx.mode))){
          for(const origin of allowedChildren)frame.contentWindow.postMessage({protocol:m.protocol,type:'init',nonce,mobile:true,...ctx},origin);
        }
      } else if(event.origin===host && m.nonce===nonce && m.type==='publication'){
        const ctx=context();if(m.project_public_id!==ctx.project_public_id||typeof m.revision!=='string'||m.revision.length>256)return;
        publication={protocol:m.protocol,type:'publication',nonce,project_public_id:ctx.project_public_id,revision:m.revision};
        for(const frame of frames()){const peer=frame?.contentWindow&&peers.get(frame.contentWindow);if(peer&&peer.nonce===nonce)
          frame.contentWindow.postMessage({protocol:m.protocol,type:'publication',nonce,project_public_id:ctx.project_public_id,revision:m.revision},peer.origin);}
      } else if(event.origin===host && m.nonce===nonce && m.type==='scan-preview'){
        const ctx=context();if(m.project_public_id!==ctx.project_public_id)return;
        const v=m.preview;
        if(v!==null && (!['vectoplan-world-preview/1','vectoplan-geographic-scan-candidate/1'].includes(v?.schema)||v.project_public_id!==ctx.project_public_id||!Array.isArray(v.points)||v.points.length>1600||!Array.isArray(v.colors)||v.colors.length!==v.points.length))return;
        for(const frame of frames()){const peer=frame?.contentWindow&&peers.get(frame.contentWindow);if(peer&&peer.nonce===nonce)
          frame.contentWindow.postMessage({protocol:m.protocol,type:'scan-preview',nonce,project_public_id:ctx.project_public_id,preview:v},peer.origin);}
      } else if(event.origin===host && m.nonce===nonce && m.type==='measurement'){
        const ctx=context();if(m.project_public_id!==ctx.project_public_id)return;
        for(const frame of frames()) {const peer=frame?.contentWindow&&peers.get(frame.contentWindow);if(!peer||peer.nonce!==nonce)continue;
          frame.contentWindow.postMessage({protocol:m.protocol,type:'measurement',nonce,project_public_id:ctx.project_public_id,
            sample:m.sample,follow:m.follow===true && ctx.mode==='3d',active:m.active===true},peer.origin);}
      }
      return;
    }
    if(!nonce||m.nonce!==nonce||!allowedChildren.has(event.origin))return;
    const frame=frames().find(f=>f?.contentWindow===event.source);if(!frame)return;
    if(m.type==='ready'){
      peers.set(event.source,{origin:event.origin,nonce});
      if(publication?.project_public_id===context().project_public_id)event.source.postMessage(publication,event.origin);
    }
    if(m.type==='status' && peers.get(event.source)?.origin===event.origin && host){
      parent.postMessage({protocol:m.protocol,type:'status',nonce,text:String(m.text||'').slice(0,180),kind:m.kind},host);
    }
  });
}
