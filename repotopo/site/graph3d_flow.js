/* Presentation-only signals along static references in the existing 3D graph. */
(function(root,factory){
 const api=factory();
 if(typeof module==='object'&&module.exports)module.exports=api;
 else root.RepoTopo3DFlow=api;
})(typeof globalThis==='object'?globalThis:this,function(){
 'use strict';
 const TYPES=['use','entry','cycle'];
 const COLORS={use:'#e1d7f0',entry:'#8eeaff',cycle:'#ff8198'};
 const id=x=>String(x&&typeof x==='object'?x.id:x);
 function hash(s){let h=2166136261;for(let i=0;i<s.length;i++)h=Math.imul(h^s.charCodeAt(i),16777619);return h>>>0;}
 function select(links,nodeCount){
  // Each selected edge receives one pulse, never an unbounded allocation.
  const budget=Math.min(180,Math.max(12,Math.ceil(nodeCount*.4)));
  const ranked=links.filter(l=>TYPES.includes(l.type)).map(l=>{
   const key=id(l.source)+'>'+id(l.target)+':'+l.type;return {l,key,rank:hash(key)};
  });
  ranked.sort((a,b)=>a.rank-b.rank||(a.key<b.key?-1:a.key>b.key?1:0));
  return new Set(ranked.slice(0,budget).map(x=>x.l));
 }
 function speed(l){
  const a=l.source,b=l.target;
  const length=a&&b&&Math.hypot(a.x-b.x,a.y-b.y,a.z-b.z);
  // Similar world-space speed on different edge lengths, and finite on
  // coincident/unsettled nodes. ForceGraph advances a ratio each frame.
  return Number.isFinite(length)&&length>0?Math.max(.0022,Math.min(.014,1.05/length)):.0045;
 }
 function count(l,eligible,enabled,reduced){return enabled&&!reduced&&eligible.has(l)?1:0;}
 function shape(source,type){
  // Reuse the vendored renderer's own Three.js constructors. The non-sphere
  // type makes its particle engine orient the local +Z head toward motion.
  const geo=new source.geometry.constructor(1,16,12);
  const pos=geo.attributes.position,rgba=new Float32Array(pos.count*4);
  for(let i=0;i<pos.count;i++){
   const t=Math.max(0,Math.min(1,(pos.getZ(i)+1)/2));
   const width=.18+.82*Math.pow(t,.8);
   pos.setXYZ(i,pos.getX(i)*width*1.35,pos.getY(i)*width*1.35,-5.7+6.9*t);
   const light=.45+.55*t,o=i*4;
   rgba[o]=light;rgba[o+1]=light;rgba[o+2]=light;
   rgba[o+3]=.015+.985*Math.pow(t,1.7);
  }
  pos.needsUpdate=true;
  geo.setAttribute('color',new pos.constructor(rgba,4));
  geo.computeVertexNormals();geo.computeBoundingSphere();
  geo.type='RepoTopoSignalGeometry';
  const mat=source.material.clone();mat.color.set(COLORS[type]||COLORS.use);
  mat.vertexColors=true;mat.transparent=true;mat.depthWrite=false;mat.opacity=.96;
  if(mat.emissive)mat.emissive.set('#15101c');
  const obj=new source.constructor(geo,mat);
  return obj;
 }
 return {TYPES,COLORS,select,speed,count,shape};
});
