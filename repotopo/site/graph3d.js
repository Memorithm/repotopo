/* Animated 3D structure (3d-force-graph): modules, executables, imports,
   cycles and proposed links. Data: window.TOPO.graph. */
(function(){
const T=window.TOPO,U=window.TOPO_UI;
const {$,esc,fr,md,css,ghA,ST,SEV,sevTag,L}=U;
const layout=window.RepoTopo3DLayout,brain=layout.isSml(T.repo);
const motion=matchMedia('(prefers-reduced-motion: reduce)');let reduce=motion.matches;
const brainPlan=brain?layout.plan(T.graph.nodes.concat(T.graph.targets)):null;
const organColor=id=>(layout.ORGANS.find(o=>o.id===id)||layout.ORGANS[7]).color;
let brainVisible=brain, envelope=[], animated=new Set(), shellTried=false;
let deg={},fitted=false,userMoved=false,G=null,data=null,byId={},hoverSet=null,selected=null,colorBy=brain?'organ':'status',rotating=false,flowing=!reduce,showBins=true,showTests=false;
const off={};
const PKG=['#338ced','#00a888','#d28e05','#e24d8b','#9887ef','#e76624','#5ec8e5','#e8d36b'];
const pkgs=[...new Set(T.graph.nodes.map(n=>n.crate))].sort();
const pkgColor=c=>{const i=pkgs.indexOf(c);return i<0?'#8f7aa8':(i<PKG.length?PKG[i]:'#8f7aa8');};
const stColor=s=>css((ST[s]||['','--sev-faible'])[1])||'#9c9c9c';
const issuesBy={};T.issues.filter(i=>!i.accepted&&i.node).forEach(i=>(issuesBy[i.node]=issuesBy[i.node]||[]).push(i));
const cyc=new Map();(T.graph.sccs||[]).forEach((c,i)=>c.forEach(x=>cyc.set(x,i)));
const recent=T.activity&&T.activity.recent||{};

function build(){
 const nodes=[],links=[];byId={};
 T.graph.nodes.forEach(n=>{if(off[n.status])return;const o={id:n.id,kind:'module',label:n.name,crate:n.crate,status:n.status,loc:n.loc,facade:n.facade,ref:n};nodes.push(o);byId[n.id]=o;});
 T.graph.targets.forEach(t=>{
  const isTest=t.kind==='test'||t.kind==='bench';
  if(isTest&&!showTests)return;if(!isTest&&!showBins)return;
  const st=t.status==='jamais_lance'?'bin_hors_ci':t.status;if(off[st])return;
  const o={id:t.id,kind:t.kind,label:t.name,crate:t.crate,status:st,loc:t.loc,ref:t};nodes.push(o);byId[t.id]=o;
  t.uses.forEach(m=>{if(byId[m])links.push({source:t.id,target:m,type:'entry'});});
 });
 T.graph.edges.forEach(([a,b,n])=>{if(byId[a]&&byId[b])links.push({source:a,target:b,type:(cyc.has(a)&&cyc.get(a)===cyc.get(b))?'cycle':'use',w:n});});
 const seen=new Set();
 T.issues.filter(i=>!i.accepted&&i.node).forEach(i=>i.links.forEach(l=>{const k=l.host+'>'+i.node;if(seen.has(k)||!byId[l.host]||!byId[i.node])return;seen.add(k);links.push({source:l.host,target:i.node,type:'suggest',score:l.score,why:l.reasons.join(' ; ')});}));
 deg={};links.forEach(l=>{deg[l.source]=(deg[l.source]||0)+1;deg[l.target]=(deg[l.target]||0)+1;});
 if(brain){nodes.forEach(n=>{const p=brainPlan.positions.get(n.id);if(p){Object.assign(n,p,{fx:p.x,fy:p.y,fz:p.z});}});}
 animated=layout.flowEligible(links,Math.min(200,Math.max(12,Math.ceil(nodes.length*.4))));
 const big=nodes.filter(n=>(deg[n.id]||0)>=3).length;coreMin=big>=10?3:1;
 return {nodes,links};
}
const core=n=>(deg[n.id]||0)>=(coreMin||1);let coreMin=1;
function nodeColor(n){
 if(hoverSet&&!hoverSet.has(n.id))return '#3a2840';
 return colorBy==='status'?stColor(n.status):colorBy==='organ'?organColor(n.organ):pkgColor(n.crate);
}
function linkColor(l){
 const s=l.source.id||l.source,t=l.target.id||l.target;
 if(hoverSet&&!(hoverSet.has(s)&&hoverSet.has(t)))return 'rgba(35,51,70,0.10)';
 return l.type==='suggest'?'#7ee08f':l.type==='cycle'?'#ff4d6d':l.type==='entry'?'#4bacc6':hoverSet?'#bbc8e2':'#606d89';
}
function label(n){
 const st=(ST[n.status]||[n.status])[0];const iss=(issuesBy[n.id]||[]).length;
 return `<div style="font:13px Inter,system-ui,sans-serif;background:#0e0711;border:1px solid #3a2840;border-radius:8px;padding:6px 9px;color:#f6eff8"><b>${esc(n.label)}</b> <span style="color:#bfaec8">${esc(n.kind)} · ${esc(n.crate)}</span><br>${esc(st)} · ${L('ui.lines_n',{n:fr(n.loc||0),c:n.loc||0})}${iss?` · ${L('ui.issues_n',{n:iss})}`:''}${n.facade?' · '+L('ui.facade'):''}</div>`;
}
function neighbours(id){
 const s=new Set([id]);data.links.forEach(l=>{const a=l.source.id||l.source,b=l.target.id||l.target;if(a===id)s.add(b);if(b===id)s.add(a);});return s;
}
function refresh(){if(G)G.nodeColor(n=>nodeColor(n)).linkColor(l=>linkColor(l)).linkDirectionalParticles(l=>particleCount(l));}
function particleCount(l){
 if(!flowing||reduce||!animated.has(l))return 0;
 const a=l.source.id||l.source,b=l.target.id||l.target;
 return hoverSet&&!(hoverSet.has(a)&&hoverSet.has(b))?0:1;
}
function buildEnvelope(){
 if(!brain||shellTried||!data.nodes.length)return;
 let source=null;
 // Reuse the vendored force-graph's public Three.js scene and its actual
 // sphere constructors. No second renderer, network request, or asset.
 G.scene().traverse(o=>{if(!source&&o.isMesh&&o.geometry&&o.geometry.type==='SphereGeometry'&&o.material&&!Array.isArray(o.material))source=o;});
 if(!source)return;
 shellTried=true;
 const radius=brainPlan.scale;
 const make=(side)=>{
  const geometry=new source.geometry.constructor(1,96,64);
  const pos=geometry.attributes.position;
  for(let i=0;i<pos.count;i++)pos.setXYZ(i,...layout.lobePoint(pos.getX(i),pos.getY(i),pos.getZ(i),side,radius));
  pos.needsUpdate=true;geometry.computeVertexNormals();geometry.computeBoundingSphere();
  const mat=source.material.clone();mat.color.set('#7b91cc');mat.transparent=true;
  mat.opacity=.13;mat.depthWrite=false;mat.side=0;
  if(mat.emissive)mat.emissive.set('#192039');
  const obj=new source.constructor(geometry,mat);
  obj.renderOrder=-5;obj.name='repotopo-brain-envelope';obj.visible=brainVisible;
  // Shell is purely decorative and must never intercept selections.
  obj.raycast=()=>{};G.scene().add(obj);envelope.push(obj);
 };
 try{make(-1);make(1);}catch(e){envelope.forEach(o=>{G.scene().remove(o);o.geometry.dispose();o.material.dispose();});envelope=[];$('g3brain').hidden=true;}
}
function info(n){
 const el=$('g3info');
 if(!n){el.innerHTML=`<h3>${L('ui.g3.read')}</h3><p>${L('ui.g3.read_p',{green:`<span style="color:#7ee08f">${L('ui.g3.green')}</span>`,red:`<span style="color:#ff4d6d">${L('ui.g3.red')}</span>`})}</p><p class="k">${L('ui.g3.help')}</p>`;return;}
 const r=n.ref,iss=issuesBy[n.id]||[];
 const ins=n.kind==='module'?[...new Set((r.in_lib||[]).concat(r.in_x||[],r.in_bin||[],r.in_ex||[]))]:[];
 const outs=n.kind==='module'?T.graph.edges.filter(e=>e[0]===n.id).map(e=>e[1]):r.uses||[];
 el.innerHTML=`<h3>${esc(n.label)}</h3><p class="k">${esc(n.kind)} · ${esc(n.crate)}</p>
 <p><span class="tag" style="background:${stColor(n.status)}">${esc((ST[n.status]||[n.status])[0])}</span>${n.facade?` <span class="tag" style="background:#bfaec8">${L('ui.facade')}</span>`:''}</p>
 <p>${ghA(r.path)} · ${L('ui.lines_n',{n:fr(r.loc||0),c:r.loc||0})}${recent[n.id]?` · ${L('ui.g3.changed',{n:recent[n.id],days:T.activity.days})}`:''}</p>
 ${iss.length?`<p class="k">${L('ui.layer.issues')}</p><ul>${iss.map(i=>`<li>${sevTag(i.severity)} ${md(i.title)}</li>`).join('')}</ul>`:''}
 ${iss.some(i=>i.links.length)?`<p class="k">${L('ui.g3.links')}</p><ul>${iss.flatMap(i=>i.links).map(l=>`<li>${md(l.label)} — ${esc(l.reasons.join(' ; '))}<br><code>${esc(l.code)}</code></li>`).join('')}</ul>`:''}
 ${ins.length?`<p class="k">${L('ui.used_by',{n:ins.length})}</p><ul>${ins.slice(0,12).map(x=>`<li><a href="#" data-go="${esc(x)}">${esc(x)}</a></li>`).join('')}</ul>`:''}
 ${outs.length?`<p class="k">${L('ui.uses',{n:outs.length})}</p><ul>${outs.slice(0,12).map(x=>`<li><a href="#" data-go="${esc(x)}">${esc(x)}</a></li>`).join('')}</ul>`:''}`;
 el.querySelectorAll('[data-go]').forEach(a=>a.onclick=e=>{e.preventDefault();focus(a.dataset.go);});
}
function focus(id){
 const n=byId[id];if(!n||!G)return;selected=n;hoverSet=neighbours(id);refresh();info(n);
 const d=Math.max(90,brain?brainPlan.scale*.22:90),r=1+d/Math.max(1,Math.hypot(n.x||1,n.y||1,n.z||1));
 setRotate(false);angleSet=false;G.cameraPosition({x:(n.x||0)*r,y:(n.y||0)*r,z:(n.z||0)*r},n,reduce?0:850);
}
function fit(ms){
 /* Frame the core of the graph (the 92 % of spheres closest to the centre),
    without being pulled away by isolated satellites. */
 if(brain){const cam=G.camera(),fov=cam.fov*Math.PI/180;
  const r=brainPlan.scale,aspect=Math.max(.35,cam.aspect||1);
  const dist=r*Math.max(.95,.92/aspect)/Math.tan(fov/2)*1.25;
  angleSet=false;G.cameraPosition({x:dist*.56,y:dist*.36,z:dist*.84},{x:0,y:0,z:0},ms);return;}
 const pts=data.nodes.filter(core).filter(n=>n.x!=null);if(pts.length<3){G.zoomToFit(ms,20);return;}
 const med=k=>{const v=pts.map(n=>n[k]).sort((a,b)=>a-b);return v[v.length>>1];};
 const c={x:med('x'),y:med('y'),z:med('z')};
 const d=pts.map(n=>Math.hypot(n.x-c.x,n.y-c.y,n.z-c.z)).sort((a,b)=>a-b);
 const R=d[Math.floor(d.length*0.92)]||100,fov=G.camera().fov*Math.PI/180;
 const dist=R/Math.tan(fov/2)*1.2;
 angleSet=false;G.cameraPosition({x:c.x,y:c.y,z:c.z+dist},c,ms);
}
function setRotate(v){rotating=v;$('g3rot').setAttribute('aria-pressed',v);}
let angle=0,last=0,fitUntil=0,angleSet=false;
function loop(t){
 requestAnimationFrame(loop);if(!G||$('v-structure').hidden)return;
 const dt=last?Math.min(64,t-last):16;last=t;
 if(rotating&&!reduce&&t>fitUntil){if(!angleSet){const c=G.camera().position;angle=Math.atan2(c.x,c.z);angleSet=true;}angle+=dt*0.00008;const cam=G.camera(),r=Math.hypot(cam.position.x,cam.position.z)||600;G.cameraPosition({x:r*Math.sin(angle),z:r*Math.cos(angle),y:cam.position.y});}
 buildEnvelope();
}
function legend(){
 const counts={};T.graph.nodes.forEach(n=>counts[n.status]=(counts[n.status]||0)+1);
 $('g3chips').innerHTML=Object.keys(ST).filter(s=>counts[s]).map(s=>`<button class="chip" data-s="${s}" aria-pressed="${!off[s]}"><i style="background:${stColor(s)}"></i>${esc(ST[s][0])} (${counts[s]})</button>`).join('')
  ;
 const groupEl=$('g3organs');groupEl.hidden=colorBy==='status';
 groupEl.innerHTML=(colorBy==='crate'?pkgs.map(c=>`<span class="chip"><i style="background:${pkgColor(c)}"></i>${esc(c)}</span>`):colorBy==='organ'?layout.ORGANS.map(o=>`<span class="chip"><i style="background:${o.color}"></i>${L('ui.g3.organ_'+o.id)}</span>`):[]).join('');
 $('g3chips').querySelectorAll('[data-s]').forEach(b=>b.onclick=()=>{off[b.dataset.s]=!off[b.dataset.s];reload();legend();});
}
function reload(){data=build();selected=null;hoverSet=null;info(null);G.graphData(data);$('g3count').textContent=L('ui.g3.count',{n:fr(data.nodes.length),links:fr(data.links.length)});}
window.initStructure=function(){
 const host=$('g3d');
 if(typeof ForceGraph3D!=='function'){host.innerHTML=`<p class="k" style="padding:20px">${L('ui.g3.nowebgl')}</p>`;return;}
 data=build();
 try{
 G=ForceGraph3D({controlType:'orbit'})(host)
  .backgroundColor('#090e1b').showNavInfo(false)
  .width(host.clientWidth).height(host.clientHeight)
  .graphData(data)
  .nodeId('id').nodeRelSize(brain?3.2:4.0).nodeVal(n=>n.kind==='module'?Math.max(1,Math.min(12,Math.sqrt(n.loc||1)/6)):3)
  .nodeColor(nodeColor).nodeOpacity(1).nodeResolution(data.nodes.length>1000?14:24).nodeLabel(label)
  .linkColor(linkColor).linkOpacity(brain?.26:.48)
  .linkWidth(l=>l.type==='suggest'?.85:l.type==='cycle'?1.1:0)
  .linkDirectionalParticles(particleCount)
  .linkDirectionalParticleSpeed(l=>l.type==='entry'?0.007:0.0045)
  .linkDirectionalParticleWidth(l=>l.type==='entry'?2.8:2.1).linkDirectionalParticleResolution(12)
  .linkDirectionalParticleColor(l=>l.type==='entry'?'#f0fcff':'#83dfff')
  .linkDirectionalArrowLength(l=>l.type==='suggest'?4:0).linkDirectionalArrowRelPos(1)
  .onNodeHover(n=>{host.style.cursor=n?'pointer':'';if(selected)return;hoverSet=n?neighbours(n.id):null;refresh();})
  .onNodeClick(n=>focus(n.id))
  .onBackgroundClick(()=>{selected=null;hoverSet=null;refresh();info(null);})
  .cooldownTicks(brain||reduce?0:220).warmupTicks(brain?0:reduce?180:20)
  .onEngineStop(()=>{if(!fitted){fitted=true;if(userMoved)return;fitUntil=performance.now()+1500;fit(reduce?0:1200);}});
 }catch(e){host.innerHTML=`<p class="k" style="padding:20px">${L('ui.g3.nowebgl')}</p>`;G=null;return;}
 G.d3Force('charge').strength(brain?0:-38).distanceMax(260);
 if(brain){buildEnvelope();fit(0);}
 const cameraTouched=()=>{userMoved=true;setRotate(false);angleSet=false;};host.addEventListener('pointerdown',cameraTouched);host.addEventListener('wheel',cameraTouched,{passive:true});
 const cv=host.querySelector('canvas');if(cv){cv.tabIndex=0;cv.setAttribute('aria-label',L('ui.g3.aria'));}
 $('g3brain').hidden=!brain||(shellTried&&!envelope.length);
 $('g3brain').onclick=()=>{brainVisible=!brainVisible;$('g3brain').setAttribute('aria-pressed',brainVisible);envelope.forEach(o=>o.visible=brainVisible);};
 const setMotionButtons=()=>{$('g3rot').disabled=reduce;$('g3flow').disabled=reduce;};setMotionButtons();
 motion.addEventListener('change',e=>{reduce=e.matches;if(reduce){setRotate(false);flowing=false;$('g3flow').setAttribute('aria-pressed','false');}setMotionButtons();G.linkDirectionalParticles(l=>particleCount(l));});
 if(!brain)G.cameraPosition({z:Math.max(500,Math.sqrt(data.nodes.length)*40)});
 addEventListener('resize',()=>G.width(host.clientWidth).height(host.clientHeight));
 info(null);legend();$('g3color').textContent=L(brain?'ui.g3.color_organ':'ui.g3.color_status');$('g3count').textContent=L('ui.g3.count',{n:fr(data.nodes.length),links:fr(data.links.length)});
 $('g3rot').setAttribute('aria-pressed',rotating);$('g3flow').setAttribute('aria-pressed',flowing);
 $('g3rot').onclick=()=>{if(!reduce)setRotate(!rotating);};
 $('g3flow').onclick=()=>{if(reduce)return;flowing=!flowing;$('g3flow').setAttribute('aria-pressed',flowing);G.linkDirectionalParticles(l=>particleCount(l));};
 $('g3color').onclick=()=>{colorBy=colorBy==='status'?(brain?'organ':'crate'):colorBy==='organ'?'crate':'status';$('g3color').textContent=L(colorBy==='status'?'ui.g3.color_status':colorBy==='organ'?'ui.g3.color_organ':'ui.g3.color_pkg');refresh();legend();};
 $('g3bins').onclick=()=>{showBins=!showBins;$('g3bins').setAttribute('aria-pressed',showBins);reload();};
 $('g3tests').onclick=()=>{showTests=!showTests;$('g3tests').setAttribute('aria-pressed',showTests);reload();};
 $('g3fit').onclick=()=>{selected=null;hoverSet=null;refresh();info(null);fitUntil=performance.now()+1100;fit(reduce?0:900);};
 $('g3q').onchange=()=>{const q=$('g3q').value.trim().toLowerCase();if(!q)return;const n=data.nodes.find(x=>x.id.toLowerCase().includes(q));if(n)focus(n.id);};
 $('g3full').onclick=()=>{const w=$('g3wrap');if(document.fullscreenElement)document.exitFullscreen();else w.requestFullscreen&&w.requestFullscreen().then(()=>setTimeout(()=>G.width(host.clientWidth).height(host.clientHeight),100));};
 document.addEventListener('fullscreenchange',()=>setTimeout(()=>G.width(host.clientWidth).height(host.clientHeight),100));
 setTimeout(()=>{if(!selected&&!userMoved&&!fitted){fitUntil=performance.now()+1500;fit(reduce?0:1200);}},2500);
 requestAnimationFrame(loop);
};
window.structureFocus=focus;
})();
