/* Standard Node DOM-contract tests for gallery actions and operation view. */
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const root=path.join(__dirname,'..','repotopo');
const catalog=JSON.parse(fs.readFileSync(path.join(root,'locales','fr.json'),'utf8'));
const L=(k,p={})=>(catalog[k]||k).replace(/\{(\w+)\}/g,(_,n)=>String(p[n]??''));
class Element{
 constructor(tag){this.tagName=tag;this.childNodes=[];this.textContent='';this.value='';this.attrs={};this.hidden=false;}
 appendChild(el){this.childNodes.push(el);return el;}
 replaceChildren(){this.childNodes=[];}
 setAttribute(k,v){this.attrs[k]=v;}
 scrollIntoView(){}
}
function flatten(el){return [el,...el.childNodes.flatMap(flatten)];}
test('operation shows documented output, static evidence and only safe embedded screenshots',()=>{
 const ids=Object.fromEntries(['opSummary','opSearch','opCount','opEntries','opArtifacts','opScreens','opExamples','opReceipts'].map(k=>[k,new Element('div')]));
 const malicious='<script>never interpreted</script>';
 const report={head:{sha:'a'},graph:{targets:[
  {id:'bin:x:one',kind:'bin',path:'x.rs',status:'jamais_lance',uses:['module'],flags:['--out']},
  {id:'example:x:two',kind:'example',status:'workflow',wf:['ci.yml']},
  {id:'test:x:fixture',kind:'test'}]},
  axes:{nodes:{'bin:x:one':{observed:{s:'proven',ref:{sha:'b'}}},'example:x:two':{observed:{s:'proven',ref:{sha:'a'},why:'receipt'}}},
   receipts:[{id:'one',current:true,sha:'a',counters:2,source:{url:'https://example.invalid/run'},outputs:[{name:'build.zip',sha256:'c'.repeat(64),bytes:42,kind:'artifact',summary:'reported metadata'}]},{id:'old',current:true,sha:'b'}]},
  preview:{descriptions:[{path:'README',text:malicious}],documents:[],
   artifacts:[{path:'ci.yml',line:9,name:'report',output:'out/report.json'}],
   examples:[{kind:'command',text:malicious,path:'README',line:5}],
   images:[{path:'local.png',doc:'README',mime:'image/png',base64:'YWJj',alt:'demo'},
           {path:'unsafe.svg',mime:'image/svg+xml',base64:'YWJj'},
           {path:'external',mime:'image/png',base64:'https://example.invalid/x.png'}]}};
 const window={TOPO:report,I18N:{L,render:s=>String(s)},TOPO_UI:{ST:{workflow:['Workflow']}}};
 vm.runInNewContext(fs.readFileSync(path.join(root,'site','operation.js'),'utf8'),{window,document:{getElementById:id=>ids[id],createElement:tag=>new Element(tag)}});
 window.initOperation();
 assert.equal(ids.opEntries.childNodes.length,2);
 assert.ok(flatten(ids.opSummary).some(e=>e.textContent===malicious));
 assert.ok(flatten(ids.opSummary).some(e=>e.textContent===L('ui.operation.observed_count')+': 1'));
 assert.ok(flatten(ids.opArtifacts).some(e=>e.textContent==='out/report.json'));
 assert.ok(flatten(ids.opExamples).some(e=>e.textContent===malicious));
 assert.equal(flatten(ids.opScreens).filter(e=>e.tagName==='img').length,1);
 assert.equal(flatten(ids.opScreens).find(e=>e.tagName==='img').src,'data:image/png;base64,YWJj');
 assert.ok(flatten(ids.opReceipts).some(e=>e.textContent.includes(L('ui.operation.stale'))));
 assert.ok(flatten(ids.opReceipts).some(e=>e.textContent.includes('build.zip')));
 assert.ok(flatten(ids.opReceipts).some(e=>e.textContent.includes('c'.repeat(64))));
 ids.opSearch.value='two';ids.opSearch.oninput();assert.equal(ids.opEntries.childNodes.length,1);
});
test('gallery buttons send exact refresh/delete requests and require user confirmation',async()=>{
 const ids={};const get=id=>ids[id]||(ids[id]=new Element('div'));
 const card=new Element('button'),refresh=new Element('button'),remove=new Element('button');
 const row={querySelector:s=>({'.card':card,'.refresh':refresh,'.remove':remove}[s])};
 const item={id:'gh123/'+'a'.repeat(12)+'-'+'b'.repeat(12),repo:'example/demo',short:'a',date:'2026-01-01',score:50,metrics:{critique:0,eleve:1,moyen:2,modules:3}};
 card.dataset={id:item.id};
 let records=[item],confirmResult=false;const requests=[],watched=[];
 const document={getElementById:get,querySelectorAll:s=>s==='.cardrow'?[row]:s==='.card'?[card]:[],createElement:tag=>new Element(tag)};
 const context=vm.createContext({window:{I18N:{L,applyStatic(){},picker(){}}},document,
  fetch:async(url,options)=>{
   if(!options)return {json:async()=>url==='/api/reports'?records:[]};
   requests.push({url,options});
   if(url.endsWith('/delete'))records=[];
   return {ok:true,json:async()=>url.endsWith('/refresh')?{job:'job'}:{deleted:item.id}};
  },alert:e=>{throw Error(e)},confirm:()=>confirmResult,matchMedia:()=>({matches:true}),
  setTimeout,watchResult:(id,label)=>watched.push([id,label])});
 const shell=fs.readFileSync(path.join(root,'site','shell.html'),'utf8');
 const inline=shell.match(/<script>\s*([\s\S]*?)<\/script>/)[1];
 vm.runInContext(inline,context);
 await new Promise(resolve=>setImmediate(resolve));
 vm.runInContext('watch = watchResult',context);
 assert.ok(get('cards').innerHTML.includes('class="refresh"'));
 await refresh.onclick();
 assert.equal(requests[0].url,'/api/reports/'+item.id+'/refresh');
 assert.equal(requests[0].options.headers['X-Repotopo'],'1');
 assert.deepEqual(watched,[['job','example/demo']]);
 await remove.onclick();assert.equal(requests.length,1);
 card.onclick();assert.equal(get('view').hidden,false);
 confirmResult=true;await remove.onclick();
 assert.equal(requests[1].url,'/api/reports/'+item.id+'/delete');
 assert.deepEqual(JSON.parse(requests[1].options.body),{confirm:item.id});
 assert.equal(get('view').hidden,true);
 assert.equal(get('view').src,'about:blank');
 assert.equal(get('cards').textContent,L('ui.shell.none'));
});
