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
 restoreTables({standings:[{team:'CSHB',played:12,points:24},{team:'Troyes',played:11,points:21}],
  upcoming_matches:[{date:'2027-01-03',time:'16:00',home:'CSHB',away:'Troyes'}]});
 const body=q('standingsRows');
 assert.equal(body.children.length,2);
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
assert.match(script,/d\.upcoming_matches=tableData\('upcoming_matches'\)/);
assert.match(script,/function applyProfile\(row\)\{[^}]*restoreTables\(d\)/);
console.log('Sport template row editor: OK');
