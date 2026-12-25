/* Exercise the row editor's add, reorder, remove, persistence and page limit. */
'use strict';
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(path.join(__dirname,'..','templates-obs.html'),'utf8');
const script=html.split('<script>')[1].split('</script>')[0];
class Element {
 constructor(tag='div'){this.tagName=tag;this.children=[];this.dataset={};this.value='';this.disabled=false;}
 get firstElementChild(){return this.children[0];}
 get previousElementSibling(){return this.parentElement?.children[this.parentElement.children.indexOf(this)-1];}
 get nextElementSibling(){return this.parentElement?.children[this.parentElement.children.indexOf(this)+1];}
 append(...nodes){for(const node of nodes){node.remove();node.parentElement=this;this.children.push(node);}}
 remove(){if(this.parentElement){const siblings=this.parentElement.children;siblings.splice(siblings.indexOf(this),1);this.parentElement=null;}}
 replaceChildren(...nodes){for(const node of [...this.children])node.remove();this.append(...nodes);}
 insertBefore(node,reference){node.remove();const index=this.children.indexOf(reference);assert.ok(index>=0);node.parentElement=this;this.children.splice(index,0,node);}
 setAttribute(){}
 focus(){this.focused=true;}
 querySelectorAll(selector){const matches=node=>selector==='input'?node.tagName==='input':selector.startsWith('[data-move=')?node.dataset.move===selector.slice(11,-1):false;return this.children.flatMap(node=>[...(matches(node)?[node]:[]),...node.querySelectorAll(selector)]);}
 querySelector(selector){return this.querySelectorAll(selector)[0];}
}
const elements=new Map(),document={
 createElement:tag=>new Element(tag),
 getElementById:id=>{if(!elements.has(id))elements.set(id,new Element());return elements.get(id);}
};
const end=script.indexOf('let countTouched=false;');
assert.ok(end>0);
vm.runInNewContext(script.slice(0,end)+`
 const snapshot=key=>JSON.stringify(tableData(key));
 restoreTables({standings:[{team:'CSHB',played:12,points:24,goals_for:304,goals_against:280},{team:'Troyes',played:11,points:21}],
  upcoming_matches:[{date:'2027-01-03',time:'16:00',home:'CSHB',away:'Troyes'}]});
 const body=q('standingsRows');
 assert.equal(body.children.length,2);
 assert.equal(tableData('standings')[0].goals_for,'304');
 assert.equal(tableData('standings')[0].goals_against,'280');
 assert.equal(body.children[0].firstElementChild.textContent,'1');
 assert.equal(body.children[0].querySelector('[data-move=up]').disabled,true);
 body.children[1].querySelector('[data-move=up]').onclick();
 assert.equal(tableData('standings')[0].team,'Troyes');
 assert.equal(body.children[0].firstElementChild.textContent,'1');
 body.children[0].querySelector('[data-move=down]').onclick();
 assert.equal(tableData('standings')[0].team,'CSHB');
 body.children[1].querySelector('[data-move=remove]').onclick();
 assert.equal(tableData('standings').length,1);
 q('addStandings').onclick();
 assert.equal(body.children.length,2);
 assert.equal(body.children[1].querySelector('input').focused,true);
 assert.equal(tableData('standings').length,1);
 body.children[1].querySelector('input').value='Reims';
 assert.equal(tableData('standings')[1].team,'Reims');
 const config=JSON.parse(JSON.stringify({standings:tableData('standings'),upcoming_matches:tableData('upcoming_matches')}));
 const before=snapshot('standings'),matches=snapshot('upcoming_matches');
 restoreTables(config);
 assert.equal(snapshot('standings'),before);
 assert.equal(snapshot('upcoming_matches'),matches);
 for(let i=0;i<40;i++)q('addStandings').onclick();
 assert.equal(body.children.length,36);
 assert.equal(q('addStandings').disabled,true);
 body.children[35].querySelector('[data-move=remove]').onclick();
 assert.equal(q('addStandings').disabled,false);
 restoreTables({});
 assert.equal(tableData('standings').length,0);
 assert.equal(tableData('upcoming_matches').length,0);
 `,{document,assert});
