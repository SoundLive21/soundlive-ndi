const assert=require("node:assert/strict");
const c=require("../calibration-obs.js");
for(let n of [0,1,42,1234567,0xffffff]){
 let bits=c.patternBits(n).map(v=>v?230:20);assert.equal(c.unpattern(bits),n);
 bits[9]=250-bits[9];assert.equal(c.unpattern(bits),null);
}
const width=160,height=160,data=new Uint8ClampedArray(width*height*4),bits=c.patternBits(456);
for(let y=0;y<height;y++)for(let x=0;x<width;x++){const i=4*(y*width+x),v=bits[Math.floor(y/20)*8+Math.floor(x/20)]?240:15;data.set([v,v,v,255],i)}
assert.equal(c.decodeMire({width,height,data},[{x:0,y:0},{x:1,y:0},{x:1,y:1},{x:0,y:1}]),456);
assert.equal(c.markerTick(239,120),3);assert.equal(c.markerTick(240,120),6);
const slowBits=c.patternBits(456,120).map(v=>v?230:20);
assert.equal(c.readPattern(slowBits).step,120);assert.equal(c.readPattern(slowBits).tick,456);
assert.equal(c.readPattern(c.patternBits(456,40).map(v=>v?230:20)).step,40);
const brokenSlow=[...slowBits];brokenSlow[9]=250-brokenSlow[9];assert(c.readPattern(brokenSlow).error);
const flat=Array(64).fill(128);assert.match(c.readPattern(flat).error,/Contraste/);
// Lower-contrast but still verifiable pattern; do not invent a corrupted code.
assert.equal(c.unpattern(c.patternBits(456).map(v=>v?142:97)),456);

let samples={A:[],B:[],C:[]};
for(let i=0;i<8;i++){let tick=200+i*3;for(const [n,lag] of [["A",80],["B",160],["C",240]])samples[n].push({tick,start:100000+tick*40+lag-10,end:100000+tick*40+lag+10})}
let result=c.estimate(samples,{A:0,B:0,C:0});assert.equal(result.ok,true);assert.deepEqual(result.rows.map(r=>r.proposed),[160,80,0]);assert.equal(result.residual,160);
result=c.estimate({A:samples.A.map(s=>({...s,start:s.start+160,end:s.end+160})),B:samples.B.map(s=>({...s,start:s.start+80,end:s.end+80})),C:samples.C},{A:160,B:80,C:0});assert.equal(result.residual,0);assert.deepEqual(result.rows.map(r=>r.proposed),[160,80,0]);
result=c.estimate({A:samples.A,B:Array(8).fill(samples.B[0])},{});assert.equal(result.ok,false);
assert.match(result.rows.find(r=>r.name==="B").error,/distincts/);
const slowSamples=Object.fromEntries(Object.entries(samples).map(([name,list])=>[name,list.map(v=>({...v,step:120}))]));
result=c.estimate(slowSamples,{});assert.equal(result.step,120);assert(result.ok);assert(result.uncertainty>=60);
assert.deepEqual(result.rows.map(r=>r.proposed),[160,80,0]);
result=c.estimate({A:samples.A,B:slowSamples.B},{});assert.equal(result.ok,false); // don't combine rates
result=c.estimate({A:samples.A,B:samples.B.map(v=>({...v,end:v.start+300}))},{});assert.equal(result.ok,false);assert.match(result.rows[1].error,/trop lentes/);
result=c.estimate({A:[...samples.A,{tick:9999,start:100200,end:100220}],B:samples.B},{});assert(result.ok);assert.equal(result.rows[0].count,8);assert.equal(result.rows[0].proposed,80);

const pix=new Uint8ClampedArray(32*32*4);for(let i=0;i<pix.length;i+=4)pix.set([150,120,100,255],i);
const stats=c.pixelStats({width:32,height:32,data:pix},[{x:0,y:0},{x:1,y:1}]);assert.deepEqual(stats.mean.map(Math.round),[150,120,100]);
const match=c.matchGray({mean:[128,128,128],clipped:0},stats,{color_multiply:0xffffff,brightness:0});
assert(match.gain[0]<match.gain[1]&&match.gain[1]<match.gain[2]);assert(match.settings.brightness>0);
assert.throws(()=>c.matchGray({mean:[128,128,128],clipped:.9},stats,{}));
assert(c.diagnoseGray(stats).ok);
assert(c.diagnoseGray({mean:[25,235,128],clipped:.12}).ok); // identical acceptance limits
assert.match(c.diagnoseGray({mean:[18,21,24],clipped:0}).reason,/Trop sombre/);
assert.match(c.diagnoseGray({mean:[240,238,240],clipped:0}).reason,/Surexposé/);
assert.match(c.diagnoseGray(null).reason,/Zone trop petite/);
const clippedPix=new Uint8ClampedArray(32*32*4);
for(let i=0;i<clippedPix.length;i+=4){const v=i<clippedPix.length/2?0:255;clippedPix.set([v,v,v,255],i)}
const clippedStats=c.pixelStats({width:32,height:32,data:clippedPix},[{x:0,y:0},{x:1,y:1}]);
assert.equal(clippedStats.dark,.5);assert.equal(clippedStats.bright,.5);assert.equal(clippedStats.clipped,1);
assert.match(c.diagnoseGray(clippedStats).reason,/Noirs et blancs écrêtés/);
const mixedPixels=new Uint8ClampedArray(32*32*4);
for(let i=0;i<mixedPixels.length;i+=4)mixedPixels.set([0,128,255,255],i);
const mixedStats=c.pixelStats({width:32,height:32,data:mixedPixels},[{x:0,y:0},{x:1,y:1}]);
assert.equal(mixedStats.dark,1);assert.equal(mixedStats.bright,1);assert.equal(mixedStats.clipped,1);

console.log("Calibration UI: mire, latences, signal figé, correction grise OK");

