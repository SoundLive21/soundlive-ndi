/* SoundLive: analysis of OBS stills, no independent NDI inputs. */
"use strict";
// SL_MIRE_PATTERN_BEGIN
const STEP_MS=40, SLOW_STEP_MS=120, COLOR_DEFAULTS={gamma:0,contrast:0,brightness:0,saturation:0,hue_shift:0,color_multiply:0xffffff,color_add:0};
const median=values=>{const a=[...values].sort((a,b)=>a-b),i=Math.floor(a.length/2);return a.length?(a.length%2?a[i]:(a[i-1]+a[i])/2):NaN};
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
function crc8(bytes){let crc=0xa7;for(const byte of bytes){crc^=byte;for(let i=0;i<8;i++)crc=((crc<<1)^((crc&128)?7:0))&255}return crc}
function borderBit(x,y){return (x+y+(x===7&&y>2?1:0))&1}
// Slow mode preserves the time unit (40 ms) but holds a code for 120 ms.
// A different magic word AND CRC domain identify the cadence unambiguously.
function markerTick(now,step=STEP_MS){return (Math.floor(now/step)*(step/STEP_MS))&0xffffff}
function patternBits(tick,step=STEP_MS){const b=[tick>>>16&255,tick>>>8&255,tick&255],bits=[],slow=step===SLOW_STEP_MS;for(const v of [...b,crc8(slow?[...b,0x53]:b)])for(let k=7;k>=0;k--)bits.push(v>>>k&1);bits.push(...(slow?[0,1,0,0]:[1,0,1,1]));return Array.from({length:64},(_,i)=>{let x=i%8,y=i>>3;return x===0||x===7||y===0||y===7?borderBit(x,y):bits[(y-1)*6+x-1]})}
const CHART_COLORS=["#202020","#505050","#787878","#999999","#bcbcbc","#e0e0e0","#b85f54","#5d9c67","#596fbb","#57a5a9","#a36ca6","#c0b65f","#b77c60","#c99782","#6f8ba8","#647647","#9a679d","#158c89","#ed9d31","#505bb0","#b44055","#e1cf55","#bc5792","#79ac46"];
// SL_MIRE_PATTERN_END
function readPattern(vals){
 const white=[],black=[];for(let i=0;i<64;i++){const x=i%8,y=i>>3;if(x===0||x===7||y===0||y===7)(borderBit(x,y)?white:black).push(vals[i])}
 const lo=median(black),hi=median(white),contrast=hi-lo;
 if(!Number.isFinite(contrast)||contrast<40)return{error:"Contraste de la grille insuffisant",contrast};
 // Try a small number of thresholds, never repair corrupt CRCs. Secondary
 // thresholds require a cleaner border and any conflicting answer is rejected.
 const candidates=new Map();
 for(const ratio of [.5,.42,.58]){
  const t=lo+contrast*ratio,bits=[];let errors=0;
  for(let i=0;i<64;i++){const x=i%8,y=i>>3,v=vals[i]>t?1:0;if(x===0||x===7||y===0||y===7){if(v!==borderBit(x,y))errors++}else bits.push(v)}
  if(errors>(ratio===.5?2:1))continue;
  const tag=bits.slice(32).join(""),step=tag==="1011"?STEP_MS:tag==="0100"?SLOW_STEP_MS:0;
  if(!step)continue;
  const bytes=Array.from({length:4},(_,i)=>bits.slice(i*8,i*8+8).reduce((a,b)=>a*2+b,0));
  if(crc8(step===SLOW_STEP_MS?[...bytes.slice(0,3),0x53]:bytes.slice(0,3))!==bytes[3])continue;
  const tick=bytes[0]<<16|bytes[1]<<8|bytes[2];candidates.set(step+":"+tick,{tick,step,contrast});
 }
 return candidates.size===1?[...candidates.values()][0]:{error:"Grille illisible ou en transition",contrast};
}
function unpattern(vals){return readPattern(vals).tick??null}
function transform(p){const [a,b,c,d]=p,dx1=b.x-c.x,dx2=d.x-c.x,dx3=a.x-b.x+c.x-d.x,dy1=b.y-c.y,dy2=d.y-c.y,dy3=a.y-b.y+c.y-d.y,det=dx1*dy2-dx2*dy1;if(Math.abs(det)<.00001)return null;const g=(dx3*dy2-dx2*dy3)/det,h=(dx1*dy3-dx3*dy1)/det;return(u,v)=>{const z=g*u+h*v+1;return{x:(a.x+(b.x-a.x+g*b.x)*u+(d.x-a.x+h*d.x)*v)/z,y:(a.y+(b.y-a.y+g*b.y)*u+(d.y-a.y+h*d.y)*v)/z}}}
function decodeMireDetailed(img,points){
 if(!points||points.length!==4)return{error:"Délimite les quatre coins de la grille"};
 const warp=transform(points);if(!warp)return{error:"Zone de grille trop petite ou déformée"};
 const values=[];
 for(let y=0;y<8;y++)for(let x=0;x<8;x++){
  const samples=[];for(const dy of [-.15,0,.15])for(const dx of [-.15,0,.15]){
   const p=warp((x+.5+dx)/8,(y+.5+dy)/8);
   if(p.x<0||p.x>=1||p.y<0||p.y>=1||!Number.isFinite(p.x+p.y))return{error:"Zone de grille hors image"};
   const i=(Math.floor(p.y*img.height)*img.width+Math.floor(p.x*img.width))*4;
   samples.push(.2126*img.data[i]+.7152*img.data[i+1]+.0722*img.data[i+2]);
  }values.push(median(samples));
 }
 return readPattern(values);
}
function decodeMire(img,points){return decodeMireDetailed(img,points).tick??null}
const TIMING_MIN_CODES=8,TIMING_MIN_ROUNDS=20,TIMING_MAX_ROUNDS=60,TIMING_MAX_MS=90000;
function estimateMode(samples,delays,step,minimum){
 const rows=[];
 for(const [name,list] of Object.entries(samples)){
  const decoded=list.filter(s=>(s.step??STEP_MS)===step&&Number.isInteger(s.tick)&&s.tick>=0),unique=new Map();
  for(const s of decoded)if(Number.isFinite(s.start+s.end)&&s.end>=s.start&&s.end-s.start<=240){const old=unique.get(s.tick);if(!old||s.end-s.start<old.end-old.start)unique.set(s.tick,s)}
  const a=[...unique.values()],base={name,count:a.length,decoded:decoded.length,distinct:new Set(decoded.map(s=>s.tick)).size,slow:decoded.filter(s=>!Number.isFinite(s.start+s.end)||s.end<s.start||s.end-s.start>240).length};
  if(a.length<minimum){rows.push({...base,error:decoded.length===0?"Mire non décodée":base.distinct<minimum?"Codes distincts insuffisants":base.slow?"Captures OBS trop lentes":"Mesure insuffisante"});continue}
  // A CRC-valid but implausible timecode is an outlier, not a usable measurement.
  const observed=a.map(s=>(s.start+s.end)/2-s.tick*STEP_MS),center=median(observed);
  const inliers=a.map((s,i)=>({s,time:observed[i]})).filter(v=>Math.abs(v.time-center)<=Math.max(180,step*2));
  if(inliers.length<minimum||inliers.length<a.length*.65){rows.push({...base,count:inliers.length,error:"Codes temporels incohérents"});continue}
  const times=inliers.map(v=>v.time),m=median(times),mad=median(times.map(t=>Math.abs(t-m)));
  const uncertainty=Math.ceil(step/2+median(inliers.map(v=>(v.s.end-v.s.start)/2))+1.4826*mad);
  const row={...base,count:inliers.length,observed:m,base:m-(delays[name]||0),uncertainty};
  if(uncertainty>(step===SLOW_STEP_MS?160:100))row.error="Mesure instable (±"+uncertainty+" ms)";
  rows.push(row);
 }
 const valid=rows.filter(r=>!r.error),slow=Math.max(...valid.map(r=>r.base)),fast=Math.min(...valid.map(r=>r.base)),first=Math.min(...valid.map(r=>r.observed));
 for(const r of valid){r.relative=Math.round(r.base-fast);r.residual=Math.round(r.observed-first);r.proposed=Math.round(slow-r.base);if(r.proposed>20000)r.error="Retard supérieur à 20 s"}
 const eligible=rows.filter(r=>!r.error);
 return{step,rows,ok:eligible.length>=2&&eligible.length===rows.length,uncertainty:eligible.length?Math.max(...eligible.map(r=>r.uncertainty)):null,residual:eligible.length?Math.round(Math.max(...eligible.map(r=>r.observed))-Math.min(...eligible.map(r=>r.observed))):null};
}
function estimate(samples,delays,minimum=TIMING_MIN_CODES){
 // Do not mix 40 ms and 120 ms samples in the same relative calculation.
 const modes=[STEP_MS,SLOW_STEP_MS].map(step=>estimateMode(samples,delays,step,minimum));
 const score=r=>[Number(r.ok),r.rows.filter(v=>!v.error).length,Math.min(...r.rows.map(v=>v.count)),r.rows.reduce((n,v)=>n+v.count,0),r.rows.reduce((n,v)=>n+v.decoded,0)];
 modes.sort((a,b)=>{const x=score(a),y=score(b);for(let i=0;i<x.length;i++)if(x[i]!==y[i])return y[i]-x[i];return a.step-b.step});
 return modes[0];
}
// The uncertainty for the relative difference includes both camera
// measurements. Do not chase sub-cadence or sub-uncertainty fluctuations.
const AUTO_TIMING_MAX_PASSES=3;
function timingTolerance(result){
 const uncertainties=result.rows.filter(r=>!r.error).map(r=>r.uncertainty).filter(Number.isFinite).sort((a,b)=>b-a);
 return Math.max(result.step,(uncertainties[0]||0)+(uncertainties[1]||0));
}
async function synchronizeTiming({snapshot,measure,apply,restore,settle,aborted=()=>false,progress=()=>{}}){
 let best=null,last=null,initial=null,passes=0,dirty=false,restored=false,rollbackError="";
 const check=()=>{if(aborted())throw Error("Synchronisation arrêtée.")};
 const valid=(r,s)=>r?.ok&&Number.isFinite(r.residual)&&[STEP_MS,SLOW_STEP_MS].includes(r.step)&&
  r.rows.length===s.length&&s.every(v=>r.rows.some(p=>p.name===v.name&&!p.error&&Number.isInteger(p.proposed)&&p.proposed>=0&&p.proposed<=20000));
 const result=(ok,error="")=>({ok,error,initial,last,passes,restored,rollbackError,stopped:aborted()});
 try{
  check();best=await snapshot();check();
  if(!Array.isArray(best)||best.length<2||best.length>8)throw Error("Instantané OBS incomplet.");
  const first=await measure(best,0);check();
  if(!valid(first,best))throw Error("Mesure initiale incomplète ou instable. Aucun retard modifié.");
  initial=last=first;
  for(let i=0;i<AUTO_TIMING_MAX_PASSES;i++){
   check();
   if(last.residual<=timingTolerance(last))return result(true);
   const targets=Object.fromEntries(last.rows.map(r=>[r.name,r.proposed]));
   if(best.every(v=>(v.enabled?v.delay:0)===targets[v.name]))return result(false,"Aucun autre retard calculable.");
   // Mark as dirty before requesting changes: even a lost HTTP response
   // could have reached OBS and partially modified filters.
   dirty=true;passes++;
   progress("Correction "+passes+"/"+AUTO_TIMING_MAX_PASSES+" · écart mesuré "+last.residual+" ms");
   const next=await apply(best,targets);
   if(!Array.isArray(next)||next.length!==best.length||!next.every(v=>(v.enabled?v.delay:0)===targets[v.name]))throw Error("Retards non confirmés par OBS.");
   check();await settle(best,next);check();
   const verified=await measure(next,passes);check();
   if(!valid(verified,next))throw Error("Mesure de contrôle incomplète ou instable.");
   if(verified.step!==last.step)throw Error("Cadence de la mire modifiée pendant la synchronisation.");
   // Only retain a verified improvement, or an alignment already inside
   // the actual measurement tolerance. Avoid oscillation on noise.
   if(verified.residual>last.residual||verified.residual>timingTolerance(verified)&&last.residual-verified.residual<Math.max(1,last.step/4))
    throw Error("La correction n’améliore pas suffisamment l’alignement.");
   best=next;last=verified;dirty=false;
   if(last.residual<=timingTolerance(last))return result(true);
  }
  return result(false,"Limite de 3 corrections atteinte ; dernier réglage mesuré conservé.");
 }catch(e){
  if(e.noMutation===true)dirty=false;
  if(dirty&&best){
   progress("Restauration des derniers retards vérifiés…");
   try{await restore(best);restored=true}catch(err){rollbackError=err.message}
  }
  return result(false,e.message);
 }
}

