import {fittedImageLuminance,fillPercent} from './frame-import.js';
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const escape = value => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const clone = value => structuredClone(value);
let token, project, inventory = [], selected = 'select', powerScreen = 'boot';
let revision = 0, buildRevision = -1, currentJob = null, busy = false, dialogKind = '', toastTimer;
let activeTab='buttons';
let dualPowerTest=false;
let powerControls=false;
const sequence=(first,last)=>Array.from({length:last-first+1},(_,i)=>first+i);
const maxAnimationFrames=65535-240;
// Negative IDs identify project frames. Reserve a separate range below all
// possible shutdown frames so the editor and preview cache never share IDs.
const saverFrameId=index=>-65536-index;
const isSaverFrame=id=>id<=saverFrameId(0);
let screensaverDefault=[];
const saverFrames=()=>project?.screensaverFrames??screensaverDefault;
function customSaverArtwork(){
 const frames=project.screensaverFrames;
 return frames!==undefined && (frames.length!==screensaverDefault.length ||
   frames.some((bits,i)=>bits!==screensaverDefault[i]));
}
const animations={
 boot:{name:'BOOT',value:'204',get ids(){return [...(project?.intro?.replace?[]:sequence(204,239)),...Array.from({length:project?.intro?.frames?.length||0},(_,i)=>245+i)];},ms:25,hold:900},
 shutdown:{name:'SHUTDOWN',value:'1',get ids(){return project?.shutdownFrames?.map((_,i)=>-1-i)??[1];},ms:25,hold:0},
 screensaver:{name:'SCREENSAVER',value:'screensaver',get ids(){return saverFrames().map((_,i)=>saverFrameId(i));},ms:50,hold:0},
 heart:{name:'HEART',ids:sequence(167,203),ms:80,hold:400},
 loading:{name:'LOADING',ids:sequence(96,99),ms:240,hold:0}
};
const powerScreens=Object.keys(animations).filter(key=>animations[key].value);
const previewRates=new Map();
let animationStart=performance.now();
let pixelEditor = null;
let brushSize=1;
let saveTimer, desktop=false;
const desktopHost=window.snowydayDesktop;
const assets = new Map();
const storageKey = 'snowyday.project.v1';
let copiedFrames = [];
const iconPaths = {
 usb:'M12 20V4 M9 7L12 4L15 7 M12 16L6 12V9 M12 13L18 9V7 M5 8H7V10H5Z M17 6H19V8H17Z M10 19H14V22H10Z',
 select:'M6 3H18V6H21V18H18V21H6V18H3V6H6Z M10 8V16L16 12Z',
 knob:'M7 3H17V6H21V18H17V21H7V18H3V6H7Z M8 8H16V16H8Z M12 3V8',
 memory:'M5 4H19V8H21V20H3V4Z M7 4V10H17V4 M7 20V14H17V20',
 energy:'M2 6H19V18H2ZM22 10V14M5 9V15M9 9V15M13 9V15',
 refresh:'M20 3V9H14 M20 9L15 4H8L4 8V12 M4 21V15H10 M4 15L9 20H16L20 16V12',
 gapless:'M2 10V14 M6 6V18 M10 3V21 M14 7V17 M18 5V19 M22 10V14',
 trim:'M6 4H3V20H6 M18 4H21V20H18 M8 9V15 M12 6V18 M16 10V14',
 library:'M3 6H10V4H16V6H21V20H3Z M7 10H17 M7 14H17',
 screen:'M2 4H22V18H2Z M8 22H16 M12 18V22 M6 8H10V12H6Z M14 8H18 M14 12H18',
 screensaver:'M2 5H22V19H2Z M7 12h1v1h-1Z M14 9h1v1h-1Z M17 14h1v1h-1Z',
 softlock:'M5 10H19V21H5Z M8 10V5H10V3H14V5H16V10 M12 14V17',
 wideMenus:'M2 4H22V20H2Z M5 12H19 M8 9L5 12L8 15 M16 9L19 12L16 15',
 labels:'M2 4H22 M2 10H22 M2 17H10 M22 17H13 M17 13L13 17L17 21',
};
const icon = name => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${iconPaths[name] || iconPaths.select}"/></svg>`;
const menuFunctions = {
 gaplessPlayback: {menu:3, row:6},
 uacInSettings: {menu:4, row:2},
 screensaver: {menu:4}
};
const sections = {energy:{title:'Power saving',icon:'energy'},gapless:{title:'Gapless playback',icon:'gapless'},uac:{title:'UAC charging',icon:'usb'},menus:{title:'Menu & icons',icon:'library'},
 rocker:{title:'Volume buttons',icon:'select'},
 power:{title:'Power button',icon:'select'},
 select:{title:'Select button', short:'Controls', control:'Select button', icon:'select', tag:'01'},
 knob:{title:'Rotary knob', short:'Rotary knob', control:'Rotary knob', icon:'knob', tag:'02'},
 memory:{title:'Tab memory', short:'Navigation', control:'Select button', icon:'memory', tag:'03'},
 intro:{title:'Skip intro',icon:'select'},
 refresh:{title:'Auto refresh',icon:'refresh'},
 trim:{title:'Trim silence',icon:'trim'},
 screensaver:{title:'Screensaver',icon:'screensaver'},
 softlock:{title:'Screen softlock',icon:'softlock'},
 wideMenus:{title:'Wide menus',icon:'wideMenus'},
 library:{title:'Media library', short:'Media library', control:'Volume rocker', icon:'library', tag:'04'},
 screen:{title:'Screen & artwork', short:'Screen & icons', control:'128 × 32 display', icon:'screen', tag:'05'},
 labels:{title:'Interface labels', short:'Interface labels', control:'128 × 32 display', icon:'labels', tag:'06'},
};
const features = {
 controls:{name:'Playback controls', detail:'Single press to play/pause. Double press to change loop mode. Hold to go back.', section:'select'},
 memory:{name:sections.memory.title, detail:'Return to the tab you last used.',section:'memory'},
 skipIntro:{name:'Skip intro',detail:'Skip the boot animation with a player button.',section:'intro'},
 volumeDirection:{name:'Knob direction',detail:'Reverse knob direction',section:'knob'},
 autoRefresh:{name:'Auto refresh',detail:'Rescan after updates and USB transfers.',section:'refresh'},
 trimSilence:{name:'Trim silence',detail:'Preload the next track and trim silence.',section:'trim'},
 screensaver:{name:'Screensaver',detail:'Start on timeout or manual screen off.',section:'screensaver'},
 screenSoftlock:{name:'Screen softlock',detail:'Choose what works with the screen off.',section:'softlock'},
 wideMenus:{name:sections.wideMenus.title,detail:'Hide side icons in scrolling menus.',section:'wideMenus'},
 shortLabel:{name:'Shorter screen label',detail:'Use “Always On” in the English screen timeout menu.',section:'labels'},
};
function toast(message) { clearTimeout(toastTimer); const notice=$('#toast');notice.textContent=message;notice.showPopover?.();notice.classList.add('visible');toastTimer=setTimeout(()=>{notice.classList.remove('visible');notice.hidePopover?.();},4200); }
desktopHost?.onMessage(message=>{
 if(message.type==='download-complete'){
  const name=message.paired?'NANOV300.IMG + SNOWBOOT.BIN':message.name?.split(/[\\/]/).pop();
  toast(name?`SAVED TO DOWNLOADS · ${name}`:'SAVED TO DOWNLOADS');
 }
 if(message.type==='download-failed')toast(message.reason==='locked'?'FILE IN USE · CLOSE IT AND TRY AGAIN':'DOWNLOAD FAILED · TRY AGAIN');
 if(message.type==='close-blocked')toast('A firmware build or USB transfer is still running.');
 if(message.type==='window-state'){
  document.body.classList.toggle('maximized',message.maximized);
  const button=$('[data-window=maximize]');
  const label=message.maximized?'Restore':'Maximize';
  button.title=label.toUpperCase();
  button.setAttribute('aria-label',label);
 }
});
async function api(path, data) {
 const response = await fetch(path, data===undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json','X-Snowyday-Token':token},body:JSON.stringify(data)});
 const value = await response.json(); if(!response.ok) throw new Error(value.error || `Request failed (${response.status})`); return value;
}
function action(element, handler) { element?.addEventListener('click', event=>Promise.resolve(handler(event)).catch(error=>toast(error.message))); }
// Serialize writes. A large animation can still be saving when a new change
// arrives, and an older snapshot must never replace the newer one.
let saving=null,saveAgain=false;
async function flushProject(){
 if(!project||!token)return;
 clearTimeout(saveTimer);
 saveAgain=true;
 if(!saving){
  saving=(async()=>{
   try{
    while(saveAgain){
     saveAgain=false;
     let result;
     try{result=await api('/api/project',project);}
     catch(error){if(saveAgain)continue;throw error;}
     if(!result.saved)throw new Error('PROJECT SAVE FAILED');
    }
   }finally{saving=null;}
  })();
 }
 return saving;
}
function queueProjectSave(){
 if(!desktop){
  try{localStorage.setItem(storageKey,JSON.stringify(project));}
  catch{try{localStorage.removeItem(storageKey);}catch{}}
 }
 clearTimeout(saveTimer);
 saveTimer=setTimeout(()=>flushProject().catch(()=>toast('AUTOSAVE FAILED · PRESS CTRL+S TO RETRY')),200);
}
function changed() {
 revision++;queueProjectSave();
 project.accent='#dedede';
 $('#upload').disabled=true;

 renderNav(); drawPreview();
}

window.snowydayFlushProject=flushProject;

function renderGenerateLabel(){
 if(busy)return;
 const fresh=currentJob?.status==='ready'&&revision===buildRevision;
 $('#generate').innerHTML=(fresh?'Firmware':'Generate firmware')+
  '<span class="compile-caption">'+(powerControls?'POWER CONTROLS':dualPowerTest?'DUAL POWER TEST':fresh?'Latest build':'Compile + test')+'</span>';
}
function uacInspector(){
 return toggleRow('uacInSettings','UAC charging mode','MOVES SELECTION TO SETTINGS')+
  '<div class="section-label">Location</div>'+
  binding('Charging mode',project.uacInSettings?'System Settings':'USB DAC')+
  (project.uacInSettings?'':'<p class="description">Double-press Play/Pause in USB DAC mode.</p>')+
  '<div class="section-label">Power source</div>'+
  binding('Mobile','NANO battery')+binding('Computer','USB power only')+binding('Normal','USB + charging');
}
function renderNav() {
 $('#functions').setAttribute('role','tablist');
 const previous=$('.tab-indicator')?.getBoundingClientRect();
 const tabs=[['menus','Menus','library'],['buttons','Buttons','select'],['screen','Screen','screen'],['functions','Functions','memory']];
 $('#functions').innerHTML=tabs.map(([key,label,shape])=>`<button class="workspace-tab ${activeTab===key?'active':''}" role="tab" aria-selected="${activeTab===key}" data-tab="${key}">${icon(shape)}<span>${label}</span></button>`).join('');
 const indicator=document.createElement('span');indicator.className='tab-indicator';$('#functions').append(indicator);const target=$('.workspace-tab.active');indicator.style.width=target.offsetWidth+'px';indicator.style.left=target.offsetLeft+'px';if(previous){const end=indicator.getBoundingClientRect();indicator.animate([{transform:`translateX(${previous.left-end.left}px) scaleX(${previous.width/end.width})`},{transform:'translateX(0) scaleX(1)'}],{duration:210,easing:'cubic-bezier(.2,.8,.2,1)'});}
 $$('[data-tab]').forEach(button=>action(button,()=>choose(button.dataset.tab==='menus'?'menus':button.dataset.tab==='buttons'?'select':button.dataset.tab==='screen'?'screen':'memory')));
 renderGenerateLabel();
 // Keep the scroll container and focused card mounted while editing settings.
 const list=$('#function-list');
 if(!list.firstElementChild)createFunctionCards(list);
 for(const card of list.children){
  const detail=card.querySelector('[data-function-detail]');
  const toggle=card.querySelector('[data-feature-switch]');
  card.classList.toggle('active',selected===detail.dataset.functionDetail);
  if(toggle.dataset.featureSwitch==='screenSoftlock')toggle.disabled=!project.features.controls;
  const checked=String(featureEnabled(toggle.dataset.featureSwitch));
  if(toggle.getAttribute('aria-checked')!==checked){
   toggle.classList.remove('turning-on','turning-off');
   toggle.setAttribute('aria-checked',checked);
  }
 }
 renderButtonLabels();
}
function createFunctionCards(list) {
 const entries=[
  ['memory',features.memory.name,features.memory.detail,'memory'],
  ['skipIntro','Skip intro','Skip the boot animation with a player button.','intro'],
  ['volumeDirection',features.volumeDirection.name,features.volumeDirection.detail,'knob'],
  ['shortLabel','Shorter screen label','Use “Always On” in the English menu.','labels'],
  ['gaplessPlayback','Gapless playback','ADDS GAPLESS PLAYBACK TO MUSIC SETTINGS','gapless'],
  ['trimSilence',features.trimSilence.name,features.trimSilence.detail,'trim'],
  ['uacInSettings','UAC charging mode','MOVES SELECTION TO SETTINGS','uac'],
  ['powerSaving','Power saving','Idle sleep, clocks and wheel polling.','energy'],
  ['autoRefresh',features.autoRefresh.name,features.autoRefresh.detail,'refresh'],
  ['screensaver',features.screensaver.name,features.screensaver.detail,'screensaver']
 ];
 if(!dualPowerTest)entries.push(['screenSoftlock',features.screenSoftlock.name,features.screenSoftlock.detail,'softlock']);
 entries.push(['wideMenus',features.wideMenus.name,features.wideMenus.detail,features.wideMenus.section]);
 list.innerHTML=entries.map(([key,name,description,section])=>`<div class="function-item"><button class="function-name" data-function-detail="${section}">${icon(sections[section].icon)}<span><strong>${name}</strong><small>${description}</small></span></button><button class="toggle" role="switch" aria-label="${name}" data-feature-switch="${key}"></button></div>`).join('');
 $$('[data-function-detail]').forEach(button=>action(button,()=>choose(button.dataset.functionDetail,'functions')));
 $$('[data-feature-switch]').forEach(button=>action(button,()=>setFeature(button.dataset.featureSwitch,!featureEnabled(button.dataset.featureSwitch))));
}
function choose(key,context) {
 selected=key;animationStart=performance.now();
 activeTab=context||(['select','knob','rocker','power'].includes(key)?'buttons':key==='screen'?'screen':key==='menus'?'menus':'functions');
 $('#device-workspace').hidden=!['buttons','screen'].includes(activeTab);$('#menu-workspace').hidden=activeTab!=='menus';$('#function-workspace').hidden=activeTab!=='functions';
 $('.workspace-bottom').hidden=activeTab==='functions';
 if(activeTab==='functions')$('#inspector').scrollTop=0;
 const screen=activeTab==='screen';
 $('#device-drawing').dataset.side=screen?'screen':'buttons';
 $('#button-side').toggleAttribute('hidden',screen);$('#screen-side').toggleAttribute('hidden',!screen);
 $$('.control-label').forEach(button=>{button.hidden=screen?button.dataset.hotspot!=='screen':button.dataset.hotspot==='screen';button.classList.toggle('selected',button.dataset.hotspot===key);});
 $$('[data-leader]').forEach(leader=>leader.classList.toggle('selected',leader.dataset.leader===key));
 $('#screen-hotspot').hidden=!screen;
 $('#side-name').textContent=screen?'Screen side':'Button side';
 renderNav();renderInspector();if(activeTab==='menus')renderMenus();drawPreview();
}
function introSettings(){return project.intro??={skip:false,key:'SELECT',knob:false,frames:[]};}
const energyOptions={
 decoderClocks:['Lower decoder clocks','Reduce clock requests for supported audio formats.'],
 idleSleep:['Idle sleep','Let the processor rest between events with the display on.'],
 wheelPolling:['Wheel polling','Sample wheel every 1 ms instead of 0.4 ms.']
};
const defaultSoftlock={mode:'standard',volume:true,playPause:true,tracks:false};
// Keep the chosen mode while switching the feature off and on in the same project.
const lastSoftlockMode=new WeakMap();
const softlockMode=settings=>settings.mode==='standard'?lastSoftlockMode.get(settings)??'selected':settings.mode;
const standaloneToggles=new Set(['autoRefresh','trimSilence','wideMenus']);
function featureEnabled(key){
 if(key==='screenSoftlock')return project.features.controls&&(project.screenSoftlock??defaultSoftlock).mode!=='standard';
 if(standaloneToggles.has(key))return !!project[key];
 if(key==='powerSaving')return Object.keys(energyOptions).some(k=>project.powerSaving?.[k]);
 if(Object.hasOwn(energyOptions,key))return !!project.powerSaving?.[key];
 if(Object.hasOwn(menuFunctions,key))return !!project[key];return key==='skipIntro'?!!project.intro?.skip:project.features[key];}
function toggleRow(key,title,detail) {
 return `<div class="setting-row"><div><strong>${title}</strong><small>${detail}</small></div><button class="toggle" role="switch" aria-label="${title}" aria-checked="${featureEnabled(key)}" data-toggle="${key}"></button></div>`;
}
function animateSwitch(key,enabled){
 $$('[data-toggle="'+key+'"],[data-feature-switch="'+key+'"]').forEach(button=>button.classList.add(enabled?'turning-on':'turning-off'));
}
function setFeature(key,enabled) {
 if(key==='screenSoftlock'){
  if(!project.features.controls||dualPowerTest)return;
  const settings=project.screenSoftlock??={...defaultSoftlock};
  if(!enabled)lastSoftlockMode.set(settings,settings.mode);
  settings.mode=enabled?softlockMode(settings):'standard';
  changed();renderInspector();animateSwitch(key,enabled);
  return;
 }
 if(standaloneToggles.has(key)){
  project[key]=enabled;
  changed();
  renderInspector();
  animateSwitch(key,enabled);
  return;
 }
 if(key==='powerSaving'||Object.hasOwn(energyOptions,key)){
  const options=project.powerSaving??={};
  for(const k of Object.keys(energyOptions))if(key==='powerSaving'||k===key)options[k]=enabled;
  changed();
  renderInspector();
  animateSwitch(key,enabled);
  return;
 }
 if(Object.hasOwn(menuFunctions,key)){
  project[key]=enabled;
  config();
  changed();
  if(selected==='menus')renderMenus();
  else renderInspector();
  animateSwitch(key,enabled);
  return;
 }
 const oldChoice=$('.layout-choice[aria-checked=true]')?.getBoundingClientRect();
 if(key==='skipIntro')introSettings().skip=enabled;
 else project.features[key]=enabled;
 if(key==='controls'&&!enabled)for(const child of ['memory','hideFavorites','volumeDirection'])project.features[child]=false;
 if(key!=='controls'&&key!=='shortLabel'&&key!=='skipIntro'&&enabled)project.features.controls=true;
 changed();renderInspector();renderNav();
 const choice=$('.layout-choice[aria-checked=true]');
 if(oldChoice&&choice){const target=choice.getBoundingClientRect();const group=choice.parentElement;const highlight=document.createElement('div');highlight.className='layout-slider';group.prepend(highlight);highlight.style.top=choice.offsetTop+'px';highlight.style.height=choice.offsetHeight+'px';highlight.animate([{transform:`translateY(${oldChoice.top-target.top}px)`},{transform:'translateY(0)'}],{duration:430,easing:'cubic-bezier(.2,.85,.25,1.1)'});}
 animateSwitch(key,enabled);
}
const binding=(gesture,value)=>`<div class="binding"><span>${gesture}</span><strong>${value}</strong></div>`;
function controlLayouts() {
 return `<div class="section-label">Control layout</div><div role="radiogroup" aria-label="Control layout"><button class="layout-choice" role="radio" aria-checked="${project.features.controls}" data-layout="custom"><span class="radio-dot"></span><span><strong>CUSTOM</strong><small>${powerControls?'Assign actions by environment.':'Volume on buttons. Tracks on the knob.'}</small></span></button><button class="layout-choice" role="radio" aria-checked="${!project.features.controls}" data-layout="original"><span class="radio-dot"></span><span><strong>Original</strong><small>Use the official player controls.</small></span></button></div>`;
}
function screensaverControls(){
 const brightness=project.screensaverBrightness??3;
 return toggleRow('screensaver',features.screensaver.name.toUpperCase(),features.screensaver.detail.toUpperCase())+
  `<fieldset class="environment-controls" ${project.screensaver?'':'disabled'}><label class="binding">BRIGHTNESS<select id="screensaver-brightness">${[1,2,3,4,5].map(level=>`<option value="${level}" ${brightness===level?'selected':''}>${level}</option>`).join('')}</select></label></fieldset>`;
}
function softlockControls(){
 const settings=project.screenSoftlock??defaultSoftlock;
 const mode=softlockMode(settings);
 const choices=[['volume','VOLUME'],['playPause','PLAY / PAUSE'],['tracks','PREVIOUS / NEXT TRACK']];
 const disabled=featureEnabled('screenSoftlock')?'':'disabled';
 const actions=choices.map(([key,name])=>`<label class="menu-feature"><input type="checkbox" data-softlock-action="${key}" ${settings[key]?'checked':''}>${name}</label>`).join('');
 const heading=project.features.controls?
  toggleRow('screenSoftlock','SCREEN SOFTLOCK','USES YOUR BUTTON ASSIGNMENTS.'):
  '<p class="description">SCREEN SOFTLOCK REQUIRES THE CUSTOM CONTROL LAYOUT.</p><button class="button" id="softlock-layout">OPEN BUTTONS</button>';
 return heading+`<fieldset class="environment-controls softlock-settings" ${disabled}>
  <legend>WHEN THE SCREEN IS OFF</legend>
  <div class="environment-tabs">
   <button data-softlock-mode="selected" aria-pressed="${mode==='selected'}">SELECTED ACTIONS</button>
   <button data-softlock-mode="wake" aria-pressed="${mode==='wake'}">WAKE ON ANY INPUT</button>
  </div>
  ${mode==='selected'?`<div class="menu-features">${actions}</div>
   <p class="inspector-note" id="volume-feedback" ${settings.volume?'':'hidden'}>VOLUME CHANGES BRIEFLY SHOW THE LEVEL.</p>`:
   '<p class="inspector-note">THE FIRST BUTTON PRESS OR KNOB TURN ONLY WAKES THE SCREEN.</p>'}
 </fieldset>`+(!disabled&&project.screensaver?'<p class="inspector-note">ANY INPUT STILL DISMISSES THE SCREENSAVER.</p>':'');
}
function renderInspector() {
 const meta=sections[selected],f=project.features;let body='';if(selected==='menus')body=menuInspector();
 if(selected==='uac')body=uacInspector();
 if(selected==='screensaver')body=screensaverControls()+'<button class="button" id="screensaver-art">EDIT SCREENSAVER</button>';
 if(selected==='softlock')body=softlockControls();
 if(selected==='wideMenus')body=toggleRow('wideMenus',features.wideMenus.name,'Hide the left icon panel to show more text in scrolling menus.');
 if(selected==='trim')body=toggleRow('trimSilence',features.trimSilence.name.toUpperCase(),features.trimSilence.detail.toUpperCase());
 if(selected==='refresh')body=toggleRow('autoRefresh','AUTO REFRESH','RESCAN ON FIRST BOOT AFTER AN UPDATE AND WHEN USB STORAGE DISCONNECTS.')+
  '<div class="section-label">Music library source</div>'+
  `<fieldset class="environment-controls" ${project.autoRefresh?'':'disabled'}><label class="binding">FULL SCAN<select id="refresh-source"><option value="tf">TF CARD</option><option value="flash" ${project.refreshSource==='flash'?'selected':''}>INTERNAL FLASH</option></select></label></fieldset>`+
  (project.refreshSource==='flash'?'':'<p class="description">USES INTERNAL FLASH IF NO CARD IS INSERTED.</p>');
 if(selected==='energy')body=Object.entries(energyOptions).map(([key,[title,detail]])=>toggleRow(key,title,detail)).join('')+
  '<div class="section-label">Experimental</div><p class="description">If audio breaks up, try the original decoder clocks.</p>';
 if(selected==='gapless')body=toggleRow('gaplessPlayback','Gapless playback','ADDS GAPLESS PLAYBACK TO MUSIC SETTINGS')+
  '<section class="gapless-info">'+
   '<div class="section-label">How it works</div>'+
   '<p class="description">The player loads the next track before the current one ends.</p>'+
   binding('Play order','Normal')+
   binding('Stereo formats','MP3 · FLAC · WAV')+
   binding('CUE tracks','Same audio file')+
   '<p class="description">Both tracks must use the same format, sample rate and bit depth.</p>'+
   '<p class="inspector-note">Experimental · MP3 files without timing data may still pause.</p>'+
  '</section>';
 if(['select','rocker','knob'].includes(selected))body=controlLayouts()+environmentControls();
 if(selected==='power'){
  if(dualPowerTest&&!powerControls)body='<div class="section-label">DUAL POWER TEST</div>'+binding('Select · hold 3 s','Power on / off')+'<p class="description">SIDE STARTUP DEPENDS ON HARDWARE. KNOB POWER AND RESET STAY AVAILABLE.</p>'+
   `<div class="section-label">Power button</div>${binding('Press',project.screensaver?'Screensaver / wake':'Screen on / off')}${binding('Hold','Power on / off')}<div class="section-label">Shutdown screen</div><p class="description">Change the image shown when the player turns off.</p><button class="button" id="power-art">Change shutdown artwork</button>`;
  else body=controlLayouts()+(powerControls?powerButtonSettings():shutdownSettings())+environmentControls();
 }
 if(dualPowerTest&&!powerControls&&selected==='select')body='<p class="description">HOLD SELECT FOR 3 S TO TEST POWER. RELEASE EARLIER FOR THE ASSIGNED HOLD ACTION.</p>'+body;
 if(selected==='knob'){
  const direction=toggleRow('volumeDirection',features.volumeDirection.name,features.volumeDirection.detail);
  body=activeTab==='functions'?direction+body:body+direction;
 }
 if(selected==='memory'){
  const c=config(),visible=c.order.filter(i=>c.menus[i].enabled);
  const start=menuDefinitions[homeMenu(c)].name;
  const detail='REMEMBER THE LAST TAB UNTIL RESTART.';
  body=toggleRow('memory',features.memory.name,detail)+'<div class="section-label">When you return to the menu</div>'+
    visible.filter(i=>i===0||i===1).map(i=>binding('From '+menuDefinitions[i].name,f.memory?menuDefinitions[i].name:start)).join('')+
    binding('After a restart',start);
 }
 if(selected==='intro'){
  const settings=introSettings();
  body=`${toggleRow('skipIntro','Skip intro','Skip the player boot animation.')}<fieldset class="environment-controls" ${settings.skip?'':'disabled'}><label class="binding">SKIP BUTTON<select id="intro-key"><option>SELECT</option><option ${settings.key==='VOLUME'?'selected':''}>VOLUME</option></select></label><label class="menu-feature"><input id="intro-knob" type="checkbox" ${settings.knob?'checked':''}>SPEED UP WITH KNOB</label></fieldset>`;
 }

 if(selected==='labels')body=toggleRow('shortLabel','Use “Always On”','Remove “Screen” from the setting name.')+
  '<div class="section-label">Menu label</div>'+
  binding('Original','Screen Always On')+binding('Your firmware',f.shortLabel?'Always On':'Screen Always On');
 if(selected==='screen'){
  const animation=animations[powerScreen],count=animation.ids.length;
  const custom=powerScreen==='boot'?project.intro?.replace||project.intro?.frames?.length||sequence(204,239).some(id=>project.assets[id]):
   powerScreen==='shutdown'?project.shutdownFrames||project.assets[1]:customSaverArtwork();
  body=`<label class="field-label" for="asset-select">ANIMATION</label>
   <select id="asset-select">${powerScreens.map(key=>`<option value="${animations[key].value}">${animations[key].name}</option>`).join('')}</select>
   <div class="resource-card"><div class="resource-caption"><span id="asset-dimensions">128 × 32 PIXELS</span><span>${!count?'NO FRAMES':count>1?'LOOPING PREVIEW':'STILL SCREEN'}</span><span>${custom?'Custom':powerScreen==='screensaver'?'Default':'Original'}</span></div>
   <canvas id="inspector-asset"></canvas><button class="button primary" id="edit-asset">EDIT ${animation.name}</button></div>
   <button class="button" id="browse-assets">ICONS & ANIMATIONS</button>`;
  if(powerScreen==='screensaver')body+=screensaverControls();
 }
 const homeLabel=selected==='menus'?`<span class="home-summary">${homeGlyph}HOME · <span id="home-name">${menuDefinitions[homeMenu(config())].name}</span></span>`:'';
 const assignments=['select','knob','rocker'].includes(selected)||(selected==='power'&&(!dualPowerTest||powerControls));
 $('#inspector').classList.toggle('function-settings',activeTab==='functions');
 $('#inspector').innerHTML=`<div class="inspector-header"><span>${activeTab.toUpperCase()}${homeLabel}</span><h2>${meta.title}</h2></div><div class="inspector-body ${assignments?'has-assignments':''}">${body}</div>`;
 bindConfiguration();
 $$('[data-toggle]').forEach(button=>action(button,()=>setFeature(button.dataset.toggle,!featureEnabled(button.dataset.toggle))));
 $$('[data-layout]').forEach(button=>action(button,()=>setFeature('controls',button.dataset.layout==='custom')));
 action($('#power-art'),()=>{powerScreen='shutdown';choose('screen');});
 action($('#screensaver-art'),()=>openAnimation('screensaver'));
 if(selected==='screen'){
  $('#asset-select').value=animations[powerScreen].value;
  $('#asset-select').addEventListener('change',event=>{
   powerScreen=powerScreens.find(key=>animations[key].value===event.target.value);
   animationStart=performance.now();renderInspector();drawPreview();
  });
  action($('#edit-asset'),editPowerArtwork);action($('#browse-assets'),openAssets);
  $$('[data-menu-icon]').forEach(button=>{const id=Number(button.dataset.menuIcon);getAsset(id).then(asset=>{if(button.isConnected)renderIcon($('canvas',button),asset);}).catch(error=>toast(error.message));action(button,()=>{openPixelEditor(id);});});

 }
}
function frameInfo(id){
 if(isSaverFrame(id)){
  const index=saverFrameId(0)-id;
  return {id,width:128,height:32,size:8192,name:'Screensaver frame '+(index+1),pixels:saverFrames()[index]};
 }
 if(id<0)return {id,width:128,height:32,size:8192,name:'Shutdown frame '+(-id),pixels:project.shutdownFrames[-1-id]};
 return id<245?inventory[id]:{id,width:128,height:32,size:8192,name:'Boot frame '+(id-(project.intro?.replace?244:208)),pixels:introSettings().frames[id-245]};
}
function setFrame(id,bits){
 if(isSaverFrame(id))(project.screensaverFrames??=screensaverDefault.slice())[saverFrameId(0)-id]=bits;
 else if(id<0)project.shutdownFrames[-1-id]=bits;
 else if(id<245)project.assets[id]=bits;
 else introSettings().frames[id-245]=bits;
}
function replaceBootFrames(frames) {
 const settings=introSettings();
 settings.frames=frames;
 settings.replace=true;
 for(const id of sequence(204,239))delete project.assets[id];
}
let shuffleOriginal;
const menuAssetId=index=>index===5?'shuffle':240+index;
const shuffleAsset=()=>({id:'shuffle',name:'Shuffle',width:20,height:16,size:40,pixels:shuffleOriginal});
async function getAsset(id) {
 if(id==='shuffle')return shuffleAsset();
 if(id<0||id>=245)return frameInfo(id); if(!assets.has(id)) assets.set(id,api(`/api/assets/${id}`).catch(error=>{assets.delete(id);throw error;})); return assets.get(id); }
// Normalized project pixels: 0 = white; 1 = black, for either native storage format.
function artworkBits(asset) {
 if(asset.id==='shuffle')return project.shuffleIcon||asset.pixels;
 const bits=project.assets[asset.id]||asset.pixels;
 const main=({3:242,4:243,5:244,6:240,7:241,127:241,130:244,131:243,148:240})[asset.id];
 if(main===undefined||!project.assets[main])return bits;
 const result=[...bits],icon=project.assets[main],w=asset.width;
 for(let y=4;y<23;y++)for(let x=3;x<27;x++)result[y*w+x]='0';
 for(let y=0;y<16;y++)for(let x=0;x<20;x++)result[(y+6)*w+x+5]=icon[y*20+x]==='0'?'1':'0';
 return result.join('');
}
const editorCanvasBackground = '#242424';
function renderBitmap(canvas, asset, bits=artworkBits(asset), background='#050505') {
 canvas.width=asset.width;canvas.height=asset.height;
 const ctx=canvas.getContext('2d');ctx.fillStyle=background;ctx.fillRect(0,0,canvas.width,canvas.height);ctx.fillStyle='#eeeeee';
 for(let i=0;i<bits.length;i++)if(bits[i]==='0')ctx.fillRect(i%asset.width,Math.floor(i/asset.width),1,1);
}
// A single clock drives only mounted, visible previews; frame data is cached.
async function paintFrame(canvas,id) {
 if(!canvas)return;
 if(id===undefined){renderBitmap(canvas,{width:128,height:32},'1'.repeat(4096));delete canvas.dataset.frame;return;}
 if(canvas.dataset.frame===String(id)&&canvas.dataset.revision===String(revision))return;canvas.dataset.frame=String(id);
 const asset=await getAsset(id);
 if(canvas.isConnected&&canvas.dataset.frame===String(id)){renderBitmap(canvas,asset);canvas.dataset.revision=String(revision);}
}
function animationRate(key) {
 return powerScreens.includes(key)?project?.animationFps?.[key]:previewRates.get(key);
}
function animationFrame(key) {
 const a=animations[key],rate=animationRate(key),ms=rate?1000/rate:a.ms;
 const stockBoot=project?.intro?.replace?0:36;
 const count=key==='boot'?stockBoot+(project?.intro?.frames?.length||0):
  key==='shutdown'?project?.shutdownFrames?.length??1:key==='screensaver'?saverFrames().length:a.ids.length;
 if(!count)return;
 const time=(performance.now()-animationStart)%(count*ms+(rate?0:a.hold));
 const index=Math.min(count-1,Math.floor(time/ms));
 if(key==='boot')return index<stockBoot?204+index:245+index-stockBoot;
 if(key==='shutdown')return project?.shutdownFrames?-1-index:1;
 if(key==='screensaver')return saverFrameId(index);
 return a.ids[index];
}
function drawPreview() {
 if(activeTab!=='screen')return;
 const id=animationFrame(powerScreen);
 for(const canvas of [$('#inspector-asset'),$('#device-screen-canvas')])paintFrame(canvas,id).catch(error=>toast(error.message));
}
setInterval(()=>{
 if(document.hidden)return;
 if(!$('#dialog').open)drawPreview();
 $$('canvas[data-animation]').forEach(canvas=>{
  const bounds=canvas.getBoundingClientRect();
  if(bounds.bottom>0&&bounds.top<innerHeight)paintFrame(canvas,animationFrame(canvas.dataset.animation)).catch(error=>toast(error.message));
 });
},16);
function editPowerArtwork(){openAnimation(powerScreen);}
$$('[data-hotspot]').forEach(button=>action(button,()=>choose(button.dataset.hotspot)));
$$('[data-device-control]').forEach(area=>action(area,()=>choose(area.dataset.deviceControl)));
action($('#screen-hotspot'),editPowerArtwork);

let frameKeys=null,disposeFrames=null;
function modal(kind,title,eyebrow,body,footer='') {
 const dialog=$('#dialog'),content=$('#dialog-content');
 const artworkEditor=['frames','pixels','assets'].includes(kind);
 disposeFrames?.();disposeFrames=null;frameKeys=null;content.onpointerdown=null;
 dialog.classList.toggle('artwork-editor',artworkEditor);
 dialogKind=kind;content.innerHTML=`<div class="modal-head"><div><span class="eyebrow">${eyebrow}</span><h2>${title}</h2></div><button class="close" aria-label="Close dialog"></button></div><div class="modal-body"${artworkEditor?' tabindex="-1"':''}>${body}</div>${footer?`<div class="modal-foot">${footer}</div>`:''}`;
 const pixelWrap=$('.pixel-wrap',content);
 if(pixelWrap)pixelWrap.tabIndex=-1;
 if(!dialog.open)dialog.showModal();
 action($('.close',content),()=>dialog.close());
}
$('#dialog').addEventListener('close',()=>{
 if(dialogKind==='frames'&&selected==='screen'){renderInspector();drawPreview();}
 disposeFrames?.();disposeFrames=null;dialogKind='';frameKeys=null;$('#dialog-content').onpointerdown=null;pixelEditor=null;
});
$('#dialog').addEventListener('click',event=>{if(event.target===$('#dialog')){const r=event.target.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)event.target.close();}});
function openCatalog() {
 modal('catalog','Build your own feature set','FUNCTION LIBRARY',`<p>Choose the functions you want in your firmware. Controls-dependent options automatically enable the C2.09 control system.</p><div class="function-grid">${Object.entries(features).map(([key,f])=>`<button class="feature-card ${featureEnabled(key)?'active':''}" data-feature="${key}" aria-pressed="${featureEnabled(key)}"><strong>${f.name}</strong><small>${f.detail}</small><span class="eyebrow">${featureEnabled(key)?'✓ ADDED':'＋ ADD FUNCTION'}</span></button>`).join('')}<button class="feature-card" id="catalog-art"><strong>Custom pixel artwork</strong><small>Replace icons, wordmarks and individual animation frames.</small><span class="eyebrow">OPEN BITMAP LIBRARY</span></button></div>`);
 $$('[data-feature]').forEach(button=>action(button,()=>{setFeature(button.dataset.feature,!featureEnabled(button.dataset.feature));openCatalog();}));action($('#catalog-art'),openAssets);
}
action($('#add-function'),()=>choose('memory'));
function downloadBlob(blob,name) {const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),3000);}
function exportProject() {downloadBlob(new Blob([JSON.stringify(project,null,2)],{type:'application/json'}),project.name.replace(/[^a-z0-9_-]/gi,'_')+'.snowyday');toast('Project exported with functions and custom artwork.');}
action($('#project-menu'),()=>{
 modal('project','Your workspace, saved','PROJECT',`
  <p>Name your project and save its functions, icons and animations. Changes are also autosaved on this computer.</p>
  <label class="field-label" for="save-project-name">PROJECT NAME</label>
  <input id="save-project-name" maxlength="80" value="${escape(project.name)}">
  <div class="file-actions"><button class="button primary" id="export-project">SAVE PROJECT</button><button class="button" id="import-project">Open project</button></div>
  <div class="project-utilities">
   <button class="text-button" id="stop-companion">${desktop?'Close SNOWYDAY':'Close local companion'}</button>
   ${desktop?'<button class="text-button" id="open-builds">Open builds folder</button>':''}
  </div>
  <div class="notice">Compiled firmware and reports stay available for this session.</div>`);
 action($('#export-project'),async()=>{commitProjectName($('#save-project-name'));await flushProject();exportProject();});action($('#import-project'),()=>$('#project-file').click());action($('#open-builds'),()=>desktopHost?.command('open-builds'));
 action($('#stop-companion'),async()=>{await flushProject();if(desktopHost){desktopHost.command('close-studio');return;}await api('/api/shutdown',{});$('#generate').disabled=true;$('#upload').disabled=true;modal('stopped','See you next time','COMPANION CLOSED','<p>Your project is saved in this browser. Close this tab and use Launch SNOWYDAY.vbs to open the studio again.</p>');});
});
$('#project-file').addEventListener('change',async event=>{
 try {const file=event.target.files[0];if(!file)return;if(file.size>3_000_000+2*maxAnimationFrames*4112)throw new Error('Project file is too large.');const value=await api('/api/validate',JSON.parse(await file.text()));project=value;$('#project-name').value=project.name;choose(selected,activeTab);changed();$('#dialog').close();toast('Project opened.');}catch(error){toast(error.message);}finally{event.target.value='';}
});
function commitProjectName(input){
 const name=input.value.trim()||'MY ECHO NANO';
 input.value=name;
 $('#project-name').value=name;
 if(name!==project.name){project.name=name;changed();}
}
$('#project-name').addEventListener('input',event=>{
 const name=event.target.value.trim();
 if(name&&name!==project.name){project.name=name;changed();}
});
$('#project-name').addEventListener('change',event=>commitProjectName(event.target));
window.addEventListener('keydown',async event=>{
 if(!(event.ctrlKey||event.metaKey)||event.altKey||event.shiftKey||event.key.toLowerCase()!=='s')return;
 event.preventDefault();
 if(event.repeat||!project||!token)return;
 try{
  const dialogOpen=$('#dialog').open;
  if(dialogOpen&&dialogKind==='pixels')pixelEditor?.apply();
  if(dialogOpen&&dialogKind==='project')commitProjectName($('#save-project-name'));
  else if(document.activeElement===$('#project-name'))commitProjectName($('#project-name'));
  if(dialogOpen&&dialogKind==='frames'&&document.activeElement.matches('input[type=number]'))document.activeElement.blur();
  await flushProject();
  toast('PROJECT SAVED');
 }catch{toast('PROJECT SAVE FAILED · PRESS CTRL+S TO RETRY');}
},true);
function tile(asset) {
 const edited=asset.id==='shuffle'?project.shuffleIcon!==shuffleOriginal:project.assets[asset.id];
 const caption=asset.id===0?'WORDMARK':asset.name;
 return `<button class="asset-tile ${edited?'edited':''}" data-asset="${asset.id}" title="${escape(asset.name.toUpperCase())}"><canvas></canvas><span>${escape(caption)} · ${asset.width} × ${asset.height}</span><span>EDIT</span></button>`;
}
function bindTiles() {
 for(const button of $$('#asset-grid [data-asset]')){
  const id=button.dataset.asset==='shuffle'?'shuffle':Number(button.dataset.asset);
  getAsset(id).then(asset=>{
   if(button.isConnected)renderIcon($('canvas',button),asset);
  }).catch(error=>toast(error.message));
  action(button,()=>openPixelEditor(id));
 }
}
const defaultThreshold = 128;

