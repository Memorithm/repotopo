/* Standard Node regression for the browser's pure exporters. No app dependency. */
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const root=path.join(__dirname,'..','repotopo');
const window={};
const clicked=[];
const revoked=[];
const controls={exportHtml:{},exportJson:{},exportStatus:{},issues:{innerHTML:""}};
const makeAnchor=()=>({click(){clicked.push({href:this.href,download:this.download});},remove(){}});
vm.runInNewContext(fs.readFileSync(path.join(root,'site','export.js'),'utf8'),{
 window,Blob,URL:{createObjectURL:blob=>{clicked.push(blob);return 'blob:local';},revokeObjectURL:url=>revoked.push(url)},
 document:{createElement:makeAnchor,getElementById:key=>controls[key],body:{appendChild(){}}},setTimeout:f=>f(),
});
const E=window.TOPO_EXPORT;
const severity=['critique','élevé','moyen','faible','info'];
const report={repo:'example/demo',head:{sha:'a'.repeat(40)},generated_at:'2026-01-01T00:00Z',
 provenance:{graph_version:2,sha:'a'.repeat(40)},metrics:{jamais_lances:161},
 graph:{nodes:[{id:'one'}]},diff:{resolved:[{key:'old'}]},issues:Array.from({length:207},(_,i)=>({
 key:'issue-'+i,title:'Anomaly '+i,detail:'Details <script>alert(1)</script>',fix:'Fix & review',category:'test',
 severity:severity[i%5],accepted:i%7===0?'intentional':undefined,new:i%3===0,path:'src/a<.rs',line:i+1,
 links:[{hypothesis:true,label:'Proposed',path:'x.rs',reasons:['reason'],code:'</pre><img src=x onerror=alert(1)>'}],
 }))};
function translator(lang){
 const cat=JSON.parse(fs.readFileSync(path.join(root,'locales',lang+'.json'),'utf8'));
 return (k,p={})=>(cat[k]||k).replace(/\{(\w+)\}/g,(_,n)=>String(p[n]??''));
}
test('JSON retains every issue and all original report fields, with exact counts',()=>{
 const actual=JSON.parse(E.json(report,'fr'));
 assert.equal(actual.issues.length,207);
 assert.equal(actual.export.issue_count,207);
 assert.equal(actual.export.accepted_count,30);
 assert.equal(actual.export.open_count,177);
 assert.equal(actual.export.filters_applied,false);
 const {export:meta,...original}=actual;
 assert.deepEqual(original,JSON.parse(JSON.stringify(report)));
 assert.equal(meta.language,'fr');
 assert.equal(report.export,undefined);
});
test('HTML shows all records, preserves special characters safely, and covers all languages',()=>{
 for(const lang of ['en','fr','ja','ko']){
  const L=translator(lang),output=E.html(report,lang,L);
  assert.equal((output.match(/data-issue-index="/g)||[]).length,207);
  assert.equal((output.match(/<article class="issue"/g)||[]).length,207);
  assert.ok(output.includes('207. Anomaly 206'));
  assert.ok(output.includes('issue-206'));
  assert.ok(output.includes(L('ui.export.count',{total:207,open:177,accepted:30})));
  assert.ok(output.includes('intentional'));
  assert.ok(output.includes('src/a&lt;.rs:207'));
  assert.ok(output.includes('&lt;script&gt;alert(1)&lt;/script&gt;'));
  assert.ok(output.includes('&lt;/pre&gt;&lt;img'));
  assert.ok(!output.includes('<script>')&&!output.includes('<img'));
  assert.ok(output.includes('Content-Security-Policy'));
  assert.ok(output.includes(L('ui.export.hypotheses')));
 }
});
test('empty reports remain exportable and filenames are safe',()=>{
 const empty={repo:'bad/../name','head':{},issues:[]},L=translator('en');
 assert.equal(JSON.parse(E.json(empty,'en')).export.issue_count,0);
 assert.ok(E.html(empty,'en',L).includes(L('ui.export.none')));
 const name=E.filename(empty,'json');
 assert.ok(!name.includes('/')&&!name.includes('\\'));
 assert.ok(name.endsWith('-all-issues.json'));
});
test('download uses local Blob URL, correct content and filename, then revokes URL',async()=>{
 for(const format of ['html','json']){
  clicked.length=0;revoked.length=0;
  E.download(report,format,{lang:'fr',L:translator('fr')});
  assert.equal(clicked.length,2);
  assert.equal(clicked[1].href,'blob:local');
  assert.equal(clicked[1].download,E.filename(report,format));
  assert.deepEqual(revoked,['blob:local']);
  const content=await clicked[0].text();
  assert.ok(clicked[0].type.startsWith(format==='json'?'application/json':'text/html'));
  assert.equal(format==='json'?JSON.parse(content).issues.length:(content.match(/data-issue-index="/g)||[]).length,207);
 }
});

test('button callbacks export the full report even with an empty filtered view',async()=>{
 const L=translator('fr');
 E.bind(report,{lang:'fr',L});
 for(const [button,format] of [['exportHtml','html'],['exportJson','json']]){
  clicked.length=0;
  controls[button].onclick();
  assert.equal(controls.issues.innerHTML,'');
  assert.equal(controls.exportStatus.textContent,L('ui.export.ready',{n:207}));
  const content=await clicked[0].text();
  assert.equal(format==='json'?JSON.parse(content).issues.length:(content.match(/data-issue-index="/g)||[]).length,207);
 }
});