function pixelStats(img,roi){const x0=Math.floor(img.width*Math.min(roi[0].x,roi[1].x)),x1=Math.ceil(img.width*Math.max(roi[0].x,roi[1].x)),y0=Math.floor(img.height*Math.min(roi[0].y,roi[1].y)),y1=Math.ceil(img.height*Math.max(roi[0].y,roi[1].y));const h=[Array(256).fill(0),Array(256).fill(0),Array(256).fill(0)];let n=0,clipped=0,dark=0,bright=0;const step=Math.max(1,Math.floor(Math.sqrt((x1-x0)*(y1-y0)/18000)));for(let y=Math.max(0,y0);y<Math.min(img.height,y1);y+=step)for(let x=Math.max(0,x0);x<Math.min(img.width,x1);x+=step){const q=(y*img.width+x)*4,v=[img.data[q],img.data[q+1],img.data[q+2]];n++;const isDark=Math.min(...v)<8,isBright=Math.max(...v)>247;if(isDark)dark++;if(isBright)bright++;if(isDark||isBright)clipped++;for(let k=0;k<3;k++)h[k][v[k]]++}if(n<64)return null;const mean=h.map(hist=>{let total=0,count=0,seen=0;for(let i=0;i<256;i++){const next=seen+hist[i],take=Math.max(0,Math.min(next,n*.9)-Math.max(seen,n*.1));total+=take*i;count+=take;seen=next}return total/count});return{mean,hist:h,clipped:clipped/n,dark:dark/n,bright:bright/n,n}}
const rgb=n=>[n&255,n>>>8&255,n>>>16&255],pack=a=>a[0]|a[1]<<8|a[2]<<16;
function grayHasCast(stats){
 if(!stats?.mean||stats.mean.length!==3||!stats.mean.every(Number.isFinite))return false;
 return Math.max(...stats.mean)-Math.min(...stats.mean)>Math.max(25,median(stats.mean)*.22);
}
function diagnoseGray(stats){
 if(!stats)return{ok:false,reason:"Zone trop petite ou mal délimitée",hint:"Redélimite une zone d’au moins 64 pixels dans le gris."};
 if(!Array.isArray(stats.mean)||stats.mean.length!==3||!stats.mean.every(Number.isFinite)||!Number.isFinite(stats.clipped))return{ok:false,reason:"Mesure invalide",hint:"Vérifie l’image et redélimite la zone grise."};
 const channels=["R","V","B"],low=channels.filter((_,i)=>stats.mean[i]<25),high=channels.filter((_,i)=>stats.mean[i]>235),reasons=[];
 if(low.length)reasons.push("Trop sombre ("+low.join(", ")+")");
 if(high.length)reasons.push("Surexposé ("+high.join(", ")+")");
 if(stats.clipped>.12){
  const dark=stats.dark||0,bright=stats.bright||0;
  reasons.push(dark>0&&bright>0?"Noirs et blancs écrêtés":dark>0?"Noirs écrêtés":bright>0?"Blancs écrêtés":"Pixels écrêtés");
 }
 const hint=low.length&&high.length?"Vérifie la zone grise et la balance des blancs.":low.length?"Augmente l’exposition ou recadre dans le gris.":high.length?"Diminue l’exposition ou recadre dans le gris.":stats.clipped>.12?"Évite les bordures, reflets et zones hors écran.":"";
 return{ok:reasons.length===0,reason:reasons.join(" · ")||(grayHasCast(stats)?"Valide · dominante "+channels[stats.mean.indexOf(Math.max(...stats.mean))]:"Valide"),
  hint:hint||(!reasons.length&&grayHasCast(stats)?"Gris mesurable, mais balance des blancs non neutre.":"")};
}
function matchGray(ref,from,existing){if(!diagnoseGray(ref).ok||!diagnoseGray(from).ok)throw Error("Carte grise trop sombre, surexposée ou mal délimitée.");const ratios=ref.mean.map((v,i)=>v/from.mean[i]),max=Math.max(...ratios),gain=ratios.map(v=>clamp(v/max,.65,1)),old=rgb(existing.color_multiply??0xffffff),next=old.map((v,i)=>Math.round(v*gain[i]));const weighted=v=>v[0]*.2126+v[1]*.7152+v[2]*.0722,delta=clamp((weighted(ref.mean)-weighted(from.mean.map((v,i)=>v*gain[i])))/255,-.2,.2);return{settings:{color_multiply:pack(next),brightness:Math.round(clamp((existing.brightness||0)+delta,-1,1)*10000)/10000},gain,delta}}
// Closed-loop native calibration. Only use the controls advertised by the
// SoundLive VISCA extension; never invent Kelvin/tint or camera-specific ranges.
const AUTO_GRAY_MAX_TRIALS=24;
const nativeMap=rows=>Object.fromEntries((Array.isArray(rows)?rows:[]).map(r=>[r[0],r]));
const nativeValue=(rows,id)=>nativeMap(rows)[id]?.[3];
function nativeSupports(row,value){return !!row&&Number.isInteger(value)&&value>=row[1]&&value<=row[2]&&(row[4]===-1||value>=0&&value<=30&&(row[4]&(1<<value))!==0)}
function nativeSnapshot(group,rows){
 const r=nativeMap(rows),ids=group===1?(r[1]?.[3]===1?[1,2,3]:[1,4,5]):(r[6]?.[3]===1?[6,7]:[6]);
 return ids.filter(id=>nativeSupports(r[id],r[id]?.[3])).map(id=>[id,r[id][3]]);
}
function nativeRestored(group,actual,expected){
 const r=nativeMap(actual);
 return expected.every(([id,value])=>r[id]&&Math.abs(r[id][3]-value)<=([2,3].includes(id)?Math.max(1,Math.abs(value)*.05):0));
}
function autoGrayUniform(stats){
 if(!stats||!Array.isArray(stats.mean)||!stats.mean.every(Number.isFinite)||!Number.isFinite(stats.clipped))return false;
 // Reject a selection that includes the screen frame, reflections or a
 // checkerboard. A uniformly clipped channel is still a usable trial input.
 if(!stats.hist)return true;
 return stats.hist.every(h=>{
  const n=h.reduce((a,b)=>a+b,0),quantile=p=>{let total=0;for(let i=0;i<h.length;i++){total+=h[i];if(total>=n*p)return i}return 255};
  return n>=(stats.chartPatch===true?16:64)&&quantile(.9)-quantile(.1)<=80;
 });
}
function autoGrayScore(s){
 if(!autoGrayUniform(s))return Infinity;
 const hi=Math.max(...s.mean),lo=Math.min(...s.mean),mid=median(s.mean);
 return (diagnoseGray(s).ok?0:1000)+400*s.clipped+4*(Math.max(0,25-lo)+Math.max(0,hi-235))+.45*(hi-lo)+.25*Math.abs(mid-140);
}
function nativeWhiteBalanceTrials(rows,stats){
 const r=nativeMap(rows),blue=stats.mean[2]>stats.mean[0];
 const order=blue?[1,8,6,5,3,7,4,2]:[1,2,4,7,3,5,6,8];
 return order.filter(mode=>nativeSupports(r[6],mode)).map(mode=>[[6,mode],...(mode===1&&nativeSupports(r[7],0)?[[7,0]]:[])]);
}
function exposureDirection(stats){
 const hi=Math.max(...stats.mean),lo=Math.min(...stats.mean);
 return hi>235||(stats.bright||0)>.12?-1:lo<25||(stats.dark||0)>.12?1:0;
}
function nativeExposureTrial(rows,stats,manualFallback=false){
 const r=nativeMap(rows),hi=Math.max(...stats.mean),mid=median(stats.mean),direction=exposureDirection(stats);
 const tooBright=direction<0,tooDark=direction>0;
 // Use the brightest channel when clipping; do not drive a strongly blue
 // image brighter merely because red is missing.
 // A luminous chart can be much brighter than the rest of the venue.
 const chart=stats.chartPatch===true||stats.sceneProtected===true,limit=chart ? .5 : 1.5,brightTarget=chart?215:175;
 let delta=tooBright?Math.min(-.5,2*Math.log2(brightTarget/Math.max(1,hi))):tooDark?Math.max(.5,2*Math.log2(140/Math.max(1,mid))):0;
 delta=clamp(delta,-limit,limit);if(!delta)return [];
 const manual=r[1]?.[3]===1,ev=r[5],step=r[12]?.[3]>0?r[12][3]/1000:1/3;
 if(!manual&&!manualFallback&&ev){
  const shift=Math.sign(delta)*Math.max(1,Math.round(Math.abs(delta)/step)),value=clamp(ev[3]+shift,ev[1],ev[2]);
  const pairs=[];if(nativeSupports(r[4],0)&&r[4][3]!==0)pairs.push([4,0]);
  if(nativeSupports(ev,value)&&value!==ev[3])pairs.push([5,value]);
  if(pairs.length)return pairs;
 }
 if(!manual&&!nativeSupports(r[1],1))return [];
 if(!r[2]||!r[3])return [];
 const iso=r[2][3],shutter=r[3][3],factor=2**delta;
 if(iso<=0||shutter<=0)return [];
 const desired=clamp(Math.round(iso*factor),r[2][1],r[2][2]);
 // Preserve the shutter while ISO has headroom; do not introduce a slower
 // shutter than 1/50 s unless the camera was already slower.
 const shutterMax=Math.min(r[3][2],Math.max(shutter,20000000));
 const nextShutter=clamp(Math.round(shutter*factor*iso/Math.max(1,desired)),r[3][1],shutterMax);
 const changes=[];
 if(!manual)changes.push([1,1]);
 if(desired!==iso&&nativeSupports(r[2],desired))changes.push([2,desired]);
 if(nextShutter!==shutter&&nativeSupports(r[3],nextShutter)&&Math.abs(nextShutter-shutter)>Math.max(1,shutter*.02))changes.push([3,nextShutter]);
 // An explicit switch to manual must include the current exposure pair.
 if(!manual){if(!changes.some(p=>p[0]===2))changes.push([2,iso]);if(!changes.some(p=>p[0]===3))changes.push([3,shutter])}
 return changes;
}
async function adjustNativeGray({initial,groups,set,measure,aborted=()=>false,progress=()=>{},validate=()=>"",allowExposure=true,neutralize=false}){
 let stats=initial,attempts=0,bestObserved=initial,guardRejections=0;
 const actual={...groups},original={1:nativeSnapshot(1,groups[1]),2:nativeSnapshot(2,groups[2])},touched=new Set();
 const check=()=>{if(aborted())throw Error("Calibration arrêtée")};
 const rgbLabel=s=>s?.mean?.map(Math.round).join("/")||"—";
 const read=async()=>{
  const s=await measure();
  if(!s)throw Error("Image de la caméra indisponible pendant la mesure.");
  if(!autoGrayUniform(s))throw Error("Zone grise non uniforme : redélimite le gris.");
  const reason=validate(s);if(reason){const e=Error(reason);e.protection=true;throw e;}
  if(autoGrayScore(s)<autoGrayScore(bestObserved))bestObserved=s;
  return s;
 };
 const restore=async(group,pairs)=>{
  if(!pairs.length)throw Error("Valeurs initiales non restaurables via VISCA.");
  actual[group]=await set(group,pairs);
  if(!nativeRestored(group,actual[group],pairs))throw Error("La caméra n’a pas confirmé le retour aux valeurs précédentes.");
 };
 const trial=async(group,pairs,label)=>{
  check();if(attempts>=AUTO_GRAY_MAX_TRIALS||!pairs.length)return false;
  const r=nativeMap(actual[group]),before=nativeSnapshot(group,actual[group]);
  if(!before.length||!pairs.every(([id,v])=>nativeSupports(r[id],v))||pairs.every(([id,v])=>r[id][3]===v))return false;
  const previous=stats;
  touched.add(group);attempts++;progress(label+" · essai "+attempts+"/"+AUTO_GRAY_MAX_TRIALS);
  actual[group]=await set(group,pairs);check();
  let next;
  try{next=await read();check()}
  catch(e){
   if(!e.protection||!neutralize)throw e;
   guardRejections++;progress("Protection de l’image · "+e.message);
   await restore(group,before);stats=await read();check();return false;
  }
  if(autoGrayScore(next)+.05<autoGrayScore(previous)){stats=next;return true}
  await restore(group,before);stats=await read();check();return false;
 };
 // Clipped pixels cannot indicate how far beyond the sensor/processing
 // limit they are. Several real exposure changes may leave the measured RGB
 // flat (or briefly worsen the score). Sweep in one direction, retaining the
 // best *measured* position and stopping at valid data, reversal or a bound.
 // White balance trials remain individually evaluated.
 const exposureSweep=async(limit,forceManual)=>{
  const direction=exposureDirection(stats);
  let best={pairs:nativeSnapshot(1,actual[1]),score:autoGrayScore(stats)};
  if(!direction||!best.pairs.length)return;
  for(let i=0;i<limit&&!diagnoseGray(stats).ok&&attempts<AUTO_GRAY_MAX_TRIALS;i++){
   check();
   const r=nativeMap(actual[1]),before=nativeSnapshot(1,actual[1]),pairs=nativeExposureTrial(actual[1],stats,forceManual);
   if(!pairs.length||!before.length||!pairs.every(([id,v])=>nativeSupports(r[id],v))||pairs.every(([id,v])=>r[id][3]===v))break;
   // First exhaust EV; only enter manual mode in the explicit fallback sweep.
   if(!forceManual&&nativeValue(actual[1],1)!==1&&pairs.some(([id,v])=>id===1&&v===1))break;
   touched.add(1);attempts++;
   const label=forceManual||nativeValue(actual[1],1)===1?"Exposition manuelle":"Compensation EV";
   progress(label+" · essai "+attempts+"/"+AUTO_GRAY_MAX_TRIALS+" · RVB "+rgbLabel(stats));
   actual[1]=await set(1,pairs);check();
   stats=await read();check();
   const score=autoGrayScore(stats);
   if(score+.05<best.score)best={pairs:nativeSnapshot(1,actual[1]),score};
   if(diagnoseGray(stats).ok)return;
   // No hardware movement or crossing into the opposite clipping direction:
   // don't keep driving the exposure away from the target.
   if(nativeRestored(1,actual[1],before)||exposureDirection(stats)!==direction)break;
  }
  if(!nativeRestored(1,actual[1],best.pairs)){
   await restore(1,best.pairs);stats=await read();check();
  }
 };
 const exposure=async(limit)=>{
  await exposureSweep(limit,false);
  if(!diagnoseGray(stats).ok&&nativeValue(actual[1],1)!==1&&attempts<AUTO_GRAY_MAX_TRIALS)
   await exposureSweep(limit,true);
 };
 try{
  check();
  if(!stats)throw Error("Image de la caméra indisponible.");
  if(!autoGrayUniform(stats))throw Error("Zone grise non uniforme : redélimite le gris.");
  if(diagnoseGray(stats).ok&&(!neutralize||!grayHasCast(stats)))return {ok:true,stats,groups:actual,attempts,guardRejections};
  if(!original[1].length&&!original[2].length)throw Error("Aucun réglage exposition/balance des blancs disponible via VISCA.");
  const colorCast=()=>neutralize?grayHasCast(stats):Math.max(...stats.mean)-Math.min(...stats.mean)>40;
  const whiteBalance=async()=>{
   for(const pairs of nativeWhiteBalanceTrials(actual[2],stats)){
    check();if(!colorCast()||attempts>=AUTO_GRAY_MAX_TRIALS)break;
    await trial(2,pairs,"Balance des blancs · préréglage "+pairs[0][1]);
   }
  };
  if(neutralize){
   // A grey can be measurable without being neutral. Try white balance
   // first, with exposure left completely untouched unless authorised.
   if(colorCast())await whiteBalance();
   const beforeExposure=attempts;
   if(!diagnoseGray(stats).ok&&allowExposure)await exposure(5);
   if(attempts>beforeExposure&&colorCast())await whiteBalance();
   if(attempts>beforeExposure&&!diagnoseGray(stats).ok&&allowExposure&&attempts<AUTO_GRAY_MAX_TRIALS)await exposure(3);
  }else{
   if(colorCast())await trial(2,nativeWhiteBalanceTrials(actual[2],stats).find(p=>p[0][1]===1)||[],"Balance des blancs automatique");
   const scoreBeforeExposure=autoGrayScore(stats);
   if(allowExposure)await exposure(5);
   let progressMade=autoGrayScore(stats)+.05<scoreBeforeExposure;
   if(!diagnoseGray(stats).ok&&colorCast()){
    for(const pairs of nativeWhiteBalanceTrials(actual[2],stats)){
     check();if(diagnoseGray(stats).ok||attempts>=AUTO_GRAY_MAX_TRIALS)break;
     if(await trial(2,pairs,"Balance des blancs · préréglage "+pairs[0][1]))progressMade=true;
    }
   }
   if(progressMade&&allowExposure)await exposure(5);
  }
  check();
  if(!diagnoseGray(stats).ok)throw Error(!allowExposure?"Gris encore écrêté · exposition conservée. Réduis la luminosité de la mire ou utilise une carte grise mate.":"Diagnostic encore invalide après "+attempts+" essai(s) · meilleur RVB "+rgbLabel(bestObserved)+" · limites VISCA ou zone grise incorrecte.");
  // A second fresh, settled image must confirm validity before retaining changes.
  stats=await read();check();
  if(!diagnoseGray(stats).ok)throw Error("Diagnostic instable après correction.");
  return {ok:true,stats,groups:actual,attempts,guardRejections,partial:neutralize&&grayHasCast(stats),
   reason:neutralize&&grayHasCast(stats)?"Gris exploitable · dominante résiduelle malgré les préréglages VISCA.":""};
 }catch(e){
  const errors=[];
  for(const g of [...touched].reverse()){
   try{await restore(g,original[g])}catch(err){errors.push(err.message)}
  }
  if(touched.size)try{stats=await measure()}catch{stats=null}
  return {ok:false,stats,groups:actual,attempts,guardRejections,stopped:aborted(),restored:touched.size>0&&!errors.length,
   reason:e.message+(errors.length?" · RESTAURATION INCOMPLÈTE : "+errors.join(" · "):touched.size?" · Réglages VISCA précédents restaurés.":"")};
 }
}