function toneControls(prefix) {
 const slider=(name,min,max,value)=>`<label class="tone-slider"><span>${name.toUpperCase()}</span><output for="${prefix}${name}">${value}</output><input id="${prefix}${name}" type="range" min="${min}" max="${max}" value="${value}"></label>`;
 return `<div class="tone-controls">${slider('contrast',-100,100,0)}${slider('threshold',1,254,defaultThreshold)}</div>`;
}
function geometryControls(prefix) {
 const slider=(name,label,min,max,value,unit)=>`<label class="tone-slider"><span>${label}</span><output id="${prefix}-${name}-value">${value}${unit}</output><input id="${prefix}-${name}" type="range" min="${min}" max="${max}" value="${value}"></label>`;
 return `<div class="tone-controls geometry-controls">${slider('zoom','IMAGE ZOOM',25,3200,100,'%')}${slider('angle','ROTATION',-180,180,0,'°')}<button class="text-button" type="button" id="${prefix}-fill">FILL SCREEN</button></div>`;
}
function toneConverter(prefix,invert) {
 const gain=2**(Number($('#'+prefix+'contrast').value)/25);
 const threshold=Number($('#'+prefix+'threshold').value);
 return grey=>(((grey-128)*gain+128>=threshold)!==invert)?'0':'1';
}
function bindToneControls(preview,commit=()=>{}) {
 for(const slider of $$('.tone-controls:not(.geometry-controls) input')) {
  slider.addEventListener('input',()=>{
   slider.previousElementSibling.value=slider.value;
   preview();
  });
  slider.addEventListener('change',commit);
 }
}
function transformFrame(values,width,height,zoom,angle,background,offsetX=0,offsetY=0) {
 const radians=angle*Math.PI/180,cos=Math.cos(radians),sin=Math.sin(radians);
 const boundsWidth=Math.abs(width*cos)+Math.abs(height*sin);
 const boundsHeight=Math.abs(width*sin)+Math.abs(height*cos);
 const scale=Math.min(width/boundsWidth,height/boundsHeight)*zoom;
 return Array.from({length:width*height},(_,index)=>{
  const x=(index%width+.5-width/2-offsetX)/scale,y=(Math.floor(index/width)+.5-height/2-offsetY)/scale;
  const sourceX=Math.floor(cos*x+sin*y+width/2);
  const sourceY=Math.floor(-sin*x+cos*y+height/2);
  return sourceX>=0&&sourceX<width&&sourceY>=0&&sourceY<height?values[sourceY*width+sourceX]:background;
 });
}
function bindPixelGrid(canvas) {
 const surface=canvas.parentElement;
 const checkbox=$('#show-pixel-grid');
 surface.style.setProperty('--pixel-width',100/canvas.width+'%');
 surface.style.setProperty('--pixel-height',100/canvas.height+'%');
 checkbox.checked=document.body.classList.contains('show-pixel-grid');
 checkbox.onchange=()=>document.body.classList.toggle('show-pixel-grid',checkbox.checked);
}

