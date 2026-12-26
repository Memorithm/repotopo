/* Complete graph and evidence export, with a separately labelled displayed query.
   All directed links are included, including executable-to-module links.
   Cycles can generate infinitely many walks: this is not a path enumeration. */
(function(){
const AXES=['declared','compiled','tested','observed','decision','efficacy'];
const list=v=>Array.isArray(v)?v:[];
const safe=(s,fallback)=>String(s||fallback).replace(/[^a-zA-Z0-9._-]/g,'-').slice(0,100);
const ticks=(text,min)=>'`'.repeat((text.match(/`+/g)||[]).reduce((n,s)=>Math.max(n,s.length+1),min));
const inline=s=>{const t=String(s??'').replace(/[\r\n]/g,' '),f=ticks(t,1);return f+' '+t+' '+f;};
const fenced=obj=>{const data=JSON.stringify(obj,null,2),f=ticks(data,3);return f+'json\n'+data+'\n'+f;};
function allAxes(record){return Object.fromEntries(AXES.map(a=>[a,record?.[a]??{s:'unknown'}]));}
function inventory(report,lang,view=null){
 const g=report.graph||{},a=report.axes||{},nodes=[...list(g.nodes),...list(g.targets)];
 const edges=new Map();
 function add(from,to,count,kind){
  const key=from+'>'+to, info=g.edge_info?.[key],axes=allAxes(a.edges?.[key]);
  if(edges.has(key))return;
  edges.set(key,{id:key,from,to,kind,count,code:info?{path:info[0],line:info[1],how:info[2]??null}:null,axes});
 }
 for(const [from,to,count] of list(g.edges))add(from,to,count,'module');
 for(const t of list(g.targets))for(const to of list(t.uses))add(t.id,to,null,'entry');
 const rows=[...edges.values()];
 const nodeRecords=nodes.map(n=>({id:n.id,name:n.name??null,kind:n.kind??'module',status:n.status??null,
   path:n.path??null,line:n.decl_line??null,consumer:n.consumer??null,tested:n.tested??null,
   unresolved:list(n.unresolved),flags:list(n.flags),workflow_refs:list(n.wf),external_launchers:list(n.ext),axes:allAxes(a.nodes?.[n.id])}));
 const nodeIds=new Set(nodeRecords.map(n=>n.id));
 const entries=list(g.targets).filter(t=>['bin','example'].includes(t.kind)&&list(t.uses).length).map(t=>t.id);
 const states={};for(const axis of AXES){
   const tally=Object.create(null);for(const row of rows){const st=row.axes[axis]?.s??'unknown';tally[st]=(tally[st]||0)+1;}
   states[axis]=tally;
 }
 const selected=view?{...view,paths:list(view.paths).map(p=>{
   const hops=p.slice(1).map((to,i)=>{const from=p[i],edge=edges.get(from+'>'+to);return edge??{id:from+'>'+to,from,to,axes:allAxes(null),code:null};});
   const first_break_by_axis=Object.fromEntries(AXES.map(axis=>[axis,hops.findIndex(h=>!['proven','partial'].includes(h.axes[axis]?.s))]));
   for(const axis of AXES)if(first_break_by_axis[axis]<0)first_break_by_axis[axis]=null;
   return {nodes:p,hops,first_break_by_axis};
 })}:null;
 return {schema:'repotopo.paths-evidence-export/v1',language:lang,filters_applied_to_inventory:false,
  repo:report.repo,head:report.head,generated_at:report.generated_at,provenance:report.provenance,
  scope:'Complete stored directed graph and all six evidence axes; missing evidence is unknown. Displayed paths are bounded by the UI and are not an enumeration of every possible route or runtime trace.',
  axes:AXES,counts:{nodes:nodeRecords.length,edges:rows.length,entries:entries.length,receipts:list(a.receipts).length,edge_states:states},
  entries,responses:list(report.responses),nodes:nodeRecords,edges:rows,receipts:list(a.receipts),
  diff:report.diff??null,selected_view:selected,
  unmatched_evidence:{nodes:Object.fromEntries(Object.entries(a.nodes||{}).filter(([id])=>!nodeIds.has(id))),edges:Object.fromEntries(Object.entries(a.edges||{}).filter(([id])=>!edges.has(id)))}};
}
function json(report,I,view){return JSON.stringify(inventory(report,I.lang,view),null,2)+'\n';}
function markdown(report,I,view){
 const D=inventory(report,I.lang,view),L=I.L,lines=[
 '# '+L('ui.path_export.title'),'',
 inline(D.repo)+' · '+inline(D.head?.sha||'unknown')+' · '+inline(D.generated_at),'',
 L('ui.path_export.scope'),'',
 L('ui.path_export.count',{nodes:D.counts.nodes,edges:D.counts.edges,receipts:D.counts.receipts}),'',
 '## '+L('ui.path_export.axes'),'',
 ...AXES.map(a=>'- '+L('ev.axis.'+a)+': '+Object.entries(D.counts.edge_states[a]).map(([s,n])=>L('ev.state.'+s)+' '+n).join(' · ')),'',
 '## '+L('ui.path_export.entries'),'',...D.entries.map(x=>'- '+inline(x)),'',
 '## '+L('ui.path_export.responses'),'',...D.responses.map(x=>'- '+inline(x)),'',
 '## '+L('ui.path_export.selected'),'',
 D.selected_view?L('ui.path_export.selected_note'):L('ui.none'),''
 ];
 if(D.selected_view){
  for(const [i,p] of D.selected_view.paths.entries()){
   lines.push('### '+(i+1),'',p.nodes.map(inline).join(' → '));
   for(const a of AXES)lines.push('- '+L('ev.axis.'+a)+': '+(p.first_break_by_axis[a]==null?L('ui.path_export.no_break'):inline(p.hops[p.first_break_by_axis[a]].id)));
   lines.push('');
  }
 }
 lines.push('## '+L('ui.path_export.connections'),'');
 // Every link appears once, including unknown and unobserved evidence. The
 // exact reasons, receipts, path lines and revision metadata are in the full
 // machine-readable appendix below; no HTML from analysed code is executed.
 for(const e of D.edges){
  lines.push('- '+inline(e.from)+' → '+inline(e.to)+(e.code?' · '+inline(e.code.path+':'+e.code.line):'')+' · '+
   AXES.map(a=>L('ev.axis.'+a)+': '+L('ev.state.'+(e.axes[a]?.s??'unknown'))).join(' · '));
 }
 lines.push('','## '+L('ui.layer_export.records'),'',fenced(D),'');
 return lines.join('\n');
}
function filename(report,format){return 'repotopo-'+safe(report.repo,'repository')+'-'+safe(report.head?.sha||report.head?.short,'unknown')+'-paths-evidence.'+format;}
function download(report,format,I,view){
 if(!['json','md'].includes(format))throw new Error('Unsupported path export format');
 const content=format==='json'?json(report,I,view):markdown(report,I,view);
 const type=format==='json'?'application/json;charset=utf-8':'text/markdown;charset=utf-8';
 const url=URL.createObjectURL(new Blob([content],{type})),a=document.createElement('a');
 a.href=url;a.download=filename(report,format);document.body.appendChild(a);
 try{a.click();}finally{a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}
}
function bind(report,I,getView){
 const status=document.getElementById('pathExportStatus');
 const run=format=>{status.textContent='';try{download(report,format,I,getView());status.textContent=I.L('ui.path_export.ready');}catch(e){status.textContent=I.L('ui.export.error');}};
 document.getElementById('pathExportJson').onclick=()=>run('json');
 document.getElementById('pathExportMd').onclick=()=>run('md');
}
window.TOPO_PATH_EXPORT={inventory,json,markdown,filename,download,bind};
})();
