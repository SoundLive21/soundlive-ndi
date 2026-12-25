const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../direct-obs.html"),"utf8").split("<script>")[1].split("</script>")[0];
const sandbox={module:{exports:{}}};vm.runInNewContext(source,sandbox);
const {shortcut,defs}=sandbox.module.exports;
for(let i=1;i<=8;i++){
 assert.equal(shortcut({code:"Digit"+i,key:"&é\"'(-è_"[i-1]}),"cam"+i);
 assert.equal(shortcut({code:"Numpad"+i,key:""+i}),"cam"+i);
}
for(const [key,expected] of [["Enter","take"],[" ","cut"],["f","fade"],["A","waiting"],["P","pause"],["M","match"],["I","interview"],["L","clean"],["Escape","cancel"]])assert.equal(shortcut({key}),expected);
assert.equal(shortcut({key:"Enter",repeat:true}),"");
assert.equal(shortcut({key:"1",ctrlKey:true}),"");
assert.equal(new Set(defs.map(x=>x.id)).size,defs.length);
console.log("Direct UI : raccourcis AZERTY / pavé numérique, raccourcis scènes et répétition OK");
