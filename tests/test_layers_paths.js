const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const root=path.join(__dirname,'..','repotopo');
const window={},clicked=[],revoked=[];
const controls=Object.fromEntries(['layerExportJson','layerExportMd','layerExportStatus','pathExportJson','pathExportMd','pathExportStatus'].map(x=>[x,{}]));
const document={createElement:()=>({click(){clicked.push({href:this.href,download:this.download});},remove(){}}),getElementById:k=>controls[k],body:{appendChild(){}}};
for(const f of ['layer_export.js','path_export.js'])vm.runInNewContext(fs.readFileSync(path.join(root,'site',f),'utf8'),{window,Blob,URL:{createObjectURL:b=>{clicked.push(b);return 'blob:local';},revokeObjectURL:u=>revoked.push(u)},document,setTimeout:f=>f()});
const LE=window.TOPO_LAYER_EXPORT,PE=window.TOPO_PATH_EXPORT;
const report={repo:'example/demo',head:{sha:'a'.repeat(40)},generated_at:'2026-01-01T00:00Z',provenance:{sha:'a'.repeat(40),repo_id:5},responses:['c'],
 layers:{classification_schema:'repotopo.layer-classification/v2',families:[{family:'A',members:['A1','A2']}],layers:[
  {id:'A1',state:'en_service',activation_basis:'static_entry_path',code:['a','b'],docs:['README.md'],files:['src/a.rs'],workflows:['ci.yml'],flags:[]},
  {id:'A2',state:'lancable',activation_basis:'declared_mode_or_unobserved_target',code:['c'],flags:['main --a2'],flag_refs:[{target:'bin:main',flag:'--a2',target_status:'workflow'}],docs:[]}]},
 graph:{nodes:[{id:'a',path:'src/a.rs',status:'produit'},{id:'b',status:'api'},{id:'c',status:'orphelin',unresolved:[{ref:'missing'}]}],targets:[{id:'bin:main',kind:'bin',uses:['a'],status:'workflow'}],edges:[['a','b',1],['b','c',2],['c','a',1]],edge_info:{'b>c':['src/b.rs',12,'path']}},
 axes:{nodes:{a:{observed:{s:'proven',ref:{receipt:'r'}}},c:{observed:{s:'stale'}},'bin:main':{observed:{s:'unknown'}}},edges:{'a>b':{observed:{s:'partial'}},'b>c':{observed:{s:'absent',ref:{receipt:'r'}}}},receipts:[{id:'r',sha:'a'.repeat(40),current:true}]},
 issues:[{key:'couche:A2',node:'c',accepted:'intentional',title:'Review <script>'},{key:'doc',path:'README.md',title:'Doc'},{key:'irrelevant',node:'other'}],
 diff:{edges_added:[['b','c']],edges_removed:[['old','c']],evidence_changes:[{id:'a>b',kind:'edge'}]}};
const I=lang=>({lang,L:(k,p={})=>{const c=JSON.parse(fs.readFileSync(path.join(root,'locales',lang+'.json'),'utf8'));return (c[k]||k).replace(/\{(\w+)\}/g,(_,n)=>String(p[n]??''));}});
test('layers export all families, layers, related accepted issues, exact evidence and full flag IDs',()=>{
 const d=JSON.parse(LE.json(report,'en'));
 assert.equal(d.counts.layers,2);assert.equal(d.counts.families,1);assert.equal(d.counts.members,4);assert.equal(d.counts.issues,2);
 assert.deepEqual(d.layers[0].observed_members,['a']);assert.deepEqual(d.layers[1].observed_members,[]);
 assert.equal(d.layers[1].flag_refs[0].target,'bin:main');
 assert.ok(d.issues.some(x=>x.key==='couche:A2'&&x.accepted));
 assert.ok(d.issues.some(x=>x.key==='doc'));
 assert.equal(report.layers.layers[0].member_ids,undefined);
 for(const l of ['en','fr','ja','ko']){const md=LE.markdown(report,I(l));assert.ok(md.includes('A1')&&md.includes('A2')&&md.includes('bin:main'));assert.ok(md.includes('repotopo.layers-export/v1'));assert.ok(md.includes(I(l).L('ui.layer_export.scope')));}
});
test('legacy layer export retains original state, disclaims unavailable classification and empty export works',()=>{
 const d=JSON.parse(LE.json({...report,layers:{families:[],layers:[{id:'old',state:'lancable',code:['b'],flags:['main --old']}]}},'en'));
 assert.equal(d.counts.legacy_layers,1);assert.equal(d.layers[0].state,'lancable');assert.equal(d.layers[0].classification,'legacy_static_unqualified');
 assert.equal(JSON.parse(LE.json({repo:'x'},'en')).counts.layers,0);
});
test('paths export full graph, executable hops, all six axes, missing evidence unknown, and selected first break',()=>{
 const view={query:{axis:'observed'},paths:[['bin:main','a','b','c'],['a','b','c']],limits:{shortest_paths_per_selected_entry:5}};
 const d=JSON.parse(PE.json(report,I('en'),view));
 assert.equal(d.counts.nodes,4);assert.equal(d.counts.edges,4);assert.equal(d.counts.receipts,1);
 assert.equal(d.filters_applied_to_inventory,false);assert.equal(d.edges.find(e=>e.id==='bin:main>a').axes.observed.s,'unknown');
 assert.equal(d.edges.find(e=>e.id==='b>c').code.line,12);assert.equal(d.selected_view.paths[0].first_break_by_axis.observed,0);
 assert.equal(d.selected_view.paths[1].first_break_by_axis.observed,1);
 assert.equal(d.diff.edges_removed[0][0],'old');assert.equal(d.nodes.find(n=>n.id==='c').axes.observed.s,'stale');
 assert.equal(d.axes.length,6);assert.ok(d.edges.every(e=>Object.keys(e.axes).length===6));
 for(const l of ['en','fr','ja','ko']){const md=PE.markdown(report,I(l),view);assert.ok(md.includes('bin:main')&&md.includes('b>c')&&md.includes('repotopo.paths-evidence-export/v1'));assert.ok(md.includes(I(l).L('ui.path_export.scope')));}
});
test('all four buttons download local full JSON or Markdown with safe names',async()=>{
 LE.bind(report,I('fr'));PE.bind(report,I('fr'),()=>({paths:[]}));
 for(const [button,format] of [['layerExportJson','json'],['layerExportMd','md'],['pathExportJson','json'],['pathExportMd','md']]){
  clicked.length=0;revoked.length=0;controls[button].onclick();
  assert.equal(clicked.length,2);assert.ok(clicked[1].download.endsWith('.'+format));assert.ok(!clicked[1].download.includes('/'));assert.deepEqual(revoked,['blob:local']);
  const data=await clicked[0].text();assert.ok(data.includes(button.startsWith('layer')?'repotopo.layers-export/v1':'repotopo.paths-evidence-export/v1'));
 }
});
