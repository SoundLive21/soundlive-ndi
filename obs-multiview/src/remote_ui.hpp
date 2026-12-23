#pragma once
namespace sl {
inline constexpr char RemoteHtml[] = R"SLHTML(<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SoundLive Replay</title>
<style>
:root{color-scheme:dark;font:16px system-ui,sans-serif;background:#10141c;color:#edf2f7}*{box-sizing:border-box}body{margin:0}main{max-width:1100px;margin:auto;padding:16px;min-height:100vh;min-height:100dvh;display:flex;flex-direction:column}.replayBottom{position:sticky;bottom:0;z-index:5;margin-top:auto;padding:8px 0 max(8px,env(safe-area-inset-bottom));background:#10141c;border-top:1px solid #495970;box-shadow:0 -8px 14px #10141cbb}.replayBottom .grid{margin:0 0 10px}header,.row{display:flex;align-items:center;gap:10px;flex-wrap:wrap}header{justify-content:space-between;margin-bottom:12px}h1{font-size:clamp(20px,3vw,30px);margin:0}button,select{background:#27364c;color:white;border:1px solid #495970;border-radius:8px;min-height:54px;padding:12px;font-size:17px;font-weight:bold;touch-action:manipulation;cursor:pointer}button:disabled,select:disabled{opacity:.42;cursor:default}button.active{background:#126a43;border-color:#37c889}button.capture{background:#1b5794}button.air{background:#a44d09}button.live{background:#17643e}button:active{filter:brightness(1.3)}.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:9px 0}.grid.two{grid-template-columns:1fr 1fr}.grid.three{grid-template-columns:repeat(3,1fr)}.panel{background:#1a222f;border:1px solid #344155;padding:13px;border-radius:10px;margin-bottom:10px}.status{border-radius:24px;padding:8px 13px;background:#344155;font-weight:bold}.on{background:#b42636}.good{background:#126a43}.warning{background:#a44d09}small{color:#b4c0d0}.positionHeading{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}.positionValue{display:block;text-align:center;font-size:clamp(34px,6vw,58px);font-weight:800;font-variant-numeric:tabular-nums;color:#ffca68;margin:4px 0}.timeScale{display:flex;justify-content:space-between;gap:8px;color:#b4c0d0;font-size:14px}.timeline{padding:10px 0 0}input[type=range]{appearance:none;-webkit-appearance:none;width:100%;height:68px;margin:0;background:transparent;touch-action:none;cursor:pointer}input[type=range]::-webkit-slider-runnable-track{height:20px;border-radius:12px;background:#46566d}input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:48px;height:48px;margin-top:-14px;border:3px solid #fff0cc;border-radius:50%;background:#ffbf4d;box-shadow:0 2px 6px #0008}input[type=range]::-moz-range-track{height:20px;border-radius:12px;background:#46566d}input[type=range]::-moz-range-thumb{width:44px;height:44px;border:3px solid #fff0cc;border-radius:50%;background:#ffbf4d}input[type=range]:disabled{opacity:.45}input[type=range]:focus-visible{outline:2px solid #91caff;outline-offset:3px}#captures button,#offsets button{min-height:64px;font-size:clamp(18px,3vw,26px)}#preview{min-height:70px;font-size:clamp(17px,2.4vw,24px)}#restart{background:#1b5794}#air,#restart,#live{min-height:100px;font-size:clamp(18px,3.2vw,34px);font-weight:900;white-space:normal;overflow-wrap:anywhere}#shortcuts{margin-top:12px;margin-bottom:8px;color:#b4c0d0}#shortcuts summary{cursor:pointer;font-weight:bold}#shortcuts p{line-height:1.6}#preview{background:#1b5794}#angles button{min-height:64px}#angles button.onAir{background:#b42636;border-color:#ff7882}#angles button{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}#message{font-weight:bold;min-height:24px}#monitor{display:none;position:fixed;inset:0;background:#090c12;align-items:center;justify-content:center}#mosaic{width:100%;height:100%;object-fit:contain}#monitorTools{position:absolute;top:8px;right:8px;display:flex;gap:6px;opacity:.65}#monitorTools:hover{opacity:1}#monitorTools button{min-height:36px;font-size:13px;padding:7px}#monitorStatus{position:absolute;bottom:15px;left:15px;background:#161d28df;padding:8px;border-radius:6px}body.monitor main{display:none}body.monitor #monitor{display:flex}@media(max-width:600px){main{padding:9px}button{font-size:14px;min-height:48px;padding:6px}.grid{gap:5px}}
</style></head>
<body><main><header><h1>SoundLive Replay</h1><span id="status" class="status">Connexion…</span></header>
<div class="panel"><div class="row"><button id="openMonitor">OUVRIR MULTIVIEW</button><button id="full">PLEIN ÉCRAN</button><button id="arm">ACTIVER REPLAY</button><span id="mode"></span></div><p id="message" aria-live="polite"></p><small id="info"></small></div>
<div class="panel">
<div class="grid" id="offsets"><button data-offset="-5">−5 s</button><button data-offset="-1">−1 s</button><button data-offset="1">+1 s</button><button data-offset="5">+5 s</button></div>
<strong>CAPTURER LES DERNIÈRES SECONDES</strong><div class="grid" id="captures">
<button class="capture" data-capture="5" title="Capture 5 s (X)">−5 s</button><button class="capture" data-capture="10" title="Capture 10 s (C)">−10 s</button><button class="capture" data-capture="15" title="Capture 15 s (V)">−15 s</button><button class="capture" data-capture="20">−20 s</button><button class="capture" data-capture="30">−30 s</button><button class="capture" data-capture="45">−45 s</button><button class="capture" data-capture="60">−60 s</button></div>
<strong>CAMÉRA SÉLECTIONNÉE</strong><div class="grid" id="angles"></div>
<div class="grid three"><button id="back">−1 image</button><button id="preview">APERÇU</button><button id="forward">+1 image</button></div>
<strong>VITESSE</strong><div id="speeds" class="grid"><button data-speed="25">25 %</button><button data-speed="50">50 %</button><button data-speed="75">75 %</button><button data-speed="100">100 %</button></div></div>
<details id="shortcuts"><summary>Raccourcis clavier</summary><p><b>Espace</b> : lecture / pause · <b>R</b> : relancer le replay · <b>Entrée</b> : diffuser / proposer, puis retour direct · <b>D</b> : diffuser · <b>L</b> : direct<br><b>1 à 8</b> ou <b>&amp; é &quot; &#39; ( - è _</b> : caméra (AZERTY sans Maj) · <b>← / →</b> : −/+ 1 s · <b>Maj + ← / →</b> : −/+ 5 s<br><b>↑ / ↓</b> : image suivante / précédente (ou . / ,) · <b>X</b> : capture 5 s · <b>C</b> : capture 10 s · <b>V</b> : capture 15 s</p></details><small>Multiview : une mosaïque JPEG du PC OBS. Aucun flux NDI ouvert sur ce poste.</small><section class="replayBottom" aria-label="Commandes de diffusion"><div class="grid three"><button id="air" class="air">DIFFUSION REPLAY</button><button id="restart">RELANCER REPLAY</button><button id="live" class="live">REVENIR DIRECT</button></div><div class="positionHeading"><strong>POSITION DU REPLAY</strong><small id="clipDuration">Aucune action capturée</small></div>
<output class="positionValue" id="position" for="seek">DIRECT</output>
<div class="timeline"><input id="seek" aria-label="Position dans le replay" type="range" min="0" max="1000" value="0" disabled><div class="timeScale"><span id="timeStart">Début</span><span>Fin de l’action · 0 s</span></div></div>
</section></main>
<div id="monitor"><img id="mosaic" alt="Mosaïque distante"><div id="monitorTools"><button id="monitorFull">PLEIN ÉCRAN</button><button id="monitorControl">COMMANDES</button></div><span id="monitorStatus">Connexion…</span></div>)SLHTML"
R"SLHTML(
<script>
'use strict';
const token=location.hash.slice(1), monitor=location.pathname==='/monitor';
const $=id=>document.getElementById(id);
let state=null, busy=false, inFlightAction=null, seeking=false, lastObject=null, lastFrame="", online=false, pending=[], generation=0, seekTimer=null, queuedSeek=null, lastSeekAt=0, seekHeartbeat=null;
const azertyCameraKeys="&é\"'(-è_";
const headers={'Authorization':'Bearer '+token};
function full(){if(document.fullscreenElement)document.exitFullscreen();else document.documentElement.requestFullscreen().catch(()=>{});}
$('full').onclick=full;$('monitorFull').onclick=full;
$('openMonitor').onclick=()=>window.open('/monitor#'+token,'SoundLiveReplayMonitor','popup,width=1280,height=720');
$('monitorControl').onclick=()=>window.open('/#'+token,'SoundLiveReplayController');
function positionLabel(ms){return '−'+(Math.max(0,ms)/1000).toFixed(1)+' s';}
function showPosition(s,seek){$('position').textContent=s.hasClip?positionLabel(s.durationMs*(1-seek/1000)):'DIRECT';}
function controls(s){
 state=s;online=true;
 $('status').textContent=s.air?(s.returning?'RETOUR DIRECT…':s.scrubbing?'REPLAY · NAVIGATION':s.playing?'REPLAY ANTENNE':'REPLAY · PAUSE'):s.ready?'REPLAY PRÊT':s.armed?'BUFFER ACTIF':'DIRECT';
 $('status').className='status '+(s.air?'on':s.ready?'warning':'good');
 $('mode').textContent=s.auto?'Mode automatique':'Validation réalisateur';
 $('arm').textContent=s.armed?'DÉSACTIVER REPLAY':'ACTIVER REPLAY'; $('arm').classList.toggle('active',s.armed);$('arm').disabled=s.air;
 $('message').textContent=s.message;$('info').textContent=s.info;
 $('clipDuration').textContent=s.hasClip?'Action : '+(s.durationMs/1000).toFixed(1)+' s':'Aucune action capturée';
 $('timeStart').textContent=s.hasClip?positionLabel(s.durationMs):'Début';
 if(!seeking&&seekTimer===null&&!pending.some(x=>x.action.startsWith('seek'))&&inFlightAction!=='seek_begin'&&inFlightAction!=='seek'){$('seek').value=s.seek;$('position').textContent=s.hasClip?positionLabel(s.durationMs-s.positionMs):'DIRECT';}
 $('seek').disabled=!s.canSeek;
 const angles=$('angles'), signature=JSON.stringify(s.angles);
 if(angles.dataset.signature!==signature){angles.replaceChildren();s.angles.forEach((name,i)=>{const b=document.createElement('button');b.textContent=name;b.title=name;b.onclick=()=>action('angle',i);b.title=name+' · Touche '+(i+1)+' / '+(azertyCameraKeys[i]||'');angles.append(b);});angles.dataset.signature=signature;}
 [...angles.children].forEach((b,i)=>{b.classList.toggle('active',i===s.angle);b.classList.toggle('onAir',s.air&&i===s.angle);b.disabled=s.canSelectAngle===false||s.ready});
 document.querySelectorAll('[data-capture]').forEach(b=>b.disabled=!s.canCapture||s.ready||Number(b.dataset.capture)>s.bufferSeconds);
 document.querySelectorAll('[data-offset]').forEach(b=>b.disabled=!s.canSeek);
 document.querySelectorAll('[data-speed]').forEach(b=>{b.classList.toggle('active',Number(b.dataset.speed)===s.speed);b.disabled=!s.hasClip||s.ready||s.returning});
 $('preview').textContent=s.playing?'PAUSE':s.air?'REPRENDRE':'APERÇU';
 $('preview').disabled=!s.canPlayback;
 $('back').disabled=$('forward').disabled=!s.canSeek;
 $('air').textContent=s.auto?'DIFFUSION REPLAY':'PROPOSER REPLAY';$('air').title=s.auto?'Diffuser le replay (Entrée / D)':'Proposer le replay au réalisateur (Entrée / D)';$('air').disabled=!s.canAir||s.ready;
 $('restart').disabled=!s.canRestart;$('restart').title='Relancer la même action depuis le début (R)';
 $('live').disabled=!s.hasClip&&!s.air&&!s.ready;
}
function disconnected(){
 online=false;pending=[];stopSeekInput();$('status').textContent='DÉCONNECTÉ';$('status').className='status on';$('message').textContent='Connexion perdue. Vérifiez le réseau ou le code d’accès.';
 document.querySelectorAll('main button,main input').forEach(e=>{if(!['openMonitor','full'].includes(e.id))e.disabled=true;});
}
async function request(path,opts={}){
 const res=await fetch(path,{...opts,headers:{...headers,...opts.headers},cache:'no-store',signal:AbortSignal.timeout(2500)});
 if(!res.ok)throw Error('HTTP '+res.status);return res;
}
async function action(action,value=0){
 if(!online)return;
 if(action==='direct'){stopSeekInput();pending=[];}
 if(action==='restart'){stopSeekInput();pending=pending.filter(x=>!x.action.startsWith('seek'));}
 if(busy){
  if(action==='direct'){pending=[{action,value}];return;}
  if(pending.some(x=>x.action==='direct'||x.action==='air'||x.action==='restart'))return;
  if(action==='seek'){
   const last=pending[pending.length-1];if(last?.action==='seek')pending[pending.length-1]={action,value};else pending.push({action,value});
  }else if(['seek_begin','seek_end','restart','air','capture','step','offset','angle','preview','speed'].includes(action)){
   if(pending.length<24||['seek_begin','seek_end','restart','air'].includes(action))pending.push({action,value});
  }
  return;
 }
 busy=true;inFlightAction=action;generation++;
 try{const r=await request('/api/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,value})});controls(await r.json());}catch(e){disconnected();}finally{busy=false;inFlightAction=null;const next=pending.shift();if(next&&online)void windowAction(next.action,next.value);}

}
const windowAction=action;
async function poll(){if(!busy){const version=generation;try{const s=await (await request('/api/state')).json();if(!busy&&version===generation)controls(s);}catch(e){if(!busy&&version===generation)disconnected();}}setTimeout(poll,300);}
let lastVideoAt=0;
function videoStatus(message,good){
 $('monitorStatus').textContent=message;$('monitorStatus').style.opacity=good?'.6':'1';
}
async function video(){
 if(document.hidden){setTimeout(video,300);return;}
 let delay=0;
 try{
  const r=await request('/mosaic.jpg',{headers:{'X-Frame-Id':lastFrame}});
  if(r.status===204){
   if(performance.now()-lastVideoAt>2500)videoStatus('Multiview · attente de nouvelles images',false);
  }else{
   const blob=await r.blob(),object=URL.createObjectURL(blob),img=$('mosaic');
   const previous=lastObject;
   img.src=object;
   try{await img.decode();}catch(e){if(previous)img.src=previous;else img.removeAttribute('src');URL.revokeObjectURL(object);throw e;}
   lastObject=object;lastFrame=r.headers.get('X-Frame-Id')||'';lastVideoAt=performance.now();
   if(previous)URL.revokeObjectURL(previous);
   videoStatus('Multiview connecté',true);
  }
 }catch(e){
  videoStatus(lastObject?'Connexion interrompue · dernière mosaïque figée':'Signal distant indisponible',false);
  lastFrame='';delay=300;
 }
 setTimeout(video,delay);
}
$('arm').onclick=()=>action('arm',state&&state.armed?0:1);
document.querySelectorAll('[data-capture]').forEach(b=>b.onclick=()=>action('capture',Number(b.dataset.capture)));
document.querySelectorAll('[data-speed]').forEach(b=>b.onclick=()=>action('speed',Number(b.dataset.speed)));
$('preview').onclick=()=>action('preview');$('back').onclick=()=>action('step',-1);$('forward').onclick=()=>action('step',1);
$('air').onclick=()=>{endSeek();flushSeek();action('air');};$('restart').onclick=()=>action('restart');$('live').onclick=()=>action('direct');
document.querySelectorAll('[data-offset]').forEach(b=>b.onclick=()=>action('offset',Number(b.dataset.offset)));
function flushSeek(){clearTimeout(seekTimer);seekTimer=null;if(queuedSeek===null)return;const value=queuedSeek;queuedSeek=null;lastSeekAt=performance.now();void action('seek',value);}
function queueSeek(value){queuedSeek=value;if(seekTimer===null){const delay=Math.max(0,70-(performance.now()-lastSeekAt));if(delay===0)flushSeek();else seekTimer=setTimeout(flushSeek,delay);}}
function stopSeekInput(){
 clearTimeout(seekTimer);seekTimer=null;queuedSeek=null;seeking=false;
 clearInterval(seekHeartbeat);seekHeartbeat=null;
}
$('seek').onpointerdown=()=>{
 if(!online||$('seek').disabled||seeking)return;
 seeking=true;void action('seek_begin');
 // Refresh the server-side scrub lease even while a finger stays still.
 seekHeartbeat=setInterval(()=>{if(seeking)queueSeek(Number($('seek').value));},650);
};
function endSeek(){
 if(!seeking){flushSeek();return;}
 const value=Number($('seek').value);stopSeekInput();void action('seek_end',value);
}
window.addEventListener('pointerup',endSeek);window.addEventListener('pointercancel',endSeek);window.addEventListener('blur',endSeek);
$('seek').oninput=()=>{if(!state||$('seek').disabled)return;const value=Number($('seek').value);showPosition(state,value);queueSeek(value);};
$('seek').onchange=()=>{if(!seeking)flushSeek();};
function cameraShortcut(key,code){const physical=/^Digit([1-8])$/.exec(code||'');if(physical)return Number(physical[1])-1;if(/^[1-8]$/.test(key))return Number(key)-1;return key.length===1?azertyCameraKeys.indexOf(key):-1;}
window.addEventListener('keydown',e=>{
 if(monitor||!online||e.ctrlKey||e.altKey||e.metaKey||e.isComposing)return;
 const target=e.target;if(target?.isContentEditable||target?.matches?.('textarea,select,input:not([type=range])'))return;
 const key=e.key.toLowerCase(),camera=cameraShortcut(key,e.code);
 let command=null,value=0,button=null;
 if(camera>=0){command='angle';value=camera;button=$('angles').children[camera];}
 else if(key===' '){command='preview';button=$('preview');}
 else if(key==='enter'){command='toggle';}
 else if(key==='d'){command='air';button=$('air');}
 else if(key==='r'){command='restart';button=$('restart');}
 else if(key==='l'){command='direct';button=$('live');}
 else if(['x','c','v'].includes(key)){command='capture';value={x:5,c:10,v:15}[key];button=document.querySelector('[data-capture="'+value+'"]');}
 else if(key==='arrowleft'||key==='arrowright'){command='offset';value=(key==='arrowleft'?-1:1)*(e.shiftKey?5:1);button=document.querySelector('[data-offset="'+value+'"]');}
 else if(key==='arrowdown'||key===','||key===';'){command='step';value=-1;button=$('back');}
 else if(key==='arrowup'||key==='.'||key===':'){command='step';value=1;button=$('forward');}
 else return;
 e.preventDefault();e.stopImmediatePropagation();
 if(e.repeat&&command!=='step'&&command!=='offset')return;
 if(command==='toggle'){
  if(!state||inFlightAction==='direct'||pending.some(x=>x.action==='direct'))return;
  if(state.air||state.ready||inFlightAction==='air'||inFlightAction==='restart'||pending.some(x=>x.action==='air'||x.action==='restart')){
   void action('direct');return;
  }
  command='air';button=$('air');
 }
 if(!button||button.disabled)return;
 if(command==='air'){endSeek();flushSeek();}
 void action(command,value);
},true);$('air').title='Diffuser / proposer (Entrée / D)';$('live').title='Retour direct (Entrée / L)';$('preview').title='Lecture / pause (Espace)';$('back').title='Image précédente (↓)';$('forward').title='Image suivante (↑)';
if(monitor){document.body.classList.add('monitor');video();}else{disconnected();poll();}
</script></body></html>)SLHTML";
}
