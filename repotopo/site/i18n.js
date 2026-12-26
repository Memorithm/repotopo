/* Languages of the report (English by default, French, Japanese, Korean).
   Catalogs come from repotopo/locales/*.json (window.TOPO_I18N); the format
   rules match repotopo/i18n.py: {name}, {name|one|other}, nested messages
   {k, p}. The chosen language is kept in localStorage, or in window.name
   when storage is blocked (sandboxed frames), then the page reloads. */
(function(){
const CATS=window.TOPO_I18N||{en:{}};
const LANGS=[['en','English'],['fr','Français'],['ja','日本語'],['ko','한국어']];
const LOCALE={en:'en-US',fr:'fr-FR',ja:'ja-JP',ko:'ko-KR'};
const KEY='repotopo.lang';
function stored(){
 try{const v=localStorage.getItem(KEY);if(v)return v;}catch(e){}
 const m=/(?:^|;)repotopo-lang=(\w+)/.exec(window.name||'');return m?m[1]:null;
}
let lang=stored();if(!CATS[lang])lang='en';
document.documentElement.lang=lang;
function one(n){n=Number(n);return lang==='fr'?n<=1:n===1;}
function render(msg){
 if(Array.isArray(msg))return msg.map(render).reduce((a,p)=>a?a+(/[.。!?！？]\s*$/.test(a)?' ':'; ')+p:p,'');
 if(msg==null)return'';
 if(typeof msg!=='object'||!('k' in msg))return String(msg);
 const tpl=(CATS[lang]||{})[msg.k]??(CATS.en||{})[msg.k]??msg.k;const p=msg.p||{};
 return tpl.replace(/\{(\w+)(?:\|([^|{}]*)\|([^|{}]*))?\}/g,(m,name,a,b)=>a!==undefined?(one(p[name])?a:b):render(p[name]));
}
const L=(k,p)=>render(p?{k,p}:{k});
function setLang(v){
 try{localStorage.setItem(KEY,v);}catch(e){}
 window.name=(window.name||'').replace(/(?:^|;)repotopo-lang=\w+/,'')+';repotopo-lang='+v;
 location.reload();
}
/* Static text: data-i18n (text), data-i18n-ph (placeholder), data-i18n-aria
   (aria-label), data-i18n-title (title). */
function applyStatic(root){
 (root||document).querySelectorAll('[data-i18n]').forEach(el=>{el.textContent=L(el.dataset.i18n);});
 (root||document).querySelectorAll('[data-i18n-ph]').forEach(el=>{el.placeholder=L(el.dataset.i18nPh);});
 (root||document).querySelectorAll('[data-i18n-aria]').forEach(el=>{el.setAttribute('aria-label',L(el.dataset.i18nAria));});
 (root||document).querySelectorAll('[data-i18n-title]').forEach(el=>{el.title=L(el.dataset.i18nTitle);});
}
function picker(el){
 if(!el)return;
 el.innerHTML=LANGS.map(([k,n])=>`<option value="${k}"${k===lang?' selected':''}>${n}</option>`).join('');
 el.setAttribute('aria-label',L('ui.language'));
 el.onchange=()=>setLang(el.value);
}
/* Issues carry their texts as messages: render them in the chosen language. */
function localizeIssue(i){
 if(!i||!i.msg)return i;
 for(const f in i.msg)i[f]=render(i.msg[f]);
 (i.links||[]).forEach(l=>{if(l.reasons_msg)l.reasons=l.reasons_msg.map(render);});
 return i;
}
function localizeReport(T){
 if(!T||lang==='en')return;
 (T.issues||[]).forEach(localizeIssue);
 const D=T.diff||{};(D.new||[]).forEach(localizeIssue);(D.resolved||[]).forEach(localizeIssue);
 (T.maps||[]).forEach(m=>['nodes','edges','notes'].forEach(k=>(m[k]||[]).forEach(it=>(it.checks||[]).forEach(c=>{
  if(c.text_msg)c.text=render(c.text_msg);if(c.why_msg)c.why=render(c.why_msg);}))));
 if(T.prompts&&T.prompts[lang])T.prompt=T.prompts[lang];
 if(T.evidence)for(const k in T.evidence)T.evidence[k]=L('evidence.'+k);
 if(T.statuses)for(const k in T.statuses)T.statuses[k]=L('status.'+k);
}
const fmt=(n,d=0)=>Number(n).toLocaleString(LOCALE[lang],{maximumFractionDigits:d,minimumFractionDigits:d});
window.I18N={lang,LANGS,L,render,fmt,locale:LOCALE[lang],applyStatic,picker,setLang,localizeReport};
if(window.TOPO)localizeReport(window.TOPO);
})();
