package fr.soundlive.camera;

import android.app.PendingIntent;
import android.content.*;
import android.hardware.usb.*;
import com.hoho.android.usbserial.driver.*;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Locale;
import java.util.regex.*;

/** Dock ASCII protocol; auto ARM is restricted to verified simulation. */
final class DockSerial implements AutoCloseable {
 private final Context context;
 private final UsbManager manager;
 private UsbSerialPort port;
 private UsbDeviceConnection connection;
 private int deviceId=-1;
 private boolean verifiedDock, maintenanceVerified, motionAuthorized;
 synchronized boolean motionAuthorized(){return motionAuthorized;}
 private boolean moving,calibrationTesting;
 private int lastPan,lastTilt,lastPs,lastTs;
 private long sentCount,replyCount,failedCount,lastRoundTripMs=-1;
 private String lastAction="—",lastActionReply="—";
 synchronized String diagnosticTrace(){
  return "Android · commandes écrites : "+sentCount+" · réponses reçues : "+replyCount+" · erreurs : "+failedCount+
   "\nDernier aller-retour : "+(lastRoundTripMs<0?"—":lastRoundTripMs+" ms")+
   "\nDernière action : "+lastAction+"\nRéponse : "+lastActionReply;
 }
 private boolean isDiagnosticRead(String command){
  return command.equals("STATUS")||command.equals("VERSION")||command.equals("SOFT_VERSION")||command.equals("SOFT_INFO")||command.equals("CAL_INFO")||command.equals("DIAG");
 }
 synchronized DockDiagnostic diagnostic()throws IOException{return DockDiagnostic.parse(exchange("DIAG"));}