/* Native auto calibration is a bounded measured loop, not an OBS-only guess. */
function makeGray(rgb){
 const data=new Uint8ClampedArray(16*16*4);
 for(let i=0;i<data.length;i+=4)data.set([...rgb.map(v=>Math.max(0,Math.min(255,Math.round(v)))),255],i);
 return c.pixelStats({width:16,height:16,data},[{x:0,y:0},{x:1,y:1}]);
}
async function nativeAutoTests(){
 const descriptors={1:[[1,0,1,0,3],[2,50,800,200,-1],[3,100000,40000000,10000000,-1],[4,0,1,0,3],[5,-12,12,0,-1],[12,0,10000,333,-1]],2:[[6,0,8,1,510],[7,0,1,0,3]]};
 const simulate=async({base,wbFix=false,frozen=false,stop=false,alreadyValid=false,ignoreAutoEV=false,ignoreSettings=false,protect=false,neutralize=false,allowExposure=true})=>{
  const groups=JSON.parse(JSON.stringify(descriptors)),writes=[];let abort=false;
  const samples=[];
  const capture=()=>{
   const factor=groups[1][0][3]===1?groups[1][1][3]/200*groups[1][2][3]/10000000:ignoreAutoEV?1:2**(groups[1][4][3]/3);
   const sample=makeGray((wbFix&&groups[2][0][3]===8?[120,140,145]:base).map(v=>frozen?v:v*factor));
   samples.push(sample.mean.map(Math.round));return sample;
  };
  const result=await c.adjustNativeGray({initial:capture(),groups:JSON.parse(JSON.stringify(groups)),set:async(g,pairs)=>{
   writes.push([g,JSON.parse(JSON.stringify(pairs))]);
   for(const [id,v] of pairs){const row=groups[g].find(r=>r[0]===id);assert(row);assert(v>=row[1]&&v<=row[2]);if(!ignoreSettings)row[3]=v}
   if(stop)abort=true;
   return JSON.parse(JSON.stringify(groups[g]));
  },measure:async()=>capture(),aborted:()=>abort,validate:()=>protect?"Scène : contraste écrasé.":"",neutralize,allowExposure});
  assert(result.attempts<=24);
  if(alreadyValid)assert.equal(writes.length,0);
  return{result,groups,writes,samples};
 };
 let r=await simulate({base:[420,400,390]});
 assert(r.result.ok,r.result.reason);assert(r.groups[1][4][3]<0);assert(c.diagnoseGray(r.result.stats).ok);
 // Several consecutive EV changes are needed before even one clipped
 // channel becomes measurable. The old trial-and-restore loop failed here.
 r=await simulate({base:[2200,2400,2350]});
 assert(r.result.ok,r.result.reason);assert(r.result.attempts>=3);assert.equal(r.groups[1][0][3],0);
 assert(r.samples.slice(0,3).every(rgb=>rgb.every(v=>v===255)));
 assert(c.diagnoseGray(r.result.stats).ok);
 // An iPad-like camera acknowledges AE bias yet the screen stays clipped.
 // Continue into custom ISO/shutter rather than cycling the same EV trial.
 r=await simulate({base:[206,580,540],ignoreAutoEV:true});
 assert(r.result.ok,r.result.reason);assert.equal(r.groups[1][0][3],1);assert(r.groups[1][1][3]<200);
 assert(r.writes.filter(([g,p])=>g===1&&p.some(([id])=>id===5)).length>1);
 assert(c.diagnoseGray(r.result.stats).ok);
 r=await simulate({base:[255,255,255],ignoreSettings:true,frozen:true});
 assert(!r.result.ok);assert(r.result.attempts<24);
 assert.match(r.result.reason,/meilleur RVB 255\/255\/255/);
 r=await simulate({base:[8,9,10]});
 assert(r.result.ok,r.result.reason);assert(r.groups[1][4][3]>0);
 r=await simulate({base:[0,168,310],wbFix:true});
 assert(r.result.ok,r.result.reason);assert.equal(r.groups[2][0][3],8);
 r=await simulate({base:[255,255,255],frozen:true});
 assert(!r.result.ok);assert(r.result.restored);
 for(const g of [1,2])assert.deepEqual(c.nativeSnapshot(g,r.groups[g]),c.nativeSnapshot(g,descriptors[g]));
 r=await simulate({base:[255,255,255],stop:true});
 assert(!r.result.ok);assert(r.result.stopped);
 for(const g of [1,2])assert.deepEqual(c.nativeSnapshot(g,r.groups[g]),c.nativeSnapshot(g,descriptors[g]));
 r=await simulate({base:[255,255,255],protect:true});
 assert(!r.result.ok);assert(r.result.restored);
 assert.match(r.result.reason,/contraste écrasé/);
 for(const g of [1,2])assert.deepEqual(c.nativeSnapshot(g,r.groups[g]),c.nativeSnapshot(g,descriptors[g]));
 assert.deepEqual(c.nativeExposureTrial(descriptors[1],{...makeGray([255,255,255]),chartPatch:true}).find(([id])=>id===5),[5,-2]);
 // A valid but blue patch still needs a white-balance test, without
 // touching exposure; a uniformly clipped one stays unchanged by default.
 r=await simulate({base:[90,130,200],wbFix:true,neutralize:true,allowExposure:false});
 assert(r.result.ok);assert(!r.result.partial);assert(r.writes.length>0);
 assert(r.writes.every(([g])=>g===2));assert.equal(r.groups[2][0][3],8);
 r=await simulate({base:[255,255,255],neutralize:true,allowExposure:false});
 assert(!r.result.ok);assert.match(r.result.reason,/exposition conservée/);assert.equal(r.writes.length,0);
 r=await simulate({base:[90,130,200],wbFix:true,neutralize:true,allowExposure:false,protect:true});
 assert(r.result.ok===false||r.result.partial);assert(r.writes.every(([g])=>g===2));
 r=await simulate({base:[130,145,160],alreadyValid:true});
 assert(r.result.ok);
 const manual=JSON.parse(JSON.stringify(descriptors[1]));manual[0][3]=1;manual[1][3]=800;
 const candidate=c.nativeExposureTrial(manual,makeGray([7,9,12]));
 assert(candidate.some(([id,v])=>id===3&&v<=20000000&&v>10000000));
 const mixed=new Uint8ClampedArray(16*16*4);for(let i=0;i<mixed.length;i+=4)mixed.set(i<mixed.length/2?[5,5,5,255]:[250,250,250,255],i);
 assert(!c.autoGrayUniform(c.pixelStats({width:16,height:16,data:mixed},[{x:0,y:0},{x:1,y:1}])));
 console.log("Calibration VISCA auto: exposition, dominante, validation, limites et restauration OK");
}
nativeAutoTests().catch(err=>{console.error(err);process.exitCode=1});

