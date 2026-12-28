package fr.soundlive.camera;

/** Metadata read independently of USB and update priority shared by the UI. */
final class DockFirmwareInfo {
 final int version;
 final String md5,commit;
 final boolean uncalibrated;
 private DockFirmwareInfo(int version,String md5,String commit,boolean uncalibrated){
  this.version=version;this.md5=md5;this.commit=commit;this.uncalibrated=uncalibrated;
 }
 static DockFirmwareInfo parse(String text){
  String[] lines=text.trim().split("\\r?\\n");
  if(lines.length<3||!lines[0].matches("[1-9][0-9]{0,5}")||!lines[1].matches("[a-fA-F0-9]{32}")||!lines[2].matches("[a-fA-F0-9]{40}"))throw new IllegalArgumentException("Métadonnées firmware invalides");
  return new DockFirmwareInfo(Integer.parseInt(lines[0]),lines[1],lines[2],lines.length>3&&lines[3].equals("PRODUCTION_UNCALIBRATED"));
 }
 static boolean firmPending(DockFirmwareInfo pack,int installed){return pack!=null&&installed>0&&installed<pack.version;}
 static boolean softPending(DockFirmwareInfo pack,int installed,int soft){return installed>=6&&soft>0&&soft<3&&!firmPending(pack,installed);}
}
