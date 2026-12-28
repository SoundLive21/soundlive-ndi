package fr.soundlive.camera;

public final class DockProtocolTest {
 private static void check(boolean value){if(!value)throw new AssertionError();}
 public static void main(String[] args)throws Exception{
  check(DockProtocol.firmwareVersion("VERSION 14 USB_OTA")==14);
  check(DockProtocol.firmwareVersion("VERSION 6 USB_OTA")==6);
  for(String invalid:new String[]{"VERSION 0 USB_OTA","VERSION 14","VERSION 99999999999 USB_OTA","OK VERSION 14 USB_OTA","ERR SYNTAX"}){
   try{DockProtocol.firmwareVersion(invalid);throw new AssertionError(invalid);}catch(java.io.IOException expected){}
  }
  check(DockProtocol.validStatus("STATUS mode=NOT_CONFIGURED pan_cmd=0 tilt_cmd=30 simulation=0"));
  check(DockProtocol.validStatus("STATUS mode=IDLE pan_cmd=0 tilt_cmd=0 simulation=1"));
  check(!DockProtocol.validStatus("VERSION 14 USB_OTA"));
  check(!DockProtocol.validStatus("STATUS mode=IDLE pan_cmd=0 tilt_cmd=0"));
  check(DockProtocol.disarmConfirmed("OK DISARMED_REALIGN_BEFORE_ARM"));
  check(DockProtocol.disarmConfirmed("OK DISARMED"));
  check(!DockProtocol.disarmConfirmed("OK OTA_BEGIN"));
  check(!DockProtocol.disarmConfirmed("ERR NOT_CONFIGURED"));
  String idle="STATUS mode=IDLE pan_cmd=0 tilt_cmd=30 simulation=0";
  check(DockProtocol.remoteArmAllowed(idle));check(DockProtocol.remoteState(idle,false)==4);check(DockProtocol.remoteState(idle,true)==5);
  check(DockProtocol.remoteArmAllowed(idle.replace("IDLE","DISARMED")));check(DockProtocol.remoteState(idle.replace("IDLE","DISARMED"),true)==4);
  check(!DockProtocol.remoteArmAllowed(idle.replace("IDLE","MOVING")));check(DockProtocol.remoteState(idle.replace("IDLE","MOVING"),false)==8);
  check(!DockProtocol.remoteArmAllowed(idle.replace("IDLE","NOT_CONFIGURED")));check(DockProtocol.remoteState(idle.replace("IDLE","NOT_CONFIGURED"),false)==3);
  check(!DockProtocol.remoteArmAllowed(idle+" cal_test=1"));check(DockProtocol.remoteState(idle+" cal_test=1",false)==7);
  check(DockProtocol.remoteState(idle.replace("simulation=0","simulation=1"),true)==6);
  check(DockProtocol.remoteState("VERSION 17 USB_OTA",false)==2);
  System.out.println("Dock maintenance identity, DISARM and remote-arm state tests passed");
 }
}