async function automaticTimingTests(){
 const original=[{name:"A",uuid:"a",filter:null,delay:0,enabled:false,index:null},{name:"B",uuid:"b",filter:null,delay:0,enabled:false,index:null}];
 const sample=(residual,proposed=160,ok=true,step=40)=>({ok,step,residual,rows:[{name:"A",proposed,uncertainty:30,...(!ok?{error:"Mire perdue"}:{})},{name:"B",proposed:0,uncertainty:30}]});
 const test=async(sequence,{stopAfterApply=false,refuse=false}={})=>{
  let actual=JSON.parse(JSON.stringify(original)),writes=0,restores=0,stopped=false,read=0;
  const r=await c.synchronizeTiming({snapshot:async()=>actual,measure:async()=>sequence[read++],
   apply:async(before,targets)=>{assert.deepEqual(before,actual);writes++;
    if(refuse){const e=Error("Retards modifiés hors SoundLive");e.noMutation=true;throw e}
    actual=actual.map(s=>({...s,enabled:targets[s.name]>0,delay:targets[s.name]}));if(stopAfterApply)stopped=true;return actual},
   restore:async(s)=>{restores++;actual=s},settle:async()=>{},aborted:()=>stopped});
  return{r,writes,restores,actual,read};
 };
 let t=await test([sample(160),sample(0)]);
 assert(t.r.ok);assert.equal(t.writes,1);assert.equal(t.read,2);assert.equal(t.actual[0].delay,160);
 t=await test([sample(40)]);assert(t.r.ok);assert.equal(t.writes,0);assert.equal(c.timingTolerance(sample(40)),60);
 t=await test([sample(160,160,false)]);assert(!t.r.ok);assert.equal(t.writes,0);
 t=await test([sample(160),sample(160,160,false)]);assert(!t.r.ok);assert(t.r.restored);assert.deepEqual(t.actual,original);
 t=await test([sample(300,300),sample(120,420),sample(0,420)]);assert(t.r.ok);assert.equal(t.writes,2);
 t=await test([sample(160),sample(220,380)]);assert(!t.r.ok);assert.equal(t.restores,1);
 t=await test([sample(160)],{stopAfterApply:true});assert(t.r.stopped);assert.equal(t.restores,1);
 t=await test([sample(160)],{refuse:true});assert(!t.r.ok);assert.equal(t.restores,0);
 console.log("Synchronisation auto : mesure, correction, contrôle, arrêt et restauration OK");
}
automaticTimingTests().catch(err=>{console.error(err);process.exitCode=1});