const chartLuma=rgb=>rgb[0]*.2126+rgb[1]*.7152+rgb[2]*.0722;
function chartSceneTone(img,points){
 // Sparse, bounded histogram outside the selected quadrilateral. Camera
 // framing stays fixed during calibration; compare each camera to itself.
 const hist=new Uint32Array(256),step=Math.max(1,Math.floor(Math.sqrt(img.width*img.height/20000)));
 let count=0,total=0;
 for(let y=0;y<img.height;y+=step)for(let x=0;x<img.width;x+=step){
  total++;
  const u=(x+.5)/img.width,v=(y+.5)/img.height;
  if(points.every((p,i)=>{const q=points[(i+1)%4];return(q.x-p.x)*(v-p.y)-(q.y-p.y)*(u-p.x)>=0}))continue;
  const i=(y*img.width+x)*4;
  hist[Math.round(chartLuma([img.data[i],img.data[i+1],img.data[i+2]]))]++;count++;
 }
 if(count<200||count<total*.1)return null;
 const quantile=q=>{let n=0;for(let i=0;i<256;i++){n+=hist[i];if(n>=count*q)return i}return 255};
 return {black:quantile(.10),mid:quantile(.50),high:quantile(.90),blackClip:hist.slice(0,8).reduce((a,b)=>a+b,0)/count,whiteClip:hist.slice(248).reduce((a,b)=>a+b,0)/count};
}
function chartTone(chart){
 if(!chart?.patches||chart.patches.length!==24)return null;
 const gray=chart.patches.slice(0,6).map(p=>chartLuma(p.mean));
 return{black:gray[0],mid:gray[2],high:gray[5],span:gray[5]-gray[0],scene:chart.scene||null};
}
function chartReferenceTone(chart){
 const t=chartTone(chart);
 if(!t)return "";
 if(t.black>75)return "premier gris trop clair";
 if(t.mid<75||t.high<160)return "mire trop sombre";
 if(t.mid>200)return "gris moyen trop clair";
 if(t.span<100)return "contraste des gris insuffisant";
 return "";
}
function compareTone(x,y,label,ratio,absolute){
 if(y.black>x.black+8)return label+" : noirs relevés (voile gris).";
 if(Number.isFinite(x.blackClip)&&y.blackClip>x.blackClip+.10)return label+" : noirs bouchés.";
 if(Number.isFinite(x.whiteClip)&&y.whiteClip>x.whiteClip+.10)return label+" : blancs écrêtés.";
 if(x.mid>=25&&y.mid<x.mid-Math.max(12,x.mid*ratio))return label+" : tons moyens assombris.";
 if(x.high>=35&&y.high<x.high-Math.max(absolute,x.high*ratio))return label+" : hautes lumières assombries.";
 const span=x.high-x.black;
 if(span>=35&&y.high-y.black<span-Math.max(absolute,span*ratio))return label+" : contraste écrasé.";
 // In very dark scenes a small absolute change can be large relatively.
 if(x.high>=15&&y.high<x.high*.55)return label+" : scène trop assombrie.";
 return "";
}
function sceneToneGuard(initial,next){
 if(initial&&!next)return "Scène non mesurable après correction.";
 if(!initial||!next)return "";
 return compareTone(initial,next,"Scène",.23,16);
}
function graySceneGuard(initial,next){
 if(initial?.scene)return sceneToneGuard(initial.scene,next?.scene);
 // With no visible surroundings only the measured neutral patch can be
 // checked. In this case the caller already forbids exposure commands.
 if(!initial?.mean||!next?.mean)return "Zone neutre non mesurable après correction.";
 const a=chartLuma(initial.mean),b=chartLuma(next.mean);
 return a>=35&&b<a-Math.max(18,a*.23)?"Zone neutre : luminosité trop réduite.":"";
}
function graySceneStats(img,roi){
 const stats=pixelStats(img,roi);if(!stats)return null;
 const x0=Math.min(roi[0].x,roi[1].x),x1=Math.max(roi[0].x,roi[1].x),y0=Math.min(roi[0].y,roi[1].y),y1=Math.max(roi[0].y,roi[1].y);
 // Exclude the neutral patch and some margin around it; do not use that
 // luminous rectangle as the scene exposure reference.
 const dx=(x1-x0)*.20,dy=(y1-y0)*.20;
 const a=clamp(x0-dx,0,1),b=clamp(x1+dx,0,1),c=clamp(y0-dy,0,1),d=clamp(y1+dy,0,1);
 return{...stats,scene:chartSceneTone(img,[{x:a,y:c},{x:b,y:c},{x:b,y:d},{x:a,y:d}]),sceneProtected:true};
}
function chartToneGuard(initial,chart,native=false){
 const a=chartTone(initial),b=chartTone(chart);
 if(!a||!b)return "Tonalité de la mire non mesurable.";
 const sceneRisk=sceneToneGuard(a.scene,b.scene);if(sceneRisk)return sceneRisk;
 return compareTone(a,b,"Mire",native ? .32 : .22,native ? 25 : 18);
}
// The same chart is rendered on a local screen and a remote reader.
// Moderate patches leave headroom for camera exposure and gamut differences.
function readColorChart(img,points){
 if(!img?.data||!points||points.length!==4)return{error:"Délimite les quatre coins de la mire couleurs."};
 if(points.some(p=>!Number.isFinite(p.x+p.y)||p.x<0||p.x>1||p.y<0||p.y>1))return{error:"Mire hors image."};
 const cross=(a,b,c)=>(b.x-a.x)*(c.y-b.y)-(b.y-a.y)*(c.x-b.x);
 if(points.some((p,i)=>cross(p,points[(i+1)%4],points[(i+2)%4])<=0))return{error:"Coins dans le mauvais ordre ou mire déformée."};
 const warp=transform(points);if(!warp)return{error:"Mire trop petite."};
 const patches=[];
 for(let y=0;y<4;y++)for(let x=0;x<6;x++){
  const hist=Array.from({length:3},()=>Array(256).fill(0)),seen=new Set();let n=0,dark=0,bright=0,clipped=0;
  for(let dy=-4;dy<=4;dy++)for(let dx=-4;dx<=4;dx++){
   const p=warp((x+.5+dx*.055)/6,(y+.5+dy*.055)/4);
   if(!Number.isFinite(p.x+p.y)||p.x<0||p.x>=1||p.y<0||p.y>=1)return{error:"Mire hors image."};
   const i=(Math.floor(p.y*img.height)*img.width+Math.floor(p.x*img.width))*4;
   if(seen.has(i))continue;seen.add(i);n++;
   const v=[img.data[i],img.data[i+1],img.data[i+2]],d=Math.min(...v)<8,b=Math.max(...v)>247;
   dark+=Number(d);bright+=Number(b);clipped+=Number(d||b);v.forEach((v,k)=>hist[k][v]++);
  }
  if(n<16)return{error:"Mire trop petite : rapproche ou zoome la caméra."};
  const mean=hist.map(h=>{let total=0,count=0,seen=0;h.forEach((v,i)=>{const end=seen+v,take=Math.max(0,Math.min(end,n*.9)-Math.max(seen,n*.1));total+=take*i;count+=take;seen=end});return total/count});
  patches.push({mean,hist,n,chartPatch:true,clipped:clipped/n,dark:dark/n,bright:bright/n});
 }
 const gray=patches.slice(0,6).map(p=>p.mean.reduce((a,b)=>a+b)/3);
 // The darkest patch can be lifted by a screen reflection or camera black
 // processing. Accept that single inversion only if the rest of the ramp
 // remains ordered, with the first patch still below the third.
 const firstLifted=gray[1]<gray[0]-8&&gray[0]<=gray[2]+8;
 const rampStart=firstLifted?1:0;
 if(gray[5]-gray[rampStart]<40||gray.some((v,i)=>i>rampStart&&v<gray[i-1]-8))
  return{error:"Échelle des gris non reconnue : vérifie la mire et ses coins."};
 const uniform=patches.filter(p=>p.hist.every(h=>{let a=0,lo=0,hi=255;for(let i=0;i<256;i++){a+=h[i];if(a<=p.n*.1)lo=i;if(a>=p.n*.9){hi=i;break}}return hi-lo<=75})).length;
 const chroma=patches.slice(6).filter(p=>Math.max(...p.mean)-Math.min(...p.mean)>18).length;
 if(uniform<20||chroma<5)return{error:"Cases non uniformes ou couleurs non reconnues : vérifie les reflets et le cadrage."};
 return{patches,clipped:patches.filter(p=>p.clipped>.12).length,scene:chartSceneTone(img,points)};
}
function chartQuality(chart){
 if(chart?.error||!Array.isArray(chart?.patches)||chart.patches.length!==24)
  return{ok:false,ids:[],gray:0,color:0,reason:chart?.error||"Mire non mesurée."};
 const ids=chart.patches.flatMap((p,i)=>Number.isFinite(p.clipped)&&p.clipped<=.12&&p.mean?.every(Number.isFinite)?[i]:[]);
 const gray=ids.filter(i=>i<6).length,color=ids.length-gray;
 const toneProblem=chartReferenceTone(chart),enough=gray>=4&&color>=10,ok=enough&&!toneProblem;
 const reason=gray+"/6 gris et "+color+"/18 couleurs exploitables · "+(24-ids.length)+"/24 cases écrêtées";
 return{ok,ids,gray,color,reason:reason+(enough?"":" · référence insuffisante (minimum 4 gris et 10 couleurs)")+(toneProblem?" · référence insuffisante : "+toneProblem:"")};
}
function chartIndices(ref){const q=chartQuality(ref);return q.ok?q.ids:[]}
function chooseChartReference(samples,preferred){
 if(chartQuality(samples[preferred]).ok)return preferred;
 const score=name=>chartQuality(samples[name]);
 return Object.keys(samples).filter(n=>score(n).ok).sort((a,b)=>{
  const x=score(a),y=score(b);
  return y.ids.length-x.ids.length||y.gray-x.gray;
 })[0]||null;
}
function chartNativePatch(chart){
 if(chart?.error||!chart?.patches)return -1;
 // Correct the midpoint first. Even if it is valid, an overexposed
 // fourth grey can reveal substantial clipping across the chart.
 if(!diagnoseGray(chart.patches[2]).ok)return 2;
 const upper=chart.patches[3];
 if(!chartQuality(chart).ok&&!diagnoseGray(upper).ok&&exposureDirection(upper)<0)return 3;
 if(grayHasCast(chart.patches[2]))return 2;
 return -1;
}
function chartError(ref,view,ids=chartIndices(ref)){
 if(!view?.patches||!ids.length)return Infinity;
 let sum=0,count=0;for(const i of ids){const w=i<6?2:1;for(let k=0;k<3;k++){sum+=w*(ref.patches[i].mean[k]-view.patches[i].mean[k])**2;count+=w}}
 return Math.sqrt(sum/count);
}
// Do not introduce any additive luminance (brightness / color_add).
// The optimizer may adjust only bounded tonal curves and colour gains.
// Manual OBS adjustments remain available outside the auto procedure.
const CHART_PARAMS=[["contrast",-.25,.35,.08],["gamma",-.35,.55,.12],["saturation",-.3,.65,.15],["hue_shift",-25,25,5],["r",175,255,12],["g",175,255,12],["b",175,255,12]];
const CHART_SCALARS=4;
function chartVector(settings){return [...CHART_PARAMS.slice(0,CHART_SCALARS).map(([k])=>settings[k]??0),...rgb(settings.color_multiply??0xffffff)]}
function chartSettings(v,base){const s={...COLOR_DEFAULTS,...base};CHART_PARAMS.slice(0,CHART_SCALARS).forEach(([k],i)=>s[k]=Math.round(v[i]*10000)/10000);s.color_multiply=pack(v.slice(CHART_SCALARS).map(Math.round));return s}
function solveChart(matrix,target){
 // Ridge-regularized least squares with partial pivoting.
 const n=matrix.length,m=target.length,a=matrix.map((col,i)=>[...matrix.map((other,j)=>col.reduce((s,v,k)=>s+v*other[k],0)+(i===j?m*2:0)),col.reduce((s,v,k)=>s+v*target[k],0)]);
 for(let i=0;i<n;i++){let p=i;for(let j=i+1;j<n;j++)if(Math.abs(a[j][i])>Math.abs(a[p][i]))p=j;[a[i],a[p]]=[a[p],a[i]];const d=a[i][i];if(Math.abs(d)<1e-8)return Array(n).fill(0);for(let k=i;k<=n;k++)a[i][k]/=d;for(let j=0;j<n;j++)if(j!==i){const f=a[j][i];for(let k=i;k<=n;k++)a[j][k]-=f*a[i][k]}}
 return a.map(r=>r[n]);
}
async function optimizeChart({ref,initial,snapshot,apply,restore,measure,aborted=()=>false,progress=()=>{}}){
 const ids=chartIndices(ref),before=chartError(ref,initial,ids);
 let best={settings:snapshot.enabled?snapshot.settings:COLOR_DEFAULTS,snapshot,chart:initial,error:before},current=snapshot,dirty=false,rollbackError="",attempts=0,protectedTrials=0;
 const check=()=>{if(aborted())throw Error("Arrêt demandé.")};
 const vector=chart=>ids.flatMap(i=>chart.patches[i].mean.map(v=>v*(i<6?Math.SQRT2:1)));
 const result=(reason="")=>({before,after:best.error,clipped:best.chart?.clipped,attempts,reason,rollbackError,protectedTrials,toneBefore:chartTone(initial),toneAfter:chartTone(best.chart)});
 async function trial(settings){
  check();dirty=true;attempts++;progress("Mesure "+attempts+" · écart "+best.error.toFixed(1));
  current=await apply(settings,current);check();
  const chart=await measure();check();
  if(chart.error){
   if(/Échelle des gris|Cases non uniformes/.test(chart.error)){await returnBest();return null}
   throw Error(chart.error);
  }
  const risk=chartToneGuard(initial,chart);
  if(risk){protectedTrials++;progress("Protection du contraste · "+risk);await returnBest();return null}
  return{settings,snapshot:current,chart,error:chartError(ref,chart,ids)};
 }
 async function returnBest(){
  if(current!==best.snapshot){current=await restore(best.snapshot,current);const verified=await measure();if(verified.error)throw Error(verified.error);const risk=chartToneGuard(initial,verified);if(risk)throw Error("Contrôle après restauration : "+risk);const error=chartError(ref,verified,ids);if(error>best.error+3)throw Error("Mesure de contrôle instable.");best={...best,snapshot:current,chart:verified,error};}
  dirty=false;
 }
 if(!Number.isFinite(before))return result("Mire de référence ou caméra invalide.");
 try{
  for(let pass=0;pass<2&&best.error>8;pass++){
   check();const base=best,values=chartVector(base.settings),raw=vector(base.chart),target=vector(ref).map((v,i)=>v-raw[i]),matrix=[];
   for(let i=0;i<values.length;i++){
    const [,lo,hi,step]=CHART_PARAMS[i],probe=values.slice();probe[i]=clamp(values[i]+(values[i]+step>hi?-step:step),lo,hi);const delta=(probe[i]-values[i])/step;
    if(!delta){matrix.push(raw.map(()=>0));continue}
    const t=await trial(chartSettings(probe,base.settings));matrix.push(t?vector(t.chart).map((v,k)=>(v-raw[k])/delta):raw.map(()=>0));
    if(t&&t.error+.5<best.error&&t.chart.clipped<=base.chart.clipped)best=t;
   }
   const solution=solveChart(matrix,target);
   const v=values.map((x,i)=>{const [,lo,hi,step]=CHART_PARAMS[i];return clamp(x+clamp(solution[i],-2,2)*step,lo,hi)});
   const t=await trial(chartSettings(v,base.settings));if(t&&t.error+.5<best.error&&t.chart.clipped<=base.chart.clipped)best=t;
   await returnBest();
   if(base.error-best.error<.5)break;
  }
  return result(best.error<=8&&best.chart.clipped<=ref.clipped?"Harmonisation vérifiée":best.error<before-.5?"Amélioration mesurée · écart résiduel":protectedTrials?"Aucune amélioration sans altérer la tonalité ; réglages précédents conservés":"Pas d’amélioration mesurable");
 }catch(e){
  if(e.noMutation){if(dirty)rollbackError="État OBS modifié ailleurs ; vérifie le filtre.";dirty=false}
  if(dirty){try{await returnBest()}catch(err){rollbackError=err.message}}
  return result(e.message);
 }
}