function animationPresetControls(key,canResize){
 const presets=['Fade in','Fade out','Slide from left','Slide from right','Slide from top','Slide from bottom','Wipe right','Wipe down','Zoom in'];
 return `<div class="preset-controls"><label>EFFECT<select id="preset-effect"><button type="button"><selectedcontent></selectedcontent></button>${presets.map(name=>`<option>${name}</option>`).join('')}</select></label><label>FRAMES<input id="preset-count" type="number" min="2" max="${key==='shutdown'?120:maxAnimationFrames}" step="1" value="12" ${canResize?'required':'disabled'}></label><button class="button" id="apply-animation">APPLY ANIMATION</button><div class="frame-history">
 ${[
  ['duplicate-frames','Duplicate selected frames','M8 8h11v11H8z M5 15H4V4h11v1'],
  ['reverse-frames','Reverse selected frames','M4 8h16m-4-4 4 4-4 4 M20 16H4m4-4-4 4 4 4'],
  ['redo-frames','Redo','M14 4l5 5-5 5 M19 9H9a5 5 0 0 0 0 10'],
  ['undo-frames','Undo','M10 4L5 9l5 5 M5 9h10a5 5 0 0 1 0 10']
 ].filter(([id])=>canResize||id!=='duplicate-frames').map(([id,label,path])=>`<button type="button" class="button frame-icon" id="${id}" aria-label="${label}" title="${label.toUpperCase()}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${path}"/></svg></button>`).join('')}
 </div></div>`;
}
function presetFrame(bits,effect,t){
 const width=128,height=32,result=Array(width*height).fill('1');
 // Ordered coverage gives each lit pixel a stable on/off threshold on the 1-bit LCD.
 const ranks=[0,8,2,10,12,4,14,6,3,11,1,9,15,7,13,5];
 const shiftX=effect==='Slide from left'?-1:effect==='Slide from right'?1:0;
 const shiftY=effect==='Slide from top'?-1:effect==='Slide from bottom'?1:0;
 const dx=Math.round(shiftX*width*(1-t)),dy=Math.round(shiftY*height*(1-t));
 for(let y=0;y<height;y++)for(let x=0;x<width;x++){
  let sx=x-dx,sy=y-dy;
  if(effect==='Zoom in'){
   if(t===0)continue;
   sx=Math.floor((x+.5-width/2)/t+width/2);
   sy=Math.floor((y+.5-height/2)/t+height/2);
  }
  if(sx<0||sy<0||sx>=width||sy>=height)continue;
  if(effect.startsWith('Fade')){
   const coverage=effect==='Fade in'?t:1-t;
   if((ranks[(y%4)*4+x%4]+.5)/16>coverage)continue;
  }
  if(effect==='Wipe right'&&x>=Math.round(t*width)||effect==='Wipe down'&&y>=Math.round(t*height))continue;
  result[y*width+x]=bits[sy*width+sx];
 }
 return result.join('');
}
// Original 128 × 32 SNOWYDAY artwork, packed row by row, MSB first.
// These two masks reproduce every frame of the saved fades at 20 FPS.
const studioArtwork={
 boot:'/////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////+AHh+fgeH+B/gH4Hh/h///gB4fn4Hh/gf4B+B4f4f//gfmB4YeYfgH4HmBmH5///4H5geGHmH4B+B5gZh+f//+Af+HgH5n+GHmeAfmGH///gH/h4B+Z/hh5ngH5hh////gH5ngfgYZ+YZ4B4eYf///4B+Z4H4GGfmGeAeHmH////4GGGB+BgH4HnhmB4H////+BhhgfgYB+B54ZgeB///+H4AYBnhhh+B4YYGGH////h+AGAZ4YYfgeGGBhh////+AGH4HgeGHgfgHh+Yf////gBh+B4Hhh4H4B4fmH//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////8=',
 shutdown:'///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////4APh/P4Hw/4D/gD8B4P+H+AD4fz+B8P+A/4A/AeD/h+A/OB8MHjD+APwHzAZg/H/gPzgfDB4w/gD8B8wGYPx/4D84HwweMP4A/AfMBmD8f+AP/h8AfjP+HDxnwD+cMH/gD/4fAH4z/hw8Z8A/nDB//gD+Y8B+AwZ/MGfAPh8wf/4A/mPAfgMGfzBnwD4fMH//8DhgwH4DAH8D58M4HwP///A4YMB+AwB/A+fDOB8D/+H8AGAMeDDB/A+GDAYcP//h/ABgDHgwwfwPhgwGHD//4fwAYAx4MMH8D4YMBhw///gAwfwPgfDB4D+APD+cP//4AMH8D4HwweA/gDw/nD////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////8='
};
function studioAnimation(key){
 const pixels=Array.from(atob(studioArtwork[key]),c=>c.charCodeAt(0).toString(2).padStart(8,'0')).join('');
 const effect=key==='boot'?'Fade in':'Fade out';
 return Array.from({length:30},(_,i)=>presetFrame(pixels,effect,i/29));
}
function openAnimation(key,history={undo:[],redo:[]},restore=null) {
 const a=animations[key],ids=a.ids;
 // Heart and Loading are editable in place. Their native frame IDs and
 // counts are part of the player's renderer, independent of the power screens.
 const canResize=powerScreens.includes(key);
 // Boot can stream separately. The compiler checks embedded space for the saver and shutdown together.
 const otherFrames=key==='boot'?project.shutdownFrames:key==='shutdown'?project.intro?.frames:null;
 const frameLimit=maxAnimationFrames-(otherFrames?.length??0);
 const replaceSequence=frames=>{
  if(key==='boot')replaceBootFrames(frames);
  else if(key==='screensaver')project.screensaverFrames=frames;
  else if(key==='shutdown'){project.shutdownFrames=frames;delete project.assets[1];}
  else {
   if(frames.length!==ids.length)throw new Error('Incorrect number of frames for '+a.name);
   ids.forEach((id,index)=>setFrame(id,frames[index]));
  }
 };
 const frameId=index=>!canResize?ids[index]:key==='boot'?245+index:key==='screensaver'?saverFrameId(index):-1-index;
 modal('frames',`${a.name} / EDIT FRAMES`,'ANIMATION',`<div class="pixel-surface sequence-surface"><canvas class="animation-preview" id="sequence-preview" width="128" height="32"></canvas></div><div class="playback-settings"><span>${ids.length} FRAME${ids.length===1?'':'S'}</span><label class="grid-control"><input type="checkbox" id="show-pixel-grid">GRID</label><button type="button" id="move-artwork" aria-pressed="false">MOVE</button><label for="preview-fps">${canResize?'ANIMATION FPS':'PREVIEW FPS'}</label><button id="fps-down" aria-label="Decrease frame rate"></button><input type="number" id="preview-fps" min="1" max="60" step="any"><button id="fps-up" aria-label="Increase frame rate"></button></div><div id="frame-drop" tabindex="0" role="button" aria-label="Import image or GIF">DROP IMAGE / GIF HERE · OR CLICK TO CHOOSE</div><div class="frame-feedback"><div id="frame-progress" hidden><label for="import-progress"></label><progress id="import-progress"></progress><button class="text-button" type="button" id="cancel-import">CANCEL</button></div><p id="import-status" role="status"></p></div><input id="frame-file" type="file" accept="image/*" hidden>${toneControls('frame-')}${geometryControls('frame')}<div class="frame-transforms"><label class="menu-feature"><input id="frame-invert" type="checkbox">COLOR INVERT</label><button class="button" id="reset-frame-transform">RESET TRANSFORM</button></div>
   <div class="file-actions"><button class="button" id="apply-artwork" disabled>APPLY</button>${canResize?'<button class="button" id="default-animation">DEFAULT</button>':''}${key==='screensaver'?'':'<button class="button" id="restore-animation">RESTORE ORIGINAL</button>'}</div>
   <div class="file-actions"><button class="button" id="select-all-frames">SELECT ALL</button><button class="button" id="select-no-frames">SELECT NONE</button><button class="button" id="clear-frames">${canResize?'DELETE':'CLEAR'}</button></div>${animationPresetControls(key,canResize)}${canResize?'<div class="file-actions"><button class="button" id="add-frame">ADD FRAME</button><button class="button" id="append-import" disabled>APPEND IMPORT</button></div>':''}<div class="asset-grid frame-grid"></div>`);
 const preview=$('#sequence-preview'),fps=$('#preview-fps');
 bindPixelGrid(preview);
 const grid=$('.asset-grid');
 const frameBody=grid.closest('.modal-body');
 const positions=new Map(ids.map((id,index)=>[id,index]));
 let selectedFrame=restore?.selectedFrame ?? null;
 let selectionAnchor=restore?.selectionAnchor ?? selectedFrame;
 const checkedSet=new Set(restore?.checked);
 const checkedIds=()=>ids.filter(id=>checkedSet.has(id));
 const setChecked=shouldCheck=>{
  checkedSet.clear();
  ids.forEach((id,index)=>{if(shouldCheck(index))checkedSet.add(id);});
 };
 const mounted=new Map();
 let cancelFrameDrag=null,moving=null;
 const virtual=ids.length>80;
 let columns=1,first=-1,last=-1,step,stride,rowGap,columnGap;
 function sizeGrid(){
  const style=getComputedStyle(grid);
  columns=style.gridTemplateColumns.split(' ').length;
  rowGap=parseFloat(style.rowGap);columnGap=parseFloat(style.columnGap);
  step=parseFloat(style.gridAutoRows)+rowGap;
  stride=parseFloat(style.gridTemplateColumns)+columnGap;
  if(virtual)grid.style.height=(Math.ceil(ids.length/columns)*step-rowGap)+'px';
 }
 function renderWindow(){
  const offset=frameBody.getBoundingClientRect().top-grid.getBoundingClientRect().top;
  const start=virtual?Math.min(Math.max(0,Math.floor(offset/step)-2)*columns,Math.floor((ids.length-1)/columns)*columns):0;
  const end=virtual?Math.min(ids.length,start+(Math.ceil(frameBody.clientHeight/step)+5)*columns):ids.length;
  if(start===first && end===last)return;
  first=start;last=end;
  for(const [id,card] of mounted){
   const index=positions.get(id);
   if(index<start||index>=end){card.remove();mounted.delete(id);}
  }
  if(virtual)grid.style.paddingTop=(Math.floor(start/columns)*step)+'px';
  for(let index=start;index<end;index++){
   const id=ids[index];
   if(mounted.has(id))continue;
   const card=document.createElement('div');
   card.className='frame-card';
   card.innerHTML=`<label class="frame-check"><input type="checkbox" data-frame-check="${id}"> FRAME ${index+1}</label>${tile(frameInfo(id))}`;
   const button=$('[data-asset]',card);
   if(moving?.has(id))button.classList.add('frame-dragging');
   button.setAttribute('aria-pressed',String(checkedSet.size?checkedSet.has(id):selectedFrame===id));
   $('input',card).checked=checkedSet.has(id);
   const next=grid.children[index-start];
   grid.insertBefore(card,next||null);
   mounted.set(id,card);
   getAsset(id).then(asset=>{if(card.isConnected)renderBitmap($('canvas',card),asset);}).catch(error=>toast(error.message));
  }
 }
 sizeGrid();renderWindow();frameBody.scrollTop=restore?.scrollTop??0;renderWindow();
 function revealFrame(index){
  if(!virtual)return;
  const rowTop=grid.getBoundingClientRect().top+Math.floor(index/columns)*step;
  const bounds=frameBody.getBoundingClientRect();
  if(rowTop<bounds.top)frameBody.scrollTop+=rowTop-bounds.top;
  else if(rowTop+step>bounds.bottom)frameBody.scrollTop+=rowTop+step-bounds.bottom;
  renderWindow();
 }
 const resize=new ResizeObserver(()=>{sizeGrid();renderWindow();});
 resize.observe(frameBody);
 frameBody.addEventListener('scroll',renderWindow,{passive:true});
 let worker=null,geometryTimer;
 disposeFrames=()=>{cancelFrameDrag?.();clearTimeout(geometryTimer);request++;resize.disconnect();worker?.terminate();};
 const selectedIds=()=>{
  const checked=checkedIds();
  return new Set(checked.length?checked:selectedFrame===null?[]:[selectedFrame]);
 };
 const updateSelection=()=>{
  baseline.selectedFrame=selectedFrame;
  baseline.selectionAnchor=selectionAnchor;
  baseline.checked=checkedIds();
  show();
 };
 const selectFrame=(id,{shiftKey=false,toggle=false,focus=false,reveal=false}={})=>{
  const index=positions.get(id);
  if(reveal)revealFrame(index);
  if(focus||reveal)mounted.get(id)?.querySelector('button').focus({preventScroll:true});
  if(shiftKey){
   const anchor=positions.get(selectionAnchor)??positions.get(selectedFrame)??index;
   selectionAnchor=ids[anchor];
   const start=Math.min(anchor,index),end=Math.max(anchor,index);
   setChecked(i=>i>=start&&i<=end);
  }else if(toggle){
   const checked=selectedIds();
   if(checked.has(id))checked.delete(id);else checked.add(id);
   setChecked(i=>checked.has(ids[i]));
   selectionAnchor=id;
   selectedFrame=checked.has(id)?id:checked.values().next().value??null;
   updateSelection();
   return;
  }else{
   selectionAnchor=id;
   setChecked(()=>false);
  }
  selectedFrame=id;
  updateSelection();
  if(reveal)mounted.get(id)?.scrollIntoView({block:'nearest',inline:'nearest'});
 };
 const editFrame=async id=>{
  selectedFrame=id;
  const previous=snapshot();
  await openPixelEditor(id,saved=>{
   if(saved){history.undo.push(previous);if(history.undo.length>40)history.undo.shift();history.redo=[];}
   openAnimation(key,history,{...previous,focusSelection:true});
  });
 };
 grid.addEventListener('click',event=>{
  const button=event.target.closest('[data-asset]');
  if(button){selectFrame(Number(button.dataset.asset),{shiftKey:event.shiftKey,toggle:event.ctrlKey||event.metaKey,focus:true});return;}
  const label=event.target.closest('.frame-check');
  if(!label)return;
  const check=$('input',label),id=Number(check.dataset.frameCheck);
  if(event.shiftKey){
   if(event.target!==check)event.preventDefault();
   selectFrame(id,{shiftKey:true});
  }else if(event.target===check){
   if(check.checked)checkedSet.add(id);else checkedSet.delete(id);
   selectedFrame=check.checked?id:checkedIds()[0]??null;
   selectionAnchor=id;updateSelection();
  }
 });
 const enterFrame=event=>{
  const button=event.target.closest('[data-asset]');
  if(!button||event.shiftKey||event.ctrlKey||event.metaKey||event.repeat)return;
  event.preventDefault();editFrame(Number(button.dataset.asset)).catch(error=>toast(error.message));
 };
 grid.addEventListener('dblclick',enterFrame);
 grid.addEventListener('keydown',event=>{if(event.key==='Enter')enterFrame(event);});
 if(restore?.revealSelection&&positions.has(selectedFrame)){
  revealFrame(positions.get(selectedFrame));
  mounted.get(selectedFrame)?.scrollIntoView({block:'nearest',inline:'nearest'});
 }
 if(restore?.focusSelection)mounted.get(selectedFrame)?.querySelector('button').focus({preventScroll:true});

 const effect=$('#preset-effect'),countInput=$('#preset-count');
 if(canResize){
  const saved=project.animationPresets?.[key];
  if(saved){effect.value=saved.effect;countInput.value=saved.frames;}
  const rememberPreset=()=>{
   if(!countInput.validity.valid)return;
   const previous=project.animationPresets?.[key];
   if(previous?.effect===effect.value&&previous.frames===countInput.valueAsNumber)return;
   (project.animationPresets??={})[key]={effect:effect.value,frames:countInput.valueAsNumber};
   queueProjectSave();
  };
  effect.addEventListener('change',rememberPreset);
  countInput.addEventListener('change',rememberPreset);
 }else if(restore?.effect)effect.value=restore.effect;
 const defaultRate=Number((1000/a.ms).toFixed(2));
 fps.value=animationRate(key)??defaultRate;
 const storeRate=rate=>{
  if(canResize){
   if(rate!==undefined)(project.animationFps??={})[key]=rate;
   else if(project.animationFps){
    delete project.animationFps[key];
    if(!Object.keys(project.animationFps).length)delete project.animationFps;
   }
  }else if(rate===undefined)previewRates.delete(key);
  else previewRates.set(key,rate);
 };
 let imported=restore?.imported||[],request=0,sources=[],loading=false,lastIndex=-1,epoch=performance.now();
 let offsetX=restore?.offsetX??0,offsetY=restore?.offsetY??0;
 let previewDraft=restore?.previewDraft??Boolean(imported.length);
 const nativeInputs=restore?.nativeInputs??new Map();
 const moveButton=$('#move-artwork');
 if(restore?.move){
  moveButton.setAttribute('aria-pressed','true');preview.classList.add('move-enabled');
 }
 const zoomInput=$('#frame-zoom'),angleInput=$('#frame-angle');
 const zoomKey=()=>[zoomInput.value,angleInput.value,offsetX,offsetY].join(',');
 const activeImports=()=>zoomKey()==='100,0,0,0'?imported:imported.cache?.key===zoomKey()?imported.cache.frames:null;
 const cover=()=>fillPercent(imported.poster?.width||128,imported.poster?.height||32,128,32,Number(angleInput.value));
 const fields=['frame-contrast','frame-threshold','frame-zoom','frame-angle','frame-invert'];
 const settings=()=>fields.map(id=>id==='frame-invert'?$('#'+id).checked:$('#'+id).value);
 if(restore?.controls)zoomInput.max=Math.max(3200,Number(restore.controls[2]));
 if(restore?.controls)fields.forEach((id,i)=>{const input=$('#'+id);if(input.type==='checkbox')input.checked=restore.controls[i];else input.value=restore.controls[i];});
 for(const input of $$('.tone-controls:not(.geometry-controls) input'))input.previousElementSibling.value=input.value;
 const workspace=()=>({scrollTop:frameBody.scrollTop,controls:settings(),effect:effect.value,offsetX,offsetY,move:moveButton.getAttribute('aria-pressed')==='true'});
 const snapshot=()=>({...workspace(),nativeInputs,selectedFrame,selectionAnchor,checked:checkedIds(),assets:{...project.assets},
  shutdownFrames:key==='shutdown'?project.shutdownFrames?.slice():undefined,
  screensaverFrames:key==='screensaver'?project.screensaverFrames?.slice():undefined,
  intro:key==='boot'&&project.intro&&{...project.intro,frames:[...(project.intro.frames||[])]},
  imported,previewDraft,rate:animationRate(key)});
 let baseline=snapshot();
 const syncHistoryButtons=()=>{
  $('#undo-frames').disabled=!history.undo.length;
  $('#redo-frames').disabled=!history.redo.length;
 };
 const record=()=>{history.undo.push(baseline);if(history.undo.length>40)history.undo.shift();history.redo=[];baseline=snapshot();syncHistoryButtons();};
 const commit=(state=workspace())=>{
  record();changed();openAnimation(key,history,state);
 };
 const undoRedo=(from,to)=>{
  if(!from.length)return;
  to.push(snapshot());const state=from.pop();
  project.assets={...state.assets};
  if(key==='shutdown'||key==='screensaver'){
   const field=key+'Frames';
   if(state[field])project[field]=state[field].slice();else delete project[field];
  }else if(key==='boot'){
   if(state.intro)project.intro={...state.intro,frames:[...state.intro.frames]};else delete project.intro;
  }
  storeRate(state.rate);
  changed();openAnimation(key,history,{...state,scrollTop:frameBody.scrollTop,focusSelection:true});
 };
 const insertFrames=(added,index,{selectInserted=false,fromImport=false}={})=>{
  if(ids.length+added.length>frameLimit){
   toast('Animation exceeds the player frame directory.');
   return;
  }
  const previous=snapshot();
  baseline=previous;
  const frames=sources.map(frame=>frame.bits);
  replaceSequence([...frames.slice(0,index),...added,...frames.slice(index)]);
  record();
  changed();
  const checked=selectInserted?added.map((_,offset)=>frameId(index+offset)):previous.checked.map(id=>{
   const oldIndex=positions.get(id);
   return frameId(oldIndex+(oldIndex>=index?added.length:0));
  });
  const state=fromImport?workspace():previous;
  openAnimation(key,history,{...state,checked,selectedFrame:frameId(index),selectionAnchor:frameId(index),
   focusSelection:true,revealSelection:fromImport});
 };
 const selectedPositions=()=>[...selectedIds()].map(id=>positions.get(id));
 action($('#duplicate-frames'),()=>{
  const indexes=selectedPositions();
  insertFrames(indexes.map(index=>sources[index].bits),indexes.at(-1)+1);
 });
 action($('#reverse-frames'),()=>{
  const indexes=selectedPositions();
  if(indexes.length<2)return;
  const previous=snapshot();
  baseline=previous;
  const frames=sources.map(frame=>frame.bits);
  indexes.forEach((index,i)=>{frames[index]=sources[indexes[indexes.length-1-i]].bits;});
  replaceSequence(frames);
  record();
  changed();
  const checked=indexes.map(frameId);
  const current=frameId(positions.get(selectedFrame)??indexes[0]);
  openAnimation(key,history,{...previous,checked,selectedFrame:current,selectionAnchor:current,focusSelection:true});
 });
 action($('#undo-frames'),()=>undoRedo(history.undo,history.redo));
 action($('#redo-frames'),()=>undoRedo(history.redo,history.undo));
 const moveFrames=(moved,slot)=>{
  const picked=ids.filter(id=>moved.has(id)),order=ids.filter(id=>!moved.has(id));
  const insertAt=slot-picked.filter(id=>positions.get(id)<slot).length;
  order.splice(insertAt,0,...picked);
  if(order.every((id,index)=>id===ids[index]))return;
  baseline=snapshot();
  const firstMoved=frameId(insertAt);
  const checked=picked.length>1||checkedSet.has(picked[0])?picked.map((_,i)=>frameId(insertAt+i)):[];
  replaceSequence(order.map(id=>sources[positions.get(id)].bits));
  commit({...baseline,checked,selectedFrame:firstMoved,selectionAnchor:firstMoved,focusSelection:true,revealSelection:true});
 };
 function bindFrameDragging(){
  grid.classList.add('reorderable');
  grid.addEventListener('pointerdown',event=>{
   const source=event.target.closest('[data-asset]');
   if(!source||!event.isPrimary||event.button!==0||event.shiftKey||loading||sources.length!==ids.length)return;
   cancelFrameDrag?.();
   const {pointerId,clientX:startX,clientY:startY}=event;
   const listeners=new AbortController(),options={signal:listeners.signal};
   let x=startX,y=startY,ghost=null,marker=null,raf=0,lastTime=0,wheelUntil=0;
   const scrollByPixels=delta=>{
    // Stop at the first row instead of scrolling the timeline under the toolbar.
    const available=frameBody.getBoundingClientRect().top-grid.getBoundingClientRect().top;
    frameBody.scrollTop+=Math.max(delta,-Math.max(0,available));
    renderWindow();
   };
   const dropSlot=()=>{
    const body=frameBody.getBoundingClientRect(),rect=grid.getBoundingClientRect();
    if(x<body.left||x>body.right||y<body.top||y>body.bottom||y<rect.top-rowGap/2)return null;
    const row=Math.floor((y-rect.top+rowGap/2)/step);
    const column=(x-rect.left+columnGap/2)/stride;
    const col=Math.max(0,Math.min(columns-1,Math.floor(column)));
    const index=Math.min(ids.length-1,row*columns+col);
    const after=row*columns+col>=ids.length||column>col+.5;
    return {tile:mounted.get(ids[index])?.querySelector('button'),after,slot:index+Number(after)};
   };
   const track=now=>{
    const bounds=frameBody.getBoundingClientRect(),edge=Math.min(84,bounds.height/4);
    const pressure=distance=>Math.max(0,Math.min(1,1-distance/edge))**2;
    const direction=pressure(bounds.bottom-y)-pressure(y-bounds.top);
    if(direction&&x>=bounds.left&&x<=bounds.right&&now>=wheelUntil){
     scrollByPixels(direction*3*Math.max(0,Math.min(40,now-lastTime)));
    }
    lastTime=now;
    const target=dropSlot();
    if(marker!==target?.tile||marker&&marker.classList.contains('drop-after')!==target.after){
     marker?.classList.remove('drop-before','drop-after');
     marker=target?.tile;
     marker?.classList.add(target.after?'drop-after':'drop-before');
    }
    raf=requestAnimationFrame(track);
   };
   const finish=release=>{
    const moved=moving;
    if(release){x=release.clientX;y=release.clientY;}
    const target=release&&moved?dropSlot():null;
    listeners.abort();cancelAnimationFrame(raf);
    if(grid.hasPointerCapture(pointerId))grid.releasePointerCapture(pointerId);
    marker?.classList.remove('drop-before','drop-after');
    ghost?.remove();
    for(const tile of $$('.frame-dragging',grid))tile.classList.remove('frame-dragging');
    grid.classList.remove('reordering');
    cancelFrameDrag=moving=null;
    if(target&&!loading)moveFrames(moved,target.slot);
   };
   cancelFrameDrag=()=>finish(null);
   const beginDrag=()=>{
    if(!source.isConnected||loading){cancelFrameDrag();return false;}
    // Capture on the persistent grid. The original tile can be recycled mid-drag.
    grid.setPointerCapture(pointerId);
    const id=Number(source.dataset.asset),selection=selectedIds();
    moving=selection.has(id)?selection:new Set([id]);
    const rect=source.getBoundingClientRect();
    ghost=source.cloneNode(true);
    ghost.removeAttribute('data-asset');ghost.inert=true;
    ghost.classList.add('frame-drag-preview');
    if(moving.size>1)ghost.dataset.count=moving.size;
    Object.assign(ghost.style,{left:rect.left+'px',top:rect.top+'px',width:rect.width+'px',height:rect.height+'px'});
    $('canvas',ghost).getContext('2d').drawImage($('canvas',source),0,0);
    $('#dialog').append(ghost);
    grid.classList.add('reordering');
    for(const [id,card] of mounted)if(moving.has(id))$('button',card).classList.add('frame-dragging');
    lastTime=performance.now();raf=requestAnimationFrame(track);
    return true;
   };
   window.addEventListener('pointermove',e=>{
    if(e.pointerId!==pointerId)return;
    x=e.clientX;y=e.clientY;
    if(!ghost&&(Math.hypot(x-startX,y-startY)<5||!beginDrag()))return;
    ghost.style.transform='translate('+(x-startX)+'px,'+(y-startY)+'px)';
   },options);
   window.addEventListener('wheel',e=>{
    if(!ghost&&(!e.deltaY||!beginDrag()))return;
    e.preventDefault();e.stopPropagation();
    wheelUntil=performance.now()+180;
    scrollByPixels(e.deltaY*(e.deltaMode===1?16:e.deltaMode===2?frameBody.clientHeight:1));
   },{...options,capture:true,passive:false});
   window.addEventListener('pointerup',e=>{if(e.pointerId===pointerId)finish(e);},options);
   window.addEventListener('pointercancel',e=>{if(e.pointerId===pointerId)cancelFrameDrag();},options);
   grid.addEventListener('lostpointercapture',e=>{if(e.target===grid&&e.pointerId===pointerId)cancelFrameDrag();},options);
   window.addEventListener('blur',cancelFrameDrag,options);
   window.addEventListener('keydown',e=>{
    if(!ghost)return;
    e.preventDefault();
    if(e.key==='Escape')cancelFrameDrag();
   },{...options,capture:true});
  });
 }
 bindFrameDragging();
 const selectAll=value=>{
  setChecked(()=>value);
  selectedFrame=value?(selectedFrame??ids[0]??null):null;
  selectionAnchor=selectedFrame;
  updateSelection();
 };
 const deleteFrames=(focused=null)=>{
  if(loading||moving||sources.length!==ids.length)return;
  const selected=selectedIds();
  if(!selected.size&&selectionAnchor===null&&focused?.matches('[data-asset]'))selected.add(Number(focused.dataset.asset));
  if(!selected.size)return;
  baseline=snapshot();
  const state={...workspace(),imported,previewDraft};
  if(canResize){
   const remaining=sources.filter((_,i)=>!selected.has(ids[i]));
   replaceSequence(remaining.map(frame=>frame.bits));
   if(remaining.length){
    const index=Math.min(ids.findIndex(id=>selected.has(id)),remaining.length-1);
    state.selectedFrame=state.selectionAnchor=frameId(index);
    state.focusSelection=true;
   }
  }else for(const id of selected)setFrame(id,'1'.repeat(inventory[id].width*inventory[id].height));
  commit(state);
 };
 action($('#clear-frames'),()=>deleteFrames());
 frameKeys=event=>{
  if(event.defaultPrevented||event.altKey||event.isComposing)return;
  const k=event.key.toLowerCase();
  const control=event.target.closest('[data-asset],[data-frame-check]');
  const valueInput=event.target.closest('input:not([type="checkbox"]):not([type="range"]),textarea,select,[contenteditable]');
  if(valueInput)return;
  const command=event.ctrlKey||event.metaKey;
  if(!command&&(k==='delete'||k==='backspace'||event.code==='Delete'||event.code==='Backspace')){
   event.preventDefault();
   if(!event.repeat)deleteFrames(control);
   return;
  }
  if(event.target.matches('input[type="range"]'))return;
  if(command){
   if(!['a','c','v','z','y'].includes(k))return;
   event.preventDefault();
   if(k==='a'){selectAll(true);return;}
   if(k==='y'||(k==='z'&&event.shiftKey)){undoRedo(history.redo,history.undo);return;}
   if(k==='z'){undoRedo(history.undo,history.redo);return;}
   if(sources.length!==ids.length||event.repeat)return;
   const indexes=selectedPositions();
   if(k==='c'&&indexes.length)copiedFrames=indexes.map(index=>sources[index].bits);
   if(k==='v'&&copiedFrames.length&&!loading&&!moving){
    if(canResize)insertFrames(copiedFrames,(indexes.at(-1)??ids.length-1)+1,{selectInserted:true});
    else {
     // A single selection is the starting slot. An explicit range never
     // overwrites intervening unselected frames.
     const start=indexes[0]??0;
     const targets=indexes.length>1?indexes.map(frameId):ids.slice(start,start+copiedFrames.length);
     if(targets.length!==copiedFrames.length&&copiedFrames.length!==1){
      toast('Select a matching range or paste fewer frames.');
      return;
     }
     baseline=snapshot();
     targets.forEach((id,i)=>setFrame(id,copiedFrames.length===1?copiedFrames[0]:copiedFrames[i]));
     commit({...workspace(),selectedFrame:targets[0],selectionAnchor:targets[0],checked:targets,focusSelection:true});
    }
   }
   return;
  }
  if(!ids.length)return;
  const index=control?positions.get(Number(control.dataset.asset??control.dataset.frameCheck)):positions.get(selectedFrame);
  if(k===' '&&control&&(event.shiftKey||control.matches('[data-asset]'))){
   event.preventDefault();
   if(!event.repeat)selectFrame(ids[index],{shiftKey:event.shiftKey,toggle:true});
   return;
  }
  const jump={arrowleft:-1,arrowright:1,arrowup:-columns,arrowdown:columns}[k];
  if(jump===undefined&&k!=='home'&&k!=='end')return;
  event.preventDefault();
  const next=k==='home'?0:k==='end'?ids.length-1:index===undefined?0:Math.max(0,Math.min(ids.length-1,index+jump));
  if(event.shiftKey)selectionAnchor??=ids[index??0];
  selectFrame(ids[next],{shiftKey:event.shiftKey,reveal:true});
 };
 const setRate=value=>{
  const rate=Math.max(1,Math.min(60,Number(value)||defaultRate));
  fps.value=rate;
  if(rate===animationRate(key))return;
  storeRate(rate);epoch=performance.now();record();if(canResize)changed();
 };
 fps.onchange=()=>setRate(fps.value);
 action($('#fps-down'),()=>setRate(Number(fps.value)-1));action($('#fps-up'),()=>setRate(Number(fps.value)+1));
 const convert=(frame,applySettings=false)=>{
  if(frame.bits&&!previewDraft&&!applySettings)return frame.bits;
  const grey=frame.grey;
  const zoom=Number($('#frame-zoom').value)/100,angle=Number($('#frame-angle').value);
  const transformed=!frame.bits||(zoom===1&&angle===0&&!offsetX&&!offsetY)?grey:transformFrame(grey,128,32,zoom,angle,0,offsetX,offsetY);
  return transformed.map(toneConverter('frame-',$('#frame-invert').checked)).join('');
 };
 const show=()=>{
  zoomInput.max=Math.max(3200,cover(),Number(zoomInput.value));
  $('#frame-zoom-value').textContent=$('#frame-zoom').value+'%';
  $('#frame-angle-value').textContent=$('#frame-angle').value+'°';
  lastIndex=-1;
  syncHistoryButtons();
  const selection=selectedIds();
  const hasSelection=selection.size>0;
  for(const [id,card] of mounted){
   $('button',card).setAttribute('aria-pressed',String(selection.has(id)));
   $('input',card).checked=checkedSet.has(id);
  }
  moveButton.disabled=zoomInput.disabled||!(imported.length||sources.length);
  $('#apply-artwork').disabled=loading||(hasSelection?sources.length!==ids.length:!(imported.length||sources.length));
  $('#clear-frames').disabled=loading||!hasSelection||sources.length!==ids.length;
  const pending=loading||sources.length!==ids.length;
  $('#reverse-frames').disabled=pending||selection.size<2;
  if(canResize){
   $('#add-frame').disabled=pending;
   $('#duplicate-frames').disabled=pending||!hasSelection;
   $('#append-import').disabled=pending||!imported.length;
   $('#apply-animation').disabled=loading||(hasSelection?pending:!imported.length);
  }else{
   countInput.value=selection.size||ids.length;
   $('#apply-animation').disabled=pending||countInput.valueAsNumber<2;
  }
  paint();
 };
 const showDraft=()=>{previewDraft=true;show();};
 function paint(){
  const frames=previewDraft&&imported.length?activeImports():sources;
  if(!frames){
   if(lastIndex!==-2 && imported.poster){
    const grey=fittedImageLuminance(imported.poster,128,32,Number(zoomInput.value)/100,Number(angleInput.value),offsetX,offsetY);
    renderBitmap(preview,{width:128,height:32},convert({grey}),editorCanvasBackground);
    delete preview.dataset.frame;
    lastIndex=-2;
   }
   return;
  }
  const index=frames.length?Math.floor((performance.now()-epoch)*Number(fps.value||defaultRate)/1000)%frames.length:-1;
  if(index===lastIndex&&index>=0)return;
  lastIndex=index;
  const frame=frames[index];
  const bits=frame?(previewDraft?convert(frame):frame.bits):'1'.repeat(4096);
  renderBitmap(preview,{width:128,height:32},bits,editorCanvasBackground);
  if(frame&&!previewDraft)preview.dataset.frame=String(ids[index]);
  else delete preview.dataset.frame;
 }
 function tick(){if(!preview.isConnected||!$('#dialog').open)return;if(!document.hidden&&(sources.length||imported.length))paint();requestAnimationFrame(tick);}
 const sequenceAssets=ids.map(id=>id<0||id>=245?frameInfo(id):getAsset(id));
 Promise.all(sequenceAssets).then(assets=>{
  if(!preview.isConnected)return;
  sources=assets.map(asset=>{
   const bits=artworkBits(asset),last=nativeInputs.get(asset.id);
   const inputBits=last?.output===bits?last.input:bits;
   return {bits,inputBits,get grey(){return Uint8Array.from(inputBits,bit=>bit==='0'?255:0);}};
  });
  if(!previewDraft)epoch=performance.now();
  show();
 }).catch(error=>{if(preview.isConnected)toast(error.message);});
 show();requestAnimationFrame(tick);
 const progress=$('#frame-progress'),bar=$('#import-progress'),status=$('#import-status');
 const report=(message,count,total)=>{
  progress.hidden=false;
  $('label',progress).textContent=message;
  if(total){bar.max=total;bar.value=count;}else bar.removeAttribute('value');
 };
 const endWork=()=>{
  worker?.terminate();worker=null;loading=false;for(const id of fields)$('#'+id).disabled=false;progress.hidden=true;show();
 };
 let reframing=false;
 const resetGeometry=()=>{zoomInput.value=100;angleInput.value=0;offsetX=0;offsetY=0;};
 action($('#cancel-import'),()=>{
  clearTimeout(geometryTimer);request++;
  if(reframing)resetGeometry();
  reframing=false;endWork();status.textContent='CANCELED';
 });
 const decode=(file,geometryOnly,ticket)=>{
  const frames=[],key=zoomKey();
  const fail=message=>{
   if(geometryOnly)resetGeometry();
   reframing=false;endWork();status.textContent='IMPORT FAILED · '+message;
  };
  try{
   worker=new Worker(new URL('./frame-import.js',import.meta.url),{type:'module'});
   worker.onmessage=({data})=>{
    if(ticket!==request||!preview.isConnected||!$('#dialog').open)return;
    if(data.error){fail(data.error);return;}
    if(data.done){
     if(!frames.length){fail('No readable frames.');return;}
     if(geometryOnly){imported.cache={key,frames};}
     else {frames.file=file;imported=frames;epoch=performance.now();record();}
     reframing=false;endWork();
     status.textContent=`${frames.length} SOURCE FRAME(S) · 128 × 32 · BLACK & WHITE · READY TO APPLY`;
     showDraft();
     if(!geometryOnly && !activeImports())refreshGeometry();
     return;
    }
    if(data.poster)frames.poster=data.poster;
    frames.push({grey:data.grey,duration:data.duration});
    report(`${geometryOnly?'RENDERING':'DECODING'} FRAME ${frames.length}${data.total?' / '+data.total:''}`,frames.length,data.total);
   };
   worker.onerror=event=>{if(ticket===request&&preview.isConnected)fail(event.message||'Could not read the image.');};
   worker.postMessage({file,withPoster:!geometryOnly,zoom:geometryOnly?Number(zoomInput.value)/100:1,angle:geometryOnly?Number(angleInput.value):0,offsetX:geometryOnly?offsetX:0,offsetY:geometryOnly?offsetY:0});
  }catch(error){fail(error.message);}
 };
 const load=file=>{
  if(!file)return;
  if(reframing)resetGeometry();
  clearTimeout(geometryTimer);worker?.terminate();worker=null;reframing=false;
  const ticket=++request;loading=true;
  zoomInput.disabled=true;angleInput.disabled=true;
  status.textContent='';report('READING IMAGE',0,0);show();
  decode(file,false,ticket);
 };
 function refreshGeometry(deferDecode=false){
  if(loading&&!reframing)return;
  clearTimeout(geometryTimer);worker?.terminate();worker=null;
  const ticket=++request;
  if(imported.length===1&&!activeImports()){
   const grey=fittedImageLuminance(imported.poster,128,32,Number(zoomInput.value)/100,Number(angleInput.value),offsetX,offsetY);
   imported.cache={key:zoomKey(),frames:[{grey,duration:imported[0].duration}]};
  }
  reframing=Boolean(imported.length&&!activeImports());
  loading=reframing;
  if(reframing){
   report('RENDERING FRAMES',0,imported.length);
   if(deferDecode!==true)geometryTimer=setTimeout(()=>{if(ticket===request)decode(imported.file,true,ticket);},100);
  }else progress.hidden=true;
  showDraft();
 }
 if(imported.length&&!activeImports())refreshGeometry();
 let drag=null;
 action(moveButton,()=>{
  const enabled=moveButton.getAttribute('aria-pressed')!=='true';
  moveButton.setAttribute('aria-pressed',String(enabled));
  preview.classList.toggle('move-enabled',enabled);
 });
 preview.addEventListener('pointerdown',event=>{
  if(!preview.classList.contains('move-enabled')||moveButton.disabled||!event.isPrimary||event.button!==0)return;
  const rect=preview.getBoundingClientRect();
  drag={id:event.pointerId,x:event.clientX,y:event.clientY,offsetX,offsetY,
   scaleX:preview.width/rect.width,scaleY:preview.height/rect.height};
  preview.setPointerCapture(event.pointerId);
  preview.classList.add('dragging');
  event.preventDefault();
 });
 preview.addEventListener('pointermove',event=>{
  if(!drag||drag.id!==event.pointerId)return;
  const x=drag.offsetX+Math.round((event.clientX-drag.x)*drag.scaleX);
  const y=drag.offsetY+Math.round((event.clientY-drag.y)*drag.scaleY);
  if(x===offsetX&&y===offsetY)return;
  offsetX=x;offsetY=y;
  refreshGeometry(true);
 });
 const finishMove=event=>{
  if(!drag||event.pointerId!==drag.id)return;
  const start=drag;
  drag=null;
  preview.classList.remove('dragging');
  if(preview.hasPointerCapture(event.pointerId))preview.releasePointerCapture(event.pointerId);
  if(offsetX===start.offsetX&&offsetY===start.offsetY){
   if(reframing)refreshGeometry();
   return;
  }
  if(event.type!=='pointerup'){offsetX=start.offsetX;offsetY=start.offsetY;}
  refreshGeometry();
  if(event.type==='pointerup')record();
 };
 for(const type of ['pointerup','pointercancel','lostpointercapture'])preview.addEventListener(type,finishMove);
 preview.addEventListener('wheel',event=>{
  event.preventDefault();
  const control=$('#frame-zoom');
  if(control.disabled)return;
  const delta=event.deltaY*(event.deltaMode===1?16:event.deltaMode===2?128:1);
  control.value=String(Math.max(25,Math.min(Number(control.max),Number(control.value)*Math.exp(-delta*.002))));
  refreshGeometry();record();
 },{passive:false});
 for(const id of ['frame-zoom','frame-angle','frame-invert']){const input=$('#'+id);input.addEventListener('input',id==='frame-invert'?showDraft:refreshGeometry);input.addEventListener('change',record);}
 action($('#frame-fill'),()=>{
  if(zoomInput.disabled)return;
  zoomInput.max=Math.max(3200,cover());zoomInput.value=cover();refreshGeometry();record();
 });
 action($('#reset-frame-transform'),()=>{
  if(zoomInput.disabled)return;
  resetGeometry();$('#frame-invert').checked=false;refreshGeometry();record();
 });
 action($('#apply-animation'),()=>{
  if($('#apply-animation').disabled)return;
  const count=countInput.valueAsNumber;
  if(!countInput.reportValidity())return;
  const checked=selectedIds();
  if(!canResize&&!checked.size)ids.forEach(id=>checked.add(id));
  const retainedCount=checked.size?ids.length-checked.size:0;
  if(count+retainedCount>frameLimit){toast('Animation exceeds the player frame directory.');return;}
  const converted=new Map(),preset=effect.value;
  const artwork=imported.length?activeImports():sources.filter((_,i)=>checked.has(ids[i]));
  processFrames(count,i=>{
   const source=artwork[Math.round(i*(artwork.length-1)/(count-1))];
   if(!converted.has(source))converted.set(source,convert(source));
   return presetFrame(converted.get(source),preset,i/(count-1));
  },frames=>{
   if(!canResize){
    baseline=snapshot();
    [...checked].forEach((id,i)=>setFrame(id,frames[i]));
    commit({...workspace(),selectedFrame,selectionAnchor,checked:[...checked]});
    return;
   }
   let replacement=frames;
   if(checked.size){
    const insertAt=ids.findIndex(id=>checked.has(id));
    replacement=sources.filter((_,i)=>!checked.has(ids[i])).map(source=>source.bits);
    replacement.splice(insertAt,0,...frames);
   }
   baseline=snapshot();replaceSequence(replacement);commit();
  });
 });
 action($('#add-frame'),()=>{
  if(ids.length>=frameLimit){toast('Animation exceeds the player frame directory.');return;}
  const state={...workspace(),imported,previewDraft};
  replaceSequence([...sources.map(f=>f.bits),'1'.repeat(4096)]);commit(state);
 });
 // Convert in short batches and commit only after every target is ready.
 const processFrames=async(count,calculate,finish)=>{
  if(loading)return;
  if(fps.valueAsNumber!==(animationRate(key)??defaultRate))setRate(fps.value);
  const ticket=++request;
  loading=true;for(const id of fields)$('#'+id).disabled=true;report('PROCESSING FRAMES',0,count);show();
  try{
   const result=new Array(count);
   for(let index=0;index<count;){
    await new Promise(resolve=>setTimeout(resolve,0));
    if(ticket!==request||!preview.isConnected||!$('#dialog').open)return;
    const deadline=performance.now()+10;
    do{result[index]=calculate(index);index++;}while(index<count&&performance.now()<deadline);
    report(`PROCESSING ${index} / ${count}`,index,count);
   }
   endWork();finish(result);
  }catch(error){if(ticket===request&&preview.isConnected){endWork();status.textContent=error.message;}}
 };
 const importSequence=append=>{
  const retained=append?ids.length:0;
  if(retained+imported.length>frameLimit){status.textContent='IMPORT EXCEEDS THE PLAYER FRAME DIRECTORY';return;}
  const insertAt=append?selectedPositions()[0]??ids.length:0;
  processFrames(imported.length,i=>convert(activeImports()[i]),frames=>{
   if(append){
    insertFrames(frames,insertAt,{selectInserted:true,fromImport:true});
    return;
   }
   replaceSequence(frames);
   commit();
  });
 };
 action($('#append-import'),()=>{if(imported.length)importSequence(true);});
 const drop=$('#frame-drop');action(drop,()=>$('#frame-file').click());drop.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();$('#frame-file').click();}});
 drop.addEventListener('dragover',e=>{e.preventDefault();drop.classList.add('dragging');});drop.addEventListener('dragleave',()=>drop.classList.remove('dragging'));drop.addEventListener('drop',e=>{e.preventDefault();drop.classList.remove('dragging');load(e.dataTransfer.files[0]);});
 $('#frame-file').addEventListener('change',e=>{load(e.target.files[0]);e.target.value='';});bindToneControls(showDraft,record);
 action($('#select-all-frames'),()=>selectAll(true));
 action($('#select-no-frames'),()=>selectAll(false));
 action($('#apply-artwork'),()=>{
  const targets=[...selectedIds()];
  if(!targets.length&&canResize&&imported.length){importSequence(false);return;}
  if(!targets.length)targets.push(...ids);
  if(!targets.length)return;
  const duration=imported.reduce((sum,frame)=>sum+frame.duration,0);
  let sourceIndex=0,elapsed=0,lastSource,lastBits;
  processFrames(targets.length,i=>{
   let source=sources[positions.get(targets[i])];
   if(imported.length){
    const time=(i+.5)*duration/targets.length;
    while(sourceIndex<imported.length-1 && elapsed+imported[sourceIndex].duration<=time){
     elapsed+=imported[sourceIndex++].duration;
    }
    source=activeImports()[sourceIndex];
   }
   if(source!==lastSource){lastBits=convert(source,nativeInputs.size>0);lastSource=source;}
   return lastBits;
  },frames=>{
   const inputs=new Map(nativeInputs);
   targets.forEach((id,i)=>{
    if(imported.length)inputs.delete(id);
    else inputs.set(id,{input:sources[positions.get(id)].inputBits,output:frames[i]});
    setFrame(id,frames[i]);
   });
   commit({...workspace(),nativeInputs:inputs,selectedFrame,selectionAnchor,checked:checkedIds()});
  });
 });
 action($('#default-animation'),()=>{
  const frames=key==='screensaver'?screensaverDefault.slice():studioAnimation(key);
  if(frames.length>frameLimit){toast('Animation exceeds the player frame directory.');return;}
  request++;
  baseline=snapshot();
  replaceSequence(frames);
  storeRate(20);
  commit({scrollTop:frameBody.scrollTop});
  toast('DEFAULT '+a.name+' ANIMATION APPLIED');
 });
 action($('#restore-animation'),()=>{
  request++;
  for(const id of a.ids)delete project.assets[id];
  if(key==='shutdown'){delete project.shutdownFrames;delete project.assets[1];}
  if(key==='boot'){introSettings().frames=[];introSettings().replace=false;}
  storeRate(undefined);commit({scrollTop:frameBody.scrollTop});toast('Original animation restored.');
 });
}
function openAssets() {
 // Group native timeline slots even if a project replaces its boot or shutdown.
 const grouped=new Set([1,...sequence(204,239),...animations.heart.ids,...animations.loading.ids]);
 const icons=[...inventory.filter(asset=>!grouped.has(asset.id)),shuffleAsset()];
 modal('assets','ICONS & ANIMATIONS','ARTWORK LIBRARY',`<p>Animations play as groups. Choose Edit to work on individual frames.</p><input class="asset-search" id="asset-search" aria-label="Search artwork" placeholder="SEARCH ICONS OR ANIMATIONS"><div class="asset-grid" id="asset-grid"></div>`);
 const render=()=>{
  const query=$('#asset-search').value.toLowerCase();
  const groups=Object.entries(animations).filter(([,a])=>a.name.toLowerCase().includes(query));
  const animationCards=groups.map(([key,a])=>{
   const count=a.ids.length;
   return `<button type="button" class="asset-tile animation-tile" data-edit-animation="${key}" aria-label="EDIT ${a.name}">
    <canvas data-animation="${key}"></canvas><span>${a.name} · ${count} FRAME${count===1?'':'S'}</span>
    <span class="edit-caption">EDIT ${a.name}</span></button>`;
  });
  $('#asset-grid').innerHTML=animationCards.join('')+icons.filter(a=>`${a.id} ${a.name}`.toLowerCase().includes(query)).map(tile).join('');
  bindTiles();
  $$('[data-edit-animation]').forEach(button=>action(button,()=>openAnimation(button.dataset.editAnimation)));
 };
 $('#asset-search').addEventListener('input',render);render();
}
async function openPixelEditor(id,returnToFrames) {
 const asset=await getAsset(id);
 const returnSection=selected,returnTab=activeTab;
 const bits=artworkBits(asset);
 modal('pixels',escape(asset.name),'PIXEL EDITOR',`<div class="pixel-toolbar"><button data-tool="select">Select</button><button id="pixel-undo" title="UNDO (CTRL+Z)">Undo</button><button id="pixel-redo">Redo</button><button id="pixel-invert">Invert</button><button id="pixel-clear">Clear</button>${isSaverFrame(id)?'':'<button id="pixel-original">Original</button>'}</div><div class="brush-control"><span>BRUSH SIZE</span><select aria-label="Brush size" id="pixel-brush-size"><option value="1">1 PX</option><option value="2">2 PX</option><option value="4">4 PX</option><option value="8">8 PX</option><option value="16">16 PX</option></select><label class="grid-control"><input type="checkbox" id="show-pixel-grid">GRID</label><button type="button" id="move-artwork" aria-pressed="false">MOVE</button></div><div class="pixel-wrap"><div class="pixel-surface"><canvas id="pixel-canvas" aria-label="Pixel drawing canvas"></canvas><div class="selection-edge" hidden></div></div></div><div class="editor-info"><span>${asset.width} × ${asset.height} PX · 1-BIT ARTWORK</span><strong>${asset.size.toLocaleString()} BYTES IN FIRMWARE</strong></div><div class="file-actions"><button class="button" id="pixel-import">Import image</button><button class="button" id="pixel-export">Export PNG</button></div><div class="import-options">${toneControls('')}${geometryControls('pixel-image')}<label class="invert-option"><input type="checkbox" id="import-invert">COLOR INVERT</label></div>`,`<button class="button" id="pixel-cancel">Cancel</button><button class="button primary" id="pixel-save">Apply artwork</button>`);
 pixelEditor={asset,bits:[...bits],tool:'0',tone:[0,defaultThreshold,false],undo:[],redo:[],drawing:false,imported:null,zoomSource:null,imageZoom:1,angle:0,offsetX:0,offsetY:0,selection:null,brushSize};
 $('#pixel-brush-size').value=brushSize;
 const canvas=$('#pixel-canvas');canvas.width=asset.width;canvas.height=asset.height;canvas.parentElement.style.width=Math.min(560,asset.width*12)+'px';
 bindPixelGrid(canvas);
 let strokeStart=null,previousPoint=null,pan=null;
 const position=event=>{
  const r=canvas.getBoundingClientRect();
  return {x:Math.floor((event.clientX-r.left)*asset.width/r.width),y:Math.floor((event.clientY-r.top)*asset.height/r.height)};
 };
 const inside=(x,y,box)=>x>=box.x&&x<box.x+box.width&&y>=box.y&&y<box.y+box.height;
 const entire={x:0,y:0,width:asset.width,height:asset.height};
 const redraw=()=>{
  if(!pixelEditor)return;
  renderBitmap(canvas,asset,pixelEditor.bits.join(''),editorCanvasBackground);
  const selection=pixelEditor.selection;
  const edge=canvas.nextElementSibling;
  edge.hidden=!selection;
  if(selection) Object.assign(edge.style,{
   left:selection.x/asset.width*100+'%',top:selection.y/asset.height*100+'%',
   width:selection.width/asset.width*100+'%',height:selection.height/asset.height*100+'%'
  });
  $('#pixel-undo').disabled=!pixelEditor.undo.length;$('#pixel-redo').disabled=!pixelEditor.redo.length;
  $('#pixel-image-zoom').max=Math.max(3200,cover(),Math.round(pixelEditor.imageZoom*100));
  $('#pixel-image-zoom').value=Math.round(pixelEditor.imageZoom*100);
  $('#pixel-image-zoom-value').value=$('#pixel-image-zoom').value+'%';
  $('#pixel-image-angle').value=pixelEditor.angle;
  $('#pixel-image-angle-value').value=pixelEditor.angle+'°';
  for(const [i,id] of ['contrast','threshold'].entries()){
   const input=$('#'+id);input.value=pixelEditor.tone[i];input.previousElementSibling.value=input.value;
  }
  $('#import-invert').checked=pixelEditor.tone[2];
 };
 const cover=()=>fillPercent(pixelEditor.imported?.width||asset.width,pixelEditor.imported?.height||asset.height,asset.width,asset.height,pixelEditor.angle);
 const snapshot=()=>({bits:pixelEditor.bits.join(''),imported:pixelEditor.imported,tone:[...pixelEditor.tone],imageZoom:pixelEditor.imageZoom,angle:pixelEditor.angle,zoomSource:pixelEditor.zoomSource,offsetX:pixelEditor.offsetX,offsetY:pixelEditor.offsetY,selection:pixelEditor.selection&&{...pixelEditor.selection}});
 const push=()=>{pixelEditor.undo.push(snapshot());if(pixelEditor.undo.length>80)pixelEditor.undo.shift();pixelEditor.redo=[];};
 const resetZoom=()=>{pixelEditor.imported=null;pixelEditor.zoomSource=null;pixelEditor.imageZoom=1;pixelEditor.angle=0;pixelEditor.offsetX=0;pixelEditor.offsetY=0;};
 const change=fn=>{push();fn();resetZoom();redraw();};
 const editRegion=fn=>{
  const box=pixelEditor.selection||entire;
  const region=Array.from({length:box.width*box.height},(_,i)=>pixelEditor.bits[(box.y+Math.floor(i/box.width))*asset.width+box.x+i%box.width]);
  const result=fn(region,box.width,box.height);
  result.forEach((value,i)=>{pixelEditor.bits[(box.y+Math.floor(i/box.width))*asset.width+box.x+i%box.width]=value;});
 };
 const paint=event=>{
  const point=position(event),from=previousPoint||point;
  const steps=Math.max(Math.abs(point.x-from.x),Math.abs(point.y-from.y),1);
  const size=pixelEditor.brushSize,half=Math.floor(size/2),limit=pixelEditor.selection||entire;
  for(let step=0;step<=steps;step++){
   const cx=Math.round(from.x+(point.x-from.x)*step/steps),cy=Math.round(from.y+(point.y-from.y)*step/steps);
   for(let y=cy-half;y<cy-half+size;y++)for(let x=cx-half;x<cx-half+size;x++)
    if(inside(x,y,entire)&&inside(x,y,limit))pixelEditor.bits[y*asset.width+x]=event.buttons===2?'1':'0';
  }
  previousPoint=point;redraw();
 };
 canvas.addEventListener('contextmenu',event=>event.preventDefault());
 canvas.addEventListener('auxclick',event=>{if(event.button===1)event.preventDefault();});
 canvas.addEventListener('pointerdown',event=>{
  if(!event.isPrimary||![0,1,2].includes(event.button)||pixelEditor.drawing||pan)return;
  event.preventDefault();canvas.setPointerCapture(event.pointerId);
  const grabSelection=event.button===0&&pixelEditor.tool==='select'&&pixelEditor.selection&&inside(position(event).x,position(event).y,pixelEditor.selection);
  if(event.button===1||grabSelection||(event.button===0&&pixelEditor.tool==='move')){
   if(!pixelEditor.zoomSource)pixelEditor.zoomSource=[...pixelEditor.bits];
   pan={start:position(event),x:pixelEditor.offsetX,y:pixelEditor.offsetY,
    bits:[...pixelEditor.bits],selection:pixelEditor.selection?{...pixelEditor.selection}:null};
   pan.moved=false;canvas.style.cursor='grabbing';
   return;
  }
  pixelEditor.drawing=true;
  if(pixelEditor.tool==='select'&&event.button===0){
   strokeStart=position(event);pixelEditor.selection=null;redraw();
  }else{push();resetZoom();previousPoint=null;paint(event);}
 });
 canvas.addEventListener('pointermove',event=>{
  if(pan){
   const point=position(event),dx=point.x-pan.start.x,dy=point.y-pan.start.y;
   if(!pan.moved){if(!dx&&!dy)return;push();pan.moved=true;}
   if(pan.selection){
    const box=pan.selection,result=[...pan.bits];
    for(let y=box.y;y<box.y+box.height;y++)for(let x=box.x;x<box.x+box.width;x++)result[y*asset.width+x]='1';
    for(let y=box.y;y<box.y+box.height;y++)for(let x=box.x;x<box.x+box.width;x++)
     if(inside(x+dx,y+dy,entire))result[(y+dy)*asset.width+x+dx]=pan.bits[y*asset.width+x];
    pixelEditor.bits=result;
    const x=Math.max(0,box.x+dx),y=Math.max(0,box.y+dy);
    const width=Math.min(asset.width,box.x+dx+box.width)-x,height=Math.min(asset.height,box.y+dy+box.height)-y;
    pixelEditor.selection=width>0&&height>0?{x,y,width,height}:null;
   }else{
    pixelEditor.offsetX=pan.x+dx;pixelEditor.offsetY=pan.y+dy;
    updatePixelGeometry();
   }
   redraw();return;
  }
  if(!pixelEditor.drawing){
   const point=position(event);
   canvas.style.cursor=pixelEditor.tool==='move'?'grab':pixelEditor.tool==='select'&&pixelEditor.selection&&inside(point.x,point.y,pixelEditor.selection)?'move':'crosshair';
   return;
  }
  if(strokeStart){
   const point=position(event);
   const x=Math.max(0,Math.min(strokeStart.x,point.x)),y=Math.max(0,Math.min(strokeStart.y,point.y));
   pixelEditor.selection={x,y,width:Math.min(asset.width-1,Math.max(strokeStart.x,point.x))-x+1,height:Math.min(asset.height-1,Math.max(strokeStart.y,point.y))-y+1};
   redraw();
  }else paint(event);
 });
 for(const name of ['pointerup','pointercancel'])canvas.addEventListener(name,event=>{
  if(pan?.selection)resetZoom();
  pan=null;strokeStart=null;previousPoint=null;pixelEditor.drawing=false;
  canvas.style.cursor=pixelEditor.tool==='move'?'grab':'crosshair';
  if(canvas.hasPointerCapture(event.pointerId))canvas.releasePointerCapture(event.pointerId);
 });
 const selectTool=$('[data-tool="select"]'),moveTool=$('#move-artwork');
 const setTool=tool=>{
  pixelEditor.tool=tool;pixelEditor.selection=null;
  selectTool.classList.toggle('active',tool==='select');
  selectTool.setAttribute('aria-pressed',String(tool==='select'));
  moveTool.setAttribute('aria-pressed',String(tool==='move'));
  canvas.style.cursor=tool==='move'?'grab':'crosshair';redraw();
 };
 const deselect=()=>setTool('0');
 pixelEditor.deselect=deselect;
 selectTool.setAttribute('aria-pressed','false');
 action(selectTool,()=>setTool(pixelEditor.tool==='select'?'0':'select'));
 action(moveTool,()=>setTool(pixelEditor.tool==='move'?'0':'move'));
 $('#dialog-content').onpointerdown=event=>{
  if(dialogKind==='pixels'&&pixelEditor.tool==='select'&&!event.target.closest('canvas,button,input,select,label'))deselect();
 };
 $('#pixel-brush-size').onchange=event=>{brushSize=pixelEditor.brushSize=Number(event.target.value);};
 function updatePixelGeometry(){
  if(pixelEditor.imported instanceof ImageBitmap){
   const e=pixelEditor;
   const grey=fittedImageLuminance(e.imported,asset.width,asset.height,e.imageZoom,e.angle,e.offsetX,e.offsetY);
   e.bits=Array.from(grey,toneConverter('',$('#import-invert').checked));
  }else{
   pixelEditor.bits=transformFrame(pixelEditor.zoomSource,asset.width,asset.height,pixelEditor.imageZoom,pixelEditor.angle,'1',pixelEditor.offsetX,pixelEditor.offsetY);
  }
 }
 action($('#pixel-image-fill'),()=>{
  push();
  pixelEditor.zoomSource??=[...pixelEditor.bits];
  pixelEditor.imageZoom=cover()/100;
  updatePixelGeometry();redraw();
 });
 const restoreHistory=(from,to)=>{
  if(!from.length)return;
  to.push(snapshot());
  const previous=from.pop();
  Object.assign(pixelEditor,previous,{bits:[...previous.bits]});redraw();
 };
 action($('#pixel-undo'),()=>restoreHistory(pixelEditor.undo,pixelEditor.redo));
 action($('#pixel-redo'),()=>restoreHistory(pixelEditor.redo,pixelEditor.undo));
 canvas.addEventListener('wheel',event=>{
  event.preventDefault();
  if(pixelEditor.drawing||pan)return;
  const delta=event.deltaY*(event.deltaMode===1?16:event.deltaMode===2?canvas.clientHeight:1);
  if(!delta)return;
  if(!pixelEditor.zoomSource)pixelEditor.zoomSource=[...pixelEditor.bits];
  push();
  pixelEditor.imageZoom=Math.max(.25,Math.min(Number($('#pixel-image-zoom').max)/100,pixelEditor.imageZoom*Math.exp(-delta*.002)));
  updatePixelGeometry();
  redraw();
 },{passive:false});
 for(const input of [$('#pixel-image-zoom'),$('#pixel-image-angle')]){
  let editing=false;
  input.oninput=()=>{
   if(!editing){push();editing=true;}
   if(!pixelEditor.zoomSource)pixelEditor.zoomSource=[...pixelEditor.bits];
   pixelEditor.imageZoom=Number($('#pixel-image-zoom').value)/100;
   pixelEditor.angle=Number($('#pixel-image-angle').value);
   updatePixelGeometry();
   redraw();
  };
  input.onchange=()=>{editing=false;};
 }
 action($('#pixel-invert'),()=>change(()=>editRegion(values=>values.map(v=>v==='1'?'0':'1'))));
 action($('#pixel-clear'),()=>change(()=>editRegion(values=>values.fill('1'))));action($('#pixel-original'),()=>change(()=>pixelEditor.bits=[...asset.pixels]));
 let applied=false;
 pixelEditor.apply=()=>{
  const updated=pixelEditor.bits.join('');
  if(id==='shuffle')project.shuffleIcon=updated;
  else if(id<0||id>=245)setFrame(id,updated);
  else if(updated===asset.pixels)delete project.assets[id];
  else project.assets[id]=updated;
  if(returnSection==='menus'){
   const preview={...asset,pixels:updated};
   renderIcon($('#selected-menu-icon'),preview);
   renderIcon($(`[data-menu-preview="${menuSelected}"]`),preview);
  }
  applied=true;
  changed();
 };
 action($('#pixel-cancel'),()=>returnToFrames?returnToFrames(applied):$('#dialog').close());
 action($('#pixel-save'),()=>{
  pixelEditor.apply();
  if(returnToFrames){returnToFrames(true);return;}
  $('#dialog').close();choose(returnSection,returnTab);
  toast('Artwork applied to this project. Generate firmware to include it.');
 });
 action($('#pixel-import'),()=>$('#image-file').click());
 action($('#pixel-export'),()=>{const out=document.createElement('canvas');out.width=asset.width;out.height=asset.height;const ctx=out.getContext('2d');ctx.fillStyle='#000';ctx.fillRect(0,0,out.width,out.height);ctx.fillStyle='#fff';pixelEditor.bits.forEach((v,i)=>{if(v==='0')ctx.fillRect(i%out.width,Math.floor(i/out.width),1,1);});out.toBlob(blob=>downloadBlob(blob,`echo-bitmap-${String(id).padStart(3,'0')}.png`));});
 pixelEditor.redraw=redraw;pixelEditor.push=push;pixelEditor.updateGeometry=updatePixelGeometry;
 let adjustingTone=false;
 bindToneControls(()=>{
  if(!adjustingTone)push();
  pixelEditor.tone=[Number($('#contrast').value),Number($('#threshold').value),$('#import-invert').checked];
  if(!pixelEditor.imported)pixelEditor.imported=Uint8Array.from(pixelEditor.zoomSource||pixelEditor.bits,bit=>bit==='0'?255:0);
  adjustingTone=true;
  convertImport();
 },()=>{adjustingTone=false;});
 $('#import-invert').addEventListener('change',()=>{
  push();
  pixelEditor.tone[2]=$('#import-invert').checked;
  if(pixelEditor.imported)convertImport();
  else {pixelEditor.bits=pixelEditor.bits.map(value=>value==='0'?'1':'0');resetZoom();redraw();}
 });redraw();
}
document.addEventListener('keydown',event=>{
 if(!$('#dialog').open)return;
 if(dialogKind==='frames'){frameKeys?.(event);return;}
 if(dialogKind!=='pixels'||event.altKey)return;
 const key=event.key.toLowerCase(),command=event.ctrlKey||event.metaKey;
 if(event.target.matches('input,select,textarea')&&!command)return;
 let control;
 if((command&&key==='d')||(key==='escape'&&pixelEditor.selection)){event.preventDefault();pixelEditor.deselect();return;}
 if(command)control=({z:event.shiftKey?'#pixel-redo':'#pixel-undo',y:'#pixel-redo'})[key];
 else control=({m:'[data-tool="select"]',delete:'#pixel-clear'})[key];
 if(control){event.preventDefault();$(control).click();}
});
$('#image-file').addEventListener('change',async event=>{
 const editor=pixelEditor;
 try {
  const file=event.target.files[0];if(!file||!editor)return;
  if(file.size>20*1024*1024)throw new Error('Choose an image under 20 MB.');
  const image=await createImageBitmap(file);
  if(editor!==pixelEditor||dialogKind!=='pixels'){image.close();return;}
  editor.push();
  editor.imported=image;
  Object.assign(editor,{zoomSource:null,imageZoom:1,angle:0,offsetX:0,offsetY:0,selection:null});
  convertImport();
 }catch(error){toast(error.message);}finally{event.target.value='';}
});
function convertImport() {
 const editor=pixelEditor,{width:w,height:h}=editor.asset;
 if(editor.imported instanceof ImageBitmap){editor.updateGeometry();editor.redraw();return;}
 editor.zoomSource=Array.from(editor.imported,toneConverter('',$('#import-invert').checked));
 editor.bits=transformFrame(editor.zoomSource,w,h,editor.imageZoom,editor.angle,'1',editor.offsetX,editor.offsetY);
 editor.redraw();
}

