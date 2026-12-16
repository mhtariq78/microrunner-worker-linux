// Local-only review preferences. No Tauri command, hosting IDs or queue contract.
const KEY='microrunner.private-test-preferences.v1';
export const privateTests=Object.freeze([
 Object.freeze({id:'fixed-synthetic-pdf',label:'Synthetic Render',scope:'Fixed PDF sample only'}),
 Object.freeze({id:'fixed-native-excel',label:'Native Data to Excel',scope:'Fixed built-in workbook fixture only'}),
 Object.freeze({id:'two-seat-loopback',label:'Private text chat loopback',scope:'Two Windows seats on loopback only'}),
 Object.freeze({id:'fixed-rgb-resize',label:'Private RGB resize',scope:'Fixed 4 × 2 RGB sample resized to 2 × 1 only'}),
 Object.freeze({id:'fixed-csv-summary',label:'Private CSV summary',scope:'Fixed Amount/Pieces columns only'}),
]);
const ids=privateTests.map(item=>item.id);
const legacyIds=['fixed-synthetic-pdf','fixed-collections-xlsx','two-seat-loopback'];
const v2Ids=[...legacyIds,'fixed-rgb-resize','fixed-csv-summary'];
const defaults=()=>Object.fromEntries(ids.map(id=>[id,false]));
export function readPrivateTests(storage){
 const raw=storage.getItem(KEY);
 if(raw===null)return defaults();
 if(typeof raw!=='string'||raw.length>256)throw Error('Invalid private test preferences');
 const record=JSON.parse(raw);
 const authorized=record?.version===1?legacyIds:record?.version===2?v2Ids:record?.version===3?ids:null;
 if(!authorized||Object.keys(record).length!==2||!record.selected||
    Object.keys(record.selected).length!==authorized.length||
    !authorized.every(id=>Object.hasOwn(record.selected,id)&&typeof record.selected[id]==='boolean'))
   throw Error('Invalid private test preferences');
 return Object.fromEntries(ids.map(id=>[id,authorized.includes(id)&&record.selected[id]]));
}
export function setPrivateTest(storage,id,checked){
 if(!ids.includes(id)||typeof checked!=='boolean')throw Error('Invalid private test preference');
 const selected=readPrivateTests(storage);
 selected[id]=checked;
 storage.setItem(KEY,JSON.stringify({version:3,selected}));
 const observed=readPrivateTests(storage);
 if(!ids.every(key=>observed[key]===selected[key]))throw Error('Could not verify saved preferences');
 return observed;
}