if(typeof module!=="undefined"&&module.exports){module.exports={patternBits,markerTick,readPattern,unpattern,decodeMire,decodeMireDetailed,estimate,pixelStats,diagnoseGray,matchGray,transform,autoGrayUniform,autoGrayScore,nativeSnapshot,nativeExposureTrial,nativeWhiteBalanceTrials,adjustNativeGray,timingTolerance,synchronizeTiming,CHART_COLORS,readColorChart,grayHasCast,graySceneStats,graySceneGuard,sceneToneGuard,chartTone,chartToneGuard,chartQuality,chartNativePatch,chooseChartReference,chartError,optimizeChart};}
if(typeof document!=="undefined") run();
function run(){
const q=id=>document.getElementById(id);
function fullscreen(){if(document.fullscreenElement)document.exitFullscreen();else document.documentElement.requestFullscreen().catch(()=>{})}
if(new URLSearchParams(location.search).has("target")){
 const params=new URLSearchParams(location.search);let step=params.has("slow")?SLOW_STEP_MS:STEP_MS,prev=-1;
 q("app").hidden=true;q("target").hidden=false;q("targetFullscreen").onclick=fullscreen;
 const setMode=mode=>{q("target").classList.toggle("gray",mode==="gray");q("target").classList.toggle("chart",mode==="color");q("localPatches").hidden=mode!=="color";q("grayTarget").textContent=mode==="gray"?"Mire temporelle":"Gris";q("colorTarget").textContent=mode==="color"?"Mire temporelle":"Couleurs"};
 for(const color of CHART_COLORS){const patch=document.createElement("div");patch.style.backgroundColor=color;q("localPatches").append(patch)}
 q("grayTarget").onclick=()=>setMode(q("target").classList.contains("gray")?"time":"gray");
 q("colorTarget").onclick=()=>setMode(q("target").classList.contains("chart")?"time":"color");setMode(params.has("color")?"color":"time");
 function rateLabel(){q("targetRate").textContent=step===SLOW_STEP_MS?"ROBUSTE · 120 ms":"PRÉCISE · 40 ms"}
 q("targetRate").onclick=()=>{step=step===STEP_MS?SLOW_STEP_MS:STEP_MS;prev=-1;rateLabel()};rateLabel();
 const ctx=q("pattern").getContext("2d");function draw(now){const tick=markerTick(now,step);if(tick!==prev){prev=tick;patternBits(tick,step).forEach((v,i)=>{ctx.fillStyle=v?"#fff":"#000";ctx.fillRect(i%8*100,(i>>3)*100,100,100)});q("targetTime").textContent=(tick*STEP_MS/1000).toFixed(2)+" s · "+step+" ms"}requestAnimationFrame(draw)}requestAnimationFrame(draw);return
}
q("fullscreen").onclick=fullscreen;
// Native <dialog>, styled to match the régie. Only an explicit acceptance
// sends a command; Escape, Cancel and closing the modal all cancel.
const confirmation=q("calConfirm");
let resolveConfirmation=null;
function confirmAction(title,message,action="CONFIRMER",danger=false){
 if(resolveConfirmation||confirmation.open)return Promise.resolve(false);
 q("calConfirmTitle").textContent=title;q("calConfirmMessage").textContent=message;
 const accept=q("calConfirmAccept");accept.textContent=action;accept.className=danger?"red":"green";
 confirmation.returnValue="";
 return new Promise(resolve=>{
  resolveConfirmation=resolve;
  try{confirmation.showModal();q("calConfirmCancel").focus()}
  catch{resolveConfirmation=null;resolve(false);status("Ouverture de la confirmation impossible.",true)}
 });
}
q("calConfirmCancel").onclick=()=>confirmation.close("cancel");
q("calConfirmAccept").onclick=()=>confirmation.close("accept");
confirmation.oncancel=e=>{e.preventDefault();confirmation.close("cancel")};
confirmation.onclose=()=>{const resolve=resolveConfirmation;resolveConfirmation=null;if(resolve)resolve(confirmation.returnValue==="accept")};

// Independent of the OBS websocket. Only one physical display is leased at a time.
let mireData={readers:[],active:null},mireBusy=false,mireLoading=false,mireLocked=false,mireSelection="",mireOptions="";
const mireEndpoint="/api/production-obs/calibration/mire";
const mireNames={time:"Mire temporelle · 40 ms","time-slow":"Mire temporelle robuste · 120 ms",color:"Mire couleurs",gray:"Gris neutre"};
function mireKey(r){return r.reader+":"+r.output}
function mireControls(){
 const selected=mireData.readers.find(r=>mireKey(r)===q("mireReader").value);
 for(const id of ["mireTime","mireSlow","mireColor","mireGray"])q(id).disabled=mireLocked||mireBusy||mireLoading||!selected?.available;
 q("mireStop").disabled=mireLocked||mireBusy||mireLoading||!mireData.active;q("mireReader").disabled=mireLocked||mireBusy;
 q("mireRefresh").disabled=mireBusy||mireLoading;
}
function renderMire(data){
 mireData=data;const select=q("mireReader"),current=select.value||mireSelection;
 const signature=JSON.stringify(data.readers);
 if(signature!==mireOptions){
  const opts=[new Option("Sélectionner un lecteur / écran","")];
  for(const r of data.readers){const o=new Option(r.label+(r.available?"":" — "+r.reason),mireKey(r));o.disabled=!r.available;opts.push(o)}
  select.replaceChildren(...opts);mireOptions=signature;
  select.value=data.readers.some(r=>mireKey(r)===current&&r.available)?current:(data.active?mireKey(data.active):"");
 }
 mireSelection=select.value;
 const a=data.active;
 q("mireStatus").textContent=a?mireNames[a.mode]+" · "+a.label+" · "+(a.ready?"AFFICHAGE CONNECTÉ":"En attente du lecteur…")+" · "+Math.floor(a.remaining/60)+":"+String(a.remaining%60).padStart(2,"0"):(data.readers.some(r=>r.available)?"Aucune mire active.":"Aucun écran compatible en ligne.");
 q("mireStatus").classList.toggle("error",false);mireControls();
}
async function mireFetch(action,params={}){
 const response=await fetch(mireEndpoint,action?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({action,...params}),cache:"no-store"}:{cache:"no-store"});
 const data=await response.json();if(!response.ok)throw Error(data.error||"Mire indisponible");
 if(!Array.isArray(data.readers))throw Error("Liste des lecteurs indisponible");return data
}
async function refreshMire(){
 if(mireLoading||mireBusy)return;mireLoading=true;mireControls();
 try{renderMire(await mireFetch())}catch(e){q("mireStatus").textContent=e.message;q("mireStatus").classList.toggle("error",true)}finally{mireLoading=false;mireControls()}
}
async function setMire(mode){
 if(mireLocked||mireBusy||mireLoading)return;
 const target=mireData.readers.find(r=>mireKey(r)===q("mireReader").value);
 if(mode&&(!target?.available))return;
 mireBusy=true;mireControls();
 try{if(mode&&mireData.active&&mireKey(mireData.active)!==mireKey(target)&&!await confirmAction("Changer de lecteur","Le premier lecteur reprendra sa source. Diffuser la mire sur "+target.label+" ?","CHANGER DE LECTEUR"))return;renderMire(await mireFetch(mode?"start":"stop",mode?{reader:target.reader,output:target.output,mode}:{}));if(!mode)q("mireStatus").textContent="Retour à la source demandé. Le lecteur reprend sa configuration au prochain échange."}
 catch(e){q("mireStatus").textContent=e.message;q("mireStatus").classList.toggle("error",true)}finally{mireBusy=false;mireControls()}
}
q("mireReader").onchange=()=>{mireSelection=q("mireReader").value;mireControls()};
q("mireRefresh").onclick=refreshMire;q("mireTime").onclick=()=>setMire("time");q("mireSlow").onclick=()=>setMire("time-slow");q("mireColor").onclick=()=>setMire("color");q("mireGray").onclick=()=>setMire("gray");q("mireStop").onclick=()=>setMire(null);
refreshMire();setInterval(()=>{if(document.visibilityState==="visible")refreshMire()},2500);

