'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const S=require('../repotopo/site/graph3d_flow.js');
test('pulses are bounded, deterministic and exclude proposed links',()=>{
 const links=Array.from({length:3000},(_,i)=>({source:'n'+i,target:'n'+(i+1),type:['use','entry','cycle','suggest'][i%4]}));
 const picked=S.select(links,3000),reverse=S.select([...links].reverse(),3000);
 assert.equal(picked.size,180);assert.deepEqual(picked,reverse);
 assert.ok([...picked].every(l=>l.type!=='suggest'));
 assert.equal(S.select([{source:'a',target:'b',type:'suggest'}],2).size,0);
});
test('flow pause and reduced-motion suppress all particles',()=>{
 const a={source:'a',target:'b',type:'entry'},b={source:'c',target:'d',type:'use'},p=new Set([a]);
 assert.equal(S.count(a,p,true,false),1);
 assert.equal(S.count(b,p,true,false),0);
 assert.equal(S.count(a,p,false,false),0);
 assert.equal(S.count(a,p,true,true),0);
});
test('world-space speed is balanced and handles unsettled positions',()=>{
 const edge=d=>({source:{x:0,y:0,z:0},target:{x:d,y:0,z:0}});
 assert.equal(S.speed(edge(200))*200,S.speed(edge(100))*100);
 for(const l of [edge(0),edge(1),edge(100000),{source:'x',target:'y'}]){
  assert.ok(Number.isFinite(S.speed(l)));assert.ok(S.speed(l)>=.0022&&S.speed(l)<=.014);
 }
});
test('tail is oriented by vendor, fades and is non-occluding',()=>{
 class Attr{constructor(v,n){this.array=v;this.itemSize=n;this.count=v.length/n;}
  getX(i){return this.array[i*3]}getY(i){return this.array[i*3+1]}getZ(i){return this.array[i*3+2]}
  setXYZ(i,x,y,z){this.array.set([x,y,z],i*3)}}
 class Geo{constructor(){this.type='SphereGeometry';this.attributes={position:new Attr(new Float32Array([0,0,-1,.8,0,0,0,0,1]),3)};}
  setAttribute(n,v){this.attributes[n]=v;}computeVertexNormals(){}computeBoundingSphere(){}}
 class Mesh{constructor(geometry,material){Object.assign(this,{geometry,material});}}
 const source=new Mesh(new Geo(),{clone:()=>({color:{set(){}},emissive:{set(){}}})});
 const pulse=S.shape(source,'entry'),g=pulse.geometry,p=g.attributes.position,c=g.attributes.color.array;
 assert.equal(g.type,'RepoTopoSignalGeometry');assert.ok(p.getZ(0)<p.getZ(1)&&p.getZ(1)<p.getZ(2));
 assert.ok(c[3]<c[7]&&c[7]<c[11]);assert.ok(c[3]<.02&&c[11]>.95);
 assert.equal(pulse.material.depthWrite,false);assert.equal(pulse.material.vertexColors,true);
 assert.equal(source.geometry.type,'SphereGeometry');
});
test('the existing page loads pulse code before the renderer and uses native particle hooks',()=>{
 const fs=require('node:fs'),path=require('node:path');
 const read=p=>fs.readFileSync(path.join(__dirname,'..',p),'utf8');
 const renderer=read('repotopo/site/graph3d.js'),render=read('repotopo/render.py');
 assert.ok(render.indexOf('"graph3d_flow.js"')<render.indexOf('"graph3d.js"'));
 assert.match(renderer,/\.linkDirectionalParticleThreeObject\(l=>pulses\[l\.type\]/);
 assert.match(renderer,/motion\.addEventListener\('change'/);
 assert.match(renderer,/\.backgroundColor\('#160d1a'\)/);
 assert.match(renderer,/\.nodeOpacity\(0\.95\)\.nodeResolution\(14\)/);
 assert.match(renderer,/\.d3Force\('charge'\)\.strength\(-40\)/);
});

test('native flow connects to the scene and can be paused without changing layout',()=>{
 const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
 const src=fs.readFileSync(path.join(__dirname,'../repotopo/site/graph3d.js'),'utf8');
 const els=new Map(),api={},frames=[],motion={matches:false,addEventListener(k,f){this.listener=f;}};
 const get=id=>{if(!els.has(id))els.set(id,{hidden:false,style:{},clientWidth:1000,clientHeight:650,attrs:{},
  setAttribute(k,v){this.attrs[k]=String(v);},querySelectorAll(){return [];}});return els.get(id);};
 class Attr{constructor(v,n){this.array=v;this.itemSize=n;this.count=v.length/n;}
  getX(i){return this.array[i*3]}getY(i){return this.array[i*3+1]}getZ(i){return this.array[i*3+2]}
  setXYZ(i,x,y,z){this.array.set([x,y,z],i*3)}}
 class Geometry{constructor(){this.type='SphereGeometry';this.attributes={position:new Attr(new Float32Array([0,0,-1,.8,0,0,0,0,1]),3)};}
  setAttribute(n,v){this.attributes[n]=v;}computeVertexNormals(){}computeBoundingSphere(){}dispose(){}}
 class Mesh{constructor(geometry,material){Object.assign(this,{geometry,material,isMesh:true});}}
 const source=new Mesh(new Geometry(),{clone:()=>({color:{set(){}},emissive:{set(){}},dispose(){}})});
 const scene={traverse(fn){fn(source);}};
 let G;G=new Proxy({scene:()=>scene,camera:()=>({fov:50,position:{x:1,y:1,z:1}}),
  d3Force:()=>({strength:()=>({distanceMax(){}})})},{get(o,k){if(k in o)return o[k];return function(v){if(arguments.length)api[k]=v;return G;};}});
 const ctx={window:{RepoTopo3DFlow:S,TOPO:{repo:'Memorithm/SML-GENIUS',graph:{
  nodes:[{id:'a',crate:'c',status:'used',name:'a',loc:10},{id:'b',crate:'c',status:'used',name:'b',loc:12}],
  targets:[],edges:[['a','b',1]],sccs:[]},issues:[{node:'b',accepted:false,severity:'info',links:[{host:'a',score:2,reasons:[]}]}]},
  TOPO_UI:{$:get,esc:String,fr:String,md:String,css:()=>'#abcdef',ghA:String,ST:{used:['Used','color']},SEV:{},sevTag:String,L:k=>k}},
  ForceGraph3D:()=>()=>G,matchMedia:()=>motion,requestAnimationFrame:f=>frames.push(f),setTimeout(){},addEventListener(){},
  performance:{now:()=>1},document:{addEventListener(){}}};
 vm.runInNewContext(src,ctx);ctx.window.initStructure();
 assert.equal(api.backgroundColor,'#160d1a');assert.ok(api.graphData.nodes.every(n=>n.fx===undefined));
 frames.shift()(16);
 assert.equal(typeof api.linkDirectionalParticleThreeObject,'function');
 const real=api.graphData.links.find(l=>l.type==='use'),sug=api.graphData.links.find(l=>l.type==='suggest');
 assert.equal(api.linkDirectionalParticles(real),1);assert.equal(api.linkDirectionalParticles(sug),0);
 assert.equal(api.linkDirectionalParticleThreeObject(real).geometry.type,'RepoTopoSignalGeometry');
 get('g3flow').onclick();assert.equal(api.linkDirectionalParticles(real),0);
 get('g3flow').onclick();assert.equal(api.linkDirectionalParticles(real),1);
 motion.listener({matches:true});assert.equal(api.linkDirectionalParticles(real),0);
 assert.equal(get('g3flow').disabled,true);
});
