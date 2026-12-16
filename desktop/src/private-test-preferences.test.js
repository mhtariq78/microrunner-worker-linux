import { test } from 'node:test';
import assert from 'node:assert/strict';
import { privateTests, readPrivateTests, setPrivateTest } from './private-test-preferences.js';
function store(){
 const data=new Map();
 return {getItem:k=>data.has(k)?data.get(k):null,setItem:(k,v)=>data.set(k,v),data};
}
test('private preferences start unchecked and persist each exact local scope independently',()=>{
 const s=store();
 const ids=privateTests.map(x=>x.id);
 assert.deepEqual(Object.values(readPrivateTests(s)),[false,false,false,false,false]);
 setPrivateTest(s,ids[1],true);
 assert.deepEqual(Object.values(readPrivateTests(s)),[false,true,false,false,false]);
 setPrivateTest(s,ids[2],true);
 setPrivateTest(s,ids[1],false);
 assert.deepEqual(Object.values(readPrivateTests(s)),[false,false,true,false,false]);
 assert.equal(s.data.size,1);
});
test('public IDs, server PNG agreement ID and invalid selections are rejected without writes',()=>{
 const s=store();
 for(const id of ['word-to-pdf','image-reducer','synthetic-image-resize','synthetic-render','private-av-call','python-csv-quality','r-csv-summary','fixed-collections-xlsx'])
   assert.throws(()=>setPrivateTest(s,id,true));
 assert.throws(()=>setPrivateTest(s,privateTests[0].id,'true'));
 assert.equal(s.data.size,0);
});
test('unavailable and corrupt storage fails closed without claiming persistence',()=>{
 const absent={getItem:()=>null,setItem:()=>{}};
 assert.throws(()=>setPrivateTest(absent,privateTests[0].id,true));
 const corrupt={getItem:()=>JSON.stringify({version:1,selected:{malicious:true}}),setItem:()=>assert.fail('invalid record must not be written')};
 assert.throws(()=>setPrivateTest(corrupt,privateTests[0].id,true));
});

test('new fixed RGB and CSV preferences migrate off without rewriting or sharing existing consent',()=>{
 const s=store();
 const key='microrunner.private-test-preferences.v1';
 const raw=JSON.stringify({version:1,selected:{'fixed-synthetic-pdf':true,'fixed-collections-xlsx':true,'two-seat-loopback':true}});
 s.setItem(key,raw);
 assert.deepEqual(Object.values(readPrivateTests(s)),[true,false,true,false,false]);
 assert.equal(s.getItem(key),raw,'Reading does not rewrite the older preference record');
 setPrivateTest(s,'fixed-rgb-resize',true);
 assert.deepEqual(Object.values(readPrivateTests(s)),[true,false,true,true,false]);
 setPrivateTest(s,'fixed-csv-summary',true);
 assert.deepEqual(Object.values(readPrivateTests(s)),[true,false,true,true,true]);
 assert.equal(JSON.parse(s.getItem(key)).version,3);
});

test('v2 Collections consent does not migrate into fixed native Excel',()=>{
 const s=store();
 const key='microrunner.private-test-preferences.v1';
 s.setItem(key,JSON.stringify({version:2,selected:{'fixed-synthetic-pdf':true,'fixed-collections-xlsx':true,'two-seat-loopback':false,'fixed-rgb-resize':true,'fixed-csv-summary':true}}));
 let saved=readPrivateTests(s);
 assert.equal(saved['fixed-native-excel'],false);
 assert.equal(Object.hasOwn(saved,'fixed-collections-xlsx'),false);
 assert.equal(saved['fixed-synthetic-pdf']&&saved['fixed-rgb-resize']&&saved['fixed-csv-summary'],true);
 saved=setPrivateTest(s,'fixed-native-excel',true);
 assert.equal(saved['fixed-native-excel'],true,'Workbook choice requires a new explicit opt-in');
});
