package fr.soundlive.ptz;

/** Camera client accounting. OBS is a user-configured estimate, never a measured receiver identity. */
final class NdiConnectionBreakdown {
 final int hd,low,unclassified,assumedObsHd;
 private NdiConnectionBreakdown(int hd,int low,int unclassified,int assumedObsHd){
  this.hd=hd;this.low=low;this.unclassified=unclassified;this.assumedObsHd=assumedObsHd;
 }
 static NdiConnectionBreakdown of(int total,int localHd,int localLow,boolean direct,boolean expectObsHd){
  int hd=direct?Math.max(0,localHd):0,low=direct?Math.max(0,localLow):0;
  long known=(long)hd+low;
  if(total<0||total<known)return new NdiConnectionBreakdown(hd,low,-1,-1);
  int remaining=total-(int)known;
  int obs=expectObsHd&&remaining>0?1:0;
  return new NdiConnectionBreakdown(hd+obs,low,remaining-obs,obs);
 }
}
