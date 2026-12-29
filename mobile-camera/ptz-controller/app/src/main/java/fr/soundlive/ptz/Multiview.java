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
 private final boolean receiveHigh;
 private final String relayHost;
 private String videoIp(String ip){return relayHost.isEmpty()?ip:relayHost;}
 private String videoName(String n){return relayHost.isEmpty()?n:n.isEmpty()?"":"@sl-relay:"+n;}
 private boolean videoConfigured(String ip,String n){return !ip.isEmpty()&&(relayHost.isEmpty()||!n.isEmpty());}
 private final long[] pins=new long[8];
 private final String[] pinnedIps=new String[8],pinnedNames=new String[8];
 private LinearLayout root,strip;
 private Tile main;
 private TextView heading;
 private String batteryStatus="—";
 private final java.text.SimpleDateFormat clockFormat=new java.text.SimpleDateFormat("HH:mm:ss",java.util.Locale.FRANCE);
 private int selected=-1;
 private final int[] overlays=new int[8];
 private final int[][] cameraTelemetry=new int[8][];
 private final boolean[] expectedObsHd=new boolean[8];
 void setExpectedObsHd(int slot,String address,boolean expected){if(slot>=0&&slot<8&&ips[slot].equals(address))expectedObsHd[slot]=expected;}
 private int hudSlot=-1;private String hudAddress="",hudZoom="—",hudPreset="—";
 private long hudZoomAt,hudFocusAt,hudTravelAt;private int hudFocusMode;private PtzTravel hudTravel;
 void setPtzHud(int slot,String address,String zoom,long zoomAt,int focusMode,long focusAt,String preset,PtzTravel travel,long travelAt){
  hudSlot=slot;hudAddress=address;hudZoom=zoom;hudZoomAt=zoomAt;hudFocusMode=focusMode;hudFocusAt=focusAt;hudPreset=preset;hudTravel=travel;hudTravelAt=travelAt;
  if(main!=null)main.updatePtzHud();
 }
 // Same read-only VISCA sample already used by the PTZ camera buttons; no new NDI receiver.
 void setTelemetry(int slot,String address,int[] values){if(slot>=0&&slot<8&&ips[slot].equals(address))cameraTelemetry[slot]=values!=null&&values.length==5?values.clone():null;}
 void setOverlays(int slot,String address,int flags){if(slot>=0&&slot<8&&ips[slot].equals(address)&&overlays[slot]!=flags){overlays[slot]=flags;if(tiles.size()>slot+1)tiles.get(slot+1).update();if(main!=null&&selected==slot)main.update();}}
 private final int[] tallyStates={-1,-1,-1,-1,-1,-1,-1,-1};
 void setTally(int slot,String address,int state){if(slot>=0&&slot<8&&ips[slot].equals(address)){tallyStates[slot]=state;if(tiles.size()>slot+1)tiles.get(slot+1).update();if(main!=null&&selected==slot)main.update();}}
 private boolean ended;
 private long lastCpu=-1,lastCpuTime=-1;
 private final String[] deviceStats={"—","—","—","—"};
 private int lowFps=8;
 private double cpuPercent=-1,ramPercent=-1;
 private int thermalLevel=-1;
 private boolean lowMemory=false;
 private int healthLevel=-1,healthRecovery=0;
 private int loadLevel(double percent){return percent<0?-1:percent>=90?2:percent>=75?1:0;}
 private int thermalSeverity(){return thermalLevel<0?-1:thermalLevel>=3?2:thermalLevel>=2?1:0;}
 private int healthColor(int level){return level==2?0xfff87171:level==1?0xfffbbf24:level==0?0xff4ade80:0xff9caab9;}
 private void updateHealth(){
  int next=Math.max(Math.max(loadLevel(cpuPercent),loadLevel(ramPercent)),Math.max(thermalSeverity(),lowMemory?2:-1));
  if(next==0&&(cpuPercent<0||ramPercent<0))next=-1;
  if(next>=healthLevel||healthLevel<0){healthLevel=next;healthRecovery=0;}
  else if(++healthRecovery>=3){healthLevel=next;healthRecovery=0;}
 }
 private void sampleDevice(long now){
  long cpu=android.os.Process.getElapsedCpuTime();
  int cores=Math.max(1,Runtime.getRuntime().availableProcessors());
  if(lastCpuTime>=0&&now>lastCpuTime&&cpu>=lastCpu){
   double load=100.0*(cpu-lastCpu)/(now-lastCpuTime)/cores;
   cpuPercent=Math.max(0,Math.min(100.0,load));
   deviceStats[0]=String.format(java.util.Locale.FRANCE,"%.1f %%",cpuPercent);
  }
  lastCpu=cpu;lastCpuTime=now;
  android.app.ActivityManager am=(android.app.ActivityManager)getContext().getSystemService(Context.ACTIVITY_SERVICE);
  if(am!=null){
   android.app.ActivityManager.MemoryInfo mem=new android.app.ActivityManager.MemoryInfo();am.getMemoryInfo(mem);
   lowMemory=mem.lowMemory;
   if(mem.totalMem>0){ramPercent=Math.max(0,Math.min(100,100.0*(mem.totalMem-mem.availMem)/mem.totalMem));deviceStats[1]=String.format(java.util.Locale.FRANCE,"%.0f %% · %.1f/%.1f Go",ramPercent,(mem.totalMem-mem.availMem)/1073741824.0,mem.totalMem/1073741824.0);}
  }
  android.content.Intent battery=getContext().registerReceiver(null,new android.content.IntentFilter(android.content.Intent.ACTION_BATTERY_CHANGED));
  if(battery!=null){
   int level=battery.getIntExtra(android.os.BatteryManager.EXTRA_LEVEL,-1),scale=battery.getIntExtra(android.os.BatteryManager.EXTRA_SCALE,-1),status=battery.getIntExtra(android.os.BatteryManager.EXTRA_STATUS,-1);
   batteryStatus=level>=0&&scale>0?Math.round(100f*level/scale)+" %"+(status==android.os.BatteryManager.BATTERY_STATUS_CHARGING?" · Charge":status==android.os.BatteryManager.BATTERY_STATUS_FULL?" · Pleine":""):"—";
  }
  int temp=battery==null?Integer.MIN_VALUE:battery.getIntExtra(android.os.BatteryManager.EXTRA_TEMPERATURE,Integer.MIN_VALUE);
  deviceStats[2]=temp==Integer.MIN_VALUE?"—":String.format(java.util.Locale.FRANCE,"%.1f °C",temp/10.0);
  int thermal=-1;
  if(android.os.Build.VERSION.SDK_INT>=29){android.os.PowerManager pm=(android.os.PowerManager)getContext().getSystemService(Context.POWER_SERVICE);if(pm!=null)thermal=pm.getCurrentThermalStatus();}
  String[] levels={"Normal","Léger","Modéré","Sévère","Critique","Urgence","Arrêt"};
  deviceStats[3]=thermal>=0&&thermal<levels.length?levels[thermal]:"—";
  thermalLevel=thermal;updateHealth();
  int next=healthLevel>=2?5:healthLevel==1?6:8;
  if(next!=lowFps){lowFps=next;for(Tile t:tiles)if(!t.high&&t.handle!=0)NdiReceiver.previewFps(t.handle,lowFps);}
 }
 private long networkTime=0;
 private double appRxMbps=-1;
 private long[] networkPrevious={-1,-1,-1,-1};
 private final String[] networkRates={"—","—","—","—"};
 private void sampleNetwork(){
  long now=android.os.SystemClock.elapsedRealtime();if(networkTime!=0&&now-networkTime<1000)return;
  int uid=android.os.Process.myUid();
  long[] current={android.net.TrafficStats.getUidRxBytes(uid),android.net.TrafficStats.getUidTxBytes(uid),android.net.TrafficStats.getTotalRxBytes(),android.net.TrafficStats.getTotalTxBytes()};
  for(int i=0;i<current.length;i++)networkRates[i]=networkTime>0&&networkPrevious[i]>=0&&current[i]>=networkPrevious[i]?String.format(java.util.Locale.FRANCE,"%.1f Mbit/s",(current[i]-networkPrevious[i])*0.008/(now-networkTime)):"—";
  appRxMbps=networkTime>0&&networkPrevious[0]>=0&&current[0]>=networkPrevious[0]&&now>networkTime?(current[0]-networkPrevious[0])*0.008/(now-networkTime):-1;
  networkPrevious=current;networkTime=now;sampleDevice(now);
 }
 // The SDK exposes decoded byte rates per receiver, not network bytes per receiver.
 // Estimate a share of the measured app RX using every active session as denominator.
 // Count HD/LOW only for the selected camera, once per physical NDI session.
 private static final class FlowSummary {
  int hd,low;long decodedBps;boolean complete=true;
 }
 private FlowSummary activeFlows(int cameraSlot){
  FlowSummary result=new FlowSummary();
  java.util.List<String> cameraKey=cameraSlot>=0&&cameraSlot<ips.length&&!ips[cameraSlot].isEmpty()?java.util.Arrays.asList(videoIp(ips[cameraSlot]),videoName(sources[cameraSlot])):null;
  java.util.HashSet<Long> seen=new java.util.HashSet<>();
  for(int i=0;i<8;i++){
   long h=pins[i];if(h==0&&tiles.size()>i+1)h=tiles.get(i+1).handle;
   addActiveFlow(result,seen,h,java.util.Arrays.asList(videoIp(ips[i]),videoName(sources[i])),cameraKey);
  }
  // The selected HD stream is an additional receiver; in LOW mode it shares
  // the existing preview session. Native identity avoids counting either twice.
  if(main!=null&&main.slot>=0&&main.slot<ips.length){
   addActiveFlow(result,seen,main.handle,java.util.Arrays.asList(videoIp(main.address),videoName(main.source)),cameraKey);
  }
  return result;
 }
 private void addActiveFlow(FlowSummary result,java.util.HashSet<Long> seen,long h,java.util.List<String> key,java.util.List<String> cameraKey){
  if(h==0||NdiReceiver.status(h)!=1)return;
  int[] monitor=NdiReceiver.monitor(h);if(monitor==null||monitor.length!=4||monitor[2]<0||monitor[2]>1500)return;
  long session=NdiReceiver.sessionId(h);if(session==0||!seen.add(session))return;
  if(key.equals(cameraKey)){if(NdiReceiver.quality(h)==1)result.hd++;else result.low++;}
  long[] data=NdiReceiver.stats(h);if(data==null||data.length!=4||data[2]<=0)result.complete=false;else result.decodedBps+=data[2];
 }
 private final Runnable tick=new Runnable(){public void run(){if(ended)return;sampleNetwork();for(Tile t:tiles)t.update();updateHeading();ui.postDelayed(this,500);}};
 Multiview(Context context,Display display,boolean receiveHigh,String relayHost){super(context,display);this.receiveHigh=receiveHigh;this.relayHost=relayHost;java.util.Arrays.fill(ips,"");java.util.Arrays.fill(names,"");java.util.Arrays.fill(sources,"");}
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
  for(int i=0;i<8;i++)if(!Objects.equals(ips[i],addresses[i])){tallyStates[i]=-1;overlays[i]=0;cameraTelemetry[i]=null;}
  System.arraycopy(addresses,0,ips,0,8);System.arraycopy(labels,0,names,0,8);System.arraycopy(ndiNames,0,sources,0,8);
  selected=active;
  // Update only the slot whose configuration changed. Never rebuild all
  // SurfaceViews or NDI receivers because one source name was refreshed.
  if(root!=null&&!ended){reconcilePins();for(int i=0;i<8;i++)tiles.get(i+1).assign(i);select();}
 }
 private void reconcilePins(){
  for(int i=0;i<8;i++){
   if(Objects.equals(pinnedIps[i],ips[i])&&Objects.equals(pinnedNames[i],sources[i])&&(pins[i]!=0||ips[i].isEmpty()))continue;
   long old=pins[i];
   pins[i]=!videoConfigured(ips[i],sources[i])||!NdiReceiver.AVAILABLE?0:NdiReceiver.pin(videoIp(ips[i]),videoName(sources[i]),false);
   pinnedIps[i]=ips[i];pinnedNames[i]=sources[i];
   if(old!=0)NdiReceiver.close(old);
  }
 }
 private void rebuild(){
  for(int i=tiles.size()-1;i>=1;i--){tiles.remove(i).release();}
  strip.removeAllViews();
  reconcilePins();
  for(int i=0;i<8;i++){
   Tile t=new Tile(false);tiles.add(t);
   LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(0,-1,1);
   p.setMargins(0,dp(3),i==7?0:dp(4),0);
   strip.addView(t,p);t.assign(i);
  }
  strip.setVisibility(View.VISIBLE);select();
 }
 private void updateHeading(){
  int online=0,configured=0;for(int i=0;i<8;i++)if(!ips[i].isEmpty())configured++;
  for(Tile t:tiles)if(!t.high&&t.handle!=0&&NdiReceiver.status(t.handle)==1)online++;
  heading.setText("SoundLive | MULTIVIEW"+(relayHost.isEmpty()?"":" · RELAIS OBS "+relayHost)+"   •   "+online+"/8 aperçus actifs   •   "+configured+" configurés   •   Gros plan "+(receiveHigh?"HD":"LOW")+"   •   "+clockFormat.format(new java.util.Date()));
 }
 void captureSelected(int slot,java.util.function.Consumer<android.graphics.Bitmap> callback){
  if(main==null||main.slot!=slot||main.handle==0||NdiReceiver.status(main.handle)!=1||NdiReceiver.renderStatus(main.handle)!=1||!main.video.getHolder().getSurface().isValid()){callback.accept(null);return;}
  int w=main.video.getWidth(),h=main.video.getHeight();if(w<=0||h<=0){callback.accept(null);return;}
  double scale=Math.min(1,320.0/Math.max(w,h));android.graphics.Bitmap bmp=android.graphics.Bitmap.createBitmap(Math.max(1,(int)(w*scale)),Math.max(1,(int)(h*scale)),android.graphics.Bitmap.Config.ARGB_8888);
  final long handle=main.handle,revision=main.assignmentRevision;try{PixelCopy.request(main.video,bmp,result->{if(result==PixelCopy.SUCCESS&&main.slot==slot&&main.handle==handle&&main.assignmentRevision==revision&&NdiReceiver.renderStatus(handle)==1)callback.accept(bmp);else{bmp.recycle();callback.accept(null);}},ui);}catch(Exception e){bmp.recycle();callback.accept(null);}
 }
 private void select(){
  main.assign(selected);
  int count=0;for(int i=0;i<8;i++)if(!ips[i].isEmpty())count++;
  updateHeading();
  for(Tile t:tiles)t.update();
 }
 @Override protected void onStop(){ended=true;ui.removeCallbacks(tick);for(Tile t:tiles)t.release();for(int i=0;i<8;i++){if(pins[i]!=0)NdiReceiver.close(pins[i]);pins[i]=0;}super.onStop();}
 private final class Tile extends LinearLayout implements SurfaceHolder.Callback{
  final boolean high;final SurfaceView video;final TextView caption;final FrameLayout frame;FrameLayout videoPanel,videoOverlay;LinearLayout standby,statsPanel;LinearLayout placeholder;TextView signal,identity,tallyLabel,tabletStatus;TextView[] metrics;View audioMeter,gridView,histogramView;int[] histogramBins;TextView warning;LinearLayout ptzHud;TextView hudZoomText,hudFocusText,hudPresetText;View hudTravelView;int audioL=-1,audioR=-1;
  long handle=0,assignmentRevision=0;int slot=-1;String address="",source="";boolean valid;double aspect=16.0/9.0;
  Tile(boolean high){
   super(Multiview.this.getContext());this.high=high;setOrientation(VERTICAL);setPadding(dp(2),dp(2),dp(2),dp(2));setBackgroundColor(0xff394b61);
   frame=new FrameLayout(getContext());frame.setBackgroundColor(high?0xff10151d:Color.BLACK);addView(frame,new LinearLayout.LayoutParams(-1,0,1));
   video=new SurfaceView(getContext());
   if(high){
    videoPanel=new FrameLayout(getContext());videoPanel.setBackground(outline(Color.BLACK));videoPanel.setPadding(dp(5),dp(5),dp(5),dp(5));
    frame.addView(videoPanel,new FrameLayout.LayoutParams(-1,-1,Gravity.LEFT));
    videoPanel.addView(video,new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER));
    videoOverlay=new FrameLayout(getContext());videoPanel.addView(videoOverlay,new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER));
    standby=new LinearLayout(getContext());standby.setOrientation(VERTICAL);standby.setGravity(Gravity.CENTER);
    android.graphics.drawable.GradientDrawable bg=new android.graphics.drawable.GradientDrawable(android.graphics.drawable.GradientDrawable.Orientation.TL_BR,new int[]{0xff10151d,0xff24364a,0xff10151d});standby.setBackground(bg);
    View cameraOff=cameraOffIcon();standby.addView(cameraOff,new LinearLayout.LayoutParams(dp(120),dp(120)));
    TextView waiting=text("Aucune caméra sélectionnée",20);waiting.setTypeface(null,android.graphics.Typeface.BOLD);standby.addView(waiting,new LinearLayout.LayoutParams(-1,dp(36)));
    videoPanel.addView(standby,new FrameLayout.LayoutParams(-1,-1));
    standby.setVisibility(View.GONE);
   }else frame.addView(video,new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER));
   video.getHolder().addCallback(this);
   FrameLayout overlay=high?videoOverlay:frame;
   gridView=new View(getContext()){
    final android.graphics.Paint paint=new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG);
    @Override protected void onDraw(android.graphics.Canvas c){super.onDraw(c);float w=getWidth(),h=getHeight();paint.setColor(0xaaffffff);paint.setStrokeWidth(Math.max(1,dp(1)));for(int i=1;i<3;i++){c.drawLine(w*i/3f,0,w*i/3f,h,paint);c.drawLine(0,h*i/3f,w,h*i/3f,paint);}}
   };gridView.setClickable(false);overlay.addView(gridView,new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER));gridView.setVisibility(View.GONE);
   if(high){
    histogramView=new View(getContext()){
     final android.graphics.Paint paint=new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG);
     @Override protected void onDraw(android.graphics.Canvas c){super.onDraw(c);if(histogramBins==null||histogramBins.length!=64)return;int max=1;for(int n:histogramBins)max=Math.max(max,n);paint.setColor(0xbb000000);c.drawRoundRect(0,0,getWidth(),getHeight(),dp(8),dp(8),paint);paint.setColor(0xeeffffff);float left=dp(5),top=dp(7),bottom=getHeight()-dp(6),bar=(getWidth()-2*left)/64f;for(int i=0;i<64;i++){float h=(bottom-top)*histogramBins[i]/max;c.drawRect(left+i*bar,bottom-h,left+(i+1)*bar,bottom,paint);}}
    };histogramView.setClickable(false);FrameLayout.LayoutParams hp=new FrameLayout.LayoutParams(dp(145),dp(72),Gravity.BOTTOM|Gravity.LEFT);hp.setMargins(dp(10),0,0,dp(48));overlay.addView(histogramView,hp);histogramView.setVisibility(View.GONE);
   }
   audioMeter=new View(getContext()){
    final android.graphics.Paint paint=new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG);
    @Override protected void onDraw(android.graphics.Canvas c){
     super.onDraw(c);float w=getWidth(),h=getHeight();paint.setColor(0xdd101820);c.drawRoundRect(0,0,w,h,dp(5),dp(5),paint);
     for(int ch=0;ch<2;ch++){
      int raw=ch==0?audioL:audioR;
      float db=raw>0?(float)(20*Math.log10(raw/1000.0)):-60;
      float level=Math.max(0,Math.min(1,(db+60)/60));
      for(int k=0;k<15;k++){paint.setColor(raw>=0&&level>k/15f?(k>=13?0xffef4444:k>=11?0xfffbbf24:0xff22c55e):0xff303a47);
       float pad=dp(high?4:1),usable=h-2*pad,cell=(w-2*pad)/2,step=usable/15;float left=pad+ch*cell,top=h-pad-(k+1)*step;c.drawRoundRect(left+1,top+1,left+cell-1,top+step-1,1,1,paint);}
     }
    }
   };FrameLayout.LayoutParams meterParams=new FrameLayout.LayoutParams(dp(high?30:12),high?dp(112):-1,high?Gravity.RIGHT|Gravity.CENTER_VERTICAL:Gravity.RIGHT);meterParams.setMargins(0,dp(3),dp(high?10:3),dp(3));overlay.addView(audioMeter,meterParams);audioMeter.setVisibility(View.GONE);
   warning=text("",high?14:10);warning.setTypeface(null,android.graphics.Typeface.BOLD);warning.setBackgroundColor(0xdd7c2d12);FrameLayout.LayoutParams warningParams=new FrameLayout.LayoutParams(-1,dp(high?24:18),Gravity.TOP);overlay.addView(warning,warningParams);warning.setVisibility(View.GONE);
   if(!high){
    placeholder=new LinearLayout(getContext());placeholder.setOrientation(VERTICAL);placeholder.setGravity(Gravity.CENTER);placeholder.setBackgroundColor(0xff19232f);
    View emptyIcon=cameraOffIcon();placeholder.addView(emptyIcon,new LinearLayout.LayoutParams(-1,0,1));
    TextView available=text("Emplacement disponible",10);available.setTextColor(0xff9caab9);available.setSingleLine(false);available.setMaxLines(2);available.setIncludeFontPadding(false);placeholder.addView(available,new LinearLayout.LayoutParams(-1,-2));
    placeholder.setPadding(dp(3),dp(3),dp(3),dp(3));frame.addView(placeholder,new FrameLayout.LayoutParams(-1,-1));placeholder.setVisibility(View.GONE);
   }
   if(high){
    statsPanel=new LinearLayout(getContext());statsPanel.setOrientation(VERTICAL);
    LinearLayout tablet=infoBox("TABLETTE"),ndi=infoBox("INFORMATIONS NDI");
    statsPanel.addView(tablet,new LinearLayout.LayoutParams(-1,0,1f));
    LinearLayout.LayoutParams ndiParams=new LinearLayout.LayoutParams(-1,0,1.5f);ndiParams.topMargin=dp(5);statsPanel.addView(ndi,ndiParams);
    identity=detail("",12,0xffaebdcc,false);ndi.addView(identity,new LinearLayout.LayoutParams(-1,-2));
    signal=detail("",14,0xff4ade80,true);ndi.addView(signal,new LinearLayout.LayoutParams(-1,-2));
    String[] labels={"Résolution reçue","Orientation","FPS reçus / nominaux","RX PTZ (estim.)","Images perdues (SDK)","HD","Tablette RX (total)","Tablette TX (total)","CPU PTZ / capacité","RAM tablette","Temp. batterie","État thermique","Rendu LOW","Batterie","Total NDI","Batterie caméra","Temp. / état caméra","Durée diffusion","Non classés","OBS HD (estim.)","LOW"};
    metrics=new TextView[labels.length];
    tabletStatus=detail("●  Mesure en cours",14,0xff9caab9,true);tablet.addView(tabletStatus,new LinearLayout.LayoutParams(-1,-2));
    addMetrics(tablet,labels,new int[]{8,9,10,11,6,7,12,13});
    // Three separate, short fields remain readable even in the narrow side panel.
    addMetricRow(ndi,labels,14,5,20);
    addMetrics(ndi,labels,new int[]{18,19,0,1,2,3,4,17,15,16});
    metrics[3].setTextSize(12);metrics[18].setTextSize(12);metrics[19].setTextSize(12);
    for(int i:new int[]{14,5,20}){metrics[i].setTextSize(16);metrics[i].setGravity(Gravity.CENTER);}
    metrics[14].setTooltipText("Nombre total de connexions NDI déclaré par la caméra.");
    metrics[3].setContentDescription("Réception estimée du flux sélectionné à partir du débit total et des débits vidéo décodés");
    metrics[18].setTooltipText("Connexions caméra dont la qualité HD/LOW n’est pas identifiée après décompte du PTZ et de l’OBS déclaré.");
    metrics[19].setTooltipText("Estimation : au plus une connexion supplémentaire est considérée OBS HD selon le réglage de la caméra. Le SDK NDI ne confirme pas son identité.");
    metrics[5].setTooltipText("Clients HD de cette caméra, dont éventuellement un OBS HD estimé.");
    metrics[20].setTooltipText("Clients LOW identifiés pour cette caméra.");
    frame.addView(statsPanel,new FrameLayout.LayoutParams(dp(160),-1,Gravity.RIGHT));
   }
   frame.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob)->fit());
   caption=text("",high?16:12);
   tallyLabel=text("",high?14:11);tallyLabel.setTypeface(null,android.graphics.Typeface.BOLD);
   if(high){
    caption.setTypeface(null,android.graphics.Typeface.BOLD);caption.setPadding(dp(12),0,dp(12),0);caption.setBackground(overlayBadge(0xdd101820));
    FrameLayout.LayoutParams nameParams=new FrameLayout.LayoutParams(-2,dp(30),Gravity.BOTTOM|Gravity.CENTER_HORIZONTAL);nameParams.setMargins(dp(10),0,dp(10),dp(10));videoOverlay.addView(caption,nameParams);
    tallyLabel.setPadding(dp(12),0,dp(12),0);
    FrameLayout.LayoutParams tallyParams=new FrameLayout.LayoutParams(-2,dp(30),Gravity.TOP|Gravity.LEFT);tallyParams.setMargins(dp(10),dp(10),dp(10),0);videoOverlay.addView(tallyLabel,tallyParams);
    // Compact HD telemetry in the upper-right, below the tally / warning row.
    ptzHud=new LinearLayout(getContext());ptzHud.setOrientation(VERTICAL);ptzHud.setPadding(dp(6),dp(4),dp(6),dp(4));ptzHud.setBackground(overlayBadge(0xbb101820));
    hudZoomText=text("ZOOM —",15);hudZoomText.setTypeface(null,android.graphics.Typeface.BOLD);hudZoomText.setGravity(Gravity.LEFT|Gravity.CENTER_VERTICAL);ptzHud.addView(hudZoomText,new LinearLayout.LayoutParams(-1,dp(22)));
    hudFocusText=text("FOCUS —",12);hudFocusText.setTypeface(null,android.graphics.Typeface.BOLD);hudFocusText.setGravity(Gravity.LEFT|Gravity.CENTER_VERTICAL);ptzHud.addView(hudFocusText,new LinearLayout.LayoutParams(-1,dp(20)));
    hudPresetText=text("PRESET —",12);hudPresetText.setGravity(Gravity.LEFT|Gravity.CENTER_VERTICAL);ptzHud.addView(hudPresetText,new LinearLayout.LayoutParams(-1,dp(20)));
    hudTravelView=new View(getContext()){
     final android.graphics.Paint paint=new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG);
     void badge(android.graphics.Canvas c,float x,float y,float w,float h,int direction,String arrow,PtzTravel travel,boolean blink){
      int value=travel==null?-1:travel.percent(direction);
      int color;
      switch(PtzTravel.zone(value)){case 1:color=0xff24456b;break;case 2:color=0xff2563b8;break;case 3:color=0xffc06a14;break;case 4:color=0xffc22938;break;case 5:color=blink?0xffef3345:0xff581b27;break;default:color=0xff344256;}
      paint.setColor(color);c.drawRoundRect(x,y,x+w,y+h,dp(4),dp(4),paint);paint.setColor(Color.WHITE);paint.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);paint.setTextSize(dp(12));paint.setTextAlign(android.graphics.Paint.Align.CENTER);
      c.drawText(arrow+" "+(value<0?"—":value+"%"),x+w/2,y+h/2-(paint.ascent()+paint.descent())/2,paint);
     }
     @Override protected void onDraw(android.graphics.Canvas c){
      boolean valid=hudSlot==slot&&hudAddress.equals(address)&&android.os.SystemClock.elapsedRealtime()-hudTravelAt<2500;
      PtzTravel travel=valid?hudTravel:null;boolean blink=android.os.SystemClock.elapsedRealtime()/350%2==0;
      float w=getWidth(),h=getHeight(),gap=dp(3),bw=(w-gap*2)/3f,bh=(h-gap*2)/3f;
      badge(c,bw+gap,0,bw,bh,PtzTravel.TOP,"↑",travel,blink);
      badge(c,0,bh+gap,bw,bh,PtzTravel.LEFT,"←",travel,blink);
      badge(c,2*(bw+gap),bh+gap,bw,bh,PtzTravel.RIGHT,"→",travel,blink);
      badge(c,bw+gap,2*(bh+gap),bw,bh,PtzTravel.BOTTOM,"↓",travel,blink);
      paint.setTextSize(dp(10));paint.setColor(0xffcbd5e1);paint.setTypeface(android.graphics.Typeface.DEFAULT);paint.setTextAlign(android.graphics.Paint.Align.CENTER);
      c.drawText("PAN/TILT",w/2,bh+gap+bh/2-(paint.ascent()+paint.descent())/2,paint);
      if(travel!=null&&travel.limit())postInvalidateDelayed(175);
     }
    };hudTravelView.setContentDescription("Position PAN TILT : consignes de déplacement, non mesurées");ptzHud.addView(hudTravelView,new LinearLayout.LayoutParams(-1,dp(63)));
    FrameLayout.LayoutParams hp=new FrameLayout.LayoutParams(dp(198),-2,Gravity.TOP|Gravity.RIGHT);hp.setMargins(0,dp(8),dp(8),0);videoOverlay.addView(ptzHud,hp);ptzHud.setVisibility(View.GONE);
    warning.bringToFront();
    FrameLayout.LayoutParams alertParams=(FrameLayout.LayoutParams)warning.getLayoutParams();alertParams.gravity=Gravity.TOP|Gravity.CENTER_HORIZONTAL;alertParams.topMargin=dp(45);warning.setLayoutParams(alertParams);
   }else{addView(caption,new LinearLayout.LayoutParams(-1,dp(22)));addView(tallyLabel,new LinearLayout.LayoutParams(-1,dp(18)));}
  }
  android.graphics.drawable.GradientDrawable overlayBadge(int color){android.graphics.drawable.GradientDrawable d=new android.graphics.drawable.GradientDrawable();d.setColor(color);d.setCornerRadius(dp(6));return d;}
  View cameraOffIcon(){
   return new View(getContext()){
     final android.graphics.Paint pen=new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG);
     @Override protected void onDraw(android.graphics.Canvas c){
      super.onDraw(c);c.save();float scale=Math.min(getWidth(),getHeight())/100f;c.translate((getWidth()-100*scale)/2f,(getHeight()-100*scale)/2f);c.scale(scale,scale);
      pen.setColor(0xff9caab9);pen.setStyle(android.graphics.Paint.Style.STROKE);pen.setStrokeWidth(4);pen.setStrokeCap(android.graphics.Paint.Cap.ROUND);pen.setStrokeJoin(android.graphics.Paint.Join.ROUND);
      c.drawRoundRect(12,28,63,72,7,7,pen);
      android.graphics.Path lens=new android.graphics.Path();lens.moveTo(63,42);lens.lineTo(86,30);lens.lineTo(86,70);lens.lineTo(63,58);c.drawPath(lens,pen);
      pen.setColor(0xff19232f);pen.setStrokeWidth(10);c.drawLine(13,13,87,87,pen);
      pen.setColor(0xff9caab9);pen.setStrokeWidth(5);c.drawLine(13,13,87,87,pen);c.restore();
     }
    };
  }
  LinearLayout infoBox(String heading){
   LinearLayout box=new LinearLayout(getContext());box.setOrientation(VERTICAL);box.setPadding(dp(6),dp(5),dp(6),dp(5));box.setBackground(outline(0xff19232f));
   box.addView(detail(heading,15,Color.WHITE,true),new LinearLayout.LayoutParams(-1,-2));
   View line=new View(getContext());line.setBackgroundColor(0xff394b61);LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,dp(1));p.setMargins(0,dp(3),0,dp(3));box.addView(line,p);return box;
  }
  void addMetrics(LinearLayout panel,String[] labels,int[] indices){
   for(int n=0;n<indices.length;n+=2)addMetricRow(panel,labels,indices[n],n+1<indices.length?indices[n+1]:-1);
  }
  void addMetricRow(LinearLayout panel,String[] labels,int... indices){
   LinearLayout row=new LinearLayout(getContext());row.setOrientation(HORIZONTAL);panel.addView(row,new LinearLayout.LayoutParams(-1,0,1));
   for(int i:indices){
    if(i<0){row.addView(new View(getContext()),new LinearLayout.LayoutParams(0,-1,1));continue;}
    LinearLayout item=new LinearLayout(getContext());item.setOrientation(VERTICAL);item.setGravity(Gravity.CENTER_VERTICAL);item.setPadding(0,0,dp(3),0);
    TextView title=detail(labels[i],10,0xff9caab9,false);
    if(indices.length==3)title.setGravity(Gravity.CENTER);
    item.addView(title,new LinearLayout.LayoutParams(-1,-2));
    metrics[i]=detail("—",13,Color.WHITE,true);item.addView(metrics[i],new LinearLayout.LayoutParams(-1,-2));row.addView(item,new LinearLayout.LayoutParams(0,-1,1));
   }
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
   int gap=high?dp(5):0;
   int inset=high?dp(5)*2:0;
   int contentHeight=Math.max(1,h-inset);
   // Landscape: allocate exactly the remaining width to the information column.
   // Portrait: keep a usable landscape-sized information column, without stretching the image.
   double layoutAspect=aspect>=1.0?aspect:16.0/9.0;
   int minInfo=Math.min(dp(180),w/3);
   int roomForInfo=w-gap-inset-(int)Math.round(contentHeight*layoutAspect);
   int panelWidth=high?Math.max(minInfo,Math.min(w-minInfo-gap,roomForInfo)):0;
   int area=Math.max(1,w-panelWidth-gap-inset);
   if(high){FrameLayout.LayoutParams sp=(FrameLayout.LayoutParams)statsPanel.getLayoutParams();if(sp.width!=panelWidth){sp.width=panelWidth;statsPanel.setLayoutParams(sp);}}
   int vw=Math.max(1,Math.min(area,(int)Math.round(contentHeight*aspect))),vh=Math.max(1,Math.min(contentHeight,(int)Math.round(area/aspect)));
   if(high){FrameLayout.LayoutParams vp=(FrameLayout.LayoutParams)videoPanel.getLayoutParams();int bw=vw+inset,bh=vh+inset;int g=Gravity.LEFT|Gravity.CENTER_VERTICAL;int left=Math.max(0,(area-vw)/2);if(vp.width!=bw||vp.height!=bh||vp.gravity!=g||vp.leftMargin!=left){vp.width=bw;vp.height=bh;vp.gravity=g;vp.leftMargin=left;videoPanel.setLayoutParams(vp);}}
   FrameLayout.LayoutParams p=(FrameLayout.LayoutParams)video.getLayoutParams();
   int gravity=Gravity.CENTER;
   int margin=0;
   if(p.width!=vw||p.height!=vh||p.gravity!=gravity||p.leftMargin!=margin){p.width=vw;p.height=vh;p.gravity=gravity;p.leftMargin=margin;video.setLayoutParams(p);}
   if(high){FrameLayout.LayoutParams op=(FrameLayout.LayoutParams)videoOverlay.getLayoutParams();if(op.width!=vw||op.height!=vh){op.width=vw;op.height=vh;videoOverlay.setLayoutParams(op);}caption.setMaxWidth(Math.max(1,vw-dp(20)));FrameLayout.LayoutParams mp=(FrameLayout.LayoutParams)audioMeter.getLayoutParams();int mh=Math.min(dp(112),Math.max(dp(20),vh*3/5));if(mp.height!=mh){mp.height=mh;audioMeter.setLayoutParams(mp);}}
   FrameLayout.LayoutParams gp=(FrameLayout.LayoutParams)gridView.getLayoutParams();if(gp.width!=vw||gp.height!=vh){gp.width=vw;gp.height=vh;gridView.setLayoutParams(gp);}
   if(handle!=0)NdiReceiver.viewport(handle,vw,vh);
  }
  void assign(int i){
   String ip=i>=0&&i<8?ips[i]:"",n=i>=0&&i<8?sources[i]:"";
   if(slot==i&&Objects.equals(address,ip)&&Objects.equals(source,n)){start();update();return;}
   // Reuse the main display surface and its renderer on every selection.
   // LOW views reuse the pinned preview session; the selected HD view uses its own receiver.
   if(handle!=0&&(!videoConfigured(ip,n)||!NdiReceiver.rebind(handle,videoIp(ip),videoName(n),high&&receiveHigh)))release();
   assignmentRevision++;histogramBins=null;aspect=16.0/9.0;slot=i;address=ip;source=n;fit();start();update();
  }
  void start(){if(!ended&&valid&&handle==0&&videoConfigured(address,source)&&NdiReceiver.AVAILABLE){handle=NdiReceiver.open(video.getHolder().getSurface(),videoIp(address),videoName(source),high,high&&receiveHigh);if(!high&&handle!=0)NdiReceiver.previewFps(handle,lowFps);fit();}}
  void release(){if(handle!=0){NdiReceiver.close(handle);handle=0;}}
  void updatePtzHud(){
   if(!high||ptzHud==null)return;
   boolean configured=slot>=0&&!address.isEmpty()&&slot==selected;
   ptzHud.setVisibility(configured?View.VISIBLE:View.GONE);if(!configured)return;
   boolean matching=hudSlot==slot&&address.equals(hudAddress);
   String z=matching&&android.os.SystemClock.elapsedRealtime()-hudZoomAt<2500?hudZoom:"—";
   int focus=matching&&android.os.SystemClock.elapsedRealtime()-hudFocusAt<4000?hudFocusMode:0;
   String focusLabel=focus==1?"AF ponctuel • verrouillé":focus==2?"AF continu":focus==3?"Manuel":focus==4?"AF • recherche…":"—";
   hudZoomText.setText("ZOOM "+z);hudFocusText.setText("FOCUS "+focusLabel);hudFocusText.setTextColor(focus==4?0xfffbbf24:focus!=0?0xff86efac:Color.WHITE);hudPresetText.setText("PRESET "+(matching?hudPreset:"—"));
   // Stay in the upper-right except when the signal warning or audio meter occupies that area.
   FrameLayout.LayoutParams params=(FrameLayout.LayoutParams)ptzHud.getLayoutParams();int top=dp(warning.getVisibility()==View.VISIBLE?74:8),right=dp(audioMeter.getVisibility()==View.VISIBLE?46:8);
   if(params.topMargin!=top||params.rightMargin!=right){params.topMargin=top;params.rightMargin=right;ptzHud.setLayoutParams(params);}
   hudTravelView.invalidate();
  }
  void update(){
   boolean active=slot>=0&&slot==selected;
   int state=handle==0?0:NdiReceiver.status(handle);
   int render=handle==0?0:NdiReceiver.renderStatus(handle),phase=handle==0?0:NdiReceiver.phase(handle);
   int tally=slot>=0?tallyStates[slot]:-1;
   setBackgroundColor(active&&!high?0xfffacc15:!high&&state==1?(tally==2?0xff23794b:tally==3?0xffb72834:tally==1?0xff2563b8:0xff394b61):0xff394b61);
   if(handle!=0){long dim=NdiReceiver.dimensions(handle);int w=(int)(dim>>>32),h=(int)dim;if(w>0&&h>0){double next=(double)w/h;if(Math.abs(next-aspect)>0.001){aspect=next;fit();}}}
   boolean empty=slot>=0&&address.isEmpty();
   String label=slot<0?"Sélectionner une caméra":(empty||names[slot].isEmpty()?"Caméra "+(slot+1):names[slot]);
   if(high){boolean idle=slot<0||empty;standby.setVisibility(idle?View.VISIBLE:View.GONE);videoOverlay.setVisibility(idle?View.GONE:View.VISIBLE);video.setVisibility(idle?View.INVISIBLE:View.VISIBLE);}
   if(!high){placeholder.setVisibility(empty?View.VISIBLE:View.GONE);video.setVisibility(empty?View.INVISIBLE:View.VISIBLE);if(empty)setBackgroundColor(0xff303a47);}

   int flags=slot>=0?overlays[slot]:0;
   boolean showGrid=!empty&&slot>=0&&state==1&&(flags&1)!=0;
   gridView.setVisibility(showGrid?View.VISIBLE:View.GONE);
   if(high){boolean showHistogram=!empty&&slot>=0&&state==1&&(flags&2)!=0;if(handle!=0)NdiReceiver.histogramEnabled(handle,showHistogram);histogramBins=showHistogram?NdiReceiver.histogram(handle):null;histogramView.setVisibility(histogramBins!=null?View.VISIBLE:View.GONE);if(histogramBins!=null)histogramView.invalidate();}
   int[] monitor=handle==0?null:NdiReceiver.monitor(handle);
   audioL=monitor!=null&&monitor.length==4?monitor[0]:-1;audioR=monitor!=null&&monitor.length==4?monitor[1]:-1;
   audioMeter.setVisibility(!empty&&slot>=0&&state==1&&audioL>=0?View.VISIBLE:View.GONE);audioMeter.invalidate();
   boolean stalled=monitor!=null&&monitor.length==4&&monitor[2]>1500;
   boolean still=monitor!=null&&monitor.length==4&&monitor[3]==1;
   boolean displayIssue=state==1&&render!=1;
   boolean alert=slot>=0&&!empty&&(stalled||still||displayIssue||(tally==3&&state!=1));
   warning.setText(displayIssue?(render<0?"AFFICHAGE BLOQUÉ":"ATTENTE AFFICHAGE"):stalled||state!=1?"SIGNAL PERDU":"IMAGE STATIQUE ?");
   warning.setVisibility(alert?View.VISIBLE:View.GONE);
   if(alert&&tally==3){warning.setBackgroundColor(android.os.SystemClock.elapsedRealtime()/500%2==0?0xffb72834:0xff7c2d12);}
   else warning.setBackgroundColor(0xdd7c2d12);
   String info=slot<0||empty?"":!NdiReceiver.AVAILABLE?" • SDK indisponible":!relayHost.isEmpty()&&source.isEmpty()?" • Nom NDI requis":state==1?(NdiReceiver.quality(handle)==1?" • HD":" • LOW")+(NdiReceiver.consumers(handle)>1?" partagé":""):state==-2?" • Plusieurs sources : préciser le nom NDI":state==-1?" • Erreur NDI":phase==3?" • Format vidéo non pris en charge":phase==1?" • Attente images":relayHost.isEmpty()?" • Recherche NDI":" • Recherche relais OBS";
   caption.setText(high?label:label+info);if(high)updatePtzHud();
   {tally=empty||slot<0?-1:tallyStates[slot];
    String status=empty?"—":tally==3?"● À L’ANTENNE":tally==2?"● PRÉVISUALISATION":tally==1?"● DISPONIBLE":tally==0?"● ARRÊT":"TALLY —";
    int color=tally==3?0xffb72834:tally==2?0xff23794b:tally==1?0xff2563b8:0xff303a47;
    tallyLabel.setText(status);if(high)tallyLabel.setBackground(overlayBadge(color));else tallyLabel.setBackgroundColor(color);tallyLabel.setTextColor(empty?0xff9caab9:Color.WHITE);
    if(high){tallyLabel.setVisibility(slot<0||empty?View.GONE:View.VISIBLE);int border=slot<0||empty?0xff52647a:color;android.graphics.drawable.GradientDrawable outline=outline(Color.BLACK);outline.setStroke(dp(5),border);videoPanel.setBackground(outline);videoPanel.setPadding(dp(5),dp(5),dp(5),dp(5));}
   }
   if(high&&statsPanel!=null){
    identity.setText(label+(address.isEmpty()?"":"  •  "+address));
    signal.setText(state==1?(displayIssue?"●  Flux reçu · affichage en attente":stalled?"●  Signal interrompu":still?"●  Image statique ?":"●  Signal actif"):slot<0||empty?"●  Aucune caméra":state==-2?"●  Plusieurs sources : préciser le nom":state==-1?"●  Erreur NDI":phase==3?"●  Format vidéo non pris en charge":phase==1?"●  Source trouvée · attente images":relayHost.isEmpty()?"●  Recherche de la source NDI":"●  Recherche du relais OBS");
    signal.setTextColor(state==1?(stalled||displayIssue?0xfff87171:still?0xfffbbf24:0xff4ade80):slot<0||empty?0xff9caab9:0xfff87171);
    FlowSummary flows=activeFlows(slot);
    int[] camera=slot>=0&&!empty?cameraTelemetry[slot]:null;
    boolean direct=relayHost.isEmpty();
    NdiConnectionBreakdown breakdown=NdiConnectionBreakdown.of(camera==null?-1:camera[0],flows.hd,flows.low,direct,slot>=0&&!empty&&expectedObsHd[slot]);
    boolean qualityAvailable=slot>=0&&!empty&&(direct||camera!=null&&camera[0]>=0);
    String hdCount=qualityAvailable?Integer.toString(breakdown.hd):"—",lowCount=qualityAvailable?Integer.toString(breakdown.low):"—";
    String[] values={"—","—","—","—","—",hdCount,networkRates[2],networkRates[3],deviceStats[0],deviceStats[1],deviceStats[2],deviceStats[3],lowFps+" FPS max",batteryStatus,"—","—","—","—",breakdown.unclassified>=0?Integer.toString(breakdown.unclassified):"—",breakdown.assumedObsHd>=0?Integer.toString(breakdown.assumedObsHd):"—",lowCount};
    if(camera!=null){
     values[14]=camera[0]>=0?Integer.toString(camera[0]):"—";
     values[15]=camera[1]>=0&&camera[1]<=100?camera[1]+" %":"—";
     values[16]=camera[2]==1?String.format(java.util.Locale.FRANCE,"%.1f °C",camera[3]/10.0):camera[2]==2&&camera[3]>=0&&camera[3]<4?new String[]{"Normal","Tiède","Chaud","Critique"}[camera[3]]:"—";
     values[17]=camera[4]>=0?String.format(java.util.Locale.ROOT,"%02d:%02d:%02d",camera[4]/3600,(camera[4]/60)%60,camera[4]%60):"—";
    }
    if(state==1&&handle!=0){
     long dim=NdiReceiver.dimensions(handle);int fw=(int)(dim>>>32),fh=(int)dim;long[] data=NdiReceiver.stats(handle);
     if(fw>0&&fh>0){values[0]=fw+" × "+fh;values[1]=fw>=fh?"Paysage":"Portrait";}
     if(data!=null&&data.length==4){
      values[2]=String.format(java.util.Locale.FRANCE,"%.1f / %.1f",data[0]/1000.0,data[1]/1000.0);
      values[4]=Long.toString(data[3]);
      if(!stalled&&monitor!=null&&monitor.length==4&&monitor[2]>=0&&monitor[2]<=1500&&flows.complete&&flows.decodedBps>0&&data[2]>0&&data[2]<=flows.decodedBps&&appRxMbps>=0){double estimate=appRxMbps*((double)data[2]/flows.decodedBps);values[3]=String.format(java.util.Locale.FRANCE,"≈ %.1f Mb/s",estimate);}
     }
    }
    metrics[5].setContentDescription("Clients HD de la caméra : "+hdCount+" ; OBS HD estimé : "+values[19]);
    metrics[20].setContentDescription("Clients LOW de la caméra : "+lowCount);
    metrics[18].setContentDescription("Connexions NDI de la caméra dont la qualité reste inconnue : "+values[18]);
    metrics[19].setContentDescription("Client OBS HD estimé, non identifié par le SDK : "+values[19]);
    for(int i=0;i<metrics.length;i++)metrics[i].setText(values[i]);
    tabletStatus.setText(healthLevel==2?"●  Charge critique":healthLevel==1?"●  Charge élevée":healthLevel==0?"●  Fonctionnement normal":"●  Mesure en cours");
    tabletStatus.setTextColor(healthColor(healthLevel));
    metrics[8].setTextColor(healthColor(loadLevel(cpuPercent)));
    metrics[9].setTextColor(healthColor(lowMemory?2:loadLevel(ramPercent)));
    metrics[11].setTextColor(healthColor(thermalSeverity()));
    metrics[4].setTextColor(state==1&&!values[4].equals("—")?(values[4].equals("0")?0xff4ade80:0xfffbbf24):Color.WHITE);
   }
  }
  @Override public void surfaceCreated(SurfaceHolder h){valid=true;start();}
  @Override public void surfaceChanged(SurfaceHolder h,int format,int w,int height){}
  @Override public void surfaceDestroyed(SurfaceHolder h){valid=false;release();}
 }
}
