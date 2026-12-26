/* Module graph (Cytoscape + fCoSE), from window.TOPO.graph. */
window.initCode=function(focusId){
const T=window.TOPO,G=T.graph,U=window.TOPO_UI,{$,esc,css,ghA,ST,SEV,md,L,EV,axisOf,evChip}=U;
const R=window.I18N.render;
function axesList(kind,id){return `<table class="axes">${EV.AXES.map(a=>{const x=axisOf(kind,id,a),ref=x.ref||{};return `<tr><th>${esc(L('ev.axis.'+a))}</th><td>${evChip(x.s)}</td><td>${esc(R(x.why||{k:`ev.${a}.none`}))}${ref.path?'<br>'+ghA(ref.path,ref.line):''}</td></tr>`;}).join('')}</table>`;}
function edgeShow(e){
 const id=e.id(),[a,b]=[e.source().id(),e.target().id()],key=a+'>'+b,inf=(G.edge_info||{})[key];clear();
 cy.elements().addClass('dim');e.removeClass('dim').addClass('hl');e.connectedNodes().removeClass('dim').addClass('hl');
 $('info').innerHTML=`<h3><code>${esc(a.split('::').pop())}</code> → <code>${esc(b.split('::').pop())}</code></h3><p class="k">${esc(a)} → ${esc(b)}</p>
 ${inf?`<p>${L('ui.paths.code')} ${ghA(inf[0],inf[1])} <span class="k">(${esc(L('ev.how.'+(inf[2]||'path')))})</span></p>`:`<p class="k">${L('ui.paths.no_line')}</p>`}${axesList('edges',key)}
 <p><button data-paths-edge="${esc(b)}" data-paths="${esc(b)}">${L('ui.issue.see_paths')}</button></p>`;
}
const COL=Object.fromEntries(Object.entries(ST).map(([k,v])=>[k,css(v[1])]));
const fmt=n=>n>=10000?Math.round(n/1000)+'k':Number(n).toLocaleString(window.I18N.locale);
const byId=Object.fromEntries(G.nodes.map(n=>[n.id,n]));
const tById=Object.fromEntries(G.targets.map(t=>[t.id,t]));
const issuesBy={};T.issues.filter(i=>!i.accepted&&i.node).forEach(i=>(issuesBy[i.node]=issuesBy[i.node]||[]).push(i));
const recent=T.activity.recent;
let cy,view='mod',showBins=false,showAct=false,active=new Set(Object.keys(ST));

function chips(){
 const cnt={};G.nodes.forEach(n=>cnt[n.status]=(cnt[n.status]||0)+1);
 $('chips').innerHTML=Object.entries(ST).map(([k,v])=>`<button class="chip" data-s="${k}" aria-pressed="${active.has(k)}"><i style="background:${COL[k]};${k==='orphelin'?'box-shadow:0 0 0 2px #fff':''}"></i>${v[0]} · ${cnt[k]||0}</button>`).join('');
}
function size(n){const base=8+Math.sqrt(n.loc)*.55;return showAct?base*(1+Math.min(2,Math.log2(1+(recent[n.id]||0))/2)):base;}
function elements(){
 const els=[];
 if(view==='crate'){
  G.crates.forEach(c=>{const l=c.loc_lib+c.loc_targets;const bad=(c.status.orphelin||0)+(c.status.test_seul||0)+(c.status.lib_seul||0);
   els.push({data:{id:c.id,label:`${c.id}\n${fmt(l)} l · ${c.mods} mod · ${c.bins+c.examples} bins/ex`,sz:30+Math.sqrt(l)/2.2,col:bad/(c.mods||1)>.3?COL.test_seul:'#6d5a7f',kind:'crate'}});});
  G.crates.forEach(c=>c.deps.forEach(t=>{if(G.crates.some(x=>x.id===t))els.push({data:{id:c.id+'>'+t,source:c.id,target:t,unused:c.deps_unused.includes(t)||c.deps_test_only.includes(t)?1:0}});}));
  return els;
 }
 new Set(G.nodes.map(n=>n.crate)).forEach(c=>els.push({data:{id:'C:'+c,label:c,kind:'parent'}}));
 G.nodes.forEach(n=>els.push({data:{id:n.id,parent:'C:'+n.crate,label:n.name,sz:size(n),col:COL[n.status],st:n.status,kind:'mod',iss:issuesBy[n.id]?1:0,hot:showAct&&recent[n.id]?1:0}}));
 G.edges.forEach(([a,b])=>els.push({data:{id:a+'>'+b,source:a,target:b,x:a.split('::')[0]!==b.split('::')[0]?1:0}}));
 if(showBins)G.targets.forEach(t=>{if(t.kind!=='bin'&&t.kind!=='example')return;const us=t.uses.filter(u=>byId[u]);if(!us.length)return;
  els.push({data:{id:t.id,label:t.name,kind:'tgt',run:t.status!=='jamais_lance'?1:0}});us.forEach(u=>els.push({data:{id:t.id+'>'+u,source:t.id,target:u,tg:1}}));});
 return els;
}
function style(){return[
 {selector:'node',style:{'background-color':'data(col)',width:'data(sz)',height:'data(sz)',label:'data(label)',color:'#f6eff8','font-size':9,'text-valign':'bottom','text-margin-y':2,'text-outline-color':'#160d1a','text-outline-width':2,'min-zoomed-font-size':7}},
 {selector:'node[kind="parent"]',style:{'background-color':'#241629','background-opacity':.55,'border-color':'#4a3552','border-width':1,'text-valign':'top','font-size':14,'font-weight':600,color:'#bfaec8',shape:'round-rectangle',padding:14}},
 {selector:'node[st="orphelin"]',style:{'border-width':3,'border-color':'#ffffff'}},
 {selector:'node[hot=1]',style:{'underlay-color':'#ff8fa3','underlay-opacity':.35,'underlay-padding':4}},
 {selector:'node[kind="crate"]',style:{'text-valign':'center','text-wrap':'wrap','font-size':11,'text-max-width':170,'text-outline-width':3,'border-width':1,'border-color':'#bfaec8'}},
 {selector:'node[kind="tgt"]',style:{shape:'diamond','background-color':'#5a4866',width:9,height:9,'font-size':7,'min-zoomed-font-size':10}},
 {selector:'node[kind="tgt"][run=0]',style:{'background-color':'#160d1a','border-width':1.5,'border-color':css('--st-bin')}},
 {selector:'edge',style:{width:.8,'line-color':'#5b4766','target-arrow-color':'#5b4766','target-arrow-shape':'triangle','arrow-scale':.6,'curve-style':'bezier',opacity:.55}},
 {selector:'edge[x=1]',style:{'line-color':'#8f7aa8','target-arrow-color':'#8f7aa8',opacity:.35}},
 {selector:'edge[unused=1]',style:{'line-style':'dashed','line-color':'#ff4d6d','target-arrow-color':'#ff4d6d',opacity:.9}},
 {selector:'edge[tg=1]',style:{'line-style':'dashed',opacity:.25}},
 {selector:'.dim',style:{opacity:.07}},
 {selector:'edge.hl',style:{opacity:1,width:1.8,'line-color':'#ff8fa3','target-arrow-color':'#ff8fa3'}},
 {selector:'edge.sug',style:{opacity:1,width:2.2,'line-style':'dashed','line-color':'#7ee08f','target-arrow-color':'#7ee08f','target-arrow-shape':'triangle'}},
 {selector:'node.hl',style:{opacity:1,'z-index':9}},
 {selector:'node:selected',style:{'border-width':4,'border-color':'#ff8fa3'}}
];}
function layout(){return view==='crate'?{name:'concentric',concentric:n=>n.degree(),levelWidth:()=>2,minNodeSpacing:30,animate:false}
 :{name:'fcose',quality:'default',randomize:true,animate:false,nodeRepulsion:()=>6500,idealEdgeLength:()=>55,nestingFactor:.12,gravity:.3,gravityRangeCompound:1.8,packComponents:true,nodeSeparation:60,numIter:2500};}
function build(){
 if(cy)cy.destroy();$('cy').innerHTML='';
 cy=cytoscape({container:$('cy'),elements:elements(),style:style(),layout:layout(),wheelSensitivity:.25,minZoom:.05,maxZoom:4});
 cy.on('tap','node',e=>show(e.target));cy.on('tap','edge',e=>{if(!e.target.hasClass('sug'))edgeShow(e.target);});cy.on('tap',e=>{if(e.target===cy)clear();});
 applyFilter();
}
function applyFilter(){
 if(!cy||view!=='mod')return;const cs=$('crateSel').value;
 cy.batch(()=>{cy.nodes('[kind="mod"]').forEach(n=>{const d=byId[n.id()];n.style('display',active.has(d.status)&&(!cs||d.crate===cs)?'element':'none');});
  cy.nodes('[kind="parent"]').forEach(p=>p.style('display',!cs||p.id()==='C:'+cs?'element':'none'));
  cy.nodes('[kind="tgt"]').forEach(t=>{t.style('display',t.outgoers('node').filter(x=>x.style('display')!=='none').length?'element':'none');});});
 cy.fit(cy.elements(':visible'),20);
}
function clear(){cy.elements().removeClass('dim hl');cy.remove('edge.sug');}
function list(a,f){return a.length?`<ul>${a.slice(0,30).map(x=>`<li>${f?f(x):esc(x)}</li>`).join('')}${a.length>30?`<li>${L('ui.more_n',{n:a.length-30})}</li>`:''}</ul>`:`<p class="k">${L('ui.none')}</p>`;}
function show(n){
 const id=n.id(),info=$('info');clear();
 const nb=n.closedNeighborhood();cy.elements().addClass('dim');nb.removeClass('dim').addClass('hl');n.parent().removeClass('dim');
 if(n.data('kind')==='crate'){const c=G.crates.find(x=>x.id===id);
  info.innerHTML=`<h3>${esc(id)}</h3><p>${L('ui.code.crate_loc',{lib:fmt(c.loc_lib),other:fmt(c.loc_targets)})}</p><p><span class="k">${L('ui.code.modules')}</span> ${c.mods} · <span class="k">bins</span> ${c.bins} · <span class="k">${L('ui.code.examples')}</span> ${c.examples} · <span class="k">${L('ui.g3.tests')}</span> ${c.tests}</p><p class="k">${L('ui.code.depends')}</p>${list(c.deps,d=>esc(d)+(c.deps_unused.includes(d)?` <span class="bad">${L('ui.code.unused')}</span>`:c.deps_test_only.includes(d)?` <span class="bad">${L('ls.tests')}</span>`:''))}<p class="k">${L('ui.code.mod_status')}</p>${list(Object.entries(c.status),([k,v])=>`<span class="tag" style="background:${COL[k]}">${esc(ST[k][0])}</span> ${v}`)}`;return;}
 if(n.data('kind')==='parent'){info.innerHTML=`<h3>${esc(n.data('label'))}</h3><p>${L('ui.code.shown',{n:n.children().length})}</p>`;return;}
 if(n.data('kind')==='tgt'){const t=tById[id];
  info.innerHTML=`<h3>${esc(t.name)}</h3><p><span class="k">${L(t.kind==='bin'?'ui.code.bin_of':'ui.code.example_of')}</span> ${esc(t.crate)} · ${L('ui.lines_n',{n:fmt(t.loc),c:t.loc})}</p><p>${ghA(t.path)}</p>${t.flags.length?`<p class="k">${L('ui.layer.flags')}</p><p>${t.flags.slice(0,30).map(f=>`<code>${esc(f)}</code>`).join(' ')}</p>`:''}<p class="k">${L('ui.code.workflows')}</p>${list(t.wf)}<p class="k">${L('ui.code.external')}</p>${list(t.ext)}<p class="k">${L('ui.code.mods_used')}</p>${list(t.uses)}`;return;}
 const d=byId[id],iss=issuesBy[id]||[];
 const sugg=[];iss.forEach(i=>i.links.forEach(l=>sugg.push(l)));
 sugg.forEach(l=>{if(cy.getElementById(l.host).length){cy.add({group:'edges',data:{id:'sug:'+id+'>'+l.host,source:l.host,target:id},classes:'sug'});cy.getElementById(l.host).removeClass('dim').addClass('hl');}});
 info.innerHTML=`<h3>${esc(d.name)}</h3><p><span class="tag" style="background:${COL[d.status]}">${esc(ST[d.status][0])}</span> <span class="k">${esc(d.crate)}</span></p><p>${ghA(d.path)}<br>${L('ui.code.mod_line',{loc:fmt(d.loc),c:d.loc,files:d.files,fan_in:d.fan_in,fan_out:d.fan_out})}${recent[id]?` · <b>${L('ui.issue.recent',{n:recent[id]})}</b>`:''}</p>
 ${iss.length?`<p class="k">${L('ui.layer.issues')}</p><ul>${iss.map(i=>`<li>${SEV[i.severity][2]} ${md(i.title)}<br><span class="k">${md(i.fix)}</span></li>`).join('')}</ul>`:''}
 ${sugg.length?`<p class="k">${L('ui.code.links')}</p><ul>${sugg.map(l=>`<li>${md(l.label)} <span class="k">${esc(l.reasons.join(' ; '))}</span><br><code>${esc(l.code)}</code></li>`).join('')}</ul>`:''}
 <details><summary>${L('ui.code.evidence')}</summary>${axesList('nodes',id)}</details>
 ${d.unit_tests?`<p>${L('ui.paths.tests_n',{n:d.unit_tests,ign:d.ignored_tests||0})}${d.unit_wf&&d.unit_wf.length?' · '+esc(d.unit_wf.join(', ')):''}</p>`:''}
 <p class="k">${L('ui.code.users')}</p>${list([...d.in_lib,...d.in_x])}<p class="k">${L('ui.code.bins')}</p>${list([...d.in_bin,...d.in_ex])}<p class="k">${L('ui.g3.tests')}</p>${list([...d.in_test,...(d.in_unit||[])])}${d.wf.length?`<p class="k">${L('ui.code.wf_tests')}</p>${list(d.wf)}`:''}${d.items.length?`<p class="k">${L('ui.code.items')}</p><p>${d.items.slice(0,14).map(x=>`<code>${esc(x)}</code>`).join(' ')}</p>`:''}`;
}
function focus(id){
 if(!cy)return;if(view!=='mod'){setView('mod');}
 if(!byId[id]&&!showBins&&tById[id]){showBins=true;$('tBin').setAttribute('aria-pressed',true);build();}
 const e=cy.getElementById(id);if(!e.length)return;
 if(e.style('display')==='none'){active=new Set(Object.keys(ST));chips();$('crateSel').value='';applyFilter();}
 cy.$(':selected').unselect();e.select();show(e);
 cy.animate({fit:{eles:e.closedNeighborhood(),padding:80}},{duration:matchMedia('(prefers-reduced-motion: reduce)').matches?0:350});
}
function setView(v){view=v;$('vMod').setAttribute('aria-pressed',v==='mod');$('vCrate').setAttribute('aria-pressed',v==='crate');
 if(v==='crate')$('info').innerHTML=`<h3>${L('ui.code.crate_view')}</h3><p>${L('ui.code.crate_view_p')}</p>`;build();}
chips();
$('crateSel').innerHTML+=G.crates.map(c=>`<option value="${esc(c.id)}">${esc(c.id)}</option>`).join('');
build();
$('vMod').onclick=()=>setView('mod');$('vCrate').onclick=()=>setView('crate');
$('tBin').onclick=e=>{showBins=!showBins;e.currentTarget.setAttribute('aria-pressed',showBins);if(view!=='mod')setView('mod');else build();};
$('tAct').onclick=e=>{showAct=!showAct;e.currentTarget.setAttribute('aria-pressed',showAct);if(view!=='mod')setView('mod');else build();};
$('crateSel').onchange=applyFilter;
$('chips').onclick=e=>{const b=e.target.closest('.chip');if(!b)return;const s=b.dataset.s;active.has(s)?active.delete(s):active.add(s);b.setAttribute('aria-pressed',active.has(s));applyFilter();};
$('reset').onclick=()=>{active=new Set(Object.keys(ST));chips();$('crateSel').value='';$('q').value='';if(view!=='mod')setView('mod');else{applyFilter();clear();}};
$('q').oninput=e=>{const q=e.target.value.trim().toLowerCase();if(!q||view!=='mod'){clear();return;}
 const set=cy.collection();G.nodes.filter(n=>n.name.includes(q)).forEach(n=>set.merge(cy.getElementById(n.id)));if(!set.length)return;
 cy.elements().addClass('dim').removeClass('hl');set.union(set.parent()).removeClass('dim').addClass('hl');cy.animate({fit:{eles:set,padding:60}},{duration:0});};
window.codeFocus=focus;
if(focusId)setTimeout(()=>focus(focusId),50);
};
