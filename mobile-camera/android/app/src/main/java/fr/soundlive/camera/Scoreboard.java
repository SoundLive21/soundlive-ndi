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
 static native int[] values();
 static native void clear();
 private static native void frame(ByteBuffer y,ByteBuffer u,ByteBuffer v,int w,int h,int yr,int yp,int ur,int up,int vr,int vp,int fmt,int rot);
 static void restore(SharedPreferences prefs){
  try{String stored=prefs.getString("scoreboardV1","");if(!stored.isEmpty())configure(Base64.decode(stored,Base64.NO_WRAP));}catch(Exception ignored){}
 }
 static boolean save(SharedPreferences prefs,byte[] cfg){
  if(!configure(cfg))return false;
  prefs.edit().putString("scoreboardV1",Base64.encodeToString(cfg,Base64.NO_WRAP)).apply();return true;
 }
 static void analyze(ImageProxy img){
  if(!enabled())return;
  ImageProxy.PlaneProxy[] a=img.getPlanes();int w=img.getWidth(),h=img.getHeight(),rot=img.getImageInfo().getRotationDegrees();
  if(a.length>=3)frame(a[0].getBuffer().slice(),a[1].getBuffer().slice(),a[2].getBuffer().slice(),w,h,a[0].getRowStride(),a[0].getPixelStride(),a[1].getRowStride(),a[1].getPixelStride(),a[2].getRowStride(),a[2].getPixelStride(),3,rot);
  else if(a.length==1)frame(a[0].getBuffer().slice(),null,null,w,h,a[0].getRowStride(),a[0].getPixelStride(),0,0,0,0,0,rot);
 }
 static JSONObject report()throws org.json.JSONException{
  JSONObject o=new JSONObject();o.put("enabled",enabled());int[] v=values();
  String[] keys={"home","away","clock","period"};
  for(int i=0;i<keys.length;i++)o.put(keys[i],v[i]<0?JSONObject.NULL:v[i]);
  return o;
 }
}
