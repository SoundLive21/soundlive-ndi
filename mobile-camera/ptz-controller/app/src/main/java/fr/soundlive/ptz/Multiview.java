package fr.soundlive.ptz;

import android.app.Presentation;
import android.content.Context;
import android.graphics.Color;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.*;
import android.widget.*;
import java.util.ArrayList;
import java.util.Objects;

/** Separate HDMI display. All view and native handle lifecycle changes run on main. */
final class Multiview extends Presentation {
 private final Handler ui=new Handler(Looper.getMainLooper());
 private final String[] ips=new String[8],names=new String[8],sources=new String[8];
 private final ArrayList<Tile> tiles=new ArrayList<>();
 private LinearLayout root,strip;
 private Tile main;
 private TextView heading;
 private int selected=-1;
 private boolean ended;
 private final Runnable tick=new Runnable(){public void run(){if(ended)return;for(Tile t:tiles)t.update();ui.postDelayed(this,500);}};
 Multiview(Context context,Display display){super(context,display);java.util.Arrays.fill(ips,"");java.util.Arrays.fill(names,"");java.util.Arrays.fill(sources,"");}
 private int dp(float n){return Math.round(n*getContext().getResources().getDisplayMetrics().density);}
 @Override protected void onCreate(Bundle b){
  super.onCreate(b);
  getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
  getWindow().getDecorView().setSystemUiVisibility(5894);
  root=new LinearLayout(getContext());root.setOrientation(LinearLayout.VERTICAL);root.setBackgroundColor(0xff10151d);root.setPadding(dp(6),dp(4),dp(6),dp(4));
  heading=text("SoundLive | MULTIVIEW",18);root.addView(heading,new LinearLayout.LayoutParams(-1,dp(30)));
  main=new Tile(true);tiles.add(main);root.addView(main,new LinearLayout.LayoutParams(-1,0,3));
  strip=new LinearLayout(getContext());strip.setOrientation(LinearLayout.HORIZONTAL);strip.setGravity(Gravity.LEFT|Gravity.TOP);strip.setLayoutDirection(View.LAYOUT_DIRECTION_LTR);root.addView(strip,new LinearLayout.LayoutParams(-1,0,1f));
  setContentView(root);rebuild();ui.post(tick);
 }
 private TextView text(String value,int size){TextView t=new TextView(getContext());t.setText(value);t.setTextColor(Color.WHITE);t.setTextSize(size);t.setGravity(Gravity.CENTER);t.setSingleLine(true);t.setEllipsize(android.text.TextUtils.TruncateAt.END);return t;}
 void configure(String[] addresses,String[] labels,String[] ndiNames,int active){
  boolean changed=!java.util.Arrays.equals(ips,addresses)||!java.util.Arrays.equals(names,labels)||!java.util.Arrays.equals(sources,ndiNames);
  System.arraycopy(addresses,0,ips,0,8);System.arraycopy(labels,0,names,0,8);System.arraycopy(ndiNames,0,sources,0,8);
  int previous=selected;selected=active;
  if(root!=null){if(changed)rebuild();else if(previous!=active)select();}
 }
 private void rebuild(){
  for(int i=tiles.size()-1;i>=1;i--){tiles.remove(i).release();}
  strip.removeAllViews();
  for(int i=0;i<8;i++){
   Tile t=new Tile(false);tiles.add(t);
   LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(0,-1,1);
   p.setMargins(0,dp(3),i==7?0:dp(4),0);
   strip.addView(t,p);t.assign(i);
  }
  strip.setVisibility(View.VISIBLE);select();
 }
 private void select(){
  main.assign(selected);
  int count=0;for(int i=0;i<8;i++)if(!ips[i].isEmpty())count++;
  heading.setText("SoundLive | MULTIVIEW   •   "+count+" caméra(s) configurée(s)");
  for(Tile t:tiles)t.update();
 }
 @Override protected void onStop(){ended=true;ui.removeCallbacks(tick);for(Tile t:tiles)t.release();super.onStop();}
 private final class Tile extends LinearLayout implements SurfaceHolder.Callback{
  final boolean high;final SurfaceView video;final TextView caption;final FrameLayout frame;TextView statsPanel,placeholder;
  long handle=0;int slot=-1;String address="",source="";boolean valid;double aspect=16.0/9.0;
  Tile(boolean high){
   super(Multiview.this.getContext());this.high=high;setOrientation(VERTICAL);setPadding(dp(2),dp(2),dp(2),dp(2));setBackgroundColor(0xff394b61);
   frame=new FrameLayout(getContext());frame.setBackgroundColor(Color.BLACK);addView(frame,new LinearLayout.LayoutParams(-1,0,1));
   video=new SurfaceView(getContext());frame.addView(video,new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER));video.getHolder().addCallback(this);
   if(!high){
    placeholder=new TextView(getContext());placeholder.setTextColor(0xff9caab9);placeholder.setTextSize(12);placeholder.setGravity(Gravity.CENTER);placeholder.setText("Disponible");placeholder.setBackgroundColor(0xff19232f);frame.addView(placeholder,new FrameLayout.LayoutParams(-1,-1));placeholder.setVisibility(View.GONE);
   }
   if(high){
    statsPanel=new TextView(getContext());statsPanel.setTextColor(Color.WHITE);statsPanel.setTextSize(14);statsPanel.setGravity(Gravity.TOP|Gravity.LEFT);statsPanel.setPadding(dp(12),dp(10),dp(8),dp(6));statsPanel.setBackgroundColor(0xff19232f);statsPanel.setVisibility(View.GONE);
    frame.addView(statsPanel,new FrameLayout.LayoutParams(dp(160),-1,Gravity.RIGHT));
   }
   frame.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob)->fit());
   caption=text("",high?16:12);addView(caption,new LinearLayout.LayoutParams(-1,dp(high?28:22)));
  }
  void fit(){int w=frame.getWidth(),h=frame.getHeight();if(w<=0||h<=0)return;int vw=Math.max(1,Math.min(w,(int)Math.round(h*aspect))),vh=Math.max(1,Math.min(h,(int)Math.round(w/aspect)));
   boolean showStats=high&&w-vw>=dp(145);
   if(high){statsPanel.setVisibility(showStats?View.VISIBLE:View.GONE);if(showStats){FrameLayout.LayoutParams sp=(FrameLayout.LayoutParams)statsPanel.getLayoutParams();if(sp.width!=w-vw){sp.width=w-vw;statsPanel.setLayoutParams(sp);}}}
   FrameLayout.LayoutParams p=(FrameLayout.LayoutParams)video.getLayoutParams();int gravity=showStats?Gravity.LEFT|Gravity.CENTER_VERTICAL:Gravity.CENTER;if(p.width!=vw||p.height!=vh||p.gravity!=gravity){p.width=vw;p.height=vh;p.gravity=gravity;video.setLayoutParams(p);}if(handle!=0)NdiReceiver.viewport(handle,vw,vh);}
  void assign(int i){
   String ip=i>=0&&i<8?ips[i]:"",n=i>=0&&i<8?sources[i]:"";
   if(slot==i&&Objects.equals(address,ip)&&Objects.equals(source,n)){update();return;}
   release();aspect=16.0/9.0;slot=i;address=ip;source=n;fit();start();update();
  }
  void start(){if(!ended&&valid&&handle==0&&!address.isEmpty()&&NdiReceiver.AVAILABLE){handle=NdiReceiver.open(video.getHolder().getSurface(),address,source,high);fit();}}
  void release(){if(handle!=0){NdiReceiver.close(handle);handle=0;}}
  void update(){
   boolean active=slot>=0&&slot==selected;
   setBackgroundColor(active?0xffb72834:0xff394b61);
   int state=handle==0?0:NdiReceiver.status(handle);
   if(handle!=0){long dim=NdiReceiver.dimensions(handle);int w=(int)(dim>>>32),h=(int)dim;if(w>0&&h>0){double next=(double)w/h;if(Math.abs(next-aspect)>0.001){aspect=next;fit();}}}
   boolean empty=slot>=0&&address.isEmpty();
   String label=slot<0?"Sélectionner une caméra":(empty||names[slot].isEmpty()?"Caméra "+(slot+1):names[slot]);
   if(!high){placeholder.setVisibility(empty?View.VISIBLE:View.GONE);video.setVisibility(empty?View.INVISIBLE:View.VISIBLE);if(empty)setBackgroundColor(0xff303a47);}

   String info=slot<0||empty?"":!NdiReceiver.AVAILABLE?" • SDK indisponible":state==1?(high?" • HD":" • LOW"):state==-2?" • Plusieurs sources : préciser le nom NDI":state==-1?" • Erreur NDI":" • Recherche du flux";
   caption.setText(label+info);
   if(high&&statsPanel!=null){
    String stats="INFORMATIONS NDI\n\n"+label+"\n"+address+"\n\n"+(state==1?"Signal actif":"Signal indisponible");
    if(state==1&&handle!=0){
     long dim=NdiReceiver.dimensions(handle);int fw=(int)(dim>>>32),fh=(int)dim;long[] values=NdiReceiver.stats(handle);
     if(fw>0&&fh>0)stats+="\n\nRésolution reçue\n"+fw+" × "+fh+"\n"+(fw>=fh?"Paysage":"Portrait");
     if(values!=null&&values.length==4){
      stats+="\n\nFPS reçus / nominaux\n"+String.format(java.util.Locale.FRANCE,"%.1f / %.1f",values[0]/1000.0,values[1]/1000.0);
      stats+="\n\nDébit vidéo décodé\n"+String.format(java.util.Locale.FRANCE,"%.1f Mbit/s",values[2]/1000000.0);
      stats+="\n\nImages perdues (SDK)\n"+values[3];
     }
     stats+="\n\nQualité : NDI HD";
    }
    statsPanel.setText(stats);
   }
  }
  @Override public void surfaceCreated(SurfaceHolder h){valid=true;start();}
  @Override public void surfaceChanged(SurfaceHolder h,int format,int w,int height){}
  @Override public void surfaceDestroyed(SurfaceHolder h){valid=false;release();}
 }
}
