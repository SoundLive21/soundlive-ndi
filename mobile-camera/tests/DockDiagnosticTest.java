package fr.soundlive.camera;
public final class DockDiagnosticTest {
 static final String BASE="OK DIAG uptime_ms=12345 rx_cdc=5 rx_midi=0 replies=8 tx_dropped=0 ready=0 calibrated=0 armed=0 simulation=0 ota=0 pan_gpio=4 tilt_gpio=5 pan_us=1500 tilt_us=0 test=1 last_axis=PAN last_us=1500 last_result=OK feedback=NONE";
 public static void main(String[] args)throws Exception{
  String text=DockDiagnostic.parse(BASE).summary();
  if(!text.contains("ESSAI DE CALIBRATION")||!text.contains("GPIO4 : PWM configuré 1500")||!text.contains("GPIO5 : PWM inactif")||!text.contains("servo non vérifiable")||!text.contains("PWM accepté"))throw new AssertionError(text);
  text=DockDiagnostic.parse(BASE.replace("test=1","test=0").replace("pan_us=1500","pan_us=0")).summary();
  if(!text.contains("NON PRÊT — calibration requise"))throw new AssertionError(text);
  for(String broken:new String[]{"ERR SYNTAX",BASE.replace("rx_cdc=5 ",""),BASE+" ready=1",BASE.replace("armed=0","armed=2"),BASE.replace("feedback=NONE","feedback=YES")}){
   try{DockDiagnostic.parse(broken);throw new AssertionError("Invalid input accepted");}catch(java.io.IOException expected){}
  }
  int[] p=DockServoCalibration.measuredMg995();
  if(!DockServoCalibration.valid(p[0],p[1],p[2],p[3])||p[0]+p[1]!=3000||p[2]+p[3]!=3000||p[3]-p[2]!=666)throw new AssertionError("MG995 preset");
 }
}
