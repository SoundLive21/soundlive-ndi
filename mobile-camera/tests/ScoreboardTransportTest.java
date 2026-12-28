package fr.soundlive.ptz;

import java.lang.reflect.*;
import java.net.*;
import java.util.Arrays;

/** Tests actual private VISCA server/client on a local private address. */
public final class ScoreboardTransportTest {
 public static void main(String[] args)throws Exception{
  InetAddress local=null;
  for(NetworkInterface nic:java.util.Collections.list(NetworkInterface.getNetworkInterfaces()))
   for(InetAddress addr:java.util.Collections.list(nic.getInetAddresses()))
    if(addr instanceof Inet4Address && addr.isSiteLocalAddress()&&!addr.isLoopbackAddress())local=addr;
  boolean loopback=local==null;
  if(loopback)local=InetAddress.getByName("127.0.0.1");
  Class<?> serverClass=Class.forName("fr.soundlive.camera.ViscaServer");
  Class<?> controlClass=Class.forName("fr.soundlive.camera.ViscaServer$Control");
  byte[][] state={new byte[71]};state[0][0]=1;
  boolean[] detailed={true},acceptWrite={true},ignoreWrite={false};int[] writes={0},activity={0},screen={0},selection={0,0},dockState={4,271,0,0,0};boolean[] denyScreen={false},ignoreScreen={false};
  Object control=java.lang.reflect.Proxy.newProxyInstance(controlClass.getClassLoader(),new Class<?>[]{controlClass},(proxy,method,params)->{
   switch(method.getName()){
    case "telemetry":return new int[]{3,75,1,365,7200};
    case "scoreboardConfig":return state[0];
    case "scoreboardSet":writes[0]++;if(!acceptWrite[0])return false;if(!ignoreWrite[0])state[0]=((byte[])params[0]).clone();return true;
    case "scoreboardActivity":return activity[0];
    case "presetOptions":return new int[]{15,selection[0],selection[1],selection[0]==0?0:3};
    case "savePresetOptions":selection[0]=(Integer)params[1];selection[1]=(Integer)params[2];return true;
    case "editPresetSpeed":if((selection[0]&1)==0)return false;selection[0]|=8;selection[1]=(Integer)params[1];return true;
    case "remoteDockState":return dockState.clone();
    case "remoteDockCommand":{int operation=(Integer)params[0],device=(Integer)params[1],token=(Integer)params[2];if(operation==2&&device!=dockState[1])return false;dockState[0]=operation==2?5:4;dockState[2]=token;dockState[3]=2;return true;}
    case "screenState":return screen[0];
    case "setScreenBlanked":if(denyScreen[0])return false;if(!ignoreScreen[0])screen[0]=(Boolean)params[0]?1:0;return true;
    case "scoreboardValues":return state[0].length==448?new int[]{23,19,1245,-1,158,31,-1,200,0,45}:new int[]{23,19,1245,-1};
    case "scoreboardPreview":{int[] snapshot=new int[15+768];snapshot[0]=1;snapshot[9]=-1;snapshot[12]=108;snapshot[15]=240;return snapshot;}
    case "scoreboardPreviewDetail":{if(!detailed[0])return null;int[] snapshot=new int[18];snapshot[0]=1;snapshot[9]=-1;snapshot[12]=108;snapshot[15]=65;snapshot[16]=49;snapshot[17]=42;return snapshot;}
    case "scoreboardPreviewDetailPage":{int token=(Integer)params[0],offset=(Integer)params[1];if(token!=42||offset<0||offset>=65*49)return null;byte[] page=new byte[Math.min(1024,65*49-offset)];for(int i=0;i<page.length;i++)page[i]=(byte)(offset+i);return page;}
    case "stop":return null;
    default:throw new UnsupportedOperationException(method.getName());
   }
  });
  Method addresses=serverClass.getDeclaredMethod("controllerAddresses",String.class);addresses.setAccessible(true);
  if(((java.util.Set<?>)addresses.invoke(null,"10.10.2.39, 10.10.2.161")).size()!=2)throw new AssertionError("two authorized controllers");
  try{addresses.invoke(null,"10.10.2.39,8.8.8.8");throw new AssertionError("public controller allowed");}catch(InvocationTargetException expected){if(!(expected.getCause() instanceof java.io.IOException))throw expected;}
  Constructor<?> ctor=serverClass.getDeclaredConstructor(InetAddress.class,java.util.Set.class,controlClass);ctor.setAccessible(true);
  // The public camera address constructor still enforces the private network
  // allowlist. On an isolated runner use the private transport constructor.
  Constructor<ViscaClient> transport=ViscaClient.class.getDeclaredConstructor(InetAddress.class,int.class);transport.setAccessible(true);
  try(AutoCloseable server=(AutoCloseable)ctor.newInstance(local,java.util.Collections.singleton(local),control);ViscaClient client=loopback?transport.newInstance(local,52381):ViscaClient.scoreboardPeer(local.getHostAddress())){
   if(!Arrays.equals(client.telemetry(),new int[]{3,75,1,365,7200}))throw new AssertionError("telemetry");
   // Two independent consoles can reuse the same sequence number; one must
   // never receive a response cached for the other socket.
   try(ViscaClient one=transport.newInstance(local,52381);ViscaClient two=transport.newInstance(local,52381)){
    if(!Arrays.equals(one.telemetry(),new int[]{3,75,1,365,7200})||two.scoreboardConfig().length!=71)throw new AssertionError("sequence cache shared between controllers");
   }
   byte[] cfg=client.scoreboardConfig();if(cfg.length!=71||cfg[0]!=1)throw new AssertionError("config");
   if(!Arrays.equals(client.remoteDockState(),new int[]{4,271,0,0,0}))throw new AssertionError("dock state");
   client.remoteDockCommand(1,-1,1234567);if(!Arrays.equals(client.remoteDockState(),new int[]{4,271,1234567,2,0}))throw new AssertionError("dock reconnect result");
   try{client.remoteDockCommand(2,272,1234568);throw new AssertionError("wrong USB device");}catch(java.io.IOException expected){}
   try{client.remoteDockCommand(0,271,1234568);throw new AssertionError("invalid dock op");}catch(java.io.IOException expected){}
   try{client.remoteDockCommand(2,271,0);throw new AssertionError("invalid dock token");}catch(java.io.IOException expected){}
   client.remoteDockCommand(2,271,1234569);if(!Arrays.equals(client.remoteDockState(),new int[]{5,271,1234569,2,0}))throw new AssertionError("dock arm result");
   if(client.presetOptions(0)[0]!=15)throw new AssertionError("preset capabilities");
   client.savePresetOptions(0,4,0);if(client.presetOptions(0)[1]!=4)throw new AssertionError("focus-only preset");
   try{client.savePresetOptions(0,8,50);throw new AssertionError("speed without motors");}catch(java.io.IOException expected){}
   try{client.savePresetOptions(0,16,0);throw new AssertionError("invalid options");}catch(java.io.IOException expected){}
   client.savePresetOptions(0,15,30);if(!Arrays.equals(client.presetOptions(0),new int[]{15,15,30,3}))throw new AssertionError("all preset options");
   client.editPresetSpeed(0,100);if(client.presetOptions(0)[2]!=100)throw new AssertionError("speed edit");
   if(client.screenState()!=0||client.setScreenBlanked(true)!=1||client.setScreenBlanked(true)!=1||client.setScreenBlanked(false)!=0)throw new AssertionError("screen blackout round trip");
   try{client.command(0x81,1,0x7e,0x64,2,255);throw new AssertionError("invalid screen command");}catch(java.io.IOException expected){}
   denyScreen[0]=true;
   try{client.setScreenBlanked(true);throw new AssertionError("rejected screen command");}catch(java.io.IOException expected){}
   denyScreen[0]=false;ignoreScreen[0]=true;
   try{client.setScreenBlanked(true);throw new AssertionError("unconfirmed screen state");}catch(java.io.IOException expected){}
   ignoreScreen[0]=false;screen[0]=-1;
   try{client.screenState();throw new AssertionError("unsupported screen state");}catch(java.io.IOException expected){}
   screen[0]=0;
   if(client.scoreboardEnabled()!=0)throw new AssertionError("initial status");
   for(int a=0;a<=3;a++){activity[0]=a;if(client.scoreboardActivity()!=a)throw new AssertionError("adaptive activity "+a);}
   activity[0]=-1;
   try{client.scoreboardActivity();throw new AssertionError("unsupported activity");}catch(java.io.IOException expected){}
   if(client.scoreboardEnabled()!=0)throw new AssertionError("legacy status fallback");
   activity[0]=0;
   try{client.setScoreboardEnabled(true);throw new AssertionError("activation without any zone");}catch(java.io.IOException expected){}
   if(writes[0]!=0)throw new AssertionError("invalid activation must not write");
   // A saved zone with orientation and custom threshold/engine.
   cfg[2]=2;cfg[3+7]=6;cfg[3+10]=4;cfg[3+12]=2;cfg[3+13]=6;cfg[3+14]=4;cfg[3+16]=4;client.scoreboardSet(cfg);
   if(!Arrays.equals(client.scoreboardConfig(),cfg))throw new AssertionError("write/read");
   if(client.setScoreboardEnabled(true)!=1||client.scoreboardEnabled()!=1)throw new AssertionError("enable");
   cfg[1]=1;if(!Arrays.equals(client.scoreboardConfig(),cfg))throw new AssertionError("enable must preserve zones");
   int count=writes[0];if(client.setScoreboardEnabled(true)!=1||writes[0]!=count)throw new AssertionError("no redundant config write");
   if(client.setScoreboardEnabled(false)!=0||client.scoreboardEnabled()!=0)throw new AssertionError("disable");
   cfg[1]=0;if(!Arrays.equals(client.scoreboardConfig(),cfg))throw new AssertionError("disable must preserve zones");
   acceptWrite[0]=false;
   try{client.setScoreboardEnabled(true);throw new AssertionError("reject camera error");}catch(java.io.IOException expected){}
   acceptWrite[0]=true;ignoreWrite[0]=true;
   try{client.setScoreboardEnabled(true);throw new AssertionError("reject unconfirmed change");}catch(java.io.IOException expected){}
   ignoreWrite[0]=false;
   if(client.scoreboardEnabled()!=0)throw new AssertionError("state after refused changes");
   byte[] extended=Arrays.copyOf(cfg,196);extended[0]=2;
   int[][] corners={{100,100,900,175,800,900,200,825},{100,100,350,120,330,450,125,430}};
   for(int block=0;block<2;block++){int a=71+25*block;extended[a]=1;
    for(int i=0;i<8;i++){int v=corners[block][i];extended[a+1+3*i]=(byte)(v>>8);extended[a+2+3*i]=(byte)((v>>4)&15);extended[a+3+3*i]=(byte)(v&15);}
   }
   client.scoreboardSet(extended);if(!Arrays.equals(client.scoreboardConfig(),extended))throw new AssertionError("V2 roundtrip");
   if(client.setScoreboardEnabled(true)!=1)throw new AssertionError("V2 enable");
   extended[1]=1;if(!Arrays.equals(client.scoreboardConfig(),extended))throw new AssertionError("V2 toggling preserves perspective");
   if(client.setScoreboardEnabled(false)!=0)throw new AssertionError("V2 disable");
   extended[1]=0;if(!Arrays.equals(client.scoreboardConfig(),extended))throw new AssertionError("V2 disabling preserves perspective");
   byte[] v3=Arrays.copyOf(extended,448);v3[0]=3;v3[196+12]=3;
   client.scoreboardSet(v3);if(!Arrays.equals(client.scoreboardConfig(),v3))throw new AssertionError("V3 roundtrip");
   if(client.scoreboardValues()[4]!=158||client.scoreboardValues()[9]!=45)throw new AssertionError("V3 values");
   client.scoreboardSet(cfg);if(!Arrays.equals(client.scoreboardConfig(),cfg))throw new AssertionError("legacy roundtrip");
   if(!Arrays.equals(client.scoreboardValues(),new int[]{23,19,1245,-1}))throw new AssertionError("read");
   ViscaClient.ScorePreview preview=client.scoreboardPreview(0);
   if(!preview.detailed||preview.width!=65||preview.height!=49||preview.info[9]!=-1||preview.info[12]!=108||preview.pixels.length!=65*49)throw new AssertionError("detail metadata");
   for(int i=0;i<preview.pixels.length;i++)if(preview.pixels[i]!=(i&255))throw new AssertionError("detail page "+i);
   detailed[0]=false;preview=client.scoreboardPreview(0);
   if(preview.detailed||preview.width!=32||preview.height!=24||preview.info.length!=15||preview.info[9]!=-1||preview.info[12]!=108||preview.pixels.length!=768||preview.pixels[0]!=255)throw new AssertionError("diagnostic");
   System.out.println("VISCA scoreboard, screen blackout, presets and dock recovery OK");
  }
 }
}
