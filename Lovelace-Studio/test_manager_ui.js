/* Frontend workflow tests with a lightweight DOM and fake ingress API.
   Run: node --test test_manager_ui.js. Not a browser rendering test. */
'use strict';
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const test = require('node:test');
const source = fs.readFileSync(__dirname+'/manager.js','utf8');
const html = fs.readFileSync(__dirname+'/index.html','utf8');
const target = {path:'premium-dark',id:'test-dashboard',title:'Premium Dark'};
const other = {path:'other-test',id:'other-id',title:'Other'};
const views = [{path:'home',title:'Home'}];
const baseline = 'a'.repeat(64);
const oldYaml = 'views:\n- path: home\n  title: Home\n';
const draftYaml = 'views:\n- path: home\n  title: Updated 🎮\n';
class El {
  constructor(){this.children=[];this.value='';this.checked=false;this.disabled=false;this.hidden=false;this.open=false;this.events={};this.style={};this.classList={toggle(){},add(){},remove(){}};this.clientHeight=0;this.scrollLeft=0;this.scrollTop=0;}
  set textContent(s){this.text=String(s);this.children=[]}
  get textContent(){return this.text||''}
  replaceChildren(...children){this.children=children;this.text=''}
  append(...children){this.children.push(...children)}
  addEventListener(name,cb){this.events[name]=cb}
  scrollIntoView(){}
  click(){}
}
async function harness(options={}){
  const ids=new Map([...html.matchAll(/id="(dm-[^"]+)"/g)].map(m=>[m[1],new El()]));
  const $=id=>{assert(ids.has('dm-'+id),'Unknown element '+id);return ids.get('dm-'+id)};
  const calls=[];let parts=[],live=oldYaml,activeTarget=target,saveCount=0;
  let state={...options};
  const response=(data,status=200)=>({status,ok:status>=200&&status<300,json:async()=>data});
  const preview=(operation='update')=>({preview_id:'preview-test',path:activeTarget.path,title:activeTarget.title,operation,
    current_views:views,proposed_views:views,changes:{changed_count:1,added_count:0,removed_count:0,unchanged_count:0,changed:views,added:[],removed:[],root_count:0,root_keys:[],reordered:false},diff:'- title: Home\n+ title: Updated',truncated:false});
  const api=async(url,opt)=>{
    const action=url.split('/').pop(),body=JSON.parse(opt.body);calls.push({action,body});
    assert.equal(opt.headers['X-Studio-CSRF'],'test-csrf');
    if(action==='list')return response({dashboards:[target,other]});
    if(action==='load'){activeTarget=body.path===target.path?target:other;assert.equal(body.dashboard_id,activeTarget.id);return response({dashboard:activeTarget,baseline,yaml:live,views});}
    if(action==='upload-start'){assert.equal(body.path,activeTarget.path);assert.equal(body.baseline,baseline);parts=[];return response({upload_id:'upload-test',chunk_size:49152});}
    if(action==='upload-part'){assert.equal(body.offset,parts.reduce((n,b)=>n+b.length,0));parts.push(Buffer.from(body.data,'base64'));assert(Buffer.byteLength(opt.body)<96*1024);return response({received:parts.reduce((n,b)=>n+b.length,0)});}
    if(action==='upload-finish'){if(state.invalid)return response({error:'Invalid YAML (line 2)'},400);if(state.noChange)return response({no_change:true,message:'No configuration changes detected.'});return response(preview());}
    if(action==='upload-cancel')return response({cancelled:true});
    if(action==='backups')return response({backups:[{id:'backup-test',created_at:'2026-12-30T13:00:00Z',reason:'update',views:1}]});
    if(action==='restore-preview')return response(preview('rollback'));
    if(action==='apply'){
      assert.equal(body.confirm,activeTarget.path);assert.equal(body.preview_id,'preview-test');assert.equal(body.confirmed,true);
      if(state.failSave)return response({error:'Dashboard changed since preview.'},409);
      saveCount++;live=Buffer.concat(parts).toString('utf8')||oldYaml;return response({message:'Saved and verified',backup_id:'new-backup'});
    }
    throw Error('Unexpected action '+action);
  };
  const context={document:{getElementById:id=>ids.get(id),querySelector:()=>({content:'test-csrf'}),
    createElement:()=>new El(),createDocumentFragment:()=>new El(),createTextNode:text=>text},
    window:{confirm:()=>state.confirmDiscard!==false,addEventListener(){}},Option:class{constructor(label,value){this.label=label;this.value=value}},
    TextEncoder,TextDecoder,Blob,btoa,URL,fetch:api,requestAnimationFrame:cb=>setImmediate(cb)};
  vm.createContext(context);vm.runInContext(source,context);
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal($('select').value,target.path);
  assert.equal($('file').disabled,false);
  const choose=async(text=draftYaml,name='new-dashboard.yaml')=>{
    $('file').files=[new File([text],name)];
    await $('file').onchange();
  };
  return {$,calls,choose,state,get saveCount(){return saveCount},get received(){return Buffer.concat(parts).toString('utf8')}};
}
test('guided import checks the file automatically and applies only with named acknowledgement',async()=>{
 const h=await harness(),{$}=h;
 assert.equal($('apply').disabled,true);
 await h.choose();
 assert.deepEqual(h.calls.map(c=>c.action),['list','load','upload-start','upload-part','upload-finish']);
 assert.equal(h.received,draftYaml);
 assert.equal($('preview-panel').hidden,false);
 assert.equal($('diff-panel').open,false);
 assert.match($('preview-summary').textContent,/1 changed/);
 assert.match($('apply').textContent,/Premium Dark/);
 assert.equal($('apply').disabled,true);
 await $('apply').onclick();assert.equal(h.saveCount,0);
 $('ack').checked=true;$('ack').onchange();
 assert.equal($('apply').disabled,false);
 await $('apply').onclick();
 assert.equal(h.saveCount,1);
 assert.equal($('preview-panel').hidden,true);
 assert.match($('status').textContent,/Success: Premium Dark.*verified/);
 assert.match($('status').textContent,/new-backup/);
 assert.equal(h.calls.at(-1).action,'load');
});
test('cancel and edit invalidate the preview; switching target asks before discarding',async()=>{
 const h=await harness({confirmDiscard:false}),{$}=h;
 await h.choose();
 $('ack').checked=true;$('ack').onchange();
 $('select').value=other.path;$('select').onchange();
 assert.equal($('select').value,target.path);
 $('cancel').onclick();
 assert.equal($('yaml').value,draftYaml);
 assert.equal($('apply').disabled,true);
 await $('preview').onclick();
 $('ack').checked=true;$('ack').onchange();
 $('yaml').value+='\n# edit';$('yaml').events.input();
 assert.equal($('preview-panel').hidden,true);assert.equal($('apply').disabled,true);
 h.state.confirmDiscard=true;$('select').value=other.path;$('select').onchange();
 assert.equal($('workspace').hidden,true);
 assert.equal(h.saveCount,0);
});
test('invalid YAML retains draft and allows recheck; rejected save allows no silent retry',async()=>{
 const h=await harness({invalid:true,failSave:true}),{$}=h;
 await h.choose('not good yaml');
 assert.match($('status').textContent,/Invalid YAML/);
 assert.equal($('yaml').value,'not good yaml');assert.equal($('apply').disabled,true);
 h.state.invalid=false;await $('preview').onclick();
 $('ack').checked=true;$('ack').onchange();await $('apply').onclick();
 assert.equal(h.saveCount,0);assert.equal($('preview').disabled,true);
 assert.match($('status').textContent,/Reload current YAML/);
 assert.equal($('yaml').value,'not good yaml');
});
test('no changes and wrong file type do not offer apply',async()=>{
 const h=await harness({noChange:true}),{$}=h;
 await h.choose('zip contents','bundle.zip');assert.match($('status').textContent,/not a ZIP/);
 assert.deepEqual(h.calls.map(c=>c.action),['list']);
 await h.choose(oldYaml);assert.match($('status').textContent,/nothing to apply/);
 assert.equal($('preview-panel').hidden,true);assert.equal($('apply').disabled,true);
 assert.equal(h.saveCount,0);
});
test('restore can be reached directly, uses named acknowledgement, and is explicitly applied',async()=>{
 const h=await harness(),{$}=h;
 await $('backups').onclick();
 const box=$('backup-list').children[0],buttons=box.children.at(-1).children;
 const restore=buttons.find(b=>b.textContent==='Preview restore');
 assert(restore);await restore.onclick();
 assert.match($('apply').textContent,/restore to Premium Dark/);
 assert.equal($('apply').disabled,true);$('ack').checked=true;$('ack').onchange();
 await $('apply').onclick();assert.equal(h.saveCount,1);
});

test('a rejected replacement file invalidates the previous preview, retaining the previous draft',async()=>{
 const h=await harness(),{$}=h;
 await h.choose();
 $('ack').checked=true;$('ack').onchange();assert.equal($('apply').disabled,false);
 await h.choose('ZIP contents','bundle.zip');
 assert.equal($('preview-panel').hidden,true);
 assert.equal($('apply').disabled,true);
 assert.equal($('yaml').value,draftYaml);
 assert.equal(h.saveCount,0);
});
