package fr.soundlive.ptz;

/** Camera client accounting. OBS is a user-configured estimate, never a measured receiver identity. */
final class NdiConnectionBreakdown {
 static final int ESTIMATED_HD_MBPS=50,ESTIMATED_LOW_MBPS=5;
 final int hd,low,unclassified,assumedObsHd;
 private NdiConnectionBreakdown(int hd,int low,int unclassified,int assumedObsHd){
  this.hd=hd;this.low=low;this.unclassified=unclassified;this.assumedObsHd=assumedObsHd;
 }
 /** Approximate TX for classified camera clients only; -1 when the camera total is unavailable or stale. */
 long estimatedCameraMbps(){
  return unclassified<0?-1:(long)hd*ESTIMATED_HD_MBPS+(long)low*ESTIMATED_LOW_MBPS;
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
