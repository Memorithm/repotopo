/* repotopo report: every view except the 3D structure (graph3d.js), the 2D
   graph (code.js) and activations (r3.js). Data is in window.TOPO, texts in
   window.I18N (i18n.js). */
(function(){
const T=window.TOPO,{L,fmt}=window.I18N;
window.I18N.applyStatic();window.I18N.picker(document.getElementById('langSel'));
const $=id=>document.getElementById(id);
const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fr=fmt;
const md=s=>esc(s).replace(/`([^`]+)`/g,'<code>$1</code>');
const css=v=>getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const gh=(path,line)=>path?`https://github.com/${T.repo}/blob/${T.head.sha||'main'}/${path}${line?'#L'+line:''}`:null;
const ghA=(path,line)=>path?`<a href="${gh(path,line)}" target="_blank" rel="noopener"><code>${esc(path)}${line?':'+line:''}</code></a>`:'';
const SEV={'critique':[L('sev.critique'),'--sev-critique','■'],'élevé':[L('sev.eleve'),'--sev-eleve','▲'],'moyen':[L('sev.moyen'),'--sev-moyen','●'],'faible':[L('sev.faible'),'--sev-faible','○'],'info':[L('sev.info'),'--sev-info','i']};
const sevTag=s=>`<span class="sev" style="background:${css(SEV[s][1])}">${SEV[s][2]} ${SEV[s][0]}</span>`;
const ST={produit:[L('st.produit'),'--st-produit'],workflow:[L('st.workflow'),'--st-workflow'],bin_hors_ci:[L('st.bin_hors_ci'),'--st-bin'],api:[L('st.api'),'--st-api'],test_ci:[L('st.test_ci'),'--st-testci'],test_seul:[L('st.test_seul'),'--st-test'],lib_seul:[L('st.lib_seul'),'--st-dead'],orphelin:[L('st.orphelin'),'--st-dead']};
const LS={en_service:[L('ls.en_service'),'--st-produit'],lancable:[L('ls.lancable'),'--st-bin'],api:[L('ls.api'),'--st-api'],tests:[L('ls.tests'),'--st-test'],non_atteint:[L('ls.non_atteint'),'--st-dead'],doc:[L('ls.doc'),'--sev-faible']};
const EV={AXES:['declared','compiled','tested','observed','decision','efficacy'],STATES:['proven','partial','failed','absent','stale','unknown'],
 COL:{proven:'#3fbf5f',partial:'#f2b233',failed:'#ff4d6d',absent:'#b0475f',stale:'#8f7aa8',unknown:'#5b4766'},
 GLYPH:{proven:'✓',partial:'◐',failed:'✗',absent:'∅',stale:'⌛',unknown:'?'}};
const AXD=T.axes||{nodes:{},edges:{}};
const axisOf=(kind,id,a)=>((AXD[kind]||{})[id]||{})[a]||{s:'unknown',why:{k:`ev.${a}.none`}};
const evChip=s=>`<span class="ev" style="--c:${EV.COL[s]||EV.COL.unknown}" title="${esc(L('ev.state.'+s))}">${EV.GLYPH[s]||'?'} ${esc(L('ev.state.'+s))}</span>`;
const evDots=id=>`<span class="evdots">${EV.AXES.map(a=>{const x=axisOf('nodes',id,a);return `<i style="background:${EV.COL[x.s]}" title="${esc(L('ev.axis.'+a))} : ${esc(L('ev.state.'+x.s))}"></i>`;}).join('')}</span>`;
window.TOPO_UI={$,esc,fr,md,css,gh,ghA,ST,SEV,sevTag,L,EV,axisOf,evChip,evDots};
const live=T.issues.filter(i=>!i.accepted);
const WIRING=['orphan_module','unwired_island','unreached_module','unwired_layer'];
const M=T.metrics,D=T.diff||{},BM=D.base_metrics||{};

/* ---------- header ---------- */
function headline(){
 const n=(D.new||[]).length,r=(D.resolved||[]).length;
 const who=T.head.pr?L('ui.head.pr',{pr:T.head.pr}):L('ui.head.commit',{sha:T.head.short});
 let first;
 if(!T.diff)first=L('ui.head.prio',{n:M.critique+M.eleve});
 else if(n)first=r?L('ui.head.introduces_resolves',{who,n,r}):L('ui.head.introduces',{who,n});
 else if(r)first=L('ui.head.resolves',{who,r});
 else first=L('ui.head.nochange',{who});
 const top=live.filter(i=>i.severity==='critique'||i.severity==='élevé');
 const cats={};top.forEach(i=>cats[i.category]=(cats[i.category]||0)+1);
 const lead=Object.entries(cats).sort((a,b)=>b[1]-a[1]).slice(0,2).map(([c,n])=>`${n} × ${c.toLowerCase()}`).join(', ');
 const rest=top.length?L('ui.head.open',{n:top.length,lead}):L('ui.head.none_open');
 first=first[0].toUpperCase()+first.slice(1);
 $('headline').textContent=L('ui.head.line',{first,rest});
 const langs=Object.keys(T.languages||{}).length?' ('+Object.entries(T.languages).map(([k,v])=>L('ui.head.lang_pkgs',{lang:k,n:v})).join(', ')+')':'';
 $('subline').innerHTML=`<span class="score" style="--c:${T.score>=75?'#0aac23':T.score>=50?'#fbb315':'#dc3c3d'}" title="${esc(L('ui.head.score'))}">${T.score}</span><span>${L('ui.head.sub',{
  repo:`<code>${esc(T.repo)}</code>`,ref:T.head.ref?`, <code>${esc(T.head.ref)}</code>`:'',
  commit:`<a href="https://github.com/${T.repo}/commit/${esc(T.head.sha)}" target="_blank" rel="noopener"><code>${esc(T.head.short)}</code></a>`,
  date:esc(T.head.date),subject:esc(T.head.subject),modules:fr(M.modules),bins:fr(M.bins),workflows:fr(M.workflows),loc:fr(M.loc),langs:esc(langs),
  generated:esc(T.generated_at.replace('T',' ').replace('Z',' UTC'))})}</span>`;
 const nb=M.critique+M.eleve;if(nb){const a=document.querySelector('nav a[data-v=sante]');a.innerHTML+=`<span class="n" title="${esc(L('ui.head.prio_title'))}">${nb}</span>`;}
 const ext=Object.entries(T.external.repos||{}).map(([k,v])=>`${esc(k)} <code>${esc(v||'?')}</code>`).join(', ')||esc(L('ui.none'));
 $('foot').innerHTML=L('ui.foot',{profile:T.profile?L('ui.foot.profile'):'',ext,when:T.external.generated_at?L('ui.foot.when',{date:esc(T.external.generated_at)}):'',evidence:Object.values(T.evidence||{}).map(esc).join(' ; ')});
}

/* ---------- health ---------- */
function spark(key,bad){
 const pts=T.history.map(h=>h.metrics[key]).filter(v=>v!=null);if(pts.length<2)return'';
 const w=140,h=26,mn=Math.min(...pts),mx=Math.max(...pts),sx=i=>i*(w-6)/(pts.length-1)+3,sy=v=>mx===mn?h/2:h-3-(v-mn)/(mx-mn)*(h-6);
 const d=pts.map((v,i)=>(i?'L':'M')+sx(i).toFixed(1)+','+sy(v).toFixed(1)).join('');
 return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true"><path d="${d}" fill="none" stroke="#8f7aa8" stroke-width="2" stroke-linejoin="round"/><circle cx="${sx(pts.length-1)}" cy="${sy(pts.at(-1))}" r="3" fill="${bad?'#ff8fa3':'#f6eff8'}"/></svg>`;
}
function kpis(){
 const K=[['critique',L('ui.kpi.critique'),1],['eleve',L('ui.kpi.eleve'),1],['orphelins',L('ui.kpi.orphelins'),1],['tests_seuls',L('ui.kpi.tests_seuls'),1],['non_atteints',L('ui.kpi.non_atteints'),1],['jamais_lances',L('ui.kpi.jamais_lances'),1],['cycles',L('ui.kpi.cycles'),1],['modules',L('ui.kpi.modules'),0]];
 $('kpis').innerHTML=K.map(([k,l,bad])=>{const v=M[k],b=BM[k];const d=b==null?'':v-b;
  const ds=d===''||d===0?'':`<span class="d ${(d>0)===!!bad?'up':'down'}">${d>0?'+':''}${d}</span>`;
  return `<div><b>${fr(v)}${ds}</b><span>${l}</span>${spark(k,bad&&v>0)}</div>`;}).join('');
}
function lastMerge(){
 const el=$('lastmerge');
 if(!T.diff){el.innerHTML=`<h3>${L('ui.last.title')}</h3><p class="k">${L('ui.last.nobase')}</p>`;return;}
 const n=D.new||[],r=D.resolved||[];
 const sc=(D.status_changes||[]);
 const item=i=>`<li>${SEV[i.severity][2]} ${md(i.title)}</li>`;
 el.innerHTML=`<h3>${L('ui.last.since',{base:`<code>${esc(D.base.short)}</code>`,date:esc(D.base.date)})}</h3>
 <p>${n.length?`<b class="bad">${L('ui.last.introduced_n',{n:n.length})}</b>`:`<span class="ok">${L('ui.last.none_introduced')}</span>`} · ${L('ui.last.resolved_n',{n:r.length})} · ${L('ui.last.loc',{loc:(D.loc_delta>=0?'+':'')+fr(D.loc_delta)})}</p>
 ${n.length?`<p class="k">${L('ui.last.introduced')}</p><ul>${n.slice(0,8).map(item).join('')}${n.length>8?`<li>${L('ui.last.more_new',{n:n.length-8})}</li>`:''}</ul>`:''}
 ${r.length?`<p class="k">${L('ui.last.resolved')}</p><ul>${r.slice(0,6).map(i=>`<li class="ok">✓ <span style="color:var(--ink)">${md(i.title)}</span></li>`).join('')}</ul>`:''}
 ${(D.modules_added||[]).length?`<p class="k">${L('ui.last.mod_added')}</p><p>${D.modules_added.map(m=>`<code>${esc(m)}</code>`).join(', ')}</p>`:''}
 ${(D.modules_removed||[]).length?`<p class="k">${L('ui.last.mod_removed')}</p><p>${D.modules_removed.map(m=>`<code>${esc(m)}</code>`).join(', ')}</p>`:''}
 ${(D.flags_added||[]).length?`<p class="k">${L('ui.last.flags')}</p><p>${D.flags_added.slice(0,10).map(m=>`<code>${esc(m)}</code>`).join(', ')}</p>`:''}
 ${(D.edges_added||[]).length||(D.edges_removed||[]).length||(D.evidence_changes||[]).length?`<p><a href="#chemins" data-diff="1">${L('ui.last.links',{a:(D.edges_added||[]).length,r:(D.edges_removed||[]).length,e:(D.evidence_changes||[]).length})}</a></p>`:''}
 ${sc.length?`<p class="k">${L('ui.last.wiring')}</p><ul>${sc.slice(0,8).map(c=>`<li class="${c.better?'ok':'bad'}">${c.better?'↑':'↓'} <span style="color:var(--ink)"><code>${esc(c.id)}</code> : ${esc(ST[c.from][0])} → ${esc(ST[c.to][0])}</span></li>`).join('')}</ul>`:''}`;
}
function fronts(){
 const rec=Object.entries(T.activity.recent);const byCrate={};
 rec.forEach(([id,n])=>{const c=id.includes('::')?id.split('::')[0]:id.split(':')[1];byCrate[c]=(byCrate[c]||0)+n;});
 const top=rec.sort((a,b)=>b[1]-a[1]).slice(0,8);
 const unwired=live.filter(i=>i.recent>0&&WIRING.includes(i.cat)).slice(0,6);
 const fams=T.layers.families.filter(f=>f.recent>0).slice(0,6);
 $('fronts').innerHTML=`<h3>${L('ui.fronts.title',{days:T.activity.days})}</h3>
 <p class="k">${L('ui.fronts.layers')}</p><p>${fams.map(f=>`<button class="pill" style="--c:${css(LS[(T.layers.layers.find(l=>l.id===f.latest)||{}).state||'doc'][1])}" data-layer="${esc(f.latest)}">${esc(f.latest)} · ${L('ui.changes_n',{n:f.recent})}</button>`).join(' ')||`<span class="k">${L('ui.none')}</span>`}</p>
 <p class="k">${L('ui.fronts.items')}</p><ul>${top.map(([id,n])=>`<li><code>${esc(id)}</code> <span class="k">${L('ui.commits_n',{n})}</span></li>`).join('')}</ul>
 ${unwired.length?`<p class="k">${L('ui.fronts.unwired')}</p><ul>${unwired.map(i=>`<li class="bad"><span style="color:var(--ink)">${md(i.title)}</span></li>`).join('')}</ul>`:''}`;
 $('fronts').onclick=e=>{const b=e.target.closest('[data-layer]');if(b){location.hash='couches';setTimeout(()=>layerInfo(b.dataset.layer),0);}};
}
const filt={sev:new Set(['critique','élevé','moyen','faible','info']),cat:'',crate:'',q:'',onlyNew:false,acc:false,limit:60};
function issueCrate(i){return i.node?(i.node.includes('::')?i.node.split('::')[0]:i.node.split(':')[1]):(i.path&&i.path.startsWith('crates/')?i.path.split('/')[1]:'');}
function impactWhy(i){return (i.impact_why||[]).map(([k,v])=>`${L('ui.impact.'+k)} ${v}`).join(' + ');}
function issueHtml(i){
 const loc=i.path?ghA(i.path,i.line):'';
 const links=i.links&&i.links.length?`<details><summary>${L('ui.issue.links_n',{n:i.links.length})}</summary>${i.links.map(l=>`<div class="link">→ ${md(l.label)} ${ghA(l.path)}<br><span class="k">${esc(l.reasons.join(' ; '))}</span><br><code>${esc(l.code)}</code></div>`).join('')}</details>`:'';
 return `<article class="issue" style="--c:${css(SEV[i.severity][1])}"><h3>${sevTag(i.severity)}${i.new?`<span class="new">${L('ui.issue.new')}</span>`:''}<span>${md(i.title)}</span></h3>
 <div class="meta">${i.impact!=null?`<span class="tag" title="${esc(impactWhy(i))}">${L('ui.issue.impact',{n:i.impact})}</span>`:''}${i.node?evDots(i.node):''}<span>${esc(i.category)}</span>${i.since?`<span>${L('ui.issue.since',{date:esc(i.since)})}</span>`:''}${i.recent?`<span>${L('ui.issue.recent',{n:i.recent})}</span>`:''}${i.accepted?`<span class="ok">${L('ui.issue.accepted',{why:esc(i.accepted)})}</span>`:''}</div>
 <p style="margin:6px 0 0">${md(i.detail)}</p><p class="fix"><b>${L('ui.issue.fix')}</b> ${md(i.fix)}</p>
 <div class="meta">${loc}${i.node?`<button data-focus="${esc(i.node)}" style="min-height:30px;padding:2px 10px">${L('ui.issue.see_graph')}</button><button data-paths="${esc(i.node)}" style="min-height:30px;padding:2px 10px">${L('ui.issue.see_paths')}</button>`:''}<span class="k" title="${esc(L('ui.issue.key'))}">${esc(i.key)}</span></div>${links}</article>`;
}
function renderIssues(){
 const q=filt.q.toLowerCase();
 const rows=T.issues.filter(i=>(filt.acc||!i.accepted)&&filt.sev.has(i.severity)&&(!filt.cat||i.category===filt.cat)&&(!filt.crate||issueCrate(i)===filt.crate)&&(!filt.onlyNew||i.new)&&(!q||(i.title+' '+i.detail+' '+i.key).toLowerCase().includes(q)));
 $('icount').textContent=L('ui.issues.count',{n:rows.length,total:T.issues.length});
 $('issues').innerHTML=rows.slice(0,filt.limit).map(issueHtml).join('')||`<p class="k">${L('ui.issues.none')}</p>`;
 $('more').hidden=rows.length<=filt.limit;
}
function initIssues(){
 window.TOPO_EXPORT.bind(T,window.I18N);
 const cnt={};live.forEach(i=>cnt[i.severity]=(cnt[i.severity]||0)+1);
 $('sevchips').innerHTML=Object.keys(SEV).map(s=>`<button class="chip" data-sev="${s}" aria-pressed="true"><i style="background:${css(SEV[s][1])}"></i>${SEV[s][2]} ${SEV[s][0]} · ${cnt[s]||0}</button>`).join('');
 $('sevchips').onclick=e=>{const b=e.target.closest('[data-sev]');if(!b)return;const s=b.dataset.sev;filt.sev.has(s)?filt.sev.delete(s):filt.sev.add(s);b.setAttribute('aria-pressed',filt.sev.has(s));filt.limit=60;renderIssues();};
 const cats=[...new Set(T.issues.map(i=>i.category))].sort();
 $('catSel').innerHTML+=cats.map(c=>`<option>${esc(c)}</option>`).join('');
 $('crateF').innerHTML+=T.graph.crates.map(c=>`<option>${esc(c.id)}</option>`).join('');
 $('catSel').onchange=e=>{filt.cat=e.target.value;renderIssues();};
 $('crateF').onchange=e=>{filt.crate=e.target.value;renderIssues();};
 $('iq').oninput=e=>{filt.q=e.target.value;renderIssues();};
 $('onlyNew').onclick=e=>{filt.onlyNew=!filt.onlyNew;e.currentTarget.setAttribute('aria-pressed',filt.onlyNew);renderIssues();};
 $('showAcc').onclick=e=>{filt.acc=!filt.acc;e.currentTarget.setAttribute('aria-pressed',filt.acc);renderIssues();};
 $('more').onclick=()=>{filt.limit+=60;renderIssues();};
 document.body.addEventListener('click',e=>{const b=e.target.closest('[data-focus]');if(b){window.__focus=b.dataset.focus;location.hash='code';if(window.codeFocus)window.codeFocus(b.dataset.focus);}});
 renderIssues();
}

/* ---------- links ---------- */
function liaisons(){
 const groups={},nolink=[];
 live.forEach(i=>{if(!WIRING.includes(i.cat))return;
  if(!i.links.length){nolink.push(i);return;}
  const l=i.links[0];(groups[l.host]=groups[l.host]||{label:l.label,path:l.path,items:[]}).items.push({i,l});});
 const order=Object.entries(groups).sort((a,b)=>b[1].items.length-a[1].items.length||b[1].items[0].l.score-a[1].items[0].l.score);
 const render=q=>{q=q.toLowerCase();let shown=0;
  $('lots').innerHTML=order.map(([h,g],k)=>{const its=g.items.filter(({i,l})=>!q||(i.title+l.label+l.code).toLowerCase().includes(q));if(!its.length)return'';shown+=its.length;
   return `<div class="lot"><h3>${L('ui.lot.title',{k:k+1,n:its.length,host:md(g.label)})}</h3><p class="k">${ghA(g.path)}</p><ol>${its.map(({i,l})=>`<li>${sevTag(i.severity)} ${md(i.title)} <span class="k">(score ${fr(l.score,1)} : ${esc(l.reasons.join(' ; '))})</span><br><code>${esc(l.code)}</code> ${i.node?`<button data-focus="${esc(i.node)}" style="min-height:28px;padding:1px 9px">${L('ui.lot.graph')}</button>`:''}</li>`).join('')}</ol></div>`;}).join('')||`<p class="k">${L('ui.lot.none')}</p>`;
  $('lcount').textContent=L('ui.lot.count',{n:shown,hosts:order.length});};
 render('');$('lq').oninput=e=>render(e.target.value);
 const nodes=Object.fromEntries(T.graph.nodes.map(n=>[n.id,n]));
 $('nolink').innerHTML=nolink.map(i=>{const n=nodes[i.node]||{};return `<tr><td>${i.node?`<code>${esc(i.node)}</code>`:esc(i.title)}</td><td>${esc(i.category)}</td><td class="n">${n.loc?fr(n.loc):''}</td><td>${esc(i.since||'')}</td></tr>`;}).join('')||'<tr><td colspan="4" class="k">'+esc(L('ui.none'))+'</td></tr>';
}

/* ---------- layers ---------- */
const LMAP=Object.fromEntries(T.layers.layers.map(l=>[l.id,l]));
function couches(){
 window.TOPO_LAYER_EXPORT.bind(T,window.I18N);
 const F=T.layers.families,LL=T.layers.layers;
 const cnt={};LL.forEach(l=>cnt[l.state]=(cnt[l.state]||0)+1);
 $('couchesSub').textContent=L('ui.layers.sub',{n:LL.length,fams:F.length,live:cnt.en_service||0,dead:(cnt.tests||0)+(cnt.non_atteint||0)});
 $('layerLegend').innerHTML=Object.entries(LS).map(([k,v])=>`<span><i style="background:${css(v[1])}"></i>${v[0]} · ${cnt[k]||0}</span>`).join('')+`<span><i style="background:transparent;box-shadow:0 0 0 2px #f6eff8 inset"></i>${L('ui.layers.latest_live')}</span>`;
 $('fams').innerHTML=F.map(f=>`<div class="fam"><div><h3>${esc(f.family)}</h3><span class="k">${L('ui.layers.n',{n:f.members.length})}${f.latest_live?` · ${L('ui.layers.live',{id:esc(f.latest_live)})}`:''}${f.recent?` · ${L('ui.issue.recent',{n:f.recent})}`:''}</span></div><div class="pills">${f.members.map(id=>{const l=LMAP[id];return `<button class="pill${id===f.latest_live?' live':''}" style="--c:${css(LS[l.state][1])}" data-layer="${esc(id)}" title="${esc(LS[l.state][0])}">${esc(id)}</button>`;}).join('')}</div></div>`).join('');
 $('fams').onclick=e=>{const b=e.target.closest('[data-layer]');if(b)layerInfo(b.dataset.layer);};
}
function layerInfo(id){
 const l=LMAP[id];if(!l)return;
 const li=(a,f)=>a.length?`<ul>${a.slice(0,25).map(x=>`<li>${f?f(x):esc(x)}</li>`).join('')}${a.length>25?`<li>${L('ui.more_n',{n:a.length-25})}</li>`:''}</ul>`:`<p class="k">${L('ui.none')}</p>`;
 const iss=live.filter(i=>i.key==='couche:'+id||l.code.includes(i.node));
 const obs=[...new Set([...(l.code||[]),...(l.flag_refs||[]).map(f=>f.target)])].filter(x=>T.axes?.nodes?.[x]?.observed?.s==='proven');
 const maps=T.maps.filter(m=>m.layer===id),snaps=T.snapshots.filter(s=>s.layer===id);
 $('layerInfo').innerHTML=`<h3>${L('ui.layer.title',{id:esc(id)})}</h3><p><span class="tag" style="background:${css(LS[l.state][1])}">${esc(LS[l.state][0])}</span>${l.last?` <span class="k">${L('ui.layer.last',{date:esc(l.last)})}</span>`:''}</p>
 <p class="k">${esc(L('ui.layer_export.observed_note',{n:obs.length}))}</p>${!l.activation_basis?`<p class="k">${esc(L('ui.layer_export.legacy'))}</p>`:''}
 ${maps.length||snaps.length?`<p>${maps.map(m=>`<button data-map="${esc(m.id)}">${L('ui.layer.map',{title:esc(m.title)})}</button>`).join(' ')} ${snaps.length?`<button data-go="activations">${L('ui.layer.acts')}</button>`:''}</p>`:''}
 <p class="k">${L('ui.layer.flags')}</p>${li(l.flags,x=>`<code>${esc(x)}</code>`)}
 <p class="k">${L('ui.layer.code')}</p>${li(l.code,x=>`<button data-focus="${esc(x)}" style="min-height:26px;padding:0 8px;font-size:13px">${esc(x)}</button>`)}
 <p class="k">${L('ui.layer.docs')}</p>${li(l.docs,x=>ghA(x))}<p class="k">${L('ui.layer.workflows')}</p>${li(l.workflows,x=>ghA('.github/workflows/'+x))}
 ${iss.length?`<p class="k">${L('ui.layer.issues')}</p><ul>${iss.slice(0,10).map(i=>`<li>${SEV[i.severity][2]} ${md(i.title)}</li>`).join('')}</ul>`:''}`;
 $('layerInfo').onclick=e=>{const m=e.target.closest('[data-map]');if(m){location.hash='cartes';setTimeout(()=>{$('mapSel').value=m.dataset.map;drawMap();},0);}const g=e.target.closest('[data-go]');if(g)location.hash=g.dataset.go;};
 $('layerInfo').scrollIntoView({block:'nearest'});
}

/* ---------- evolution ---------- */
function evolution(){
 const H=T.history;
 $('evoSub').textContent=H.length>1?L('ui.evo.sub',{n:H.length,weeks:H.length-1}):L('ui.evo.none');
 const S=[['critique',L('ui.evo.critique')],['eleve',L('ui.evo.eleve')],['orphelins',L('ui.evo.orphelins')],['tests_seuls',L('ui.evo.tests_seuls')],['jamais_lances',L('ui.evo.jamais_lances')],['cycles',L('ui.evo.cycles')],['modules',L('ui.evo.modules')],['loc',L('ui.evo.loc')]];
 if(H.length<2){$('evo').innerHTML='';}
 else $('evo').innerHTML=S.map(([k,l])=>`<div class="chart" data-k="${k}"><h3>${l}</h3><svg viewBox="0 0 300 120" role="img" aria-label="${esc(L('ui.evo.aria',{what:l}))}"></svg></div>`).join('');
 document.querySelectorAll('#evo .chart').forEach(ch=>{const k=ch.dataset.k,svg=ch.querySelector('svg');const v=H.map(h=>h.metrics[k]);
  const mn=Math.min(...v),mx=Math.max(...v),pad=mx===mn?1:(mx-mn)*.12,lo=Math.max(0,mn-pad),hi=mx+pad;
  const x=i=>34+i*(256/(H.length-1)),y=val=>100-(val-lo)/(hi-lo)*84;
  let s=`<line x1="34" x2="290" y1="100" y2="100" stroke="#3a2840"/>`;
  [lo,hi].forEach(t=>{s+=`<text x="30" y="${y(t)+4}" fill="#bfaec8" font-size="10" text-anchor="end">${t>=10000?fr(t/1000)+'k':fr(t)}</text>`;});
  s+=`<text x="34" y="116" fill="#bfaec8" font-size="10">${esc(H[0].date.slice(5))}</text><text x="290" y="116" fill="#bfaec8" font-size="10" text-anchor="end">${esc(H.at(-1).date.slice(5))}</text>`;
  s+=`<path d="${v.map((val,i)=>(i?'L':'M')+x(i).toFixed(1)+','+y(val).toFixed(1)).join('')}" fill="none" stroke="#5ec8e5" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
  s+=v.map((val,i)=>`<circle cx="${x(i)}" cy="${y(val)}" r="${i===v.length-1?4:2.5}" fill="#5ec8e5" stroke="#241629" stroke-width="2"/>`).join('');
  s+=`<text x="${x(v.length-1)-6}" y="${y(v.at(-1))-8}" fill="#f6eff8" font-size="11" text-anchor="end">${fr(v.at(-1))}</text>`;
  s+=`<line class="cross" y1="14" y2="100" stroke="#bfaec8" stroke-dasharray="3 3" visibility="hidden"/><rect x="20" y="0" width="280" height="110" fill="transparent"/>`;
  svg.innerHTML=s;
  const tip=document.createElement('div');tip.className='tip';tip.hidden=true;ch.appendChild(tip);
  svg.onpointermove=e=>{const r=svg.getBoundingClientRect(),px=(e.clientX-r.left)/r.width*300;const i=Math.max(0,Math.min(H.length-1,Math.round((px-34)/(256/(H.length-1)))));
   const c=svg.querySelector('.cross');c.setAttribute('x1',x(i));c.setAttribute('x2',x(i));c.setAttribute('visibility','visible');
   tip.hidden=false;tip.innerHTML=`<b>${fr(v[i])}</b> · ${esc(H[i].date)} · <code>${esc(H[i].sha)}</code><br><span class="k">${esc(H[i].subject.slice(0,70))}</span>`;
   const left=(x(i)/300)*r.width;tip.style.left=Math.min(left+12,ch.clientWidth-tip.offsetWidth-4)+'px';tip.style.top='34px';};
  svg.onpointerleave=()=>{tip.hidden=true;svg.querySelector('.cross').setAttribute('visibility','hidden');};});
 $('evoTable').innerHTML=`<thead><tr><th>${L('ui.evo.date')}</th><th>${L('ui.evo.commit')}</th>${S.map(s=>`<th class="n">${esc(s[1])}</th>`).join('')}<th>${L('ui.evo.subject')}</th></tr></thead><tbody>${H.slice().reverse().map(h=>`<tr><td>${esc(h.date)}</td><td><code>${esc(h.sha)}</code></td>${S.map(s=>`<td class="n">${fr(h.metrics[s[0]])}</td>`).join('')}<td>${esc(h.subject)}</td></tr>`).join('')}</tbody>`;
}

/* ---------- verified maps ---------- */
const MC={on:'#5ec8e5',opt:'#e8d36b',off:'#ff4d6d',active:'#5ec8e5',optional:'#e8d36b',missing:'#ff4d6d'};
function checksHtml(item){
 if(!item.checks||!item.checks.length)return`<p class="k">${L('ui.map.no_evidence')}</p>`;
 return `<p class="k">${L('ui.map.evidence')}</p><ul>${item.checks.map(c=>`<li><span class="${c.ok?'ok':'bad'}">${c.ok?'✓':'⚠'}</span> ${md(c.text)}${c.path?' '+ghA(c.path,c.line):''}${c.why?` <span class="bad">${esc(c.why)}</span>`:''}</li>`).join('')}</ul>`;
}
function initMaps(){
 if(!T.maps.length){$('v-cartes').innerHTML=`<p class="sub">${L('ui.map.none')}</p>`;return;}
 $('mapSel').innerHTML=T.maps.map(m=>`<option value="${esc(m.id)}">${esc(L('ui.map.option',{title:m.title,layer:m.layer}))}</option>`).join('');
 $('mapSel').onchange=drawMap;drawMap();
}
function drawMap(){
 const m=T.maps.find(x=>x.id===$('mapSel').value)||T.maps[0];const H=56,svg=$('map');
 const nb=Object.fromEntries(m.nodes.map(n=>[n.id,n]));
 $('mapState').innerHTML=m.stale?`<span class="bad">⚠ ${L('ui.map.stale',{n:m.stale})}</span>`:`<span class="ok">✓ ${L('ui.map.ok')}</span>`;
 $('mapDesc').innerHTML=md(m.description)+' '+L('ui.map.file',{file:ghA(m.file)});
 svg.setAttribute('viewBox',`0 0 ${m.viewBox[0]} ${m.viewBox[1]}`);
 const anchor=(n,o)=>{const cx=n.x+n.w/2,cy=n.y+H/2,dx=o.x+o.w/2-cx,dy=o.y+H/2-cy;const s=Math.max(Math.abs(dx)/(n.w/2),Math.abs(dy)/(H/2))||1;return[cx+dx/s,cy+dy/s];};
 let h=`<defs>${['active','optional','missing'].map(k=>`<marker id="mk-${k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="${MC[k]}"/></marker>`).join('')}</defs>`;
 (m.sections||[]).forEach(s=>{h+=`<text x="20" y="${s.y}" fill="#bfaec8" font-size="13" font-weight="600">${esc(s.label)}</text><line x1="20" x2="${m.viewBox[0]-20}" y1="${s.y+8}" y2="${s.y+8}" stroke="#3a2840"/>`;});
 m.edges.forEach((e,i)=>{const a=nb[e.from],b=nb[e.to];if(!a||!b)return;let p,mid;
  if(e.curve){p=`M${a.x+40},${a.y+H} C${a.x+10},${a.y+H+40} ${b.x+10},${b.y-30} ${b.x+40},${b.y}`;mid=[a.x+8,a.y+H+30];}
  else{const s=anchor(a,b),t=anchor(b,a);p=`M${s[0]},${s[1]} L${t[0]},${t[1]}`;mid=[(s[0]+t[0])/2,(s[1]+t[1])/2];}
  const c=MC[e.kind],warn=e.verified===false;
  h+=`<g class="medge" data-e="${i}" style="cursor:pointer"><path d="${p}" fill="none" stroke="transparent" stroke-width="14"/><path d="${p}" fill="none" stroke="${c}" stroke-width="${e.kind==='missing'?2.2:1.6}" ${e.kind!=='active'?'stroke-dasharray="6 5"':''} marker-end="url(#mk-${e.kind})" opacity="${e.kind==='active'?.8:1}"/>`;
  if(e.label||warn)h+=`<text x="${mid[0]}" y="${mid[1]-5}" fill="${warn?'#ffb3a8':e.kind==='missing'?'#ff8fa3':e.kind==='optional'?'#e8d36b':'#bfaec8'}" font-size="11" text-anchor="middle" paint-order="stroke" stroke="#160d1a" stroke-width="4">${warn?'⚠ ':''}${esc(e.label)}</text>`;
  h+='</g>';});
 m.nodes.forEach(n=>{const c=MC[n.state];const badge=n.verified===false?'⚠':n.verified?'✓':'';
  h+=`<g class="mnode" tabindex="0" role="button" data-n="${esc(n.id)}" aria-label="${esc(n.title)}"><rect x="${n.x}" y="${n.y}" width="${n.w}" height="${H}" rx="9" fill="#241629" stroke="${c}" stroke-width="1.6" ${n.state==='off'?'stroke-dasharray="5 4"':''}/><circle cx="${n.x+14}" cy="${n.y+18}" r="5" fill="${c}"/><text x="${n.x+26}" y="${n.y+23}" fill="#f6eff8" font-size="14" font-weight="600">${esc(n.title)}</text><text x="${n.x+14}" y="${n.y+43}" fill="#bfaec8" font-size="11.5">${esc(n.sub)}</text>${badge?`<text x="${n.x+n.w-10}" y="${n.y+20}" text-anchor="end" font-size="13" fill="${badge==='✓'?'#7ee08f':'#ffb3a8'}">${badge}</text>`:''}</g>`;});
 svg.innerHTML=h;
 const STL={on:L('ui.map.on'),opt:L('ui.map.opt'),off:L('ui.map.off')};
 const nodeInfo=n=>{const ins=m.edges.filter(e=>e.to===n.id),outs=m.edges.filter(e=>e.from===n.id);
  const li=(a,f)=>a.length?`<ul>${a.map(e=>`<li><span style="color:${MC[e.kind]}">●</span> ${esc(nb[f(e)].title)}${e.label?` <span class="k">(${esc(e.label)})</span>`:''}</li>`).join('')}</ul>`:`<p class="k">${L('ui.none')}</p>`;
  $('mapInfo').innerHTML=`<h3>${esc(n.title)}</h3><p><span class="tag" style="background:${MC[n.state]}">${STL[n.state]}</span></p><p>${md(n.desc)}</p>${checksHtml(n)}<p class="k">${L('ui.map.inputs')}</p>${li(ins,e=>e.from)}<p class="k">${L('ui.map.outputs')}</p>${li(outs,e=>e.to)}${n.go?`<button data-go="${esc(n.go)}">${L('ui.map.see_acts')}</button>`:''}`;};
 const edgeInfo=e=>{$('mapInfo').innerHTML=`<h3>${esc(e.title||(nb[e.from].title+' → '+nb[e.to].title))}</h3><p><span class="tag" style="background:${MC[e.kind]}">${{active:L('ui.map.active'),optional:L('ui.map.optional'),missing:L('ui.map.missing')}[e.kind]}</span></p>${e.desc?`<p>${md(e.desc)}</p>`:''}${checksHtml(e)}${e.kind==='missing'&&e.verified===false?`<p class="bad">${L('ui.map.absence_gone')}</p>`:''}`;};
 svg.onclick=ev=>{const g=ev.target.closest('.mnode');if(g)return nodeInfo(nb[g.dataset.n]);const e=ev.target.closest('.medge');if(e)edgeInfo(m.edges[+e.dataset.e]);};
 svg.onkeydown=ev=>{const g=ev.target.closest('.mnode');if(g&&(ev.key==='Enter'||ev.key===' ')){ev.preventDefault();nodeInfo(nb[g.dataset.n]);}};
 $('mapInfo').onclick=ev=>{const g=ev.target.closest('[data-go]');if(g)location.hash=g.dataset.go;};
 $('mapInfo').innerHTML=`<h3>${L('ui.map.read')}</h3><p>${L('ui.map.read1',{layer:esc(m.layer),entry:`<code>${esc(m.entry||'')}</code>`})}</p><p>${L('ui.map.read2')}</p>`;
 $('mapMiss').innerHTML=m.edges.filter(e=>e.kind==='missing').concat(m.notes||[]).map(e=>`<article><h3>${e.verified===false?'<span class="bad">⚠</span> ':''}${esc(e.title)}</h3><p>${md(e.desc||'')}</p><p>${(e.checks||[]).map(c=>`<span class="${c.ok?'ok':'bad'}">${c.ok?'✓':'⚠'}</span> ${md(c.text)}`).join('<br>')}</p></article>`).join('');
}

/* ---------- prompt ---------- */
function prompt(){
 $('prompt').value=T.prompt;
 $('copy').onclick=async()=>{try{await navigator.clipboard.writeText(T.prompt);$('copied').textContent=L('ui.prompt.copied');}catch(e){$('prompt').select();document.execCommand('copy');$('copied').textContent=L('ui.prompt.copied');}};
}

/* ---------- routing ---------- */
const VIEWS=['structure','operation','sante','chemins','liaisons','couches','evolution','code','cartes','activations','prompt-v'];
document.addEventListener('click',e=>{const b=e.target.closest('[data-paths]');if(b){window.__pathsTo=b.dataset.paths;location.hash='chemins';if(window.pathsTo&&done.paths)window.pathsTo(b.dataset.paths);}
 const d=e.target.closest('[data-diff]');if(d){window.__pathsDiff=1;}});
if(!(T.maps||[]).length)document.querySelector('nav a[data-v=cartes]').hidden=true;
if(!(T.snapshots||[]).length)document.querySelector('nav a[data-v=activations]').hidden=true;
const done={};
function route(){const v=(location.hash||'#structure').slice(1);const cur=VIEWS.includes(v)?v:'structure';
 VIEWS.forEach(x=>{$('v-'+x).hidden=x!==cur;});document.querySelectorAll('nav a').forEach(a=>a.setAttribute('aria-current',a.dataset.v===cur));
 if(cur==='operation'&&!done.operation&&window.initOperation){done.operation=1;window.initOperation();}
 if(cur==='code'&&!done.code&&window.initCode){done.code=1;window.initCode(window.__focus);}
 else if(cur==='code'&&window.__focus&&window.codeFocus)window.codeFocus(window.__focus);
 if(cur==='activations'&&!done.act&&window.initR3){done.act=1;window.initR3();}
 if(cur==='chemins'&&!done.paths&&window.initPaths){done.paths=1;window.initPaths(window.__pathsTo);window.__pathsTo=null;}
 if(cur==='chemins'&&window.__pathsDiff){window.__pathsDiff=0;setTimeout(()=>document.getElementById('pDiff').click(),0);}
 if(cur==='structure'&&!done.s3&&window.initStructure){done.s3=1;window.initStructure();}
 window.__focus=null;}
window.addEventListener('hashchange',route);
headline();kpis();lastMerge();fronts();initIssues();liaisons();couches();evolution();initMaps();prompt();
/* graph3d.js and r3.js load after this file: route once everything is loaded. */
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',route);else setTimeout(route,0);
})();
