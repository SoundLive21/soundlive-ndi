package fr.soundlive.camera;

import java.io.IOException;

/** Identity for maintenance and motor status are deliberately independent. */
final class DockProtocol {
 private DockProtocol(){}
 static int firmwareVersion(String reply)throws IOException{
  if(reply==null||!reply.matches("VERSION [1-9][0-9]{0,5} USB_OTA"))throw new IOException("Version OTA inconnue");
  return Integer.parseInt(reply.split(" ")[1]);
 }
 static boolean validStatus(String status){
  return status!=null&&status.matches("STATUS mode=(DISARMED|NOT_CONFIGURED|IDLE|MOVING|BRAKING) .*")&&status.contains(" pan_cmd=")&&status.contains(" tilt_cmd=")&&status.matches(".* simulation=[01]( |$).*");
 }
 // A firmware armed state alone does not grant Android motion authorization.
 static int remoteState(String s,boolean authorized){
  if(!validStatus(s))return 2;
  if(s.contains("cal_test=1"))return 7;
  if(s.startsWith("STATUS mode=NOT_CONFIGURED "))return 3;
  if(s.startsWith("STATUS mode=DISARMED "))return 4;
  if(!authorized)return s.startsWith("STATUS mode=IDLE ")?4:8;
  return s.matches(".* simulation=1( |$).*")?6:5;
 }
 static boolean remoteArmAllowed(String s){return validStatus(s)&&!s.contains("cal_test=1")&&(s.startsWith("STATUS mode=DISARMED ")||s.startsWith("STATUS mode=IDLE "));}
 static boolean disarmConfirmed(String reply){
  return "OK DISARMED_REALIGN_BEFORE_ARM".equals(reply)||"OK DISARMED".equals(reply);
 }
}