const state={collection:"",cameras:[],audio:[],bindings:{},profiles:[],selected:"",reference:"",included:new Set(),frames:new Map(),regions:Object.create(null),native:Object.create(null),connected:false,preview:true,busy:false,polling:false,measuring:false,abort:false,timing:null,timingProgress:null,timingAutoResult:false,colors:null,mark:null,liveQueue:new Map(),liveTimer:null};
function status(message,error=false){q("status").textContent=message;q("status").classList.toggle("error",error)}
function showInfo(id,message,err=false){q(id).textContent=message;q(id).classList.toggle("error",err)}
function el(tag,txt,cls){const e=document.createElement(tag);if(txt!==undefined)e.textContent=txt;if(cls)e.className=cls;return e}
async function request(action,data={}){const response=await fetch("/api/production-obs/calibration",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({action,collection:state.collection,allow_live:q("allowLive").checked,...data}),cache:"no-store"});const result=await response.json();if(!response.ok)throw Error(result.error||"Requête impossible");return result}
function cam(name){return state.cameras.find(x=>x.name===name)}
function checked(){return state.cameras.filter(c=>state.included.has(c.name)&&!c.error).map(c=>c.name)}
function updatePublic(data){if(data.bindings)state.bindings=data.bindings;if(data.profiles){state.profiles=data.profiles;renderProfiles()}if(data.host&&!q("host").value)q("host").value=data.host;}
function regionKey(){return "soundlive-calibration-regions/"+state.collection}
function saveRegions(){try{localStorage.setItem(regionKey(),JSON.stringify(state.regions))}catch{}}
function loadRegions(){try{state.regions=Object.assign(Object.create(null),JSON.parse(localStorage.getItem(regionKey())||"{}")||{})}catch{state.regions=Object.create(null)}}
function loadInventory(data){const changed=state.collection!==data.collection;updatePublic(data);state.collection=data.collection;state.cameras=data.cameras;state.audio=data.audio;state.connected=true;q("connected").textContent="OBS CONNECTÉ";q("connected").className="pill ok";q("collection").textContent=data.collection||"Collection OBS";q("air").textContent=data.live?"DIRECT / ENREGISTREMENT ACTIF":"Hors diffusion";q("air").className=data.live?"warn":"muted";
 if(changed){state.frames.clear();state.timing=null;state.timingProgress=null;state.timingAutoResult=false;state.colors=null;state.native=Object.create(null);state.included=new Set(data.cameras.filter(c=>!c.error).slice(0,8).map(c=>c.name));loadRegions();}
 state.included=new Set([...state.included].filter(n=>cam(n)));if(!state.included.size)state.included=new Set(data.cameras.filter(c=>!c.error).slice(0,8).map(c=>c.name));
 if(!cam(state.selected)||changed)state.selected=checked()[0]||"";if(!cam(state.reference)||changed)state.reference=checked()[0]||"";
 renderCams();renderSelected();renderTiming();renderAudio();renderProfiles();q("config").open=false;q("password").value="";
}
async function task(fn,onError=null){if(state.busy||state.measuring){if(onError)onError("Une opération est déjà en cours.");return}state.busy=true;try{while(state.polling)await new Promise(r=>setTimeout(r,40));await fn()}catch(e){status(e.message,true);if(onError)onError(e.message)}finally{state.busy=false;flushLive()}}
q("connect").onclick=()=>task(async()=>{status("Connexion à OBS…");loadInventory(await request("configure",{host:q("host").value,password:q("password").value,clear_password:q("clearPassword").checked}));status("Sources OBS chargées.")});
q("refresh").onclick=()=>task(async()=>{status("Lecture des sources…");loadInventory(await request("list"));status("Sources OBS actualisées.")});
q("previewToggle").onclick=()=>{state.preview=!state.preview;q("previewToggle").textContent=state.preview?"Suspendre les aperçus":"Relancer les aperçus"};
function invalidate(){state.timing=null;state.timingProgress=null;state.timingAutoResult=false;state.colors=null;q("applyTiming").disabled=true;q("applyColor").disabled=true;q("simulation").hidden=true;q("grayDiagnostics").hidden=true;q("grayRows").replaceChildren();renderTiming()}
function pick(name){if(!cam(name)||cam(name).error||state.measuring)return;state.selected=name;state.mark=null;renderCams();renderSelected()}
function renderCams(){const wrap=q("cameras");wrap.replaceChildren();if(!state.cameras.length){wrap.append(el("p","Aucune source caméra compatible dans cette collection.","muted"));return}
 for(const c of state.cameras){const box=el("div",undefined,"cam"+(c.name===state.selected?" selected":"")+(c.name===state.reference?" reference":""));const image=el("img");image.alt=c.name;const f=state.frames.get(c.name);if(f?.src)image.src=f.src;image.dataset.camera=c.name;image.onclick=()=>pick(c.name);const preview=el("div",undefined,"cam-preview");preview.append(image);box.append(preview);
 const head=el("div",undefined,"camhead"),check=el("input");check.type="checkbox";check.checked=state.included.has(c.name);check.disabled=!!c.error||state.measuring;check.title="Inclure dans la calibration";check.onchange=()=>{if(check.checked&&state.included.size>=8){check.checked=false;status("8 sources maximum à la fois.",true);return}check.checked?state.included.add(c.name):state.included.delete(c.name);invalidate()};head.append(check);const name=el("button",c.name,"choose");name.title=c.name;name.onclick=()=>pick(c.name);head.append(name);const isRef=c.name===state.reference,star=el("button",isRef?"★ RÉFÉRENCE":"☆ RÉF.","camref"+(isRef?" active":""));star.title=isRef?"Caméra de référence actuelle":"Définir "+c.name+" comme caméra de référence";star.setAttribute("aria-label",star.title);star.setAttribute("aria-pressed",String(isRef));star.disabled=!!c.error||state.measuring;star.onclick=()=>{state.reference=c.name;state.mark=null;invalidate();renderCams();renderSelected()};preview.append(star);box.append(head);
 const foot=el("div",undefined,"camfoot");if(c.replay_duplicates?.length){const warn=el("span","NDI dupliqué : "+c.replay_duplicates.join(", "),"warn");foot.append(warn)}foot.append(el("span",c.error||((c.delay_enabled?c.delay:0)+" ms · "+(c.kind||"OBS")+(c.replay_order==="aligné"?" · Capture Replay après retard":c.replay_order==="à aligner"?" · Replay à aligner":c.replay_order==="absent"?" · Capture Replay locale absente":c.replay_order==="désactivé"?" · Capture Replay désactivée":c.replay_order==="sans retard"?" · Capture Replay sans retard":""))));const signal=el("span",f?.error?"INDISPONIBLE":f?.src?"IMAGE":"ATTENTE","signal"+(f?.error?" error":""));signal.dataset.signal=c.name;foot.append(signal);box.append(foot);wrap.append(box)}
}
function drawView(id,name,mode=null){const canvas=q(id),ctx=canvas.getContext("2d"),f=state.frames.get(name);if(!f?.img){ctx.clearRect(0,0,canvas.width,canvas.height);return}if(canvas.width!==f.img.width||canvas.height!==f.img.height){canvas.width=f.img.width;canvas.height=f.img.height}ctx.drawImage(f.img,0,0);const regions=state.regions[name]||{};for(const [kind,pts] of Object.entries(regions)){if(!Array.isArray(pts)||pts.length<2)continue;ctx.strokeStyle=kind==="time"?"#4db9ff":kind==="chart"?"#ffd56c":"#37dc93";ctx.lineWidth=2;ctx.beginPath();if(kind==="gray"){const [a,b]=pts;ctx.rect(a.x*canvas.width,a.y*canvas.height,(b.x-a.x)*canvas.width,(b.y-a.y)*canvas.height)}else{pts.forEach((p,i)=>i?ctx.lineTo(p.x*canvas.width,p.y*canvas.height):ctx.moveTo(p.x*canvas.width,p.y*canvas.height));if(pts.length===4)ctx.closePath()}ctx.stroke()}if(state.mark?.name===name){ctx.fillStyle="#ffd56c";for(const p of state.mark.points){ctx.beginPath();ctx.arc(p.x*canvas.width,p.y*canvas.height,5,0,2*Math.PI);ctx.fill()}}}
function hist(id,name,metric){const f=state.frames.get(name),canvas=q(id),ctx=canvas.getContext("2d");ctx.clearRect(0,0,canvas.width,canvas.height);if(!f?.data)return;const stats=pixelStats(f.data,[{x:0,y:0},{x:1,y:1}]);if(!stats)return;const max=Math.max(...stats.hist.flat());["#f87171","#4ade80","#60a5fa"].forEach((col,k)=>{ctx.beginPath();ctx.strokeStyle=col;ctx.lineWidth=1.2;stats.hist[k].forEach((n,x)=>{const px=x*canvas.width/255,py=canvas.height-1-(canvas.height-3)*Math.sqrt(n/max);x?ctx.lineTo(px,py):ctx.moveTo(px,py)});ctx.stroke()});q(metric).textContent="RGB "+stats.mean.map(x=>Math.round(x)).join(" / ")+" · écrêtage "+Math.round(stats.clipped*100)+" %"}
function repaint(){drawView("referenceView",state.reference);drawView("selectedView",state.selected);hist("refHist",state.reference,"refMetrics");hist("selHist",state.selected,"selMetrics")}
function renderSelected(){const c=cam(state.selected);q("refName").textContent="★ "+(state.reference||"Référence");q("clapReference").textContent="Caméra de référence : "+(state.reference||"—");q("selectedName").textContent=state.selected||"Caméra sélectionnée";q("manualDelay").value=c?.delay||0;q("cameraIP").value=state.bindings[state.collection]?.[state.selected]||"";renderColor();renderNative();repaint();paintSimulation()}
q("markTime").onclick=()=>mark("time");q("markGray").onclick=()=>mark("gray");q("markChart").onclick=()=>mark("chart");
function mark(kind){if(!state.selected||state.measuring)return;state.mark={kind,name:state.selected,points:[]};showInfo("markHint",kind!=="gray"?"Clique les 4 coins de la grille sur la vue sélectionnée (HG → HD → BD → BG).":"Clique deux coins opposés de la carte grise sur la vue sélectionnée.");}
q("selectedView").onclick=e=>{const m=state.mark;if(!m||m.name!==state.selected||!state.frames.get(m.name)?.data)return;const r=e.currentTarget.getBoundingClientRect(),c=e.currentTarget;const scale=Math.min(r.width/c.width,r.height/c.height),w=c.width*scale,h=c.height*scale;const x=(e.clientX-r.left-(r.width-w)/2)/w,y=(e.clientY-r.top-(r.height-h)/2)/h;if(x<0||x>1||y<0||y>1)return;m.points.push({x,y});if(m.points.length===(m.kind==="gray"?2:4)){(state.regions[m.name]??={})[m.kind]=m.points;state.mark=null;saveRegions();invalidate();showInfo("markHint","Zone enregistrée · "+m.name)}else showInfo("markHint",m.points.length+" point(s) enregistré(s).");repaint()};
async function imageData(src){const img=new Image();img.src=src;await img.decode();const cn=document.createElement("canvas");cn.width=img.naturalWidth;cn.height=img.naturalHeight;const ctx=cn.getContext("2d",{willReadFrequently:true});ctx.drawImage(img,0,0);return {img,data:ctx.getImageData(0,0,cn.width,cn.height)}}
async function getFrames(names){const result=await request("preview",{names});await Promise.all(result.frames.map(async f=>{if(f.error){state.frames.set(f.name,{error:f.error});return}try{const d=await imageData(f.image);state.frames.set(f.name,{...d,src:f.image,start:f.start,end:f.end})}catch{state.frames.set(f.name,{error:"Image invalide"})}}));for(const img of q("cameras").querySelectorAll("img")){const f=state.frames.get(img.dataset.camera);if(f?.src)img.src=f.src;else if(f?.error)img.removeAttribute("src")}for(const s of q("cameras").querySelectorAll("[data-signal]")){const f=state.frames.get(s.dataset.signal);s.textContent=f?.error?"INDISPONIBLE":f?.src?"IMAGE":"ATTENTE";s.classList.toggle("error",!!f?.error)}repaint();return result.frames}
async function poll(){if(document.visibilityState==="visible"&&state.connected&&state.preview&&!state.busy&&!state.measuring&&!state.liveQueue.size){const names=[...new Set([state.selected,state.reference,...checked()].filter(Boolean))].slice(0,8);if(names.length){state.polling=true;try{await getFrames(names)}catch(e){status("Aperçu OBS : "+e.message,true)}finally{state.polling=false}}}setTimeout(poll,1500)}
function renderTiming(){
 const wrap=q("timingRows");wrap.replaceChildren();
 for(const name of checked()){
  const c=cam(name),r=state.timing?.rows.find(x=>x.name===name),p=state.timingProgress?.[name],tr=el("tr");
  const count=p?p.decoded+"/"+p.attempts+" · "+(r?.count||0)+" utiles":"—";
  const detail=el("td",r?.error||(r?"+ "+r.relative+" ms":"—"),r?.error&&!state.measuring?"error":"");
  if(r?.uncertainty!=null)detail.append(el("div","± "+r.uncertainty+" ms","muted small"));
  if(p&&r?.error&&p.lastError&&r.decoded===0)detail.append(el("div",p.lastError,"muted small"));
  tr.append(el("td",name),el("td",count),detail,el("td",(c.delay_enabled?c.delay:0)+" ms"),
   el("td",state.timing?.ok&&!state.measuring&&!state.timingAutoResult&&r&&!r.error?r.proposed+" ms":"—"));
  wrap.append(tr);
 }
 q("applyTiming").disabled=state.measuring||state.timingAutoResult||!state.timing?.ok;
}
async function measureTiming(names,delays,prefix="Calibration temporelle"){
 state.timing=null;
 const samples=Object.fromEntries(names.map(n=>[n,[]]));
 state.timingProgress=Object.fromEntries(names.map(n=>[n,{attempts:0,decoded:0,lastError:""}]));
 const regions=Object.fromEntries(names.map(n=>[n,state.regions[n].time]));
 renderCams();renderTiming();
 const begin=performance.now();let rounds=0,modeChanged=false,failedRequests=0;
  while(rounds<TIMING_MAX_ROUNDS&&!state.abort&&performance.now()-begin<TIMING_MAX_MS){
   const progress=prefix+" · "+(rounds+1)+"/"+TIMING_MAX_ROUNDS+" · "+Math.round((performance.now()-begin)/1000)+" s";
   status(progress);showInfo("timingInfo",progress+" · laisse les caméras et la mire immobiles.");
   let fresh,requestError="";
   try{fresh=new Set((await getFrames(names)).map(f=>f.name));failedRequests=0}
   catch(e){fresh=new Set();requestError=e.message||"Capture OBS indisponible";failedRequests++}
   if(state.abort)break;
   rounds++;
   for(const n of names){
    const p=state.timingProgress[n],f=state.frames.get(n);p.attempts++;
    if(!fresh.has(n)||!f?.data){p.lastError=requestError||(fresh.has(n)&&f?.error)||"Image OBS indisponible";continue}
    const decoded=decodeMireDetailed(f.data,regions[n]);
    if(decoded.error){p.lastError=decoded.error;continue}
    p.decoded++;p.lastError="";
    samples[n].push({tick:decoded.tick,step:decoded.step,start:f.start,end:f.end});
   }
   state.timing=estimate(samples,delays);
   modeChanged=new Set(Object.values(samples).flatMap(a=>a.map(s=>s.step))).size>1;
   renderTiming();
   if(failedRequests>=3)throw Error("Captures OBS indisponibles après trois tentatives : "+requestError);
   if(rounds>=TIMING_MIN_ROUNDS&&state.timing.ok)break;
   await new Promise(r=>setTimeout(r,70+Math.floor(Math.random()*80)));
  }
 if(state.abort)throw Error("Calibration arrêtée.");
 state.timing=estimate(samples,delays);
 const cadence=state.timing.step===SLOW_STEP_MS?"Mire robuste (120 ms)":"Mire précise (40 ms)";
 const mixed=modeChanged?" · Cadences mélangées : seule la cadence retenue est utilisée.":"";
 const message=state.timing.ok?cadence+" · écart actuel estimé : "+state.timing.residual+" ms · incertitude par caméra jusqu’à ±"+state.timing.uncertainty+" ms. Vérifie après application."+mixed:cadence+" · mesure incomplète après "+rounds+" captures. Vérifie les codes utiles et le diagnostic de chaque caméra. Essaie la mire robuste si nécessaire."+mixed;
 showInfo("timingInfo",message,!state.timing.ok);
 return state.timing;
}
let autoTimingRunning=false;
if(typeof window!=="undefined")window.addEventListener("beforeunload",e=>{if(autoTimingRunning){e.preventDefault();e.returnValue=""}});
async function runTiming(automatic=false){
 if(state.busy||state.measuring)return;
 const names=checked();
 if(names.length<2||names.some(n=>state.regions[n]?.time?.length!==4)){
  const message="Délimite la mire temporelle des caméras cochées (au moins 2).";status(message,true);showInfo("timingInfo",message,true);return;
 }
 if(automatic&&state.liveQueue.size){showInfo("timingInfo","Attends la fin des réglages manuels en cours.",true);return}
 state.measuring=true;state.abort=false;state.mark=null;state.timing=null;state.timingAutoResult=false;mireLocked=true;mireControls();
 q("measure").disabled=true;q("autoTiming").disabled=true;q("stopMeasure").disabled=true;
 renderCams();renderTiming();
 try{
  if(automatic&&!await confirmAction("Synchronisation automatique OBS","Garde la mire temporelle visible et les caméras immobiles. SoundLive va mesurer puis appliquer jusqu’à 3 corrections et vérifier l’écart. Les derniers réglages vérifiés seront conservés ou restaurés si une correction échoue. Ne lance ni direct ni enregistrement.","SYNCHRONISER"))return;
  autoTimingRunning=automatic;q("stopMeasure").disabled=false;
  while(state.polling&&!state.abort)await new Promise(r=>setTimeout(r,40));
  if(!automatic){
   const delays=Object.fromEntries(names.map(n=>[n,cam(n).delay_enabled?cam(n).delay:0]));
   const result=await measureTiming(names,delays);
   status(result.ok?"Proposition calculée. Rien n’a été modifié dans OBS.":"Calibration non validée.",!result.ok);
   return;
  }
  const autoRequest=async(action,params)=>{
   const response=await request(action,{...params,allow_live:false});
   mergeRows(response.cameras);
   if(response.errors?.length){const error=Error(response.errors.join(" · "));if(action==="timing_auto_apply"&&response.modified===false)error.noMutation=true;throw error}
   if(!Array.isArray(response.snapshots)||response.snapshots.length!==names.length||
      names.some(n=>!response.snapshots.some(s=>s.name===n)))throw Error("Instantané OBS incomplet.");
   return response.snapshots;
  };
  const effective=s=>s.enabled?s.delay:0;
  const result=await synchronizeTiming({
   snapshot:()=>autoRequest("timing_auto_snapshot",{names}),
   measure:(snapshots,pass)=>measureTiming(names,Object.fromEntries(snapshots.map(s=>[s.name,effective(s)])),pass?"Vérification après correction "+pass:"Mesure initiale"),
   apply:(snapshots,delays)=>autoRequest("timing_auto_apply",{snapshots,delays}),
   restore:snapshots=>autoRequest("timing_auto_restore",{snapshots}),
   settle:async(before,after)=>{
    // Wait for the existing async delay queues to fill/drain before sampling.
    const ms=750+Math.max(...before.map(effective),...after.map(effective));
    showInfo("timingInfo","Stabilisation des retards OBS · "+(ms/1000).toFixed(1)+" s");
    for(let left=ms;left>0&&!state.abort;left-=100)await new Promise(r=>setTimeout(r,Math.min(100,left)));
   },
   aborted:()=>state.abort,progress:message=>{status(message);showInfo("timingInfo",message)}
  });
  state.timingAutoResult=true;
  state.timing=result.rollbackError||result.restored||result.stopped?null:result.last;
  if(!state.timing)state.timingProgress=null;
  const summary=result.initial&&result.last?"Écart mesuré "+result.initial.residual+" → "+result.last.residual+" ms · marge de mesure "+timingTolerance(result.last)+" ms · "+result.passes+" correction(s). ":"";
  let message=result.ok?"Synchronisation vérifiée. "+summary:result.error+" "+summary;
  if(result.restored)message+="Derniers retards vérifiés restaurés ; relance une mesure pour confirmer.";
  else if(result.rollbackError)message+="RESTAURATION NON CONFIRMÉE : "+result.rollbackError;
  else if(!result.passes)message+="Aucune modification de retard.";
  else if(!result.ok)message+="Aucune correction supplémentaire validée.";
  if(result.ok&&result.passes)message+="Renouvelle le buffer Replay avant la prestation.";
  status(message,!result.ok);showInfo("timingInfo",message,!result.ok);
 }catch(e){
  state.timing=null;
  const message=state.abort?"Calibration arrêtée. Aucun retard modifié.":e.message;
  status(message,!state.abort);showInfo("timingInfo",message,!state.abort);
 }finally{
  autoTimingRunning=false;state.measuring=false;mireLocked=false;mireControls();q("measure").disabled=false;q("autoTiming").disabled=false;q("stopMeasure").disabled=true;renderCams();renderTiming();flushLive();
 }
}
q("measure").onclick=()=>runTiming(false);
q("autoTiming").onclick=()=>runTiming(true);
q("stopMeasure").onclick=()=>{state.abort=true};
function mergeRows(rows){for(const r of rows||[]){const c=cam(r.name);if(c&&!r.error)Object.assign(c,r)}renderCams();renderTiming()}
async function apply(changes){const r=await request("apply",{changes});mergeRows(r.cameras);const errors=r.cameras.filter(c=>c.error);status(errors.length?errors.map(c=>c.name+" : "+c.error).join(" · "):"Réglages confirmés par OBS.",!!errors.length);return r}
q("applyTiming").onclick=()=>task(async()=>{if(!state.timing?.ok)return;if(!await confirmAction("Appliquer les retards","Appliquer les retards calculés ? Les images peuvent se figer brièvement lors du changement.","APPLIQUER"))return;await apply(state.timing.rows.map(r=>({name:r.name,delay:r.proposed})));state.timing=null;state.timingProgress=null;renderTiming();showInfo("timingInfo","Relance une mesure pour confirmer l’alignement. Pour le Replay local, renouvelle le buffer avant la prestation.")});
const RESET_LABEL={timing:"Synchronisation",gray:"Gris",native:"VISCA",color:"Couleurs"};
const RESET_DETAILS={timing:"Retards vidéo OBS remis à 0 ms.",gray:"Zone grise enregistrée, diagnostic et proposition supprimés. La correction OBS déjà appliquée est commune avec Couleurs.",native:"Exposition automatique, EV 0 et verrouillages AE/AWB désactivés ; balance des blancs automatique si disponibles. Pas de remise à zéro usine.",color:"Filtre d’harmonisation SoundLive remis à neutre et désactivé (gris et mire multicouleur)."};
function clearResetMeasurement(kinds,names,eraseRegions){
 if(kinds.includes("timing")){
  state.timing=null;state.timingProgress=null;state.timingAutoResult=false;
  showInfo("timingInfo","Mesure et retards à recalculer. Renouvelle le buffer Replay si les retards ont changé.");
  if(eraseRegions)for(const n of names)if(state.regions[n])delete state.regions[n].time;
 }
 if(kinds.includes("gray")||kinds.includes("native")||kinds.includes("color")){
  state.colors=null;q("applyColor").disabled=true;q("simulation").hidden=true;
  q("grayRows").replaceChildren();q("grayDiagnostics").hidden=true;
  showInfo("matchInfo","");showInfo("autoColorInfo","");showInfo("chartInfo","");
 }
 if(kinds.includes("gray")){
  for(const n of names)if(state.regions[n])delete state.regions[n].gray;
 }
 if(kinds.includes("color")&&eraseRegions){
  for(const n of names)if(state.regions[n])delete state.regions[n].chart;
 }
 state.mark=null;saveRegions();showInfo("markHint","Délimite de nouveau les zones effacées avant la prochaine mesure.");
 renderTiming();renderSelected();
}
function resetCalibration(kinds,names=checked()){
 return task(async()=>{
  if(!names.length)throw Error("Coche au moins une caméra.");
  if(state.liveQueue.size)throw Error("Attends la fin des réglages manuels en cours.");
  const eraseRegions=q("resetRegions").checked;
  const title=kinds.length===4?"Tout réinitialiser":"Réinitialiser "+RESET_LABEL[kinds[0]];
  if(!await confirmAction(title,names.join(" · ")+"\n\n"+kinds.map(k=>RESET_DETAILS[k]).join("\n")+
   (eraseRegions?"\nLes zones temporelles et couleurs concernées seront également effacées.":"")+
   "\nLes associations, autres filtres et profils restent inchangés.","RÉINITIALISER",true))return;
  state.measuring=true;state.mark=null;renderCams();
  const notes=[],errors=[],report=()=>showInfo("resetInfo",[...notes,...errors].join("\n"),!!errors.length);
  try{
   const obsKinds=kinds.filter(k=>k==="timing"||k==="color");
   if(obsKinds.length){
    status("Réinitialisation des filtres OBS…");
    const r=await request("reset_obs_calibration",{names,kinds:obsKinds});
    if(!Array.isArray(r.results))throw Error("Aucun résultat OBS confirmé.");
    mergeRows(r.results.filter(x=>x.camera).map(x=>x.camera));
    for(const n of names)for(const k of obsKinds){
     const result=r.results.find(x=>x.name===n&&x.kind===k);
     if(result?.ok)notes.push(n+" · "+RESET_LABEL[k]+" : réinitialisé");
     else errors.push(n+" · "+RESET_LABEL[k]+" : "+(result?.error||"confirmation absente"));
    }
    // Clear stale proposals even after a partial reset: never reapply
    // values measured before a possible change in the current filters.
    clearResetMeasurement(obsKinds,names,eraseRegions);
    report();
   }
   if(kinds.includes("native")){
    for(const n of names){
     const ip=state.bindings[state.collection]?.[n];
     if(!ip){errors.push(n+" · VISCA : adresse non associée");report();continue}
     try{
      status("Réinitialisation VISCA · "+n+"…");
      const r=await request("reset_visca",{name:n,ip});
      const groups=r.groups||{},cache=state.native[n]??={};
      const problems=[];
      for(const g of [1,2]){
       const v=groups[g];
       if(Array.isArray(v?.rows))cache[g]=v.rows;
       else cache[g]={error:v?.error||"Réponse absente"};
       if(!v?.ok)problems.push((g===1?"Exposition":"Balance des blancs")+" : "+(v?.error||"non confirmée"));
      }
      if(problems.length)errors.push(n+" · VISCA : "+problems.join(" · "));
      else notes.push(n+" · VISCA : exposition et balance automatiques vérifiées");
     }catch(e){errors.push(n+" · VISCA : "+e.message);delete state.native[n]}
     report();
    }
    clearResetMeasurement(["native"],names,false);
   }
   if(kinds.includes("gray")){
    clearResetMeasurement(["gray"],names,false);
    notes.push("Gris : zones et diagnostics des caméras sélectionnées réinitialisés.");
   }
   report();
   status(errors.length?"Réinitialisation partielle · consulte le détail ci-dessus.":"Réinitialisation terminée.",!!errors.length);
  }finally{state.measuring=false;renderCams();renderSelected();renderTiming()}
 },message=>showInfo("resetInfo",message,true));
}
q("resetSync").onclick=()=>resetCalibration(["timing"]);
q("resetGray").onclick=()=>resetCalibration(["gray"]);
q("resetVisca").onclick=()=>resetCalibration(["native"]);
q("resetColors").onclick=()=>resetCalibration(["color"]);
q("resetAll").onclick=()=>resetCalibration(["timing","gray","native","color"]);