function showBuild() {
 if(!currentJob){modal('build','Your next firmware starts here','COMPILE + TEST','<p>Select functions and edit artwork, then generate. SNOWYDAY checks the official source, builds your choices and tests the resulting firmware before enabling upload.</p>', '<button class="button primary" id="build-from-dialog">Generate firmware</button>');action($('#build-from-dialog'),generate);return;}
 const ready=currentJob.status==='ready',failed=currentJob.status==='failed',stale=ready&&revision!==buildRevision;
 const manifest=currentJob.manifest;
 const paired=manifest?.externalBoot?'?paired=1':'';
 const buildNote=paired?(desktopHost?'Either download saves both files together in Downloads. ':'')+'Keep NANOV300.IMG and SNOWBOOT.BIN together on internal storage. USB upload copies both. Leave SNOWBOOT.BIN on the player for future starts.':'The ordering date controls which image the player accepts. The Information screen keeps the base firmware version.';
 modal('build',ready?'Ready for your ECHO NANO':failed?'Build stopped':'Generating your firmware','COMPILE + TEST',`<div class="build-result ${failed?'failed':''}">${escape(currentJob.message)}${ready?`<small>${stale?'Project changed since this build. Recompile before uploading.':'Emulator and file checks passed. Untested on hardware.'} Available until you close SNOWYDAY.</small>`:''}</div><div class="build-progress"><div style="width:${currentJob.progress}%"></div></div>${ready?`<div class="build-detail">${manifest.size.toLocaleString()} bytes · ${manifest.assets.length+' edited bitmaps / UAC '+escape(manifest.uacLocation||'USB DAC')+(manifest.gaplessPlayback?' / Gapless included':'')}<br>Updater ordering date: ${manifest.updaterDate}<br>SHA-256: ${manifest.sha256}</div><div class="notice">${buildNote}</div><div class="downloads"><a href="/download/${currentJob.id}/${manifest.filename||'NANOV300.IMG'}${paired}" download>Download ${manifest.filename||'firmware image'}</a>${manifest.externalBoot?`<a href="/download/${currentJob.id}/SNOWBOOT.BIN?paired=1" download>SNOWBOOT.BIN · ${manifest.externalBoot.frames.toLocaleString()} frames</a>`:''}<button class="text-button" id="read-manifest">Build manifest</button><button class="text-button" id="read-tests">Test results</button></div>`:'<p>Original firmware and previous builds remain intact.</p>'}`,ready?`<button class="button" id="recompile">Recompile</button><button class="button primary" id="build-upload" ${stale?'disabled':''}>Select USB device</button>`:failed?'<button class="button primary" id="recompile">Recompile</button>':'');
 action($('#build-upload'),openUpload);action($('#recompile'),generate);action($('#read-manifest'),()=>readBuildDocument('manifest.json','BUILD MANIFEST'));action($('#read-tests'),()=>readBuildDocument('TEST-RESULTS.txt','TEST RESULTS'));
}
async function readBuildDocument(file,title) {
 const job=currentJob.id;
 const response=await fetch(`/download/${job}/${file}`);
 if(!response.ok)throw new Error('Could not read build document.');
 const text=await response.text();
 modal('build-document',title,'LATEST COMPILED FIRMWARE',`<pre class="build-document" tabindex="0">${escape(text)}</pre>`,'<button class="button" id="back-to-build">Back to firmware</button>');
 action($('#back-to-build'),showBuild);
}
async function generate() {
 if(busy||!checkShutdown())return;
 busy=true;$('#generate').disabled=true;$('#upload').disabled=true;const snapshot=revision;
 try {
  const job=await api('/api/build',project);currentJob={id:job.id,status:'building',message:'Checking official firmware',progress:5};showBuild();
  const poll=async()=>{
   try {currentJob=await api(`/api/jobs/${job.id}`);if(currentJob.status!=='building')buildRevision=snapshot;if(dialogKind==='build'&&$('#dialog').open)showBuild();
    if(currentJob.status==='building'){setTimeout(poll,900);return;}
    busy=false;$('#generate').disabled=false;$('#generate').innerHTML='Firmware <span class="compile-caption">Latest build</span>';buildRevision=snapshot;renderGenerateLabel();$('#upload').disabled=currentJob.status!=='ready'||revision!==snapshot;
    if(currentJob.status==='ready')toast(revision===snapshot?'Firmware generated and tested.':'Build finished. Newer edits need another generation.');
   } catch(error){busy=false;$('#generate').disabled=false;toast(error.message);}
  };setTimeout(poll,500);
 }catch(error){busy=false;$('#generate').disabled=false;toast(error.message);}
}
action($('#generate'),()=>currentJob&&revision===buildRevision?showBuild():generate());
async function scanDevices() {

 const {devices}=await api('/api/devices');return devices;
}

