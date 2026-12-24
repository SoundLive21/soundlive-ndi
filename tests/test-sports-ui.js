/* DOM-level regression tests for the handball graphics and quick choices. */
'use strict';
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(path.join(__dirname,'..','sports-live.html'),'utf8');
class Element {
 constructor(tag='div'){
  this.tagName=tag;this.children=[];this.dataset={};this.attributes={};this.value='';this.hidden=false;this.className='';
  this.style={setProperty:(name,value)=>{this.style[name]=value;}};
  this.classList={add:cls=>{this.className+=' '+cls;},toggle:(cls,force)=>{const set=new Set(this.className.split(/\s+/).filter(Boolean));if(force)set.add(cls);else set.delete(cls);this.className=[...set].join(' ');}};
 }
 set textContent(value){this._text=String(value);this.children=[];}
 get textContent(){return (this._text||'')+this.children.map(c=>c.textContent).join('');}
 set id(value){this._id=value;elements.set(value,this);}
 get id(){return this._id;}
 append(...children){for(const c of children)c.parentElement=this;this.children.push(...children);}
 replaceChildren(...children){this.children=[];this._text='';this.append(...children);}
 animate(){this.animations=(this.animations||0)+1;}
 setAttribute(name,value){this.attributes[name]=String(value);}
 getAttribute(name){return this.attributes[name];}
 querySelectorAll(selector){
  if(selector==='.team-correction button')return [];
  if(selector==='.player-pick')return this.children.flatMap(c=>[...(c.className.split(' ').includes('player-pick')?[c]:[]),...c.querySelectorAll(selector)]);
  assert.equal(selector,'button[data-value]');
  return this.children.flatMap(c=>[...(c.tagName==='button'&&c.dataset.value!==undefined?[c]:[]),...c.querySelectorAll(selector)]);
 }
 querySelector(selector){assert.equal(selector,'legend');return this.legend||(this.legend=new Element('legend'));}
}
const elements=new Map();
const doc={
 getElementById(id){if(!elements.has(id))elements.set(id,new Element());return elements.get(id);},
 createElement(tag){return new Element(tag);}
};
assert.match(html,/\.court\{[^}]*background:[^}]*var\(--team\)/);
assert.match(html,/\.full\.formation-graphic\{[^}]*background:[^}]*var\(--team\)/);
const script=html.split('<script>')[1].split('</script>')[0];
const logic=script.slice(0,script.indexOf('document.documentElement.classList.add(mode);'));
assert.ok(logic.length>0);
const adminHtml=html.slice(html.indexOf('<main id="admin"'),html.indexOf('<main id="operator"'));
for(const id of ['adminDiffusion','sevenPanel','adminRoster','adminConfig','preview','program','prepare','publish','hide','adminReturnDirect','sevenPrepare','sevenStart','sevenDirect','matchScoreHost','controlStatus','editTeams']){
 assert.equal([...adminHtml.matchAll(new RegExp('id="'+id+'"','g'))].length,1,id+' must be unique');
}
assert.match(adminHtml,/<footer class="panel admin-command-bar"[\s\S]*id="publish"[\s\S]*id="hide"/);
assert.match(html,/#admin\{max-width:none;width:100%/);
assert.match(html,/#admin \.admin-command-bar\{position:sticky;bottom:0/);
assert.match(adminHtml,/id="adminFullscreen"/);
assert.match(html,/id="operatorFullscreen"/);
assert.match(html,/document\.addEventListener\('keydown',handleAdminKey,true\)/);
assert.match(html,/document\.addEventListener\('fullscreenchange',updateFullscreenButton\)/);

assert.match(html,/function sevenPoll\(\)\{if\(sevenBusy\|\|sevenPolling\|\|!state\)return/);

// The operator's two dynamic mounts must not replace the central stats panel.
const operatorHtml=html.slice(html.indexOf('<main id="operator"'),html.indexOf('<div id="output"'));
assert.match(operatorHtml,/id="operatorHome"[\s\S]*id="opTitle"[\s\S]*id="operatorAway"[\s\S]*id="operatorLastEntry"/);
assert.match(html,/#operator\{max-width:none;[^}]*width:100%/);
assert.match(html,/grid-template-areas:"home stats away"/);
assert.match(html,/grid-template-areas:"home away" "stats stats"/);
assert.match(html,/grid-template-areas:"home" "away" "stats"/);
for(const id of ['operatorTeams','operatorHome','operatorAway','opTitle','statControls','operatorLastEntry','numberEntry','operatorHistory','posHome','posAway','posPause','opStatus']){
 assert.equal([...operatorHtml.matchAll(new RegExp('id="'+id+'"','g'))].length,1,id+' must be unique');
}
const sandbox={document:doc,location:{pathname:'/sport-control'},assert,console,performance:{now:()=>1000}};
vm.runInNewContext(logic+`
const mockPlayer=(i)=>({id:'player'+i,number:i,name:'Joueur '+i,position:'ARG',height_cm:187,weight_kg:84.5,age:25,starter:true});
const mockTeam={name:'Domicile',color:'#1689bb',players:Array.from({length:20},(_,i)=>mockPlayer(i+1))};
const stage=node('div','stage');
for(const count of [1,2,5,6,9,12,13,20]){
 render(stage,{kind:'roster',team:mockTeam,players:mockTeam.players.slice(0,count),portrait_mode:'avatars'});
 const r=stage.children[0].children[2];
 assert.equal(r.children.length,count);
 assert.equal(r.style['--rows'],String(Math.max(6,Math.ceil(count/2))));
 assert.equal(r.children[0].style.gridColumn,'1');
 if(count>1)assert.equal(r.children[Math.ceil(count/2)].style.gridColumn,'2');
 assert.ok(r.children[0].textContent.includes('Arrière gauche · 25 ans · 1,87 m · 84,5 kg'));
}
for(const kind of ['staff','referees','officials']){
 for(const count of [1,3,8,12]){
  render(stage,{kind,team:mockTeam,people:Array.from({length:count},(_,i)=>({name:'Personne '+i,role:'Chronométreur'})),portrait_mode:'avatars'});
  const g=stage.children[0],grid=g.children[2];
  assert.equal(grid.style['--rows'],'6');assert.equal(grid.children.length,count);
  assert.ok(grid.children[0].textContent.includes('Chronométreur'));
 }
}
render(stage,{kind:'seven',portrait_mode:'avatars',players:[{team:mockTeam,player:{...mockPlayer(7),seven_stats:{scored:3,missed:1}}},{team:{name:'Extérieur',color:'#b23445'},player:{...mockPlayer(12),position:'GB',seven_stats:{saved:2,conceded:3}}}]});
assert.ok(stage.textContent.includes('JET DE 7 MÈTRES'));
assert.ok(stage.textContent.includes('3/4 · 75 %'));
assert.ok(stage.textContent.includes('2/5 · 40 %'));
assert.ok(stage.textContent.includes('VS'));
assert.ok(stage.textContent.includes('MARQUÉS3'));
assert.ok(stage.textContent.includes('MANQUÉS1'));
assert.ok(stage.textContent.includes('ARRÊTÉS2'));
assert.ok(stage.textContent.includes('ENCAISSÉS3'));
const zeroDuel={kind:'seven',portrait_mode:'none',players:[{team:mockTeam,player:{...mockPlayer(7),seven_stats:{scored:0,missed:0}}},{team:{name:'Extérieur',color:'#b23445'},player:{...mockPlayer(12),position:'GB',seven_stats:{saved:0,conceded:0}}}]};
render(stage,zeroDuel);
assert.ok(stage.textContent.includes('0/0 · —'));
assert.ok(stage.textContent.includes('MARQUÉS0'));
const existingDuel=stage.children[0];
zeroDuel.players[0].player.seven_stats.scored=1;
render(stage,zeroDuel);
assert.equal(stage.children[0],existingDuel);
assert.ok(stage.textContent.includes('1/1 · 100 %'));
const summary={kind:'seven_summary',teams:[
 {name:'Domicile',color:'#1689bb',collective:{seven_scored:3,seven_missed:1}},
 {name:'Extérieur',color:'#b23445',collective:{seven_scored:2,seven_missed:3}}]};
render(stage,summary);
assert.ok(stage.textContent.includes('JETS DE 7 MÈTRES'));
const recapGraphic=stage.children[0], recapCard=recapGraphic.children[0];
assert.equal(recapGraphic.className,'graphic'); // never an opaque full-screen graphic
assert.equal(recapCard.className,'stats-card seven-summary'); // reuse lower-third placement
assert.equal(recapGraphic.children.length,1);
const recapTeams=recapCard.children[1];
assert.equal(recapTeams.children.length,2);
assert.equal(recapTeams.children[0].style['--side'],'#1689bb');
assert.equal(recapTeams.children[1].style['--side'],'#b23445');
assert.equal(recapTeams.children[0].children[1].children.length,4);
assert.ok(recapCard.children[0].textContent.includes('TOTAL MATCH'));
assert.ok(stage.textContent.includes('75 %'));
assert.ok(stage.textContent.includes('40 %'));
assert.ok(stage.textContent.includes('5 / 9 réussis · 56 %'));
assert.ok(stage.textContent.includes('4TENTÉS3MARQUÉS1MANQUÉS75 %RÉUSSITE'));
assert.ok(stage.textContent.includes('5TENTÉS2MARQUÉS3MANQUÉS40 %RÉUSSITE'));
summary.teams[0].collective={seven_scored:0,seven_missed:0};
summary.teams[1].collective={seven_scored:0,seven_missed:0};
render(stage,summary);
assert.ok(stage.textContent.includes('0 / 0 réussis · —'));
assert.ok(!stage.textContent.includes('NaN'));
assert.ok(!stage.textContent.includes('0 %'));
const exclusions={kind:'suspension_summary',teams:[
 {name:'Domicile',color:'#1689bb',suspensions:3},
 {name:'Extérieur',color:'#b23445',suspensions:2}]};
render(stage,exclusions);
const exclusionGraphic=stage.children[0],exclusionCard=exclusionGraphic.children[0];
assert.equal(exclusionGraphic.className,'graphic');
assert.equal(exclusionCard.className,'stats-card seven-summary suspension-summary');
assert.equal(exclusionGraphic.children.length,1);
const exclusionTeams=exclusionCard.children[1];
assert.equal(exclusionTeams.children.length,2);
assert.equal(exclusionTeams.children[0].style['--side'],'#1689bb');
assert.equal(exclusionTeams.children[1].style['--side'],'#b23445');
assert.equal(exclusionTeams.children[0].children[1].children.length,3);
assert.equal(exclusionTeams.children[0].children[1].style['--summary-cols'],'3');
assert.ok(exclusionCard.children[0].textContent.includes('EXCLUSIONS DE 2 MINUTES'));
assert.ok(exclusionCard.children[0].textContent.includes('5 exclusions · 10 min'));
assert.ok(exclusionTeams.children[0].textContent.includes('3EXCLUSIONS6 minTEMPS SANCTIONNÉ60 %PART DES EXCLUSIONS'));
assert.ok(exclusionTeams.children[1].textContent.includes('2EXCLUSIONS4 minTEMPS SANCTIONNÉ40 %PART DES EXCLUSIONS'));
exclusions.teams[0].suspensions=exclusions.teams[1].suspensions=0;
render(stage,exclusions);
assert.ok(stage.textContent.includes('0 exclusions · 0 min'));
assert.ok(stage.textContent.includes('0EXCLUSIONS0 minTEMPS SANCTIONNÉ—PART DES EXCLUSIONS'));
assert.ok(!stage.textContent.includes('NaN'));
exclusions.teams[0].suspensions=1;
render(stage,exclusions);
assert.ok(stage.textContent.includes('1 exclusion · 2 min'));
assert.ok(stage.textContent.includes('100 %PART DES EXCLUSIONS'));
assert.ok(stage.textContent.includes('0 %PART DES EXCLUSIONS'));
render(stage,null);assert.equal(stage.children.length,0);
const summaryTeams=(a,b)=>[{name:'Domicile',color:'#1689bb',stats:a},{name:'Extérieur',color:'#b23445',stats:b}];
for(const [kind,heading,a,b,homeText,awayText,totalText,columns] of [
 ['possession_summary','POSSESSION DE BALLE',{possession_seconds:65},{possession_seconds:25},'01:05TEMPS72 %POSSESSION','00:25TEMPS28 %POSSESSION','TEMPS MESURÉ01:30',2],
 ['substitution_summary','CHANGEMENTS DE JOUEURS',{substitutions:6},{substitutions:2},'6CHANGEMENTS75 %PART DES CHANGEMENTS','2CHANGEMENTS25 %PART DES CHANGEMENTS','TOTAL MATCH8',2],
 ['timeout_summary','TEMPS MORTS',{timeouts:2},{timeouts:1},'2TEMPS MORTS67 %PART DES TEMPS MORTS','1TEMPS MORTS33 %PART DES TEMPS MORTS','TOTAL MATCH3',2],
 ['card_summary','CARTONS',{yellow_cards:1,red_cards:2,blue_cards:0},{yellow_cards:1,red_cards:0,blue_cards:0},'1 · 50 %JAUNES2 · 100 %ROUGES0 · —BLEUS','1 · 50 %JAUNES0 · 0 %ROUGES0 · —BLEUS','2 J · 2 R · 0 B',3],
 ['turnover_summary','PERTES DE BALLE',{turnovers:3},{turnovers:4},'3PERTES DE BALLE43 %PART DES PERTES','4PERTES DE BALLE57 %PART DES PERTES','TOTAL MATCH7',2],
 ['keeper_summary','BUTS PRIS ET ARRÊTS',{goals_conceded:3,saves:2},{goals_conceded:4,saves:1},'3BUTS PRIS2ARRÊTS40 %TAUX D’ARRÊTS','4BUTS PRIS1ARRÊTS20 %TAUX D’ARRÊTS','7 buts pris · 3 arrêts',3],
 ['interception_summary','INTERCEPTIONS',{steals:3},{steals:1},'3INTERCEPTIONS75 %PART DES INTERCEPTIONS','1INTERCEPTIONS25 %PART DES INTERCEPTIONS','TOTAL MATCH4',2],
 ['shot_summary','TIRS ET EFFICACITÉ',{goals:4,shots:6},{goals:3,shots:4},'6TIRS4MARQUÉS2MANQUÉS67 %EFFICACITÉ','4TIRS3MARQUÉS1MANQUÉS75 %EFFICACITÉ','7 / 10 marqués · 70 %',4]
]){
 render(stage,{kind,teams:summaryTeams(a,b)});
 const g=stage.children[0],card=g.children[0],teams=card.children[1];
 assert.equal(g.className,'graphic');assert.equal(card.className,'stats-card seven-summary collective-summary');
 assert.ok(card.children[0].textContent.includes(heading));assert.ok(card.children[0].textContent.includes(totalText));
 assert.ok(teams.children[0].textContent.includes(homeText));assert.ok(teams.children[1].textContent.includes(awayText));
 assert.equal(teams.children[0].children[1].style['--summary-cols'],String(columns));
 const live={kind,teams:summaryTeams({...a,[Object.keys(a)[0]]:a[Object.keys(a)[0]]+1},b)};
 patchStatistics(stage,live);
 assert.equal(stage.children[0],g); // no entrance replay
 const fresh=node('div');render(fresh,live);
 assert.equal(stage.textContent,fresh.textContent);

}
render(stage,{kind:'possession_summary',teams:summaryTeams({possession_seconds:0},{possession_seconds:0})});
assert.ok(stage.textContent.includes('00:00TEMPS—POSSESSION'));assert.ok(!stage.textContent.includes('NaN'));
render(stage,{kind:'shot_summary',teams:summaryTeams({goals:0,shots:0},{goals:3,shots:2})});
assert.ok(stage.textContent.includes('0TIRS0MARQUÉS0MANQUÉS—EFFICACITÉ'));
assert.ok(stage.textContent.includes('2TIRS3MARQUÉS—MANQUÉS—EFFICACITÉ'));
assert.ok(!stage.textContent.includes('NaN'));
const score={kind:'score_summary',event:'Coupe de handball',event_date:'2026-12-22',teams:summaryTeams({},{}),scores:{home:'23',away:'19',clock:'25:40',period:'2'}};
render(stage,score);
assert.equal(stage.children[0].className,'graphic');
assert.equal(stage.children[0].children[0].className,'stats-card score-summary');
assert.ok(stage.textContent.includes('Coupe de handball22/12/2026'));
score.event_time='20:30';render(stage,score);assert.ok(stage.textContent.includes('22/12/2026 · 20h30'));
assert.ok(stage.textContent.includes('Domicile2355 % · PART DES BUTS25:402PExtérieur1945 % · PART DES BUTS'));
score.scores={home:'—',away:'—',clock:'—',period:'—'};
render(stage,score);assert.ok(stage.textContent.includes('Domicile—— · PART DES BUTS——Extérieur—— · PART DES BUTS'));assert.ok(!stage.textContent.includes('—P'));
score.scores={home:'0',away:'0',clock:'00:00',period:'1'};
render(stage,score);assert.ok(stage.textContent.includes('Domicile0— · PART DES BUTS'));assert.ok(stage.textContent.includes('Extérieur0— · PART DES BUTS'));
score.scores={home:'23',away:'—',clock:'25:40',period:'2'};
render(stage,score);assert.ok(stage.textContent.includes('Domicile23— · PART DES BUTS'));assert.ok(stage.textContent.includes('Extérieur—— · PART DES BUTS'));
assert.equal(matchShares([1,7]).join(','),'13 %,87 %');
assert.equal(matchShares([0,5]).join(','),'0 %,100 %');
assert.equal(matchShares([0,0]).join(','),'—,—');
assert.equal(matchShares([0,-1]).join(','),'—,—');
assert.equal(saveEfficiency({saves:0,goals_conceded:0}),'—');
assert.equal(saveEfficiency({saves:3,goals_conceded:0}),'100 %');
assert.equal(saveEfficiency({saves:0,goals_conceded:3}),'0 %');
for(const [kind,key,label] of [['turnover_summary','turnovers','PART DES PERTES'],['interception_summary','steals','PART DES INTERCEPTIONS']]){
 render(stage,{kind,teams:summaryTeams({[key]:0},{[key]:0})});
 assert.ok(stage.textContent.includes('—'+label));assert.ok(!stage.textContent.includes('NaN'));
}
render(stage,{kind:'keeper_summary',teams:summaryTeams({saves:0,goals_conceded:0},{saves:0,goals_conceded:0})});
assert.ok(stage.textContent.includes('—TAUX D’ARRÊTS'));assert.ok(!stage.textContent.includes('NaN'));
syncMatchInfo({event:'Match test',event_date:'2026-12-22',event_time:'20:30',score_host:'cam-1'});
assert.equal(q('matchEvent').value,'Match test');assert.equal(q('matchScoreHost').value,'cam-1');assert.equal(q('matchTime').value,'20:30');
q('matchEvent').value='Nom saisi';
syncMatchInfo({event:'Match test',event_date:'2026-12-22',event_time:'20:30',score_host:'cam-1'});
assert.equal(q('matchEvent').value,'Nom saisi'); // do not overwrite an unsaved edit on a poll
assert.equal(playerMeta({position:'DC'}),'Demi-centre');
assert.equal(playerMeta({position:'P',height_cm:190}),'Pivot · 1,90 m');
assert.equal(playerMeta({position:'GB',height_cm:172,weight_kg:82.5,age:21}),'Gardien · 21 ans · 1,72 m · 82,5 kg');
assert.equal(playerMeasures({height_cm:172,weight_kg:null}),'1,72 m');
assert.equal(playerMeasures({weight_kg:84}),'84 kg');
render(stage,{kind:'formation',team:mockTeam,players:positions.map((position,i)=>({...mockPlayer(i+1),position})),portrait_mode:'avatars'});
const court=stage.children[0].children.find(c=>c.className==='court');
const keeper=court.children[1];
assert.equal(keeper.style.top,'81%');
assert.ok(keeper.textContent.includes('Gardien'));
assert.ok(keeper.textContent.includes('25 ans · 1,87 m · 84,5 kg'));
assert.equal(court.children[4].style.top,'57%');
assert.ok(stage.children[0].className.includes('formation-graphic'));
assert.equal(stage.children[0].style['--team'],mockTeam.color);
assert.equal(stage.children[0].style['--team-ink'],contrastInk(mockTeam.color));
assert.equal(contrastInk('#ffffff'),'#000000');
assert.equal(contrastInk('#ffdd00'),'#000000');
assert.equal(contrastInk('#000000'),'#ffffff');
assert.equal(contrastInk('#a52041'),'#ffffff');
for(const color of ['#ffdd00','#a52041','#ffffff']){
 render(stage,{kind:'formation',team:{...mockTeam,color},players:positions.map((position,i)=>({...mockPlayer(i+1),position})),portrait_mode:'none'});
 assert.equal(stage.children[0].style['--team'],color);
 assert.equal(stage.children[0].style['--team-ink'],contrastInk(color));
}
render(stage,{kind:'roster',team:mockTeam,players:mockTeam.players.slice(0,7),portrait_mode:'none'});
assert.ok(!stage.children[0].className.includes('formation-graphic'));


const away={name:'Extérieur',color:'#a52041',players:[{id:'away1',number:5,name:'Joueur extérieur',position:'AD'}]};
state={teams:[mockTeam,away]};
q('teamSelect').value='0';q('kind').value='stats';
syncAdmin();
assert.equal(q('playerSelectButtons').children.length,20);
assert.equal(q('playerSelectButtons').children[0].textContent,'1Joueur 1Arrière gauche&');
const second=q('playerSelectButtons').children[1];second.onclick();
assert.equal(q('playerSelect').value,'player2');assert.equal(second.getAttribute('aria-pressed'),'true');
syncAdmin();assert.equal(q('playerSelect').value,'player2');assert.equal(q('playerSelectButtons').children[1],second);
q('teamSelectButtons').children[1].onclick();
assert.equal(q('teamSelect').value,'1');assert.equal(q('playerSelect').value,'away1');
assert.ok(q('playerSelectButtons').children[0].textContent.includes('Ailier droit'));
q('kind').value='comparison';syncAdmin();
assert.equal(q('teamLabel').hidden,true);assert.equal(q('comparisonChoices').hidden,false);
assert.equal(q('homePlayerButtons').children.length,20);assert.equal(q('awayPlayerButtons').children.length,1);
q('kind').value='seven_summary';syncAdmin();
assert.equal(q('teamLabel').hidden,true);assert.equal(q('portraitLabel').hidden,true);
assert.equal(q('playerLabel').hidden,true);assert.equal(q('comparisonChoices').hidden,true);
q('kind').value='suspension_summary';syncAdmin();
for(const id of ['teamLabel','portraitLabel','playerLabel','comparisonChoices','ageLabel','heightLabel','weightLabel'])assert.equal(q(id).hidden,true);
for(const kind of ['score_summary','possession_summary','turnover_summary','keeper_summary','interception_summary','shot_summary','substitution_summary','card_summary','timeout_summary']){
 q('kind').value=kind;syncAdmin();
 for(const id of ['teamLabel','portraitLabel','playerLabel','comparisonChoices','ageLabel','heightLabel','weightLabel'])assert.equal(q(id).hidden,true);
 assert.equal(q('scoreRecapOptions').hidden,kind!=='score_summary');
}
q('kind').value='officials';syncAdmin();
assert.equal(q('teamLabel').hidden,true);assert.equal(q('comparisonChoices').hidden,true);
assert.equal(q('heightLabel').hidden,true);assert.equal(q('weightLabel').hidden,true);assert.equal(q('portraitLabel').hidden,false);
q('kind').value='formation';syncAdmin();assert.equal(q('weightLabel').hidden,false);
choiceButtons('kind',HABILLAGES);
assert.equal(q('kindButtons').children.length,3);
assert.equal(q('kindButtons').children[0].children[0].textContent,'Présentation des équipes et officiels');
const kindButtons=q('kindButtons').querySelectorAll('button[data-value]');
assert.equal(kindButtons.length,HABILLAGES.length);
kindButtons.find(b=>b.dataset.value==='card_summary').onclick();
assert.equal(q('kind').value,'card_summary');
assert.equal(kindButtons.filter(b=>b.getAttribute('aria-pressed')==='true').length,1);
// Switching tabs does not rebuild the monitor, reset selections or interrupt live.
const oldPollScore=pollScoreSources,oldSevenPoll=sevenPoll;
let configPolls=0,jetPolls=0;pollScoreSources=()=>{configPolls++;};sevenPoll=()=>{jetPolls++;};
q('matchEvent').value='Saisie non enregistrée';q('displayDuration').value='10';
const previewStage=q('preview'),programStage=q('program'),existingKind=q('kind').value;
selectAdminTab('config');
assert.equal(q('adminConfig').hidden,false);assert.equal(q('adminDiffusion').hidden,true);assert.equal(q('adminTabConfig').getAttribute('aria-pressed'),'true');assert.equal(configPolls,1);
selectAdminTab('seven');assert.equal(q('sevenPanel').hidden,false);assert.equal(jetPolls,1);
selectAdminTab('roster');assert.equal(q('adminRoster').hidden,false);assert.equal(q('sevenPanel').hidden,true);
selectAdminTab('diffusion');assert.equal(q('adminDiffusion').hidden,false);
assert.equal(q('preview'),previewStage);assert.equal(q('program'),programStage);assert.equal(q('kind').value,existingKind);
assert.equal(q('matchEvent').value,'Saisie non enregistrée');assert.equal(q('displayDuration').value,'10');
pollScoreSources=oldPollScore;sevenPoll=oldSevenPoll;
// The return-to-live control remains available outside the jet tab.
sevenObs={sevenAir:true,sevenBusy:false,sevenCameras:[{id:1,label:'CAM1'}]};
updateSevenButtons();assert.equal(q('adminReturnDirect').hidden,false);assert.equal(q('adminReturnDirect').disabled,false);assert.equal(q('adminObsStatus').dataset.status,'air');
sevenObs.sevenBusy=true;updateSevenButtons();assert.equal(q('adminReturnDirect').disabled,true);
sevenObs={sevenAir:false,sevenBlocked:true,sevenCameras:[{id:1,label:'CAM1'}]};updateSevenButtons();assert.equal(q('adminReturnDirect').hidden,true);assert.equal(q('adminObsStatus').dataset.status,'blocked');
sevenObs=null;updateSevenButtons();assert.equal(q('adminObsStatus').textContent,'OBS · État indisponible');
const previousAdminState=state,previousDeadline=programDeadline;
state={...state,program:{kind:'possession_summary'}};programDeadline=8000;
selectAdminTab('roster');updateAirStatus();
assert.equal(q('adminGlobalAirStatus').textContent,'PROGRAMME · DIFFUSÉ · 7 s');
assert.equal(q('adminGlobalAirStatus').dataset.status,'air');
programDeadline=1000;updateAirStatus();
assert.equal(q('adminGlobalAirStatus').textContent,'PROGRAMME · MASQUÉ');
state=previousAdminState;programDeadline=previousDeadline;selectAdminTab('diffusion');


syncMatchContext({group:'current',groups:[{id:'current',info:{event:'Match actuel',event_date:'2026-12-22',score_host:'cam-1'}},{id:'old',info:{event:'Ancien match',event_date:'2026-12-21',score_host:'cam-2'}}],info:{event:'Match actuel',event_date:'2026-12-22',score_host:'cam-1'},hosts:['cam-1']});
assert.equal(q('matchEvent').value,'Match actuel');
assert.ok(q('matchMetadata').textContent.includes('22/12/2026'));
q('matchGroup').value='old';selectMatchGroup();
assert.equal(q('matchScoreHost').value,'cam-2');
assert.equal(q('configMatchMetadata').textContent,q('matchMetadata').textContent);
assert.equal(q('configMatchScoreStatus').textContent,q('matchScoreStatus').textContent);
assert.equal(matchDirty,true);assert.equal(matchManual,false);
q('displayDuration').value='0';choiceButtons('displayDuration',[{value:'0',label:'Jusqu’à MASQUER'},{value:'5',label:'5 secondes'}]);
q('displayDurationButtons').children[1].onclick();assert.equal(q('displayDuration').value,'5');
// Staff selection in the preparation and entry screens; no team-level card/7m entry.
const staffMember={id:'staff-1',name:'Coach Test',role:'Entraîneur',stats:{suspensions:1,yellow_cards:1,red_cards:0,blue_cards:0}};
mockTeam.staff=[staffMember];
q('teamSelect').value='0';q('kind').value='stats';syncAdmin();
const staffChoice=q('playerSelectButtons').children.find(b=>b.dataset.value==='staff-1');
assert.ok(staffChoice.textContent.includes('STAFFCoach TestEntraîneur'));
staffChoice.onclick();assert.equal(q('playerSelect').value,'staff-1');
assert.equal(q('weightLabel').hidden,true);
assert.equal(q('homePlayerButtons').children.length,20);
assert.equal(Object.keys(teamStatNames).join(','),'turnovers,substitutions,timeouts');
state.unassigned_cards=[{yellow_cards:1},{}];
selectedSide=0;selectedPlayer='staff-1';
assert.equal(selectedSubject().staff,true);
q('opTitle').parentElement=node('div','panel');
renderStats();
assert.ok(q('opTitle').getAttribute('aria-label').includes('STAFF · Coach Test · Entraîneur'));
assert.equal(q('opTitle').children[0].textContent,'STAFF');
assert.equal(q('statControls').children.length,1); // staff discipline controls only
const discipline=q('statControls').children[0];
assert.equal(discipline.children.length,4);
assert.ok(discipline.textContent.includes('Carton jaune'));
assert.ok(!discipline.textContent.includes('TIR MARQUÉ'));
assert.ok(discipline.textContent.includes('Attribuer ancien (1)'));
let sent=null;command=data=>{sent=data;};
discipline.children[1].children[2].children[1].onclick();
assert.equal(sent.action,'stat');assert.equal(sent.player,'staff-1');assert.equal(sent.key,'yellow_cards');
discipline.children[1].children[3].onclick();
assert.equal(sent.action,'assign_card');assert.equal(sent.player,'staff-1');
render(stage,{kind:'stats',team:mockTeam,player:staffMember,staff_member:true,portrait_mode:'avatars'});
assert.ok(stage.textContent.includes('STAFFCoach Test'));
assert.ok(stage.textContent.includes('Carton jaune'));
assert.ok(!stage.textContent.includes('Efficacité au tir'));
assert.ok(!stage.textContent.includes('undefined'));
const sanctionStage=node('div','sanction-stage');
const sanction={kind:'sanction',key:'red_cards',label:'CARTON ROUGE',team:mockTeam,person:{id:'player7',number:7,name:'Nathan Dubois',staff:false}};
renderSanction(sanctionStage,sanction);
assert.equal(sanctionStage.hidden,false);
assert.ok(sanctionStage.textContent.includes('CARTON ROUGEN° 7Nathan DuboisDomicile'));
assert.equal(sanctionStage.children[0].dataset.key,'red_cards');
assert.equal(sanctionStage.children[0].style['--side'],mockTeam.color);
renderSanction(sanctionStage,{...sanction,key:'suspensions',label:'EXCLUSION 2 MIN',person:{name:'Coach Test',staff:true,role:'Entraîneur'}});
assert.ok(sanctionStage.textContent.includes('EXCLUSION 2 MINSTAFFCoach TestDomicile · Entraîneur'));
renderSanction(sanctionStage,{...sanction,key:'goals',label:'BUT',stats:{goals:2,shots:3}});
assert.ok(sanctionStage.textContent.includes('2 / 3BUTS / TIRS67 %EFFICACITÉ'));
renderSanction(sanctionStage,{...sanction,key:'goals',label:'BUT',stats:{goals:3,shots:2}});
assert.ok(sanctionStage.textContent.includes('3 / 2BUTS / TIRS—EFFICACITÉ'));
renderSanction(sanctionStage,{kind:'timeout',key:'timeouts',label:'TEMPS MORT',team:mockTeam,number:2,half:2,remaining:1});
assert.ok(sanctionStage.textContent.includes('TEMPS MORT N° 2Domicile2E MI-TEMPS · 1 TEMPS MORT RESTANT'));
assert.equal(sanctionStage.children[0].style['--side'],mockTeam.color);
assert.ok(!sanctionStage.textContent.includes('undefined'));
state.timeouts={half:2,mode:'auto',source:'ocr',teams:[{total:2,remaining:1,match_remaining:1,unknown:0},{total:2,remaining:0,match_remaining:0,unknown:0}]};
updateTimeoutControls();
assert.equal(q('timeoutHalfAuto').getAttribute('aria-pressed'),'true');
assert.equal(q('teamValue0timeouts').textContent,'2 / 3');
assert.equal(q('teamPlus0timeouts').disabled,false);
assert.equal(q('teamPlus1timeouts').disabled,true);
assert.ok(q('timeoutPeriodStatus').textContent.includes('Détectée par OCR'));
renderSanction(sanctionStage,null);assert.equal(sanctionStage.hidden,true);
const counts={goals:1,shots:2,assists:0,saves:0,steals:0,suspensions:0,yellow_cards:0,red_cards:0,blue_cards:0};
const individual={kind:'stats',team:mockTeam,player:{...mockPlayer(7),stats:counts,seven_stats:{scored:1,missed:1,saved:0,conceded:0}},portrait_mode:'avatars'};
render(stage,individual);
const original=stage.children[0],values=original.children[0].children[1].children;
assert.equal(values.length,8);
assert.equal(values.map(v=>v.children[1].textContent).join('|'),'Buts/Tirs|7 m|Passes décisives|Arrêts|Interceptions|Exclusions 2 min|Efficacité au tir|Cartons J / R / B');
const shots=values[0].children[0],seven=values[1].children[0];
assert.equal(shots.textContent,'1/2');assert.equal(seven.textContent,'1/2');
patchStatistics(stage,{...individual,player:{...individual.player,stats:{...counts,goals:2}}});
assert.equal(stage.children[0],original);assert.equal(values[0].children[0],shots);
assert.equal(shots.textContent,'2/2');assert.equal(shots.animations,1);
assert.equal(seven.textContent,'1/2');assert.equal(seven.animations,undefined);
patchStatistics(stage,{...individual,player:{...individual.player,stats:{...counts,goals:2},seven_stats:{...individual.player.seven_stats,scored:2}}});
assert.equal(shots.animations,1);
assert.equal(seven.textContent,'2/3');assert.equal(seven.animations,1);
assert.equal(stage.children[0],original);
render(stage,{...individual,player:{...individual.player,position:'GB',seven_stats:{scored:9,missed:0,saved:1,conceded:3}}});
assert.equal(stage.children[0].children[0].children[1].children[1].textContent,'1/47 m arrêtés');
render(stage,{...individual,player:{...individual.player,seven_stats:{scored:0,missed:0}}});
assert.equal(stage.children[0].children[0].children[1].children[1].children[0].textContent,'0/0');
render(stage,{...individual,player:{...individual.player,seven_stats:undefined}});
assert.equal(stage.children[0].children[0].children[1].children[1].children[0].textContent,'—');
const comparison={kind:'comparison',portrait_mode:'none',players:[
 {team:mockTeam,player:{...mockPlayer(7),stats:{...counts,goals:2,shots:3},seven_stats:{scored:1,missed:1}}},
 {team:away,player:{...mockPlayer(8),stats:{...counts,goals:4,shots:6},seven_stats:{scored:2,missed:1}}}
]};
render(stage,comparison);
const comparisonRoot=stage.children[0],comparisonRows=comparisonRoot.children.slice(2);
assert.equal(comparisonRows.length,8);
assert.equal(comparisonRows.map(r=>r.children[1].textContent).join('|'),'Buts/Tirs|7 m|Passes décisives|Arrêts|Interceptions|Exclusions 2 min|Efficacité au tir|Cartons (J / R / B)');
assert.equal(comparisonRows[0].children[0].textContent,'2/3');
assert.equal(comparisonRows[0].children[2].textContent,'4/6');
assert.equal(comparisonRows[1].children[0].textContent,'1/2');
assert.equal(comparisonRows[1].children[2].textContent,'2/3');
comparison.players[1].player.seven_stats.missed++;
patchStatistics(stage,comparison);
assert.equal(stage.children[0],comparisonRoot);
assert.equal(comparisonRows[1].children[2].textContent,'2/4');
assert.equal(comparisonRows[1].children[2].animations,1);
comparison.players[1].player.stats.shots++;
patchStatistics(stage,comparison);
assert.equal(comparisonRows[0].children[2].textContent,'4/7');
comparison.players[1].player.position='GB';
comparison.players[1].player.seven_stats={scored:9,missed:0,saved:3,conceded:2};
render(stage,comparison);
assert.equal(stage.children[0].children[3].children[1].textContent,'7 m · marqués ↔ arrêtés');
assert.equal(stage.children[0].children[3].children[2].textContent,'3/5');
comparison.players[0].player.position='GB';comparison.players[0].player.seven_stats={saved:0,conceded:0};
render(stage,comparison);
assert.equal(stage.children[0].children[3].children[1].textContent,'7 m arrêtés');
assert.equal(stage.children[0].children[3].children[0].textContent,'0/0');
const all={kind:'match',teams:summaryTeams(counts,counts).map(t=>({...t,collective:{turnovers:0,substitutions:0,timeouts:0,seven_scored:0,seven_missed:0},possession_seconds:0}))};
render(stage,all);const matchRoot=stage.children[0],bar=matchRoot.children[3];
assert.equal(bar.children[0].style.width,'0%');
all.teams[0].possession_seconds=3;all.teams[1].possession_seconds=1;
patchStatistics(stage,all);
assert.equal(stage.children[0],matchRoot);
assert.equal(bar.children[0].style.width,'75%');assert.equal(bar.children[1].style.width,'25%');
assert.ok(stage.textContent.includes('00:03 · 75 %'));
render(stage,null);patchStatistics(stage,all);assert.equal(stage.children.length,0);
// Keyboard routing: physical AZERTY slots, jersey entry, team/staff
// selection, modifier precedence and suppression of key auto-repeat.
const keyboardTeam=(side)=>({name:'Équipe '+side,color:'#126789',players:[...Array(12)].map((_,i)=>({id:side+'p'+i,number:i+10,name:'Joueur '+(i+10),stats:{...counts},seven_stats:{scored:0,missed:0,saved:0,conceded:0}})).reverse(),staff:[{id:side+'s0',name:'Coach',role:'Coach',stats:{suspensions:0}}]});
state={teams:[keyboardTeam(0),keyboardTeam(1)],team_stats:[{turnovers:0},{turnovers:0}],stat_edit_revision:10};
// Render the three-column console and exercise the real touch actions.
const centerPanel=q('opTitle').parentElement;
centerPanel.append(q('opTitle'),q('statControls'));
q('operatorTeams').replaceChildren(q('operatorHome'),centerPanel,q('operatorAway'));
selectedSide=0;selectedPlayer='0p0';syncOperator();
for(const [i,mount] of [[0,'operatorHome'],[1,'operatorAway']]){
 const side=q(mount).children[0];
 assert.equal(side.id,'operatorTeam'+i);
 assert.equal(side.querySelectorAll('.player-pick').length,13);
 assert.equal(side.children[side.children.length-1].className,'operator-collective');
}
assert.equal(q('operatorTeams').children[1],centerPanel);
assert.equal(q('opTitle').children[0].textContent,'10');
const stats=q('statControls');
assert.equal(stats.children[0].children.length,3);
assert.ok(stats.children[0].textContent.includes('Buts / Tirs1/2'));
assert.equal(stats.children[2].children.length,3);
assert.equal(stats.children[3].children.length,4);
assert.equal(stats.children[4].children.length,4);
const corrections=stats.children[5];
assert.equal(corrections.open,false);assert.equal(corrections.children[1].children.length,6);
corrections.open=true;renderStats();
assert.equal(stats.children[5].open,true);
stats.children[1].children[0].children[0].onclick();assert.equal(sent.action,'shot');assert.equal(sent.player,'0p0');
stats.children[3].children[0].onclick();assert.equal(sent.action,'seven_event');assert.equal(sent.key,'scored');
stats.children[5].children[1].children[2].children[2].children[1].onclick();assert.equal(sent.action,'seven_stat');assert.equal(sent.key,'scored');
q('operatorAway').children[0].querySelectorAll('.player-pick').find(b=>b.dataset.player==='1s0').onclick();
assert.equal(selectedSide,1);assert.equal(selectedPlayer,'1s0');
assert.equal(stats.children.length,1);assert.equal(stats.children[0].className,'discipline-controls');
syncOperator();assert.equal(q('operatorTeams').children[1],centerPanel);
// A larger roster must grow naturally rather than hide players/staff.
const standardPlayers=state.teams[0].players,standardStaff=state.teams[0].staff;
state.teams[0].players=[...standardPlayers,...Array.from({length:8},(_,i)=>({...standardPlayers[0],id:'extra'+i,number:30+i}))];
state.teams[0].staff=[...standardStaff,...Array.from({length:7},(_,i)=>({...standardStaff[0],id:'extraStaff'+i}))];
syncOperator();assert.equal(q('operatorHome').children[0].querySelectorAll('.player-pick').length,28);
state.teams[0].players=standardPlayers;state.teams[0].staff=standardStaff;syncOperator();
operatorLastPlayer.fill('');operatorCorrectionsOpen=false;
selectedSide=0;selectedPlayer='0p0';updateTeamControls();
assert.ok(q('operatorTeam0').className.includes('is-active-team'));
assert.equal(q('operatorTeamSelect0').getAttribute('aria-pressed'),'true');
assert.equal(q('operatorTeamActive0').textContent,'ÉQUIPE ACTIVE');
selectedSide=1;updateTeamControls();
assert.ok(!q('operatorTeam0').className.includes('is-active-team'));
assert.ok(q('operatorTeam1').className.includes('is-active-team'));
assert.equal(q('operatorTeamActive1').textContent,'ÉQUIPE ACTIVE');
updateTeamControls=()=>{};renderStats=()=>{};message=()=>{};
command=data=>{sent=data;};
function keypress(key,code,extra={}){let prevented=false;handleOperatorKey({key,code,target:node('button'),preventDefault(){prevented=true;},...extra});return prevented;}
assert.ok(keypress('e','KeyE'));assert.equal(selectedSide,1);
assert.ok(keypress('=','Equal'));assert.equal(selectedPlayer,'1p11');
assert.ok(keypress('&','Digit1'));assert.equal(selectedPlayer,'1p0');
assert.ok(keypress('n','KeyN'));assert.equal(numberPickPending,true);
assert.ok(keypress('&','Digit1',{target:q('playerNumber')}));
assert.ok(keypress('é','Digit2',{target:q('playerNumber')}));
assert.ok(keypress('Enter','Enter',{target:q('playerNumber')}));assert.equal(selectedPlayer,'1p2');assert.equal(numberPickPending,false);
assert.ok(keypress('m','KeyM'));assert.equal(sent.action,'shot');assert.equal(sent.player,'1p2');
assert.ok(keypress('M','KeyM',{shiftKey:true}));assert.equal(sent.action,'seven_event');assert.equal(sent.key,'scored');
assert.ok(keypress('E','KeyE',{shiftKey:true}));assert.equal(sent.key,'conceded');assert.equal(selectedSide,1);
const last=sent;assert.ok(keypress('m','KeyM',{repeat:true}));assert.equal(sent,last);
assert.ok(keypress('s','KeyS'));assert.equal(staffPickPending,true);
assert.ok(keypress('&','Digit1'));assert.equal(selectedPlayer,'1s0');assert.equal(staffPickPending,false);
assert.ok(keypress('j','KeyJ'));assert.equal(sent.key,'yellow_cards');
const sanctionAction=sent;assert.ok(keypress('m','KeyM'));assert.equal(sent,sanctionAction);
assert.ok(keypress('d','KeyD'));assert.equal(selectedSide,0);
const possessionPlayer=selectedPlayer;
assert.ok(keypress('ArrowRight','ArrowRight'));assert.equal(sent.action,'possession');assert.equal(sent.team,1);
assert.equal(selectedSide,0);assert.equal(selectedPlayer,possessionPlayer);
assert.ok(keypress('e','KeyE'));assert.equal(selectedSide,1);
assert.ok(keypress('ArrowLeft','ArrowLeft'));assert.equal(sent.action,'possession');assert.equal(sent.team,0);
assert.equal(selectedSide,1);assert.equal(selectedPlayer,'1s0');
assert.ok(keypress('s','KeyS'));assert.equal(staffPickPending,true);
assert.ok(keypress(' ','Space'));assert.equal(sent.action,'possession');assert.equal(sent.team,null);assert.equal(staffPickPending,true);
const stoppedPossession=sent;assert.ok(keypress('ArrowRight','ArrowRight',{repeat:true}));assert.equal(sent,stoppedPossession);
assert.ok(!keypress('ArrowLeft','ArrowLeft',{target:node('input')}));assert.equal(sent,stoppedPossession);
assert.ok(keypress('Escape','Escape'));assert.ok(keypress('d','KeyD'));assert.equal(selectedPlayer,possessionPlayer);
assert.ok(keypress('t','KeyT'));assert.equal(sent.action,'team_stat');assert.equal(sent.key,'timeouts');
const beforeKeyboard=state,afterKeyboard={...state,stat_edit_revision:11,team_stats:[{turnovers:1},{turnovers:0}]};
recordOperatorAction(beforeKeyboard,afterKeyboard,{action:'team_stat',team:0,key:'turnovers',delta:1},false);
state=afterKeyboard;
updateOperatorHistory();assert.ok(q('operatorLastEntry').textContent.includes('Pertes de balle'));
assert.equal(operatorUndoStack.length,1);assert.ok(keypress('z','KeyZ',{ctrlKey:true}));assert.equal(sent.delta,-1);assert.equal(sent.expected_stat_revision,11);
const undoneKeyboard={...beforeKeyboard,stat_edit_revision:12};
recordOperatorAction(afterKeyboard,undoneKeyboard,sent,true);
assert.equal(operatorUndoStack.length,0);

// Director keyboard commands use exactly the same buttons as touch.
// Prefixes must not accidentally fall through to a live command.
pollScoreSources=()=>{};sevenPoll=()=>{};selectAdminTab('diffusion');
choiceButtons('kind',HABILLAGES,syncAdmin);choiceButtons('displayDuration',adminDurationOptions);
assert.equal(new Set(HABILLAGES.map(h=>h.shortcut)).size,HABILLAGES.length);
const adminButtons=q('kindButtons').querySelectorAll('button[data-value]');
for(const h of HABILLAGES)assert.ok(adminButtons.find(b=>b.dataset.value===h.value).textContent.includes(h.keyHint));
const calls=[];for(const id of ['prepare','publish','hide','sevenPrepare','sevenStart','adminReturnDirect']){
 q(id).onclick=()=>calls.push(id);q(id).disabled=false;q(id).hidden=false;
}
function adminKeypress(key,code,extra={}){let prevented=false;handleAdminKey({key,code,target:node('button'),preventDefault(){prevented=true;},...extra});return prevented;}
assert.ok(adminKeypress('h','KeyH'));assert.equal(adminPrefix,'habillage');
assert.ok(adminKeypress('f','KeyF'));assert.equal(q('kind').value,'stats');assert.equal(adminTab,'diffusion');
assert.ok(adminKeypress('e','KeyE'));assert.equal(q('teamSelect').value,'1');
assert.ok(adminKeypress('=','Equal'));assert.equal(q('playerSelect').value,'1p11');
assert.ok(adminKeypress('n','KeyN'));assert.equal(adminNumberPick.side,1);
assert.ok(adminKeypress('&','Digit1',{target:q('adminPlayerNumber')}));
assert.ok(adminKeypress('é','Digit2',{target:q('adminPlayerNumber')}));
assert.ok(adminKeypress('Enter','Enter',{target:q('adminPlayerNumber')}));assert.equal(q('playerSelect').value,'1p2');assert.equal(adminNumberPick,null);
assert.ok(adminKeypress('s','KeyS'));assert.ok(adminKeypress('&','Digit1'));assert.equal(q('playerSelect').value,'1s0');
assert.ok(adminKeypress('h','KeyH'));assert.ok(adminKeypress('g','KeyG'));assert.equal(q('kind').value,'comparison');
assert.ok(adminKeypress('d','KeyD'));assert.ok(q('homePlayerLabel').className.includes('admin-key-target'));
assert.ok(adminKeypress('=','Equal'));assert.equal(q('homePlayer').value,'0p11');
assert.ok(adminKeypress('e','KeyE'));assert.ok(adminKeypress('é','Digit2'));assert.equal(q('awayPlayer').value,'1p1');
assert.ok(adminKeypress('t','KeyT'));assert.ok(adminKeypress('"','Digit3'));assert.equal(q('displayDuration').value,'5');
assert.ok(adminKeypress('p','KeyP'));assert.equal(calls.at(-1),'prepare');
previewId='test-admin-preview';adminPreparedId=previewId;adminPreparedKey=adminSelectionKey();
assert.ok(adminKeypress('Enter','Enter'));assert.equal(calls.at(-1),'publish');
const publishedCount=calls.length;
assert.ok(adminKeypress('Enter','Enter',{repeat:true}));assert.equal(calls.length,publishedCount);
assert.ok(adminKeypress('&','Digit1'));assert.ok(adminKeypress('Enter','Enter'));assert.equal(calls.length,publishedCount); // stale preview
assert.ok(!adminKeypress('m','KeyM',{target:node('input')}));assert.equal(calls.length,publishedCount);
assert.ok(!adminKeypress('Enter','Enter',{target:node('summary')}));assert.equal(calls.length,publishedCount);
assert.ok(adminKeypress('h','KeyH'));assert.ok(adminKeypress('p','KeyP'));assert.equal(q('kind').value,HABILLAGES[15].value);assert.equal(calls.length,publishedCount);
assert.ok(adminKeypress('h','KeyH'));assert.ok(adminKeypress('Enter','Enter'));assert.equal(calls.length,publishedCount);
assert.ok(adminKeypress('m','KeyM'));assert.equal(calls.at(-1),'hide');
assert.ok(adminKeypress('j','KeyJ'));assert.equal(adminTab,'seven');
q('sevenTeam').value='0';syncSevenPlayers();
sevenCameraInitialized=false;syncSevenObs({sevenAir:false,sevenBusy:false,sevenCameras:[{id:1,label:'CAM1'},{id:2,label:'CAM2'}]});
assert.ok(adminKeypress('e','KeyE'));assert.equal(q('sevenTeam').value,'1');
assert.ok(adminKeypress('é','Digit2'));assert.equal(q('sevenShooter').value,'1p1');
assert.ok(adminKeypress('g','KeyG'));assert.ok(adminKeypress('&','Digit1'));assert.equal(q('sevenKeeper').value,'0p0');
assert.ok(adminKeypress('g','KeyG'));assert.ok(adminKeypress('n','KeyN'));assert.equal(adminNumberPick.id,'sevenKeeper');
q('adminPlayerNumber').value='12';assert.ok(adminKeypress('Enter','Enter',{target:q('adminPlayerNumber')}));assert.equal(q('sevenKeeper').value,'0p2');
assert.ok(adminKeypress('a','KeyA'));assert.ok(adminKeypress('é','Digit2'));assert.equal(q('sevenCamera').value,'2');
assert.ok(adminKeypress('p','KeyP'));assert.equal(calls.at(-1),'sevenPrepare');
q('sevenStart').disabled=false;assert.ok(adminKeypress('Enter','Enter'));assert.equal(calls.at(-1),'sevenStart');
sevenObs={sevenAir:true,sevenBusy:false,sevenCameras:[{id:2,label:'CAM2'}]};updateSevenButtons();
assert.ok(adminKeypress('o','KeyO'));assert.equal(adminTab,'roster');
assert.ok(adminKeypress('r','KeyR'));assert.equal(calls.at(-1),'adminReturnDirect');
assert.ok(!adminKeypress('Enter','Enter'));assert.equal(calls.at(-1),'adminReturnDirect');
assert.ok(adminKeypress('k','KeyK'));assert.equal(adminTab,'config');
assert.ok(!adminKeypress('j','KeyJ',{target:node('textarea')}));assert.equal(adminTab,'config');
document.fullscreenElement={};updateFullscreenButton();assert.equal(q('adminFullscreen').getAttribute('aria-pressed'),'true');
assert.ok(q('adminFullscreen').textContent.includes('QUITTER'));document.fullscreenElement=null;updateFullscreenButton();assert.equal(q('adminFullscreen').getAttribute('aria-pressed'),'false');

`,sandbox);
// OBS browser output: a new data revision must not create another timer.
let now=0,timerId=0;const timers=new Map();
const outputSandbox={document:doc,location:{pathname:'/sport-live/example'},assert,console,
 performance:{now:()=>now},setTimeout:(fn,delay)=>{timers.set(++timerId,{fn,delay});return timerId;},
 clearTimeout:id=>timers.delete(id)};
vm.runInNewContext(logic+`
const graphic={kind:'seven_summary',teams:[{name:'A',color:'#1689bb',collective:{seven_scored:1,seven_missed:1}},{name:'B',color:'#c73448',collective:{seven_scored:1,seven_missed:0}}]};
const first={revision:1,program_revision:1,stats_revision:'a',graphic,program_remaining:5};
apply(first);const root=q('output').children[0],timer=programTimer,deadline=programDeadline;
graphic.teams[0].collective.seven_scored=2;
apply({...first,stats_revision:'b',program_remaining:3});
assert.equal(q('output').children[0],root);assert.equal(programTimer,timer);assert.equal(programDeadline,deadline);
assert.ok(q('output').textContent.includes('2MARQUÉS'));
`,outputSandbox);
const timeout=[...timers.values()][0];assert.equal(timeout.delay,5000);
now=5000;timeout.fn();
vm.runInNewContext(`
assert.equal(q('output').children.length,0);
apply({...first,stats_revision:'c',program_remaining:0});
assert.equal(q('output').children.length,0);
apply({...first,revision:2,program_revision:2,graphic:null,stats_revision:''});
assert.equal(q('output').children.length,0);
`,outputSandbox);
const fullscreenDoc={...doc,fullscreenElement:null};
fullscreenDoc.documentElement={requestFullscreen:async()=>{fullscreenDoc.fullscreenElement=fullscreenDoc.documentElement;}};
fullscreenDoc.exitFullscreen=async()=>{fullscreenDoc.fullscreenElement=null;};
const fullscreenSandbox={document:fullscreenDoc,location:{pathname:'/sport-control'},assert,console};
const fullscreenTest=vm.runInNewContext(logic+`
(async()=>{
 await toggleSportsFullscreen();
 assert.equal(document.fullscreenElement,document.documentElement);assert.equal(q('adminFullscreen').getAttribute('aria-pressed'),'true');
 await toggleSportsFullscreen();
 assert.equal(document.fullscreenElement,null);assert.equal(q('adminFullscreen').getAttribute('aria-pressed'),'false');
})()
`,fullscreenSandbox);
fullscreenTest.then(()=>console.log('sports UI: graphics, operator/director keyboard and fullscreen OK')).catch(error=>{console.error(error);process.exitCode=1;});
