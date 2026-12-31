'use strict';
const $=id=>document.getElementById(id);
const all=sel=>[...document.querySelectorAll(sel)];
const localZone=Intl.DateTimeFormat().resolvedOptions().timeZone;
const token=document.querySelector('meta[name=token]').content;
const names={reminder:'Reminder',search:'Memory search',feed:'Feed watch',ollama:'Local AI'};
const statuses={queued:'Queued',cancelled:'Cancelled',active:'Active',paused:'Paused',finished:'Finished',ok:'Done',quiet:'No changes',error:'Error',running:'Running',interrupted:'Interrupted'};
const days=['Mon','Tue','Wed','Thu','Fri','Sat','Sun'];
let state,tab='schedule',editing=null,preview=null,models=[],turns=[],timer,lastRuns,requestId=0;
let jobPage=0,chatPage=0,scope='all',collection,renameId,chatRequest=0,savedTurns=[];
let seen=Number(sessionStorage.getItem('seen')||0);
function el(tag,cls='',text=''){
  const n=document.createElement(tag);n.className=cls;n.textContent=text;return n;
}
function box(cls,...nodes){const n=el('div',cls);n.append(...nodes);return n;}
function toast(text,bad=false){
  clearTimeout(timer);const t=$('toast');
  (document.querySelector('dialog[open]')||document.body).append(t);
  t.textContent=text;t.className=bad?'bad':'';t.hidden=false;
  timer=setTimeout(()=>t.hidden=true,bad?7500:4000);
}
function handle(action){return async e=>{
  e?.preventDefault();try{await action(e);}catch(err){toast(err.message,true);}
};}
function click(id,action){$(id).onclick=handle(action);}
function button(text,fn,cls=''){
  const b=el('button',cls,text);b.type='button';b.onclick=handle(fn);return b;
}
function busy(id,fn){return async()=>{
  $(id).disabled=true;
  try{await fn();}finally{$(id).disabled=false;}
};}
async function api(path,data={},file=null){
  const headers={'X-Local-Token':token,'Content-Type':file?'application/octet-stream':'application/json'};
  if(file){headers['X-File']=encodeURIComponent(file.name);headers['X-Replies']=$('replies').checked?'yes':'no';}
  const res=await fetch('/api/'+path,{method:'POST',headers,body:file||JSON.stringify(data)});
  if(!res.ok)throw new Error((await res.json()).error||'Request failed.');
  return path==='export'?res.blob():res.json();
}
function download(data,name){
  const a=el('a');a.href=URL.createObjectURL(data);a.download=name;document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(a.href),5000);
}
function stamp(sec){return sec?new Date(sec*1000).toLocaleString([],{month:'short',day:'numeric',hour:'numeric',minute:'2-digit',second:'2-digit'}):'—';}
function cadence(s){
  if(s.mode==='event')return {chat:'On new chat',note:'On new note',document:'On any new document',signal:'On signal · '+s.topic}[s.event];
  if(s.mode==='interval'&&s.seconds)return 'Every '+s.seconds+' sec';
  if(s.mode==='interval')return 'Every '+(s.minutes%60===0?s.minutes/60+' hr':s.minutes+' min');
  return (s.mode==='daily'?'Daily':s.mode==='monthly'?(s.day===31?'Last day of month':'Monthly · day '+s.day):s.mode==='weekly'?s.days.map(d=>days[d]).join(', '):s.date)+' · '+s.time+' '+s.tz;
}
function empty(title,text){return box('empty',el('b','',title),el('p','',text));}
function pill(s){return el('span','pill '+s,statuses[s]);}
function show(title,meta,text,save=false){
  $('detailTitle').textContent=title;$('detailMeta').textContent=meta;$('detailText').textContent=text;
  $('saveResult').hidden=!save;$('detail').showModal();
}
for(const b of all('[data-close]'))b.onclick=()=>b.closest('dialog').close();
for(const d of all('dialog'))d.onclose=()=>{if(d.contains($('toast'))){$('toast').hidden=true;document.body.append($('toast'));}};
function go(next){
  tab=next;
  for(const s of all('main>section'))s.hidden=s.id!==tab;
  for(const b of all('[data-tab]'))b.classList.toggle('current',b.dataset.tab===tab);
  if(tab==='memory'||tab==='models')loadDocs(tab==='models').catch(e=>toast(e.message,true));
  if(tab==='models'||tab==='chat')loadModels();
  if(tab==='inbox'&&state)renderRuns();
  if(tab==='folders')refreshChats();
  window.scrollTo(0,0);
}
for(const b of all('[data-tab],[data-go]'))b.onclick=()=>go(b.dataset.tab||b.dataset.go);
function renderJobs(){
  const jobs=state.jobs,next=jobs.find(j=>j.due);
  const active=jobs.filter(j=>j.state==='active'),events=active.filter(j=>j.spec.mode==='event').length;
  $('active').textContent=active.length;
  $('paused').textContent=jobs.filter(j=>j.state==='paused').length;
  $('running').textContent=jobs.filter(j=>j.running_id).length;
  $('runActive').hidden=!jobs.some(j=>j.state==='active');
  $('nextTitle').textContent=next?next.spec.title:'No active timers';
  $('nextTime').textContent=next?(next.due<=state.now?'Due now':stamp(next.due)+' · '+localZone):events?'Listening for local events.':'Create or resume a task to begin.';
  const waiting=jobs.filter(j=>j.due&&j.due<=state.now&&!j.running_id).length,queued=jobs.filter(j=>j.queued_id).length+jobs.filter(j=>j.event_id).length;
  $('waiting').textContent=[waiting?waiting+' due now':'',queued?queued+' queued':''].filter(Boolean).join(' · ');
  $('queueInfo').textContent=(active.length-events)+' active timer'+(active.length-events===1?'':'s')+
    ' · '+events+' event rule'+(events===1?'':'s')+' · '+state.workers+' worker'+(state.workers===1?'':'s')+
    '. Extra jobs wait. Local AI runs one at a time. Times in '+localZone+'.';
  const query=$('find').value.trim().toLowerCase(),filter=$('filter').value.toLowerCase();
  const list=$('jobs');list.replaceChildren();
  const matching=jobs.filter(j=>(!filter||filter===j.state||(filter==='error'&&j.last==='error')||(filter==='queued'&&(j.queued_id||j.event_id))||(filter==='running'&&j.running_id))&&j.spec.title.toLowerCase().includes(query));
  jobPage=Math.min(jobPage,Math.max(0,Math.ceil(matching.length/50)-1));
  $('taskPages').hidden=matching.length<=50;
  $('jobPage').textContent=(jobPage+1)+' / '+Math.ceil(matching.length/50);
  $('prevJobs').disabled=jobPage===0;$('nextJobs').disabled=(jobPage+1)*50>=matching.length;
  for(const j of matching.slice(jobPage*50,jobPage*50+50)){
    const s=j.spec;
    const main=box('grow',el('strong','',s.title),el('div','sub',names[s.kind]+' · '+cadence(s)));
    main.append(el('div','sub',j.due?'Next · '+stamp(j.due):s.mode==='event'&&j.state==='active'?'Listening for events':'No upcoming run'));
    if(j.queued_id)main.append(el('div','match','Request #'+j.queued_id+(j.running_id?' waiting for this run to finish':' waiting for a worker')));
    if(j.event_id)main.append(el('div','match','Event run #'+j.event_id+' waiting'));
    const ops=box('tools');
    function add(label,fn,cls=''){
      const b=button(label,fn,cls);b.setAttribute('aria-label',label+' · '+s.title);ops.append(b);
    }
    if(j.queued_id)add('Cancel queued',async()=>{
      await api('cancel-run',{id:j.queued_id});await refresh(true);toast('Waiting request cancelled. Timer unchanged.');
    });
    else add('Run now',()=>act(j,'run'),'trigger');
    if(j.event_id)add('Cancel event run',async()=>{
      await api('cancel-run',{id:j.event_id});await refresh(true);toast('Waiting event run cancelled.');
    });
    if(s.event==='signal'&&j.state==='active')add('Send signal',async()=>{
      if(!confirm('Send "'+s.topic+'" to all active tasks listening for this signal?'))return;
      const tickets=await api('signal',{topic:s.topic});
      toast(tickets.length+' matched · '+tickets.filter(t=>t.created).length+' newly queued.');
      await refresh(true);
    });
    if(j.state!=='finished')add(j.state==='active'?'Pause':'Resume',()=>act(j,j.state==='active'?'pause':'resume'));
    add('Edit',()=>edit(j));
    add('Duplicate',()=>edit(null,{...s,title:(s.title+' · copy').slice(0,120)}));
    if(j.last_id)add('History',()=>historyFor(j.id));
    add('Delete',()=>act(j,'delete'),'danger');
    const status=j.running_id?'running':(j.queued_id||j.event_id)?'queued':['error','interrupted'].includes(j.last)?j.last:j.state;
    list.append(box('item task',main,pill(status),ops));
  }
  if(!list.children.length)list.append(jobs.length?empty('No matching tasks','Try another name or status.'):empty('Your queue is empty','Choose a template, create a task or import a workspace.'));
  $('recipes').hidden=jobs.length>3;
}
async function act(j,action){
  if(action==='delete'&&!confirm('Delete this task, its results and feed history?'))return;
  const result=await api('action',{id:j.id,action});
  if(action==='run')toast('Run #'+result.id+(result.created?' accepted. Timer unchanged.':' already queued.'));
  if(action==='pause'&&(j.queued_id||j.event_id))toast('Paused and cancelled waiting runs.');
  await refresh(true);
}
function batchSummary(){
  const selected=all('#runChoices input:checked'),feeds=selected.filter(x=>x.dataset.feed==='yes').length;
  $('batchSummary').textContent=selected.length+' selected · '+feeds+' will check a public feed.';
  $('runSelected').disabled=!selected.length;
}
click('runActive',()=>{
  const host=$('runChoices');host.replaceChildren();
  for(const j of state.jobs.filter(x=>x.state==='active')){
    const choice=checkbox(j.spec.title,j.id),input=choice.querySelector('input');
    input.dataset.feed=j.spec.url?'yes':'no';input.onchange=batchSummary;
    input.checked=!j.queued_id;input.disabled=!!j.queued_id;
    const info=[names[j.spec.kind],j.spec.url?j.spec.url.split('/')[2]:'',j.queued_id?'Already queued':j.running_id?'Running':''].filter(Boolean);
    host.append(box('row wrap',choice,el('span','sub',info.join(' · '))));
  }
  batchSummary();$('runPicker').showModal();
});
function pick(active){for(const b of all('#runChoices input:not(:disabled)'))b.checked=active;batchSummary();}
click('pickAll',()=>pick(true));click('pickNone',()=>pick(false));
click('runSelected',busy('runSelected',async()=>{
  const jobs=all('#runChoices input:checked').map(b=>Number(b.value));
  const tickets=await api('run-active',{jobs});
  $('runPicker').close();
  const created=tickets.filter(t=>t.created).length;
  toast(created+' extra runs accepted · '+(tickets.length-created)+' already waiting. See Inbox.');
  await refresh(true);
}));
async function historyFor(id){
  const runs=await api('history',{id}),host=$('jobHistory');host.replaceChildren();
  for(const r of runs){
    const b=button('',()=>readRun(r.id),'item');
    b.append(box('grow',el('strong','',r.title),el('div','sub',stamp(r.started||r.scheduled)+' · '+r.cause),el('div','sub summary',r.preview)),pill(r.status));host.append(b);
  }
  if(!runs.length)host.append(empty('No history','Results have been cleared.'));
  $('history').showModal();
}
async function readRun(id){
  const r=await api('result',{id});
  show(r.title,statuses[r.status]+' · '+r.cause+' · '+stamp(r.started||r.scheduled),r.result||(r.status==='queued'?'Waiting to start. Cancel from Schedules.':'In progress. Reopen when complete.'),r.status==='ok');
}
click('saveResult',async()=>{
  await api('note',{title:$('detailTitle').textContent,body:$('detailText').textContent});
  $('detail').close();toast('Result saved to memory.');await refresh(true);
});
function renderRuns(){
  const list=$('runs');list.replaceChildren();
  for(const r of state.runs){
    if($('runFilter').value&&r.status!==$('runFilter').value)continue;
    const b=button('',()=>readRun(r.id),'item');b.setAttribute('aria-label',r.title);
    b.append(box('grow',el('strong','',r.title),el('div','sub summary',r.preview||(r.status==='queued'?'Waiting to start…':'Working…')),el('div','sub',stamp(r.started||r.scheduled)+' · '+r.cause)),pill(r.status));list.append(b);
  }
  if(!list.children.length)list.append(empty('No runs here yet','Results appear after a scheduled or manual run.'));
  if(tab==='inbox'){seen=state.runs[0]?.id||0;sessionStorage.setItem('seen',seen);$('count').textContent='';}
}
$('filter').onchange=$('find').oninput=()=>{jobPage=0;renderJobs();};
click('prevJobs',()=>{jobPage--;renderJobs();$('find').scrollIntoView();});
click('nextJobs',()=>{jobPage++;renderJobs();$('find').scrollIntoView();});
$('runFilter').onchange=()=>renderRuns();
click('clearRuns',async()=>{if(confirm('Delete all finished results and errors?')){await api('clear');await refresh(true);}});
function notices(){
  const enabled='Notification' in window&&Notification.permission==='granted'&&localStorage.getItem('alerts')==='on';
  $('notify').textContent=enabled?'Disable notifications':'Enable notifications';
  const unread=state.runs.filter(r=>r.id>seen&&!['quiet','running','queued','cancelled'].includes(r.status)).length;
  $('count').textContent=unread&&tab!=='inbox'?unread:'';
  if(enabled&&lastRuns)for(const r of state.runs){
    if((!lastRuns.has(r.id)||['running','queued'].includes(lastRuns.get(r.id)))&&['ok','error'].includes(r.status)){
      try{new Notification('AfterQuota · '+statuses[r.status],{body:r.title,tag:'afterquota-'+r.id});}catch{}
    }
  }
  lastRuns=new Map(state.runs.map(r=>[r.id,r.status]));
}
click('notify',async()=>{
  if(!('Notification' in window))throw new Error('Notifications unavailable in this browser.');
  if(localStorage.getItem('alerts')==='on'&&Notification.permission==='granted')localStorage.removeItem('alerts');
  else if(await Notification.requestPermission()==='granted')localStorage.setItem('alerts','on');
  else throw new Error('Notifications require browser permission.');
  notices();
});
async function refresh(force=false){
  const seq=++requestId;
  try{
    const data=await api('state');
    if(seq!==requestId)return;
    const changed=!state||JSON.stringify(data.jobs)!==JSON.stringify(state.jobs)||JSON.stringify(data.runs)!==JSON.stringify(state.runs);
    if(!state||($('profile').value===state.profile&&document.activeElement!==$('profile')))$('profile').value=data.profile;
    state=data;$('saved').textContent=data.profile||'No custom instructions saved.';
    $('demo').hidden=!data.demo;
    const alive=data.beat&&data.now-data.beat<10;
    $('offline').hidden=!!alive;$('worker').textContent=alive?'● Scheduler online':'Check scheduler';
    $('where').textContent=localZone;
    $('today').textContent=new Date().toLocaleDateString([],{weekday:'long',month:'short',day:'numeric'});
    $('docCount').textContent='Documents · '+state.documents;
    if(changed||force){notices();renderJobs();renderRuns();}
  }catch(e){$('offline').hidden=false;$('worker').textContent='Disconnected';}
}
function checkbox(label,value){
  const input=el('input');input.type='checkbox';input.value=value;
  const node=el('label','check grow');node.append(input,label);return node;
}
days.forEach((d,i)=>$('days').append(checkbox(d,i)));
function fields(){
  const k=$('kind').value,m=$('mode').value;
  const event=m==='event',signal=event&&$('event').value==='signal';
  $('eventGroup').hidden=!event;
  $('topicGroup').hidden=!signal;$('topic').disabled=!signal;$('topic').required=signal;
  $('eventHint').textContent=k==='feed'?'Choose a reminder, memory search or local prompt. Feed checks need a timer.':
    (signal?'This signal carries no text. ':'New saves and imports trigger once per batch. Duplicate documents are skipped. ')+
    'The task uses its saved instructions. New events share one waiting run.';
  $('project').textContent=event?'Preview trigger':'Preview next runs';
  $('aiGroup').hidden=k!=='ollama';$('model').required=k==='ollama';
  $('feedGroup').hidden=event||!['feed','ollama'].includes(k);$('url').required=k==='feed'&&!event;$('url').disabled=$('feedGroup').hidden;
  $('urlLabel').textContent=k==='feed'?'Feed URL':'Optional feed · generate only on new entries';
  $('promptLabel').textContent={reminder:'Reminder text',feed:'Keywords, separated by commas · optional',search:'Search terms',ollama:'Prompt'}[k];
  $('prompt').required=k!=='feed';$('days').hidden=m!=='weekly';
  for(const [name,on] of [['day',m==='monthly'],['date',m==='once'],['time',m!=='interval'&&!event],['minutes',m==='interval']]){
    $(name+'Group').hidden=!on;$(name).required=on;$(name).disabled=!on;
  }
  $('unitGroup').hidden=m!=='interval';
  $('minutes').max=$('unit').value==='seconds'?31536000:525600;
  $('speedHint').hidden=m!=='interval';
  $('editHint').textContent=(editing?'Saving recalculates the next run. Changes reset feed tracking. ':'')+
    (k==='feed'?'First run includes existing matches. Later runs report new items.':'Results appear in Inbox.');
}
$('event').onchange=$('kind').onchange=$('mode').onchange=$('unit').onchange=fields;
function edit(job=null,preset={}){
  editing=job?.id??null;const s=job?.spec||preset;
  $('editTitle').textContent=job?'Edit task':'New task';
  for(const [k,v] of Object.entries({title:'',prompt:'',kind:'reminder',mode:'daily',event:'note',topic:'',url:'',model:models[0]||'qwen3:4b',day:1,minutes:60,time:'09:00',date:''}))$(k).value=s[k]??v;
  $('unit').value=s.seconds?'seconds':'minutes';
  if(s.seconds)$('minutes').value=s.seconds;
  $('tz').value=s.tz||localZone;if(!$('tz').value)$('tz').value='UTC';
  $('enabled').checked=!job||job.state==='active';$('taskMemory').checked=!!s.memory;
  all('#days input').forEach((b,i)=>b.checked=(s.days||[0,1,2,3,4]).includes(i));
  fields();$('projected').textContent='';$('editor').showModal();
}
click('new',()=>edit());
const templates={
  reminder:{title:'Morning planning',prompt:'Pick a single priority for today.',time:'08:00'},
  feed:{kind:'feed',title:'Ollama release watch',url:'https://github.com/ollama/ollama/releases.atom'},
  ollama:{kind:'ollama',title:'Weekly briefing',memory:true,mode:'weekly',days:[0],prompt:'List unresolved tasks, deadlines and decisions in my project notes. Cite each source.'}
};
for(const b of all('[data-template]'))b.onclick=()=>edit(null,templates[b.dataset.template]);
function taskSpec(){
  const spec=Object.fromEntries(['title','prompt','kind','mode','time','date','tz','model','url'].map(k=>[k,$(k).value]));
  spec.days=all('#days input:checked').map(b=>Number(b.value));spec[$('unit').value]=Number($('minutes').value);spec.memory=$('taskMemory').checked;
  if(spec.mode==='event'){
    spec.event=$('event').value;
    if(spec.event==='signal')spec.topic=$('topic').value.trim();
    delete spec.url;
  }
  spec.day=Number($('day').value);return spec;
}
$('editForm').oninput=()=>{$('projected').textContent='';};
click('project',async()=>{
  const spec=taskSpec(),result=await api('schedule-preview',{spec});
  if(JSON.stringify(spec)!==JSON.stringify(taskSpec()))return;
  $('projected').textContent=result.event?cadence(result)+' · No timer':result.tz+' · '+result.times.map(x=>x.slice(0,19).replace('T',' ')).join(' · ');
});
$('editForm').onsubmit=handle(async()=>{
  await api('save',{spec:taskSpec(),id:editing,enabled:$('enabled').checked});
  jobPage=0;
  $('editor').close();$('find').value='';$('filter').value='';toast('Task saved.');await refresh(true);
});
async function loadDocs(pins=false){
  const list=await api('docs',{query:pins?'':$('docQuery').value});
  const host=$(pins?'pins':'documents');host.replaceChildren();
  for(const d of list){
    const view=async()=>{const doc=await api('read',{id:d.id});show(doc.title,doc.origin,doc.body);};
    const remove=async()=>{
      if(!confirm('Remove this document? Any copies in results or exports remain.'))return;
      await api('forget',{id:d.id});await refresh(true);await loadDocs();
    };
    const meta=d.origin+' · '+d.size.toLocaleString()+' characters';
    host.append(pins?box('row',checkbox(d.title+' · '+meta,d.id),button('Read',view)):
      box('item',box('grow',el('strong','',d.title),el('div','sub',meta)),button('Read',view),button('Delete',remove,'danger')));
  }
  if(!list.length)host.append(empty('No matching documents','Add a note or bring in an export via Transfer.'));
  if(pins&&list.length===200)host.append(el('p','hint','Newest 200 items. Add a short note to pin an older excerpt.'));
}
$('docQuery').oninput=()=>loadDocs().catch(e=>toast(e.message,true));
click('note',()=>{$('noteForm').reset();$('noteDialog').showModal();});
$('noteForm').onsubmit=handle(async()=>{
  const r=await api('note',{title:$('noteTitle').value,body:$('noteBody').value});
  $('noteDialog').close();toast(r.documents?'Note added.':'This note already exists.');
  $('docQuery').value='';await refresh(true);await loadDocs();
});
click('saveProfile',async()=>{await api('profile',{profile:$('profile').value});await refresh(true);toast('Instructions saved.');});
function say(role,text,sources=[]){
  const bubble=box('msg '+role,el('div','cap',role==='user'?'You':role==='answer'?'Local model':'Memory'),el('pre','',text));
  if(sources.length){
    const d=el('details');d.append(el('summary','','Reference passages · '+sources.length),el('pre','',sources.join('\n\n')));bubble.append(d);
  }
  $('thread').append(bubble);$('thread').scrollTop=$('thread').scrollHeight;
}
function clearChat(){savedTurns=[];$('saveChat').hidden=true;turns=[];$('thread').replaceChildren();$('question').value='';}
function syncBrain(){$('useMemory').disabled=!$('brain').value;if(!$('brain').value)$('useMemory').checked=true;}
$('brain').onchange=()=>{clearChat();syncBrain();};
click('clearChat',clearChat);
$('askForm').onsubmit=handle(busy('askButton',async()=>{
  const prompt=$('question').value.trim(),model=$('brain').value,old=turns;
  if(!prompt)return;
  say('user',prompt);$('question').value='';
  try{
    const r=await api(model?'ask':'search',{prompt,model,history:turns.slice(-4),memory:$('useMemory').checked});
    if(turns!==old)return;
    savedTurns.push({prompt,answer:model?r.text:''});$('saveChat').hidden=false;
    if(!model)say('memory',r.sources.join('\n\n')||'No local matches.');
    else{turns.push({role:'user',content:prompt},{role:'assistant',content:r.text});say('answer',r.text,r.sources);}
  }catch(e){if(turns===old)$('question').value=prompt;throw e;}
}));
async function loadModels(){
  try{models=await api('models');$('modelState').textContent=models.length?'Available locally · '+models.join(', '):'No local models found.';}
  catch(e){models=[];$('modelState').textContent=e.message;}
  const selected=$('brain').value;
  $('brain').replaceChildren(new Option('Memory search · no model needed',''));$('modelList').replaceChildren();
  for(const m of models){$('brain').add(new Option(m,m));$('modelList').append(new Option(m,m));}
  if(models.includes(selected))$('brain').value=selected;
  if(models.length&&!models.includes($('base').value)&&document.activeElement!==$('base'))$('base').value=models[0];
  syncBrain();
}
function modelOptions(){return {base:$('base').value,target:$('target').value,pins:all('#pins input:checked').map(b=>Number(b.value))};}
click('refresh',loadModels);
click('recipe',async()=>{const r=await api('recipe',modelOptions());download(new Blob([r.text],{type:'text/plain'}),'Modelfile');});
click('build',busy('build',async()=>{
  if(!confirm('Create a persistent model in local Ollama using your instructions and pinned notes?'))return;
  const r=await api('build',modelOptions());await loadModels();$('brain').value=r.model;clearChat();syncBrain();toast('Created '+r.model+'. Try it in Ask.');
}));
function discard(){
  if(preview)api('cancel',{key:preview.key}).catch(()=>{});
  preview=null;$('review').hidden=true;$('review').replaceChildren();
}
$('file').onchange=$('replies').onchange=discard;
click('preview',busy('preview',async()=>{
  discard();const file=$('file').files[0];
  if(!file)throw new Error('Choose a file first.');
  if(file.size>128*1024*1024)throw new Error('For large ZIP archives use the CLI in the README.');
  preview=await api('preview',{},file);
  const panel=$('review');panel.hidden=false;
  panel.append(el('h2','','Review your selection'),el('p','',preview.documents.length+' documents · '+preview.tasks.length+' tasks · '+preview.skipped+' unsupported or empty chats. Tasks start paused.'));
  const list=el('div');list.id='entries';
  function choose(checked){for(const b of all('#entries input'))b.checked=checked;}
  panel.append(box('row',button('Select all',()=>choose(true)),button('Select none',()=>choose(false))));
  for(const key of ['documents','tasks']){
    preview[key].forEach((d,i)=>{
      const detail=key==='tasks'?names[d.kind]+' · '+cadence(d):d.origin+' · '+d.size.toLocaleString()+' characters'+(d.folder?' · Folder '+d.folder:'');
      const label=checkbox(d.title+' · '+detail,i);label.querySelector('input').dataset.group=key;
      const inspect=async()=>{
        const text=key==='tasks'?JSON.stringify(d,null,2):(await api('inspect',{key:preview.key,index:i})).body;
        show(d.title,detail,text);
      };
      list.append(box('row',label,button('Preview',inspect)));
    });
  }
  panel.append(list);
  const labels=checkbox('Restore folder labels for new chats. Confirm them later to use as examples.',1);
  if(preview.documents.some(d=>d.folder))panel.append(labels);
  const profile=checkbox('Replace saved instructions with the text below',1);
  if(preview.profile)panel.append(profile,el('pre','',preview.profile));
  const save=async()=>{
    const selection=k=>all('#entries input:checked').filter(b=>b.dataset.group===k).map(b=>Number(b.value));
    const documents=selection('documents'),tasks=selection('tasks'),apply=profile.querySelector('input').checked;
    if(!documents.length&&!tasks.length&&!apply)throw new Error('Select at least one item.');
    const result=await api('restore',{key:preview.key,documents,tasks,profile:apply,folders:labels.querySelector('input').checked});
    if(apply)$('profile').value=preview.profile;
    preview=null;discard();$('file').value='';
    toast('Added '+result.documents+' documents and '+result.tasks+' paused tasks. Duplicates skipped.');
    await refresh(true);
  };
  panel.append(box('right',button('Discard',discard),button('Import selected',save,'primary')));
  panel.scrollIntoView({block:'start'});
}));
click('export',busy('export',async()=>{
  const data=await api('export',{documents:$('exDocs').checked,folders:$('exFolders').checked,tasks:$('exJobs').checked,profile:$('exProfile').checked});
  download(data,'workspace.aqlocal.json');
}));
async function init(){
  $('new').disabled=true;
  try{
    for(const name of await api('zones'))$('tz').add(new Option(name,name));
    await refresh(true);$('new').disabled=false;setInterval(()=>refresh(),2500);
    if(location.hash==='#inbox')go('inbox');
  }catch(e){$('offline').hidden=false;toast('Cannot connect to scheduler. Reload after startup.',true);}
}

