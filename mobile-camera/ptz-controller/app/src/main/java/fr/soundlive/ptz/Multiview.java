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
 private final int[] tallyStates={-1,-1,-1,-1,-1,-1,-1,-1};
 void setTally(int slot,String address,int state){if(slot>=0&&slot<8&&ips[slot].equals(address)){tallyStates[slot]=state;if(tiles.size()>slot+1)tiles.get(slot+1).update();}}
 private boolean ended;
 private long networkTime=0;
 private long[] networkPrevious={-1,-1,-1,-1};
 private final String[] networkRates={"—","—","—","—"};
 private void sampleNetwork(){
  long now=android.os.SystemClock.elapsedRealtime();if(networkTime!=0&&now-networkTime<1000)return;
  int uid=android.os.Process.myUid();
  long[] current={android.net.TrafficStats.getUidRxBytes(uid),android.net.TrafficStats.getUidTxBytes(uid),android.net.TrafficStats.getTotalRxBytes(),android.net.TrafficStats.getTotalTxBytes()};
  for(int i=0;i<current.length;i++)networkRates[i]=networkTime>0&&networkPrevious[i]>=0&&current[i]>=networkPrevious[i]?String.format(java.util.Locale.FRANCE,"%.1f Mbit/s",(current[i]-networkPrevious[i])*0.008/(now-networkTime)):"—";
  networkPrevious=current;networkTime=now;
 }
 private final Runnable tick=new Runnable(){public void run(){if(ended)return;sampleNetwork();for(Tile t:tiles)t.update();ui.postDelayed(this,500);}};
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
  for(int i=0;i<8;i++)if(!Objects.equals(ips[i],addresses[i]))tallyStates[i]=-1;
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
  final boolean high;final SurfaceView video;final TextView caption;final FrameLayout frame;FrameLayout videoPanel;LinearLayout statsPanel;TextView placeholder,signal,identity,tallyLabel;TextView[] metrics;
  long handle=0;int slot=-1;String address="",source="";boolean valid;double aspect=16.0/9.0;
  Tile(boolean high){
   super(Multiview.this.getContext());this.high=high;setOrientation(VERTICAL);setPadding(dp(2),dp(2),dp(2),dp(2));setBackgroundColor(0xff394b61);
   frame=new FrameLayout(getContext());frame.setBackgroundColor(Color.BLACK);addView(frame,new LinearLayout.LayoutParams(-1,0,1));
   video=new SurfaceView(getContext());
   if(high){
    videoPanel=new FrameLayout(getContext());videoPanel.setBackground(outline(Color.BLACK));videoPanel.setPadding(dp(2),dp(2),dp(2),dp(2));
    frame.addView(videoPanel,new FrameLayout.LayoutParams(-1,-1,Gravity.LEFT));
    videoPanel.addView(video,new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER));
   }else frame.addView(video,new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER));
   video.getHolder().addCallback(this);
   if(!high){
    placeholder=new TextView(getContext());placeholder.setTextColor(0xff9caab9);placeholder.setTextSize(12);placeholder.setGravity(Gravity.CENTER);placeholder.setText("Disponible");placeholder.setBackgroundColor(0xff19232f);frame.addView(placeholder,new FrameLayout.LayoutParams(-1,-1));placeholder.setVisibility(View.GONE);
   }
   if(high){
    statsPanel=new LinearLayout(getContext());statsPanel.setOrientation(VERTICAL);statsPanel.setPadding(dp(10),dp(6),dp(10),dp(6));statsPanel.setBackground(outline(0xff19232f));
    TextView title=detail("INFORMATIONS NDI",15,Color.WHITE,true);statsPanel.addView(title,new LinearLayout.LayoutParams(-1,-2));
    identity=detail("",12,0xffaebdcc,false);statsPanel.addView(identity,new LinearLayout.LayoutParams(-1,-2));
    signal=detail("",14,0xff4ade80,true);statsPanel.addView(signal,new LinearLayout.LayoutParams(-1,-2));
    View line=new View(getContext());line.setBackgroundColor(0xff394b61);LinearLayout.LayoutParams lineParams=new LinearLayout.LayoutParams(-1,dp(1));lineParams.setMargins(0,dp(4),0,dp(4));statsPanel.addView(line,lineParams);
    String[] labels={"Résolution reçue","Orientation","FPS reçus / nominaux","Réception PTZ (tous flux)","Images perdues (SDK)","Qualité","Tablette RX (total)","Tablette TX (total)"};
    metrics=new TextView[labels.length];
    for(int i=0;i<labels.length;i++){
     LinearLayout item=new LinearLayout(getContext());item.setOrientation(VERTICAL);item.setGravity(Gravity.CENTER_VERTICAL);
     item.addView(detail(labels[i],10,0xff9caab9,false),new LinearLayout.LayoutParams(-1,-2));
     metrics[i]=detail("—",13,Color.WHITE,true);item.addView(metrics[i],new LinearLayout.LayoutParams(-1,-2));
     statsPanel.addView(item,new LinearLayout.LayoutParams(-1,0,1));
    }
    frame.addView(statsPanel,new FrameLayout.LayoutParams(dp(160),-1,Gravity.RIGHT));
   }
   frame.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob)->fit());
   caption=text("",high?16:12);addView(caption,new LinearLayout.LayoutParams(-1,dp(high?28:22)));
   if(!high){tallyLabel=text("",11);tallyLabel.setTypeface(null,android.graphics.Typeface.BOLD);addView(tallyLabel,new LinearLayout.LayoutParams(-1,dp(18)));}
  }
  android.graphics.drawable.GradientDrawable outline(int fill){
   android.graphics.drawable.GradientDrawable d=new android.graphics.drawable.GradientDrawable();
   d.setColor(fill);d.setCornerRadius(dp(5));d.setStroke(dp(2),0xff52647a);return d;
  }
  TextView detail(String value,int size,int color,boolean bold){
   TextView t=text(value,size);t.setGravity(Gravity.LEFT|Gravity.CENTER_VERTICAL);t.setTextColor(color);t.setIncludeFontPadding(false);if(bold)t.setTypeface(null,android.graphics.Typeface.BOLD);return t;
  }
  void fit(){
   int w=frame.getWidth(),h=frame.getHeight();if(w<=0||h<=0)return;
   // Reserve a fixed fraction of the display for statistics, independent of source orientation.
   int panelWidth=high?Math.min(w/2,Math.max(dp(160),w/4)):0;
   int gap=high?dp(5):0;
   int area=Math.max(1,w-panelWidth-gap);
   if(high){FrameLayout.LayoutParams vp=(FrameLayout.LayoutParams)videoPanel.getLayoutParams();if(vp.width!=area){vp.width=area;videoPanel.setLayoutParams(vp);}}
   int inset=high?dp(2)*2:0;
   area=Math.max(1,area-inset);h=Math.max(1,h-inset);
   if(high){FrameLayout.LayoutParams sp=(FrameLayout.LayoutParams)statsPanel.getLayoutParams();if(sp.width!=panelWidth){sp.width=panelWidth;statsPanel.setLayoutParams(sp);}}
   int vw=Math.max(1,Math.min(area,(int)Math.round(h*aspect))),vh=Math.max(1,Math.min(h,(int)Math.round(area/aspect)));
   FrameLayout.LayoutParams p=(FrameLayout.LayoutParams)video.getLayoutParams();
   int gravity=Gravity.CENTER;
   int margin=0;
   if(p.width!=vw||p.height!=vh||p.gravity!=gravity||p.leftMargin!=margin){p.width=vw;p.height=vh;p.gravity=gravity;p.leftMargin=margin;video.setLayoutParams(p);}
   if(handle!=0)NdiReceiver.viewport(handle,vw,vh);
  }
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
   if(!high){int tally=empty||slot<0?-1:tallyStates[slot];
    String status=empty?"—":tally==3?"● PROGRAM":tally==2?"● PREVIEW":tally==1?"● DISPONIBLE":tally==0?"● ARRÊT":"TALLY —";
    int color=tally==3?0xffb72834:tally==2?0xff23794b:tally==1?0xff2563b8:0xff303a47;
    tallyLabel.setText(status);tallyLabel.setBackgroundColor(color);tallyLabel.setTextColor(empty?0xff9caab9:Color.WHITE);
   }
   if(high&&statsPanel!=null){
    identity.setText(label+(address.isEmpty()?"":"  •  "+address));
    signal.setText(state==1?"●  Signal actif":slot<0||empty?"●  Aucune caméra":"●  Signal indisponible");
    signal.setTextColor(state==1?0xff4ade80:slot<0||empty?0xff9caab9:0xfff87171);
    String[] values={"—","—","—",networkRates[0],"—","—",networkRates[2],networkRates[3]};
    if(state==1&&handle!=0){
     long dim=NdiReceiver.dimensions(handle);int fw=(int)(dim>>>32),fh=(int)dim;long[] data=NdiReceiver.stats(handle);
     if(fw>0&&fh>0){values[0]=fw+" × "+fh;values[1]=fw>=fh?"Paysage":"Portrait";}
     if(data!=null&&data.length==4){
      values[2]=String.format(java.util.Locale.FRANCE,"%.1f / %.1f",data[0]/1000.0,data[1]/1000.0);
      values[4]=Long.toString(data[3]);
     }
     values[5]="NDI HD";
    }
    for(int i=0;i<metrics.length;i++)metrics[i].setText(values[i]);
    metrics[4].setTextColor(state==1&&!values[4].equals("—")?(values[4].equals("0")?0xff4ade80:0xfffbbf24):Color.WHITE);
   }
  }
  @Override public void surfaceCreated(SurfaceHolder h){valid=true;start();}
  @Override public void surfaceChanged(SurfaceHolder h,int format,int w,int height){}
  @Override public void surfaceDestroyed(SurfaceHolder h){valid=false;release();}
 }
}
