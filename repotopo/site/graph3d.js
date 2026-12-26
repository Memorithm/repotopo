/* Animated 3D structure (3d-force-graph): modules, executables, imports,
   cycles and proposed links. Data: window.TOPO.graph. */
(function(){
const T=window.TOPO,U=window.TOPO_UI;
const {$,esc,fr,md,css,ghA,ST,SEV,sevTag,L}=U;
const motion=matchMedia('(prefers-reduced-motion: reduce)');let reduce=motion.matches;
const signal=window.RepoTopo3DFlow;
let signalLinks=new Set(),signalReady=false,signalSelection=null;
let deg={},fitted=false,G=null,data=null,byId={},hoverSet=null,selected=null,colorBy='status',rotating=!reduce,flowing=!reduce,showBins=true,showTests=false;
const off={};
const PKG=['#338ced','#00a888','#d28e05','#e24d8b','#9887ef','#e76624','#5ec8e5','#e8d36b'];
const pkgs=[...new Set(T.graph.nodes.map(n=>n.crate))].sort();
const pkgColor=c=>{const i=pkgs.indexOf(c);return i<0?'#8f7aa8':(i<PKG.length?PKG[i]:'#8f7aa8');};
const stColor=s=>css((ST[s]||['','--sev-faible'])[1])||'#9c9c9c';
const issuesBy={};T.issues.filter(i=>!i.accepted&&i.node).forEach(i=>(issuesBy[i.node]=issuesBy[i.node]||[]).push(i));
const hot=new Set(T.issues.filter(i=>!i.accepted&&(i.severity==='critique'||i.severity==='élevé')&&i.node).map(i=>i.node));
const cyc=new Set();(T.graph.sccs||[]).forEach(c=>c.forEach(x=>cyc.add(x)));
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
 T.graph.edges.forEach(([a,b,n])=>{if(byId[a]&&byId[b])links.push({source:a,target:b,type:(cyc.has(a)&&cyc.has(b))?'cycle':'use',w:n});});
 const seen=new Set();
 T.issues.filter(i=>!i.accepted&&i.node).forEach(i=>i.links.forEach(l=>{const k=l.host+'>'+i.node;if(seen.has(k)||!byId[l.host]||!byId[i.node])return;seen.add(k);links.push({source:l.host,target:i.node,type:'suggest',score:l.score,why:l.reasons.join(' ; ')});}));
 deg={};links.forEach(l=>{deg[l.source]=(deg[l.source]||0)+1;deg[l.target]=(deg[l.target]||0)+1;});
 signalLinks=signal.select(links,nodes.length);
 const big=nodes.filter(n=>(deg[n.id]||0)>=3).length;coreMin=big>=10?3:1;
 return {nodes,links};
}
const core=n=>(deg[n.id]||0)>=(coreMin||1);let coreMin=1;
function nodeColor(n){
 if(hoverSet&&!hoverSet.has(n.id))return '#3a2840';
 return colorBy==='status'?stColor(n.status):pkgColor(n.crate);
}
function linkColor(l){
 const s=l.source.id||l.source,t=l.target.id||l.target;
 if(hoverSet&&!(hoverSet.has(s)&&hoverSet.has(t)))return 'rgba(80,60,90,0.15)';
 return l.type==='suggest'?'#7ee08f':l.type==='cycle'?'#ff4d6d':l.type==='entry'?'#5ec8e5':'#bfaec8';
}
function label(n){
 const st=(ST[n.status]||[n.status])[0];const iss=(issuesBy[n.id]||[]).length;
 return `<div style="font:13px Inter,system-ui,sans-serif;background:#0e0711;border:1px solid #3a2840;border-radius:8px;padding:6px 9px;color:#f6eff8"><b>${esc(n.label)}</b> <span style="color:#bfaec8">${esc(n.kind)} · ${esc(n.crate)}</span><br>${esc(st)} · ${L('ui.lines_n',{n:fr(n.loc||0),c:n.loc||0})}${iss?` · ${L('ui.issues_n',{n:iss})}`:''}${n.facade?' · '+L('ui.facade'):''}</div>`;
}
function neighbours(id){
 const s=new Set([id]);data.links.forEach(l=>{const a=l.source.id||l.source,b=l.target.id||l.target;if(a===id)s.add(b);if(b===id)s.add(a);});return s;
}
function particleCount(l){
 if(selected&&byId[selected.id]&&hoverSet){const a=l.source.id||l.source,b=l.target.id||l.target;
  if(!hoverSet.has(a)||!hoverSet.has(b))return 0;}
 return signalReady?signal.count(l,signalLinks,flowing,reduce):0;
}
function syncSignals(){if(G)G.linkDirectionalParticles(l=>particleCount(l));}
function refresh(){if(G){G.nodeColor(G.nodeColor()).linkColor(G.linkColor());
 const key=selected?selected.id:null;if(key!==signalSelection){signalSelection=key;syncSignals();}}}
function prepareSignals(){
 if(signalReady||!flowing||reduce)return;
 let source=null;
 // The scene and node meshes are supplied by the existing renderer.
 G.scene().traverse(o=>{if(!source&&o.isMesh&&o.geometry&&o.geometry.type==='SphereGeometry'&&o.material&&!Array.isArray(o.material))source=o;});
 if(!source)return;
 const pulses={};
 try{
  signal.TYPES.forEach(type=>{pulses[type]=signal.shape(source,type);});
  G.linkDirectionalParticleThreeObject(l=>pulses[l.type]||null);
 }catch(e){Object.values(pulses).forEach(o=>{o.geometry.dispose();o.material.dispose();});}
 // The native particles are a conservative fallback if custom shapes fail.
 signalReady=true;syncSignals();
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
 const d=90,r=1+d/Math.hypot(n.x||1,n.y||1,n.z||1);
 setRotate(false);angleSet=false;G.cameraPosition({x:(n.x||0)*r,y:(n.y||0)*r,z:(n.z||0)*r},n,1200);
}
function fit(ms){
 /* Frame the core of the graph (the 92 % of spheres closest to the centre),
    without being pulled away by isolated satellites. */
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
 if(rotating&&t>fitUntil){if(!angleSet){const c=G.camera().position;angle=Math.atan2(c.x,c.z);angleSet=true;}angle+=dt*0.00008;const cam=G.camera(),r=Math.hypot(cam.position.x,cam.position.z)||600;G.cameraPosition({x:r*Math.sin(angle),z:r*Math.cos(angle),y:cam.position.y});}
 if(reduce)return;
 prepareSignals();
 const p=0.5+0.5*Math.sin(t/380);
 data.nodes.forEach(n=>{const o=n.__threeObj;if(!o)return;if(hot.has(n.id)){o.scale.setScalar(1+0.35*p);}});
 data.links.forEach(l=>{if(l.type!=='suggest')return;const o=l.__lineObj;if(o&&o.material){o.material.transparent=true;o.material.opacity=0.35+0.65*p;}});
}
function legend(){
 const counts={};T.graph.nodes.forEach(n=>counts[n.status]=(counts[n.status]||0)+1);
 $('g3chips').innerHTML=colorBy==='status'
  ?Object.keys(ST).filter(s=>counts[s]).map(s=>`<button class="chip" data-s="${s}" aria-pressed="${!off[s]}"><i style="background:${stColor(s)}"></i>${esc(ST[s][0])} (${counts[s]})</button>`).join('')
  :pkgs.slice(0,PKG.length).map(c=>`<span class="chip"><i style="background:${pkgColor(c)}"></i>${esc(c)}</span>`).join('')+(pkgs.length>PKG.length?`<span class="chip"><i style="background:#8f7aa8"></i>${L('ui.others_n',{n:pkgs.length-PKG.length})}</span>`:'');
 $('g3chips').querySelectorAll('[data-s]').forEach(b=>b.onclick=()=>{off[b.dataset.s]=!off[b.dataset.s];reload();legend();});
}
function reload(){data=build();G.graphData(data);$('g3count').textContent=L('ui.g3.count',{n:fr(data.nodes.length),links:fr(data.links.length)});}
window.initStructure=function(){
 const host=$('g3d');
 if(typeof ForceGraph3D!=='function'){host.innerHTML=`<p class="k" style="padding:20px">${L('ui.g3.nowebgl')}</p>`;return;}
 data=build();
 try{
 G=ForceGraph3D({controlType:'orbit'})(host)
  .backgroundColor('#160d1a').showNavInfo(false)
  .width(host.clientWidth).height(host.clientHeight)
  .graphData(data)
  .nodeId('id').nodeVal(n=>n.kind==='module'?Math.max(1,Math.sqrt(n.loc||1)/4):2.5)
  .nodeColor(nodeColor).nodeOpacity(0.95).nodeResolution(14).nodeLabel(label)
  .linkColor(linkColor).linkOpacity(0.5)
  .linkWidth(l=>l.type==='suggest'?1.6:l.type==='cycle'?1.2:0)
  .linkDirectionalParticles(particleCount)
  .linkDirectionalParticleSpeed(signal.speed)
  .linkDirectionalParticleWidth(1.8).linkDirectionalParticleResolution(12)
  .linkDirectionalParticleColor(l=>signal.COLORS[l.type]||signal.COLORS.use)
  .linkDirectionalArrowLength(l=>l.type==='suggest'?4:0).linkDirectionalArrowRelPos(1)
  .onNodeHover(n=>{host.style.cursor=n?'pointer':'';if(selected)return;hoverSet=n?neighbours(n.id):null;refresh();})
  .onNodeClick(n=>focus(n.id))
  .onBackgroundClick(()=>{selected=null;hoverSet=null;refresh();info(null);})
  .cooldownTicks(reduce?60:300).warmupTicks(reduce?120:20)
  .onEngineStop(()=>{if(!fitted){fitted=true;fitUntil=performance.now()+1500;fit(reduce?0:1200);}});
 }catch(e){host.innerHTML=`<p class="k" style="padding:20px">${L('ui.g3.nowebgl')}</p>`;G=null;return;}
 G.d3Force('charge').strength(-40).distanceMax(260);
 G.cameraPosition({z:Math.max(500,Math.sqrt(data.nodes.length)*40)});
 addEventListener('resize',()=>G.width(host.clientWidth).height(host.clientHeight));
 info(null);legend();$('g3color').textContent=L('ui.g3.color_status');$('g3count').textContent=L('ui.g3.count',{n:fr(data.nodes.length),links:fr(data.links.length)});
 $('g3rot').setAttribute('aria-pressed',rotating);$('g3flow').setAttribute('aria-pressed',flowing);
 $('g3rot').onclick=()=>setRotate(!rotating);
 $('g3flow').disabled=reduce;
 $('g3flow').onclick=()=>{if(reduce)return;flowing=!flowing;$('g3flow').setAttribute('aria-pressed',flowing);syncSignals();};
 motion.addEventListener('change',e=>{reduce=e.matches;$('g3flow').disabled=reduce;
  if(reduce){flowing=false;setRotate(false);$('g3flow').setAttribute('aria-pressed','false');}syncSignals();});
 $('g3color').onclick=()=>{colorBy=colorBy==='status'?'crate':'status';$('g3color').textContent=L(colorBy==='status'?'ui.g3.color_status':'ui.g3.color_pkg');refresh();legend();};
 $('g3bins').onclick=()=>{showBins=!showBins;$('g3bins').setAttribute('aria-pressed',showBins);reload();};
 $('g3tests').onclick=()=>{showTests=!showTests;$('g3tests').setAttribute('aria-pressed',showTests);reload();};
 $('g3fit').onclick=()=>{selected=null;hoverSet=null;refresh();info(null);fitUntil=performance.now()+1100;fit(900);};
 $('g3q').onchange=()=>{const q=$('g3q').value.trim().toLowerCase();if(!q)return;const n=data.nodes.find(x=>x.id.toLowerCase().includes(q));if(n)focus(n.id);};
 $('g3full').onclick=()=>{const w=$('g3wrap');if(document.fullscreenElement)document.exitFullscreen();else w.requestFullscreen&&w.requestFullscreen().then(()=>setTimeout(()=>G.width(host.clientWidth).height(host.clientHeight),100));};
 document.addEventListener('fullscreenchange',()=>setTimeout(()=>G.width(host.clientWidth).height(host.clientHeight),100));
 setTimeout(()=>{if(!selected){fitUntil=performance.now()+1500;fit(reduce?0:1200);}},2500);
 requestAnimationFrame(loop);
};
window.structureFocus=focus;
})();
