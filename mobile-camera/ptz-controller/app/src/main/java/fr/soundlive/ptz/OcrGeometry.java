package fr.soundlive.ptz;

import java.util.Arrays;

/** Config V2 geometry shared by profile editing and transport tests. */
final class OcrGeometry {
 static final int LEGACY=71,V2=196,V3=448,BOARD=71;
 static int count(byte[] c){return c!=null&&c.length==V3?10:4;}
 static int rect(int slot){return slot<4?3+17*slot:196+17*(slot-4);}
 static int block(int i){return i<5?BOARD+25*i:298+25*(i-5);}
 static byte[] upgrade(byte[] c){if(c.length==V3)return c;byte[] next=Arrays.copyOf(c,V3);next[0]=3;return next;}
 static int zone(int slot){return block(slot+1);}
 static boolean compatible(byte[] c){return c!=null&&((c.length==LEGACY&&c[0]==1)||(c.length==V2&&c[0]==2)||(c.length==V3&&c[0]==3));}
 static boolean enabled(byte[] c,int at){return c!=null&&at+25<=c.length&&at>=BOARD&&c[at]==1;}
 static int read(byte[] c,int at){return ((c[at]&15)<<8)|((c[at+1]&15)<<4)|(c[at+2]&15);}
 static void put(byte[] c,int at,int v){c[at]=(byte)(v>>8);c[at+1]=(byte)((v>>4)&15);c[at+2]=(byte)(v&15);}
 static float[] corners(byte[] c,int at){
  float[] p=new float[8];for(int i=0;i<8;i++)p[i]=read(c,at+1+i*3);return p;
 }
 static float[] rectangle(float l,float t,float r,float b){return new float[]{l,t,r,t,r,b,l,b};}
 static boolean valid(float[] p){
  if(p==null||p.length!=8)return false;
  for(float v:p)if(!Float.isFinite(v)||v<0||v>1000)return false;
  for(int i=0;i<4;i++){
   int a=i*2,b=((i+1)%4)*2,c=((i+2)%4)*2;
   double dx=p[b]-p[a],dy=p[b+1]-p[a+1];
   if(Math.hypot(dx,dy)<8||dx*(p[c+1]-p[b+1])-dy*(p[c]-p[b])<=10)return false;
  }
  double dx1=p[2]-p[4],dx2=p[6]-p[4],dx3=p[0]-p[2]+p[4]-p[6];
  double dy1=p[3]-p[5],dy2=p[7]-p[5],dy3=p[1]-p[3]+p[5]-p[7],det=dx1*dy2-dx2*dy1;
  if(Math.abs(det)<.01)return false;
  double g=(dx3*dy2-dx2*dy3)/det,h=(dx1*dy3-dx3*dy1)/det;
  return 1+g>=.02&&1+h>=.02&&1+g+h>=.02;
 }
 static float[] rounded(float[] p){float[] result=p.clone();for(int i=0;i<8;i++)result[i]=Math.round(result[i]);return result;}
 static byte[] write(byte[] original,int at,float[] p){
  p=rounded(p);if(!compatible(original)||!valid(p))throw new IllegalArgumentException("Quadrilatère invalide");
  byte[] c=Arrays.copyOf(original,original.length==V3?V3:V2);c[0]=(byte)(c.length==V3?3:2);c[at]=1;for(int i=0;i<8;i++)put(c,at+1+i*3,(int)p[i]);return c;
 }
 static byte[] clear(byte[] c,int at){
  if(at>=BOARD&&at+25<=c.length)Arrays.fill(c,at,at+25,(byte)0);return compact(c);
 }
 static byte[] compact(byte[] c){
  if(c.length!=V2)return c;
  for(int i=0;i<5;i++)if(c[BOARD+25*i]!=0)return c;
  byte[] legacy=Arrays.copyOf(c,LEGACY);legacy[0]=1;return legacy;
 }
 static boolean validConfig(byte[] c){
  if(!compatible(c))return false;
  if(c.length>=V2)for(int i=0;i<count(c)+1;i++){
   int at=block(i);if(c[at]!=0&&(c[at]!=1||!valid(corners(c,at))))return false;
  }
  return true;
 }
 // Inverse mapping uses exactly the same normalized coordinate system as the image.
 static float display(float point,float center,float extent,float zoom,float screenCenter){
  return screenCenter+(point-center)*extent*zoom/1000f;
 }
 static float normalized(float screen,float center,float extent,float zoom,float screenCenter){
  return center+(screen-screenCenter)*1000f/(extent*zoom);
 }
 static float clamp(float value,float min,float max){return Math.max(min,Math.min(max,value));}
 static float zoomCenter(float anchor,float screen,float extent,float zoom,float screenCenter){
  float edge=500f/zoom;
  return clamp(anchor-(screen-screenCenter)*1000f/(extent*zoom),edge,1000f-edge);
 }
 static float[] dimensions(float[] p,int w,int h){
  return new float[]{Math.max(1,(float)(distance(p,0,1,w,h)+distance(p,3,2,w,h))/2),Math.max(1,(float)(distance(p,0,3,w,h)+distance(p,1,2,w,h))/2)};
 }
 private static double distance(float[] p,int a,int b,int w,int h){return Math.hypot((p[2*a]-p[2*b])*w/1000.,(p[2*a+1]-p[2*b+1])*h/1000.);}
}