 DockSerial(Context c){context=c;manager=(UsbManager)c.getSystemService(Context.USB_SERVICE);}
 List<UsbSerialDriver> devices(){
  if(manager==null)return java.util.Collections.emptyList();
  java.util.ArrayList<UsbSerialDriver> found=new java.util.ArrayList<>();
  try{found.addAll(UsbSerialProber.getDefaultProber().findAllDrivers(manager));}catch(RuntimeException ignored){}
  // ESP32-S3 TinyUSB CDC + MIDI: probe CDC interfaces if not detected by the library.
  try{for(UsbDevice d:manager.getDeviceList().values()){
   if(d.getVendorId()!=0x303a||found.stream().anyMatch(x->x.getDevice().getDeviceId()==d.getDeviceId()))continue;
   boolean control=false,data=false;for(int i=0;i<d.getInterfaceCount();i++){
    int cls=d.getInterface(i).getInterfaceClass();control|=cls==UsbConstants.USB_CLASS_COMM;data|=cls==UsbConstants.USB_CLASS_CDC_DATA;
   }
   if(control&&data)found.add(new CdcAcmSerialDriver(d));
  }}catch(RuntimeException ignored){}
  return found;
 }
 List<UsbSerialDriver> candidates(int vendor,int product){
  java.util.ArrayList<UsbSerialDriver> preferred=new java.util.ArrayList<>(),esp=new java.util.ArrayList<>();
  for(UsbSerialDriver driver:devices()){
   UsbDevice d=driver.getDevice();
   if(d.getVendorId()==vendor&&d.getProductId()==product)preferred.add(driver);
   if(d.getVendorId()==0x303a)esp.add(driver);
  }
  // Accept a changed ESP32 product ID only via a verified STATUS response.
  return preferred.isEmpty()?esp:preferred;
 }
 synchronized boolean connect(UsbSerialDriver driver)throws IOException{return connect(driver,true);}
 synchronized boolean connect(UsbSerialDriver driver,boolean requestPermission)throws IOException{
  UsbDevice d=driver.getDevice();if(port!=null&&deviceId==d.getDeviceId()&&attached(deviceId))return true;close();
  if(!manager.hasPermission(d)){
   if(!requestPermission)return false;
   Intent i=new Intent(context.getPackageName()+".PTZ_USB_PERMISSION").setPackage(context.getPackageName());
   manager.requestPermission(d,PendingIntent.getBroadcast(context,0,i,PendingIntent.FLAG_IMMUTABLE));return false;
  }
  connection=manager.openDevice(d);if(connection==null)throw new IOException("USB inaccessible");
  port=driver.getPorts().get(0);
  try{port.open(connection);port.setParameters(115200,8,UsbSerialPort.STOPBITS_1,UsbSerialPort.PARITY_NONE);port.setDTR(true);}
  catch(IOException|RuntimeException e){close();throw new IOException("USB série",e);}
  deviceId=d.getDeviceId();return true;
 }
 synchronized boolean connected(){return port!=null&&verifiedDock;}
 // VERSION ... USB_OTA identifies the dock for maintenance only; it never
 // grants motor-control authority. The full STATUS remains mandatory for ARM.
 synchronized boolean managementConnected(){return port!=null&&(verifiedDock||maintenanceVerified);}
 synchronized boolean hasOpenPort(){return port!=null;}
 synchronized void invalidateMotion(){if(verifiedDock&&motionAuthorized)stop();verifiedDock=false;motionAuthorized=false;moving=false;}
 String usbDiagnostic(){
  if(manager==null)return "Service USB Android indisponible";
  java.util.ArrayList<String> entries=new java.util.ArrayList<>();
  try{for(UsbDevice d:manager.getDeviceList().values())entries.add(String.format(Locale.US,"%04x:%04x (%s)",d.getVendorId(),d.getProductId(),manager.hasPermission(d)?"autorisé":"non autorisé"));}
  catch(RuntimeException e){return "Lecture USB impossible : "+e.getMessage();}
  return entries.isEmpty()?"Aucun périphérique USB vu par Android":"USB détectés : "+String.join(" · ",entries);
 }
 synchronized int deviceId(){return deviceId;}
 boolean hasPermission(UsbSerialDriver driver){return manager.hasPermission(driver.getDevice());}
 boolean attached(int id){for(UsbDevice d:manager.getDeviceList().values())if(d.getDeviceId()==id)return true;return false;}
 synchronized String verify()throws IOException{
  String s=status();if(!DockProtocol.validStatus(s))throw new IOException("Protocole dock non reconnu");verifiedDock=true;if(s.startsWith("STATUS mode=DISARMED ")||s.startsWith("STATUS mode=NOT_CONFIGURED "))motionAuthorized=false;return s;
 }
 synchronized String verifyWithRetry()throws IOException{
  IOException failure=null;
  for(int i=0;i<3;i++){try{return verify();}catch(IOException e){failure=e;if(i<2)android.os.SystemClock.sleep(120);}}
  throw failure;
 }
 synchronized int firmwareVersionWithRetry()throws IOException{
  IOException failure=null;
  for(int i=0;i<3;i++){try{return firmwareVersion();}catch(IOException e){failure=e;if(i<2)android.os.SystemClock.sleep(120);}}
  throw failure;
 }
 synchronized String autoArmSimulation()throws IOException{
  String s=verifyWithRetry();if(s.matches(".* simulation=1( |$).*")&&s.startsWith("STATUS mode=DISARMED ")){
   String reply=exchange("ARM");if(!reply.equals("OK ARMED_SIMULATION_NO_PWM"))throw new IOException("Armement simulation refusé : "+reply);s=verify();
  }if(s.matches(".* simulation=1( |$).*")&&s.matches("STATUS mode=(IDLE|MOVING|BRAKING) .*"))motionAuthorized=true;return s;
 }
 private String exchange(String command)throws IOException{
  if(port==null)throw new IOException("Dock absent");
  final boolean action=!isDiagnosticRead(command);
  final long started=android.os.SystemClock.elapsedRealtime();
  if(action){lastAction=command.startsWith("OTA_DATA ")?"OTA_DATA":command;lastActionReply="En attente";}
  try{
  // Drain previous unsolicited messages, then wait for the command-specific reply.
  byte[] buffer=new byte[512];for(int i=0;i<3;i++){if(port.read(buffer,15)==0)break;}
  port.write((command+"\n").getBytes(StandardCharsets.US_ASCII),300);sentCount++;
  StringBuilder line=new StringBuilder();long end=android.os.SystemClock.elapsedRealtime()+(command.startsWith("OTA_")?10000:800);
  while(android.os.SystemClock.elapsedRealtime()<end){
   int n=port.read(buffer,100);
   for(int i=0;i<n;i++){char ch=(char)(buffer[i]&255);if(ch=='\n'){
    String r=line.toString().trim();line.setLength(0);
    if(command.equals("STATUS")?r.startsWith("STATUS "):command.equals("VERSION")?r.startsWith("VERSION ")||r.startsWith("ERR "):command.equals("DIAG")?r.startsWith("OK DIAG ")||r.startsWith("ERR "):command.equals("CAL_INFO")?r.startsWith("OK CAL_INFO ")||r.startsWith("ERR "):r.startsWith("OK ")||r.startsWith("ERR ")){
     replyCount++;lastRoundTripMs=android.os.SystemClock.elapsedRealtime()-started;if(action)lastActionReply=r;return r;
    }
   }else if(ch!='\r'&&line.length()<512)line.append(ch);}
  }
  throw new IOException("Pas de réponse du dock");
  }catch(IOException|RuntimeException e){failedCount++;if(action)lastActionReply="Échec : "+e.getMessage();throw e;}
 }
 synchronized int softVersion()throws IOException{String s=exchange("SOFT_VERSION");if(!s.matches("OK SOFT_VERSION [0-9]+"))throw new IOException("Installer le firmware V6 au préalable");return Integer.parseInt(s.split(" ")[2]);}
 synchronized void updateSoft(java.util.function.Consumer<String> stage,java.util.function.IntConsumer progress)throws Exception{
  if(!managementConnected()||firmwareVersionWithRetry()<6||softVersion()>=3)throw new IOException("Logiciel déjà à jour ou dock absent");
  stage.accept("1. Version logicielle vérifiée");progress.accept(15);
  StringBuilder hash=new StringBuilder();for(byte b:java.security.MessageDigest.getInstance("MD5").digest("3:PTZ_DIAGNOSTICS_V3".getBytes(StandardCharsets.US_ASCII)))hash.append(String.format(Locale.US,"%02x",b&255));
  stage.accept("2. MD5 local : "+hash);progress.accept(30);
  if(!DockProtocol.disarmConfirmed(exchange("DISARM")))throw new IOException("Désarmement refusé ou non confirmé");motionAuthorized=false;moving=false;
  stage.accept("3. Moteurs désarmés");progress.accept(50);
  if(!exchange("SOFT_UPDATE 3 "+hash).equals("OK SOFT_MD5_WRITE"))throw new IOException("Validation ou écriture logicielle refusée");
  stage.accept("4. MD5 accepté et profil enregistré en NVS");progress.accept(80);
  if(softVersion()!=3||!exchange("SOFT_INFO").equals("OK SOFT V3 PTZ_DIAGNOSTICS_V3"))throw new IOException("Version ou diagnostic non confirmé");
  stage.accept("5. Version SOFT V3 et diagnostic confirmés");progress.accept(100);
 }
 synchronized int firmwareVersion()throws IOException{int version=DockProtocol.firmwareVersion(exchange("VERSION"));maintenanceVerified=true;return version;}
 synchronized void updateFirmware(byte[] image, int target, String expectedMd5, java.util.function.IntConsumer progress, java.util.function.Consumer<String> stage)throws Exception{
  if(!managementConnected()||image.length<1024||image.length>8*1024*1024||(image[0]&255)!=0xe9)throw new IOException("Image ou dock invalide");
  int current=firmwareVersion();if(current>=target)throw new IOException("Firmware déjà à jour ou plus récent");
  stage.accept("1. Version installée vérifiée : V"+current);
  // Maintenance requires a fresh VERSION and explicit DISARM confirmation, not motion status.
  if(!DockProtocol.disarmConfirmed(exchange("DISARM")))throw new IOException("Désarmement refusé ou non confirmé");
  motionAuthorized=false;moving=false;
  StringBuilder hash=new StringBuilder();for(byte b:java.security.MessageDigest.getInstance("MD5").digest(image))hash.append(String.format(Locale.US,"%02x",b&255));
  if(!hash.toString().equalsIgnoreCase(expectedMd5))throw new IOException("MD5 du fichier incorrect");
  stage.accept("2. MD5 local vérifié : "+hash);
  stage.accept("3. Moteurs désarmés");
  boolean done=false;
  try{
   if(!exchange("OTA_BEGIN "+image.length+" "+hash).equals("OK OTA_BEGIN"))throw new IOException("Partition OTA indisponible");
   stage.accept("4. Partition OTA prête — transfert");
   int last=-1;
   for(int offset=0;offset<image.length;offset+=48){
    StringBuilder line=new StringBuilder("OTA_DATA ");
    int end=Math.min(offset+48,image.length);
    for(int i=offset;i<end;i++){int b=image[i]&255;line.append(Character.forDigit(b>>>4,16)).append(Character.forDigit(b&15,16));}
    if(!exchange(line.toString()).equals("OK OTA_DATA"))throw new IOException("Échec transfert à "+offset);
    int percent=end*100/image.length;if(percent!=last){progress.accept(percent);last=percent;}
   }
   stage.accept("5. Vérification MD5 par ESP32 et activation");
   if(!exchange("OTA_END").equals("OK OTA_END"))throw new IOException("Activation non confirmée");
   done=true;stage.accept("6. MD5 accepté — redémarrage ESP32");
  }finally{if(!done)try{exchange("OTA_ABORT");}catch(Exception ignored){}close();}
 }
 private double field(String status,String key)throws IOException{
  Matcher m=Pattern.compile("(?:^| )"+key+"=(-?[0-9]+(?:\\.[0-9]+)?)").matcher(status);
  if(!m.find())throw new IOException("Position inconnue");return Double.parseDouble(m.group(1));
 }
 synchronized DockServoCalibration calibrationInfo()throws IOException{
  if(!managementConnected())throw new IOException("Dock absent");
  return DockServoCalibration.parse(exchange("CAL_INFO"));
 }
 synchronized void prepareCalibration()throws IOException{
  if(!managementConnected()||firmwareVersionWithRetry()<15)throw new IOException("Firmware V15 requis");
  if(!DockProtocol.disarmConfirmed(exchange("DISARM")))throw new IOException("Désarmement non confirmé");
  motionAuthorized=false;moving=false;calibrationTesting=false;
 }
 synchronized void calibrationTest(boolean pan,int pulse)throws IOException{
  if(!managementConnected()||motionAuthorized||!DockServoCalibration.pulse(pulse))throw new IOException("Essai non autorisé");
  String reply=exchange("CAL_TEST "+(pan?"PAN":"TILT")+" "+pulse);
  if(!reply.equals("OK CAL_TEST"))throw new IOException(reply);
  calibrationTesting=true;
 }
 synchronized void calibrationStop()throws IOException{
  if(port==null||!managementConnected())return;
  String reply=exchange("CAL_STOP");
  if(!reply.equals("OK CAL_STOP"))throw new IOException(reply);
  calibrationTesting=false;
 }
 synchronized DockServoCalibration calibrationSave(int a,int b,int c,int d)throws IOException{
  if(!managementConnected()||motionAuthorized||!DockServoCalibration.valid(a,b,c,d))throw new IOException("Calibration invalide");
  String reply=exchange("CAL_SET "+a+" "+b+" "+c+" "+d);
  calibrationTesting=false;if(!reply.equals("OK CAL_SAVED"))throw new IOException(reply);
  DockServoCalibration check=calibrationInfo();
  if(!check.calibrated||check.panMin!=a||check.panMax!=b||check.tiltMin!=c||check.tiltMax!=d||check.testing)throw new IOException("Calibration NVS non confirmée");
  return check;
 }
 synchronized String status()throws IOException{return exchange("STATUS");}
 synchronized boolean arm()throws IOException{if(!verifiedDock)throw new IOException("STATUS non vérifié");String s=verify();if(s.startsWith("STATUS mode=NOT_CONFIGURED "))throw new IOException("Calibration absente ou invalide");if(s.contains("cal_test=1"))throw new IOException("Essai PWM actif");String r=exchange("ARM");boolean ok=r.equals("OK ARMED_ASSUMED_ALIGNMENT")||r.equals("OK ARMED_SIMULATION_NO_PWM");motionAuthorized=ok;if(!ok)throw new IOException(r);return true;}
 // Reauthorize an already armed idle board without resetting its origin.
 synchronized String armRemote(int confirmedDevice)throws IOException{
  if(!connected()||deviceId!=confirmedDevice||!attached(confirmedDevice))throw new IOException("Dock déconnecté ou remplacé");
  String before=verify();
  if(!DockProtocol.remoteArmAllowed(before))throw new IOException("Dock non configuré, en mouvement ou en calibration");
  try{
   if(before.startsWith("STATUS mode=DISARMED ")){if(!arm())throw new IOException("Armement refusé");}
   else motionAuthorized=true;
   String after=verify();int state=DockProtocol.remoteState(after,motionAuthorized);
   if(state!=5&&state!=6)throw new IOException("Armement non confirmé");return after;
  }catch(IOException|RuntimeException e){invalidateMotion();throw e;}
 }
 synchronized boolean drive(int pan,int tilt,int ps,int ts){
  if(!verifiedDock)return false;
  try{
   if(pan==0&&tilt==0){moving=false;return exchange("STOP").startsWith("OK ");}
   if(!motionAuthorized)return false;
   if(moving&&pan==lastPan&&tilt==lastTilt&&ps==lastPs&&ts==lastTs)return true;
   String st=status();if(st.contains("mode=DISARMED")||st.contains("mode=NOT_CONFIGURED"))return false;
   double p=pan<0?-90:pan>0?90:field(st,"pan_cmd"),t=tilt<0?0:tilt>0?60:field(st,"tilt_cmd");
   boolean ok=exchange(String.format(Locale.US,"MOVE %.3f %.3f %.3f %.3f",p,t,Math.max(0.1,ps*60.0/24),Math.max(0.1,ts*45.0/20))).startsWith("OK ");
   moving=ok;lastPan=pan;lastTilt=tilt;lastPs=ps;lastTs=ts;return ok;
  }catch(IOException|RuntimeException e){moving=false;return false;}
 }
 // Positions are commanded angles, never measured encoder feedback.
 synchronized double[] position() throws IOException {
  if(!verifiedDock)throw new IOException("Dock non vérifié");String st=status();
  if(st.contains("mode=DISARMED")||st.contains("mode=NOT_CONFIGURED"))throw new IOException("Dock non armé");
  double pan=field(st,"pan_cmd"),tilt=field(st,"tilt_cmd");
  if(!Double.isFinite(pan)||!Double.isFinite(tilt)||pan < -90||pan > 90||tilt < 0||tilt > 60)throw new IOException("Position hors limites");
  return new double[]{pan,tilt};
 }
 synchronized boolean absolute(double pan,double tilt,int ps,int ts){
  if(!verifiedDock||!motionAuthorized||!Double.isFinite(pan)||!Double.isFinite(tilt)||pan < -90||pan > 90||tilt < 0||tilt > 60||ps<1||ps>24||ts<1||ts>20)return false;
  try{
   moving=false;
   return exchange(String.format(Locale.US,"MOVE %.3f %.3f %.3f %.3f",pan,tilt,ps*60.0/24,ts*45.0/20)).startsWith("OK ");
  }catch(IOException|RuntimeException e){return false;}
 }
 synchronized boolean home(){if(!verifiedDock||!motionAuthorized)return false;try{moving=false;return exchange("HOME").startsWith("OK ");}catch(IOException e){return false;}}
 synchronized void stop(){try{if(port!=null&&verifiedDock)exchange("STOP");}catch(IOException|RuntimeException ignored){}moving=false;}
 public synchronized void close(){if(calibrationTesting)try{calibrationStop();}catch(Exception ignored){}calibrationTesting=false;stop();if(port!=null)try{port.close();}catch(IOException ignored){}port=null;deviceId=-1;verifiedDock=false;maintenanceVerified=false;motionAuthorized=false;if(connection!=null)connection.close();connection=null;}
}