async function openUpload() {
 if(!currentJob||currentJob.status!=='ready'||revision!==buildRevision){toast('Generate the current project before uploading.');return;}
 const previous=dialogKind==='upload'&&$('#dialog').open?$('#usb-volume')?.value:null;
 modal('upload','Send to your player','USB DATA TRANSFER','<p>Scanning connected USB storage…</p>');
 const scanning=$('#dialog-content .modal-body');
 const devices=await scanDevices();
 if(!scanning.isConnected||dialogKind!=='upload'||!$('#dialog').open)return;
 const matches=devices.filter(d=>d.nanoInternal);
 const preferred=devices.find(d=>d.id===previous)??(matches.length===1?matches[0]:null);
 modal('upload','Send to your player','USB DATA TRANSFER',devices.length?`<p>Select the ECHO NANO’s internal storage. USB storage names are not enough to prove which drive belongs to the player.</p><label class="field-label" for="usb-volume">Connected USB storage</label><select id="usb-volume">${preferred?'':'<option value="">Choose internal player storage…</option>'}${devices.map(d=>`<option value="${d.id}"${d===preferred?' selected':''}>${escape(d.drive+' '+d.label+' · '+d.model)} · ${(d.size/1024/1024).toFixed(0)} MB</option>`).join('')}</select><label class="check-label"><input id="confirm-device" type="checkbox"><span>This is my ECHO NANO’s internal storage, and I have removed its TF card.</span></label><p class="notice">Upload copies ${currentJob.manifest.externalBoot?'SNOWBOOT.BIN and NANOV300.IMG':currentJob.manifest.filename||'NANOV300.IMG'} and verifies the copied bytes. Afterward, safely eject, disconnect and restart the player to install. An existing image is backed up locally before replacement.</p>`:'<div class="empty-state">No mounted USB data storage found.<br>Connect your ECHO NANO using a data cable and enable storage mode.</div>',`<button class="button" id="rescan-usb">Scan again</button>${devices.length?'<button class="button primary" id="confirm-upload" disabled>Upload firmware</button>':''}`);
 action($('#rescan-usb'),openUpload);
 const update=()=>{$('#confirm-upload').disabled=!$('#usb-volume').value||!$('#confirm-device').checked;};
 $('#usb-volume')?.addEventListener('change',()=>{$('#confirm-device').checked=false;update();});
 $('#confirm-device')?.addEventListener('change',update);
 action($('#confirm-upload'),async()=>{const button=$('#confirm-upload');button.disabled=true;button.textContent='Copying + verifying…';try{const result=await api('/api/upload',{job:currentJob.id,volume:$('#usb-volume').value,acknowledged:$('#confirm-device').checked,project});modal('uploaded','Upload verified','USB TRANSFER COMPLETE',`<div class="build-result">${escape(result.message)}</div>`);}catch(error){button.disabled=false;button.textContent='Upload firmware';throw error;}});
}
action($('#upload'),openUpload);

