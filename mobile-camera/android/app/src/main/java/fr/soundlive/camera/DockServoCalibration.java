package fr.soundlive.camera;

import java.io.IOException;
import java.util.regex.*;

final class DockServoCalibration {
 final boolean calibrated,testing;
 final int panMin,panMax,tiltMin,tiltMax;
 DockServoCalibration(boolean calibrated,int panMin,int panMax,int tiltMin,int tiltMax,boolean testing){
  this.calibrated=calibrated;this.panMin=panMin;this.panMax=panMax;this.tiltMin=tiltMin;this.tiltMax=tiltMax;this.testing=testing;
 }
 // Measured servo endpoints 500/1500/2500 µs, with tilt limited to 60°.
 // Proposed values only: operator must verify the assembled mechanism.
 static int[] measuredMg995(){return new int[]{500,2500,1167,1833};}
 static boolean pulse(int p){return p>=500&&p<=2500;}
 static boolean pair(int a,int b){return pulse(a)&&pulse(b)&&Math.abs(a-b)>=50;}
 static boolean valid(int a,int b,int c,int d){return pair(a,b)&&pair(c,d);}
 static DockServoCalibration parse(String reply)throws IOException{
  Matcher m=Pattern.compile("OK CAL_INFO calibrated=([01]) pan_min_us=([0-9]{1,4}) pan_max_us=([0-9]{1,4}) tilt_min_us=([0-9]{1,4}) tilt_max_us=([0-9]{1,4}) test=([01])").matcher(reply);
  if(!m.matches())throw new IOException("Calibration non reconnue : "+reply);
  DockServoCalibration result=new DockServoCalibration(m.group(1).equals("1"),Integer.parseInt(m.group(2)),Integer.parseInt(m.group(3)),Integer.parseInt(m.group(4)),Integer.parseInt(m.group(5)),m.group(6).equals("1"));
  if(result.calibrated&&!valid(result.panMin,result.panMax,result.tiltMin,result.tiltMax))throw new IOException("Calibration enregistrée invalide");
  return result;
 }
}
