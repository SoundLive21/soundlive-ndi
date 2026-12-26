/* Browser-independent regression test of the actual web replay controller. */
'use strict';
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(path.join(__dirname,'..','replay-web.html'),'utf8');
const script=html.split('<script>')[1].split('</script>')[0];
// The tactile seek target stays large in desktop AND compact layouts.
assert.match(html,/::-webkit-slider-thumb\{[^}]*width:96px;height:96px/);
assert.match(html,/::-moz-range-thumb\{[^}]*width:96px;height:96px/);
for(const match of html.matchAll(/input\[type=range\]\{[^}]*height:(\d+)px/g))
 assert.ok(Number(match[1])>=104,'seek touch area must remain at least 104px tall');

// Preview now shares the transport row with the three live commands.
const footer=html.match(/<section class="replayBottom"[^>]*>([\s\S]*?)<\/section>/)[1];
const transport=footer.split('<div class="positionHeading">')[0];
assert.deepEqual([...transport.matchAll(/<button[^>]*\bid="([^"]+)"/g)].map(x=>x[1]),['preview','air','restart','live']);
assert.equal((html.match(/id="preview"/g)||[]).length,1);
const frameControls=html.match(/<div class="grid" id="frameControls">([\s\S]*?)<\/div>/)[1];
assert.deepEqual([...frameControls.matchAll(/<button[^>]*\bid="([^"]+)"/g)].map(x=>x[1]),['back','forward']);
assert.match(html,/\.replayBottom>\.grid\{[^}]*grid-template-columns:repeat\(4,/);
// Both capture and angle grids use the entire remaining height of their panels.
assert.match(html,/#captures\{flex:1 1 auto;align-content:stretch;grid-template-rows:repeat\(4,minmax\(min-content,1fr\)\)\}/);
assert.match(html,/#captures button:last-child\{grid-column:span 2\}/);
assert.equal((html.match(/<button[^>]*\bdata-capture="/g)||[]).length,7);
// The responsive rules only change implicit rows, never the explicit four
// equal capture rows. Keep this selector unique to prevent an override.
// Only the primary capture selector sets explicit rows. Responsive rules
// may still set implicit rows without affecting its four explicit rows.
assert.equal((html.match(/#captures\{[^}]*grid-template-rows:/g)||[]).length,1);
// Angle rows must stay fractional for every viewport and camera count.
assert.match(html,/#angles\{flex:1 1 auto;align-content:stretch;grid-auto-rows:minmax\(min-content,1fr\)\}/);
assert.match(html,/#angles button:last-child:nth-child\(odd\)\{grid-column:span 2\}/);
assert.equal((html.match(/#angles\{[^}]*grid-auto-rows:/g)||[]).length,2);
class Element{
 constructor(tag='button'){this.tagName=tag;this.children=[];this.dataset={};this.attributes={};this.value='';this.disabled=false;this.style={};this._text='';this._classes=new Set();this.classList={toggle:(k,on)=>{if(on)this._classes.add(k);else this._classes.delete(k);},add:k=>this._classes.add(k)};}
 set className(value){this._classes=new Set(value.split(/\s+/).filter(Boolean));}
 get className(){return [...this._classes].join(' ');}
 set textContent(value){this._text=String(value);this.children=[];}
 get textContent(){return this._text+this.children.map(c=>c.textContent).join('');}
 append(...nodes){this.children.push(...nodes);}
 replaceChildren(...nodes){this.children=nodes;this._text='';}
 setAttribute(k,v){this.attributes[k]=String(v);}
 getAttribute(k){return this.attributes[k];}
 matches(){return false;}
}
const elements=new Map(),find=id=>{if(!elements.has(id)){const e=new Element();e.id=id;elements.set(id,e);}return elements.get(id);};
const groups={};
for(const name of ['capture','speed','offset']){
 groups[name]=[...html.matchAll(new RegExp('data-'+name+'="(-?\\d+)"','g'))].map(m=>{const b=new Element();b.dataset[name]=m[1];return b;});
}
for(const [id,label,key] of [['preview','previewLabel','ESPACE'],['air','airLabel','ENTRÉE / D']]){
 const kbd=new Element('kbd');kbd.textContent=key;find(id).append(find(label),kbd);
}
const listeners={},docListeners={},actions=[];
const status={armed:true,air:false,playing:false,ready:false,auto:true,hasClip:true,canCapture:true,angles:Array.from({length:8},(_,i)=>'CAM '+(i+1)+' · NDI'),angle:0,canSelectAngle:true,canSeek:true,canRestart:true,canPlayback:true,canAir:true,returning:false,scrubbing:false,seek:250,positionMs:2500,bufferSeconds:60,durationMs:10000,speed:50,message:'8 angles prêts',info:'8/8 caméras HIGH'};
const document={
 getElementById:find,createElement:t=>new Element(t),fullscreenElement:null,
 documentElement:{requestFullscreen:async()=>{document.fullscreenElement=document.documentElement;docListeners.fullscreenchange();}},
 exitFullscreen:async()=>{document.fullscreenElement=null;docListeners.fullscreenchange();},
 addEventListener:(k,fn)=>docListeners[k]=fn,
 querySelectorAll:selector=>{const m=/^\[data-(capture|speed|offset)\]$/.exec(selector);return m?groups[m[1]]:[];},
 querySelector:selector=>{const m=/^\[data-(capture|speed|offset)="(-?\d+)"\]$/.exec(selector);return m&&groups[m[1]].find(e=>e.dataset[m[1]]===m[2]);}
};
const opened=[],screenListeners={},store=new Map();
const primary={label:"Tactile",left:0,top:0,width:1920,height:1080,availLeft:0,availTop:0,availWidth:1920,availHeight:1040,isPrimary:true};
const secondary={label:"Multiview",left:-1280,top:0,width:1280,height:720,availLeft:-1280,availTop:0,availWidth:1280,availHeight:720,isPrimary:false};
const screenDetails={screens:[primary,secondary],currentScreen:primary,addEventListener:(k,fn)=>screenListeners[k]=fn};
const sandbox={document,window:{addEventListener:(k,fn)=>listeners[k]=fn,getScreenDetails:async()=>screenDetails,
open(url,name,features){const w={url,name,features,opener:{},closed:false,close(){this.closed=true},location:{replace(v){w.target=v}}};opened.push(w);return w}},
localStorage:{getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v)},location:{href:'https://regie:8766/production-obs/replay-web'},performance:{now:()=>1000},
 console,setTimeout:()=>1,clearTimeout(){},setInterval:()=>1,clearInterval(){},AbortSignal,URL,
 fetch:async(url,options)=>{
  assert.equal(url,'/api/production-obs/replay-control');
  if(options.method==='POST'){
   const a=JSON.parse(options.body);actions.push(a);
   if(a.action==='air'){status.air=true;status.canAir=false;status.canCapture=false;}
   if(a.action==='direct'){status.air=false;status.canAir=true;status.canCapture=true;}
   if(a.action==='angle')status.angle=a.value;
   if(a.action==='speed')status.speed=a.value;
   if(a.action==='preview')status.playing=!status.playing;
   if(a.action==='capture')status.durationMs=a.value*1000;
   if(a.action.startsWith('sync_step:')&&status.canSync){const r=status.syncCameras.find(r=>r.name===a.action.slice(10));if(r)r.ms+=a.value;}
   if(a.action.startsWith('sync_set:')&&status.canSync){const r=status.syncCameras.find(r=>r.name===a.action.slice(9));if(r)r.ms=a.value;}

  }
  return {ok:true,json:async()=>({...status})};
 }
};
const context=vm.createContext(sandbox);
vm.runInContext(script.slice(0,script.lastIndexOf('disconnected();poll();'))+'\n globalThis.testControls=controls;',context);
sandbox.testControls({...status});
const settle=()=>new Promise(r=>setImmediate(r));
async function key(key,expected,options={}){
 const before=actions.length;let prevented=false;
 listeners.keydown({key,target:find('seek'),preventDefault(){prevented=true;},stopImmediatePropagation(){},...options});
 await settle();
 if(expected){assert.ok(prevented,key+' must prevent default focus/slider action');assert.deepEqual(actions[before],expected,key);}
 else assert.equal(actions.length,before,key+' must not send command');
}
(async()=>{
 for(const n of [1,3,5,7,8]){
  sandbox.testControls({...status,angles:status.angles.slice(0,n)});
  assert.equal(find('angles').children.length,n);
 }
 assert.equal(find('angles').children.length,8);
 assert.equal(find('angles').children[0].children[1].textContent,'1 / &');
 assert.equal(find('angles').children[7].children[1].textContent,'8 / _');
 // Independent per-camera synchronization with stable camera identity.
 status.syncCameras=[{name:'HONOR',ms:0},{name:'S21 (CAM1)',ms:0}];status.canSync=true;status.syncLimit=2000;
 sandbox.testControls({...status});find('syncCamera').value='S21 (CAM1)';find('syncCamera').onchange();
 find('syncPlus40').onclick();await settle();
 assert.deepEqual(actions.at(-1),{action:'sync_step:S21 (CAM1)',value:40});
 assert.equal(find('syncValue').textContent,'+40 ms');assert.equal(status.syncCameras[0].ms,0);
 find('syncMinus10').onclick();await settle();assert.equal(find('syncValue').textContent,'+30 ms');
 status.canSync=false;sandbox.testControls({...status});const syncCount=actions.length;
 find('syncPlus40').onclick();await settle();assert.equal(actions.length,syncCount);
 status.canSync=true;sandbox.testControls({...status});find('syncReset').onclick();await settle();
 assert.equal(find('syncValue').textContent,'0 ms');assert.deepEqual(actions.at(-1),{action:'sync_set:S21 (CAM1)',value:0});
 await key('ArrowUp',{action:'step',value:1});
 await key('ArrowDown',{action:'step',value:-1});
 await key('ArrowLeft',{action:'offset',value:-1});
 await key('ArrowRight',{action:'offset',value:5},{shiftKey:true});
 await key('8',{action:'angle',value:7},{code:'Numpad8'});
 await key('é',{action:'angle',value:1},{code:'Digit2'});
 await key('x',{action:'capture',value:5});
 await key('c',{action:'capture',value:10});
 await key('v',{action:'capture',value:15});
 for(const [k,value] of [['f',25],['g',50],['h',75],['j',100]])await key(k,{action:'speed',value});
 await key(' ',{action:'preview',value:0});
 assert.equal(find('previewLabel').textContent,'PAUSE');
 assert.equal(find('preview').children[1].textContent,'ESPACE');
 await key('Enter',{action:'air',value:0});
 await key('Enter',{action:'direct',value:0});
 await key('r',{action:'restart',value:0});
 await key('Enter',null,{repeat:true});
 await key('c',null,{ctrlKey:true});
 document.querySelector('[data-speed="50"]').onclick();await settle();
 assert.deepEqual(actions.at(-1),{action:'speed',value:50});
 assert.equal(document.querySelector('[data-speed="50"]').getAttribute('aria-pressed'),'true');
 status.auto=false;sandbox.testControls({...status});
 assert.equal(find('airLabel').textContent,'PROPOSER REPLAY');
 assert.equal(find('air').children[1].textContent,'ENTRÉE / D');
 find('full').onclick();await settle();
 assert.equal(find('full').textContent,'QUITTER PLEIN ÉCRAN');
 find('full').onclick();await settle();
 assert.equal(find('full').textContent,'PLEIN ÉCRAN');
 status.angleAvailable=[true,true,true,false,true,true,true,true];
 status.angleStatus=['','','','Avant le début de cet angle','','','',''];
 sandbox.testControls({...status});
 assert.equal(find('angles').children[3].children[2].textContent,'Avant le début de cet angle');
 assert.equal(find('angles').children[3].disabled,false);
 status.air=true;sandbox.testControls({...status});
 assert.equal(find('angles').children[3].disabled,true);
 await key('4',null);
 status.angleAvailable[3]=true;status.angleStatus[3]='Angle partiel';sandbox.testControls({...status});
 assert.equal(find('angles').children[3].disabled,false);
 await key('4',{action:'angle',value:3});
 assert.match(html,/main\{width:100%;/);
 assert.match(html,/\.deck\{display:grid;grid-template-columns:minmax\(0,\.92fr\) minmax\(0,1\.12fr\) minmax\(0,1fr\)/);
 assert.match(html,/\.replayBottom\{position:sticky;bottom:0/);
 assert.ok(html.indexOf('id="live"')<html.indexOf('id="seek"'));
 await find('identifyScreens').onclick();
 assert.equal(find('monitorScreen').children.length,2);
 assert.match(find('monitorScreen').children[1].textContent,/Multiview.*1280 × 720/);
 assert.equal(find('monitorScreen').disabled,false);
 find('openMonitor').onclick();
 assert.equal(opened.length,1);
 assert.match(opened[0].features,/left=-1280,top=0,width=1280,height=720/);
 assert.equal(opened[0].target,'https://regie:8766/production-obs/multiview');
 assert.equal(opened[0].opener,null);
 find('monitorScreen').value=find('monitorScreen').children[0].value;find('monitorScreen').onchange();
 assert.equal(opened.length,2);assert.equal(opened[0].closed,true);assert.match(opened[1].features,/left=0,top=0,width=1920,height=1040/);
 screenDetails.screens=[primary];screenListeners.screenschange();
 assert.equal(find('monitorScreen').children.length,1);
 sandbox.window.open=()=>null;find('openMonitor').onclick();assert.match(find('screenNotice').textContent,/pop-up/);assert.equal(opened[1].closed,false);
 console.log('Replay Régie : commandes d’origine, écrans détectés, positionnement, changement, débranchement et pop-up bloquée OK.');
})().catch(e=>{console.error(e);process.exit(1)});
