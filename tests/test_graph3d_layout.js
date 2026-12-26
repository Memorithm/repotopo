'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const L=require('../repotopo/site/graph3d_layout.js');
test('brain only matches exact repository identity',()=>{
 assert.equal(L.isSml('Memorithm/SML-GENIUS'),true);
 assert.equal(L.isSml('memorithm/sml-genius'),true);
 for(const x of ['foo/SML-GENIUS','Memorithm/SML-GENIUS-fork','Memorithm/SML-GENIUS/archive','sml-genius',null])assert.equal(L.isSml(x),false);
});
test('organ assignment recognizes repository architecture, not runtime proof',()=>{
 assert.equal(L.organ({id:'sml-core::episodic_memory'}),'memory');
 assert.equal(L.organ({id:'sml-core::anf_wide'}),'reasoning');
 assert.equal(L.organ({id:'sml-tutor::foo'}),'learning');
 assert.equal(L.organ({id:'sml-core::witness'}),'evidence');
 assert.equal(L.organ({id:'sml-core::acoustic_dialogue'}),'language');
});
test('layout is stable, finite, spread and sized for a large graph',()=>{
 const nodes=Array.from({length:3000},(_,i)=>({id:'sml-core::'+i,crate:'sml-core'}));
 const a=L.plan(nodes),b=L.plan(nodes.slice().reverse());
 assert.ok(a.scale>300);assert.equal(a.positions.size,3000);
 assert.equal(new Set([...a.positions.values()].map(p=>[p.x,p.y,p.z].join(','))).size,3000);
 for(const [id,p] of a.positions){assert.deepEqual(p,b.positions.get(id));assert.ok([p.x,p.y,p.z].every(Number.isFinite));}
});
test('visual flow budget excludes suggestions and cycles, stable across ordering',()=>{
 const links=Array.from({length:1000},(_,i)=>({source:'n'+i,target:'m'+i,type:i%3===0?'suggest':i%3===1?'cycle':'use'}));
 links.push({source:{id:'b'},target:{id:'a'},type:'entry'});
 const a=L.flowEligible(links,80),b=L.flowEligible([...links].reverse(),80);
 assert.equal(a.size,80);assert.deepEqual(a,b);assert.ok([...a].every(l=>['use','entry'].includes(l.type)));
 assert.equal(L.flowEligible(links,0).size,0);
});
test('procedural lobe bounds and symmetry remain finite',()=>{
 for(const side of [-1,1])for(let i=0;i<100;i++){
  const t=i*.25,p=L.lobePoint(Math.cos(t)*.5,Math.sin(t),Math.sin(t)*.5,side,300);
  assert.ok(p.every(Number.isFinite));assert.ok(Math.abs(p[0])<310&&Math.abs(p[1])<240&&Math.abs(p[2])<310);
 }
 assert.ok(L.lobePoint(0,0,1,-1,300)[0]<0);
 assert.ok(L.lobePoint(0,0,1,1,300)[0]>0);
});

const fs=require('node:fs'),vm=require('node:vm');
const rendererSrc=fs.readFileSync(require.resolve('../repotopo/site/graph3d.js'),'utf8');
function renderer(repo, reduced=false){
 const els=new Map(),api={},objects=[],motion={matches:reduced,addEventListener(k,f){this.listener=f;}};
 const get=id=>{if(!els.has(id))els.set(id,{hidden:false,style:{},clientWidth:1000,clientHeight:650,attrs:{},
  setAttribute(k,v){this.attrs[k]=String(v);},querySelector(){return null;},querySelectorAll(){return [];},addEventListener(){}});
  return els.get(id);};
 class Geometry{constructor(){this.type='SphereGeometry';this.attributes={position:{count:1,getX:()=>0,getY:()=>0,getZ:()=>1,setXYZ(){}}};}computeVertexNormals(){}computeBoundingSphere(){}dispose(){}}
 class Mesh{constructor(geometry,material){Object.assign(this,{geometry,material,isMesh:true});}}
 const material={clone(){return {color:{set(){}},emissive:{set(){}},dispose(){}};}};
 const src=new Mesh(new Geometry(),material);
 const scene={traverse(fn){fn(src);objects.forEach(fn);},add(o){objects.push(o);},remove(o){objects.splice(objects.indexOf(o),1);}};
 let G;G=new Proxy({scene:()=>scene,camera:()=>({fov:50,aspect:1.5,position:{x:1,y:1,z:1}}),
  d3Force:()=>({strength:()=>({distanceMax(){}})})},{get(o,k){if(k in o)return o[k];return function(v){if(arguments.length)api[k]=v;return G;};}});
 const ctx={window:{RepoTopo3DLayout:L,TOPO:{repo,graph:{
  nodes:[{id:'sml-core::episodic_memory',crate:'sml-core',status:'used',name:'memory',loc:10},{id:'sml-core::anf',crate:'sml-core',status:'used',name:'anf',loc:12}],
  targets:[{id:'bin',kind:'bin',name:'bin',crate:'sml-tutor',status:'used',uses:['sml-core::anf']}],
  edges:[['sml-core::episodic_memory','sml-core::anf',1]],sccs:[]},issues:[]},
  TOPO_UI:{$:get,esc:String,fr:String,md:String,css:()=>'#abcdef',ghA:String,ST:{used:['Used','color']},SEV:{},sevTag:String,L:k=>k}},
  ForceGraph3D:()=>()=>G,matchMedia:()=>motion,requestAnimationFrame(){},setTimeout(){},addEventListener(){},
  performance:{now:()=>1},document:{addEventListener(){}}};
 vm.runInNewContext(rendererSrc,ctx);
 ctx.window.initStructure();
 return {api,objects,get,motion};
}
test('renderer integrates brain and flow controls with the existing scene',()=>{
 const r=renderer('Memorithm/SML-GENIUS');
 assert.equal(r.objects.length,2);
 for(const o of r.objects){assert.equal(o.material.depthWrite,false);assert.equal(o.name,'repotopo-brain-envelope');assert.equal(o.raycast(),undefined);}
 assert.equal(r.get('g3brain').hidden,false);
 assert.equal(r.api.graphData.nodes.length,3);
 assert.ok(r.api.graphData.nodes.every(n=>[n.fx,n.fy,n.fz].every(Number.isFinite)));
 assert.ok(r.api.graphData.links.every(l=>r.api.linkDirectionalParticles(l)===1));
 r.get('g3brain').onclick();assert.ok(r.objects.every(o=>!o.visible));
 r.get('g3brain').onclick();assert.ok(r.objects.every(o=>o.visible));
 r.get('g3flow').onclick();assert.ok(r.api.graphData.links.every(l=>r.api.linkDirectionalParticles(l)===0));
 const p=r.api.graphData.nodes[0].fx;r.get('g3bins').onclick();assert.equal(r.api.graphData.nodes.length,2);assert.equal(r.api.graphData.nodes[0].fx,p);
});
test('generic reports retain free layout and reduced motion disables controls',()=>{
 const generic=renderer('Other/SML-GENIUS');
 assert.equal(generic.objects.length,0);assert.equal(generic.get('g3brain').hidden,true);
 assert.ok(generic.api.graphData.nodes.every(n=>n.fx===undefined));
 const r=renderer('Memorithm/SML-GENIUS',true);
 assert.equal(r.get('g3flow').disabled,true);assert.equal(r.get('g3rot').disabled,true);
 assert.ok(r.api.graphData.links.every(l=>r.api.linkDirectionalParticles(l)===0));
});
