/* Admin ingress manager. All proposed YAML is treated as text, never rendered. */
(() => {
'use strict';
const $=id=>document.getElementById('dm-'+id);
const csrf=document.querySelector('meta[name="csrf"]').content;
const limit=6*1024*1024;
let dashboards=[], loaded=null, preview=null, busy=false, dirty=false, uncertain=false;
let original='', cachedLines=[], pendingFrame=null, preparedDownload=null;
const controls=['refresh','load','download','share','file','draft','preview','apply','cancel','backups','select','yaml','confirm','ack','colour'];
const status=(message,error=false)=>{ $('status').textContent=message; $('status').classList.toggle('error',error); };
const target=()=>({path:loaded.path,dashboard_id:loaded.id,baseline:loaded.baseline});
function selected(){return dashboards.find(d=>d.path===$('select').value);}
function updateButtons(){
 for(const id of controls) $(id).disabled=busy;
 $('load').disabled=busy||!selected();
 for(const id of ['download','share','file','draft','preview','backups','yaml','colour']) $(id).disabled=busy||!loaded;
 $('apply').disabled=busy||!preview||$('confirm').value!==preview.path||!$('ack').checked||uncertain;
 $('preview').disabled=$('preview').disabled||uncertain;
}
async function api(action,body={}){
 const r=await fetch('./api/dashboard/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-Studio-CSRF':csrf},cache:'no-store',body:JSON.stringify(body)});
 if(r.status===413)throw Error('Home Assistant gateway rejected the '+action+' request as too large (413). Refresh to the latest Beta and try again. Your draft is retained; no successful update has been confirmed.');
 let data;
 try{data=await r.json()}catch{throw Error('Home Assistant gateway returned an unexpected response. Status '+r.status+'.')}
 if(!r.ok){const err=Error(data.error||('Operation failed ('+r.status+')'));err.status=r.status;throw err;}
 return data;
}
async function uploadPreview(draft){
 const bytes=new TextEncoder().encode(draft);
 if(!bytes.length||bytes.length>limit)throw Error('Choose or paste non-empty YAML up to 6 MiB.');
 let id=null;
 try{
  $('preview').textContent='Preparing draft…';
  const upload=await api('upload-start',{...target(),size:bytes.length});
  id=upload.upload_id;
  const chunkSize=upload.chunk_size;
  if(typeof id!=='string'||!Number.isInteger(chunkSize)||chunkSize<1||chunkSize>48*1024)throw Error('Unexpected upload settings. Refresh Lovelace Studio.');
  for(let offset=0;offset<bytes.length;offset+=chunkSize){
   const part=bytes.subarray(offset,offset+chunkSize);
   let binary='';
   // Convert bytes without large argument lists; UTF-8 can span part boundaries.
   for(const byte of part)binary+=String.fromCharCode(byte);
   const result=await api('upload-part',{upload_id:id,offset,data:btoa(binary)});
   if(result.received!==offset+part.length)throw Error('Draft upload was not acknowledged. Validate again.');
   const progress='Uploading draft… '+Math.round(result.received/bytes.length*100)+'%';
   status(progress);$('preview').textContent=progress;
  }
  status('Validating and comparing complete YAML…');$('preview').textContent='Validating…';
  const result=await api('upload-finish',{upload_id:id});
  id=null;
  return result;
 }finally{
  $('preview').textContent='Validate & compare';
  if(id)try{await api('upload-cancel',{upload_id:id})}catch{/* Expires automatically. */}
 }
}
async function run(fn){
 if(busy)return;
 busy=true;updateButtons();
 try{await fn()}catch(e){status(e.message||'Operation failed.',true)}
 finally{busy=false;updateButtons()}
}
function clearPreview(){
 preview=null;$('preview-panel').hidden=true;$('confirm').value='';$('ack').checked=false;$('diff').replaceChildren();updateButtons();
}
function markDirty(){dirty=$('yaml').value!==original;clearPreview();cachedLines=$('yaml').value.split('\n');paint();}
function setYaml(value){
 $('yaml').value=value;cachedLines=value.split('\n');$('yaml').scrollTop=0;$('yaml').scrollLeft=0;dirty=value!==original;clearPreview();paint();
}
function dropLoaded(){
 loaded=null;original='';dirty=false;uncertain=false;clearPreview();$('workspace').hidden=true;$('backup-panel').open=false;$('backup-list').replaceChildren();$('yaml').value='';cachedLines=[];
}
function confirmDiscard(){
 return !dirty||window.confirm('Discard the unsaved YAML draft? You can download it first.');
}
async function refresh(){
 return run(async()=>{
  const before=$('select').value, data=await api('list');dashboards=data.dashboards;
  $('select').replaceChildren(new Option('Choose a dashboard',''),...dashboards.map(d=>new Option(d.title+'  ·  /'+d.path,d.path)));
  const preserved=dashboards.find(d=>d.path===before);
  if(loaded && (!preserved||preserved.id!==loaded.id)){
   if(dirty)download($('yaml').value,loaded.path+'-unsaved.yaml');
   dropLoaded();
  }
  $('select').value=preserved?before:(dashboards.find(d=>d.path==='premium-dark')?.path||'');
  status(dashboards.length?dashboards.length+' storage-mode dashboard(s) found. Choose a dashboard and load its current YAML.':'No manually configured storage dashboards found.');
 })
}
async function loadCurrent(){
 const d=selected();if(!d||!confirmDiscard())return;
 return run(async()=>{
  status('Reading live dashboard…');const data=await api('load',{path:d.path,dashboard_id:d.id});
  loaded={...data.dashboard,baseline:data.baseline};original=data.yaml;uncertain=false;setYaml(original);dirty=false;
  $('baseline').textContent='Loaded: '+loaded.title+'  ·  /'+loaded.path+'\n'+data.views.length+' view(s) · '+(new Blob([original]).size/1024).toFixed(0)+' KB';
  $('workspace').hidden=false;$('backup-list').replaceChildren();
  status('Live YAML loaded. Changes will not be saved until you validate, compare and confirm.');
 })
}
function download(text,filename){
 if(preparedDownload)URL.revokeObjectURL(preparedDownload);
 preparedDownload=URL.createObjectURL(new Blob([text],{type:'application/yaml;charset=utf-8'}));
 const link=document.createElement('a');link.href=preparedDownload;link.download=filename;link.className='btn secondary';link.textContent='Tap to download '+filename;
 $('download-link').replaceChildren(link);
 link.click();  // Keep a real link available if iOS blocks the first click.
}
function showPreview(p){
 clearPreview();
 if(p.no_change){status(p.message);return}
 preview=p;$('preview-panel').hidden=false;
 const oldPaths=new Set(p.current_views.map(v=>v.path)),newPaths=new Set(p.proposed_views.map(v=>v.path));
 const removed=p.current_views.filter(v=>!newPaths.has(v.path)).map(v=>v.path);
 const added=p.proposed_views.filter(v=>!oldPaths.has(v.path)).map(v=>v.path);
 $('preview-summary').textContent=(p.operation==='rollback'?'Restore backup':'Apply update')+' · '+p.title+'\nDashboard: /'+p.path+'\nViews: '+p.current_views.length+' → '+p.proposed_views.length+' · YAML lines: '+p.current_lines+' → '+p.proposed_lines+(added.length?'\nAdded paths: '+added.join(', '):'')+(removed.length?'\nRemoved paths: '+removed.join(', '):'');
 $('diff-note').hidden=!p.truncated;
 const frag=document.createDocumentFragment();
 for(const line of p.diff.split('\n')){
  const span=document.createElement('span');span.className=line.startsWith('+')?'diff-plus':line.startsWith('-')?'diff-minus':line.startsWith('@@')?'diff-hunk':'';
  span.textContent=line;frag.append(span,document.createTextNode('\n'));
 }
 $('diff').replaceChildren(frag);$('apply').textContent=p.operation==='rollback'?'Restore selected backup':'Apply update';updateButtons();
 status('YAML parsed and basic dashboard validation passed. Review the diff; no changes have been made.');$('preview-panel').scrollIntoView({block:'start',behavior:'smooth'});
}
async function backups(){
 if(!loaded)return;
 const r=await api('backups',target());$('backup-list').replaceChildren();
 if(!r.backups.length){$('backup-list').textContent='No backups yet.';return;}
 for(const b of r.backups){
  const box=document.createElement('div');box.className='dm-backup';
  const title=document.createElement('strong');let when=new Date(b.created_at);title.textContent=(Number.isNaN(when.valueOf())?b.created_at:when.toLocaleString())+' · '+b.views+' views';
  const p=document.createElement('p');p.className='muted';p.textContent='Before '+b.reason+' · '+b.id;
  const actions=document.createElement('div');actions.className='actions';
  const button=(label,callback,extra='')=>{const el=document.createElement('button');el.className='secondary '+extra;el.type='button';el.textContent=label;el.onclick=()=>run(callback);actions.append(el)};
  button('Download',async()=>{const x=await api('backup-download',{...target(),backup_id:b.id});download(x.yaml,x.filename);status('Backup exported.')});
  button('Preview restore',async()=>{if(!confirmDiscard())return;const x=await api('restore-preview',{...target(),backup_id:b.id});showPreview(x);});
  button('Delete',async()=>{if(!window.confirm('Permanently delete this backup? Download it first if you may need it.'))return;await api('backup-delete',{...target(),backup_id:b.id,confirmed:true,confirm:b.id});await backups();status('Backup deleted.')},'dm-danger');
  box.append(title,p,actions);$('backup-list').append(box);
 }
}
function paint(){
 if(pendingFrame!==null)return;
 pendingFrame=requestAnimationFrame(()=>{
  pendingFrame=null;
  const shell=$('editor'),area=$('yaml');
  if(!$('colour').checked){shell.classList.remove('coloured');return;}
  if(!area.clientHeight)return;
  shell.classList.add('coloured');
  // Colour only visible lines, preserving native textarea scrolling/selection.
  const lineHeight=23,start=Math.max(0,Math.floor(area.scrollTop/lineHeight)-1),
    end=Math.min(cachedLines.length,start+Math.ceil(area.clientHeight/lineHeight)+3);
  const frag=document.createDocumentFragment();
  function span(value,cls){const el=document.createElement('span');el.className=cls;el.textContent=value;frag.append(el);}
  for(let i=start;i<end;i++){
   const line=cachedLines[i], match=line.match(/^(\s*(?:-\s+)?)([^#:\[\]{}]+?)(:\s|:$)(.*)$/);
   if(/^\s*#/.test(line))span(line,'yaml-comment');
   else if(match){frag.append(document.createTextNode(match[1]));span(match[2],'yaml-key');span(match[3],'yaml-punct');span(match[4],'yaml-value');}
   else frag.append(document.createTextNode(line));
   frag.append(document.createTextNode('\n'));
  }
  $('highlight-code').replaceChildren(frag);
  $('highlight-code').style.transform='translate('+(-area.scrollLeft)+'px,'+(start*lineHeight-area.scrollTop)+'px)';
 });
}
$('refresh').onclick=refresh;$('load').onclick=loadCurrent;
$('select').onchange=()=>{if(loaded&&$('select').value!==loaded.path){if(!confirmDiscard()){$('select').value=loaded.path;return}dropLoaded();}updateButtons()};
$('yaml').addEventListener('input',markDirty);$('yaml').addEventListener('scroll',paint);$('colour').onchange=paint;window.addEventListener('resize',paint);
$('file').onchange=()=>run(async()=>{const file=$('file').files?.[0];$('file').value='';if(!file)return;if(!confirmDiscard())return;if(file.size>limit)throw Error('YAML file exceeds 6 MiB.');let raw;try{raw=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer())}catch{throw Error('The file is not valid UTF-8 YAML.')};setYaml(raw);status('Imported '+file.name+' as a draft. Validate & compare before applying.')});
$('download').onclick=()=>{if(loaded) download(original,loaded.path+'-live.yaml')};$('draft').onclick=()=>{if(loaded)download($('yaml').value,loaded.path+'-edited.yaml')};
$('share').onclick=()=>run(async()=>{if(!window.confirm('Save an unredacted copy of the current live dashboard to your shared folder?'))return;const r=await api('share',target());status('Saved privately on your local share:\n'+r.path+'\nOpen it in Nextpad++ or Files.')});
$('preview').onclick=()=>run(async()=>{if(uncertain)throw Error('Reload before applying another update.');const draft=$('yaml').value;if(new Blob([draft]).size>limit)throw Error('YAML exceeds 6 MiB.');clearPreview();status('Validating and comparing…');showPreview(await uploadPreview(draft));});
$('confirm').oninput=updateButtons;$('ack').onchange=updateButtons;$('cancel').onclick=()=>{clearPreview();status('Preview cancelled. No dashboard changes.')};
$('apply').onclick=()=>run(async()=>{
 if(!preview||!$('ack').checked||$('confirm').value!==preview.path)return;
 const p=preview;clearPreview();status('Saving a backup and applying the confirmed change…');
 try{const r=await api('apply',{preview_id:p.preview_id,confirm:p.path,confirmed:true});dirty=false;uncertain=false;status(r.message+'\nBackup: '+r.backup_id+'\nReload the current dashboard to continue.');dropLoaded();$('select').value=p.path;}
 catch(e){uncertain=true;status(e.message+'\nReload current YAML before attempting another update or restore.',true);}
});
$('backups').onclick=()=>run(backups);$('backup-panel').addEventListener('toggle',()=>{if($('backup-panel').open&&loaded&&!busy)run(backups);});
updateButtons();refresh();
})();
