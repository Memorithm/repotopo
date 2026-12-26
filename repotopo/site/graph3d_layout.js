/* Deterministic, presentation-only layout. No inferred runtime execution. */
(function(root,factory){
 const api=factory();
 if(typeof module==='object'&&module.exports)module.exports=api;
 else root.RepoTopo3DLayout=api;
})(typeof globalThis==='object'?globalThis:this,function(){
 'use strict';
 const ORGANS=[
  {id:'language',color:'#53cfff',anchor:[-.43,.25,.40]},
  {id:'memory',color:'#cf9cff',anchor:[-.43,-.23,-.33]},
  {id:'learning',color:'#5af0b4',anchor:[.43,.25,-.35]},
  {id:'reasoning',color:'#ffd47e',anchor:[.43,.24,.40]},
  {id:'evidence',color:'#ff91ad',anchor:[.43,-.23,.37]},
  {id:'runtime',color:'#8faeff',anchor:[-.43,-.24,.38]},
  {id:'core',color:'#aab9e5',anchor:[-.43,.24,-.35]},
  {id:'other',color:'#a1d6df',anchor:[.43,-.24,-.34]}
 ];
 const isSml=repo=>typeof repo==='string'&&repo.toLowerCase()==='memorithm/sml-genius';
 function organ(n){
  const key=(String(n.crate||'')+' '+String(n.id||'')+' '+String(n.name||n.label||'')).toLowerCase();
  if(/(?:language|linguist|acoustic|dialogue|tokeniz|grammar|prosody|speech|smart.?turn|r3_reader)/.test(key))return 'language';
  if(/(?:memory|episod|retriev|q.page|ccos|sml-store|retention|recall|multisession|nir_cache)/.test(key))return 'memory';
  if(/(?:witness|proof|evidence|verif|qualification|provenance|guard|audit)/.test(key))return 'evidence';
  if(/(?:sml-tutor|sml-compose|corpus|train|learn|compose|plasticity|curriculum)/.test(key))return 'learning';
  if(/(?:sml-decision|sml-bcd|sml-rsi|reason|solver|logic|anf|causal|posit|infer)/.test(key))return 'reasoning';
  if(/(?:sml-runtime|runtime|dispatch|bridge|kernel|gpu|service|server|reader|sml-tutord)/.test(key))return 'runtime';
  if(/sml-core/.test(key))return 'core';
  return 'other';
 }
 // Use the entire report, not only visible nodes, so filters never move an organ.
 function plan(nodes){
  const centerScale=Math.max(300,Math.sqrt(Math.max(1,nodes.length))*15);
  const groups=new Map(ORGANS.map(g=>[g.id,[]])),positions=new Map();
  for(const n of nodes)groups.get(organ(n)).push(n);
  for(const g of ORGANS){
   const members=groups.get(g.id).slice().sort((a,b)=>a.id<b.id?-1:a.id>b.id?1:0);
   const spread=Math.min(.21,.045+Math.cbrt(members.length)*.028);
   for(let i=0;i<members.length;i++){
    const count=members.length, v=1-2*(i+.5)/count;
    const theta=i*Math.PI*(3-Math.sqrt(5)), radial=Math.cbrt((i+.5)/count)*spread;
    const cross=Math.sqrt(Math.max(0,1-v*v));
    const xyz=[g.anchor[0]+radial*.88*cross*Math.cos(theta),
               g.anchor[1]+radial*v,
               g.anchor[2]+radial*1.1*cross*Math.sin(theta)];
    positions.set(members[i].id,{x:xyz[0]*centerScale,y:xyz[1]*centerScale,z:xyz[2]*centerScale,organ:g.id});
   }
  }
  return {scale:centerScale,positions};
 }
 // Fixed allocation, independent of edge order. Only real static imports/entry
 // references animate; suggestions and cycles never look like successful flow.
 function flowEligible(links,max=200){
  const keys=links.filter(l=>l.type==='use'||l.type==='entry').map(l=>({l,key:String(l.source.id||l.source)+'>'+String(l.target.id||l.target)}));
  keys.sort((a,b)=>{
   // Spread animation over graph instead of biasing the first crate.
   const h=s=>{let v=2166136261;for(let i=0;i<s.length;i++)v=Math.imul(v^s.charCodeAt(i),16777619);return v>>>0;};
   return h(a.key)-h(b.key)||(a.key<b.key?-1:a.key>b.key?1:0);
  });
  return new Set(keys.slice(0,Math.max(0,max)).map(x=>x.l));
 }
 // Position morph of a library sphere, supplying a brain-inspired silhouette
 // without any external mesh or claim of anatomical fidelity.
 function lobePoint(x,y,z,side,r){
  const u=Math.atan2(z,x),v=Math.asin(Math.max(-1,Math.min(1,y)));
  const fold=1+.040*Math.sin(13*u+2.7*Math.sin(4*v)) * Math.cos(9*v)
               +.024*Math.sin(19*v+3*u)*Math.cos(5*u);
  const lateral=x*(x*side>0?.51:.40);
  return [r*(side*.46+lateral*fold),r*(y*.72*fold+.035*(1-z*z)),r*(z*.95*fold+.04*y)];
 }
 return {isSml,organ,plan,flowEligible,lobePoint,ORGANS};
});
