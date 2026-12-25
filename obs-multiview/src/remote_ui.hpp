#pragma once
namespace sl {
inline constexpr char RemoteHtml[] = R"SLHTML(<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SoundLive Replay</title>
<style>
:root{color-scheme:dark;font:16px system-ui,sans-serif;background:#10141c;color:#edf2f7}
*{box-sizing:border-box}body{margin:0}
main{width:100%;min-height:100vh;min-height:100dvh;display:grid;grid-template-rows:auto auto minmax(0,1fr) auto;gap:12px;padding:clamp(10px,1.2vw,24px)}
header,.toolbar,.row{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
header{justify-content:space-between}h1{font-size:clamp(23px,2.1vw,36px);margin:0;white-space:nowrap}h2{font-size:clamp(15px,1.15vw,20px);margin:0 0 12px;color:#cbd5e1;letter-spacing:.045em;font-weight:800}
.toolbar{justify-content:flex-end;flex:1}
button{background:#27364c;color:white;border:1px solid #495970;border-radius:9px;min-height:48px;padding:7px 10px;font:700 clamp(14px,1.05vw,19px) system-ui,sans-serif;touch-action:manipulation;cursor:pointer;min-width:0}
button:disabled{opacity:.42;cursor:default}button.active{background:#126a43;border-color:#37c889}button.capture{background:#1b5794;border-color:#337bc0}button.air{background:#a44d09;border-color:#e48c36}button.live{background:#17643e;border-color:#309f6b}button:active:not(:disabled){filter:brightness(1.3)}button:focus-visible,input:focus-visible,summary:focus-visible{outline:2px solid #91caff;outline-offset:3px}
.toolbar button{min-height:48px;font-size:clamp(13px,.95vw,17px)}
.status{border-radius:8px;padding:11px 15px;background:#344155;font-weight:800;text-align:center;min-width:145px}.status.on{background:#b42636}.status.good{background:#126a43}.status.warning{background:#a44d09}
.panel{background:#1a222f;border:1px solid #344155;padding:clamp(10px,1vw,18px);border-radius:11px;min-width:0}
.diagnostics{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.35fr);gap:10px 20px;align-items:center}
.diagnostics .row{justify-content:space-between;align-items:flex-start}
#mode{font-size:13px;font-weight:800;color:#a6c8ed;text-transform:uppercase;letter-spacing:.035em}
#message{font-size:clamp(14px,1.1vw,18px);font-weight:750;margin:5px 0 0;overflow-wrap:anywhere;white-space:pre-line}
#info{font-size:clamp(12px,.85vw,15px);color:#bac7d7;white-space:pre-line;overflow-wrap:anywhere}
#shortcuts{color:#b4c0d0;font-size:13px}#shortcuts summary{cursor:pointer;font-weight:700}#shortcuts p{line-height:1.55;margin:6px 0 0}
.deck{display:grid;grid-template-columns:minmax(0,.92fr) minmax(0,1.12fr) minmax(0,1fr);gap:12px;min-width:0}
.deck>.panel,.navigation{display:flex;flex-direction:column;min-width:0}
.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:9px;margin:0}
.grid.two{grid-template-columns:repeat(2,minmax(0,1fr))}.grid.three{grid-template-columns:repeat(3,minmax(0,1fr))}
.key-button{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:5px;line-height:1.13;text-align:center;overflow-wrap:anywhere}
.key-button>span{display:block;min-width:0;max-width:100%}
kbd{font:800 clamp(12px,.9vw,16px) system-ui,sans-serif;display:inline-flex;align-items:center;justify-content:center;min-height:23px;min-width:25px;padding:2px 6px;border:1px solid #ffffff50;border-bottom-width:2px;background:#0b152480;border-radius:5px;line-height:1.15;white-space:nowrap;color:#f7fbff}
#captures,#angles{grid-template-columns:repeat(2,minmax(0,1fr));grid-auto-rows:minmax(60px,auto);align-content:start}
#captures{flex:1 1 auto;align-content:stretch;grid-template-rows:repeat(4,minmax(min-content,1fr))}
#angles{flex:1 1 auto;align-content:stretch;grid-auto-rows:minmax(min-content,1fr)}
#angles button:last-child:nth-child(odd){grid-column:span 2}
#captures button{font-size:clamp(22px,1.8vw,33px);min-height:66px}
#captures button:last-child{grid-column:span 2}
#angles button{min-height:64px;font-size:clamp(14px,1.05vw,20px)}
#angles button.onAir{background:#b42636;border-color:#ff7882}
#angles button.angleMissing{border:2px dashed #e2a04b}#angles button small{font-size:clamp(11px,.8vw,14px);color:#ffd69a;font-weight:700;line-height:1.15}
#angles:empty::after{content:"Capture une action pour sélectionner un angle.";display:grid;place-items:center;grid-column:1/-1;color:#9daec2;text-align:center;padding:20px}
.navigation{gap:12px}.control-group{display:flex;flex-direction:column;gap:6px;min-width:0}
.control-group h2{margin-bottom:0}
#offsets,#speeds{grid-template-columns:repeat(2,minmax(0,1fr));grid-auto-rows:minmax(52px,auto)}
#offsets button,#speeds button{font-size:clamp(16px,1.4vw,25px)}
#frameControls{grid-template-columns:repeat(2,minmax(0,1fr))}
#frameControls button{min-height:56px;font-size:clamp(14px,1.05vw,19px)}
#preview,#restart{background:#1b5794;border-color:#337bc0}
.replayBottom{position:sticky;bottom:0;z-index:5;padding:12px 0 max(6px,env(safe-area-inset-bottom));background:#10141c;border-top:1px solid #495970;box-shadow:0 -8px 14px #10141cbb}
.replayBottom>.grid{margin:0 0 8px;grid-template-columns:repeat(4,minmax(0,1fr))}
#preview,#air,#restart,#live{min-height:80px;font-size:clamp(17px,1.65vw,30px);font-weight:900;white-space:normal;overflow-wrap:anywhere}
.positionHeading{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.positionHeading strong{font-size:clamp(15px,1.1vw,22px)}
.positionHeading small{color:#b4c0d0;display:block;margin-top:3px}
.positionValue{font-size:clamp(32px,3vw,55px);font-weight:800;font-variant-numeric:tabular-nums;color:#ffca68}
.timeScale{display:flex;justify-content:space-between;gap:8px;color:#b4c0d0;font-size:14px}
.timeline{padding:0 0 2px}
input[type=range]{appearance:none;-webkit-appearance:none;display:block;width:100%;height:112px;margin:0;background:transparent;touch-action:none;cursor:pointer}
input[type=range]::-webkit-slider-runnable-track{height:26px;border-radius:13px;background:#46566d}
input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;box-sizing:border-box;width:96px;height:96px;margin-top:-35px;border:5px solid #fff0cc;border-radius:50%;background:#ffbf4d;box-shadow:0 2px 6px #0008}
input[type=range]::-moz-range-track{height:26px;border-radius:13px;background:#46566d}
input[type=range]::-moz-range-thumb{box-sizing:border-box;width:96px;height:96px;border:5px solid #fff0cc;border-radius:50%;background:#ffbf4d}
input[type=range]:disabled{opacity:.45}
#monitor{display:none;position:fixed;inset:0;background:#090c12;align-items:center;justify-content:center}
#mosaic{width:100%;height:100%;object-fit:contain}
#monitorTools{position:absolute;top:8px;right:8px;display:flex;gap:6px;opacity:.65}#monitorTools:hover{opacity:1}#monitorTools button{min-height:36px;font-size:13px;padding:7px}
#monitorStatus{position:absolute;bottom:15px;left:15px;background:#161d28df;padding:8px;border-radius:6px}
body.monitor main{display:none}body.monitor #monitor{display:flex}
@media(min-width:1200px) and (max-height:940px){
 main{gap:8px;padding:10px}.panel{padding:10px}.navigation{gap:9px}.control-group{gap:5px}
 h2{margin-bottom:7px}.grid{gap:6px}#captures{grid-auto-rows:minmax(46px,auto)}
 #captures button,#angles button,#frameControls button{min-height:48px}
 #offsets,#speeds{grid-template-columns:repeat(4,minmax(0,1fr));grid-auto-rows:minmax(46px,auto)}
 #preview,#air,#restart,#live{min-height:62px;font-size:clamp(15px,1.45vw,23px)}
 .key-button{gap:4px;padding:6px}kbd{min-height:20px;padding:2px 5px;font-size:12px}
 .replayBottom{padding-top:8px}.positionValue{font-size:34px}input[type=range]{height:104px}
}
@media(max-width:1199px){
 main{grid-template-rows:auto auto 1fr auto;padding:12px}.deck{grid-template-columns:repeat(2,minmax(0,1fr))}
 .navigation{grid-column:1/-1;display:grid!important;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
 #captures{grid-auto-rows:minmax(58px,auto)}#preview,#air,#restart,#live{min-height:72px}
}
@media(max-width:720px){
 main{padding:8px;gap:8px}header{gap:8px}.toolbar{flex-basis:100%;justify-content:stretch}.toolbar button{flex:1 1 30%;min-height:44px}
 .status{min-width:0;font-size:13px;padding:8px}.diagnostics,.deck{grid-template-columns:1fr}
 .navigation{grid-column:auto;display:flex!important}.grid{gap:5px}
 #captures{grid-auto-rows:minmax(50px,auto)}
 #captures button:last-child{grid-column:span 2}
 #captures button,#angles button,#frameControls button{min-height:52px}
 #offsets,#speeds{grid-template-columns:repeat(4,minmax(0,1fr))}
 #offsets button,#speeds button{font-size:16px}
 .key-button{gap:5px;padding:6px}kbd{font-size:11px;min-height:21px;padding:2px 5px}
 .replayBottom>.grid{grid-template-columns:repeat(2,minmax(0,1fr))}#preview,#air,#restart,#live{min-height:56px;font-size:15px}
 .replayBottom{padding-top:8px}.positionValue{font-size:28px}.positionHeading{gap:5px}
 input[type=range]{height:104px}.timeScale{font-size:12px}
}
#syncBox{position:fixed;z-index:20;right:16px;top:76px;width:min(460px,calc(100vw - 32px));max-height:calc(100dvh - 94px);overflow:auto;background:#202e40;border:1px solid #718398;border-radius:12px;padding:14px;box-shadow:0 12px 40px #000b}
#syncBox[hidden]{display:none!important}#syncBox .syncHeader{display:flex;align-items:center;justify-content:space-between;gap:8px}
#syncBox h2{margin:0;font-size:18px}#syncBox p{font-size:13px;color:#c2d0df;margin:8px 0}
#syncCamera{width:100%;margin:8px 0;background:#142133;color:white;border:1px solid #758aa2;border-radius:8px;padding:12px;font:inherit}
#syncValue{display:block;text-align:center;font-size:28px;font-weight:800;font-variant-numeric:tabular-nums;margin:5px 0 10px}
#syncBox .syncGrid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:7px}#syncBox button{min-height:44px}
#syncReset{width:100%;margin-top:8px}
</style></head>
<body><main>
<header><h1>SoundLive Replay</h1><span id="status" class="status" role="status">Connexion…</span>
<div class="toolbar"><button id="openMonitor">OUVRIR MULTIVIEW</button><button id="syncOpen" aria-expanded="false">SYNCHRO REPLAY</button><button id="full">PLEIN ÉCRAN</button><button id="arm">ACTIVER REPLAY</button></div></header>
<section class="panel diagnostics" aria-label="État replay">
<div><div class="row"><span id="mode"></span><details id="shortcuts"><summary>Raccourcis clavier</summary><p><b>Entrée</b> : replay / retour direct · <b>D</b> : diffuser · <b>L</b> : direct · <b>R</b> : relancer · <b>Espace</b> : lecture/pause · <b>1 à 8</b> ou <b>&amp; é &quot; &#39; ( - è _</b> : angle · <b>↑ ↓</b> : image · <b>← →</b> : 1 s · <b>Maj + ← →</b> : 5 s · <b>X C V</b> : capture · <b>F G H J</b> : vitesse</p></details></div><p id="message" aria-live="polite"></p></div>
<small id="info"></small></section>
<div class="deck">
<section class="panel"><h2>CAPTURER LES DERNIÈRES SECONDES</h2><div class="grid" id="captures">
<button class="capture key-button" data-capture="5" aria-keyshortcuts="X"><span>−5 s</span><kbd>X</kbd></button>
<button class="capture key-button" data-capture="10" aria-keyshortcuts="C"><span>−10 s</span><kbd>C</kbd></button>
<button class="capture key-button" data-capture="15" aria-keyshortcuts="V"><span>−15 s</span><kbd>V</kbd></button>
<button class="capture key-button" data-capture="20"><span>−20 s</span></button>
<button class="capture key-button" data-capture="30"><span>−30 s</span></button>
<button class="capture key-button" data-capture="45"><span>−45 s</span></button>
<button class="capture key-button" data-capture="60"><span>−60 s</span></button>
</div></section>
<section class="panel"><h2>CAMÉRAS / ANGLES REPLAY</h2><div class="grid" id="angles"></div></section>
<section class="panel navigation"><div class="control-group"><h2>DÉPLACEMENT DANS LE REPLAY</h2>
<div class="grid" id="offsets">
<button class="key-button" data-offset="-5" aria-keyshortcuts="Shift+ArrowLeft"><span>−5 s</span><kbd>MAJ + ←</kbd></button>
<button class="key-button" data-offset="5" aria-keyshortcuts="Shift+ArrowRight"><span>+5 s</span><kbd>MAJ + →</kbd></button>
<button class="key-button" data-offset="-1" aria-keyshortcuts="ArrowLeft"><span>−1 s</span><kbd>←</kbd></button>
<button class="key-button" data-offset="1" aria-keyshortcuts="ArrowRight"><span>+1 s</span><kbd>→</kbd></button>
</div></div>
<div class="control-group"><h2>IMAGE PAR IMAGE</h2><div class="grid" id="frameControls">
<button class="key-button" id="back" aria-keyshortcuts="ArrowDown"><span>−1 image</span><kbd>↓</kbd></button>
<button class="key-button" id="forward" aria-keyshortcuts="ArrowUp"><span>+1 image</span><kbd>↑</kbd></button>
</div></div>
<div class="control-group"><h2>VITESSE</h2><div id="speeds" class="grid">
<button class="key-button" data-speed="25" aria-keyshortcuts="F"><span>25 %</span><kbd>F</kbd></button>
<button class="key-button" data-speed="50" aria-keyshortcuts="G"><span>50 %</span><kbd>G</kbd></button>
<button class="key-button" data-speed="75" aria-keyshortcuts="H"><span>75 %</span><kbd>H</kbd></button>
<button class="key-button" data-speed="100" aria-keyshortcuts="J"><span>100 %</span><kbd>J</kbd></button>
</div></div></section>
</div>
<section class="replayBottom" aria-label="Commandes de diffusion"><div class="grid">
<button class="key-button" id="preview" aria-keyshortcuts="Space"><span id="previewLabel">APERÇU</span><kbd>ESPACE</kbd></button>
<button id="air" class="air key-button" aria-keyshortcuts="Enter D"><span id="airLabel">DIFFUSION REPLAY</span><kbd>ENTRÉE / D</kbd></button>
<button id="restart" class="key-button" aria-keyshortcuts="R"><span>RELANCER REPLAY</span><kbd>R</kbd></button>
<button id="live" class="live key-button" aria-keyshortcuts="Enter L"><span>REVENIR DIRECT</span><kbd>ENTRÉE / L</kbd></button>
</div>
<div class="positionHeading"><div><strong>POSITION DU REPLAY</strong><small id="clipDuration">Aucune action capturée</small></div><output class="positionValue" id="position" for="seek">DIRECT</output></div>
<div class="timeline"><input id="seek" aria-label="Position dans le replay" type="range" min="0" max="1000" value="0" disabled><div class="timeScale"><span id="timeStart">Début</span><span>Fin de l’action · 0 s</span></div></div>
</section></main>
<aside id="syncBox" hidden aria-label="Synchronisation Replay">
<div class="syncHeader"><h2>Synchronisation Replay</h2><button id="syncClose">FERMER</button></div>
<label for="syncCamera">Caméra à corriger</label><select id="syncCamera"></select>
<output id="syncValue">0 ms</output>
<p>Positif = avancer une caméra en retard. Négatif = retarder une caméra en avance. Mets le replay en pause pour comparer les images.</p>
<div class="syncGrid"><button id="syncMinus100">−100 ms</button><button id="syncMinus40">−40 ms</button><button id="syncMinus10">−10 ms</button><button id="syncPlus10">+10 ms</button><button id="syncPlus40">+40 ms</button><button id="syncPlus100">+100 ms</button></div>
<button id="syncReset">RÉINITIALISER CETTE CAMÉRA</button>
<p id="syncNote" role="status"></p></aside>
<div id="monitor"><img id="mosaic" alt="Mosaïque distante"><div id="monitorTools"><button id="monitorFull">PLEIN ÉCRAN</button><button id="monitorControl">COMMANDES</button></div><span id="monitorStatus">Connexion…</span></div>)SLHTML"
R"SLHTML(
<script>
'use strict';
const token=location.hash.slice(1), monitor=location.pathname==='/monitor';
const $=id=>document.getElementById(id);
let state=null, busy=false, inFlightAction=null, seeking=false, lastObject=null, lastFrame="", online=false, pending=[], generation=0, seekTimer=null, queuedSeek=null, lastSeekAt=0, seekHeartbeat=null;
const azertyCameraKeys="&é\"'(-è_";
const headers={'Authorization':'Bearer '+token};
function full(){if(document.fullscreenElement)document.exitFullscreen().catch(()=>{});else document.documentElement.requestFullscreen().catch(()=>{});}
function updateFullscreen(){const active=!!document.fullscreenElement;for(const id of ['full','monitorFull']){const b=$(id);b.textContent=active?'QUITTER PLEIN ÉCRAN':'PLEIN ÉCRAN';b.setAttribute('aria-pressed',String(active));}}
document.addEventListener('fullscreenchange',updateFullscreen);updateFullscreen();
$('full').onclick=full;$('monitorFull').onclick=full;
$('openMonitor').onclick=()=>window.open('/monitor#'+token,'SoundLiveReplayMonitor','popup,width=1280,height=720');
$('monitorControl').onclick=()=>window.open('/#'+token,'SoundLiveReplayController');
function positionLabel(ms){return '−'+(Math.max(0,ms)/1000).toFixed(1)+' s';}
function showPosition(s,seek){$('position').textContent=s.hasClip?positionLabel(s.durationMs*(1-seek/1000)):'DIRECT';}
const syncButtons=[['syncMinus100',-100],['syncMinus40',-40],['syncMinus10',-10],['syncPlus10',10],['syncPlus40',40],['syncPlus100',100]];
function syncControls(s){
 const rows=Array.isArray(s.syncCameras)?s.syncCameras:[],select=$('syncCamera');
 const names=rows.map(r=>r.name),sig=JSON.stringify(names);
 if(select.dataset.signature!==sig){
  const old=select.value;select.replaceChildren();
  for(const name of names){const opt=document.createElement('option');opt.value=name;opt.textContent=name;select.append(opt)}
  select.value=names.includes(old)?old:(names.includes(s.angles?.[s.angle])?s.angles[s.angle]:(names[0]||''));
  select.dataset.signature=sig;
 }
 const current=rows.find(r=>r.name===select.value),can=!!s.canSync&&!!current,ms=current?.ms||0,limit=s.syncLimit||2000;
 $('syncOpen').disabled=!rows.length;
 $('syncValue').textContent=(ms>0?'+':'')+ms+' ms';
 $('syncNote').textContent=can?'Correction enregistrée par caméra · effet immédiat sur le replay en pause. Nouvelle capture recommandée après réglage.':'Pause le replay et quitte la diffusion pour modifier la synchronisation.';
 for(const [id,delta] of syncButtons)$(id).disabled=!can||(delta<0?ms<=-limit:ms>=limit);
 $('syncReset').disabled=!can||ms===0;select.disabled=!rows.length;
}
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
 if(angles.dataset.signature!==signature){
  angles.replaceChildren();
  s.angles.forEach((name,i)=>{
   const b=document.createElement('button'),label=document.createElement('span'),kbd=document.createElement('kbd'),detail=document.createElement('small');
   b.className='key-button';label.textContent=name;kbd.textContent=(i+1)+' / '+(azertyCameraKeys[i]||'');
   detail.hidden=true;b.append(label,kbd,detail);b.title=name+' · Touche '+kbd.textContent;
   b.setAttribute('aria-keyshortcuts',String(i+1));
   b.onclick=()=>action('angle',i);angles.append(b);
  });
  angles.dataset.signature=signature;
 }
 [...angles.children].forEach((b,i)=>{
  const missing=s.angleAvailable?.[i]===false,detail=s.angleStatus?.[i]||'';
  b.classList.toggle('active',i===s.angle);b.classList.toggle('onAir',s.air&&i===s.angle);b.classList.toggle('angleMissing',missing);
  b.children[2].textContent=detail;b.children[2].hidden=!detail;
  b.title=s.angles[i]+' · Touche '+b.children[1].textContent+(detail?' · '+detail:'');
  b.setAttribute('aria-pressed',String(i===s.angle));b.disabled=s.canSelectAngle===false||s.ready||(s.air&&missing);
 });
 document.querySelectorAll('[data-capture]').forEach(b=>b.disabled=!s.canCapture||s.ready||Number(b.dataset.capture)>s.bufferSeconds);
 document.querySelectorAll('[data-offset]').forEach(b=>b.disabled=!s.canSeek);
 document.querySelectorAll('[data-speed]').forEach(b=>{b.classList.toggle('active',Number(b.dataset.speed)===s.speed);b.setAttribute('aria-pressed',String(Number(b.dataset.speed)===s.speed));b.disabled=!s.hasClip||s.ready||s.returning});
 $('previewLabel').textContent=s.playing?'PAUSE':s.air?'REPRENDRE':'APERÇU';
 $('preview').disabled=!s.canPlayback;
 $('back').disabled=$('forward').disabled=!s.canSeek;
 $('airLabel').textContent=s.auto?'DIFFUSION REPLAY':'PROPOSER REPLAY';$('air').title=s.auto?'Diffuser le replay (Entrée / D)':'Proposer le replay au réalisateur (Entrée / D)';$('air').disabled=!s.canAir||s.ready;
 $('restart').disabled=!s.canRestart;$('restart').title='Relancer la même action depuis le début (R)';
 $('live').disabled=!s.hasClip&&!s.air&&!s.ready;
 syncControls(s);
}
function disconnected(){
 online=false;pending=[];stopSeekInput();$('status').textContent='DÉCONNECTÉ';$('status').className='status on';$('message').textContent='Connexion perdue. Vérifiez le réseau ou le code d’accès.';
 document.querySelectorAll('main button,main input').forEach(e=>{if(!['openMonitor','full'].includes(e.id))e.disabled=true;});
 $('syncOpen').disabled=true;for(const [id] of syncButtons)$(id).disabled=true;$('syncReset').disabled=true;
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
  }else if(action.startsWith('sync_step:')||action.startsWith('sync_set:')||['seek_begin','seek_end','restart','air','capture','step','offset','angle','preview','speed'].includes(action)){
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
$('syncOpen').onclick=()=>{const box=$('syncBox');box.hidden=!box.hidden;$('syncOpen').setAttribute('aria-expanded',String(!box.hidden));if(state)syncControls(state);};
$('syncClose').onclick=()=>{$('syncBox').hidden=true;$('syncOpen').setAttribute('aria-expanded','false');};
$('syncCamera').onchange=()=>{if(state)syncControls(state)};
for(const [id,delta] of syncButtons)$(id).onclick=()=>{if(!$(id).disabled&&state?.canSync)void action('sync_step:'+$('syncCamera').value,delta)};
$('syncReset').onclick=()=>{if(!$('syncReset').disabled&&state?.canSync)void action('sync_set:'+$('syncCamera').value,0)};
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
 else if(['f','g','h','j'].includes(key)){command='speed';value={f:25,g:50,h:75,j:100}[key];button=document.querySelector('[data-speed="'+value+'"]');}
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