click('saveChat',()=>{
  $('chatTitle').value=savedTurns[0].prompt.replace(/\s+/g,' ').slice(0,80);
  $('saveAnswers').checked=false;$('saveChatDialog').showModal();
});
$('saveChatForm').onsubmit=handle(busy('storeChat',async()=>{
  const body=savedTurns.map(t=>'You · '+t.prompt+($('saveAnswers').checked&&t.answer?'\n\nAssistant · '+t.answer:'')).join('\n\n');
  const r=await api('save-chat',{title:$('chatTitle').value,body});
  $('saveChatDialog').close();toast(r.documents?'Saved in Chat folders and Memory.':'This snapshot is already saved.');
  await refresh(true);
}));
function folderEditor(id=null){
  renameId=id;$('folderName').value=id?collection.folders.find(f=>f.id===id).name:'';
  $('folderHeading').textContent=id?'Rename folder':'New folder';$('folderDialog').showModal();
}
click('newFolder',()=>folderEditor());
click('renameFolder',()=>folderEditor(scope));
$('folderForm').onsubmit=handle(async()=>{
  await api('folder',{id:renameId,name:$('folderName').value});
  $('folderDialog').close();toast(renameId?'Folder renamed.':'Folder created. Move an example chat into it.');
  await selectScope(renameId||'all');
});
click('removeFolder',async()=>{
  if(!confirm('Remove this folder? All chats in it will return to Unfiled.'))return;
  await api('remove-folder',{id:scope});await selectScope('all');
});
$('autoFile').onchange=handle(async()=>{
  try{await api('auto-file',{enabled:$('autoFile').checked});}
  finally{await loadChats();}
});
click('organize',busy('organize',async()=>{
  const r=await api('organize');
  $('organizeReport').textContent=r.examples?
    'Checked '+r.scanned+' chats and filed '+r.filed+'. Review matches under Auto-filed.':
    'Place a chat in a folder first. Choose a chat with specific terms in its title or messages.';
  $('organizeReport').hidden=false;
  if(r.filed)await selectScope('automatic');else await loadChats();
}));
async function selectScope(next){
  scope=next;chatPage=0;$('chatQuery').value='';await loadChats();
}
function refreshChats(){loadChats().catch(e=>toast(e.message,true));}
$('chatQuery').oninput=()=>{chatPage=0;refreshChats();};
click('prevChats',async()=>{chatPage--;await loadChats();$('scopeTitle').scrollIntoView();});
click('nextChats',async()=>{chatPage++;await loadChats();$('scopeTitle').scrollIntoView();});
async function loadChats(){
  const current=++chatRequest;
  const data=await api('chats',{scope,page:chatPage,query:$('chatQuery').value});
  if(current!==chatRequest)return;
  collection=data;chatPage=data.page;
  if(typeof scope==='number'&&!data.folders.some(f=>f.id===scope))return selectScope('all');
  $('autoFile').checked=data.enabled;
  const examples=data.folders.reduce((n,f)=>n+f.examples,0);
  $('exampleCount').textContent=examples+' confirmed example'+(examples===1?'':'s');
  const nav=$('folderList');nav.replaceChildren();
  function group(id,label,count){
    const b=button('',()=>selectScope(id),scope===id?'selected':'');
    b.setAttribute('aria-pressed',String(scope===id));
    b.append(el('span','grow',label),el('span','sub',count));nav.append(b);
    if(scope===id)$('scopeTitle').textContent=label;
  }
  group('all','All chats',data.total);group('unfiled','Unfiled',data.unfiled);group('automatic','Auto-filed',data.automatic);
  nav.append(el('div','cap','My folders'));
  for(const f of data.folders)group(f.id,f.name,f.total);
  if(!data.folders.length)nav.append(button('＋ Create folder',()=>folderEditor()));
  $('folderActions').hidden=typeof scope!=='number';
  $('chatPages').hidden=data.count<=50;
  $('chatPage').textContent=(data.page+1)+' / '+Math.ceil(data.count/50);
  $('prevChats').disabled=!data.page;$('nextChats').disabled=(data.page+1)*50>=data.count;
  const host=$('chatRows');host.replaceChildren();
  if(!data.total){
    host.append(empty('Bring in your first chat','Select conversations in Transfer or use Save chat in Ask.'),button('Open Transfer',()=>go('transfer')));
  }else if(!data.chats.length){
    host.append(empty('No chats here',typeof scope==='number'?'Choose All chats and move an example into this folder.':'Try a different collection or clear the title search.'));
  }
  for(const c of data.chats){
    const file=async folder=>{await api('move-chat',{id:c.id,folder});await loadChats();};
    const main=box('grow',el('strong','',c.title));
    const meta={manual:'Confirmed example',auto:'Auto-filed',held:'Kept unfiled',restored:'Restored'};
    main.append(el('div','sub',c.origin+' · '+(meta[c.method]||'Unfiled')));
    if(c.method==='auto'&&c.example)main.append(el('div','match','Similar to “'+c.example+'” · '+Math.round(c.similarity*100)+'% word similarity'));
    const read=async()=>{const doc=await api('read',{id:c.id});show(doc.title,doc.origin,doc.body);};
    const item=box('item chatRow',box('row',main,button('Read',read)));
    const controls=box('row wrap');
    if(data.folders.length){
      const dest=el('select');dest.setAttribute('aria-label','Move '+c.title);
      dest.add(new Option(c.folder?'Keep unfiled':'Move to folder…',''));
      for(const f of data.folders)dest.add(new Option(f.name,f.id));
      dest.value=c.folder||'';
      dest.onchange=handle(async()=>{try{await file(Number(dest.value)||null);}catch(e){await loadChats();throw e;}});
      controls.append(dest);
    }
    if(['auto','restored'].includes(c.method))controls.append(button('Confirm',()=>file(c.folder)),button('Undo',()=>file(null)));
    if(c.method==='held')controls.append(button('Allow matching',async()=>{await api('reconsider',{id:c.id});await loadChats();}));
    if(controls.children.length)item.append(controls);
    host.append(item);
  }
}
$('exDocs').onchange=()=>{$('exFolders').disabled=!$('exDocs').checked;};
init();
