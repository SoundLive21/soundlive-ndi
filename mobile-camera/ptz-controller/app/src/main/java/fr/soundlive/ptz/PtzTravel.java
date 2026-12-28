package fr.soundlive.ptz;

/** Travel indicators use the dock's commanded angles, not joystick demand
 * or measured servo feedback. A disarmed/unconfigured dock is unknown. */
final class PtzTravel {
 static final int LEFT=0,TOP=1,RIGHT=2,BOTTOM=3;
 private final int[] percent;
 final boolean moving;
 private PtzTravel(int[] percent,boolean moving){this.percent=percent;this.moving=moving;}
 int percent(int direction){return percent[direction];}
 static PtzTravel fromStatus(String status){
  if(status==null||!status.startsWith("STATUS "))return null;
  String mode="";double pan=Double.NaN,tilt=Double.NaN;
  try{
   for(String item:status.split(" ")){
    if(item.startsWith("mode="))mode=item.substring(5);
    else if(item.startsWith("pan_cmd="))pan=Double.parseDouble(item.substring(8));
    else if(item.startsWith("tilt_cmd="))tilt=Double.parseDouble(item.substring(9));
   }
  }catch(NumberFormatException e){return null;}
  if(!mode.equals("IDLE")&&!mode.equals("MOVING")&&!mode.equals("BRAKING"))return null;
  if(!Double.isFinite(pan)||!Double.isFinite(tilt)||pan< -90||pan>90||tilt<0||tilt>60)return null;
  return new PtzTravel(new int[]{pct(-pan/90),pct((tilt-30)/30),pct(pan/90),pct((30-tilt)/30)},!mode.equals("IDLE"));
 }
 private static int pct(double fraction){
  if(fraction<=0)return 0;
  if(fraction>=1)return 100;
  return Math.min(99,(int)Math.floor(fraction*100));
 }
 // 0 unavailable/neutral, 1 approaching 33%, 2 blue >=33%,
 // 3 orange >=66%, 4 red >=90%, 5 flash red at the exact limit.
 static int zone(int percent){
  if(percent<=0)return 0;
  if(percent<33)return 1;
  if(percent<66)return 2;
  if(percent<90)return 3;
  return percent<100?4:5;
 }
 boolean limit(){for(int p:percent)if(p==100)return true;return false;}
}
