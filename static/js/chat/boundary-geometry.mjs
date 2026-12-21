// Planar metres, east/north. Rings are open internally and closed for GeoJSON.
const dist=([a,b],[x,y])=>Math.hypot(a-x,b-y);
export const area=ring=>ring.reduce((sum,[x,y],i)=>{
  const [u,v]=ring[(i+1)%ring.length];return sum+x*v-y*u;
},0)/2;
export function cleanRing(points){
  const ring=[];
  for(const p of points){
    if(!Array.isArray(p)||p.length!==2||!p.every(Number.isFinite))return null;
    if(!ring.length||dist(p,ring.at(-1))>1e-7)ring.push(p);
  }
  if(ring.length>1&&dist(ring[0],ring.at(-1))<1e-7)ring.pop();
  if(ring.length<3||ring.length>498||Math.abs(area(ring))<1e-8)return null;
  const cross=([x,y],[a,b],[u,v])=>(a-x)*(v-y)-(b-y)*(u-x);
  for(let i=0;i<ring.length;i++){
    const a=ring[i],b=ring[(i+1)%ring.length];
    for(let j=i+2;j<ring.length;j++){
      if(!i&&j===ring.length-1)continue;
      const c=ring[j],d=ring[(j+1)%ring.length];
      if([0,1].some(k=>Math.min(a[k],b[k])>Math.max(c[k],d[k])||Math.min(c[k],d[k])>Math.max(a[k],b[k])))continue;
      if(cross(a,b,c)*cross(a,b,d)<=0&&cross(c,d,a)*cross(c,d,b)<=0)return null;
    }
  }
  return ring;
}
export function localFrame({longitude,latitude}){
  const dy=Math.PI*6378137/180,dx=dy*Math.cos(latitude*Math.PI/180);
  return {
    project:([lon,lat])=>[(lon-longitude)*dx,(lat-latitude)*dy],
    unproject:([x,y])=>[longitude+x/dx,latitude+y/dy]
  };
}
const center=ps=>[0,1].map(k=>ps.reduce((t,p)=>t+p[k],0)/ps.length);
const perimeter=r=>r.reduce((n,p,i)=>n+dist(p,r[(i+1)%r.length]),0);
function sample(r,n,phase=0){
  const step=perimeter(r)/n,out=[];
  let j=0,start=0,length=dist(r[0],r[1]);
  for(let i=0;i<n;i++){
    const s=(i+phase)*step;
    while(j<r.length-1&&s>start+length){
      start+=length;j++;length=dist(r[j],r[(j+1)%r.length]);
    }
    out.push([0,1].map(k=>r[j][k]+(s-start)/length*(r[(j+1)%r.length][k]-r[j][k])));
  }
  const c=center(out);
  return {c,points:out.map(([x,y])=>[x-c[0],y-c[1]])};
}
export function transform(ring,fit,angle=0,east=0,north=0){
  const t=fit.angle+angle*Math.PI/180,a=fit.scale*Math.cos(t),b=fit.scale*Math.sin(t);
  return ring.map(p=>{
    const x=p[0]-fit.from[0],y=p[1]-fit.from[1];
    return [fit.to[0]+east+a*x-b*y,fit.to[1]+north+b*x+a*y];
  });
}
// Orthogonal Procrustes on equidistant boundary samples. Cyclic start and
// vertex order may differ. Never mirror, shear or stretch survey coordinates.
export function match(ring,sketch,unit=0){
  const n=64,target=sample(sketch,n);
  const input=area(sketch)*area(ring)<0?ring.slice().reverse():ring;
  const ratio=perimeter(sketch)/perimeter(ring);
  const scale=unit||[1,.1,.01,.001,.0254,.3048].sort((a,b)=>Math.abs(Math.log(a/ratio))-Math.abs(Math.log(b/ratio)))[0];
  const solutions=[];
  function solve(source,offset){
    let dot=0,cross=0,norm=0;
    for(let i=0;i<n;i++){
      const [x,y]=source.points[i],[a,b]=target.points[(i+offset+n)%n];
      dot+=x*a+y*b;cross+=x*b-y*a;norm+=a*a+b*b+scale*scale*(x*x+y*y);
    }
    const error=Math.sqrt(Math.max(0,norm-2*scale*Math.hypot(dot,cross))/n);
    return {from:source.c,to:target.c,angle:Math.atan2(cross,dot),error,scale,offset};
  }
  const first=sample(input,n);
  for(let i=0;i<n;i++)solutions.push(solve(first,i));
  const order=(a,b)=>a.error-b.error||Math.abs(a.angle)-Math.abs(b.angle);
  const best=solutions.sort(order)[0];
  for(let j=1;j<16;j++){
    const s=sample(input,n,j/16);
    solutions.push(solve(s,best.offset),solve(s,best.offset+1));
  }
  const fit=solutions.sort(order)[0];
  fit.ambiguous=solutions.some(s=>s.error<=fit.error+.15&&Math.cos(s.angle-fit.angle)<.7);
  fit.discrepancy=Math.abs(scale/ratio-1);
  return fit;
}
