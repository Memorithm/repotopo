/* Optional local launch only; a standalone report/offline export is unchanged. */
(function(){
 'use strict';
 const b=document.getElementById('studioBtn'),s=document.getElementById('studioStatus');
 const T=window.TOPO,U=window.TOPO_UI;
 if(!b||!s||!T||!U||location.protocol!=='http:'||!['localhost','127.0.0.1'].includes(location.hostname))return;
 const match=/^\/r\/([a-z0-9._-]+\/[0-9a-f]{12}-[0-9a-f]{12}(?:-vs-[0-9a-f]{7})?)\/index\.html$/.exec(location.pathname);
 const rev=T.head&&T.head.sha,key=T.provenance&&T.provenance.key;
 if(!match||!(/^[0-9a-f]{40}$/).test(rev||'')||!(/^[0-9a-f]{64}$/).test(key||''))return;
 fetch('/api/studio/status',{cache:'no-store',credentials:'same-origin'}).then(r=>r.ok?r.json():null).then(cfg=>{
  if(!cfg||cfg.available!==true)return;
  b.hidden=false;
  b.onclick=async()=>{
   b.disabled=true;s.hidden=false;s.textContent=U.L('ui.studio.opening');
   try{
    const r=await fetch('/api/reports/'+match[1]+'/studio',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Repotopo':'1'},body:JSON.stringify({revision:rev,report_key:key})});
    s.textContent=U.L(r.ok?'ui.studio.opened':r.status===409?'ui.studio.busy':'ui.studio.failed');
   }catch(e){s.textContent=U.L('ui.studio.failed');}
   finally{b.disabled=false;}
  };
 }).catch(()=>{});
})();
