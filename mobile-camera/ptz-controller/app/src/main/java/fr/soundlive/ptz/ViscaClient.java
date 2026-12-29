package fr.soundlive.ptz;

import java.net.*;
import java.io.IOException;
import java.util.Arrays;

final class ViscaClient implements AutoCloseable {
 private final DatagramSocket socket;
 private final InetAddress address;
 private final int port;
 private int sequence=0;
 ViscaClient(String ip,int port)throws IOException {this(privateAddress(ip),port);}
 private static InetAddress privateAddress(String ip)throws IOException{
  if(!ip.matches("[0-9.]+"))throw new IOException("Adresse IPv4 requise");
  InetAddress address=InetAddress.getByName(ip);
  if(!(address instanceof Inet4Address)||!address.isSiteLocalAddress())throw new IOException("Adresse privée IPv4 requise");
  return address;
 }
 private ViscaClient(InetAddress address,int port)throws IOException {
  this.address=address;this.port=port;socket=new DatagramSocket();
  socket.connect(address,port);socket.setSoTimeout(200);
 }
 private static int u(byte b){return b&255;}
 private byte[] transact(int type,int... values)throws IOException{return transactWithTimeout(type,1600,values);}
 private byte[] transactWithTimeout(int type,int timeoutMs,int... values)throws IOException{
  int seq=++sequence;
  byte[] out=new byte[8+values.length];
  out[0]=(byte)(type>>8);out[1]=(byte)type;out[2]=(byte)(values.length>>8);out[3]=(byte)values.length;
  for(int n=0;n<4;n++)out[4+n]=(byte)(seq>>>(24-8*n));
  for(int n=0;n<values.length;n++)out[8+n]=(byte)values[n];
  socket.send(new DatagramPacket(out,out.length,address,port));
  long deadline=System.nanoTime()+timeoutMs*1000000L;
  byte[] buf=new byte[1200];
  while(System.nanoTime()<deadline){
   DatagramPacket packet=new DatagramPacket(buf,buf.length);
   try{socket.receive(packet);}catch(SocketTimeoutException e){continue;}
   if(packet.getLength()<9)continue;
   int received=(u(buf[4])<<24)|(u(buf[5])<<16)|(u(buf[6])<<8)|u(buf[7]);
   int size=(u(buf[2])<<8)|u(buf[3]),kind=(u(buf[0])<<8)|u(buf[1]);
   if(received!=seq||size!=packet.getLength()-8)continue;
   byte[] p=Arrays.copyOfRange(buf,8,8+size);
   if(type==0x0200&&kind==0x0201&&size==1&&u(p[0])==1)return p;
   if(kind!=0x0111||size<3||u(p[0])!=0x90||u(p[size-1])!=255)continue;
   int code=u(p[1])&0xf0;
   if(code==0x40)continue;
   if(code==0x60)throw new IOException("VISCA erreur "+Integer.toHexString(u(p[2])));
   if(code==0x50)return p;
  }
  throw new SocketTimeoutException("Caméra sans réponse");
 }
 // Non-mutating standard VISCA zoom inquiry; never reset the camera's sequence cache during discovery.
 static int readTally(String ip){
  try(ViscaClient probe=new ViscaClient(ip,52381)){
   probe.sequence=java.util.concurrent.ThreadLocalRandom.current().nextInt(0x10000000,0x70000000);
   byte[] p=probe.transact(0x0110,0x81,9,0x7e,0x54,255);
   return p.length==4&&u(p[2])<=3?u(p[2]):-1;
  }catch(Exception e){return -1;}
 }
 static boolean available(String ip){
  try(ViscaClient probe=new ViscaClient(ip,52381)){
   probe.sequence=java.util.concurrent.ThreadLocalRandom.current().nextInt(0x10000000,0x70000000);
   byte[] p=probe.transact(0x0110,0x81,9,4,0x47,255);
   if(p.length!=7)return false;
   for(int i=2;i<6;i++)if(u(p[i])>15)return false;
   return true;
  }catch(Exception e){return false;}
 }
 static ViscaClient scoreboardPeer(String ip)throws IOException{
  ViscaClient c=new ViscaClient(ip,52381);
  c.sequence=java.util.concurrent.ThreadLocalRandom.current().nextInt(0x10000000,0x70000000);return c;
 }
 byte[] scoreboardConfig()throws IOException{
  byte[] p=transact(0x0110,0x81,9,0x7e,0x5d,255);
  if(!((p.length==74&&u(p[2])==1)||(p.length==199&&u(p[2])==2)||(p.length==451&&u(p[2])==3))||u(p[3])>1||u(p[4])>2)throw new IOException("Reconnaissance non compatible");
  return Arrays.copyOfRange(p,2,p.length-1);
 }
 void scoreboardSet(byte[] cfg)throws IOException{
  if(!((cfg.length==71&&cfg[0]==1)||(cfg.length==196&&cfg[0]==2)||(cfg.length==448&&cfg[0]==3)))throw new IOException("Configuration invalide");
  int[] p=new int[cfg.length+5];p[0]=0x81;p[1]=1;p[2]=0x7e;p[3]=0x5d;
  for(int i=0;i<cfg.length;i++)p[4+i]=u(cfg[i]);p[p.length-1]=255;command(p);
 }
 int[] remoteDockState()throws IOException{
  byte[] p=transact(0x0110,0x81,9,0x7e,0x66,255);
  if(p.length!=22||u(p[2])>9||u(p[3])>3||u(p[4])>8)throw new IOException("État ESP32 invalide");
  return new int[]{u(p[2]),imageInt(p,5),imageInt(p,13),u(p[3]),u(p[4])};
 }
 void remoteDockCommand(int op,int device,int token)throws IOException{
  int[] p=new int[22];p[0]=0x81;p[1]=1;p[2]=0x7e;p[3]=0x66;p[4]=op;
  for(int i=0;i<8;i++){p[5+i]=(device>>>(28-4*i))&15;p[13+i]=(token>>>(28-4*i))&15;}p[21]=255;command(p);
 }
 int[] presetOptions(int slot)throws IOException{
  byte[] p=transact(0x0110,0x81,9,0x7e,0x65,slot,255);
  if(p.length!=7||u(p[2])>15||u(p[3])>15||u(p[4])>100||!(u(p[5])==0||u(p[5])==1||u(p[5])==3))throw new IOException("Options de preset indisponibles");
  return new int[]{u(p[2]),u(p[3]),u(p[4]),u(p[5])};
 }
 void savePresetOptions(int slot,int mask,int speed)throws IOException{
  transactWithTimeout(0x0100,3500,0x81,1,0x7e,0x65,slot,mask,speed,255);
 }
 void editPresetSpeed(int slot,int speed)throws IOException{command(0x81,1,0x7e,0x65,slot,speed,255);}
 void recallPreset(int slot)throws IOException{transactWithTimeout(0x0100,4000,0x81,1,4,0x3f,2,slot,255);}
 int screenState()throws IOException{
  byte[] p=transact(0x0110,0x81,9,0x7e,0x64,255);
  if(p.length!=4||u(p[0])!=0x90||u(p[1])!=0x50||u(p[2])>1||u(p[3])!=255)throw new IOException("État écran indisponible");
  return u(p[2]);
 }
 int setScreenBlanked(boolean blank)throws IOException{
  int wanted=blank?1:0;command(0x81,1,0x7e,0x64,wanted,255);
  int actual=screenState();if(actual!=wanted)throw new IOException("État écran non confirmé");return actual;
 }
 int scoreboardEnabled()throws IOException{return u(scoreboardConfig()[1]);}
 int scoreboardActivity()throws IOException{
  byte[] p=transact(0x0110,0x81,9,0x7e,0x63,255);
  if(p.length!=4||u(p[0])!=0x90||u(p[1])!=0x50||u(p[2])>3||u(p[3])!=255)throw new IOException("État adaptatif indisponible");
  return u(p[2]);
 }
 /** Use the current camera config, toggling only the enable bit, then confirm by rereading. */
 int setScoreboardEnabled(boolean enabled)throws IOException{
  byte[] cfg=scoreboardConfig();int wanted=enabled?1:0;
  if(u(cfg[1])==wanted)return wanted;
  if(enabled){
   boolean any=false;for(int i=0;i<(cfg.length==448?10:4);i++)if(u(cfg[(i<4?3+17*i:196+17*(i-4))+12])!=0)any=true;
   if(!any)throw new IOException("configure au moins une zone dans RECONNAISSANCE OCR");
  }
  cfg[1]=(byte)wanted;scoreboardSet(cfg);
  int actual=scoreboardEnabled();if(actual!=wanted)throw new IOException("état OCR non confirmé");
  return actual;
 }
 int[] scoreboardValues()throws IOException{
  byte[] p=transact(0x0110,0x81,9,0x7e,0x5e,255);
  if((p.length!=20&&p.length!=44)||u(p[2])!=1)throw new IOException("Lecture indisponible");
  int[] values=new int[(p.length-4)/4];
  for(int i=0;i<values.length;i++){int v=0;for(int j=0;j<4;j++){int n=u(p[3+4*i+j]);if(n>15)throw new IOException("Lecture invalide");v=(v<<4)|n;}values[i]=v==65535?-1:v;}
  return values;
 }
 static final class ScorePreview {
  final int[] info;final int[] pixels;final int width,height;final boolean detailed;
  ScorePreview(int[] info,int[] pixels,int width,int height,boolean detailed){this.info=info;this.pixels=pixels;this.width=width;this.height=height;this.detailed=detailed;}
 }
 ScorePreview scoreboardPreview(int slot)throws IOException{
  if(slot<0||slot>=10)throw new IOException("Zone invalide");
  try{return scoreboardDetail(slot);}catch(IOException unavailable){return scoreboardLegacyPreview(slot);}
 }
 private ScorePreview scoreboardDetail(int slot)throws IOException{
  byte[] p=transact(0x0110,0x81,9,0x7e,0x60,slot,255);
  if(p.length!=5+18*8||u(p[2])!=2||u(p[3])!=slot)throw new IOException("Diagnostic détaillé indisponible");
  int[] info=new int[15];
  for(int i=0;i<15;i++)info[i]=imageInt(p,4+i*8);
  int width=imageInt(p,4+15*8),height=imageInt(p,4+16*8),token=imageInt(p,4+17*8);
  if(width<1||width>256||height<1||height>160||token<=0)throw new IOException("Dimensions du diagnostic invalides");
  int[] pixels=new int[width*height];
  long deadline=System.nanoTime()+12000000000L;
  for(int offset=0;offset<pixels.length;offset+=1024){
   if(System.nanoTime()>=deadline)throw new IOException("Diagnostic détaillé expiré");
   int count=Math.min(1024,pixels.length-offset);int[] req=new int[21];req[0]=0x81;req[1]=9;req[2]=0x7e;req[3]=0x61;req[20]=255;
   for(int i=0;i<8;i++){req[4+i]=(token>>>(28-i*4))&15;req[12+i]=(offset>>>(28-i*4))&15;}
   byte[] page;
   try{page=transactWithTimeout(0x0110,800,req);}catch(SocketTimeoutException timeout){page=transactWithTimeout(0x0110,800,req);}
   if(page.length!=20+count||u(page[2])!=2||imageInt(page,3)!=token||imageInt(page,11)!=offset)throw new IOException("Page diagnostic invalide");
   for(int j=0;j<count;j++)pixels[offset+j]=u(page[19+j]);
  }
  return new ScorePreview(info,pixels,width,height,true);
 }
 private ScorePreview scoreboardLegacyPreview(int slot)throws IOException{
  byte[] p=transact(0x0110,0x81,9,0x7e,0x5f,slot,255);
  if(p.length!=5+15*8+768||u(p[2])!=1||u(p[3])!=slot)throw new IOException("Diagnostic non compatible");
  int[] info=new int[15],pixels=new int[768];
  for(int i=0;i<15;i++){int v=0;for(int j=0;j<8;j++){int n=u(p[4+i*8+j]);if(n>15)throw new IOException("Diagnostic invalide");v=(v<<4)|n;}info[i]=v;}
  for(int i=0;i<768;i++){int n=u(p[4+15*8+i]);if(n>15)throw new IOException("Image diagnostic invalide");pixels[i]=n*17;}
  return new ScorePreview(info,pixels,32,24,false);
 }
 void reset()throws IOException{transact(0x0200,1);}
 void command(int... p)throws IOException{transact(0x0100,p);}
 int focusMode()throws IOException{
  byte[] p=transact(0x0110,0x81,9,0x7e,0x52,255);
  if(p.length!=4||u(p[2])>4)throw new IOException("État AF invalide");return u(p[2]);
 }
 private static int imageInt(byte[] p,int offset)throws IOException{
  int value=0;for(int i=0;i<8;i++){int n=u(p[offset+i]);if(n>15)throw new IOException("Réponse image invalide");value=(value<<4)|n;}return value;
 }
 int[][] imageSettings(int group)throws IOException{
  byte[] p=transact(0x0110,0x81,9,0x7e,0x53,group,255);
  if(p.length<5||u(p[2])!=1||u(p[3])>12||p.length!=5+33*u(p[3]))throw new IOException("Extension image non compatible");
  int[][] rows=new int[u(p[3])][5];
  for(int i=0;i<rows.length;i++){int at=4+33*i;rows[i][0]=u(p[at]);for(int j=1;j<5;j++)rows[i][j]=imageInt(p,at+1+8*(j-1));}
  return rows;
 }
 void imageSet(int group,int[][] pairs)throws IOException{
  if(pairs.length==0||pairs.length>12)throw new IOException("Réglages image invalides");
  int[] p=new int[7+9*pairs.length];p[0]=0x81;p[1]=1;p[2]=0x7e;p[3]=0x53;p[4]=group;p[5]=pairs.length;
  for(int i=0;i<pairs.length;i++){int at=6+9*i;p[at]=pairs[i][0];for(int j=0;j<8;j++)p[at+1+j]=(pairs[i][1]>>>(28-4*j))&15;}
  p[p.length-1]=255;command(p);
 }
 String streamName()throws IOException{
  byte[] p=transact(0x0110,0x81,9,0x7e,0x58,255);
  if(p.length<4||u(p[0])!=0x90||u(p[1])!=0x50||u(p[p.length-1])!=255)throw new IOException("Nom NDI non disponible");
  try{String name=java.nio.charset.StandardCharsets.UTF_8.newDecoder().decode(java.nio.ByteBuffer.wrap(p,2,p.length-3)).toString().trim();if(name.isEmpty()||name.getBytes(java.nio.charset.StandardCharsets.UTF_8).length>112)throw new IOException("Nom NDI invalide");return name;}
  catch(java.nio.charset.CharacterCodingException e){throw new IOException("Nom NDI UTF-8 invalide",e);}
 }
 // SoundLive camera options, protocol version 1 (0x59).
 int[] cameraOptions()throws IOException{
  byte[] p=transactWithTimeout(0x0110,6000,0x81,9,0x7e,0x59,255);
  if(p.length!=15||u(p[1])!=0x50||u(p[2])!=1)throw new IOException("Options caméra non compatibles");
  int[] a=new int[11];for(int i=0;i<11;i++)a[i]=u(p[i+3]);
  if(a[0]>1||a[1]>1||a[2]>3||a[3]>3||a[4]>2||a[5]>1||a[6]>1)throw new IOException("Options caméra invalides");
  for(int i=7;i<11;i++)if(a[i]>15)throw new IOException("Modes vidéo invalides");
  return a;
 }
 int overlayFlags()throws IOException{
  byte[] p=transact(0x0110,0x81,9,0x7e,0x59,7,255);
  if(p.length!=4||u(p[2])>3)throw new IOException("Overlays non compatibles");return u(p[2]);
 }
 int[] cameraOptionsWithOverlays()throws IOException{
  int[] a=java.util.Arrays.copyOf(cameraOptions(),12);a[11]=-1;
  try{int flags=overlayFlags();a[1]=flags&1;a[11]=(flags>>1)&1;}catch(IOException ignored){}
  return a;
 }
 static int readOverlayFlags(String ip){
  try(ViscaClient probe=new ViscaClient(ip,52381)){
   probe.sequence=java.util.concurrent.ThreadLocalRandom.current().nextInt(0x10000000,0x70000000);
   try{return probe.overlayFlags();}catch(IOException ignored){return probe.cameraOptions()[1];}
  }catch(Exception e){return -1;}
 }
 void setCameraOption(int id,int value,int extra)throws IOException{
  if(id==3)transactWithTimeout(0x0100,8000,0x81,1,0x7e,0x59,id,value,extra,255);
  else transactWithTimeout(0x0100,8000,0x81,1,0x7e,0x59,id,value,255);
 }
 int streamingState()throws IOException{
  byte[] p=transact(0x0110,0x81,9,0x7e,0x56,255);
  if(p.length!=4||u(p[2])>1)throw new IOException("État de diffusion invalide");return u(p[2]);
 }
 void setStreaming(boolean start)throws IOException{transactWithTimeout(0x0100,8000,0x81,1,0x7e,0x56,start?1:0,255);}
 static int readStreamState(String ip){
  try(ViscaClient probe=new ViscaClient(ip,52381)){probe.sequence=java.util.concurrent.ThreadLocalRandom.current().nextInt(0x10000000,0x70000000);return probe.streamingState();}
  catch(Exception e){return -1;}
 }
 static String readStreamName(String ip){
  try(ViscaClient probe=new ViscaClient(ip,52381)){
   probe.sequence=java.util.concurrent.ThreadLocalRandom.current().nextInt(0x10000000,0x70000000);
   return probe.streamName();
  }catch(Exception e){return "";}
 }
 void renameStream(String name)throws IOException{
  byte[] bytes=name.trim().getBytes(java.nio.charset.StandardCharsets.UTF_8);
  if(bytes.length<1||bytes.length>64)throw new IOException("Nom du flux : 1 à 64 octets UTF-8");
  int[] p=new int[bytes.length+5];p[0]=0x81;p[1]=1;p[2]=0x7e;p[3]=0x57;
  for(int i=0;i<bytes.length;i++)p[4+i]=bytes[i]&255;p[p.length-1]=255;command(p);
 }
 void presetSpeed(int pan,int tilt)throws IOException{command(0x81,1,0x7e,0x55,pan,tilt,255);}
 // Ask for P1–P12 first. Older cameras reject the optional extra parameter,
 // so keep the original mask inquiry as fallback and expose their capacity.
 int[] presetState()throws IOException{
  try{
   byte[] p=transactWithTimeout(0x0110,1000,0x81,9,0x7e,0x51,12,255);
   if(p.length==6&&u(p[2])<=15&&u(p[3])<=15&&u(p[4])<=15)return new int[]{(u(p[2])<<8)|(u(p[3])<<4)|u(p[4]),12};
  }catch(IOException ignored){}
  return new int[]{presetMask(),8};
 }
 int presetMask()throws IOException{
  byte[] p=transact(0x0110,0x81,9,0x7e,0x51,255);
  if(p.length!=5||u(p[2])>15||u(p[3])>15)throw new IOException("État presets invalide");
  return (u(p[2])<<4)|u(p[3]);
 }
 static String readOpticsStatus(String ip)throws IOException{
  try(ViscaClient probe=new ViscaClient(ip,52381)){
   probe.sequence=java.util.concurrent.ThreadLocalRandom.current().nextInt(0x10000000,0x70000000);
   byte[] p=probe.transact(0x0110,0x81,9,0x7e,0x5b,255);
   String status=new String(p,2,p.length-3,java.nio.charset.StandardCharsets.US_ASCII);
   if(!status.startsWith("OPTICS "))throw new IOException("Télémétrie optique invalide");return status;
  }
 }
 static String readMotorStatus(String ip)throws IOException{
  try(ViscaClient probe=new ViscaClient(ip,52381)){
   probe.sequence=java.util.concurrent.ThreadLocalRandom.current().nextInt(0x10000000,0x70000000);
   byte[] p=probe.transact(0x0110,0x81,9,0x7e,0x5a,255);
   String status=new String(p,2,p.length-3,java.nio.charset.StandardCharsets.US_ASCII);
   if(!status.startsWith("STATUS "))throw new IOException("Télémétrie invalide");return status;
  }
 }
 // The VISCA link keeps the existing optical origin. The PTZ controller uses the platform opening.
 static int[] readTelemetry(String ip){try(ViscaClient probe=new ViscaClient(ip,52381)){probe.sequence=java.util.concurrent.ThreadLocalRandom.current().nextInt(0x10000000,0x70000000);return probe.telemetry();}catch(Exception e){return null;}}
 int[] telemetry()throws IOException{byte[] p=transact(0x0110,0x81,9,0x7e,0x62,255);if(p.length!=44||u(p[2])!=1)throw new IOException("Télémétrie indisponible");int[] values=new int[5];for(int i=0;i<5;i++)values[i]=imageInt(p,3+8*i);return values;}
 static int readAgentState(String ip){try(ViscaClient probe=new ViscaClient(ip,52381)){probe.sequence=java.util.concurrent.ThreadLocalRandom.current().nextInt(0x10000000,0x70000000);byte[] p=probe.transact(0x0110,0x81,9,0x7e,0x5c,255);return p.length==4?(p[2]&255):-1;}catch(Exception e){return -1;}}
 static final int LEGACY_TILT_ZERO_DEGREES = 10;
 private static final int TILT_OFFSET_UNITS = LEGACY_TILT_ZERO_DEGREES * 16;
 private static final int MAX_OPENING_UNITS = 60 * 16;

