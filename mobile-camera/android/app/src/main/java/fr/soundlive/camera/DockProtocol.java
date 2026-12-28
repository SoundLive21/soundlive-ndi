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
 static boolean disarmConfirmed(String reply){
  return "OK DISARMED_REALIGN_BEFORE_ARM".equals(reply)||"OK DISARMED".equals(reply);
 }
}
