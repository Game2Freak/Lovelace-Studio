/* Admin ingress manager. All proposed YAML is treated as text, never rendered. */
(() => {
'use strict';
const $=id=>document.getElementById('dm-'+id);
const csrf=document.querySelector('meta[name="csrf"]').content;
const limit=6*1024*1024;
let dashboards=[], loaded=null, preview=null, busy=false, dirty=false, uncertain=false;
let original='', source='Current live YAML', cachedLines=[], pendingFrame=null, preparedDownload=null;
const controls=['refresh','load','download','share','file','draft','preview','apply','cancel','backups','select','yaml','ack','colour','check-editor'];
const status=(message,error=false)=>{ $('status').textContent=message; $('status').classList.toggle('error',error); };
const target=()=>({path:loaded.path,dashboard_id:loaded.id,baseline:loaded.baseline});
function selected(){return dashboards.find(d=>d.path===$('select').value);}
function updateButtons(){
 for(const id of controls) $(id).disabled=busy;
 $('load').disabled=busy||!selected();
 $('file').disabled=busy||!selected();
 $('backups').disabled=busy||!selected();
 for(const id of ['download','share','draft','preview','yaml','colour','check-editor']) $(id).disabled=busy||!loaded;
 const canApply=!!preview&&!!loaded&&preview.path===loaded.path&&!uncertain;
 $('apply').disabled=busy||!canApply||!$('ack').checked;
 $('ack').disabled=busy||!canApply;
 $('preview').disabled=$('preview').disabled||uncertain;
 $('check-editor').disabled=$('check-editor').disabled||uncertain;
 $('draft-check').hidden=!!preview;
 $('apply-hint').textContent=busy?'Please wait…':!canApply?'Review the current dashboard first.':$('ack').checked?'Ready. Studio will create a backup before applying.':'Tick the confirmation above to enable the update.';
}
function focusStatus(){ $('status').scrollIntoView({block:'nearest',behavior:'smooth'}); }
function updateDraft(){
 $('draft-info').textContent='Draft: '+source+' · '+(new Blob([$('yaml').value]).size/1024).toFixed(0)+' KB'+(dirty?' · Not applied':'');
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
  $('preview').textContent='Preparing draft…';$('check-editor').textContent='Preparing draft…';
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
   status(progress);$('preview').textContent=progress;$('check-editor').textContent=progress;
  }
  status('Validating and comparing complete YAML…');$('preview').textContent='Validating…';$('check-editor').textContent='Validating…';
  const result=await api('upload-finish',{upload_id:id});
  id=null;
  return result;
 }finally{
  $('preview').textContent='Check YAML & compare';$('check-editor').textContent='Check edited YAML';
  if(id)try{await api('upload-cancel',{upload_id:id})}catch{/* Expires automatically. */}
 }
}
async function run(fn){
 if(busy)return;
 busy=true;updateButtons();
 try{await fn()}catch(e){status(e.message||'Operation failed.',true);focusStatus()}
 finally{busy=false;updateButtons()}
}
function clearPreview(){
 preview=null;$('preview-panel').hidden=true;$('ack').checked=false;$('diff').replaceChildren();$('diff-panel').open=false;updateButtons();
}
function markDirty(){
 dirty=$('yaml').value!==original;source='Edited in Studio';clearPreview();cachedLines=$('yaml').value.split('\n');updateDraft();paint();
}
function setYaml(value){
 $('yaml').value=value;cachedLines=value.split('\n');$('yaml').scrollTop=0;$('yaml').scrollLeft=0;dirty=value!==original;clearPreview();updateDraft();paint();
}
function dropLoaded(){
 loaded=null;original='';source='Current live YAML';dirty=false;uncertain=false;clearPreview();$('workspace').hidden=true;$('edit-workspace').hidden=true;$('backup-panel').open=false;$('backup-list').replaceChildren();$('yaml').value='';cachedLines=[];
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
  $('select').value=preserved?before:(dashboards.find(d=>d.path==='premium-dark')?.path||(dashboards.length===1?dashboards[0].path:''));
  status(preview?'Dashboard list refreshed. Review the prepared changes below.':loaded&&dirty?'Dashboard list refreshed. Your draft is retained.':selected()?'Ready. Choose your updated YAML file, or open Advanced to edit the current dashboard.':dashboards.length?'Choose a dashboard to continue.':'No manually configured storage dashboards found.');
 })
}
async function readLive(d){
 status('Reading current '+d.title+' dashboard…');
 const data=await api('load',{path:d.path,dashboard_id:d.id});
 if(data.dashboard.path!==d.path||data.dashboard.id!==d.id)throw Error('Dashboard identity changed. Refresh the list and try again.');
 loaded={...data.dashboard,baseline:data.baseline};original=data.yaml;source='Current live YAML';uncertain=false;setYaml(original);dirty=false;
 $('baseline').textContent='Current: '+loaded.title+'  ·  /'+loaded.path+'\n'+data.views.length+' views · '+(new Blob([original]).size/1024).toFixed(0)+' KB';
 $('workspace').hidden=false;$('edit-workspace').hidden=false;$('backup-list').replaceChildren();
 updateDraft();paint();
}
async function loadCurrent(){
 const d=selected();if(!d||!confirmDiscard())return;
 return run(async()=>{
  clearPreview();await readLive(d);
  status('Current dashboard loaded. Edit or export it in Advanced, or choose an updated file.');
 });
}
async function checkDraft(){
 if(uncertain)throw Error('Reload current YAML in Advanced before checking another draft.');
 if(!loaded)throw Error('Choose a dashboard and load its current YAML first.');
 const draft=$('yaml').value;
 if(new Blob([draft]).size>limit)throw Error('YAML exceeds 6 MiB.');
 clearPreview();status('Checking YAML and comparing with your current dashboard…');
 showPreview(await uploadPreview(draft));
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
 if(p.no_change){
  status('No configuration changes detected. Your dashboard is already up to date; nothing to apply.');
  focusStatus();return;
 }
 if(!loaded||p.path!==loaded.path)throw Error('Preview does not match the selected dashboard. Reload and try again.');
 preview=p;$('preview-panel').hidden=false;
 const restore=p.operation==='rollback', c=p.changes;
 const heading=(restore?'Restore backup to ':'Update ')+p.title+'  ·  /'+p.path;
 const lines=[heading,'YAML check passed','Views: '+p.current_views.length+' → '+p.proposed_views.length];
 function names(items){return items.map(v=>v.title+' ('+v.path+')').join(', ');}
 if(c){
  lines.push(c.changed_count+' changed · '+c.added_count+' added · '+c.removed_count+' removed · '+c.unchanged_count+' unchanged');
  if(c.changed_count)lines.push('Changed views: '+names(c.changed)+(c.changed_count>c.changed.length?' …':''));
  if(c.added_count)lines.push('Added views: '+names(c.added)+(c.added_count>c.added.length?' …':''));
  if(c.removed_count)lines.push('Removed views: '+names(c.removed)+(c.removed_count>c.removed.length?' …':''));
  if(c.root_count)lines.push('Dashboard-wide settings changed: '+c.root_keys.join(', ')+(c.root_count>c.root_keys.length?' …':''));
  if(c.reordered)lines.push('View order changed.');
 }
 $('preview-summary').textContent=lines.join('\n');
 $('removed-note').hidden=!(c&&c.removed_count);
 $('removed-note').textContent=c&&c.removed_count?'Warning: '+c.removed_count+' existing view(s) will be removed from '+p.title+'. Check that this is intentional.':'';
 $('diff-note').hidden=!p.truncated;
 const frag=document.createDocumentFragment();
 for(const line of p.diff.split('\n')){
  const span=document.createElement('span');span.className=line.startsWith('+')?'diff-plus':line.startsWith('-')?'diff-minus':line.startsWith('@@')?'diff-hunk':'';
  span.textContent=line;frag.append(span,document.createTextNode('\n'));
 }
 $('diff').replaceChildren(frag);
 $('ack-label').textContent='I have reviewed the changes and want to '+(restore?'restore this backup to ':'replace the configuration of ')+p.title+'.';
 $('apply').textContent=restore?'Back up & restore to '+p.title:'Back up & apply to '+p.title;
 updateButtons();
 status('YAML check passed. Review the changes below. Nothing has been applied.');
 $('preview-panel').scrollIntoView({block:'start',behavior:'smooth'});
}
async function backups(){
 if(!loaded){const d=selected();if(!d)return;await readLive(d);}
 const r=await api('backups',target());$('backup-list').replaceChildren();
 if(!r.backups.length){$('backup-list').textContent='No backups yet.';status('No backups yet for '+loaded.title+'. Studio creates one before every confirmed update.');return;}
 for(const b of r.backups){
  const box=document.createElement('div');box.className='dm-backup';
  const title=document.createElement('strong');let when=new Date(b.created_at);title.textContent=(Number.isNaN(when.valueOf())?b.created_at:when.toLocaleString())+' · '+b.views+' views';
  const p=document.createElement('p');p.className='muted';p.textContent='Before '+b.reason+' · '+b.id;
  const actions=document.createElement('div');actions.className='actions';
  const button=(label,callback,extra='')=>{const el=document.createElement('button');el.className='secondary '+extra;el.type='button';el.textContent=label;el.onclick=()=>run(callback);actions.append(el)};
  button('Download',async()=>{const x=await api('backup-download',{...target(),backup_id:b.id});download(x.yaml,x.filename);status('Backup exported. Use the download link if needed.');focusStatus()});
  button('Preview restore',async()=>{if(uncertain)throw Error('Reload current YAML before restoring a backup.');if(!confirmDiscard())return;clearPreview();const x=await api('restore-preview',{...target(),backup_id:b.id});source='Current live YAML';setYaml(original);showPreview(x);});
  button('Delete',async()=>{if(!window.confirm('Permanently delete this backup? Download it first if you may need it.'))return;await api('backup-delete',{...target(),backup_id:b.id,confirmed:true,confirm:b.id});await backups();status('Backup deleted.')},'dm-danger');
  box.append(title,p,actions);$('backup-list').append(box);
 }
 status(r.backups.length+' backup(s) available for '+loaded.title+'.');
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
$('select').onchange=()=>{
 if(loaded&&$('select').value!==loaded.path){if(!confirmDiscard()){$('select').value=loaded.path;return}dropLoaded();}
 $('backup-list').replaceChildren();status(selected()?'Ready. Choose the updated YAML file for '+selected().title+'.':'Choose a dashboard to continue.');updateButtons();
};
$('yaml').addEventListener('input',markDirty);$('yaml').addEventListener('scroll',paint);$('colour').onchange=paint;window.addEventListener('resize',paint);
$('advanced').addEventListener('toggle',()=>{if($('advanced').open)paint()});
$('file').onchange=()=>run(async()=>{
 const file=$('file').files?.[0];$('file').value='';if(!file)return;
 const d=selected();if(!d)throw Error('Choose a dashboard first.');if(!confirmDiscard())return;
 clearPreview();
 if(!/\.ya?ml$/i.test(file.name))throw Error('Choose a complete .yaml or .yml file, not a ZIP or another file type.');
 if(!file.size||file.size>limit)throw Error('Choose a non-empty YAML file up to 6 MiB.');
 let raw;try{raw=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer())}catch{throw Error('The file is not valid UTF-8 YAML.')}
 // Every new file is compared with a freshly loaded live baseline.
 await readLive(d);
 source=file.name;setYaml(raw);$('advanced').open=false;$('backup-panel').open=false;
 status('Selected '+file.name+'. Checking it against '+d.title+'…');
 await checkDraft();
});
$('download').onclick=()=>{if(loaded){download(original,loaded.path+'-live.yaml');status('Current YAML prepared. Use the download link if your iPhone did not save it.');focusStatus()}};
$('draft').onclick=()=>{if(loaded){download($('yaml').value,loaded.path+'-edited.yaml');status('Draft YAML prepared. Use the download link if your iPhone did not save it.');focusStatus()}};
$('share').onclick=()=>run(async()=>{if(!window.confirm('Save an unredacted copy of the current live dashboard to your shared folder?'))return;const r=await api('share',target());status('Saved privately on your local share:\n'+r.path+'\nOpen it in Nextpad++ or Files.');focusStatus()});
$('preview').onclick=()=>run(checkDraft);$('check-editor').onclick=()=>run(checkDraft);
$('ack').onchange=updateButtons;
$('cancel').onclick=()=>{clearPreview();status('Preview cancelled. Your draft is retained; no dashboard changes.');focusStatus()};
$('apply').onclick=()=>run(async()=>{
 if(!preview||!loaded||preview.path!==loaded.path||!$('ack').checked||uncertain)return;
 const p=preview,d=selected();
 if(!d||d.path!==p.path||d.id!==loaded.id)throw Error('Dashboard selection changed. Review again.');
 $('apply').textContent='Creating backup & applying…';status('Saving a backup and applying the confirmed change…');
 let result;
 try{
  result=await api('apply',{preview_id:p.preview_id,confirm:p.path,confirmed:true});
 }catch(e){
  uncertain=true;clearPreview();status(e.message+'\nReload current YAML in Advanced before trying again. Your draft is retained.',true);focusStatus();return;
 }
 // A verified save succeeded. A subsequent UI refresh failure must not imply the save failed.
 dirty=false;clearPreview();
 try{
  await readLive(d);
  status('Success: '+p.title+' was '+(p.operation==='rollback'?'restored':'updated')+' and verified. Backup created: '+result.backup_id+'\nRefresh your dashboard in Home Assistant to check the cards.');
 }catch(e){
  dropLoaded();$('select').value=p.path;
  status('Success: '+p.title+' was saved and verified. Backup created: '+result.backup_id+'\nCould not reload the editor. Open the dashboard in Home Assistant to check it.');
 }
 focusStatus();
});
$('backups').onclick=()=>run(backups);
$('backup-panel').addEventListener('toggle',()=>{if($('backup-panel').open&&selected()&&!busy)run(backups);});
updateButtons();refresh();
})();
