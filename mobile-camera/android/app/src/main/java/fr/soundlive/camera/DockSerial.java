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

/** Existing dock ASCII protocol; no automatic ARM or calibration override. */
final class DockSerial implements AutoCloseable {
 private final Context context;
 private final UsbManager manager;
 private UsbSerialPort port;
 private UsbDeviceConnection connection;
 private boolean moving;
 private int lastPan,lastTilt,lastPs,lastTs;
 DockSerial(Context c){context=c;manager=(UsbManager)c.getSystemService(Context.USB_SERVICE);}
 List<UsbSerialDriver> devices(){return UsbSerialProber.getDefaultProber().findAllDrivers(manager);}
 synchronized boolean connect(UsbSerialDriver driver)throws IOException{
  close();UsbDevice d=driver.getDevice();
  if(!manager.hasPermission(d)){
   Intent i=new Intent(context.getPackageName()+".PTZ_USB_PERMISSION").setPackage(context.getPackageName());
   manager.requestPermission(d,PendingIntent.getBroadcast(context,0,i,PendingIntent.FLAG_IMMUTABLE));return false;
  }
  connection=manager.openDevice(d);if(connection==null)throw new IOException("USB inaccessible");
  port=driver.getPorts().get(0);
  try{port.open(connection);port.setParameters(115200,8,UsbSerialPort.STOPBITS_1,UsbSerialPort.PARITY_NONE);port.setDTR(true);}
  catch(IOException|RuntimeException e){close();throw new IOException("USB série",e);}
  return true;
 }
 synchronized boolean connected(){return port!=null;}
 private String exchange(String command)throws IOException{
  if(port==null)throw new IOException("Dock absent");
  // Drain previous unsolicited messages, then wait for the command-specific reply.
  byte[] buffer=new byte[512];for(int i=0;i<3;i++){if(port.read(buffer,15)==0)break;}
  port.write((command+"\n").getBytes(StandardCharsets.US_ASCII),300);
  StringBuilder line=new StringBuilder();long end=android.os.SystemClock.elapsedRealtime()+800;
  while(android.os.SystemClock.elapsedRealtime()<end){
   int n=port.read(buffer,100);
   for(int i=0;i<n;i++){char ch=(char)(buffer[i]&255);if(ch=='\n'){
    String r=line.toString().trim();line.setLength(0);
    if(command.equals("STATUS")?r.startsWith("STATUS "):r.startsWith("OK ")||r.startsWith("ERR "))return r;
   }else if(ch!='\r'&&line.length()<512)line.append(ch);}
  }
  throw new IOException("Pas de réponse du dock");
 }
 private double field(String status,String key)throws IOException{
  Matcher m=Pattern.compile("(?:^| )"+key+"=(-?[0-9]+(?:\\.[0-9]+)?)").matcher(status);
  if(!m.find())throw new IOException("Position inconnue");return Double.parseDouble(m.group(1));
 }
 synchronized String status()throws IOException{return exchange("STATUS");}
 synchronized boolean arm()throws IOException{return exchange("ARM").startsWith("OK ");}
 synchronized boolean drive(int pan,int tilt,int ps,int ts){
  try{
   if(pan==0&&tilt==0){moving=false;return exchange("STOP").startsWith("OK ");}
   if(moving&&pan==lastPan&&tilt==lastTilt&&ps==lastPs&&ts==lastTs)return true;
   String st=status();if(st.contains("mode=DISARMED")||st.contains("mode=NOT_CONFIGURED"))return false;
   double p=pan<0?-90:pan>0?90:field(st,"pan_cmd"),t=tilt<0?0:tilt>0?60:field(st,"tilt_cmd");
   boolean ok=exchange(String.format(Locale.US,"MOVE %.3f %.3f %.3f %.3f",p,t,Math.max(0.1,ps*60.0/24),Math.max(0.1,ts*45.0/20))).startsWith("OK ");
   moving=ok;lastPan=pan;lastTilt=tilt;lastPs=ps;lastTs=ts;return ok;
  }catch(IOException|RuntimeException e){moving=false;return false;}
 }
 // Camera tilt is plateau opening minus 10 degrees. Values are commanded, not measured.
 synchronized double[] position()throws IOException{
  String st=status();if(st.contains("mode=DISARMED")||st.contains("mode=NOT_CONFIGURED"))throw new IOException("Dock non armé");
  return new double[]{field(st,"pan_cmd"),field(st,"tilt_cmd")-10};
 }
 synchronized boolean absolute(double pan,double tilt,int ps,int ts){
  if(!Double.isFinite(pan)||!Double.isFinite(tilt)||pan< -90||pan>90||tilt< -10||tilt>50||ps<1||ps>24||ts<1||ts>20)return false;
  try{moving=false;return exchange(String.format(Locale.US,"MOVE %.4f %.4f %.4f %.4f",pan,tilt+10,ps*60.0/24,ts*45.0/20)).startsWith("OK ");}catch(IOException|RuntimeException e){return false;}
 }
 // Positions are commanded angles, never measured encoder feedback.
 synchronized double[] position() throws IOException {
  String st=status();
  if(st.contains("mode=DISARMED")||st.contains("mode=NOT_CONFIGURED"))throw new IOException("Dock non armé");
  double pan=field(st,"pan_cmd"),tilt=field(st,"tilt_cmd");
  if(!Double.isFinite(pan)||!Double.isFinite(tilt)||pan < -90||pan > 90||tilt < 0||tilt > 60)throw new IOException("Position hors limites");
  return new double[]{pan,tilt};
 }
 synchronized boolean absolute(double pan,double tilt,int ps,int ts){
  if(!Double.isFinite(pan)||!Double.isFinite(tilt)||pan < -90||pan > 90||tilt < 0||tilt > 60||ps<1||ps>24||ts<1||ts>20)return false;
  try{
   moving=false;
   return exchange(String.format(Locale.US,"MOVE %.3f %.3f %.3f %.3f",pan,tilt,ps*60.0/24,ts*45.0/20)).startsWith("OK ");
  }catch(IOException|RuntimeException e){return false;}
 }
 synchronized boolean home(){try{moving=false;return exchange("HOME").startsWith("OK ");}catch(IOException e){return false;}}
 synchronized void stop(){try{if(port!=null)exchange("STOP");}catch(IOException|RuntimeException ignored){}moving=false;}
 public synchronized void close(){stop();if(port!=null)try{port.close();}catch(IOException ignored){}port=null;if(connection!=null)connection.close();connection=null;}
}
