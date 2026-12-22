package fr.soundlive.camera;

import android.content.SharedPreferences;
import android.util.Base64;
import androidx.camera.core.ImageProxy;
import java.nio.ByteBuffer;
import org.json.JSONObject;

/** Recognition is intentionally independent of the NDI sender. */
final class Scoreboard {
 static native boolean configure(byte[] config);
 static native byte[] config();
 static native boolean enabled();
 static native int activity();
 static native int intervalMs();
 static native int[] values();
 static native void clear();
 private static native int[] diagnostics();
 static native int[] preview(int slot);
 static native int[] previewDetail(int slot);
 static native byte[] previewDetailPage(int token,int offset);
 private static final java.util.concurrent.atomic.AtomicLong analyzedFrames=new java.util.concurrent.atomic.AtomicLong();
 private static long lastLog;
 private static final java.util.concurrent.atomic.AtomicBoolean logPending=new java.util.concurrent.atomic.AtomicBoolean();
 private static final java.util.concurrent.ExecutorService logWorker=java.util.concurrent.Executors.newSingleThreadExecutor(r->{Thread t=new Thread(r,"SoundLiveOCR-log");t.setDaemon(true);return t;});
 static void logDiagnostic(){
  if(!enabled())return;
  long now=android.os.SystemClock.elapsedRealtime();
  if(now-lastLog<1500)return;lastLog=now;
  if(!logPending.compareAndSet(false,true))return;
  logWorker.execute(()->{try{
  int[] d=diagnostics();
  if(d==null||d.length<17)return;
  android.util.Log.i("SoundLiveOCR","activité="+activity()+" intervalle="+intervalMs()+"ms capture="+analyzedFrames.get()+" native="+d[0]+" image="+d[1]+"x"+d[2]+" rotation="+d[3]+" status="+d[4]+" candidats="+java.util.Arrays.toString(java.util.Arrays.copyOfRange(d,5,9))+" seuils="+java.util.Arrays.toString(java.util.Arrays.copyOfRange(d,9,13))+" modes="+java.util.Arrays.toString(java.util.Arrays.copyOfRange(d,13,17))+" valeurs="+java.util.Arrays.toString(values()));
  }finally{logPending.set(false);}});
 }
 private static native void frame(ByteBuffer y,ByteBuffer u,ByteBuffer v,int w,int h,int yr,int yp,int ur,int up,int vr,int vp,int fmt,int rot);
 static synchronized void restore(SharedPreferences prefs){
  // One-time reactivation after the NDI diagnostics. Later local/PTZ stops
  // remain persistent, and the native validator rejects activation without zones.
  boolean reactivate=!prefs.getBoolean("scoreboardReenabledV1",false);
  try{
   String stored=prefs.getString("scoreboardV1","");
   if(!stored.isEmpty()&&configure(upgrade(Base64.decode(stored,Base64.NO_WRAP)))&&reactivate&&!enabled()){
    setEnabled(prefs,true);
   }
  }catch(Exception ignored){}
  if(reactivate)prefs.edit().putBoolean("scoreboardReenabledV1",true).apply();
 }
 private static byte[] upgrade(byte[] cfg){
  if((cfg.length==71&&cfg[0]==1)||(cfg.length==196&&cfg[0]==2)){cfg=java.util.Arrays.copyOf(cfg,448);cfg[0]=3;}
  return cfg;
 }
 static synchronized boolean save(SharedPreferences prefs,byte[] cfg){
  if(!configure(cfg))return false;
  prefs.edit().putString("scoreboardV1",Base64.encodeToString(cfg,Base64.NO_WRAP)).apply();return true;
 }
 /** Toggle only the enabled bit; keep all remotely configured zones. */
 static synchronized boolean setEnabled(SharedPreferences prefs,boolean on){
  byte[] cfg=config();
  if(cfg==null||!((cfg.length==71&&cfg[0]==1)||(cfg.length==196&&cfg[0]==2)||(cfg.length==448&&cfg[0]==3)))return false;
  byte wanted=(byte)(on?1:0);
  if(cfg[1]==wanted)return true;
  cfg[1]=wanted;
  return save(prefs,cfg);
 }
 static void analyze(ImageProxy img){
  if(!enabled())return;
  analyzedFrames.incrementAndGet();
  ImageProxy.PlaneProxy[] a=img.getPlanes();int w=img.getWidth(),h=img.getHeight(),rot=img.getImageInfo().getRotationDegrees();
  if(a.length>=3)frame(a[0].getBuffer().slice(),a[1].getBuffer().slice(),a[2].getBuffer().slice(),w,h,a[0].getRowStride(),a[0].getPixelStride(),a[1].getRowStride(),a[1].getPixelStride(),a[2].getRowStride(),a[2].getPixelStride(),3,rot);
  else if(a.length==1)frame(a[0].getBuffer().slice(),null,null,w,h,a[0].getRowStride(),a[0].getPixelStride(),0,0,0,0,0,rot);
 }
 static JSONObject report()throws org.json.JSONException{
  JSONObject o=new JSONObject();o.put("enabled",enabled());int[] v=values();
  String[] keys={"home","away","clock","period","penalty_home_1","penalty_home_2","penalty_home_3","penalty_away_1","penalty_away_2","penalty_away_3"};
  for(int i=0;i<keys.length;i++)o.put(keys[i],v[i]<0?JSONObject.NULL:v[i]);
  return o;
 }
}
