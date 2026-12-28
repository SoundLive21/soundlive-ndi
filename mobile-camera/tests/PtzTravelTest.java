package fr.soundlive.ptz;

public final class PtzTravelTest {
 private static void positions(double pan,double tilt,int l,int t,int r,int b){
  PtzTravel p=PtzTravel.fromStatus("STATUS mode=IDLE pan_cmd="+pan+" tilt_cmd="+tilt+" pan_target=90 tilt_target=60");
  if(p==null||p.percent(PtzTravel.LEFT)!=l||p.percent(PtzTravel.TOP)!=t||p.percent(PtzTravel.RIGHT)!=r||p.percent(PtzTravel.BOTTOM)!=b)throw new AssertionError("Travel mapping "+pan+" / "+tilt);
  if(p.limit()!=(l==100||t==100||r==100||b==100))throw new AssertionError("limit");
 }
 public static void main(String[] args){
  positions(0,30,0,0,0,0);
  positions(-90,0,100,0,0,100);positions(90,60,0,100,100,0);
  positions(45,45,0,50,50,0);positions(-45,15,50,0,0,50);
  positions(89.999,59.999,0,99,99,0);
  if(PtzTravel.fromStatus(null)!=null||PtzTravel.fromStatus("STATUS mode=DISARMED pan_cmd=0 tilt_cmd=30")!=null||PtzTravel.fromStatus("STATUS mode=IDLE pan_cmd=NaN tilt_cmd=30")!=null||PtzTravel.fromStatus("STATUS mode=IDLE pan_cmd=91 tilt_cmd=30")!=null)throw new AssertionError("invalid");
  PtzTravel moving=PtzTravel.fromStatus("STATUS mode=MOVING pan_cmd=20 tilt_cmd=30");if(moving==null||!moving.moving)throw new AssertionError("moving");
  int[] x={-1,0,1,32,33,65,66,89,90,99,100},expected={0,0,1,1,2,2,3,3,4,4,5};
  for(int i=0;i<x.length;i++)if(PtzTravel.zone(x[i])!=expected[i])throw new AssertionError("zone "+x[i]);
  System.out.println("PTZ travel signs, directional limits, unavailable state and color thresholds OK");
 }
}