q("resetTiming").onclick=()=>resetCalibration(["timing"]);
q("setDelay").onclick=()=>task(async()=>{if(!state.selected)return;const delay=Number(q("manualDelay").value);if(!Number.isInteger(delay)||delay<0||delay>20000)throw Error("Retard entre 0 et 20000 ms.");await apply([{name:state.selected,delay}]);invalidate();renderSelected()});
const colorParams=[["brightness","Luminosité",-1,1,.01],["contrast","Contraste",-2,2,.01],["gamma","Gamma",-3,3,.01],["saturation","Saturation",-1,5,.01],["hue_shift","Teinte",-180,180,1]];
const toHex=v=>"#"+rgb(v).map(n=>n.toString(16).padStart(2,"0")).join(""),fromHex=v=>pack([1,3,5].map(i=>parseInt(v.slice(i,i+2),16)));
function range(label,value,min,max,step,onChange,format=v=>String(v)){const box=el("div",undefined,"control"),l=el("label",label),out=el("output",format(value));l.append(out);box.append(l);const input=el("input");input.type="range";input.min=min;input.max=max;input.step=step;input.value=value;input.oninput=()=>{out.textContent=format(Number(input.value));onChange(Number(input.value),false)};input.onchange=()=>onChange(Number(input.value),true);box.append(input);return box}
function renderColor(){const c=cam(state.selected),wrap=q("colorControls");wrap.replaceChildren();if(!c||c.error)return;const current=c.color_enabled?c.color:COLOR_DEFAULTS;for(const [key,name,a,b,step] of colorParams)wrap.append(range(name,current[key],a,b,step,(v,now)=>queueLive({type:"obs",name:c.name,key,value:v},now),v=>String(Math.round(v*100)/100)));for(const [key,label] of [["color_multiply","Teinte RVB · multiplication"],["color_add","Teinte RVB · addition"]]){const box=el("div",undefined,"control");box.append(el("label",label));const input=el("input");input.type="color";input.value=toHex(current[key]);input.oninput=()=>queueLive({type:"obs",name:c.name,key,value:fromHex(input.value)},false);input.onchange=()=>queueLive({type:"obs",name:c.name,key,value:fromHex(input.value)},true);box.append(input);wrap.append(box)}}
function grayDiagnosticRow(name,stats,problem=null){
 const row=el("tr"),diagnosis=problem||diagnoseGray(stats),percent=v=>Number.isFinite(v)?(Math.round(v*1000)/10).toFixed(1).replace(".",",")+" %":"—";
 row.append(el("td",(name===state.reference?"★ ":"")+name),el("td",stats?stats.mean.map(v=>Math.round(v)).join(" / "):"—"),
  el("td",stats?percent(stats.dark):"—"),el("td",stats?percent(stats.bright):"—"),
  el("td",stats?percent(stats.clipped):"—"),el("td",stats?String(stats.n):"—"));
 const cell=el("td");cell.append(el("strong",diagnosis.reason,diagnosis.ok?"gray-valid":"gray-invalid"));
 if(diagnosis.hint)cell.append(el("div",diagnosis.hint,"muted small"));
 row.append(cell);q("grayRows").append(row);return diagnosis;
}
async function calculateHarmonization(names=checked(),propose=true){
 state.colors=null;q("applyColor").disabled=true;q("simulation").hidden=true;
 q("grayRows").replaceChildren();q("grayDiagnostics").hidden=true;
 if(names.length<2||!names.includes(state.reference))throw Error("Coche la référence et au moins une autre caméra.");
 const marked=names.filter(n=>state.regions[n]?.gray?.length===2);
 status("Analyse des zones grises…");showInfo("matchInfo","Analyse des zones grises…");
 const fresh=marked.length?new Set((await getFrames(marked)).map(f=>f.name)):new Set();
 const samples=Object.create(null),failed=[];
 for(const n of names){
  let stats=null,problem=null;
  if(!marked.includes(n))problem={ok:false,reason:"Zone grise non délimitée",hint:"Sélectionne la caméra et clique sur « Délimiter le gris »."};
  else{const f=state.frames.get(n);
   if(!fresh.has(n)||!f?.data)problem={ok:false,reason:"Image indisponible",hint:fresh.has(n)&&f?.error?f.error:"Vérifie le signal OBS puis relance le calcul."};
   else stats=pixelStats(f.data,state.regions[n].gray);
  }
  samples[n]=stats;if(!grayDiagnosticRow(n,stats,problem).ok)failed.push(n);
 }
 q("grayDiagnostics").hidden=false;
 if(failed.length){const message="Calibration impossible : "+failed.join(" · ")+". Vérifie le diagnostic ci-dessous.";status(message,true);showInfo("matchInfo",message,true);return}
 if(!propose){showInfo("matchInfo","Mesures affichées. Relance le calcul pour obtenir une proposition OBS.");return}
 const proposals=Object.create(null);
 for(const n of names){if(n===state.reference)continue;const c=cam(n);proposals[n]=matchGray(samples[state.reference],samples[n],c.color_enabled?c.color:COLOR_DEFAULTS)}
 state.colors=proposals;q("applyColor").disabled=false;
 showInfo("matchInfo",Object.entries(proposals).map(([n,p])=>n+" : luminosité "+p.settings.brightness.toFixed(3)+" / teinte "+toHex(p.settings.color_multiply)).join(" · "));
 paintSimulation();status("Proposition calculée. Aucun filtre modifié.");
}
q("matchColor").onclick=()=>task(()=>calculateHarmonization(),message=>showInfo("matchInfo",message,true));
let autoColorRunning=false,autoColorAbort=false;
q("stopAutoColor").onclick=()=>{autoColorAbort=true;q("stopAutoColor").disabled=true;showInfo("autoColorInfo","Arrêt demandé · retour aux réglages précédents pour la caméra en cours…")};
if(typeof window!=="undefined")window.addEventListener("beforeunload",e=>{if(autoColorRunning){e.preventDefault();e.returnValue=""}});
q("autoColor").onclick=()=>task(async()=>{
 const names=checked(),exposureRequested=q("autoExposureVISCA").checked;
 if(names.length<2||!names.includes(state.reference))throw Error("Coche la référence et au moins une autre caméra.");
 if(names.some(n=>state.regions[n]?.gray?.length!==2))throw Error("Délimite le gris sur chaque caméra cochée, y compris la référence.");
 if(state.liveQueue.size)throw Error("Attends la fin des réglages manuels en cours.");
 if(!await confirmAction("Calibration automatique VISCA","Les caméras dont le gris est écrêté ou présente une dominante seront mesurées, référence comprise. "+(exposureRequested?"La correction d’exposition est autorisée par petits pas, uniquement si le reste de la scène est préservé.":"La balance des blancs est corrigée si nécessaire ; l’automatisme ne commande aucun changement d’exposition.")+" Les essais dégradant l’image sont restaurés si la caméra reste joignable. Ne lance ni direct ni enregistrement, ne déplace ni la mire ni les caméras. Les filtres OBS restent inchangés.","LANCER LA CALIBRATION"))return;
 autoColorRunning=true;autoColorAbort=false;state.measuring=true;state.mark=null;mireLocked=true;mireControls();
 state.colors=null;q("applyColor").disabled=true;q("simulation").hidden=true;
 q("autoColor").disabled=true;q("stopAutoColor").disabled=false;renderCams();
 let incompleteRestore=false,partialNative=false;
 const notes=[],samples=Object.create(null),problems=Object.create(null),bindings=state.bindings[state.collection]||{};
 const ordered=[state.reference,...names.filter(n=>n!==state.reference)];
 const redraw=()=>{q("grayRows").replaceChildren();for(const n of names)grayDiagnosticRow(n,samples[n]||null,problems[n]);q("grayDiagnostics").hidden=false};
 const report=(message="",error=false)=>showInfo("autoColorInfo",[...notes,message].filter(Boolean).join("\n"),error);
 const wait=ms=>new Promise(r=>setTimeout(r,ms));
 const measure=async n=>{
  const fresh=await getFrames([n]),frame=state.frames.get(n);
  if(!fresh.some(f=>f.name===n&&!f.error)||!frame?.data)return null;
  return graySceneStats(frame.data,state.regions[n].gray);
 };
 try{
  showInfo("matchInfo","Calibration native en cours…");report("Lecture initiale des zones grises…");
  const fresh=new Set((await getFrames(names)).filter(f=>!f.error).map(f=>f.name));
  for(const n of names){
   const f=state.frames.get(n);samples[n]=fresh.has(n)&&f?.data?graySceneStats(f.data,state.regions[n].gray):null;
   if(!samples[n])problems[n]={ok:false,reason:"Image indisponible",hint:"Vérifie le signal OBS."};
  }
  redraw();
  for(let i=0;i<ordered.length&&!autoColorAbort;i++){
   const name=ordered[i],stats=samples[name],ip=bindings[name];
   if(!stats){notes.push(name+" : image indisponible, aucun réglage.");continue}
   if(!autoGrayUniform(stats)){notes.push(name+" : zone grise non uniforme, redélimite le gris.");continue}
   if(diagnoseGray(stats).ok&&!grayHasCast(stats)){notes.push(name+" : diagnostic déjà valide, non modifiée.");continue}
   if(!ip){notes.push(name+" : associe une IP dans Caméra VISCA.");continue}
   if(names.filter(n=>bindings[n]===ip).length!==1){notes.push(name+" : IP VISCA attribuée à plusieurs sources, correction ignorée.");continue}
   report("Caméra "+(i+1)+"/"+ordered.length+" · "+name+" · lecture VISCA");
   try{
    const allowExposure=exposureRequested&&!!stats.scene;
    if(exposureRequested&&!allowExposure)notes.push(name+" : exposition protégée · dézoome afin que le reste de la scène soit visible.");
    const initial=await request("camera_auto_read",{name,ip});
    if(autoColorAbort)break;
    const set=async(group,pairs)=>{
     await request("camera_auto_set",{name,ip,group,pairs});
     const c=cam(name);
     // Camera AE/AWB and the existing asynchronous video-delay filter must
     // settle before the new screenshot can be used as evidence.
     await wait(1200+(c?.delay_enabled?Math.max(0,c.delay||0):0));
     const r=await request("camera_auto_read",{name,ip,group});
     if(!Array.isArray(r.rows))throw Error("Réglages VISCA non relus.");
     return r.rows;
    };
    const result=await adjustNativeGray({initial:stats,groups:initial.groups||{},set,measure:async()=>{
     const s=await measure(name);samples[name]=s;delete problems[name];redraw();return s;
    },allowExposure,neutralize:true,validate:s=>graySceneGuard(stats,s),
     aborted:()=>autoColorAbort,progress:message=>report("Caméra "+(i+1)+"/"+ordered.length+" · "+name+" · "+message)});
    samples[name]=result.stats;
    state.native[name]={...(state.native[name]||{}),...result.groups};
    if(result.partial||!result.ok)partialNative=true;
    if(!result.ok&&result.reason.includes("RESTAURATION INCOMPLÈTE"))incompleteRestore=true;
    const rgbLabel=s=>s?.mean?.map(Math.round).join("/")||"—";
    const tone=stats.scene&&result.stats?.scene?" · hautes lumières scène "+stats.scene.high+" → "+result.stats.scene.high+"/255":"";
    notes.push(name+" : "+(result.ok?(result.partial?"PARTIELLE":"VALIDÉE")+" · RVB "+rgbLabel(stats)+" → "+rgbLabel(result.stats)+" · "+result.attempts+" essai(s)"+(result.reason?" · "+result.reason:""):result.reason)+tone+(result.guardRejections?" · "+result.guardRejections+" essai(s) rejeté(s) pour préserver l’image":""));
    redraw();report("",!result.ok||result.partial);
    if(incompleteRestore)break;
   }catch(e){partialNative=true;notes.push(name+" : "+e.message);report("",true)}
  }
  // Re-read every camera (including those unchanged) and only unlock the
  // separate OBS proposal if all diagnoses actually pass on fresh samples.
  await calculateHarmonization(names,!autoColorAbort&&!incompleteRestore);
  const proposed=!!state.colors;
  report(autoColorAbort?"Calibration arrêtée. Les caméras déjà validées sont conservées.":proposed?(partialNative?"Diagnostic exploitable · balance des blancs partielle. Proposition OBS prête à vérifier.":"Diagnostic global valide · proposition OBS prête à vérifier."):"Diagnostic incomplet · aucune correction OBS proposée.",autoColorAbort||!proposed||partialNative);
 }finally{
  autoColorRunning=false;state.measuring=false;mireLocked=false;mireControls();q("autoColor").disabled=false;q("stopAutoColor").disabled=true;renderCams();renderSelected();
 }
},message=>showInfo("autoColorInfo",message,true));
let chartRunning=false,chartAbort=false;
q("stopAutoChart").onclick=()=>{chartAbort=true;q("stopAutoChart").disabled=true;showInfo("chartInfo","Arrêt demandé · retour au dernier réglage mesuré…")};
if(typeof window!=="undefined")window.addEventListener("beforeunload",e=>{if(chartRunning){e.preventDefault();e.returnValue=""}});
q("autoChart").onclick=()=>task(async()=>{
 const names=checked(),nativeRequested=q("chartNativeVISCA").checked,exposureRequested=q("autoExposureVISCA").checked;let reference=state.reference;
 if(names.length<2||!names.includes(reference))throw Error("Coche la référence et au moins une autre caméra.");
 if(names.some(n=>state.regions[n]?.chart?.length!==4))throw Error("Délimite les quatre coins de la mire couleurs sur toutes les caméras cochées.");
 if(state.liveQueue.size)throw Error("Attends la fin des réglages manuels.");
 if(!await confirmAction("Harmonisation automatique des couleurs","Garde la mire couleurs et les caméras immobiles. "+(nativeRequested?"Les réglages VISCA sont autorisés avant les essais OBS, "+(exposureRequested?"avec exposition protégée.":"balance des blancs uniquement."):"Seuls les filtres OBS sont testés ; les réglages physiques VISCA restent inchangés.")+" Les noirs, les tons moyens et le contraste de la scène sont protégés. Si la référence est inexploitable, une autre caméra sera proposée avec confirmation. La correction OBS de la référence retenue reste inchangée. Ne lance ni direct ni enregistrement. L’opération peut prendre quelques minutes.","HARMONISER"))return;
 chartRunning=true;chartAbort=false;state.measuring=true;state.mark=null;mireLocked=true;mireControls();invalidate();
 q("autoChart").disabled=true;q("stopAutoChart").disabled=false;renderCams();
 const notes=[],samples=Object.create(null),wait=ms=>new Promise(r=>setTimeout(r,ms));
 const report=(message="",error=false)=>showInfo("chartInfo",[...notes,message].filter(Boolean).join("\n"),error);
 const measure=async n=>{const f=await getFrames([n]);const frame=state.frames.get(n);return f.some(v=>v.name===n&&!v.error)&&frame?.data?readColorChart(frame.data,state.regions[n].chart):{error:"Image OBS indisponible."}};
 const bindings=state.bindings[state.collection]||{};
 try{
  // Also checks that OBS is off-air, before touching the physical cameras.
  await request("chart_snapshot",{names});report("Mesure initiale de la mire…");
  for(const name of [reference,...names.filter(n=>n!==reference)]){
   if(chartAbort)break;
   let chart=await measure(name);
   const patch=chartNativePatch(chart);
   if(patch>=0&&nativeRequested){
    const ip=bindings[name];
    if(ip&&names.filter(n=>bindings[n]===ip).length===1){
     try{
      const initial=await request("camera_auto_read",{name,ip});
      const baseline=chart,allowExposure=exposureRequested&&!!chart.scene;
      if(exposureRequested&&!allowExposure)notes.push(name+" : exposition protégée · reste de la scène non visible.");
      const result=await adjustNativeGray({initial:chart.patches[patch],groups:initial.groups||{},set:async(group,pairs)=>{
       await request("camera_auto_set",{name,ip,group,pairs});await wait(1200+(cam(name)?.delay_enabled?cam(name).delay:0));
       const r=await request("camera_auto_read",{name,ip,group});
       if(!Array.isArray(r.rows))throw Error("Réglages VISCA non relus.");
       return r.rows;
      },measure:async()=>{const c=await measure(name);return !c.error&&c.patches?.[patch]?{...c.patches[patch],chartToneSample:c}:null},
       allowExposure,neutralize:true,validate:stats=>chartToneGuard(baseline,stats.chartToneSample,true),aborted:()=>chartAbort,progress:m=>report(name+" · VISCA · "+m)});
      state.native[name]={...(state.native[name]||{}),...result.groups};
      notes.push(name+" : VISCA · "+(result.ok?(result.reason||"gris validé"):result.reason));
      if(!result.ok&&result.reason.includes("RESTAURATION INCOMPLÈTE")){
       report("Calibration arrêtée : vérifie les réglages VISCA restaurés.",true);return;
      }
     }catch(e){notes.push(name+" : VISCA · "+e.message);}
     chart=await measure(name);
    }else notes.push(name+" : correction VISCA indisponible (IP absente ou partagée) ; les cases lisibles restent mesurées.");
   }
   samples[name]=chart;
   const quality=chartQuality(chart);
   notes.push(name+" : "+quality.reason);
   report("");
  }
  if(chartAbort)return report("Arrêt demandé.",true);
  const proposed=chooseChartReference(samples,reference);
  if(!proposed)return report("Aucune référence exploitable. Diminue la luminosité de l’écran, vérifie les quatre coins des cases et ajuste l’exposition / la balance des blancs. Aucune correction OBS appliquée.",true);
  if(proposed!==reference){
   report("Référence "+reference+" insuffisante · proposition : "+proposed+".");
   const accepted=await confirmAction("Choisir une référence exploitable",reference+" : "+chartQuality(samples[reference]).reason+".\n\n"+proposed+" : "+chartQuality(samples[proposed]).reason+". Utiliser cette caméra comme référence pour la calibration ?","UTILISER CETTE RÉFÉRENCE");
   if(!accepted||chartAbort)return report("Calibration arrêtée : référence non modifiée. Aucune correction OBS appliquée.",true);
   reference=proposed;state.reference=reference;renderCams();renderSelected();
  }
  notes.push("★ Référence retenue : "+reference);
  report("");
  // Fresh filter state after native exposure/white-balance adjustments.
  const snapshot=(await request("chart_snapshot",{names})).snapshots;
  const ref=samples[reference];let partial=false;
  if(snapshot.some(s=>s.enabled&&(Math.abs(s.settings?.brightness||0)>.035||(s.settings?.color_add||0)!==0)))
   notes.push("Un filtre antérieur comporte un décalage de luminosité / une couleur additive. Ces réglages sont conservés ; utilise COULEURS dans Réinitialisation si le voile était déjà présent avant cette mesure.");
  for(const name of names.filter(n=>n!==reference)){
   if(chartAbort)break;
   if(samples[name]?.error||!samples[name]){partial=true;notes.push(name+" : correction OBS ignorée, mire illisible.");continue;}
   const original=snapshot.find(s=>s.name===name);
   if(!original||original.kind&&original.kind!=="color_filter_v2"){notes.push(name+" : filtre OBS ancien ou absent de l’inventaire, ignoré.");partial=true;continue}
   const change=async(action,data)=>{
    const r=await request(action,data);
    if(r.errors?.length){const e=Error(r.errors.join(" · "));if(r.modified===false)e.noMutation=true;throw e}
    if(!r.snapshot)throw Error("Réglage non confirmé par OBS.");
    mergeRows(r.cameras);return r.snapshot;
   };
   const result=await optimizeChart({ref,initial:samples[name],snapshot:original,
    apply:(settings,previous)=>change("chart_apply",{settings,previous}),
    restore:(snapshot,previous)=>change("chart_restore",{snapshot,previous}),
    measure:async()=>{await wait(650+(cam(name)?.delay_enabled?Math.max(0,cam(name).delay||0):0));return measure(name)},aborted:()=>chartAbort,progress:m=>report(name+" · "+m)});
   const initialClipped=samples[name].clipped;
   if(result.rollbackError||result.reason!=="Harmonisation vérifiée"||!chartQuality(samples[name]).ok)partial=true;
   const tone=result.toneBefore&&result.toneAfter?" · contraste des gris "+Math.round(result.toneBefore.span)+" → "+Math.round(result.toneAfter.span)+"/255"+(result.toneBefore.scene&&result.toneAfter.scene?" · niveau des noirs "+result.toneBefore.scene.black+" → "+result.toneAfter.scene.black+"/255":""):"";
   notes.push(name+" : écart RVB "+result.before.toFixed(1)+" → "+result.after.toFixed(1)+" / 255 · cases écrêtées "+initialClipped+" → "+result.clipped+" / 24 · "+result.reason+tone+(result.protectedTrials?" · "+result.protectedTrials+" essai(s) rejeté(s) pour préserver l’image":"")+(initialClipped>0?" · des détails écrêtés à la capture ne peuvent pas être récupérés par OBS.":"")+(result.rollbackError?" · RESTAURATION À VÉRIFIER : "+result.rollbackError:""));
   report("",!!result.rollbackError);
   if(result.rollbackError)break;
  }
  report(chartAbort?"Calibration arrêtée. Derniers réglages mesurés conservés.":partial?"Calibration partielle · derniers réglages vérifiés conservés. Consulte les caméras encore à corriger.":"Calibration terminée. Vérifie les écarts résiduels et le multiview.",chartAbort||partial);
 }catch(e){report("Calibration interrompue : "+e.message,true);}finally{chartRunning=false;state.measuring=false;mireLocked=false;mireControls();q("autoChart").disabled=false;q("stopAutoChart").disabled=true;renderCams();renderSelected();flushLive()}
},message=>showInfo("chartInfo",message,true));