/* Exercise actual admin initialization and live control wiring without a GPU. */
const fs=require("node:fs"),vm=require("node:vm");
class Element {
 constructor(tag="div"){this.tagName=tag;this.children=[];this.value="";this.checked=false;this.disabled=false;this.hidden=false;this.dataset={};this.style={};this.classList={toggle(){}}}
 setAttribute(name,value){this[name]=value}
 showModal(){this.open=true}
 close(value){this.returnValue=value;this.open=false;this.onclose?.()}
 focus(){this.focused=true}
 append(...nodes){this.children.push(...nodes)}
 replaceChildren(...nodes){this.children=nodes}
 add(node){this.append(node)}
 querySelectorAll(selector){return this.children.flatMap(n=>[(selector===n.tagName||selector==="[data-signal]"&&n.dataset.signal)?n:null,...n.querySelectorAll(selector)].filter(Boolean))}
 querySelector(selector){return this.querySelectorAll(selector)[0]}
 getContext(){const self=this;return {clearRect(){},strokeRect(){},drawImage(img){self.rgb=img.rgb;self.bits=img.bits;self.chart=img.chart;self.grayScene=img.grayScene},beginPath(){},rect(){},stroke(){},moveTo(){},lineTo(){},closePath(){},arc(){},fill(){},putImageData(){},
  getImageData(){if(self.chart)return self.chart;const width=self.width,height=self.height,data=new Uint8ClampedArray(width*height*4);for(let i=0;i<data.length;i+=4){if(self.bits){const x=(i/4)%width,y=Math.floor(i/(4*width)),v=self.bits[Math.floor(y*8/height)*8+Math.floor(x*8/width)]?240:15;data.set([v,v,v,255],i)}else if(self.grayScene){const x=(i/4)%width,y=Math.floor(i/(4*width)),inside=x>=width/4&&x<width*3/4&&y>=height/4&&y<height*3/4;const v=y<height/2?35:160;data.set([...inside?self.rgb:[v,v,v],255],i)}else data.set([...(self.rgb||[128,128,128]),255],i)}return{width,height,data}}}}
}
function syntheticChart(settings={},cast=[1,1,1],shift=0){
 const width=240,height=160,data=new Uint8ClampedArray(width*height*4),multiply=settings.color_multiply??0xffffff;
 const colors=c.CHART_COLORS.map(s=>[1,3,5].map((p,k)=>{const v=parseInt(s.slice(p,p+2),16)*cast[k]+shift;return Math.max(0,Math.min(255,(v+255*(settings.brightness||0))*((multiply>>>(8*k))&255)/255))}));
 for(let y=0;y<height;y++)for(let x=0;x<width;x++)data.set([...colors[Math.floor(y/40)*6+Math.floor(x/40)],255],(y*width+x)*4);
 return {width,height,data};
}
const chartCorners=[{x:0,y:0},{x:1,y:0},{x:1,y:1},{x:0,y:1}];
const chartSample=(settings={},cast=[1,1,1],shift=0)=>c.readColorChart(syntheticChart(settings,cast,shift),chartCorners);
const chartReference=chartSample();assert.equal(chartReference.patches.length,24);assert.equal(chartReference.clipped,0);assert.equal(c.chartError(chartReference,chartReference),0);
assert(c.readColorChart(syntheticChart(),[...chartCorners].reverse()).error);
assert(c.readColorChart({width:240,height:160,data:new Uint8ClampedArray(240*160*4)},chartCorners).error);
// Heavy clipping does not make an otherwise readable chart disappear.
const clippedReference=chartSample({},[1.1,1.35,2.1]);
assert(!clippedReference.error);assert(!c.chartQuality(clippedReference).ok);
assert.match(c.chartQuality(clippedReference).reason,/référence insuffisante/);
assert.equal(c.chartNativePatch(clippedReference),2);
const clippedHighlights=chartSample({},[1.1,1.25,1.8]);
assert(c.diagnoseGray(clippedHighlights.patches[2]).ok);
assert.equal(c.chartNativePatch(clippedHighlights),3);
assert.equal(c.chooseChartReference({A:clippedReference,B:chartReference},"A"),"B");
assert.equal(c.chooseChartReference({A:chartReference,B:clippedReference},"A"),"A");
assert.equal(c.chooseChartReference({A:clippedReference,B:clippedHighlights},"A"),null);
assert(c.autoGrayUniform({...chartReference.patches[2],hist:chartReference.patches[2].hist.map(h=>h.map(v=>v?25:0)),n:25}));
const lifted=syntheticChart();for(let y=0;y<40;y++)for(let x=0;x<40;x++)lifted.data.set([90,90,90,255],(y*lifted.width+x)*4);
assert(!c.readColorChart(lifted,chartCorners).error);
const inverted=syntheticChart();for(let y=0;y<40;y++)for(let x=80;x<120;x++)inverted.data.set([5,5,5,255],(y*inverted.width+x)*4);
assert(c.readColorChart(inverted,chartCorners).error);

// A chart may look more similar while an offset washes out the rest
// of the image. Verify the scene histogram is measured outside the chart.
const backgroundWidth=480,backgroundHeight=320;
function insetChart(background){
 const img=syntheticChart(),data=new Uint8ClampedArray(backgroundWidth*backgroundHeight*4);
 for(let i=0;i<data.length;i+=4){const x=(i/4)%backgroundWidth,y=Math.floor(i/(4*backgroundWidth));data.set([...Array(3).fill(y<160?background[0]:background[1]),255],i)}
 for(let y=0;y<img.height;y++)data.set(img.data.slice(y*img.width*4,(y+1)*img.width*4),((y+80)*backgroundWidth+120)*4);
 return c.readColorChart({width:backgroundWidth,height:backgroundHeight,data},[{x:.25,y:.25},{x:.75,y:.25},{x:.75,y:.75},{x:.25,y:.75}]);
}
const healthyScene=insetChart([5,160]),veiledScene=insetChart([40,90]),dimScene=insetChart([5,65]);
assert.deepEqual(c.chartTone(healthyScene).scene,{black:5,mid:5,high:160,blackClip:.5,whiteClip:0});
assert.match(c.chartToneGuard(healthyScene,veiledScene),/noirs relevés/);
assert.match(c.chartToneGuard(healthyScene,dimScene),/hautes lumières assombries/);
assert.equal(c.chartToneGuard(healthyScene,healthyScene),"");
assert.match(c.sceneToneGuard({black:40,mid:71,high:162},{black:31,mid:31,high:38}),/assombri/);
assert.match(c.sceneToneGuard({black:0,mid:1,high:56},{black:0,mid:1,high:17}),/assombri/);
assert.equal(c.sceneToneGuard({black:1,mid:14,high:131},{black:1,mid:16,high:140}),"");
assert.match(c.graySceneGuard({mean:[220,253,251]},{mean:[45,68,96]}),/luminosité trop réduite/);
const dimReference=chartSample({},[.48,.48,.48],22);
assert.equal(dimReference.clipped,0);assert(!c.chartQuality(dimReference).ok);assert.match(c.chartQuality(dimReference).reason,/mire trop sombre/);
async function testChart(){
 const snapshot={enabled:false,settings:{brightness:0,color_multiply:0xffffff}},cast=[1.12,.8,.93],shift=0;
 let settings=snapshot.settings,restores=0;
 const r=await c.optimizeChart({ref:chartReference,initial:chartSample(settings,cast,shift),snapshot,
 apply:async s=>{settings=s;return{enabled:true,settings:s}},restore:async s=>{restores++;settings=s.settings;return s},
 measure:async()=>chartSample(settings,cast,shift)});
 assert(r.after<r.before,JSON.stringify(r));assert.equal(r.rollbackError,"");assert(Math.abs(r.after-c.chartError(chartReference,chartSample(settings,cast,shift)))<.001);
 let attempts=0;settings=snapshot.settings;
 const stopped=await c.optimizeChart({ref:chartReference,initial:chartSample(settings,cast,shift),snapshot,
 apply:async s=>{settings=s;attempts++;return{enabled:true,settings:s}},restore:async s=>{settings=s.settings;return s},
 measure:async()=>chartSample(settings,cast,shift),aborted:()=>attempts>0});
 assert.equal(stopped.reason,"Arrêt demandé.");assert.deepEqual(settings,snapshot.settings);
 // A perfect chart match with lifted blacks must never be accepted.
 let active=false,protectedRestores=0;
 const source={...chartSample({},[1.2,.8,.9]),scene:healthyScene.scene};
 const protectedResult=await c.optimizeChart({ref:chartReference,initial:source,snapshot,
  apply:async settings=>{active=true;assert.equal(settings.brightness,0);assert.equal(settings.color_add,0);return{enabled:true,settings}},
  restore:async s=>{active=s.enabled;protectedRestores++;return s},
  measure:async()=>active?{...chartReference,scene:veiledScene.scene}:source});
 assert(protectedResult.protectedTrials>0);assert.equal(protectedResult.before,protectedResult.after);
 assert(!active);assert(protectedRestores>0);assert.equal(protectedResult.rollbackError,"");
 assert.match(protectedResult.reason,/sans altérer la tonalité/);
 console.log("Mire 24 couleurs : lecture, amélioration mesurée et restauration sur arrêt OK");
}