const libraryFeatures=['NOW PLAYING','ALL SONGS','ARTISTS','ALBUMS','GENRES','FOLDER NAVIGATION','M3U PLAYLIST','MEDIA LIBRARY REFRESH','ALBUM ARTISTS','RECENT ALBUMS'];
const menuDefinitions=[
 {name:'FILE BROWSER',features:['C: FLASH','D: TF CARD']},
 {name:'MEDIA LIBRARY',features:libraryFeatures},
 {name:'MUSIC PLAYBACK',features:libraryFeatures},
 {name:'MUSIC SETTINGS',features:['LOOP SETTING','EQUALIZER','FILTER','CHANNEL BALANCE','VOLUME LIMIT','GAIN ADJUSTMENT','GAPLESS PLAYBACK']},
 {name:'SYSTEM SETTINGS',features:['SCREEN SETTINGS','SHUTDOWN SETTINGS','UAC CHARGING MODE','LANGUAGE','INFORMATION','MUSIC SUPPORT','RESET ALL SETTINGS','FORMAT DISK','FORMAT TF CARD']},
 {name:'SHUFFLE',features:[]}
];
const defaultMenus=()=>menuDefinitions.map((m,i)=>({enabled:i!==5,features:m.features.map(()=>true)}));
const defaultBindings={"select": {"menu": {"press": "SELECT", "double": "NONE", "hold": "BACK"}, "playback": {"press": "PLAY / PAUSE", "double": "REPEAT MODE", "hold": "BACK"}, "scroll": {"press": "SELECT", "double": "NONE", "hold": "BACK"}, "confirm": {"press": "CONFIRM", "double": "NONE", "hold": "BACK"}}, "knob": {"menu": {"counterclockwise": "DEFAULT", "clockwise": "DEFAULT"}, "playback": {"counterclockwise": "PREVIOUS TRACK", "clockwise": "NEXT TRACK"}, "scroll": {"counterclockwise": "DEFAULT", "clockwise": "DEFAULT"}, "confirm": {"counterclockwise": "DEFAULT", "clockwise": "DEFAULT"}}, "rocker": {"menu": {"up_press": "DEFAULT", "up_double": "NONE", "up_hold": "DEFAULT", "down_press": "DEFAULT", "down_double": "NONE", "down_hold": "DEFAULT"}, "playback": {"up_press": "VOLUME +", "up_double": "NONE", "up_hold": "VOLUME +", "down_press": "VOLUME \u2212", "down_double": "ADD TO FAVORITE", "down_hold": "VOLUME \u2212"}, "scroll": {"up_press": "DEFAULT", "up_double": "NONE", "up_hold": "DEFAULT", "down_press": "DEFAULT", "down_double": "NONE", "down_hold": "DEFAULT"}, "confirm": {"up_press": "DEFAULT", "up_double": "NONE", "up_hold": "DEFAULT", "down_press": "DEFAULT", "down_double": "NONE", "down_hold": "DEFAULT"}}};
let menuSelected=0,environment='playback';
function linkedFunction(menu,row){
 return Object.keys(menuFunctions).find(key=>menuFunctions[key].menu===menu&&menuFunctions[key].row===row);
}
function config(){
 const fresh=!project.configuration;
 const c=project.configuration??=( {menus:defaultMenus(),bindings:clone(defaultBindings)} );
 if(c.menus.length===5)c.menus.push({enabled:false,features:[]});
 c.order??=c.menus.map((_,i)=>i);
 if(c.order.length===5)c.order.push(5);
 for(const {features} of c.menus.slice(1,3))if(features.length===8)features.push(features[2],false);
 if(!c.bindings.select){const old=c.bindings;c.bindings=clone(defaultBindings);for(const e of ['menu','playback'])if(old[e])c.bindings.select[e]=old[e];}
 for(const [key,{menu,row}] of Object.entries(menuFunctions)){
  const m=c.menus[menu];
  project[key]??=!!(row!==undefined&&!fresh&&m.enabled&&m.features[row]);
  if(row!==undefined)m.features[row]=project[key];
  if(project[key])m.enabled=true;
 }
 return c;
}
const behaviorOptions=["DEFAULT", "SELECT", "CONFIRM", "BACK", "NONE", "PLAY / PAUSE", "REPEAT MODE", "PREVIOUS TRACK", "NEXT TRACK", "VOLUME +", "VOLUME \u2212", "PREVIOUS ITEM", "NEXT ITEM", "DECREASE", "INCREASE", "PREVIOUS OPTION", "NEXT OPTION"];
const screenAction='SCREEN ON / OFF';
const powerActions=action=>Object.fromEntries(Object.keys(defaultBindings.select).map(env=>[env,action]));
const shutdownKeys={knob:'KNOB',select:'SELECT BUTTON',left:'VOLUME −',right:'VOLUME +',none:'UNASSIGNED'};
const shutdownHolds={select:['select','hold'],left:['rocker','down_hold'],right:['rocker','up_hold']};
const defaultShutdown=()=>({key:'knob',safeguard:true,hold:powerActions('NONE')});
const shutdownControl=()=>project.shutdownControl??=defaultShutdown();
// Only keep consent for this loaded assignment. Opening another project or
// changing the shutdown button replaces the object and requires fresh consent.
let confirmedShutdown=null;
function shutdownSettings(){
 const {key,safeguard}=shutdownControl();
 const options=Object.entries(shutdownKeys).map(([id,name])=>
  `<option value="${id}" ${key===id?'selected':''}>${name}</option>`).join('');
 const invalid=project.features.controls&&key==='none';
 return `<fieldset class="environment-controls shutdown-settings" ${project.features.controls?'':'disabled'}>
   <legend>SHUTDOWN</legend>
   <label class="binding"><span>HOLD</span><select id="shutdown-key" aria-label="Hold to shut down" aria-invalid="${invalid}">${options}</select></label>
   ${invalid?'<p role="alert">ASSIGN A SHUTDOWN BUTTON TO GENERATE FIRMWARE.</p>':''}
   ${Object.hasOwn(shutdownHolds,key)?`<div class="setting-row"><div><strong>SHUTDOWN SAFEGUARD</strong><small>KNOB BACKUP</small></div>
     <button id="shutdown-safeguard" class="toggle" role="switch" aria-label="Shutdown safeguard" aria-checked="${safeguard}"></button></div>`:''}
  </fieldset>`;
}
function setSafeguard(enabled){
 const control=shutdownControl();
 control.safeguard=enabled;
 confirmedShutdown=enabled?null:control;
 changed();renderInspector();
 const toggle=$('#shutdown-safeguard');
 toggle.classList.add(enabled?'turning-on':'turning-off');
 toggle.focus({preventScroll:true});
}
function warnSafeguard(build=false){
 const control=shutdownControl();
 const key=control.key==='select'?'SELECT':shutdownKeys[control.key];
 modal('safeguard',build?'Shutdown safeguard is off':'Disable shutdown safeguard?','POWER BUTTON',
  `<div class="shutdown-warning">IF ${key} FAILS, YOU MAY BE UNABLE TO SHUT DOWN.</div>`,
  `<button class="button" id="keep-safeguard">${build?'CANCEL':'KEEP ENABLED'}</button>
   <button class="button" id="disable-safeguard">${build?'GENERATE ANYWAY':'DISABLE SAFEGUARD'}</button>`);
 $('#keep-safeguard').focus();
 action($('#keep-safeguard'),()=>$('#dialog').close());
 action($('#disable-safeguard'),()=>{
  $('#dialog').close();
  if(control!==project.shutdownControl)return;
  if(!build)return setSafeguard(false);
  confirmedShutdown=control;
  return generate();
 });
}
function checkShutdown(){
 if(dualPowerTest||!project.features.controls)return true;
 const control=shutdownControl();
 if(control.key!=='knob'&&!Object.hasOwn(shutdownHolds,control.key)){
  $('#upload').disabled=true;
  modal('shutdown-missing','Assign a shutdown button','BUILD STOPPED',
   '<div class="shutdown-warning">CHOOSE THE KNOB, SELECT BUTTON OR A VOLUME BUTTON BEFORE GENERATING FIRMWARE.</div>',
   '<button class="button primary" id="assign-shutdown">ASSIGN SHUTDOWN</button>');
  action($('#assign-shutdown'),()=>{
   $('#dialog').close();choose('power');$('#shutdown-key').focus();
  });
  return false;
 }
 if(!control.safeguard&&control!==confirmedShutdown){
  warnSafeguard(true);
  return false;
 }
 return true;
}
const powerKeys={none:'KNOB ONLY',select:'SELECT BUTTON',left:'LEFT VOLUME',right:'RIGHT VOLUME'};
function powerButtonSettings(){
 const options=Object.entries(powerKeys).map(([key,name])=>
  `<option value="${key}" ${project.powerControls.key===key?'selected':''}>${name}</option>`).join('');
 return `<fieldset class="environment-controls power-settings" ${project.features.controls?'':'disabled'}>
  <legend>POWER ON / OFF</legend>
  <label class="binding"><span>EXTRA BUTTON<br>HOLD 3 S</span><select id="power-key" aria-label="Extra power button">${options}</select></label>
  <p>HOLD THE KNOB FOR 1 S TO POWER OFF. STARTUP WITH AN EXTRA BUTTON DEPENDS ON THE HARDWARE.</p>
 </fieldset>`;
}
function assignmentsFor(control){
 if(control==='power'){
  if(powerControls)return project.powerControls.bindings[environment];
  const row={press:project.powerPress?.[environment]??screenAction,
             double:project.powerDouble?.[environment]??'NONE'};
  const shutdown=shutdownControl();
  if(Object.hasOwn(shutdownHolds,shutdown.key))row.hold=shutdown.hold[environment];
  return row;
 }
 const row={...config().bindings[control][environment]};
 if(powerControls)for(const gesture of Object.keys(row)){
  if(project.powerControls.screen.includes(`${control}.${environment}.${gesture}`))row[gesture]=screenAction;
 }
 return row;
}
function setAssignment(gesture,value){
 if(selected==='power'){
  if(powerControls)project.powerControls.bindings[environment][gesture]=value;
  else if(gesture==='press')(project.powerPress??=powerActions(screenAction))[environment]=value;
  else if(gesture==='double')(project.powerDouble??=powerActions('NONE'))[environment]=value;
  else if(gesture==='hold')shutdownControl().hold[environment]=value;
  return;
 }
 if(powerControls){
  const path=`${selected}.${environment}.${gesture}`,p=project.powerControls;
  p.screen=p.screen.filter(s=>s!==path);
  if(value===screenAction){p.screen.push(path);return;}
 }
 config().bindings[selected][environment][gesture]=value;
}
function renderButtonLabels(){
 const screenLabel=project.screensaver?'SCREENSAVER':'SCREEN ON / OFF';
 const label=(value,fallback)=>value===screenAction?screenLabel:value==='DEFAULT'?fallback:value;
 const power=project.features.controls&&(powerControls||!dualPowerTest)?assignmentsFor('power').press:screenAction;
 $('.power-label span').textContent=label(power,screenLabel);
 if(!project.features.controls){
  $('.select-label span').textContent='ORIGINAL ACTION';
  $('.rocker-label span').textContent='Previous / next track';
  $('.knob-label span').textContent='ORIGINAL ACTION';
  return;
 }
 const select=assignmentsFor('select');
 $('.select-label span').textContent=label(select.press,defaultBindings.select[environment].press);
 const rocker=assignmentsFor('rocker');
 const playback=environment==='playback';
 function pair(a,b,x,y,summary){
  const left=label(a,x),right=label(b,y);
  return left===x&&right===y?summary:left===right?left:`${left} / ${right}`;
 }
 const navigation=['PREVIOUS OPTION','NEXT OPTION','PREVIOUS / NEXT'];
 $('.rocker-label span').textContent=pair(rocker.down_press,rocker.up_press,...(playback?['VOLUME −','VOLUME +','VOLUME − / +']:navigation));
 if(!powerControls){
  $('.knob-label span').textContent='Previous / next track';
  return;
 }
 const knob=assignmentsFor('knob');
 $('.knob-label span').textContent=pair(knob.counterclockwise,knob.clockwise,...(playback?['PREVIOUS TRACK','NEXT TRACK','PREVIOUS / NEXT TRACK']:navigation));
}
function environmentControls(){
 // Older Menu Scroll projects used ITEM for entering and leaving a level.
 const menuAction=v=>environment==='scroll'
  ?({'NEXT ITEM':'SELECT','PREVIOUS ITEM':'BACK'}[v]??v)
  :v.replace(/ (ITEM|OPTION)$/,environment==='confirm'?' OPTION':' ITEM');
 const options=behaviorOptions.filter(v=>menuAction(v)===v).map(v=>selected==='power'&&!powerControls&&v==='DEFAULT'?screenAction:v);
 if(environment==='playback')options.push('ADD TO FAVORITE');
 if(powerControls||selected==='select'||selected==='rocker')options.push(screenAction);
 function label(v,g){
  if(environment==='scroll'){
   if(v==='DEFAULT'&&selected==='rocker'){
    if(g==='up_press')return 'DEFAULT · DOWN';
    if(g==='down_press')return 'DEFAULT · UP';
    return v;
   }
  }
  if(v!=='DEFAULT'||environment==='playback'||selected!=='rocker'||g.endsWith('_double'))return v;
  return g.startsWith('up_')?'DEFAULT · NEXT':'DEFAULT · PREVIOUS';
 }
 const assignments=assignmentsFor(selected);
 const names={menu:'MAIN MENU',playback:'PLAYBACK',scroll:'MENU SCROLL',confirm:'YES / NO'};
 const gestures={press:'PRESS',double:'DOUBLE PRESS',hold:'HOLD',counterclockwise:'TURN LEFT',clockwise:'TURN RIGHT',up_press:'VOLUME + / PRESS',up_double:'VOLUME + / DOUBLE',up_hold:'VOLUME + / HOLD',down_press:'VOLUME − / PRESS',down_double:'VOLUME − / DOUBLE',down_hold:'VOLUME − / HOLD'};
 if(powerControls&&selected==='power')gestures.hold='HOLD · 0.4–1 S';
 const tabs=Object.entries(names).map(([e,name])=>`<button data-environment="${e}" aria-pressed="${environment===e}">${name}</button>`).join('');
 const reserved=!dualPowerTest&&shutdownHolds[shutdownControl().key];
 const rows=Object.entries(assignments).map(([g,value])=>{
  if(reserved&&selected===reserved[0]&&g===reserved[1]){
   return `<label class="binding"><span>${gestures[g]}</span><select disabled data-binding="${g}" aria-label="Reserved for shutdown" title="CHANGE THE SHUTDOWN BUTTON UNDER POWER"><option value="SHUTDOWN">SHUTDOWN</option></select></label>`;
  }
  const choices=options.map(v=>`<option value="${v}" ${menuAction(value)===v?'selected':''}>${label(v,g)}</option>`).join('');
  return `<label class="binding"><span>${gestures[g]}</span><select data-binding="${g}" aria-label="${g} action">${choices}</select></label>`;
 }).join('');
 const artwork=selected==='power'?'<button class="button" id="power-art">CHANGE SHUTDOWN ARTWORK</button>':'';
 const disabled=project.features.controls?'':'disabled';
 return `<fieldset class="environment-controls" ${disabled}>
   <legend class="section-label">ENVIRONMENT</legend>
   <div class="environment-tabs">${tabs}</div>
  </fieldset>
  <fieldset class="environment-controls key-actions" ${disabled}>
   <legend class="section-label">KEY ACTIONS</legend>
   ${rows}
  </fieldset>${artwork}<button class="text-button" id="restore-bindings">RESTORE DEFAULT ASSIGNMENTS</button>`;
}
function renderIcon(canvas,asset){const bits=artworkBits(asset);let x0=asset.width,y0=asset.height,x1=-1,y1=-1;for(let i=0;i<bits.length;i++)if(bits[i]==='0'){const x=i%asset.width,y=Math.floor(i/asset.width);x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y);}canvas.width=Math.max(1,x1-x0+1);canvas.height=Math.max(1,y1-y0+1);const ctx=canvas.getContext('2d');ctx.clearRect(0,0,canvas.width,canvas.height);ctx.fillStyle='#eee';if(x1<0)return;for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++)if(bits[y*asset.width+x]==='0')ctx.fillRect(x-x0,y-y0,1,1);}
function homeMenu(c){
 return c.home??(c.menus[2].enabled?2:c.order.find(i=>c.menus[i].enabled));
}
function menuInspector(){
 const menus=config();
 if(!menus.menus[menuSelected]?.enabled)menuSelected=menus.home??menus.order.find(i=>menus.menus[i].enabled);
 const m=menuDefinitions[menuSelected],c=menus.menus[menuSelected];
 const rows=m.features.map((label,i)=>{
  const key=linkedFunction(menuSelected,i);
  return `<label class="menu-feature"><input type="checkbox" data-menu-feature="${i}" ${key?'data-linked-function="'+key+'"':''} ${c.features[i]?'checked':''}>${label}</label>`;
 });
 if(menuSelected===1||menuSelected===2){
  rows.splice(3,0,rows.splice(8,1)[0]);
  rows.splice(8,0,rows.pop());
  rows.splice(2,0,`<label class="menu-feature"><input type="checkbox" id="menu-favorites" ${project.features.hideFavorites?'':'checked'}>FAVORITES</label>`);
 }
 if(menuSelected===4)rows.splice(1,0,`<label class="menu-feature"><input type="checkbox" data-linked-function="screensaver" ${project.screensaver?'checked':''}>SCREEN SAVER</label>`);
 const isHome=homeMenu(menus)===menuSelected;
 return `<canvas id="selected-menu-icon" class="large-menu-icon"></canvas>
  <div class="menu-heading"><h3>${m.name}</h3>
   <button id="menu-home" role="checkbox" aria-checked="${isHome}" aria-readonly="${isHome&&!project.features.memory}">${homeGlyph}HOME</button>
  </div>
  <button class="button primary" id="edit-menu-icon">EDIT ICON</button>
  <div class="menu-features">${rows.join('')}</div>
  <button class="text-button" id="restore-menus">RESTORE ALL MENUS</button>`;
}
function enableMenuDragging(carousel,configuration) {
 let suppressClickUntil=0;
 carousel.addEventListener('click',event=>{
  if(performance.now()<suppressClickUntil){event.preventDefault();event.stopPropagation();}
 },true);
 carousel.addEventListener('pointerdown',event=>{
  const card=event.target.closest('[data-menu-drag]');
  if(!card||event.target.closest('.remove-menu')||event.button!==0)return;
  const pointerId=event.pointerId,startX=event.clientX,startY=event.clientY;
  const initial=card.getBoundingClientRect();
  const listeners=new AbortController();
  let placeholder=null,ghost=null;
  const siblings=()=>$$('[data-menu-drag]',carousel).filter(item=>item!==card);
  function movePlaceholder(target,after) {
   const items=siblings(),before=new Map(items.map(item=>[item,item.getBoundingClientRect()]));
   items.forEach(item=>item.getAnimations().forEach(animation=>animation.cancel()));
   if(after)target.after(placeholder);else target.before(placeholder);
   for(const item of items){
    const old=before.get(item),next=item.getBoundingClientRect();
    if(old.x!==next.x||old.y!==next.y)item.animate([
     {transform:`translate(${old.x-next.x}px,${old.y-next.y}px)`},
     {transform:'translate(0,0)'}
    ],{duration:85,easing:'ease-out'});
   }
  }
  function move(event) {
   if(event.pointerId!==pointerId)return;
   const dx=event.clientX-startX,dy=event.clientY-startY;
   if(!ghost){
    if(Math.hypot(dx,dy)<6)return;
    placeholder=document.createElement('div');
    placeholder.className='menu-placeholder';
    placeholder.style.width=initial.width+'px';placeholder.style.height=initial.height+'px';
    ghost=card.cloneNode(true);
    ghost.classList.add('menu-drag-preview');
    ghost.setAttribute('aria-hidden','true');ghost.inert=true;
    ghost.style.width=initial.width+'px';ghost.style.height=initial.height+'px';
    ghost.style.left=initial.left+'px';ghost.style.top=initial.top+'px';
    const originalCanvases=$$('canvas',card);
    $$('canvas',ghost).forEach((canvas,i)=>canvas.getContext('2d').drawImage(originalCanvases[i],0,0));
    document.body.append(ghost);
    card.before(placeholder);card.classList.add('dragging');
    carousel.setPointerCapture(pointerId);
   }
   event.preventDefault();
   ghost.style.transform=`translate(${dx}px,${dy}px)`;
   const bounds=carousel.getBoundingClientRect();
   const centerX=initial.left+initial.width/2+dx;
   const centerY=initial.top+initial.height/2+dy;
   const slots=$$('.menu-card:not(.dragging),.menu-placeholder',carousel);
   const gapIndex=slots.indexOf(placeholder);
   const distance=slot=>Math.hypot(
    centerX-(bounds.left+slot.offsetLeft+slot.offsetWidth/2),
    centerY-(bounds.top+slot.offsetTop+slot.offsetHeight/2)
   );
   // Compare layout slots, so cards start moving midway between slots and
   // their animated positions cannot change the hit target.
   let nearest=gapIndex,closest=distance(placeholder)-5;
   for(const [index,slot] of slots.entries()){
    if(slot===placeholder)continue;
    const next=distance(slot);
    if(next<closest){nearest=index;closest=next;}
   }
   if(nearest!==gapIndex)movePlaceholder(slots[nearest],nearest>gapIndex);
  }
  function finish(commit) {
   listeners.abort();
   if(!ghost)return;
   const workspace=$('#menu-workspace').getBoundingClientRect();
   const inside=lastX>=workspace.left&&lastX<=workspace.right&&lastY>=workspace.top&&lastY<=workspace.bottom;
   if(commit&&inside){
    placeholder.replaceWith(card);
    const visible=$$('[data-menu-drag]',carousel).map(item=>Number(item.dataset.menuDrag));
    let index=0;
    configuration.order=configuration.order.map(id=>configuration.menus[id].enabled?visible[index++]:id);
   }
   placeholder.remove();ghost.remove();card.classList.remove('dragging');
   if(carousel.hasPointerCapture(pointerId))carousel.releasePointerCapture(pointerId);
   suppressClickUntil=performance.now()+350;
   if(commit&&inside){changed();renderMenus();}
  }
  let lastX=startX,lastY=startY;
  document.addEventListener('pointermove',event=>{
   if(event.pointerId!==pointerId)return;
   lastX=event.clientX;lastY=event.clientY;move(event);
  },{signal:listeners.signal,passive:false});
  document.addEventListener('pointerup',event=>{if(event.pointerId===pointerId)finish(true);},{signal:listeners.signal});
  document.addEventListener('pointercancel',event=>{if(event.pointerId===pointerId)finish(false);},{signal:listeners.signal});
  document.addEventListener('keydown',event=>{if(event.key==='Escape')finish(false);},{signal:listeners.signal});
  window.addEventListener('blur',()=>finish(false),{signal:listeners.signal});
 });
}

