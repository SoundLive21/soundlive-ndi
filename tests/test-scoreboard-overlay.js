"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "..", "tableau.py"), "utf8");
const plain = value => JSON.parse(JSON.stringify(value));
function extract(start, end) {
    const a=source.indexOf(start);
    const b=source.indexOf(end,a);
    assert(a>=0 && b>a);
    return source.slice(a,b);
}
function testPenaltyRows() {
    const context=vm.createContext({
        penaltyField:field=>field.startsWith("penalty_"),
        document:{createElement:()=>({textContent:""})}
    });
    vm.runInContext(extract("function scoreText(node,value)", "\n function updateScores"),context);
    const span={children:[],replaceChildren(){this.children=[];},append(child){this.children.push(child);}};
    const node={dataset:{scoreField:"penalty_home"},firstChild:span};
    const rows=()=>span.children.map(child=>child.textContent);
    context.scoreText(node,"N° 7 · 1:42\n0:38");
    assert.deepEqual(rows(),["N° 7 · 1:42","0:38"]);
    context.scoreText(node,"N° 14 · 0:12");
    assert.deepEqual(rows(),["N° 14 · 0:12"]);
    context.scoreText(node,"");
    assert.deepEqual(rows(),[]);
    node.dataset.scoreField="period";
    context.scoreText(node,"1");
    assert.equal(span.textContent,"1P");
    context.scoreText(node,"2");
    assert.equal(span.textContent,"2P");
    context.scoreText(node,"—");
    assert.equal(span.textContent,"—");
    node.dataset.scoreField="home";
    context.scoreText(node,"21");
    assert.equal(span.textContent,"21");
}
async function testOutput() {
    const states=[],scores=[];
    const context=vm.createContext({
        busy:false,loaded:false,pendingReplay:false,
        location:{pathname:"/overlay/test"},queueReplay(){},
        draw:Object.assign(state=>states.push(plain(state)),{updateScores:score=>scores.push(plain(score))}),
        fetch:async()=>({ok:true,status:200,json:async()=>({visible:true,score_values:{home:"108",clock:"19:46"}})})
    });
    vm.runInContext(extract("async function refresh(){if(busy)return;busy=true;try{const r=await fetch(location.pathname+'/state'", "\nrefresh();setInterval(refresh,500);"),context);
    await context.refresh();
    assert.deepEqual(scores.at(-1),{home:"108",clock:"19:46"});
    let count=scores.length;
    context.fetch=async()=>{throw Error("offline");};
    await context.refresh();
    assert.equal(scores.length,count);
    context.fetch=async()=>({ok:false,status:503});
    await context.refresh();
    assert.equal(scores.length,count);
    context.fetch=async()=>({ok:true,status:200,json:async()=>({visible:true,score_values:{home:"109",clock:"19:46"}})});
    await context.refresh();
    assert.deepEqual(scores.at(-1),{home:"109",clock:"19:46"});
    context.fetch=async()=>({ok:false,status:403});
    await context.refresh();
    assert.deepEqual(scores.at(-1),{});
    context.fetch=async()=>({ok:false,status:404});
    await context.refresh();
    assert.deepEqual(states.at(-1),{visible:false});
    assert.deepEqual(scores.at(-1),{});
}
async function testEditor() {
    const layers=[{id:"home",kind:"scoreboard",score_host:"CAM",score_field:"home"}];
    const scoreStatus={textContent:""},scoreHosts={replaceChildren(){}};
    let rendered;
    const context=vm.createContext({
        layout:layers,baseline:{layout:layers},activeLayer:"home",
        sessionCheckRunning:false,leavingForSession:false,
        q:id=>id==="scoreStatus"?scoreStatus:scoreHosts,
        Option:function(){},status(){},
        draft:{updateScores:v=>{rendered=plain(v);}},program:{updateScores(){}},
        api:async()=>({scoreboards:{cam:{home:"108"}},scoreboard_fresh:{cam:{home:true}}})
    });
    vm.runInContext(extract("let scoreboards=Object.create(null)", "\nfunction edit(){")+ "\n" +
        extract("async function checkOverlaySession(){", "\nsetInterval(checkOverlaySession,1000);"),context);
    await context.checkOverlaySession();
    assert.deepEqual(rendered,{home:"108"});
    assert.equal(scoreStatus.textContent,"Valeur reçue : 108");
    context.api=async()=>({scoreboards:{cam:{home:"108"}},scoreboard_fresh:{cam:{home:false}}});
    await context.checkOverlaySession();
    assert.deepEqual(rendered,{home:"108"});
    assert.equal(scoreStatus.textContent,"Dernière valeur conservée : 108");
    context.api=async()=>{throw Error("offline");};
    await context.checkOverlaySession();
    assert.deepEqual(rendered,{home:"108"});
    context.api=async()=>({scoreboards:{},scoreboard_fresh:{}});
    await context.checkOverlaySession();
    assert.deepEqual(rendered,{home:"—"});
    assert.equal(scoreStatus.textContent,"Aucune valeur reçue");
}
(async()=>{testPenaltyRows();await testOutput();await testEditor();console.log("OK: scoreboard overlay freeze, reconnection, removal and editor state.");})().catch(err=>{console.error(err);process.exitCode=1;});
