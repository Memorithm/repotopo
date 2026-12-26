/* Complete, local exports of the layer inventory, independent of UI selection.
   Evidence comes from the exact stored report, never from an inferred launch. */
(function(){
const own=(o,k)=>Object.prototype.hasOwnProperty.call(o||{},k);
const list=v=>Array.isArray(v)?v:[];
const counts=values=>Object.fromEntries([...new Set(values)].sort().map(v=>[v,values.filter(x=>x===v).length]));
const safe=(s,fallback)=>String(s||fallback).replace(/[^a-zA-Z0-9._-]/g,'-').slice(0,100);
const code=s=>{
 const text=String(s??'').replace(/[\r\n]/g,' ');
 const fence='`'.repeat((text.match(/`+/g)||[]).reduce((n,x)=>Math.max(n,x.length+1),1));
 return fence+' '+text+' '+fence;
};
const fenced=obj=>{
 const data=JSON.stringify(obj,null,2);
 const tick='`'.repeat((data.match(/`+/g)||[]).reduce((n,x)=>Math.max(n,x.length+1),3));
 return tick+'json\n'+data+'\n'+tick;
};
function inventory(report,lang){
 const raw=report.layers||{},layers=list(raw.layers),families=list(raw.families);
 const byId=new Map([...list(report.graph?.nodes),...list(report.graph?.targets)].map(v=>[v.id,v]));
 const axis=report.axes?.nodes||{};
 const byIssue=new Map(), byNode=new Map(), byPath=new Map();
 for(const issue of list(report.issues)){
  byIssue.set(issue.key,issue);
  if(issue.node){if(!byNode.has(issue.node))byNode.set(issue.node,[]);byNode.get(issue.node).push(issue.key);}
  if(issue.path){if(!byPath.has(issue.path))byPath.set(issue.path,[]);byPath.get(issue.path).push(issue.key);}
 }
 const ids=new Set(),issueIds=new Set(),detailed=layers.map(layer=>{
  const members=[...new Set([...list(layer.code),...list(layer.flag_refs).map(f=>f.target)])];
  members.forEach(id=>ids.add(id));
  const locations=[...list(layer.files),...list(layer.docs),...list(layer.workflows).map(w=>'.github/workflows/'+w),...members.map(id=>byId.get(id)?.path).filter(Boolean)];
  const keys=new Set([...members.flatMap(id=>byNode.get(id)||[]),...locations.flatMap(p=>byPath.get(p)||[])]);
  const layerKey='couche:'+layer.id;if(byIssue.has(layerKey))keys.add(layerKey);
  [...keys].forEach(k=>issueIds.add(k));
  return {...layer,member_ids:members,issue_keys:[...keys].sort(),
   observed_members:members.filter(id=>axis[id]?.observed?.s==='proven'),
   observation_scope:'member_receipts_only_not_specific_layer_or_flag_execution',
   classification:layer.activation_basis?'static_v2':'legacy_static_unqualified'};
 });
 const members=[...ids].sort().map(id=>{
  const m=byId.get(id);
  return {id,status:m?.status??null,kind:m?.kind??(m?'module':null),path:m?.path??null,
   consumer:m?.consumer??null,tested:m?.tested??null,workflow_refs:list(m?.wf),external_launchers:list(m?.ext),
   axes:own(axis,id)?axis[id]:null};
 });
 return {schema:'repotopo.layers-export/v1',language:lang,filters_applied:false,repo:report.repo,
  head:report.head,generated_at:report.generated_at,provenance:report.provenance,
  scope:'Static inventory; a declared flag, entry or API is not proof of execution; absent/unknown receipts are not proof of never running.',
  counts:{families:families.length,layers:layers.length,members:members.length,issues:issueIds.size,
   states:counts(layers.map(l=>l.state)),legacy_layers:detailed.filter(l=>l.classification==='legacy_static_unqualified').length,
   layers_with_observed_member:detailed.filter(l=>l.observed_members.length).length},
  classification_schema:raw.classification_schema??null,families,layers:detailed,members,issues:[...issueIds].sort().map(k=>byIssue.get(k)).filter(Boolean)};
}
function json(report,lang){return JSON.stringify(inventory(report,lang),null,2)+'\n';}
function markdown(report,I){
 const D=inventory(report,I.lang),L=I.L,lines=[
  '# '+L('ui.layer_export.title'),'',
  code(D.repo)+' · '+code(D.head?.sha||'unknown')+' · '+code(D.generated_at),'',
  L('ui.layer_export.scope'),'',
  L('ui.layer_export.count',{layers:D.counts.layers,families:D.counts.families,issues:D.counts.issues}),'',
  '## '+L('ui.layer_export.states'),'',
  ...Object.entries(D.counts.states).map(([state,n])=>'- '+L('ls.'+state)+' ('+code(state)+'): '+n),'',
  '## '+L('ui.layer_export.families'),'',
  ...D.families.map(f=>'- '+code(f.family)+': '+list(f.members).map(code).join(', ')),''
 ];
 if(D.counts.legacy_layers)lines.push(L('ui.layer_export.legacy'),'');
 for(const layer of D.layers){
  const group=(label,items)=>{lines.push('- '+L(label)+': '+(list(items).length?list(items).map(code).join(', '):L('ui.none')));};
  lines.push('## '+code(layer.id),'',L('ls.'+layer.state)+' ('+code(layer.state)+')');
  if(layer.activation_basis)lines.push('- '+L('ui.layer_export.basis')+': '+code(layer.activation_basis));
  group('ui.layer.code',layer.code);group('ui.layer.flags',layer.flags);group('ui.layer.docs',layer.docs);
  group('ui.layer.workflows',layer.workflows);group('ui.layer_export.files',layer.files);
  group('ui.layer_export.observed',layer.observed_members);group('ui.layer.issues',layer.issue_keys);
  lines.push('');
 }
 lines.push('## '+L('ui.layer_export.records'),'',fenced(D),'');
 return lines.join('\n');
}
function filename(report,format){return 'repotopo-'+safe(report.repo,'repository')+'-'+safe(report.head?.sha||report.head?.short,'unknown')+'-all-layers.'+format;}
function download(report,format,I){
 if(!['json','md'].includes(format))throw new Error('Unsupported layer export format');
 const content=format==='json'?json(report,I.lang):markdown(report,I);
 const type=format==='json'?'application/json;charset=utf-8':'text/markdown;charset=utf-8';
 const url=URL.createObjectURL(new Blob([content],{type})),a=document.createElement('a');
 a.href=url;a.download=filename(report,format);document.body.appendChild(a);
 try{a.click();}finally{a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}
}
function bind(report,I){
 const status=document.getElementById('layerExportStatus');
 const run=format=>{status.textContent='';try{download(report,format,I);status.textContent=I.L('ui.layer_export.ready',{n:list(report.layers?.layers).length});}catch(e){status.textContent=I.L('ui.export.error');}};
 document.getElementById('layerExportJson').onclick=()=>run('json');
 document.getElementById('layerExportMd').onclick=()=>run('md');
}
window.TOPO_LAYER_EXPORT={inventory,json,markdown,filename,download,bind};
})();