const homeGlyph='<svg aria-hidden="true" width="15" height="15" viewBox="0 0 15 15" fill="currentColor" shape-rendering="crispEdges"><path d="M0 7H2V5H4V3H6V1H9V3H11V5H13V7H15V9H13V14H9V10H6V14H2V9H0Z"/></svg>';

function setMenuHome(id){
 const c=config();
 if((c.home===id&&!project.features.memory)||!c.menus[id]?.enabled)return;
 c.home=id;
 project.features.memory=false;
 const control=$('#menu-home');
 $('#home-name').textContent=menuDefinitions[id].name;
 control.setAttribute('aria-checked',String(id===menuSelected));
 control.setAttribute('aria-readonly',String(id===menuSelected));
 showMenuHome($('.menu-carousel'),id,true);
 changed();
}

function showMenuHome(carousel,home,animate=false){
 const marker=$('.home-marker',carousel)??document.createElement('div');
 const from=marker.isConnected?marker.getBoundingClientRect():null;
 marker.getAnimations().forEach(a=>a.cancel());
 $('[data-menu-pick][aria-current]',carousel)?.removeAttribute('aria-current');
 const target=home==null?null:$(`[data-menu-drag="${home}"]`,carousel);
 if(!target){marker.remove();return;}
 $('[data-menu-pick]',target).setAttribute('aria-current','true');
 // The outline and badge travel together without intercepting clicks or drags.
 if(!marker.isConnected){
  marker.className='home-marker';
  marker.setAttribute('aria-hidden','true');
  marker.innerHTML=`<div class="home-badge">${homeGlyph}</div>`;
 }
 target.append(marker);
 if(!animate||matchMedia('(prefers-reduced-motion: reduce)').matches)return;
 const end=marker.getBoundingClientRect();
 const start=from?`translate(${from.left-end.left}px,${from.top-end.top}px)`:'scale(.94)';
 marker.animate([{transform:start},{transform:'none'}],{
  duration:from?360:200,easing:'cubic-bezier(.22,.85,.25,1.1)'
 });
}

