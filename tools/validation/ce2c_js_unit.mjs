/* Offline unit tests of the actual browser migration source, not browser acceptance.
 * No external dependencies. The lightweight nodes below are unit-test doubles,
 * not substitutes for DOMParser, XMLSerializer or end-to-end browser testing. */
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import crypto from 'node:crypto';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const [target,reportPath]=process.argv.slice(2);
assert(target&&reportPath,'Usage: node tools/validation/ce2c_js_unit.mjs <CE-2C.xlsx> <external-results.json>');
assert(!path.resolve(reportPath).startsWith(root+path.sep),'Write results outside repo');
const digest=b=>crypto.createHash('sha256').update(b).digest('hex');
const bytes=fs.readFileSync(target);
// Exact pinned targets: historical CE-2C checkpoint and the official v3.3.0 workbook.
const targets={'ab3604ea680c403d0b4f06326abaf3bba33d0a54cfd46c3066f748acc9f8d1a9':'CE-2C','d2ba6e5d111898d16086b595e32c8160e24a337f172048209dcbee2be379b11d':'v3.3.0'};
assert(Object.hasOwn(targets,digest(bytes)),'Target is not a pinned regression target');
const require=createRequire(import.meta.url);
const JSZip=require(path.join(root,'docs/vendor/jszip-3.10.1.min.js'));
const source=fs.readFileSync(path.join(root,'docs/migration.js'),'utf8');
const marker='window.CommunityMigration = Object.freeze({ migrate });';assert(source.includes(marker));
const env={window:{},TextDecoder,Uint8Array,DataView,URL,JSZip};
vm.runInNewContext(source.replace(marker,marker+'\n window.__unit = {preflightZip,boundedMember,partKind,checked,transfer,setOpeningPositions};'),env);
const u=env.window.__unit, tests=[];
async function test(name,fn){try{const detail=await fn();tests.push({test:name,status:'PASS',detail});}catch(e){tests.push({test:name,status:'FAIL',detail:String(e)});}console.log(JSON.stringify(tests.at(-1)));}
await test('actual_CE2C_ZIP_preflight_and_bounded_CRC',async()=>{
 const entries=u.preflightZip(new Uint8Array(bytes));for(const n of [18,19,20])assert(entries.has(`xl/worksheets/ce2b${n}.xml`));
 const z=await JSZip.loadAsync(bytes),budget={total:0};for(const [name,meta] of entries)await u.boundedMember(z.file(name),meta,budget);
 assert.equal(budget.total,[...entries.values()].reduce((s,m)=>s+m.expanded,0));return {members:entries.size,expanded_bytes:budget.total};
});
for(const v of ['3.0.0','3.1.0','3.2.0'])await test(`historical_ZIP_preflight_${v}`,()=>{const dir=path.join(root,'docs/releases'),name=fs.readdirSync(dir).find(n=>n.includes(`_v${v}_`)&&n.endsWith('.xlsx'));assert(name);return {members:u.preflightZip(new Uint8Array(fs.readFileSync(path.join(dir,name)))).size};});
await test('narrow_part_policy',()=>{assert.equal(u.partKind('xl/worksheets/ce2b18.xml'),'worksheet');assert.equal(u.partKind('xl/worksheets/ce2b21.xml'),undefined);assert.equal(u.partKind('xl/unexpected.xml'),undefined);assert.equal(u.partKind('xl/../sheet1.xml'),undefined);});
await test('unexpected_component_rejected',async()=>{const z=await JSZip.loadAsync(bytes);z.file('xl/unexpected.xml','<synthetic/>',{createFolders:false});const b=await z.generateAsync({type:'uint8array',compression:'DEFLATE'});assert.throws(()=>u.preflightZip(b),/Unsupported/);});
await test('excel_parts_in_own_workbook_only',async()=>{
 for(const name of ['xl/printerSettings/printerSettings1.bin','xl/comments1.xml','xl/drawings/vmlDrawing1.vml','xl/threadedComments/threadedComment1.xml','xl/persons/person.xml','docMetadata/LabelInfo.xml']){
  const z=await JSZip.loadAsync(bytes);z.file(name,'synthetic',{createFolders:false});const b=await z.generateAsync({type:'uint8array',compression:'DEFLATE'});
  assert(u.preflightZip(b,true).has(name));assert.throws(()=>u.preflightZip(b),/Unsupported/);assert.equal(u.partKind(name),undefined);
 }
});
await test('decimal_ratings_and_dates',()=>{assert.equal(u.checked('rating',{kind:'number',data:'7.25'},{},{ }).data,'7.25');assert.equal(u.checked('completed_on',{kind:'text',data:'2026-11-01'},{},{}).data,'2026-11-01');assert.throws(()=>u.checked('rating',{kind:'number',data:'7_25'},{},{}));});
class El {
 constructor(name,attrs={},doc=null){this.localName=name;this.prefix=null;this.attrs={...attrs};this.children=[];this.ownerDocument=doc||{createElementNS:(_ns,n)=>new El(n,{},this.ownerDocument)};this._text='';}
 getAttribute(n){return this.attrs[n]??null;}setAttribute(n,v){this.attrs[n]=String(v);}setAttributeNS(_ns,n,v){this.setAttribute(n,v);}removeAttribute(n){delete this.attrs[n];}
 appendChild(c){this.children.push(c);c.parent=this;return c;}insertBefore(c,n){if(n){this.children.splice(this.children.indexOf(n),0,c);c.parent=this;}else this.appendChild(c);return c;}
 remove(){this.parent.children.splice(this.parent.children.indexOf(this),1);}set textContent(v){this._text=String(v);}get textContent(){return this._text+this.children.map(c=>c.textContent).join('');}
}
const blank={kind:'text',data:''};const values=(status='',rating='',date='')=>({status:{kind:'text',data:status},rating:{kind:'number',data:rating},completed_on:{kind:'text',data:date}});
const entry=(sheet,row,role,present,vals=values())=>({row:new El('row',{r:row}),columns:{status:'H',completed_on:'I',rating:'Q'},values:vals,assetRole:role,rolePresent:present,location:{sheet,row,title:'Synthetic fixture'}});
const book=(entries)=>({index:new Map(entries),duplicates:{},missing:[],legacyProjectSheets:[],changed:new Set(),docs:new Map(),date1904:false});
const main='Canon Release Checklist',extra='Documentaries & Extras',opt='Optional & Excluded';
await test('invalid_blank_and_missing_role_rejection',()=>{
 for(const [role,present] of [['bogus',true],['',true],['',false]]){const target=book([['MCU-000001',entry(main,2,'Individual',true)],['DOC-000001',entry(extra,2,role,present)]]),r={};assert.equal(u.transfer(book([]),target,null,r),false);assert.equal(r.result,'blocked: invalid or unsupported workbook');assert(r.invalid_asset_role_ids.includes('DOC-000001'));}
});
await test('historical_progress_and_cross_sheet_transfer',()=>{
 const ids=['OPT-000037','DOC-000001','DOC-000025','DOC-000031','DOC-000037','DOC-000038','DOC-000083','DOC-000084'];
 const old=book(ids.map((id,i)=>[id,entry(i===0?main:extra,i+2,'',false,values(i===0?'Not Started':'Completed',String(7.25+i/4),'2026-11-01'))]));
 const target=book(ids.map((id,i)=>[id,entry(i===0?opt:extra,i+2,i<4?'Aggregate marker':'Excluded unitemized unit',true)]));
 const r={};assert.equal(u.transfer(old,target,null,r),true);assert.equal(r.historical_progress.length,8);assert.equal(r.copied_fields.status,8);assert.equal(r.copied_fields.rating,8);assert.equal(r.copied_fields.completed_on,8);assert.equal(r.moved.length,1);
 for(const [i,id] of ids.entries()){const cells=target.index.get(id).row.children;assert.equal(cells.find(c=>c.getAttribute('r').startsWith('Q')).textContent,String(7.25+i/4));assert.equal(cells.find(c=>c.getAttribute('r').startsWith('I')).textContent,'2026-11-01');assert.equal(cells.find(c=>c.getAttribute('r').startsWith('H')).textContent,i===0?'Not Started':'Completed');}return {historical_records:8,fields:24};
});
await test('untouched_historical_not_started_stays_blank',()=>{
 const old=book([['DOC-000001',entry(extra,2,'',false,values('Not Started'))]]),target=book([['DOC-000001',entry(extra,2,'Aggregate marker',true)]]),r={};
 assert.equal(u.transfer(old,target,null,r),true);assert.equal(r.historical_progress.length,0);assert.equal(r.copied_fields.status,undefined);assert.equal(target.index.get('DOC-000001').row.children.length,0);
});
await test('eligibility_aware_navigation_and_fallback',()=>{
 const target=book([['DOC-000001',entry(extra,2,'Aggregate marker',true,values('On Hold'))],['DOC-000002',entry(extra,3,'Individual',true)]]);
 const makeView=()=>{const root=new El('worksheet'),views=root.appendChild(new El('sheetViews')),view=views.appendChild(new El('sheetView')),pane=view.appendChild(new El('pane',{state:'frozen',topLeftCell:'C2'}));target.docs.set(extra,{doc:{documentElement:root}});return pane;};
 const pane=makeView();u.setOpeningPositions(target);assert.equal(pane.getAttribute('topLeftCell'),'C3');
 const cell=target.index.get('DOC-000002').row.appendChild(new El('c',{r:'H3',t:'inlineStr'}));cell.appendChild(new El('is')).appendChild(new El('t')).textContent='Completed';u.setOpeningPositions(target);assert.equal(pane.getAttribute('topLeftCell'),'C3');
});
const result={scope:'Node unit tests of actual JS functions; DOM-shaped doubles for logic only, not browser end-to-end',target_sha256:digest(bytes),target_name:targets[digest(bytes)],tests,counts:Object.fromEntries(['PASS','FAIL'].map(s=>[s,tests.filter(t=>t.status===s).length]))};
fs.writeFileSync(reportPath,JSON.stringify(result,null,2)+'\n');process.exitCode=result.counts.FAIL?1:0;
