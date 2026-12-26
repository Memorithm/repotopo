/* Paths from entry points to answers, coloured by one evidence axis, with
   breaks, layer and evidence filters, and the comparison with the base
   revision. Data: window.TOPO.graph, .axes, .diff, .responses, .layers. */
window.initPaths=function(focusTo){
const T=window.TOPO,G=T.graph,U=window.TOPO_UI,{$,esc,ghA,md,L,EV,evChip,axisOf}=U;
const R=window.I18N.render,AXES=EV.AXES;
const nodeById=Object.fromEntries(G.nodes.map(n=>[n.id,n])),tById=Object.fromEntries(G.targets.map(t=>[t.id,t]));
const adj={};const link=(a,b)=>(adj[a]=adj[a]||new Set()).add(b);
G.edges.forEach(([a,b])=>link(a,b));G.targets.forEach(t=>t.uses.forEach(m=>link(t.id,m)));
const rank={produit:0,workflow:1};
const entries=G.targets.filter(t=>(t.kind==='bin'||t.kind==='example')&&t.uses.length).sort((a,b)=>(rank[a.status]??2)-(rank[b.status]??2)||a.id.localeCompare(b.id)).map(t=>t.id);
const label=id=>nodeById[id]?nodeById[id].name:(tById[id]?tById[id].name:id);
const issuesBy={};T.issues.filter(i=>!i.accepted&&i.node).forEach(i=>(issuesBy[i.node]=issuesBy[i.node]||[]).push(i));
const layers=(T.layers&&T.layers.layers)||[];
const lrank={proven:0,partial:1,stale:2,failed:3,absent:3,unknown:3};const isBreak=s=>s!=='proven'&&s!=='partial';
let cy=null,mode='paths',lastPaths=[],lastDraw=null,lastQuery=null;

function shortest(src,dst,k){
 if(src===dst)return[[src]];
 const dist={[src]:0},par={},q=[src];let h=0;
 while(h<q.length){const x=q[h++];if(dist[dst]!=null&&dist[x]>=dist[dst])break;
  for(const y of [...(adj[x]||[])].sort()){if(dist[y]==null){dist[y]=dist[x]+1;par[y]=[x];q.push(y);}else if(dist[y]===dist[x]+1)par[y].push(x);}}
 if(dist[dst]==null)return[];
 const out=[];const back=(n,acc)=>{if(out.length>=k)return;if(n===src){out.push([src,...acc]);return;}for(const p of par[n])back(p,[n,...acc]);};
 back(dst,[]);return out;
}
function bfsTree(src,keep,limit){
 const par={},seen=new Set([src]),q=[src];let h=0;
 while(h<q.length&&seen.size<5000){const x=q[h++];for(const y of adj[x]||[]){if(!seen.has(y)){seen.add(y);par[y]=x;q.push(y);}}}
 const nodes=new Set([src]),edges=new Set();
 const targets=[...seen].filter(n=>n!==src&&(!keep||keep.has(n)));
 for(const n of targets.slice(0,limit)){let c=n;while(c!==src&&par[c]){edges.add(par[c]+'>'+c);nodes.add(c);c=par[c];}}
 return{nodes,edges};
}
function stateCol(s){return EV.COL[s]||EV.COL.unknown;}
function style(){return[
 {selector:'node',style:{'background-color':'data(col)',label:'data(label)',color:'#f6eff8','font-size':10,'text-valign':'bottom','text-margin-y':3,'text-outline-color':'#160d1a','text-outline-width':2,width:'data(sz)',height:'data(sz)','border-width':2,'border-color':'#160d1a'}},
 {selector:'node[kind="tgt"]',style:{shape:'diamond'}},
 {selector:'node[root=1]',style:{'border-color':'#f6eff8','border-width':3}},
 {selector:'node[dst=1]',style:{'border-color':'#ff8fa3','border-width':4}},
 {selector:'node[chg=1]',style:{'underlay-color':'#fbb315','underlay-opacity':.45,'underlay-padding':5}},
 {selector:'edge',style:{width:2,'line-color':'data(col)','target-arrow-color':'data(col)','target-arrow-shape':'triangle','curve-style':'bezier','arrow-scale':.8,opacity:.9}},
 {selector:'edge[brk=1]',style:{width:4,'line-style':'dashed','label':'data(blabel)','font-size':9,color:'#ff8fa3','text-background-color':'#160d1a','text-background-opacity':.9,'text-background-padding':2}},
 {selector:'edge[diff="add"]',style:{width:3,'line-color':'#3fbf5f','target-arrow-color':'#3fbf5f'}},
 {selector:'edge[diff="del"]',style:{width:3,'line-style':'dashed','line-color':'#ff4d6d','target-arrow-color':'#ff4d6d',opacity:.8}},
 {selector:'.faded',style:{opacity:.12}},
 {selector:':selected',style:{'border-color':'#ff8fa3','border-width':4,'line-color':'#ff8fa3','target-arrow-color':'#ff8fa3'}}
];}
function draw(nodes,edges,opts){
 lastDraw={nodes:[...nodes],edges:edges.map(e=>({...e})),root:opts.root||null,destination:opts.dst||null};
 const axis=$('pAxis').value;const els=[];
 nodes.forEach(id=>{const isT=!!tById[id];const st=axisOf(isT?'nodes':'nodes',id,axis).s;
  els.push({data:{id,label:label(id),col:stateCol(st),kind:isT?'tgt':'mod',sz:isT?16:22,root:id===opts.root?1:0,dst:id===opts.dst?1:0,chg:(opts.chg||new Set()).has(id)?1:0}});});
 edges.forEach(e=>{const [a,b]=e.id.split('>');if(!nodes.has(a)||!nodes.has(b))return;
  const st=e.diff==='del'?'unknown':axisOf('edges',e.id,axis).s;
  els.push({data:{id:'e:'+e.id,source:a,target:b,col:stateCol(st),brk:e.brk?1:0,blabel:e.brk?L('ui.paths.break'):'',diff:e.diff||''}});});
 if(cy)cy.destroy();
 cy=cytoscape({container:$('pcy'),elements:els,style:style(),wheelSensitivity:.25,minZoom:.1,maxZoom:3,
  layout:opts.root?{name:'breadthfirst',directed:true,roots:[opts.root],spacingFactor:1.1,animate:false}:{name:'concentric',concentric:n=>n.degree(),levelWidth:()=>2,animate:false}});
 cy.on('tap','node',e=>nodeInfo(e.target.id()));cy.on('tap','edge',e=>edgeInfo(e.target.id().slice(2)));
 legend();
}
function legend(){
 const axis=$('pAxis').value;
 $('pLegend').innerHTML=`<span class="k">${esc(L('ev.axis.'+axis))} :</span> `+EV.STATES.map(s=>`<span class="chip" style="cursor:default"><i style="background:${stateCol(s)}"></i>${EV.GLYPH[s]} ${esc(L('ev.state.'+s))}</span>`).join(' ');
}
function axesTable(kind,id){
 return `<table class="axes">${AXES.map(a=>{const x=axisOf(kind,id,a);const ref=x.ref||{};
  const src=ref.path?ghA(ref.path,ref.line):ref.receipt?`<span class="k">${esc(L('ui.paths.receipt',{id:ref.receipt,sha:(ref.sha||'').slice(0,12)}))}</span>${ref.source&&ref.source.url?` <a href="${esc(ref.source.url)}" target="_blank" rel="noopener noreferrer">${esc(L('ui.paths.run'))}</a>`:''}${ref.entry?` <code>${esc(ref.entry)}</code>`:''}`:'';
  return `<tr><th>${esc(L('ev.axis.'+a))}</th><td>${evChip(x.s)}</td><td>${esc(R(x.why||{k:`ev.${a}.none`}))}${src?'<br>'+src:''}</td></tr>`;}).join('')}</table>`;
}
function edgeInfo(id){
 const [a,b]=id.split('>');const inf=(G.edge_info||{})[id];
 const added=((T.diff||{}).edges_added||[]).some(([x,y])=>x===a&&y===b),removed=((T.diff||{}).edges_removed||[]).some(([x,y])=>x===a&&y===b);
 $('pinfo').innerHTML=`<h3><code>${esc(label(a))}</code> → <code>${esc(label(b))}</code></h3><p class="k">${esc(a)} → ${esc(b)}</p>
 ${inf?`<p>${L('ui.paths.code')} ${ghA(inf[0],inf[1])} <span class="k">(${esc(L('ev.how.'+(inf[2]||'path')))})</span></p>`:removed?`<p class="bad">${L('ui.paths.removed')}</p>`:`<p class="k">${L('ui.paths.no_line')}</p>`}
 ${added?`<p class="ok">${L('ui.paths.added')}</p>`:''}${removed?'':axesTable('edges',id)}
 <p class="k">${L('ui.paths.ci_note')}</p>`;
}
function nodeInfo(id){
 const n=nodeById[id],t=tById[id],iss=issuesBy[id]||[];
 const tests=n&&n.tests&&n.tests.length?`<details><summary>${L('ui.paths.tests_n',{n:n.unit_tests,ign:n.ignored_tests||0})}</summary><ul>${n.tests.slice(0,30).map(([nm,p,l,ig])=>`<li>${ghA(p,l)} <code>${esc(nm)}</code>${ig?` <span class="k">(${L('ui.paths.ignored')})</span>`:''}</li>`).join('')}</ul></details>`:'';
 const unres=(n||t||{}).unresolved||[];
 $('pinfo').innerHTML=`<h3>${esc(label(id))}</h3><p class="k">${esc(id)}</p>${n?`<p>${ghA(n.path,n.decl_line)}</p>`:t?`<p>${ghA(t.path)}</p>`:''}
 ${axesTable('nodes',id)}${tests}
 ${unres.length?`<details><summary>${L('ui.paths.unresolved_n',{n:unres.length})}</summary><ul>${unres.map(u=>`<li><code>${esc(u.ref)}</code> ${ghA(u.path,u.line)}</li>`).join('')}</ul><p class="k">${L('ui.paths.unresolved_p')}</p></details>`:''}
 ${iss.length?`<p class="k">${L('ui.layer.issues')}</p><ul>${iss.map(i=>`<li><span class="tag" title="${esc(impactWhy(i))}">${L('ui.issue.impact',{n:i.impact})}</span> ${md(i.title)}</li>`).join('')}</ul>`:''}
 <p><button data-paths-to="${esc(id)}">${L('ui.paths.to_here')}</button> ${n?`<button data-focus="${esc(id)}">${L('ui.issue.see_graph')}</button>`:''}</p>`;
}
function impactWhy(i){return (i.impact_why||[]).map(([k,v])=>`${L('ui.impact.'+k)} ${v}`).join(' + ');}
function pathRow(p,i){
 const axis=$('pAxis').value;
 const hops=p.slice(1).map((b,j)=>{const a=p[j],st=axisOf('edges',a+'>'+b,axis).s;return `<span title="${esc(L('ev.state.'+st))}" style="color:${stateCol(st)}">${EV.GLYPH[st]}→</span><code>${esc(label(b))}</code>`;}).join(' ');
 return `<li><button class="plain" data-path="${i}"><code>${esc(label(p[0]))}</code> ${hops}</button></li>`;
}
function findPaths(){
 mode='paths';lastPaths=[];lastDraw=null;$('pDiff').setAttribute('aria-pressed',false);
 const src=$('pFrom').value,dstQ=$('pTo').value.trim(),axis=$('pAxis').value;
 const dst=dstQ?resolveId(dstQ):'';
 lastQuery={mode:'paths',source:src||null,destination_query:dstQ||null,destination:dst||null,axis,layer:$('pLayer').value||null,level:$('pLevel').value};
 const layer=layers.find(l=>l.id===$('pLayer').value);const keep=layer?new Set(layer.code):null;
 if(dstQ&&!dst){$('pinfo').innerHTML=`<p class="bad">${L('ui.paths.unknown',{q:esc(dstQ)})}</p>`;return;}
 if(!dst){
  const root=src||entries[0];if(!root){$('pinfo').innerHTML=`<p class="k">${L('ui.paths.reach_p')}</p>`;return;}
  const {nodes,edges}=bfsTree(root,keep,90);const lvl=$('pLevel').value;
  const es=[...edges].filter(e=>lvl==='all'||lrank[axisOf('edges',e,axis).s]<=(lvl==='proven'?0:1)).map(id=>({id}));
  draw(nodes,es,{root});
  $('pinfo').innerHTML=`<h3>${L('ui.paths.reach',{n:nodes.size-1})}</h3><p class="k">${L('ui.paths.reach_p')}</p>`;return;}
 let starts=[src];if(!src)starts=entries;
 let paths=[];for(const s of starts){paths=shortest(s,dst,5);if(paths.length)break;}
 lastPaths=paths;
 if(!paths.length){
  const n=nodeById[dst];const users=n?[...new Set([...n.in_lib,...n.in_x,...n.in_bin,...n.in_ex,...n.in_test,...(n.in_unit||[]).filter(x=>nodeById[x]||tById[x])])]:[];
  const nodes=new Set([dst,...users]);draw(nodes,users.filter(u=>(adj[u]||new Set()).has(dst)).map(u=>({id:u+'>'+dst})),{dst});
  $('pinfo').innerHTML=`<h3>${L('ui.paths.none',{dst:esc(label(dst))})}</h3><p>${L('ui.paths.none_p',{n:users.length})}</p>`;nodeInfoAppend(dst);return;}
 const nodes=new Set(),edges=new Map();
 paths.forEach(p=>{p.forEach(x=>nodes.add(x));let broke=false;p.slice(1).forEach((b,j)=>{const id=p[j]+'>'+b;const st=axisOf('edges',id,axis).s;const brk=!broke&&isBreak(st);if(brk)broke=true;const e=edges.get(id)||{id};e.brk=e.brk||brk;edges.set(id,e);});});
 draw(nodes,[...edges.values()],{root:paths[0][0],dst});
 const brk=paths.map(p=>p.slice(1).findIndex((b,j)=>isBreak(axisOf('edges',p[j]+'>'+b,axis).s)));
 $('pinfo').innerHTML=`<h3>${L('ui.paths.found',{n:paths.length,len:paths[0].length-1})}</h3><p class="k">${L('ui.paths.axis_p',{axis:esc(L('ev.axis.'+axis))})}</p><ol>${paths.map(pathRow).join('')}</ol>
 ${brk.every(b=>b<0)?`<p class="ok">${L('ui.paths.all_proven')}</p>`:`<p class="bad">${L('ui.paths.first_break')}</p>`}<p class="k">${L('ui.paths.click')}</p>`;
}
function nodeInfoAppend(id){const keep=$('pinfo').innerHTML;nodeInfo(id);$('pinfo').innerHTML=keep+$('pinfo').innerHTML;}
function resolveId(q){
 if(nodeById[q]||tById[q])return q;const low=q.toLowerCase();
 const ids=[...G.nodes.map(n=>n.id),...G.targets.map(t=>t.id)];
 const hits=ids.filter(i=>i.toLowerCase().endsWith('::'+low)||i.toLowerCase().endsWith(':'+low));
 const any=hits.length?hits:ids.filter(i=>i.toLowerCase().includes(low));return any.sort((a,b)=>a.length-b.length)[0]||'';
}
function showDiff(){
 const D=T.diff;if(!D)return;mode='diff';lastPaths=[];lastDraw=null;lastQuery={mode:'diff',axis:$('pAxis').value};$('pDiff').setAttribute('aria-pressed',true);
 const add=(D.edges_added||[]).map(([a,b])=>({id:a+'>'+b,diff:'add'})),del=(D.edges_removed||[]).map(([a,b])=>({id:a+'>'+b,diff:'del'}));
 const chg=new Set((D.evidence_changes||[]).filter(c=>c.kind==='node').map(c=>c.id));
 const nodes=new Set();[...add,...del].forEach(e=>e.id.split('>').forEach(x=>nodes.add(x)));chg.forEach(x=>nodes.add(x));
 [...nodes].forEach(x=>{if(!nodeById[x]&&!tById[x])nodes.delete(x);});
 draw(nodes,[...add,...del],{chg});
 const ec=D.evidence_changes||[];
 $('pinfo').innerHTML=`<h3>${L('ui.paths.diff_title',{base:esc(D.base.short)})}</h3>
 <p><span class="ok">+${add.length}</span> / <span class="bad">−${del.length}</span> ${L('ui.paths.diff_links')} · ${L('ui.paths.diff_ev',{n:ec.length})}</p>
 ${add.length?`<p class="k">${L('ui.paths.added_l')}</p><ul>${add.slice(0,20).map(e=>`<li><button class="plain" data-edge="${esc(e.id)}"><code>${esc(e.id.replace('>',' → '))}</code></button></li>`).join('')}</ul>`:''}
 ${del.length?`<p class="k">${L('ui.paths.removed_l')}</p><ul>${del.slice(0,20).map(e=>`<li><code>${esc(e.id.replace('>',' → '))}</code></li>`).join('')}</ul>`:''}
 ${ec.length?`<p class="k">${L('ui.paths.ev_changes')}</p><ul>${ec.slice(0,30).map(c=>`<li><code>${esc(c.id)}</code> ${esc(L('ev.axis.'+c.axis))} : ${evChip(c.from)} → ${evChip(c.to)}</li>`).join('')}</ul>`:''}
 ${!add.length&&!del.length&&!ec.length?`<p class="k">${L('ui.paths.diff_none')}</p>`:''}`;
}
/* controls */
$('pFrom').innerHTML=`<option value="">${esc(L('ui.paths.any_entry'))}</option>`+entries.map(id=>`<option value="${esc(id)}">${esc(id)}${tById[id].status==='produit'?' ★':''}</option>`).join('');
$('pFrom').value='';
$('pToList').innerHTML=[...(T.responses||[]),...G.nodes.map(n=>n.id)].map(id=>`<option value="${esc(id)}">`).join('');
$('pAxis').innerHTML=AXES.map(a=>`<option value="${a}">${esc(L('ev.axis.'+a))}</option>`).join('');$('pAxis').value='tested';
$('pLayer').innerHTML=`<option value="">${esc(L('ui.paths.all_layers'))}</option>`+layers.map(l=>`<option value="${esc(l.id)}">${esc(l.id)}</option>`).join('');
$('pLevel').innerHTML=['all','partial','proven'].map(v=>`<option value="${v}">${esc(L('ui.paths.level_'+v))}</option>`).join('');
$('pDiff').hidden=!T.diff;
if(T.responses&&T.responses.length)$('pTo').value=T.responses[0];
$('pGo').onclick=findPaths;$('pTo').onkeydown=e=>{if(e.key==='Enter')findPaths();};
$('pAxis').onchange=()=>mode==='diff'?showDiff():findPaths();$('pLevel').onchange=findPaths;$('pLayer').onchange=findPaths;$('pFrom').onchange=findPaths;
$('pDiff').onclick=()=>mode==='diff'?findPaths():showDiff();
$('pinfo').onclick=e=>{const p=e.target.closest('[data-path]');if(p&&cy){const path=lastPaths[+p.dataset.path];cy.elements().addClass('faded');path.forEach((x,j)=>{cy.getElementById(x).removeClass('faded');if(j)cy.getElementById('e:'+path[j-1]+'>'+x).removeClass('faded');});return;}
 const ed=e.target.closest('[data-edge]');if(ed){edgeInfo(ed.dataset.edge);return;}
 const to=e.target.closest('[data-paths-to]');if(to){$('pTo').value=to.dataset.pathsTo;$('pFrom').value='';findPaths();return;}
 const f=e.target.closest('[data-focus]');if(f){window.__focus=f.dataset.focus;location.hash='code';}};
window.pathsTo=id=>{$('pTo').value=id;$('pFrom').value='';findPaths();};
window.TOPO_PATH_EXPORT.bind(T,window.I18N,()=>({query:lastQuery,drawn_graph:lastDraw,paths:lastPaths.map(p=>[...p]),limits:{shortest_paths_per_selected_entry:5,reach_tree_targets:90,bfs_tree_nodes:5000},scope:'displayed query only; complete graph exported separately'}));
if(focusTo){window.pathsTo(focusTo);}else findPaths();
};