function paintSimulation(){const p=state.colors?.[state.selected],f=state.frames.get(state.selected);q("simulation").hidden=!(p&&f?.data);if(!p||!f?.data)return;const canvas=q("simView");canvas.width=f.data.width;canvas.height=f.data.height;const d=new ImageData(new Uint8ClampedArray(f.data.data),f.data.width,f.data.height);for(let i=0;i<d.data.length;i+=4)for(let k=0;k<3;k++)d.data[i+k]=clamp(d.data[i+k]*p.gain[k]+255*p.delta,0,255);canvas.getContext("2d").putImageData(d,0,0)}
q("applyColor").onclick=()=>task(async()=>{if(!state.colors||!await confirmAction("Appliquer les corrections","Appliquer les corrections colorimétriques proposées dans OBS ?","APPLIQUER"))return;await apply(Object.entries(state.colors).map(([name,p])=>({name,color:p.settings})));invalidate();renderColor();showInfo("matchInfo","Corrections envoyées. Compare les nouvelles images.")});
q("resetColor").onclick=()=>state.selected&&resetCalibration(["color"],[state.selected]);
const nativeNames={1:"Mode exposition",2:"ISO",3:"Obturation",4:"Verrouillage AE",5:"Compensation EV",6:"Balance des blancs",7:"Verrouillage AWB",8:"Anti-scintillement",9:"Réduction du bruit",10:"Netteté",11:"Stabilisation vidéo"};
const choiceName=(id,v)=>({1:["Automatique","Manuelle"],6:["Off","Auto","Incandescent","Fluorescent","Fluorescent chaud","Soleil","Nuageux","Crépuscule","Ombre"],8:["Off","50 Hz","60 Hz","Auto"],9:["Auto","Off","Rapide","Haute qualité"],10:["Auto","Off","Rapide","Haute qualité"]}[id]||["Off","On"])[v]||String(v);
function renderNative(){const wrap=q("nativeControls"),groups=state.native[state.selected];wrap.replaceChildren();if(!groups){wrap.append(el("p","Lis les réglages de la caméra associée.","muted"));return}for(let g=1;g<=3;g++){const section=el("div",undefined,"native-group");section.append(el("h3",["","Exposition","Balance des blancs","Image"][g]));const rows=groups[g];if(!Array.isArray(rows)){section.append(el("p",rows?.error||"Non disponible","error"));wrap.append(section);continue}const controls=el("div",undefined,"controls"),values=Object.fromEntries(rows.map(r=>[r[0],r[3]]));for(const [id,lo,hi,value,mask] of rows){if(!nativeNames[id])continue;const disabled=(id===2||id===3)&&values[1]!==1||(id===4||id===5)&&values[1]===1||id===7&&values[6]!==1;const name=state.selected;if(mask!==-1){const box=el("div",undefined,"control"),lab=el("label",nativeNames[id]);box.append(lab);const choices=el("div",undefined,"choices");for(let v=0;v<=Math.min(hi,30);v++)if(v>=lo&&(mask&(1<<v))){const b=el("button",choiceName(id,v),v===value?"on":"");b.disabled=disabled;b.onclick=()=>queueLive({type:"native",name,group:g,key:id,value:v},true);choices.append(b)}box.append(choices);controls.append(box)}else{const format=id===3?v=>"1/"+Math.round(1e9/Math.max(1,v))+" s":id===5?v=>((values[12]||0)?(v*values[12]/1000).toFixed(2)+" EV":v+" crans"):v=>String(v);let box;if(id===3&&lo>0&&hi>lo){const pos=v=>Math.round(1000*Math.log(v/lo)/Math.log(hi/lo)),val=p=>Math.round(lo*Math.pow(hi/lo,p/1000));box=range(nativeNames[id],pos(value),0,1000,1,(v,now)=>queueLive({type:"native",name,group:g,key:id,value:val(v)},now),v=>format(val(v)))}else box=range(nativeNames[id],value,lo,hi,1,(v,now)=>queueLive({type:"native",name,group:g,key:id,value:v},now),format);box.querySelector("input").disabled=disabled;controls.append(box)}}section.append(controls);wrap.append(section)}}
q("bindCamera").onclick=()=>task(async()=>{if(!state.selected)return;updatePublic(await request("bind",{name:state.selected,ip:q("cameraIP").value.trim()}));delete state.native[state.selected];renderNative();status("Adresse VISCA enregistrée.")});
q("readNative").onclick=()=>task(async()=>{if(!state.selected)return;status("Lecture des réglages VISCA…");const n=state.selected,r=await request("camera_read",{name:n});state.native[n]=r.groups;renderNative();const failed=Object.values(r.groups).some(g=>!Array.isArray(g));status(failed?"Lecture VISCA partielle ou indisponible : consulte les groupes.":"Réglages caméra lus.",failed)});
function queueLive(job,now){if(!job.name||state.measuring)return;const key=[job.type,job.name,job.group||0,job.key].join("|");state.liveQueue.set(key,{...job,collection:state.collection,final:now});if(now){clearTimeout(state.liveTimer);flushLive()}else if(!state.liveTimer)state.liveTimer=setTimeout(()=>{state.liveTimer=null;flushLive()},170)}
async function flushLive(){if(state.busy||state.polling||state.measuring||!state.liveQueue.size){if(state.liveQueue.size){clearTimeout(state.liveTimer);state.liveTimer=setTimeout(()=>{state.liveTimer=null;flushLive()},180)}return}clearTimeout(state.liveTimer);state.liveTimer=null;const [k,job]=state.liveQueue.entries().next().value;state.liveQueue.delete(k);if(job.collection!==state.collection){status("Collection changée : réglage ignoré.",true);flushLive();return}state.busy=true;try{if(job.type==="obs"){const r=await apply([{name:job.name,color:{[job.key]:job.value}}]);if(r.cameras[0]?.error)throw Error(r.cameras[0].error);state.colors=null;q("applyColor").disabled=true;q("simulation").hidden=true}else{const r=await request("camera_set",{name:job.name,group:job.group,pairs:[[job.key,job.value]]});(state.native[job.name]??={})[job.group]=r.rows;if(job.name===state.selected&&(![2,3,5].includes(job.key)||job.final&&!state.liveQueue.has(k)))renderNative();status("Réglage caméra confirmé par VISCA.")}}catch(e){status(e.message,true)}finally{state.busy=false;if(state.liveQueue.size)flushLive()}}
let clapSnapshot=null,clapClip=null,clapImage=null,clapCorners=[],clapProposal=null;
function clapInfo(message,error=false){showInfo("clapInfo",message,error)}
function clearClapResult(){clapProposal=null;q("clapResult").hidden=true;q("clapApply").disabled=true}
function resetClap(resetSnapshot=true){if(resetSnapshot)clapSnapshot=null;clapClip=null;clapImage=null;clapCorners=[];q("clapPreview").hidden=true;q("clapMeasure").disabled=true;clearClapResult()}
function currentClapSnapshot(){return clapSnapshot&&clapSnapshot.name===q("audioInput").value&&clapSnapshot.collection===state.collection&&clapSnapshot.reference===state.reference}
function renderAudio(){
 const s=q("audioInput"),old=s.value;s.replaceChildren(new Option("Entrée audio OBS",""));
 for(const r of state.audio)s.add(new Option(r.name,r.name));
 s.value=old||state.audio.find(r=>/ui.?24|soundcraft/i.test(r.name))?.name||"";
 if(!currentClapSnapshot()&&clapSnapshot)resetClap();
 q("clapReference").textContent="Caméra de référence : "+(state.reference||"—");
}
q("audioInput").onchange=()=>{resetClap();clapInfo("Lis le retard de cette entrée avant de réaliser le test.")};
q("readAudio").onclick=()=>task(async()=>{
 const name=q("audioInput").value;if(!name||!state.reference)throw Error("Sélectionne l’entrée audio et la caméra de référence.");
 const offset=(await request("audio_read",{name})).offset;
 resetClap();q("audioOffset").value=offset;
 clapSnapshot={name,collection:state.collection,reference:state.reference,offset};
 q("clapReference").textContent="Caméra de référence : "+state.reference;
 clapInfo("Retard initial : "+offset+" ms. Tu peux enregistrer le test OBS sans changer les réglages.");
 status("Décalage audio lu.");
},e=>clapInfo(e,true));
q("setAudio").onclick=()=>task(async()=>{
 if(!q("audioInput").value)throw Error("Sélectionne l’entrée audio.");
 const r=await request("audio_set",{name:q("audioInput").value,offset:Number(q("audioOffset").value)});
 q("audioOffset").value=r.offset;resetClap();status("Décalage audio confirmé.");clapInfo("Relis le retard avant un nouveau test.");
});
q("clapFile").onchange=()=>{resetClap(false);clapInfo("Fichier sélectionné. Charge le test.")};
q("clapTrack").onchange=()=>{resetClap(false);clapInfo("Piste sélectionnée. Charge à nouveau le test.")};
q("clapImport").onclick=()=>task(async()=>{
 if(!currentClapSnapshot())throw Error("Lis le retard audio avant l’enregistrement, sans changer l’entrée ni la référence.");
 const file=q("clapFile").files[0];if(!file)throw Error("Sélectionne le fichier OBS.");
 if(file.size>128*1024*1024)throw Error("Fichier trop volumineux (128 Mio maximum).");
 resetClap(false);clapInfo("Import et décodage du test OBS…");
 const track=Number(q("clapTrack").value);
 const response=await fetch("/api/production-obs/calibration/clap-upload?track="+track,{method:"POST",headers:{"Content-Type":"application/octet-stream"},body:file,cache:"no-store"});
 const r=await response.json();if(!response.ok)throw Error(r.error||"Import impossible.");
 if(!currentClapSnapshot()||q("clapFile").files[0]!==file||Number(q("clapTrack").value)!==track)throw Error("Sélection modifiée. Recharge le test.");
 const image=new Image();image.src=r.image;await image.decode();
 clapClip=r;clapImage=image;clapCorners=[];q("clapCanvas").width=r.width;q("clapCanvas").height=r.height;
 q("clapPreview").hidden=false;drawClap();clapInfo(r.duration+" s · "+r.fps+" FPS · piste "+r.track+" · Délimite le clap.");
},e=>clapInfo(e,true));
function drawClap(){
 if(!clapImage)return;
 const c=q("clapCanvas"),ctx=c.getContext("2d");ctx.drawImage(clapImage,0,0,c.width,c.height);
 ctx.strokeStyle="#39dfaa";ctx.lineWidth=2;
 if(clapCorners.length===1){const p=clapCorners[0];ctx.strokeRect(p.x*c.width-2,p.y*c.height-2,4,4)}
 if(clapCorners.length===2){const [a,b]=clapCorners;ctx.strokeRect(a.x*c.width,a.y*c.height,(b.x-a.x)*c.width,(b.y-a.y)*c.height)}
 q("clapMeasure").disabled=clapCorners.length!==2;
}
q("clapCanvas").onclick=e=>{
 if(!clapImage||state.busy)return;const rect=e.currentTarget.getBoundingClientRect();
 if(clapCorners.length===2)clapCorners=[];
 clapCorners.push({x:Math.min(1,Math.max(0,(e.clientX-rect.left)/rect.width)),y:Math.min(1,Math.max(0,(e.clientY-rect.top)/rect.height))});
 clearClapResult();drawClap();
};
q("clapClear").onclick=()=>{clapCorners=[];clearClapResult();drawClap()};
q("clapMeasure").onclick=()=>task(async()=>{
 if(!currentClapSnapshot()||!clapClip||clapCorners.length!==2)throw Error("Charge et délimite le test.");
 clearClapResult();const [a,b]=clapCorners;clapInfo("Recherche des claps dans les deux pistes…");
 const r=await request("clap_analyze",{token:clapClip.token,rect:[a.x,a.y,b.x,b.y]});
 if(!currentClapSnapshot())throw Error("Réglages modifiés. Recommence le test.");
 const target=clapSnapshot.offset+r.delta;
 q("clapDelta").textContent=(r.delta>0?"+":"")+r.delta+" ms";
 q("clapProposed").textContent=target+" ms";
 q("clapUncertainty").textContent="±"+r.uncertainty+" ms";
 q("clapRows").replaceChildren(...r.pairs.map((v,i)=>{const tr=el("tr");for(const value of [i+1,v.audio,v.video,v.delta])tr.append(el("td",String(value)));return tr}));
 q("clapResult").hidden=false;
 const valid=target>=0&&target<=20000&&Math.abs(r.delta)>r.uncertainty;
 clapProposal=valid?{target,snapshot:{...clapSnapshot}}:null;q("clapApply").disabled=!valid;
 clapInfo(r.count+" claps concordants. "+(target<0?"Le son est déjà trop tardif : réduis le retard audio ou ajoute un retard commun aux caméras, puis mesure à nouveau.":target>20000?"Retard proposé hors limites.":!valid?"Écart dans la marge de mesure : garde le réglage actuel.":"Confirme la proposition puis réalise un nouvel enregistrement pour vérifier."));
},e=>clapInfo(e,true));
q("clapApply").onclick=()=>task(async()=>{
 const p=clapProposal;if(!p||!currentClapSnapshot()||p.snapshot.offset!==clapSnapshot.offset||p.snapshot.name!==clapSnapshot.name||p.snapshot.reference!==clapSnapshot.reference||p.snapshot.collection!==clapSnapshot.collection)throw Error("Proposition expirée.");
 if(!await confirmAction("Appliquer le retard audio",p.snapshot.name+" : "+p.snapshot.offset+" → "+p.target+" ms. Hors direct et enregistrement uniquement.","APPLIQUER"))return;
 if(!currentClapSnapshot()||clapProposal!==p)throw Error("Proposition modifiée. Recommence le test.");
 const r=await request("audio_set",{name:p.snapshot.name,offset:p.target,expected_offset:p.snapshot.offset,allow_live:false});
 q("audioOffset").value=r.offset;resetClap();clapInfo("Retard audio appliqué et relu : "+r.offset+" ms. Lis le retard et refais un court test pour vérifier.");status("Synchronisation audio appliquée.");
},e=>clapInfo(e,true));
function renderProfiles(){const s=q("profiles"),old=s.value;s.replaceChildren(new Option("Profil sauvegardé",""));for(const p of state.profiles){const o=new Option(p.name+" · "+p.collection+" ("+p.count+" cam.)",p.id);o.disabled=!!state.collection&&p.collection!==state.collection;s.add(o)}s.value=old}
q("saveProfile").onclick=()=>task(async()=>{const name=q("profileName").value.trim();if(!name||!checked().length)throw Error("Indique un nom et coche les caméras.");if(state.profiles.some(p=>p.name===name&&p.collection===state.collection)&&!await confirmAction("Remplacer le profil","Remplacer le profil « "+name+" » par les réglages actuels ?","REMPLACER",true))return;status("Enregistrement du profil et lecture VISCA…");const r=await request("save_profile",{name,names:checked()});updatePublic(r);status(r.warnings?.length?"Profil enregistré, valeurs VISCA indisponibles : "+r.warnings.join(" · "):"Profil enregistré.",!!r.warnings?.length)});
q("loadProfile").onclick=()=>task(async()=>{const id=q("profiles").value;if(!id||!await confirmAction("Restaurer le profil","Restaurer le profil sur la collection OBS actuelle ?","RESTAURER"))return;status("Restauration du profil…");const r=await request("load_profile",{id,native:q("restoreNative").checked});mergeRows(r.cameras);const errors=[...r.cameras.filter(c=>c.error).map(c=>c.name+" : "+c.error),...(r.warnings||[])];state.native=Object.create(null);invalidate();renderSelected();status(errors.length?"Restauration partielle : "+errors.join(" · "):"Profil restauré.",!!errors.length)});
q("deleteProfile").onclick=()=>task(async()=>{const id=q("profiles").value;if(id&&await confirmAction("Supprimer le profil","Supprimer définitivement ce profil de calibration ?","SUPPRIMER",true)){updatePublic(await request("delete_profile",{id}));status("Profil supprimé.")}});
for(const button of document.querySelectorAll("[data-tab]"))button.onclick=()=>{for(const t of document.querySelectorAll(".tab"))t.hidden=t.id!==button.dataset.tab;for(const b of document.querySelectorAll("[data-tab]"))b.classList.toggle("active",b===button);if(button.dataset.tab==="audioCal")renderAudio()};
(async()=>{try{const response=await fetch("/api/production-obs/calibration",{cache:"no-store"});const data=await response.json();if(!response.ok)throw Error(data.error||"Configuration indisponible");updatePublic(data);q("config").open=!data.configured;if(data.configured)await task(async()=>{loadInventory(await request("list"));status("OBS connecté.")});else status("Configure d’abord le serveur WebSocket OBS.")}catch(e){status(e.message,true);q("config").open=true}poll();setInterval(()=>{if(document.visibilityState==="visible"&&!state.busy&&!state.measuring)fetch("/api/production-obs/calibration",{cache:"no-store"}).catch(()=>{})},45000)})();
}
