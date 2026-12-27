'use strict';
const fs=require('node:fs'),vm=require('node:vm');
const assert=require('node:assert/strict'),test=require('node:test');
const src=fs.readFileSync(require.resolve('../repotopo/site/studio.js'),'utf8');
async function run({protocol='http:',hostname='127.0.0.1',available=true,pathname='/r/gh42/aaaaaaaaaaaa-bbbbbbbbbbbb/index.html'}={}){
 const b={hidden:true,disabled:false},s={hidden:true,textContent:''},calls=[];
 const T={head:{sha:'a'.repeat(40)},provenance:{key:'b'.repeat(64)}};
 const context={window:{TOPO:T,TOPO_UI:{L:k=>k}},document:{getElementById:id=>id==='studioBtn'?b:s},
   location:{protocol,hostname,pathname},fetch:async(url,params)=>{calls.push({url,params});return {ok:true,status:202,json:async()=>({available})};}};
 vm.runInNewContext(src,context);await new Promise(r=>setImmediate(r));return {b,s,calls};
}
test('ordinary offline reports never make requests or reveal Studio',async()=>{
 const x=await run({protocol:'file:'});assert.equal(x.b.hidden,true);assert.equal(x.calls.length,0);
 const y=await run({available:false});assert.equal(y.b.hidden,true);assert.equal(y.calls.length,1);
 const z=await run({hostname:'example.org'});assert.equal(z.calls.length,0);
});
test('configured loopback report launches only upon user click with exact identity',async()=>{
 const x=await run();assert.equal(x.b.hidden,false);assert.equal(x.calls.length,1);
 await x.b.onclick();assert.equal(x.calls.length,2);
 assert.equal(x.calls[1].url,'/api/reports/gh42/aaaaaaaaaaaa-bbbbbbbbbbbb/studio');
 assert.equal(x.calls[1].params.method,'POST');
 assert.equal(x.calls[1].params.headers['X-Repotopo'],'1');
 assert.deepEqual(JSON.parse(x.calls[1].params.body),{revision:'a'.repeat(40),report_key:'b'.repeat(64)});
 assert.equal(x.s.textContent,'ui.studio.opened');
});