assert.match(script,/d\.standings=tableData\('standings'\)/);
assert.match(script,/const fields=\[[^\]]*'event_time'/);
assert.match(html,/id="event_time" type="time"/);
assert.match(script,/d\.upcoming_matches=tableData\('upcoming_matches'\)/);
assert.match(script,/function applyProfile\(row\)\{[^}]*restoreTables\(d\)/);
assert.match(script,/d\.ffhb_url=q\('ffhb_url'\)\.value\.trim\(\)/);
assert.match(script,/d\.ffhb_auto=q\('ffhb_auto'\)\.checked/);
assert.match(html,/id="previewCalibration"/);
assert.match(script,/q\('previewCalibration'\)\.onclick=\(\)=>preview\('Multiview – contrôle synchro et couleurs'\)/);
assert.match(script,/s\.clean\?\[\]:s\.overlay\.layout/);
assert.match(html,/id="presenter_camera"/);
assert.match(html,/id="presenter_name"/);
assert.match(script,/d\.presenter_camera=Number\(q\('presenter_camera'\)\.value\)/);
assert.match(script,/d\.presenter_camera\?\?d\.interview_camera\?\?2/);
assert.match(html,/id="pause_ocr" type="checkbox"/);
assert.match(script,/pause_ocr:pack==='sport'&&q\('pause_ocr'\)\.checked/);
assert.match(script,/q\('pause_ocr'\)\.onchange=\(\)=>\{syncPauseMode\(\);preview\('Pause'\)/);
const pauseStart=script.indexOf('function syncPauseMode()'),pauseEnd=script.indexOf('function switchPack(',pauseStart);
const pauseFields={pause_ocr:{checked:false},pause_minutes:{value:'15'},pauseOCRRow:{},pauseModeHelp:{}};
vm.runInNewContext(script.slice(pauseStart,pauseEnd)+`
 syncPauseMode();assert.equal(q('pauseOCRRow').hidden,false);assert.equal(q('pause_minutes').disabled,false);
 q('pause_ocr').checked=true;syncPauseMode();assert.equal(q('pause_minutes').disabled,true);assert.match(q('pauseModeHelp').textContent,/Dernière valeur|dernière valeur/);
 pack='interview';syncPauseMode();assert.equal(q('pauseOCRRow').hidden,true);assert.equal(q('pause_minutes').disabled,false);
 pack='sport';syncPauseMode();assert.equal(q('pause_minutes').disabled,true);assert.equal(q('pause_minutes').value,'15');
 `,{assert,q:id=>pauseFields[id],pack:'sport'});
const camStart=script.indexOf('function syncCameras()'),camEnd=script.indexOf("q('camera_count').onchange",camStart);
const camFields={camera_count:{value:'4'}};
for(let i=1;i<=8;i++){camFields['cameraRow'+i]={};camFields['cam_name'+i]={value:i===4?'Présentateur':''};}
for(const id of ['interview_camera','presenter_camera','wide_camera','seven_camera'])camFields[id]={value:'',options:[],replaceChildren(){this.options=[];},append(option){this.options.push(option);}};
vm.runInNewContext(script.slice(camStart,camEnd)+`
 syncCameras();
 assert.equal(q('presenter_camera').options.length,4);
 assert.equal(q('presenter_camera').options[3].label,'Caméra 4 · Présentateur');
 q('presenter_camera').value='4';q('camera_count').value='2';syncCameras();assert.equal(q('presenter_camera').value,'2');
 `,{assert,q:id=>camFields[id],Option:function(label,value){this.label=label;this.value=value;}});
const ffhbStart=script.indexOf('let standingsRowsUrl=');
const ffhbEnd=script.indexOf('function profileStatus(',ffhbStart);
assert.ok(ffhbStart>0&&ffhbEnd>ffhbStart);
const fields={ffhb_url:{value:'https://www.ffhandball.fr/test'},ffhb_auto:{checked:true},ffhbStatus:{style:{}},syncFFHB:{}};
let data=[{team:'Manuel'}],calls=0,mode='ok';
const context={assert,q:id=>fields[id],pack:'sport',busy:false,plan:null,active:0,
 saveFFHBPreference:async()=>{},setBusy:()=>{},tableData:()=>data,restoreTable:(_,rows)=>{data=rows;},preview:async()=>{},setInterval:()=>{},
 api:async req=>{calls++;assert.equal(req.action,'ffhb_standings');assert.equal(req.url,fields.ffhb_url.value);if(mode==='error')throw Error('FFHB indisponible');return {standings:[{team:'FFHB',goals_for:'278',goals_against:'256'}],updated:1000,error:mode==='stale'?'Service indisponible':'',stale:mode==='stale'};}};
(async()=>{
 vm.runInNewContext(script.slice(ffhbStart,ffhbEnd),context);
 await fields.syncFFHB.onclick();assert.equal(data[0].team,'FFHB');assert.equal(data[0].goals_for,'278');assert.equal(calls,1);
 data=[{team:'Correction'}];mode='error';await fields.syncFFHB.onclick();assert.equal(data[0].team,'Correction');assert.match(fields.ffhbStatus.textContent,/conservées/);
 mode='stale';await fields.syncFFHB.onclick();assert.equal(data[0].team,'Correction');assert.match(fields.ffhbStatus.textContent,/Dernières données valides/);
 fields.ffhb_auto.checked=false;fields.ffhb_url.onchange();assert.equal(calls,3);
 console.log('Sport template row editor and FFHB synchronization: OK');
})().catch(err=>{console.error(err);process.exitCode=1;});
const fixtureStart=script.indexOf('const fixturesHelp='),fixtureEnd=script.indexOf('function switchPack(',fixtureStart);
assert.ok(fixtureStart>0&&fixtureEnd>fixtureStart);
const pool='https://www.ffhandball.fr/competitions/saison-2026-2027-22/national/nationale-2-feminine-2026-2027-32609/poule-191246';
const fixtureFields={ffhb_fixtures_url:{value:pool+'/journee-10/'},ffhb_fixtures_auto:{checked:true},ffhb_day:{value:'10'},fixturesStatus:{style:{}},syncFixtures:{},prevDay:{},nextDay:{}};
let fixtureRows=[],fixtureError=false;
const fixtureContext={assert,q:id=>fixtureFields[id],pack:'sport',busy:false,plan:null,active:0,
 saveFFHBPreference:async()=>{},setBusy:()=>{},tableData:()=>fixtureRows,restoreTable:(_,rows)=>{fixtureRows=rows;},preview:async()=>{},setInterval:()=>{},
 api:async req=>{assert.equal(req.action,'ffhb_fixtures');if(fixtureError)throw Error('FFHB indisponible');return {upcoming_matches:[{home:'J'+req.url.match(/journee-(\d+)/)[1],away:'Visiteur'}],updated:1000,stale:false};}};
(async()=>{
 vm.runInNewContext(script.slice(fixtureStart,fixtureEnd),fixtureContext);
 await fixtureFields.syncFixtures.onclick();assert.equal(fixtureRows[0].home,'J10');
 await fixtureFields.nextDay.onclick();assert.equal(fixtureRows[0].home,'J11');assert.equal(fixtureFields.ffhb_day.value,'11');
 fixtureError=true;await fixtureFields.nextDay.onclick();assert.equal(fixtureRows[0].home,'J11');
 assert.throws(()=>vm.runInNewContext('fixturesSelectionReady()',fixtureContext),/Actualise la journée/);
 fixtureError=false;await fixtureFields.prevDay.onclick();assert.equal(fixtureRows[0].home,'J11');
 vm.runInNewContext('fixturesSelectionReady()',fixtureContext);
 console.log('FFHB calendar selection and failure guard: OK');
})().catch(err=>{console.error(err);process.exitCode=1;});
const prefStart=script.indexOf('const ffhbSaved='),prefEnd=script.indexOf('function setBusy(',prefStart);
const prefFields={ffhb_url:{value:pool+'/classements/'},ffhb_fixtures_url:{value:pool+'/journee-10/'},ffhb_auto:{checked:true},ffhb_fixtures_auto:{checked:true},ffhbPrefStatus:{style:{}}};
let savedPreferences=[];
const prefContext={q:id=>prefFields[id],profileId:'template-1',syncDayInput:()=>{},fetch:async(url,options)=>{
 assert.equal(url,'/api/templates-obs');assert.equal(options.keepalive,true);
 savedPreferences.push(JSON.parse(options.body));return {ok:true,json:async()=>({ok:true})};
}};
(async()=>{
 vm.runInNewContext(script.slice(prefStart,prefEnd),prefContext);
 await vm.runInNewContext("saveFFHBPreference('ffhb_url')",prefContext);
 await vm.runInNewContext("saveFFHBPreference('ffhb_url')",prefContext);
 assert.equal(savedPreferences.length,1);assert.equal(savedPreferences[0].id,'template-1');
 assert.equal(savedPreferences[0].value,pool+'/classements/');
 vm.runInNewContext("restoreFFHBPreferences({ffhb_fixtures_url:'"+pool+"/journee-11/',ffhb_fixtures_auto:false})",prefContext);
 assert.equal(prefFields.ffhb_fixtures_url.value,pool+'/journee-11/');
 assert.equal(prefFields.ffhb_fixtures_auto.checked,false);
 console.log('FFHB preferences auto-save and restore: OK');
})().catch(err=>{console.error(err);process.exitCode=1;});