function renderMenus(){
 const c=config();
 const cards=c.order.filter(i=>c.menus[i].enabled).map(i=>{
  const {name}=menuDefinitions[i];
  return `<div data-menu-drag="${i}" class="menu-card">
   <button data-menu-pick="${i}"><canvas data-menu-preview="${i}"></canvas><span>${name}</span></button>
   <button class="remove-menu" data-menu-remove="${i}" aria-label="Remove ${name}"><span aria-hidden="true"></span></button>
  </div>`;
 });
 $('#menu-workspace').innerHTML=`<div class="menu-carousel">${cards.join('')}<button class="add-menu" id="add-menu" ${c.menus.every(m=>m.enabled)?'hidden':''}><strong>＋</strong><span>ADD MENU</span></button></div>`;
 const carousel=$('.menu-carousel');
 enableMenuDragging(carousel,c);
 showMenuHome(carousel,homeMenu(c));
 $$('[data-menu-preview]',carousel).forEach(canvas=>getAsset(menuAssetId(Number(canvas.dataset.menuPreview))).then(a=>{if(canvas.isConnected)renderIcon(canvas,a);}));
 $$('[data-menu-pick]',carousel).forEach(button=>{
  const id=Number(button.dataset.menuPick);
  // Keep the card mounted between clicks so native double-click and focus work.
  action(button,()=>{
   if(menuSelected===id)return;
   menuSelected=id;
   renderInspector();
   $('#inspector').scrollTop=0;
  });
  button.addEventListener('dblclick',()=>setMenuHome(id));
 });
 $$('[data-menu-remove]',carousel).forEach(b=>action(b,()=>{
  const removed=Number(b.dataset.menuRemove);
  if(c.menus.filter(m=>m.enabled).length===1){toast('KEEP ONE MAIN MENU');return;}
  if(c.home===removed)delete c.home;
  c.menus[removed].enabled=false;
  for(const [key,{menu,row}] of Object.entries(menuFunctions)){
   if(menu===removed){project[key]=false;if(row!==undefined)c.menus[menu].features[row]=false;}
  }
  if(menuSelected===removed)menuSelected=c.order.find(i=>c.menus[i].enabled)??0;
  changed();choose('menus');
 }));
 action($('#add-menu'),()=>{
  const options=menuDefinitions.map((m,i)=>`<button class="button" data-restore-menu="${i}" ${c.menus[i].enabled?'disabled':''}>${m.name}</button>`);
  modal('add-menu','ADD MENU','MAIN MENU',`<div class="add-menu-options">${options.join('')}</div>`);
  $$('[data-restore-menu]').forEach(b=>action(b,()=>{
   menuSelected=Number(b.dataset.restoreMenu);c.menus[menuSelected].enabled=true;
   changed();$('#dialog').close();choose('menus');
  }));
 });
}
function bindConfiguration(){
 action($('#softlock-layout'),()=>choose('select'));
 $$('[data-softlock-mode]').forEach(button=>action(button,()=>{
  const mode=button.dataset.softlockMode;
  if(project.screenSoftlock.mode===mode)return;
  project.screenSoftlock.mode=mode;
  changed();renderInspector();
  $('[data-softlock-mode="'+mode+'"]').focus({preventScroll:true});
 }));
 $$('[data-softlock-action]').forEach(box=>box.addEventListener('change',()=>{
  project.screenSoftlock[box.dataset.softlockAction]=box.checked;
  $('#volume-feedback').hidden=!project.screenSoftlock.volume;
  changed();
 }));
 $('#screensaver-brightness')?.addEventListener('change',e=>{project.screensaverBrightness=Number(e.target.value);changed();});
 $('#refresh-source')?.addEventListener('change',e=>{project.refreshSource=e.target.value;changed();renderInspector();});
 $('#intro-key')?.addEventListener('change',e=>{introSettings().key=e.target.value;changed();});
 $('#intro-knob')?.addEventListener('change',e=>{introSettings().knob=e.target.checked;changed();});
 $$('[data-environment]').forEach(b=>action(b,()=>{environment=b.dataset.environment;renderButtonLabels();renderInspector();}));
 $('#power-key')?.addEventListener('change',e=>{project.powerControls.key=e.target.value;changed();});
 $('#shutdown-key')?.addEventListener('change',e=>{
  project.shutdownControl={...shutdownControl(),key:e.target.value,safeguard:true};
  changed();renderInspector();
  $('#shutdown-key').focus({preventScroll:true});
 });
 action($('#shutdown-safeguard'),()=>shutdownControl().safeguard?warnSafeguard():setSafeguard(true));
 $$('[data-binding]:not(:disabled)').forEach(b=>b.addEventListener('change',()=>{setAssignment(b.dataset.binding,b.value);changed();}));
 action($('#restore-bindings'),()=>{
  config().bindings=clone(defaultBindings);
  if(powerControls)project.powerControls={key:'select',screen:[],bindings:Object.fromEntries(Object.keys(defaultBindings.select).map(env=>[env,{press:screenAction,double:'NONE',hold:'NONE'}]))};
  else if(!dualPowerTest){
   project.powerPress=powerActions(screenAction);
   project.powerDouble=powerActions('NONE');
   project.shutdownControl=defaultShutdown();
  }
  changed();renderInspector();
 });
 if(selected==='menus'){
  const canvas=$('#selected-menu-icon');
  getAsset(menuAssetId(menuSelected)).then(a=>{if(canvas.isConnected)renderIcon(canvas,a);});
  action($('#menu-home'),()=>setMenuHome(menuSelected));
  action($('#edit-menu-icon'),()=>{openPixelEditor(menuAssetId(menuSelected));});
  $('#menu-favorites')?.addEventListener('change',event=>setFeature('hideFavorites',!event.target.checked));
  $$('[data-menu-feature], [data-linked-function]').forEach(b=>b.addEventListener('change',()=>{
   const key=b.dataset.linkedFunction;
   if(key){setFeature(key,b.checked);return;}
   config().menus[menuSelected].features[Number(b.dataset.menuFeature)]=b.checked;
   changed();
  }));
  action($('#restore-menus'),()=>{
   const c=config();delete c.home;c.order=[0,1,2,3,4,5];c.menus=defaultMenus();
   menuSelected=0;changed();choose('menus');
  });
 }
}
window.addEventListener('wheel',e=>{if(e.ctrlKey)e.preventDefault();},{passive:false});
window.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&['+','-','=','0'].includes(e.key))e.preventDefault();});
async function init() {
 const splash=$('#studio-splash');
 const openedAt=performance.now();
 try {
  const state=await api('/api/state');
  dualPowerTest=state.dualPowerTest===true;
  powerControls=state.powerControls===true;
  screensaverDefault=state.screensaverDefault??[];
  shuffleOriginal=state.shuffleIcon||state.project.shuffleIcon;token=state.token;inventory=state.assets;project=clone(state.project);desktop=state.desktop;document.body.classList.toggle('desktop',desktop);document.body.classList.toggle('electron',!!desktopHost);
  try {const saved=localStorage.getItem(storageKey);if(saved&&!desktop)project=await api('/api/validate',JSON.parse(saved));}catch{toast('Saved project could not be loaded. Starting with defaults.');}
  project.accent='#dedede';$('#project-name').value=project.name;choose('select');
  window.snowydayReady=true;
 }catch(error){
  $('#generate').disabled=true;
  window.snowydayStartupError=String(error.message||error);
  modal('error','STUDIO RESOURCES DID NOT FINISH LOADING','CONNECTION',`<p>${escape(window.snowydayStartupError.toUpperCase())}</p>`, '<button class="button primary" id="retry-startup">RETRY</button>');
  action($('#retry-startup'),()=>location.reload());
  // The recovery screen is ready to use even when the project failed to load.
  window.snowydayReady=true;
 }finally{
  if(splash){
   await new Promise(resolve=>setTimeout(resolve,Math.max(0,1500-(performance.now()-openedAt))));
   splash.classList.add('dismiss');
   setTimeout(()=>splash.remove(),350);
  }
 }
}
init();



$$('[data-window]').forEach(button=>action(button,()=>desktopHost?.command('window-'+button.dataset.window)));
