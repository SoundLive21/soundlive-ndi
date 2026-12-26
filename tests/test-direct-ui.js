const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../direct-obs.html"),"utf8").split("<script>")[1].split("</script>")[0];
const sandbox={module:{exports:{}}};vm.runInNewContext(source,sandbox);
const {shortcut,defs,createModifierTracker,moveKey,moveGroup,takeCompletion}=sandbox.module.exports;
for(let i=1;i<=8;i++){
 assert.equal(shortcut({code:"Digit"+i,key:"&é\"'(-è_"[i-1]}),"cam"+i);
 assert.equal(shortcut({code:"Numpad"+i,key:""+i}),"cam"+i);
}
for(const [key,expected] of [["Enter",""],[" ","take"],["f",""],["A","waiting"],["P","pause"],["M","match"],["I","interview"],["L","clean"],["Escape","cancel"]])assert.equal(shortcut({key}),expected);
assert.equal(shortcut({key:" ",repeat:true}),"");
assert.equal(shortcut({key:"1",ctrlKey:true}),"");
assert.equal(new Set(defs.map(x=>x.id)).size,defs.length);
console.log("Direct UI : raccourcis AZERTY / pavé numérique, raccourcis scènes et répétition OK");

const tracker=createModifierTracker();
assert.equal(tracker.down({key:"Control",ctrlKey:true},true),true);
assert.equal(tracker.up({key:"Control"},true),"cut");
assert.equal(tracker.down({key:"Alt",altKey:true},true),true);
assert.equal(tracker.up({key:"Alt"},true),"fade");
tracker.down({key:"Control",ctrlKey:true},true);
tracker.down({key:"r",ctrlKey:true},true);
assert.equal(tracker.up({key:"Control"},true),"");
tracker.down({key:"Alt",altKey:true},true);
tracker.reset();assert.equal(tracker.up({key:"Alt"},true),"");
tracker.down({key:"Control",ctrlKey:true},false);assert.equal(tracker.up({key:"Control"},true),"");
tracker.down({key:"Control",ctrlKey:true},true);tracker.down({key:"Alt",ctrlKey:true,altKey:true},true);
assert.equal(tracker.up({key:"Alt",ctrlKey:true},true),"");assert.equal(tracker.up({key:"Control"},true),"");
let groups=[{id:"a",buttons:["cam1","cam2"]},{id:"b",buttons:["waiting"]}];
assert.equal(moveKey(groups,"cam2","b","waiting"),true);assert.deepEqual(groups,[{id:"a",buttons:["cam1"]},{id:"b",buttons:["cam2","waiting"]}]);
assert.equal(moveKey(groups,"cam2","b"),true);assert.deepEqual(groups[1].buttons,["waiting","cam2"]);
console.log("Groupes, déplacement et CTRL/ALT seuls : OK");

assert.equal(moveGroup(groups,"b","a"),true);
assert.equal(groups[0].id,"b");assert.equal(groups[1].id,"a");
const waiting={name:"CAM2",previous:"CAM1",until:1000};
assert.equal(takeCompletion(waiting,{program:"CAM2",locked:true,lockReason:"TRANSITION EN COURS"},900),"waiting");
assert.equal(takeCompletion(waiting,{program:"CAM2",locked:false},900),"confirmed");
assert.equal(takeCompletion(waiting,{program:"CAM1",locked:false},900),"waiting");
assert.equal(takeCompletion(waiting,{program:"CAM1",locked:false},1000),"timeout");
assert.equal(takeCompletion(waiting,{program:"CAM3",locked:false},900),"cancel");
assert.equal(takeCompletion(waiting,{program:"SoundLive Replay",locked:true,lockReason:"REPLAY À L’ANTENNE"},900),"cancel");
console.log("Déplacement des groupes et confirmation de transition, protection Replay OK.");
