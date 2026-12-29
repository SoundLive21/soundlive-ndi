package fr.soundlive.camera;

import java.net.*;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.io.IOException;

/** Sony framed UDP VISCA, explicit controller address allowlist. */
final class ViscaServer implements AutoCloseable {
 interface Control { boolean drive(int pan,int tilt,int ps,int ts); boolean home(); boolean zoom(int value); boolean zoomDirect(int value); int zoomPosition(); boolean absolute(int pan,int tilt,int ps,int ts); int[] position(); String motorStatus(); String opticsStatus(); boolean preset(int operation,int slot); int presetMask(); boolean presetSpeed(int pan,int tilt); int tallyState(); boolean streaming(boolean start); int streamingState(); String streamName(); boolean renameStream(String name); int[] cameraOptions(); int overlayFlags(); byte[] scoreboardConfig(); boolean scoreboardSet(byte[] cfg); int[] scoreboardValues(); default int scoreboardActivity(){return -1;} default int[] presetOptions(int slot){return null;} default boolean savePresetOptions(int slot,int mask,int speed){return false;} default boolean editPresetSpeed(int slot,int speed){return false;} default int[] remoteDockState(){return null;} default boolean remoteDockCommand(int operation,int device,int token){return false;} default int screenState(){return -1;} default boolean setScreenBlanked(boolean blank){return false;} int[] scoreboardPreview(int slot); int[] scoreboardPreviewDetail(int slot); byte[] scoreboardPreviewDetailPage(int token,int offset); int agentState(); default int[] telemetry(){return null;} boolean cameraOption(int id,int value,int extra); boolean focus(int mode); int focusMode(); int[][] imageSettings(int group); boolean imageSet(int group,int[][] values); void stop(); }
 private final Control control;
 private final java.util.Set<InetAddress> allowed;
 private final DatagramSocket socket;
 private final Thread worker;
 private volatile boolean closed;
 private record RequestKey(InetAddress address,int port,int sequence) {}
 private final LinkedHashMap<RequestKey,byte[]> cache=new LinkedHashMap<>();
 static java.util.Set<InetAddress> controllerAddresses(String input)throws IOException {
  java.util.Set<InetAddress> result=new java.util.LinkedHashSet<>();
  String[] items=input.trim().split("[,;\\s]+");
  if(items.length<1||items.length>8)throw new IOException("Une à huit adresses IPv4 privées");
  for(String item:items){
   if(!item.matches("[0-9]{1,3}(\\.[0-9]{1,3}){3}"))throw new IOException("Adresse IPv4 privée requise");
   InetAddress addr=InetAddress.getByName(item);
   if(!(addr instanceof Inet4Address)||!addr.isSiteLocalAddress())throw new IOException("Adresse IPv4 privée requise");
   result.add(addr);
  }
  return result;
 }
 ViscaServer(InetAddress local,InetAddress allowed,Control control)throws IOException {this(local,java.util.Collections.singleton(allowed),control);}
 ViscaServer(InetAddress local,java.util.Set<InetAddress> allowed,Control control)throws IOException {
  if(allowed.isEmpty()||allowed.size()>8)throw new IOException("Liste VISCA invalide");
  this.allowed=new java.util.LinkedHashSet<>(allowed);this.control=control;
  socket=new DatagramSocket(null);
  try{socket.bind(new InetSocketAddress(local,52381));}catch(IOException e){socket.close();throw e;}
  worker=new Thread(this::loop,"VISCA UDP");worker.start();
 }
 private static int u(byte b){return b&255;}
 private static int word(byte[] p,int i){return (u(p[i])<<8)|u(p[i+1]);}
 private static int number(byte[] p,int i){return (u(p[i])<<24)|(u(p[i+1])<<16)|(u(p[i+2])<<8)|u(p[i+3]);}
 private void send(DatagramPacket request,byte[] raw,int type,byte[] payload)throws IOException{
  byte[] out=new byte[8+payload.length];out[0]=(byte)(type>>8);out[1]=(byte)type;out[2]=(byte)(payload.length>>8);out[3]=(byte)payload.length;
  System.arraycopy(raw,4,out,4,4);System.arraycopy(payload,0,out,8,payload.length);
  socket.send(new DatagramPacket(out,out.length,request.getAddress(),request.getPort()));
 }
 private static byte[] bytes(int... v){byte[] b=new byte[v.length];for(int i=0;i<v.length;i++)b[i]=(byte)v[i];return b;}
 // Signed 16-bit VISCA position encoded as four nibbles.
 private static int signedPosition(byte[] p,int offset){
  int value=0;for(int i=offset;i<offset+4;i++){if(u(p[i])>15)throw new IllegalArgumentException("Invalid nibble");value=(value<<4)|u(p[i]);}return (short)value;
 }
 private static void writeInt(java.io.ByteArrayOutputStream out,int value){for(int shift=28;shift>=0;shift-=4)out.write((value>>>shift)&15);}
 private static int readInt(byte[] p,int offset){int v=0;for(int i=0;i<8;i++){int n=u(p[offset+i]);if(n>15)throw new IllegalArgumentException("Invalid nibble");v=(v<<4)|n;}return v;}
 private byte[] execute(byte[] p,int type){
  if(p.length<4||u(p[0])!=0x81||u(p[p.length-1])!=255)return bytes(0x90,0x60,2,255);
  int c=u(p[1]),a=u(p[2]),b=p.length>4?u(p[3]):-1;
  // Async USB recovery; result is verified via the request token.
  if(a==0x7e&&b==0x66){
   if(type==0x0110&&c==9&&p.length==5){int[] v=control.remoteDockState();if(v==null||v.length!=5)return bytes(0x90,0x60,0x41,255);java.io.ByteArrayOutputStream out=new java.io.ByteArrayOutputStream();out.write(0x90);out.write(0x50);out.write(v[0]);out.write(v[3]);out.write(v[4]);writeInt(out,v[1]);writeInt(out,v[2]);out.write(255);return out.toByteArray();}
   if(type==0x0100&&c==1&&p.length==22){int op=u(p[4]);try{int device=readInt(p,5),token=readInt(p,13);if((op!=1&&op!=2)||device< -1||(op==2&&device<0)||token<=0)return bytes(0x90,0x60,2,255);return control.remoteDockCommand(op,device,token)?bytes(0x90,0x51,255):bytes(0x90,0x61,0x41,255);}catch(IllegalArgumentException e){return bytes(0x90,0x60,2,255);}}
   return bytes(0x90,0x60,2,255);
  }
  // Selective preset extension: capabilities and stored options, or explicit save/edit.
  if(a==0x7e&&b==0x65){
   if(type==0x0110&&c==9&&p.length==6&&u(p[4])<12){int[] v=control.presetOptions(u(p[4]));return v!=null&&v.length==4?bytes(0x90,0x50,v[0],v[1],v[2],v[3],255):bytes(0x90,0x60,0x41,255);}
   if(type==0x0100&&c==1&&p.length==8&&u(p[4])<12){
    int slot=u(p[4]),mask=u(p[5]),speed=u(p[6]);boolean valid=mask>0&&mask<=15&&(mask&7)!=0&&((mask&8)==0?speed==0:(mask&1)!=0&&speed>=1&&speed<=100);
    if(!valid)return bytes(0x90,0x60,2,255);
    return control.savePresetOptions(slot,mask,speed)?bytes(0x90,0x51,255):bytes(0x90,0x61,0x41,255);
   }
   if(type==0x0100&&c==1&&p.length==7&&u(p[4])<12&&u(p[5])>=1&&u(p[5])<=100)return control.editPresetSpeed(u(p[4]),u(p[5]))?bytes(0x90,0x51,255):bytes(0x90,0x61,0x41,255);
   return bytes(0x90,0x60,2,255);
  }
  // Private SoundLive display blackout extension. Explicit desired state, not a toggle.
  if(a==0x7e&&b==0x64){
   if(type==0x0110&&c==9&&p.length==5){int state=control.screenState();return state==0||state==1?bytes(0x90,0x50,state,255):bytes(0x90,0x60,0x41,255);}
   if(type==0x0100&&c==1&&p.length==6&&u(p[4])<=1)return control.setScreenBlanked(u(p[4])==1)?bytes(0x90,0x51,255):bytes(0x90,0x61,0x41,255);
   return bytes(0x90,0x60,2,255);
  }
  // Private SoundLive scoreboard extension. Configuration and snapshot.
  if(a==0x7e&&b==0x5d){
   if(type==0x0110&&c==9&&p.length==5){byte[] cfg=control.scoreboardConfig();byte[] out=new byte[cfg.length+3];out[0]=(byte)0x90;out[1]=0x50;System.arraycopy(cfg,0,out,2,cfg.length);out[out.length-1]=(byte)255;return out;}
   if(type==0x0100&&c==1&&(p.length==76||p.length==201||p.length==453))return control.scoreboardSet(Arrays.copyOfRange(p,4,p.length-1))?bytes(0x90,0x51,255):bytes(0x90,0x61,0x41,255);
  }
  if(a==0x7e&&b==0x5e&&type==0x0110&&c==9&&p.length==5){
   int[] values=control.scoreboardValues();java.io.ByteArrayOutputStream out=new java.io.ByteArrayOutputStream();out.write(0x90);out.write(0x50);out.write(1);
   for(int value:values){int n=value<0?65535:value;for(int shift=12;shift>=0;shift-=4)out.write((n>>>shift)&15);}
   out.write(255);return out.toByteArray();
  }
  if(a==0x7e&&b==0x5f&&type==0x0110&&c==9&&p.length==6&&u(p[4])<10){
   int slot=u(p[4]);int[] v=control.scoreboardPreview(slot);
   if(v==null||v.length!=15+768)return bytes(0x90,0x60,0x41,255);
   java.io.ByteArrayOutputStream out=new java.io.ByteArrayOutputStream();out.write(0x90);out.write(0x50);out.write(1);out.write(slot);
   for(int i=0;i<15;i++)writeInt(out,v[i]);
   for(int i=15;i<v.length;i++)out.write((Math.max(0,Math.min(255,v[i]))>>4)&15);
   out.write(255);return out.toByteArray();
  }
  if(a==0x7e&&b==0x60&&type==0x0110&&c==9&&p.length==6&&u(p[4])<10){
   int slot=u(p[4]);int[] v=control.scoreboardPreviewDetail(slot);
   if(v==null||v.length!=18)return bytes(0x90,0x60,0x41,255);
   java.io.ByteArrayOutputStream out=new java.io.ByteArrayOutputStream();out.write(0x90);out.write(0x50);out.write(2);out.write(slot);
   for(int value:v)writeInt(out,value);
   out.write(255);return out.toByteArray();
  }
  if(a==0x7e&&b==0x61&&type==0x0110&&c==9&&p.length==21){
   int token,offset;try{token=readInt(p,4);offset=readInt(p,12);}catch(IllegalArgumentException ex){return bytes(0x90,0x60,2,255);}
   byte[] page=control.scoreboardPreviewDetailPage(token,offset);
   if(page==null||page.length<1||page.length>1024)return bytes(0x90,0x60,0x41,255);
   java.io.ByteArrayOutputStream out=new java.io.ByteArrayOutputStream();out.write(0x90);out.write(0x50);out.write(2);
   writeInt(out,token);writeInt(out,offset);out.write(page,0,page.length);out.write(255);return out.toByteArray();
  }
  // Private SoundLive image extension, version 1. Groups 1 exposure, 2 white balance, 3 processing.
  if(type==0x0110&&c==9&&a==0x7e&&b==0x53&&p.length==6){
   int[][] rows=control.imageSettings(u(p[4]));if(rows==null||rows.length>12)return bytes(0x90,0x60,0x41,255);
   java.io.ByteArrayOutputStream out=new java.io.ByteArrayOutputStream();out.write(0x90);out.write(0x50);out.write(1);out.write(rows.length);
   for(int[] row:rows){out.write(row[0]);for(int i=1;i<5;i++)writeInt(out,row[i]);}
   out.write(255);return out.toByteArray();
  }
  if(type==0x0100&&c==1&&a==0x7e&&b==0x53&&p.length>=7){
   int count=u(p[5]);if(count<1||count>12||p.length!=7+9*count)return bytes(0x90,0x60,2,255);
   int[][] pairs=new int[count][2];
   try{for(int i=0;i<count;i++){pairs[i][0]=u(p[6+i*9]);pairs[i][1]=readInt(p,7+i*9);}}catch(IllegalArgumentException e){return bytes(0x90,0x60,2,255);}
   return control.imageSet(u(p[4]),pairs)?bytes(0x90,0x51,255):bytes(0x90,0x61,0x41,255);
  }
  if(type==0x0110&&c==9&&a==0x7e&&b==0x63&&p.length==5){int state=control.scoreboardActivity();return state>=0&&state<=3?bytes(0x90,0x50,state,255):bytes(0x90,0x60,0x41,255);}
  if(type==0x0110&&c==9&&a==0x7e&&b==0x62&&p.length==5){int[] values=control.telemetry();if(values==null||values.length!=5)return bytes(0x90,0x60,0x41,255);java.io.ByteArrayOutputStream out=new java.io.ByteArrayOutputStream();out.write(0x90);out.write(0x50);out.write(1);for(int value:values)for(int shift=28;shift>=0;shift-=4)out.write((value>>>shift)&15);out.write(255);return out.toByteArray();}
  if(type==0x0110&&c==9&&a==0x7e&&b==0x5c&&p.length==5){int s=control.agentState();return s<0?bytes(0x90,0x60,0x41,255):bytes(0x90,0x50,s,255);}
  if(type==0x0110&&c==9&&a==0x7e&&b==0x54&&p.length==5)return bytes(0x90,0x50,control.tallyState(),255);
  if(type==0x0110&&c==9&&a==0x7e&&b==0x56&&p.length==5)return bytes(0x90,0x50,control.streamingState(),255);
   if(type==0x0110&&c==9&&a==0x7e&&b==0x58&&p.length==5){String name=control.streamName();if(name==null||name.isEmpty())return bytes(0x90,0x60,0x41,255);byte[] value=name.getBytes(java.nio.charset.StandardCharsets.UTF_8);if(value.length>112)return bytes(0x90,0x60,0x41,255);byte[] out=new byte[value.length+3];out[0]=(byte)0x90;out[1]=0x50;System.arraycopy(value,0,out,2,value.length);out[out.length-1]=(byte)255;return out;}
  if(type==0x0110&&c==9&&a==0x7e&&b==0x59&&p.length==6&&u(p[4])==7){int flags=control.overlayFlags();return flags<0?bytes(0x90,0x60,0x41,255):bytes(0x90,0x50,flags,255);}
  if(type==0x0110&&c==9&&a==0x7e&&b==0x59&&p.length==5){
   int[] v=control.cameraOptions();if(v==null||v.length!=11)return bytes(0x90,0x60,0x41,255);
   byte[] out=new byte[15];out[0]=(byte)0x90;out[1]=0x50;out[2]=1;for(int i=0;i<11;i++)out[3+i]=(byte)v[i];out[14]=(byte)255;return out;
  }
  // Legacy discovery stays byte-compatible (P1–P8). Explicit extended
  // inquiry requests a three-nibble mask for P1–P12.
  if(type==0x0110&&c==9&&a==0x7e&&b==0x51){
   int m=control.presetMask();
   if(p.length==5)return bytes(0x90,0x50,(m>>4)&15,m&15,255);
   if(p.length==6&&u(p[4])==12)return bytes(0x90,0x50,(m>>8)&15,(m>>4)&15,m&15,255);
  }
  if(type==0x0110&&c==9&&a==0x7e&&b==0x52&&p.length==5)return bytes(0x90,0x50,control.focusMode(),255);
  if(type==0x0110&&c==9&&a==4&&b==0x47&&p.length==5){int z=control.zoomPosition();return bytes(0x90,0x50,(z>>12)&15,(z>>8)&15,(z>>4)&15,z&15,255);}
  // Read-only optical telemetry, independent of the USB dock.
  if(type==0x0110&&c==9&&a==0x7e&&b==0x5b&&p.length==5){
   String status=control.opticsStatus();if(status==null||!status.startsWith("OPTICS "))return bytes(0x90,0x60,0x41,255);
   byte[] value=status.getBytes(java.nio.charset.StandardCharsets.US_ASCII);if(value.length>384)return bytes(0x90,0x60,0x41,255);
   byte[] out=new byte[value.length+3];out[0]=(byte)0x90;out[1]=0x50;System.arraycopy(value,0,out,2,value.length);out[out.length-1]=(byte)255;return out;
  }
  // Read-only dock telemetry; no motion or arm command.
  if(type==0x0110&&c==9&&a==0x7e&&b==0x5a&&p.length==5){
   String status=control.motorStatus();if(status==null||!status.startsWith("STATUS "))return bytes(0x90,0x60,0x41,255);
   byte[] value=status.getBytes(java.nio.charset.StandardCharsets.US_ASCII);if(value.length>384)return bytes(0x90,0x60,0x41,255);
   byte[] out=new byte[value.length+3];out[0]=(byte)0x90;out[1]=0x50;System.arraycopy(value,0,out,2,value.length);out[out.length-1]=(byte)255;return out;
  }
  if(type==0x0110&&c==9&&a==6&&b==0x12&&p.length==5){
   int[] pos=control.position();if(pos==null||pos.length!=2)return bytes(0x90,0x60,0x41,255);
   int x=pos[0],y=pos[1];return bytes(0x90,0x50,(x>>12)&15,(x>>8)&15,(x>>4)&15,x&15,(y>>12)&15,(y>>8)&15,(y>>4)&15,y&15,255);
  }
  if(type!=0x0100||c!=1)return bytes(0x90,0x60,0x41,255);
  if(a==0x7e&&b==0x59&&(p.length==7||p.length==8)){
   int id=u(p[4]),value=u(p[5]),extra=p.length==8?u(p[6]):-1;
   if(id<1||id>7||(id==3)!=(p.length==8))return bytes(0x90,0x60,2,255);
   return control.cameraOption(id,value,extra)?bytes(0x90,0x51,255):bytes(0x90,0x61,0x41,255);
  }
  if(a==0x7e&&b==0x56&&p.length==6){int state=u(p[4]);if(state>1)return bytes(0x90,0x60,2,255);return control.streaming(state==1)?bytes(0x90,0x51,255):bytes(0x90,0x61,0x41,255);}
  if(a==0x7e&&b==0x57&&p.length>=6&&p.length<=69){String name;try{name=java.nio.charset.StandardCharsets.UTF_8.newDecoder().decode(java.nio.ByteBuffer.wrap(p,4,p.length-5)).toString().trim();}catch(Exception e){return bytes(0x90,0x60,2,255);}if(name.isEmpty()||name.getBytes(java.nio.charset.StandardCharsets.UTF_8).length>64)return bytes(0x90,0x60,2,255);return control.renameStream(name)?bytes(0x90,0x51,255):bytes(0x90,0x61,0x41,255);}
  if(a==0x7e&&b==0x55&&p.length==7){int ps=u(p[4]),ts=u(p[5]);if(ps<1||ps>24||ts<1||ts>20)return bytes(0x90,0x60,2,255);return control.presetSpeed(ps,ts)?bytes(0x90,0x51,255):bytes(0x90,0x61,0x41,255);}
  boolean ok;
  if(a==6&&b==1&&p.length==9){
   int ps=u(p[4]),ts=u(p[5]),x=u(p[6]),y=u(p[7]);
   if(ps<1||ps>24||ts<1||ts>20||x<1||x>3||y<1||y>3)return bytes(0x90,0x60,2,255);
   ok=control.drive(x==1?-1:x==2?1:0,y==1?1:y==2?-1:0,ps,ts);
  }else if(a==6&&b==2&&p.length==15){
   int ps=u(p[4]),ts=u(p[5]);if(ps<1||ps>24||ts<1||ts>20)return bytes(0x90,0x60,2,255);
   try{ok=control.absolute(signedPosition(p,6),signedPosition(p,10),ps,ts);}catch(IllegalArgumentException e){return bytes(0x90,0x60,2,255);}
  }else if(a==4&&b==0x3f&&p.length==7){
   int op=u(p[4]),slot=u(p[5]);if(op>2||slot>127)return bytes(0x90,0x60,2,255);ok=control.preset(op,slot);
  }else if(a==4&&b==0x38&&p.length==6){
   int mode=u(p[4]);if(mode!=2&&mode!=3)return bytes(0x90,0x60,0x41,255);ok=control.focus(mode);
  }else if(a==4&&b==0x18&&p.length==6&&u(p[4])==1)ok=control.focus(1);
  else if(a==4&&b==8&&p.length==6&&(u(p[4])==2||u(p[4])==3))ok=control.focus(u(p[4])==2?5:4);
  else if(a==6&&b==4&&p.length==5)ok=control.home();
  else if(a==4&&b==7&&p.length==6){int v=u(p[4]);if(v!=0&&v!=2&&v!=3&&(v<0x20||v>0x27)&&(v<0x30||v>0x37))return bytes(0x90,0x60,2,255);ok=control.zoom(v);}
  else if(a==4&&b==0x47&&p.length==9){int z=0;for(int i=4;i<8;i++){if(u(p[i])>15)return bytes(0x90,0x60,2,255);z=(z<<4)|u(p[i]);}ok=z<=0x4000&&control.zoomDirect(z);}
  else return bytes(0x90,0x60,0x41,255);
  return ok?bytes(0x90,0x51,255):bytes(0x90,0x61,0x41,255);
 }
 private void loop(){
  byte[] buf=new byte[512];
  while(!closed){try{
   DatagramPacket packet=new DatagramPacket(buf,buf.length);socket.receive(packet);
   if(!allowed.contains(packet.getAddress())||packet.getLength()<9)continue;
   byte[] raw=Arrays.copyOf(buf,packet.getLength());int type=word(raw,0),size=word(raw,2);
   if(size<1||size!=raw.length-8)continue;
   if(size>115&&!((size==201||size==453)&&type==0x0100&&u(raw[8])==0x81&&u(raw[9])==1&&u(raw[10])==0x7e&&u(raw[11])==0x5d))continue;
   if(size>16&&!(type==0x0100&&size==22&&u(raw[8])==0x81&&u(raw[9])==1&&u(raw[10])==0x7e&&u(raw[11])==0x66)&&!(type==0x0110&&size==21&&u(raw[8])==0x81&&u(raw[9])==9&&u(raw[10])==0x7e&&u(raw[11])==0x61)&&(type!=0x0100||u(raw[8])!=0x81||u(raw[9])!=1||u(raw[10])!=0x7e||(u(raw[11])!=0x53&&u(raw[11])!=0x57&&u(raw[11])!=0x5d)))continue;
   if(type==0x0200&&size==1&&u(raw[8])==1){cache.keySet().removeIf(k->k.address().equals(packet.getAddress())&&k.port()==packet.getPort());send(packet,raw,0x0201,bytes(1));continue;}
   if(type!=0x0100&&type!=0x0110)continue;
   RequestKey seq=new RequestKey(packet.getAddress(),packet.getPort(),number(raw,4));byte[] result=cache.get(seq);
   if(result==null){result=execute(Arrays.copyOfRange(raw,8,raw.length),type);cache.put(seq,result);if(cache.size()>64)cache.remove(cache.keySet().iterator().next());}
   if(u(result[1])==0x51)send(packet,raw,0x0111,bytes(0x90,0x41,255));
   send(packet,raw,0x0111,result);
  }catch(IOException|RuntimeException e){if(closed)break;}}
 }
 public void close(){closed=true;socket.close();control.stop();}
}
