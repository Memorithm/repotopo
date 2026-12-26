/* Local, complete downloads from the report data, never from filtered DOM rows.
   Nothing is sent to the server. HTML is an inert standalone issue catalogue. */
(function(){
const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pretty=v=>JSON.stringify(v,null,2);
function metadata(report,lang){
 const total=report.issues.length;
 const accepted=report.issues.filter(i=>!!i.accepted).length;
 return {schema:'repotopo.report-export/v1',language:lang,filters_applied:false,issue_count:total,open_count:total-accepted,accepted_count:accepted};
}
function json(report,lang){
 return pretty({...report,export:metadata(report,lang)})+'\n';
}
function html(report,lang,L){
 const meta=metadata(report,lang);
 const heading=esc(L('ui.export.title'));
 const knownSev={'critique':'critique','élevé':'eleve','moyen':'moyen','faible':'faible','info':'info'};
 const severity=s=>Object.prototype.hasOwnProperty.call(knownSev,s)?L('sev.'+knownSev[s]):s;
 const rows=report.issues.map((i,n)=>{
  const loc=i.path?i.path+(i.line?':'+i.line:''):'';
  const links=(i.links||[]).map(l=>`<li><strong>${esc(l.label)}</strong> <code>${esc(l.path)}</code><br>${esc((l.reasons||[]).join(' ; '))}<pre>${esc(l.code)}</pre></li>`).join('');
  return `<article class="issue" data-issue-index="${n+1}">
<h2>${n+1}. ${esc(i.title)}</h2>
<p class="meta"><strong>${esc(severity(i.severity))}</strong> · ${esc(i.category)}${i.new?' · '+esc(L('ui.issue.new')):''}${i.impact!=null?' · '+esc(L('ui.issue.impact',{n:i.impact})):''}</p>
<p class="meta"><code>${esc(loc)}</code> <code>${esc(i.key)}</code>${i.node?' · <code>'+esc(i.node)+'</code>':''}</p>
${i.since?`<p class="meta">${esc(L('ui.issue.since',{date:i.since}))}</p>`:''}
${i.accepted?`<p class="accepted">${esc(L('ui.issue.accepted',{why:i.accepted}))}</p>`:''}
<p>${esc(i.detail)}</p><p><strong>${esc(L('ui.issue.fix'))}</strong> ${esc(i.fix)}</p>
${links?`<h3>${esc(L('ui.export.hypotheses'))}</h3><ul>${links}</ul>`:''}
<details><summary>${esc(L('ui.export.record'))}</summary><pre>${esc(pretty(i))}</pre></details>
</article>`;
 }).join('\n');
 const title=heading+' — '+esc(report.repo);
 return `<!doctype html>
<html lang="${esc(lang)}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>${title}</title><style>
:root{color-scheme:light dark}body{max-width:1000px;margin:2rem auto;padding:0 1rem;font:16px/1.5 system-ui,sans-serif;overflow-wrap:anywhere}h1{font-size:1.75rem}h2{font-size:1.15rem;margin:0 0 .4rem}h3{font-size:1rem}.issue{border:1px solid #888;border-radius:8px;padding:1rem;margin:1rem 0}.meta{font-size:.875rem;opacity:.85}.accepted{font-weight:bold}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:.85rem}details{margin:.5rem 0}summary{cursor:pointer}code{overflow-wrap:anywhere}p{white-space:pre-wrap} @media print{body{margin:0}.issue{break-inside:avoid} }
</style></head><body><header><h1>${title}</h1>
<p><code>${esc(report.head?.sha)}</code> · ${esc(report.generated_at)}</p>
<p id="export-count">${esc(L('ui.export.count',{total:meta.issue_count,open:meta.open_count,accepted:meta.accepted_count}))}</p>
<p>${esc(L('ui.export.scope'))}</p>
<details><summary>${esc(L('ui.export.provenance'))}</summary><pre>${esc(pretty({repo:report.repo,head:report.head,generated_at:report.generated_at,provenance:report.provenance,metrics:report.metrics,export:meta}))}</pre></details>
</header><main>${rows||'<p>'+esc(L('ui.export.none'))+'</p>'}</main></body></html>\n`;
}
function filename(report,format){
 const safe=(s,fallback)=>String(s||fallback).replace(/[^a-zA-Z0-9._-]/g,'-').slice(0,100);
 return `repotopo-${safe(report.repo,'repository')}-${safe(report.head?.sha||report.head?.short,'unknown')}-all-issues.${format}`;
}
function download(report,format,I){
 const content=format==='json'?json(report,I.lang):html(report,I.lang,I.L);
 const type=format==='json'?'application/json;charset=utf-8':'text/html;charset=utf-8';
 const url=URL.createObjectURL(new Blob([content],{type}));
 const a=document.createElement('a');
 a.href=url;
 a.download=filename(report,format);
 document.body.appendChild(a);
 try{a.click();}finally{a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}
}
function bind(report,I){
 const status=document.getElementById('exportStatus');
 const exportAll=format=>{
  status.textContent='';
  try{
   download(report,format,I);
   status.textContent=I.L('ui.export.ready',{n:report.issues.length});
  }catch(e){
   status.textContent=I.L('ui.export.error');
  }
 };
 document.getElementById('exportHtml').onclick=()=>exportAll('html');
 document.getElementById('exportJson').onclick=()=>exportAll('json');
}
window.TOPO_EXPORT={metadata,json,html,filename,download,bind};
})();