 int[] position()throws IOException{
  byte[] p=transact(0x0110,0x81,9,6,0x12,255);
  if(p.length!=11)throw new IOException("Position invalide");
  int[] v=new int[2];for(int j=0;j<2;j++){int n=0;for(int i=0;i<4;i++){int b=u(p[2+j*4+i]);if(b>15)throw new IOException("Position invalide");n=(n<<4)|b;}v[j]=(short)n;}
  v[1] += TILT_OFFSET_UNITS;
  if(v[1]<0||v[1]>MAX_OPENING_UNITS)throw new IOException("Ouverture du plateau invalide");
  return v;
 }
 void absolute(int pan,int opening,int ps,int ts)throws IOException{
  if(opening<0||opening>MAX_OPENING_UNITS)throw new IOException("Ouverture du plateau hors limites");
  int tilt=opening-TILT_OFFSET_UNITS;
  command(0x81,1,6,2,ps,ts,(pan>>12)&15,(pan>>8)&15,(pan>>4)&15,pan&15,(tilt>>12)&15,(tilt>>8)&15,(tilt>>4)&15,tilt&15,255);
 }
 void drive(int x,int y,int ps,int ts)throws IOException{command(0x81,1,6,1,ps,ts,x<0?1:x>0?2:3,y>0?1:y<0?2:3,255);}
 public void close(){socket.close();}
}