(async()=>{
 await testChart();
 const html=fs.readFileSync(require("node:path").join(__dirname,"../calibration-obs.html"),"utf8"),source=fs.readFileSync(require("node:path").join(__dirname,"../calibration-obs.js"),"utf8"),elements=new Map;
 for(const match of html.matchAll(/<([a-z]+)[^>]*\bid="([^"]+)"/g)){assert(!elements.has(match[2]),"duplicate id "+match[2]);elements.set(match[2],new Element(match[1]))}
 const q=id=>{assert(elements.has(id),"unknown HTML element "+id);return elements.get(id)};
 const row={name:"CAM 1",kind:"ndi_source",delay:0,delay_enabled:false,color_enabled:false,color:{gamma:0,contrast:0,brightness:0,saturation:0,hue_shift:0,color_multiply:0xffffff,color_add:0}};
 const config={host:"10.10.2.162",configured:true,bindings:{Handball:{"CAM 1":"10.10.2.51"},"Handball gris":{"CAM 1":"10.10.2.51","CAM 2":"10.10.2.42"},"Handball couleurs":{"CAM 1":"10.10.2.51","CAM 2":"10.10.2.42"}},profiles:[]};
 let currentCollection="Handball",savedRegions=null,secondRGB=[18,21,24],timingScenario="",timingRound=0,autoEV=0,chartScenario=false;
 let syncSnapshots=["CAM 1","CAM 2"].map((name,i)=>({name,uuid:String(i),filter:null,delay:0,enabled:false,index:null}));
 const syncRows=()=>syncSnapshots.map(s=>({...row,name:s.name,delay:s.delay,delay_enabled:s.enabled}));
 const calls=[],document={visibilityState:"hidden",getElementById:q,createElement:t=>new Element(t),querySelectorAll:()=>[]};
 const sandbox={document,location:{search:""},URLSearchParams,console,Option:class extends Element{constructor(t,v){super("option");this.textContent=t;this.value=v}},confirm:()=>{throw Error("La confirmation native ne doit plus être utilisée")} ,localStorage:{getItem:()=>savedRegions,setItem(k,v){savedRegions=v}},Image:class{constructor(){this.width=this.height=this.naturalWidth=this.naturalHeight=32}set src(v){if(v.startsWith("chart:")){this.width=this.naturalWidth=240;this.height=this.naturalHeight=160;this.chart=syntheticChart({},v.slice(6).split(",").map(Number))}else if(v.startsWith("pattern:")){const [,tick,step]=v.split(":");this.bits=c.patternBits(+tick,+step)}else if(v.startsWith("gray:")){this.grayScene=true;this.rgb=v.slice(5).split(",").map(Number)}else this.rgb=v.split(",").map(Number)}async decode(){}},performance:{now:()=>timingRound*200},setTimeout:(fn,ms)=>{if(ms<200||ms===1200||ms===650)Promise.resolve().then(fn);return 0},clearTimeout(){},setInterval(){},
 fetch:async(url,opts)=>{if(url.includes("clap-upload"))return{ok:true,json:async()=>({token:"clip",image:"128,128,128",width:320,height:180,fps:25,duration:12,track:1})};if(url.endsWith("/mire")){const d=opts?.body?JSON.parse(opts.body):null;if(d)calls.push(d);const reader={reader:"reader",output:"0",label:"Écran de test",available:true};return{ok:true,json:async()=>({readers:[reader],active:d?.action==="start"?{...reader,mode:d.mode,ready:true,remaining:900}:null})}}if(!opts?.body)return{ok:true,json:async()=>config};const d=JSON.parse(opts.body);calls.push(d);let r={};if(d.action==="audio_read")r={offset:50};if(d.action==="clap_analyze")r={delta:140,uncertainty:30,count:5,pairs:Array.from({length:5},(_,i)=>({audio:1000+2000*i,video:1140+2000*i,delta:140}))};if(d.action==="audio_set")r={offset:d.offset};if(d.action==="list")r={...config,collection:currentCollection,cameras:[row,{...row,name:"CAM 2"}],audio:[{name:"UI24"}],live:false};if(d.action==="preview"){if(chartScenario)r={frames:d.names.map(name=>({name,image:"chart:"+(name==="CAM 1"?"1.1,1.35,2.1":chartScenario==="bad"?"1.1,1.25,1.8":"1,1,1"),start:0,end:1}))};else if(timingScenario){timingRound++;const tick=100+timingRound*3;r={frames:d.names.map(name=>{const lag=(name==="CAM 1"?80:240)+(timingScenario==="sync"?syncSnapshots.find(s=>s.name===name).delay:0),good=timingScenario==="sync"||name==="CAM 1"||(timingScenario==="adaptive"&&timingRound>25);return{name,image:good?"pattern:"+tick+(timingScenario==="sync"?":40":":120"):"128,128,128",start:100000+tick*40+lag-10,end:100000+tick*40+lag+10}})}}else r={frames:d.names.map(name=>({name,image:(currentCollection==="Handball gris"?"gray:":"")+(name==="CAM 1"?[128,128,128]:secondRGB).join(","),start:0,end:1}))}}if(d.action==="chart_snapshot"){r={snapshots:[]}}if(d.action==="timing_auto_snapshot"){assert.equal(d.allow_live,false);r={snapshots:syncSnapshots,cameras:syncRows()}}if(d.action==="timing_auto_apply"){assert.equal(d.allow_live,false);syncSnapshots=syncSnapshots.map(s=>({...s,delay:d.delays[s.name],enabled:d.delays[s.name]>0,filter:d.delays[s.name]>0?"Retard vidéo (asynchrone)":null,index:d.delays[s.name]>0?0:null}));r={snapshots:syncSnapshots,cameras:syncRows(),errors:[]}}if(d.action==="timing_auto_restore"){syncSnapshots=d.snapshots;r={snapshots:syncSnapshots,cameras:syncRows(),errors:[]}}if(d.action==="camera_read")r={groups:{"1":[[1,0,1,1,3],[2,50,800,200,-1],[3,100000,100000000,20000000,-1]],"2":[[6,0,8,1,511]],"3":[[9,0,3,1,15]]}};if(d.action==="camera_auto_read"){const exposure=[[1,0,1,0,3],[5,-12,12,autoEV,-1],[12,0,10000,333,-1]],wb=[[6,0,8,1,510],[7,0,1,0,3]];r=d.group?{group:d.group,rows:d.group===1?exposure:wb}:{groups:{1:exposure,2:wb}}}if(d.action==="camera_auto_set"){assert.equal(d.name,"CAM 2");assert.equal(d.ip,"10.10.2.42");autoEV=d.pairs.find(p=>p[0]===5)?.[1]??autoEV;secondRGB=autoEV<0?[150,145,140]:[255,255,255];r={group:d.group,rows:[[5,-12,12,autoEV,-1]]}}if(d.action==="reset_obs_calibration"){r={results:d.names.flatMap(name=>d.kinds.map(kind=>({name,kind,ok:true,camera:{...row,name,delay:0,delay_enabled:false,color_enabled:false}})))}}if(d.action==="reset_visca"){r={groups:{"1":{ok:true,rows:[[1,0,1,0,3],[5,-12,12,0,-1]]},"2":{ok:true,rows:[[6,0,8,1,510],[7,0,1,0,3]]}}}}if(d.action==="apply"){row.color={...row.color,...d.changes[0].color};row.color_enabled=true;r={cameras:[row]}}return{ok:true,json:async()=>r}}};
 vm.runInNewContext(source,sandbox);
 await new Promise(setImmediate);await new Promise(setImmediate);
 assert.equal(q("connected").textContent,"OBS CONNECTÉ");assert.equal(q("cameras").children.length,2);const refButton=q("cameras").children[0].children[0].children[1];assert.equal(refButton.className,"camref active");assert.equal(refButton.textContent,"★ RÉFÉRENCE");assert.equal(refButton["aria-pressed"],"true");const second=q("cameras").children[1].children[0].children[1];assert.equal(second.textContent,"☆ RÉF.");second.onclick();assert.equal(q("refName").textContent,"★ CAM 2");assert.equal(q("cameras").children[1].children[0].children[1]["aria-pressed"],"true");q("cameras").children[0].children[0].children[1].onclick();assert.equal(q("refName").textContent,"★ CAM 1");assert.equal(q("cameraIP").value,"10.10.2.51");
 const slider=q("colorControls").querySelector("input");slider.value="0.13";slider.onchange();
 await new Promise(setImmediate);await new Promise(setImmediate);
 assert(calls.some(d=>d.action==="apply"&&d.changes[0].color.brightness===.13));
 await q("readNative").onclick();
 assert(q("nativeControls").children.length===3);
 // Confirmation is asynchronous, dismisses safely, and never sends an OBS
 // change until the user expressly accepts.
 let before=calls.length,pending=q("resetTiming").onclick();
 assert.equal(q("calConfirm").open,true);
 assert.equal(q("calConfirmTitle").textContent,"Réinitialiser Synchronisation");
 assert.equal(q("calConfirmAccept").className,"red");
 assert.equal(calls.length,before);
 q("calConfirmCancel").onclick();await pending;
 assert.equal(calls.length,before);assert.equal(q("calConfirm").open,false);
 pending=q("resetTiming").onclick();assert.equal(q("calConfirm").open,true);
 q("calConfirm").oncancel({preventDefault(){}});await pending;
 assert.equal(calls.length,before);
 pending=q("resetTiming").onclick();assert.equal(calls.length,before);
 q("calConfirmAccept").onclick();await pending;
 assert.equal(calls.length,before+1);
 assert.equal(calls.at(-1).action,"reset_obs_calibration");
 assert.deepEqual(calls.at(-1).kinds,["timing"]);
 assert.deepEqual(calls.at(-1).names,["CAM 1","CAM 2"]);
 await q("matchColor").onclick();
 assert(q("matchInfo").textContent.includes("CAM 1 · CAM 2"));
 assert.equal(q("grayDiagnostics").hidden,false);
 assert.equal(q("grayRows").children.length,2);
 assert.equal(q("grayRows").children[0].children[6].children[0].textContent,"Zone grise non délimitée");
 assert.equal(q("applyColor").disabled,true);
 // Read a configuration with already defined gray regions and fake fresh
 // screenshots; diagnostics must identify the bad camera without applying.
 const roi=[{x:.25,y:.25},{x:.75,y:.75}];savedRegions=JSON.stringify({"CAM 1":{gray:roi},"CAM 2":{gray:roi}});currentCollection="Handball gris";
 await q("refresh").onclick();
 before=calls.filter(d=>d.action==="apply").length;
 await q("matchColor").onclick();
 assert.equal(q("grayRows").children[0].children[6].children[0].textContent,"Valide");
 assert.equal(q("grayRows").children[1].children[1].textContent,"18 / 21 / 24");
 assert.match(q("grayRows").children[1].children[6].children[0].textContent,/Trop sombre/);
 assert(q("matchInfo").textContent.includes("CAM 2"));
 assert.equal(q("applyColor").disabled,true);
 secondRGB=[145,130,110];await q("matchColor").onclick();
 assert.match(q("grayRows").children[1].children[6].children[0].textContent,/Valide · dominante R/);
 assert.equal(q("applyColor").disabled,false);
 // A failed new calculation must disable a previously valid proposal.
 secondRGB=[255,255,255];await q("matchColor").onclick();
 assert.equal(q("grayRows").children[1].children[4].textContent,"100,0 %");
 assert.match(q("grayRows").children[1].children[6].children[0].textContent,/Surexposé/);
 assert.equal(q("applyColor").disabled,true);
 assert.equal(calls.filter(d=>d.action==="apply").length,before);
 console.log("Calibration UI: diagnostic gris par caméra, refus et nouvelle proposition OK");
 // Cancel before any native control, then consent and verify the actual UI
 // auto-corrects only the failed source and calculates a separate proposal.
 let autoBefore=calls.filter(d=>d.action==="camera_auto_set").length;
 pending=q("autoColor").onclick();assert.equal(q("calConfirm").open,true);
 q("calConfirmCancel").onclick();await pending;
 assert.equal(calls.filter(d=>d.action==="camera_auto_set").length,autoBefore);
 pending=q("autoColor").onclick();assert.equal(q("calConfirm").open,true);
 q("calConfirmAccept").onclick();await pending;
 assert.equal(calls.filter(d=>d.action==="camera_auto_set").length,autoBefore);
 assert.match(q("autoColorInfo").textContent,/exposition conservée/);
 q("autoExposureVISCA").checked=true;
 pending=q("autoColor").onclick();q("calConfirmAccept").onclick();await pending;
 assert(calls.filter(d=>d.action==="camera_auto_set").length>autoBefore);
 assert.equal(q("grayRows").children[1].children[6].children[0].textContent,"Valide");
 assert.equal(q("applyColor").disabled,false);
 assert.equal(q("stopAutoColor").disabled,true);
 assert.match(q("autoColorInfo").textContent,/CAM 1 : diagnostic déjà valide/);
 assert.match(q("autoColorInfo").textContent,/CAM 2 : VALIDÉE/);
 assert.equal(calls.filter(d=>d.action==="apply").length,before);
 q("autoExposureVISCA").checked=false;
 console.log("Calibration UI: bouton auto VISCA, exposition protégée par défaut, confirmation et proposition OBS indépendante OK");
 // The second camera remains unreadable past the old 14-round limit.
 // Automatic extension must keep measuring and unlock Apply only when both
 // have eight coherent codes. A permanently unreadable camera stays blocked.
 const timeROI=[{x:0,y:0},{x:1,y:0},{x:1,y:1},{x:0,y:1}];
 savedRegions=JSON.stringify({"CAM 1":{time:timeROI},"CAM 2":{time:timeROI}});currentCollection="Handball synchro";
 await q("refresh").onclick();
 timingScenario="adaptive";timingRound=0;
 await q("measure").onclick();
 assert.equal(timingRound,33);assert.equal(q("applyTiming").disabled,false);
 assert.match(q("timingInfo").textContent,/Mire robuste/);
 assert.equal(q("timingRows").children[0].children[4].textContent,"160 ms");
 assert.equal(q("timingRows").children[1].children[4].textContent,"0 ms");
 assert.match(q("timingRows").children[1].children[1].textContent,/8\/33/);
 assert.equal(calls.filter(d=>d.action==="apply").length,before);
 timingScenario="unreadable";timingRound=0;await q("measure").onclick();
 assert.equal(timingRound,60);assert.equal(q("applyTiming").disabled,true);
 assert.match(q("timingInfo").textContent,/mesure incomplète/);
 assert.equal(q("timingRows").children[0].children[4].textContent,"—");
 assert.match(q("timingRows").children[1].children[2].textContent,/Mire non décodée/);
 timingScenario="";
 console.log("Calibration UI: mode robuste, prolongation automatique et refus de mesure incomplète OK");
 // The new button is an explicit opt-in, with a second full measurement
 // after applying the real per-camera delay.
 timingScenario="sync";timingRound=0;
 pending=q("autoTiming").onclick();assert.equal(q("calConfirm").open,true);q("calConfirmCancel").onclick();await pending;
 assert.equal(calls.filter(d=>d.action==="timing_auto_apply").length,0);
 pending=q("autoTiming").onclick();assert.equal(q("calConfirm").open,true);q("calConfirmAccept").onclick();await pending;
 assert.equal(calls.filter(d=>d.action==="timing_auto_apply").length,1);
 assert.equal(timingRound,40);
 assert.equal(syncSnapshots[0].delay,160);
 assert.match(q("timingInfo").textContent,/Synchronisation vérifiée.*160 → 0 ms/);
 assert.equal(q("applyTiming").disabled,true);
 assert.equal(q("stopMeasure").disabled,true);
 timingScenario="";
 console.log("Calibration UI: synchronisation automatique, application et contrôle OK");

 // Read an actually clipped synthetic reference, fall back only after
 // explicit acceptance, and preserve the useful per-camera diagnostics.
 savedRegions=JSON.stringify({"CAM 1":{chart:timeROI},"CAM 2":{chart:timeROI}});
 currentCollection="Handball couleurs";await q("refresh").onclick();
 const chartNativeBefore=calls.filter(d=>d.action==="camera_auto_set").length;
 assert.equal(q("chartNativeVISCA").checked,false);
 chartScenario=true;pending=q("autoChart").onclick();q("calConfirmAccept").onclick();
 await new Promise(setImmediate);await new Promise(setImmediate);
 assert.equal(q("calConfirmTitle").textContent,"Choisir une référence exploitable");
 assert.equal(q("calConfirm").open,true);assert.match(q("calConfirmMessage").textContent,/CAM 2.*6\/6 gris/);
 assert.equal(q("refName").textContent,"★ CAM 1");
 q("calConfirmCancel").onclick();await pending;
 assert.equal(q("refName").textContent,"★ CAM 1");assert.match(q("chartInfo").textContent,/référence insuffisante/);
 assert.match(q("chartInfo").textContent,/Aucune correction OBS appliquée/);
 chartScenario="bad";pending=q("autoChart").onclick();q("calConfirmAccept").onclick();await pending;
 assert.match(q("chartInfo").textContent,/Aucune référence exploitable/);assert.match(q("chartInfo").textContent,/CAM 1/);assert.match(q("chartInfo").textContent,/CAM 2/);
 chartScenario=true;pending=q("autoChart").onclick();q("calConfirmAccept").onclick();
 await new Promise(setImmediate);await new Promise(setImmediate);assert.equal(q("calConfirm").open,true);
 q("calConfirmAccept").onclick();await pending;
 assert.equal(q("refName").textContent,"★ CAM 2");assert.match(q("chartInfo").textContent,/Référence retenue : CAM 2/);
 assert.match(q("chartInfo").textContent,/Calibration partielle/);assert.equal(calls.filter(d=>d.action==="camera_auto_set").length,chartNativeBefore);chartScenario=false;
 console.log("Calibration UI : référence écrêtée, diagnostic conservé, proposition, annulation et confirmation OK");
 // Independent resets and group reset, without erasing unselected areas.
 savedRegions=JSON.stringify({"CAM 1":{gray:roi,time:timeROI,chart:timeROI},"CAM 2":{gray:roi,time:timeROI,chart:timeROI}});
 currentCollection="Handball gris";await q("refresh").onclick();
 let resetBefore=calls.length;pending=q("resetGray").onclick();q("calConfirmAccept").onclick();await pending;
 assert.equal(calls.length,resetBefore);
 let regions=JSON.parse(savedRegions);assert(!regions["CAM 1"].gray);assert(regions["CAM 1"].time&&regions["CAM 1"].chart);
 pending=q("resetVisca").onclick();q("calConfirmAccept").onclick();await pending;
 assert.equal(calls.filter(d=>d.action==="reset_visca").length,2);
 assert.match(q("resetInfo").textContent,/exposition et balance automatiques vérifiées/);
 q("resetRegions").checked=true;
 pending=q("resetColors").onclick();q("calConfirmAccept").onclick();await pending;
 regions=JSON.parse(savedRegions);assert(!regions["CAM 1"].chart);assert(regions["CAM 1"].time);
 pending=q("resetAll").onclick();q("calConfirmCancel").onclick();await pending;
 assert(regions["CAM 1"].time);
 pending=q("resetAll").onclick();q("calConfirmAccept").onclick();await pending;
 regions=JSON.parse(savedRegions);assert(!regions["CAM 1"].time);
 assert.equal(calls.filter(d=>d.action==="reset_visca").length,4);
 assert.match(q("status").textContent,/Réinitialisation terminée/);
 console.log("Calibration UI: réinitialisation sélective et globale, confirmation et zones OK");
 console.log("Calibration UI: confirmation, annulation, Échap et retour d’erreur local OK");

 q("mireReader").value="reader:0";q("mireReader").onchange();
 assert.equal(q("mireTime").disabled,false);
 await q("mireTime").onclick();
 assert(calls.some(d=>d.action==="start"&&d.mode==="time"&&d.reader==="reader"));
 assert.equal(q("mireStop").disabled,false);
 await q("mireSlow").onclick();
 assert(calls.some(d=>d.action==="start"&&d.mode==="time-slow"));
 await q("mireStop").onclick();
 assert(calls.some(d=>d.action==="stop"));
 assert.equal(q("mireStop").disabled,true);
 q("audioInput").value="UI24";await q("readAudio").onclick();
 assert.equal(q("audioOffset").value,50);
 q("clapFile").files=[{size:1024}];q("clapTrack").value="1";await q("clapImport").onclick();
 assert.equal(q("clapPreview").hidden,false);
 q("clapCanvas").getBoundingClientRect=()=>({left:0,top:0,width:320,height:180});
 q("clapCanvas").onclick({currentTarget:q("clapCanvas"),clientX:64,clientY:36});
 q("clapCanvas").onclick({currentTarget:q("clapCanvas"),clientX:128,clientY:72});
 await q("clapMeasure").onclick();
 assert.equal(q("clapProposed").textContent,"190 ms");assert.equal(q("clapApply").disabled,false);
 pending=q("clapApply").onclick();q("calConfirmCancel").onclick();await pending;
 assert(!calls.some(d=>d.action==="audio_set"));
 pending=q("clapApply").onclick();q("calConfirmAccept").onclick();await pending;
 assert.equal(calls.at(-1).action,"audio_set");assert.equal(calls.at(-1).expected_offset,50);
 assert.equal(calls.at(-1).offset,190);assert.equal(calls.at(-1).allow_live,false);
 assert.equal(q("clapApply").disabled,true);
 console.log("Calibration audio UI : import, délimitation, proposition, confirmation et application hors direct OK");
 console.log("Calibration UI: initialisation, association VISCA et commandes OBS instantanées OK");
})().catch(err=>{console.error(err);process.exitCode=1});
