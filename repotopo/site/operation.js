/* A static, evidence-labelled product view. No execution, fetch or active
   content from the analysed repository. All source strings use textContent. */
(function(){
const T=window.TOPO,{L,render}=window.I18N;
const $=id=>document.getElementById(id);
function el(tag,text,cls){
 const n=document.createElement(tag);if(cls)n.className=cls;if(text!=null)n.textContent=String(text);return n;
}
function append(parent,...children){children.forEach(child=>parent.appendChild(child));return parent;}
function empty(parent){append(parent,el('p',L('ui.operation.none'),'k'));}
function panel(title,body){return append(el('article',null,'panel'),el('h3',title),body);}
function line(parent,label,value){if(value!=null&&value!=='')append(parent,el('p',label+': '+value));}
function state(id){
 const observed=T.axes?.nodes?.[id]?.observed;
 if(observed?.s==='proven'&&observed.ref?.sha!==T.head?.sha)
  return {state:'unknown',why:L('ev.observed.none')};
 return {state:observed?.s||'unknown',why:observed?.why?render(observed.why):L('ev.observed.none')};
}
function summary(p){
 const box=$('opSummary');box.replaceChildren();
 const about=el('div');
 for(const d of [...(p?.descriptions||[]),...(p?.documents||[])]){
  append(about,el('code',d.path),el('p',d.text));
 }
 if(!about.childNodes.length)empty(about);
 append(box,panel(L('ui.operation.purpose'),about));
 const scope=el('div'),targets=(T.graph?.targets||[]).filter(t=>['bin','example'].includes(t.kind));
 const observed=targets.filter(t=>state(t.id).state==='proven').length;
 line(scope,L('ui.operation.entry_count'),targets.length);
 line(scope,L('ui.operation.observed_count'),observed);
 line(scope,L('ui.operation.sha'),T.head?.sha);
 if(!p)append(scope,el('p',L('ui.operation.old'),'k'));
 append(box,panel(L('ui.operation.evidence'),scope));
}
function entries(){
 const box=$('opEntries');box.replaceChildren();
 const terms=$('opSearch').value.toLowerCase();
 const all=(T.graph?.targets||[]).filter(t=>['bin','example'].includes(t.kind));
 const rows=all.filter(t=>[t.id,t.name,t.path,t.status].some(v=>String(v||'').toLowerCase().includes(terms)));
 $('opCount').textContent=L('ui.issues.count',{n:rows.length,total:all.length});
 for(const t of rows){
  const b=el('div'),ev=state(t.id);
  const status=t.status==='jamais_lance'?L('ui.operation.never'):window.TOPO_UI.ST[t.status]?.[0]||t.status;
  line(b,L('ui.operation.kind'),L('ui.operation.kind_'+t.kind));
  line(b,L('ui.operation.source'),t.path);
  line(b,L('ui.operation.static_status'),status);
  line(b,L('ev.axis.observed'),L('ev.state.'+ev.state)+' · '+ev.why);
  line(b,L('ui.operation.workflows'),(t.wf||[]).join(', '));
  line(b,L('ui.operation.flags'),(t.flags||[]).join(' '));
  if(t.uses?.length){
   const details=el('details');append(details,el('summary',L('ui.operation.modules',{n:t.uses.length})));
   const list=el('ul');for(const m of t.uses)append(list,el('li',m));append(details,list);append(b,details);
  }
  append(box,panel(t.id,b));
 }
 if(!rows.length)empty(box);
}
function sections(p){
 const artifacts=$('opArtifacts'),screens=$('opScreens'),examples=$('opExamples'),receipts=$('opReceipts');
 for(const box of [artifacts,screens,examples,receipts])box.replaceChildren();
 for(const a of p?.artifacts||[]){
  const b=el('div');append(b,el('code',a.path+':'+a.line));
  if(a.output)append(b,el('pre',a.output));
  append(artifacts,panel(a.name||L('ui.operation.artifact_unknown'),b));
 }
 // Never use a repository URL or active SVG as an image source.
 for(const i of p?.images||[]){
  if(!['image/png','image/jpeg','image/gif','image/webp'].includes(i.mime)||
     typeof i.base64!=='string'||i.base64.length>700000||!/^[A-Za-z0-9+/]+={0,2}$/.test(i.base64))continue;
  const fig=el('figure'),img=el('img');img.loading='lazy';img.alt=i.alt||i.path;img.src='data:'+i.mime+';base64,'+i.base64;
  append(fig,img,el('figcaption',i.path+' · '+i.doc,'k'));
  append(screens,panel(i.alt||i.path,fig));
 }
 for(const x of p?.examples||[]){
  const b=el('div');append(b,el('code',x.path+':'+x.line),el('pre',x.text));
  if(x.truncated)append(b,el('p',L('ui.operation.truncated'),'k'));
  append(examples,panel(L(x.kind==='command'?'ui.operation.command':'ui.operation.example'),b));
 }
 for(const r of T.axes?.receipts||[]){
  const b=el('div'),current=r.current===true&&r.sha===T.head?.sha;
  line(b,L('ui.operation.receipt_state'),L(current?'ui.operation.current':'ui.operation.stale'));
  line(b,L('ui.operation.sha'),r.sha);
  line(b,L('ui.operation.receipt_entry'),r.entry);
  line(b,L('ui.operation.receipt_source'),r.source?.url);
  line(b,L('ui.operation.receipt_time'),r.generated_at);
  line(b,L('ui.operation.receipt_counts'),`tests=${r.tests||0}, counters=${r.counters||0}, decision=${r.decision||0}, ablation=${r.ablation||0}`);
  for(const output of r.outputs||[]){
   const detail=el('div');append(detail,el('h3',L('ui.operation.receipt_output')+': '+output.name));
   line(detail,L('ui.operation.receipt_output_kind'),output.kind);
   line(detail,L('ui.operation.receipt_output_bytes'),output.bytes);
   line(detail,L('ui.operation.receipt_output_digest'),output.sha256);
   if(output.summary)append(detail,el('p',output.summary));
   append(b,detail);
  }
  append(receipts,panel(r.id,b));
 }
 for(const box of [artifacts,screens,examples,receipts])if(!box.childNodes.length)empty(box);
}
window.initOperation=()=>{summary(T.preview);entries();sections(T.preview);$('opSearch').oninput=entries;};
})();
