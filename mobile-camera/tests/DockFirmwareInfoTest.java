package fr.soundlive.camera;

public final class DockFirmwareInfoTest {
 private static void check(boolean value){if(!value)throw new AssertionError();}
 public static void main(String[] args){
  String hash="0123456789abcdef0123456789abcdef",commit="0123456789abcdef0123456789abcdef01234567";
  DockFirmwareInfo info=DockFirmwareInfo.parse("14\n"+hash+"\n"+commit+"\nPRODUCTION_UNCALIBRATED\n");
  check(info.version==14&&info.md5.equals(hash)&&info.uncalibrated);
  check(DockFirmwareInfo.firmPending(info,13));
  check(!DockFirmwareInfo.firmPending(info,14)&&!DockFirmwareInfo.firmPending(info,15)&&!DockFirmwareInfo.firmPending(info,-1));
  check(!DockFirmwareInfo.softPending(info,13,2)&&DockFirmwareInfo.softPending(info,14,2)&&!DockFirmwareInfo.softPending(info,14,3));
  check(DockFirmwareInfo.softPending(null,14,2)&&!DockFirmwareInfo.softPending(null,-1,2));
  try{DockFirmwareInfo.parse("14\nbad\n"+commit);throw new AssertionError("bad metadata accepted");}catch(IllegalArgumentException expected){}
  check(!DockFirmwareInfo.parse("9\r\n"+hash+"\r\n"+commit+"\r\n").uncalibrated);
  System.out.println("Dock firmware metadata and update priority tests passed");
 }
}
