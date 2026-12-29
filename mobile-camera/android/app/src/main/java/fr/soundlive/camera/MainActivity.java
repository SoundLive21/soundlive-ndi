package fr.soundlive.camera;
import android.Manifest;
import android.content.pm.PackageManager;
import android.content.pm.ActivityInfo;
import android.content.res.Configuration;
import android.media.*;
import android.net.nsd.NsdManager;
import android.net.wifi.WifiManager;
import android.os.*;
import android.util.Size;
import android.hardware.display.DisplayManager;
import android.util.Range;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CaptureRequest;
import androidx.camera.camera2.interop.Camera2CameraControl;
import androidx.camera.camera2.interop.Camera2CameraInfo;
import androidx.camera.camera2.interop.CaptureRequestOptions;
import androidx.camera.camera2.interop.ExperimentalCamera2Interop;
import android.view.*;
import android.widget.*;
import android.graphics.Color;
import android.text.method.LinkMovementMethod;
import android.text.util.Linkify;
import androidx.activity.ComponentActivity;
import androidx.camera.core.*;
import androidx.camera.lifecycle.ProcessCameraProvider;
import androidx.camera.view.PreviewView;
import androidx.camera.core.resolutionselector.*;
import androidx.core.content.ContextCompat;
import java.nio.ByteBuffer;
import java.util.concurrent.*;
import com.google.common.util.concurrent.ListenableFuture;

@ExperimentalCamera2Interop
public class MainActivity extends ComponentActivity {
 static {System.loadLibrary("soundlive_jni");}
 static native boolean open(String n,String configDir);
 static native void close();
 static native String sourceName();
 static native void mute(boolean m);
 static native int connections();
 static native int tally();
 static native long[] transmissionStats();
 static native void imageControls(float brightness,float contrast,float saturation,float gamma,boolean histogram);
 static native int[] histogram();
 private float colorBrightness=0,colorContrast=1,colorSaturation=1,colorGamma=1;
 private boolean histogramEnabled=false;
 private int[] histBins;
 private View histogramView;
 static native boolean video(ByteBuffer b,int w,int h,int row,int pixel,int rotation,int fps);
 static native boolean videoYuv(ByteBuffer y,ByteBuffer u,ByteBuffer v,int w,int h,int yr,int ur,int vr,int yp,int up,int vp,int rotation,int fps);
 private volatile boolean fastYuv=true;
 private volatile int sentWidth=0,sentHeight=0;
 private final java.util.concurrent.atomic.AtomicInteger capturedFrames=new java.util.concurrent.atomic.AtomicInteger(),sensorFrames=new java.util.concurrent.atomic.AtomicInteger(),pacedFrames=new java.util.concurrent.atomic.AtomicInteger();
 private final java.util.concurrent.atomic.AtomicLong ocrMaxNs=new java.util.concurrent.atomic.AtomicLong();
 private String performance="Mesure en cours…";
 private TextView resourceStatus;
 private String resourceText="CPU app — · RAM système —";
 private long resourceAt=-1,resourceCpu=-1;
 private int resourceCores=0;
 // Sample locally, independently of streaming, OCR and the monitoring agent.
 private void updateResources(long tick){
  if(resourceAt>=0&&tick-resourceAt<3000)return;
  long cpu=android.os.Process.getElapsedCpuTime();
  int cores=Math.max(1,Runtime.getRuntime().availableProcessors());
  String cpuText="—",ramText="—";
  if(resourceAt>=0&&resourceCpu>=0&&cpu>=resourceCpu&&tick>resourceAt&&cores==resourceCores){
   double pct=Math.min(100.0,Math.max(0.0,100.0*(cpu-resourceCpu)/(tick-resourceAt)/cores));
   cpuText=String.format(java.util.Locale.FRANCE,"%.1f %%",pct);
  }
  resourceAt=tick;resourceCpu=cpu;resourceCores=cores;
  android.app.ActivityManager am=(android.app.ActivityManager)getSystemService(ACTIVITY_SERVICE);
  if(am!=null){
   android.app.ActivityManager.MemoryInfo m=new android.app.ActivityManager.MemoryInfo();am.getMemoryInfo(m);
   if(m.totalMem>0)ramText=String.format(java.util.Locale.FRANCE,"%.1f %%",Math.min(100.0,Math.max(0.0,100.0*(m.totalMem-m.availMem)/m.totalMem)));
  }
  resourceText="CPU app "+cpuText+" · RAM système "+ramText;
  if(resourceStatus!=null)resourceStatus.setText(resourceText);
 }
 private void resetPerformance(){
  capturedFrames.set(0);sensorFrames.set(0);pacedFrames.set(0);
  ocrMaxNs.set(0);performance="Mesure en cours…";
 }
 private void updatePerformance(long tick){
  if(statsTime==0)statsTime=tick;
  long elapsed=tick-statsTime;if(elapsed<1000)return;
  double scale=1000.0/elapsed;
  long[] transmission=live?transmissionStats():null;
  long sent=0,attempts=0,total=0,max=0,dropped=0,blocked=0;
  if(transmission!=null&&transmission.length==8){sent=transmission[0];attempts=transmission[1];total=transmission[2];max=transmission[3];dropped=transmission[4];sentWidth=(int)transmission[5];sentHeight=(int)transmission[6];blocked=transmission[7];}
  measuredFps=sent*scale;
  double sensor=sensorFrames.getAndSet(0)*scale,capture=capturedFrames.getAndSet(0)*scale,paced=pacedFrames.getAndSet(0)*scale;
  long ocr=ocrMaxNs.getAndSet(0);
  performance=String.format(java.util.Locale.FRANCE,"Capteur %.1f · Capture %.1f · NDI %.1f FPS\nLimite %.1f FPS · Envoi %.1f / %.1f ms (moy./max) · OCR max %.1f ms\nImages remplacées : %d%s",sensor,capture,measuredFps,paced,attempts>0?total/1e6/attempts:0,max/1e6,ocr/1e6,dropped,blocked>=200?" · SDK en attente "+blocked+" ms":"")+"\n"+sensorCadence+(appliedCadence==null?"":" · AE "+appliedCadence);
  statsTime=tick;
 }
 private volatile double measuredFps=0;
 private long statsTime=0;
 static native void audio(float[] a,int n);
 private final ExecutorService frames=Executors.newSingleThreadExecutor();
 private final Handler ui=new Handler(Looper.getMainLooper());
 private volatile boolean live=false,micLive=false;
 private long liveStarted=0;
 private Thread micThread;
 private AudioRecord recorder;
 private final java.util.concurrent.atomic.AtomicInteger micPeak=new java.util.concurrent.atomic.AtomicInteger();
 private View micMeter;private int displayedPeak=0;
 private ProcessCameraProvider provider;
 private ImageAnalysis analysis;
 private Preview preview;
 private Camera camera;
 private boolean manualFocus, manualExposure, aeLock, awbLock, afLock;
 private float focusDistance;
 private volatile float observedFocusDistance=Float.NaN;
 private volatile int observedAfState=-1,observedAfMode=-1;
 private volatile int remoteFocusMode=0;
 private long focusRevision=0;
 private int iso=100, wbMode=CaptureRequest.CONTROL_AWB_MODE_AUTO, flicker=CaptureRequest.CONTROL_AE_ANTIBANDING_MODE_AUTO;
 private long exposureNs=10000000L;
 private int exposureComp=0,noiseMode=-1,edgeMode=-1;
 private boolean stabilization=false;
 private GestureDetector gestures;
 private ScaleGestureDetector pinchZoom;
 private boolean multiTouchGesture=false;
 private TextView focusMarker;
 private FrameLayout cameraRoot;
 private PreviewView view;
 private LinearLayout controls;
 private Button full;
 private android.app.Dialog blackoutDialog;
 private volatile boolean screenBlanked;
 private boolean immersive=false;
 private TextView zoomBadge;
 private TextView batteryBadge,agentBadge;
 private BatteryIcon batteryIcon;
 private TextView thermalBadge;
 private ThermalIcon thermalIcon;
 private long thermalCheckedAt=-1;
 private long batteryCheckedAt=-1;
 private BatteryState batteryState;
 private LinearLayout topStatus;
 private View agentDot,viscaDot;
 private TextView viscaBadge;
 private int safeTopInset=0,safeRightInset=0,safeLeftInset=0;
 private BatteryManager batteryManager;
 private View grid;
 private View tallyBorder;
 private TextView tallyBadge;
 private boolean tallyEnabled=true, tallyVibrate=false;
 private int tallyWidth=4; private volatile int tallyState=0;
 private boolean tallyText=true;
 private boolean gridEnabled=false;
 private Button gridButton;
 private volatile float requestedZoom=1f;
 private final Runnable hideZoom=()->{if(zoomBadge!=null)zoomBadge.setVisibility(View.GONE);};
 private EditText name;
 private Button machineButton,agentButton,ptzButton;
 private MobileAgent agent;
 private long agentTick=0;
 private String agentServer="",agentToken="",agentCA="",activeSource="";
 private boolean agentEnabled=false;
 private boolean debugEnabled=false;
 private long debugTick=0;
 private TextView cameraNameBadge;
 private String machineName;
 private Switch mic,front;
 private Spinner orientation;
 private int orientationMode;
 private DisplayManager displayManager;
 private final DisplayManager.DisplayListener rotationListener=new DisplayManager.DisplayListener(){
 public void onDisplayAdded(int id){}
 public void onDisplayRemoved(int id){}
 public void onDisplayChanged(int id){if(view!=null&&view.getDisplay()!=null&&view.getDisplay().getDisplayId()==id)syncCameraRotation();}
 };
 private Spinner quality;
 private static final class VideoMode {final int w,h,fps;VideoMode(int w,int h,int f){this.w=w;this.h=h;fps=f;}public String toString(){return (h==2160?"4K":h+"p")+" / "+fps+" FPS";}}
 private final java.util.ArrayList<VideoMode> videoModes=new java.util.ArrayList<>();
 private VideoMode requestedMode=new VideoMode(1280,720,25);
 private String lensId="";
 private boolean updatingModes=false;
 private Button start,ocrButton;
 private int displayedOcrState=-1;
 private TextView status;
 private NsdManager nsd;
 private WifiManager.MulticastLock multicast;
 private volatile int fps=25;
 private final FrameCadence cadence=new FrameCadence();
 private Range<Integer> captureRange;
 private volatile String sensorCadence="Capteur : automatique";
 private volatile Range<Integer> appliedCadence;
 private final Runnable monitor=new Runnable(){public void run(){
 long tick=SystemClock.elapsedRealtime();updatePerformance(tick);updateResources(tick);
 if(live){int count=connections(), bits=tally();status.setText("NDI • "+sentWidth+"×"+sentHeight+" • "+String.format(java.util.Locale.FRANCE,"%.1f FPS",measuredFps)+" • "+count+" récepteur(s)\n"+performance);updateTally((bits&2)!=0?3:(bits&1)!=0?2:1);}else {updateTally(0);if(Scoreboard.enabled())status.setText("OCR du tableau actif"+(agentEnabled?"":" · agent à configurer"));else if(status.getText().toString().startsWith("OCR du tableau actif"))status.setText("Hors diffusion");}
 if(dockForeground&&(live||Scoreboard.enabled())&&agentEnabled&&tick-agentTick>=(Scoreboard.enabled()?500:3000)){agentTick=tick;agent.poll(agentServer,agentToken,agentCA,activeSource,machineName,sentWidth,sentHeight,measuredFps,tallyState,connections(),micLive,fastYuv?"UYVY":"BGRA");}
 if(debugEnabled&&live&&tick-debugTick>=3000){debugTick=tick;agent.event("NDI · "+activeSource+" · "+sentWidth+"×"+sentHeight+" · "+String.format(java.util.Locale.ROOT,"%.1f",measuredFps)+" FPS · "+(fastYuv?"UYVY":"BGRA")+" · Tally "+tallyState);}
 updateAgentBadge();refreshOcrButton();Scoreboard.logDiagnostic();
 if(micMeter!=null){displayedPeak=micPeak.getAndSet(0);micMeter.setVisibility(live&&micLive?View.VISIBLE:View.GONE);if(live&&micLive)micMeter.bringToFront();micMeter.invalidate();}
 if(histogramView!=null&&histogramEnabled&&live){histBins=histogram();histogramView.invalidate();}updateBattery();
 ui.postDelayed(this,250);
 }};
 @Override public void onCreate(Bundle savedInstanceState){
 super.onCreate(savedInstanceState);
  ptzDock=new DockSerial(this);autoDock=getPreferences(MODE_PRIVATE).getBoolean("autoDock",true);
 agent=new MobileAgent(this);android.content.SharedPreferences ap=getPreferences(MODE_PRIVATE);Scoreboard.restore(ap);agentServer=ap.getString("agentServer","");agentToken=ap.getString("agentToken","");agentCA=ap.getString("agentCA","");agentEnabled=ap.getBoolean("agentEnabled",false);debugEnabled=ap.getBoolean("agentDebug",false);agent.setDebug(debugEnabled);colorBrightness=ap.getFloat("imageBrightness",0);colorContrast=ap.getFloat("imageContrast",1);colorSaturation=ap.getFloat("imageSaturation",1);colorGamma=ap.getFloat("imageGamma",1);histogramEnabled=ap.getBoolean("imageHistogram",false);
 getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
 nsd=(NsdManager)getSystemService(NSD_SERVICE);
 WifiManager wifi=(WifiManager)getApplicationContext().getSystemService(WIFI_SERVICE);
 if(wifi!=null){multicast=wifi.createMulticastLock("soundlive-ndi");multicast.setReferenceCounted(false);}
 FrameLayout root=new FrameLayout(this);cameraRoot=root;root.setBackgroundColor(Color.BLACK);
 view=new PreviewView(this);view.setScaleType(PreviewView.ScaleType.FIT_CENTER);view.setImplementationMode(PreviewView.ImplementationMode.COMPATIBLE);root.addView(view,new FrameLayout.LayoutParams(-1,-1));
 grid=new View(this){
 private final android.graphics.Paint paint=new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG);
 @Override protected void onDraw(android.graphics.Canvas c){super.onDraw(c);if(!gridEnabled)return;
 android.graphics.RectF bounds=new android.graphics.RectF(0,0,getWidth(),getHeight());
 float aspect=getResources().getConfiguration().orientation==Configuration.ORIENTATION_PORTRAIT?9f/16f:16f/9f;
 if(analysis!=null&&analysis.getResolutionInfo()!=null){androidx.camera.core.ResolutionInfo info=analysis.getResolutionInfo();android.util.Size size=info.getResolution();aspect=info.getRotationDegrees()%180==0?(float)size.getWidth()/size.getHeight():(float)size.getHeight()/size.getWidth();}
 float w=getWidth(),h=getHeight();if(w<=0||h<=0)return;
 if(w/h>aspect){float fitted=h*aspect;bounds.left=(w-fitted)/2;bounds.right=bounds.left+fitted;}else{float fitted=w/aspect;bounds.top=(h-fitted)/2;bounds.bottom=bounds.top+fitted;}
 paint.setColor(0xaaffffff);paint.setStrokeWidth(dp(1));for(int i=1;i<3;i++){float x=bounds.left+bounds.width()*i/3f,y=bounds.top+bounds.height()*i/3f;c.drawLine(x,bounds.top,x,bounds.bottom,paint);c.drawLine(bounds.left,y,bounds.right,y,paint);}
 }};grid.setClickable(false);grid.setFocusable(false);root.addView(grid,new FrameLayout.LayoutParams(-1,-1));
 controls=new LinearLayout(this);controls.setOrientation(LinearLayout.VERTICAL);controls.setPadding(dp(12),dp(6),dp(12),dp(6));controls.setBackground(round(0xe619202c,16));
 FrameLayout.LayoutParams panel=new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM);root.addView(controls,panel);
 TextView title=new TextView(this);title.setText("SOUNDLIVE  /  CAMERA · "+appVersion());title.setTextSize(16);title.setTypeface(null,android.graphics.Typeface.BOLD);title.setTextColor(Color.WHITE);controls.addView(title);
 android.content.SharedPreferences identity=getPreferences(MODE_PRIVATE);
 machineName=identity.getString("ndiMachineName",null);
 if(machineName==null){machineName="CAM-"+java.util.UUID.randomUUID().toString().substring(0,8).toUpperCase(java.util.Locale.ROOT);identity.edit().putString("ndiMachineName",machineName).apply();}
 LinearLayout identityRow=new LinearLayout(this);identityRow.setGravity(Gravity.CENTER_VERTICAL);
 name=new EditText(this);name.setSingleLine(true);name.setHint("Nom de la caméra");name.setText(identity.getString("ndiCameraName","SoundLive "+Build.MODEL));identityRow.addView(name,new LinearLayout.LayoutParams(0,-2,1));
 machineButton=new Button(this);machineButton.setText("NDI : "+machineName);machineButton.setTextSize(11);machineButton.setMaxLines(1);machineButton.setMaxWidth(dp(160));styleButton(machineButton,0xff344256);identityRow.addView(machineButton,new LinearLayout.LayoutParams(-2,-2));controls.addView(identityRow);
 machineButton.setOnClickListener(v->showMachineName());
 name.addTextChangedListener(new android.text.TextWatcher(){public void beforeTextChanged(CharSequence s,int a,int c,int f){}public void onTextChanged(CharSequence s,int a,int b,int c){identity.edit().putString("ndiCameraName",s.toString()).apply();updateCameraNameBadge();}public void afterTextChanged(android.text.Editable e){}});
 LinearLayout switches=new LinearLayout(this);switches.setOrientation(LinearLayout.HORIZONTAL);switches.setGravity(Gravity.CENTER_VERTICAL|Gravity.CENTER_HORIZONTAL);
 mic=new Switch(this);mic.setText("Micro");front=new Switch(this);front.setText("Avant");
 for(Switch s:new Switch[]{mic,front}){s.setSwitchPadding(dp(6));LinearLayout.LayoutParams sp=new LinearLayout.LayoutParams(-2,-2);sp.setMargins(dp(4),0,dp(8),0);switches.addView(s,sp);}
 orientationMode=Math.max(0,Math.min(2,getPreferences(MODE_PRIVATE).getInt("orientationMode",0)));
 orientation=new Spinner(this);orientation.setContentDescription("Orientation de l’écran");orientation.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,new String[]{"Auto","Portrait","Paysage"}));orientation.setSelection(orientationMode);switches.addView(orientation,new LinearLayout.LayoutParams(-2,-2));controls.addView(switches);
 fastYuv=getPreferences(MODE_PRIVATE).getBoolean("fastYuv",true);
 quality=new Spinner(this);for(int h:new int[]{720,1080})for(int f:new int[]{25,30})videoModes.add(new VideoMode(h==720?1280:1920,h,f));quality.setAdapter(new ArrayAdapter<VideoMode>(this,android.R.layout.simple_spinner_dropdown_item,videoModes));controls.addView(quality);
 status=new TextView(this);status.setText("Hors diffusion");
 controls.addView(status);
 resourceStatus=new TextView(this);resourceStatus.setText(resourceText);controls.addView(resourceStatus);
 agentButton=new Button(this);agentButton.setText("Agent");styleButton(agentButton,0xff344256);agentButton.setOnClickListener(v->showAgent());
 LinearLayout captureActions=new LinearLayout(this);captureActions.setOrientation(LinearLayout.HORIZONTAL);captureActions.setGravity(Gravity.CENTER_VERTICAL);
 start=new Button(this);start.setText("▶  Démarrer NDI");styleButton(start,0xff167d57);
 LinearLayout.LayoutParams ndiAction=new LinearLayout.LayoutParams(0,-2,1);ndiAction.setMargins(0,0,dp(3),0);captureActions.addView(start,ndiAction);
 ocrButton=new Button(this);refreshOcrButton();ocrButton.setOnClickListener(v->toggleOcr());
 LinearLayout.LayoutParams ocrAction=new LinearLayout.LayoutParams(0,-2,1);ocrAction.setMargins(dp(3),0,0,0);captureActions.addView(ocrButton,ocrAction);
 controls.addView(captureActions);
 TextView legal=new TextView(this);legal.setText("NDI® is a registered trademark of Vizrt NDI AB. https://ndi.video/");Linkify.addLinks(legal,Linkify.WEB_URLS);legal.setMovementMethod(LinkMovementMethod.getInstance());controls.addView(legal);
 full=new Button(this);full.setText("⛶");full.setContentDescription("Plein écran");styleButton(full,0xdd263345);full.setTextSize(17);full.setMinWidth(dp(36));full.setMinimumWidth(dp(36));
 zoomBadge=new TextView(this);zoomBadge.setTextColor(Color.WHITE);zoomBadge.setTextSize(18);zoomBadge.setPadding(dp(16),dp(8),dp(16),dp(8));zoomBadge.setBackground(round(0xcc101820,24));FrameLayout.LayoutParams zp=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.CENTER_HORIZONTAL);zp.topMargin=dp(55);root.addView(zoomBadge,zp);zoomBadge.setVisibility(View.GONE);
 LinearLayout zoomRow=new LinearLayout(this);Button minus=new Button(this),plus=new Button(this),reset=new Button(this);minus.setText("−");plus.setText("+");reset.setText("1×");for(Button b:new Button[]{minus,reset,plus}){styleButton(b,0xff344256);LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,dp(42),1);lp.setMargins(dp(3),dp(2),dp(3),dp(2));zoomRow.addView(b,lp);}gridButton=new Button(this);gridButton.setText("Grille");styleButton(gridButton,0xff344256);LinearLayout.LayoutParams gp=new LinearLayout.LayoutParams(0,dp(42),1);gp.setMargins(dp(3),dp(2),dp(3),dp(2));zoomRow.addView(gridButton,gp);gridButton.setOnClickListener(v->setGridEnabled(!gridEnabled));controls.addView(zoomRow,Math.max(0,controls.getChildCount()-2));minus.setOnClickListener(v->changeZoom(-1));plus.setOnClickListener(v->changeZoom(1));reset.setOnClickListener(v->applyZoom(1f,true));
 full.setOnClickListener(v->setCameraFullscreen(!immersive));gestures=new GestureDetector(this,new GestureDetector.SimpleOnGestureListener(){
 @Override public boolean onDown(MotionEvent e){return true;}
 @Override public boolean onSingleTapConfirmed(MotionEvent e){focusAt(e.getX(),e.getY());return true;}
 @Override public boolean onDoubleTap(MotionEvent e){setCameraFullscreen(!immersive);return true;}
 });
 pinchZoom=new ScaleGestureDetector(this,new ScaleGestureDetector.SimpleOnScaleGestureListener(){
 @Override public boolean onScaleBegin(ScaleGestureDetector detector){return camera!=null;}
 @Override public boolean onScale(ScaleGestureDetector detector){
 float factor=detector.getScaleFactor();
 if(Float.isNaN(factor)||Float.isInfinite(factor)||factor<=0f)return false;
 // Inverse pinch for two-thumb operation: bring thumbs together to zoom in.
 applyZoom(requestedZoom/factor,true);
 return true;
 }
 });
 pinchZoom.setQuickScaleEnabled(false);
 pinchZoom.setStylusScaleEnabled(false);
 view.setOnTouchListener((v,e)->{
 int action=e.getActionMasked();
 if(action==MotionEvent.ACTION_DOWN)multiTouchGesture=false;
 if(e.getPointerCount()>1&&!multiTouchGesture){
 multiTouchGesture=true;
 MotionEvent cancel=MotionEvent.obtain(e);cancel.setAction(MotionEvent.ACTION_CANCEL);
 gestures.onTouchEvent(cancel);cancel.recycle();
 }
 pinchZoom.onTouchEvent(e);
 if(!multiTouchGesture)gestures.onTouchEvent(e);
 if(action==MotionEvent.ACTION_UP||action==MotionEvent.ACTION_CANCEL)multiTouchGesture=false;
 return true;
 });
 tallyBorder=new View(this);tallyBorder.setClickable(false);tallyBorder.setFocusable(false);root.addView(tallyBorder,new FrameLayout.LayoutParams(-1,-1));
 tallyBadge=new TextView(this);tallyBadge.setTextColor(Color.WHITE);tallyBadge.setTextSize(13);tallyBadge.setTypeface(null,android.graphics.Typeface.BOLD);tallyBadge.setPadding(dp(10),dp(5),dp(10),dp(5));FrameLayout.LayoutParams tp=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.LEFT);tp.setMargins(dp(10),dp(10),dp(10),dp(10));root.addView(tallyBadge,tp);
 Button tallyButton=new Button(this);tallyButton.setText("Tally");styleButton(tallyButton,0xff344256);LinearLayout toolsRow=new LinearLayout(this);Button proButton=new Button(this);proButton.setText("PRO");styleButton(proButton,0xff344256);for(Button item:new Button[]{tallyButton,proButton}){LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,dp(42),1);lp.setMargins(dp(3),0,dp(3),0);toolsRow.addView(item,lp);}Button videoSettings=new Button(this);videoSettings.setText("Image");styleButton(videoSettings,0xff344256);toolsRow.addView(videoSettings,new LinearLayout.LayoutParams(0,dp(42),1));LinearLayout.LayoutParams agentLp=new LinearLayout.LayoutParams(0,dp(42),1);agentLp.setMargins(dp(3),0,0,0);toolsRow.addView(agentButton,agentLp);videoSettings.setOnClickListener(v->showVideoSettings());controls.addView(toolsRow,Math.max(0,controls.getChildCount()-2));tallyButton.setOnClickListener(v->showTallySettings());proButton.setOnClickListener(v->showProSettings());
 android.content.SharedPreferences prefs=getPreferences(MODE_PRIVATE);tallyEnabled=prefs.getBoolean("tallyEnabled",true);tallyText=prefs.getBoolean("tallyText",true);tallyVibrate=prefs.getBoolean("tallyVibrate",false);tallyWidth=prefs.getInt("tallyWidth",4);
 focusMarker=new TextView(this);focusMarker.setGravity(Gravity.CENTER);focusMarker.setText("+");focusMarker.setTextColor(0xffffd54f);android.graphics.drawable.GradientDrawable marker=round(Color.TRANSPARENT,8);marker.setStroke(dp(2),0xffffd54f);focusMarker.setBackground(marker);root.addView(focusMarker,new FrameLayout.LayoutParams(dp(54),dp(54)));focusMarker.setVisibility(View.GONE);
 renderTally();
 batteryManager=(BatteryManager)getSystemService(BATTERY_SERVICE);
 topStatus=new LinearLayout(this);topStatus.setGravity(Gravity.CENTER_VERTICAL);topStatus.setOrientation(LinearLayout.HORIZONTAL);
 LinearLayout badge=new LinearLayout(this);badge.setGravity(Gravity.CENTER_VERTICAL);badge.setPadding(dp(8),dp(6),dp(8),dp(6));badge.setBackground(round(0xcc101820,12));
 agentDot=new View(this);badge.addView(agentDot,new LinearLayout.LayoutParams(dp(8),dp(8)));
 agentBadge=new TextView(this);agentBadge.setText("Agent");agentBadge.setTextColor(Color.WHITE);agentBadge.setTextSize(12);agentBadge.setTypeface(null,android.graphics.Typeface.BOLD);agentBadge.setPadding(dp(4),0,0,0);badge.addView(agentBadge);
 topStatus.addView(badge);
 LinearLayout viscaPill=new LinearLayout(this);viscaPill.setGravity(Gravity.CENTER_VERTICAL);viscaPill.setPadding(dp(6),dp(6),dp(6),dp(6));viscaPill.setBackground(round(0xcc101820,12));
 viscaDot=new View(this);viscaPill.addView(viscaDot,new LinearLayout.LayoutParams(dp(8),dp(8)));
 viscaBadge=new TextView(this);viscaBadge.setText("VISCA");viscaBadge.setTextColor(Color.WHITE);viscaBadge.setTextSize(11);viscaBadge.setTypeface(null,android.graphics.Typeface.BOLD);viscaBadge.setSingleLine(true);viscaBadge.setPadding(dp(3),0,0,0);viscaPill.addView(viscaBadge);
 LinearLayout.LayoutParams vp=new LinearLayout.LayoutParams(-2,-2);vp.leftMargin=dp(3);topStatus.addView(viscaPill,vp);
 refreshViscaButton();
 LinearLayout batteryPill=new LinearLayout(this);batteryPill.setOrientation(LinearLayout.HORIZONTAL);batteryPill.setGravity(Gravity.CENTER_VERTICAL);batteryPill.setPadding(dp(8),dp(6),dp(8),dp(6));batteryPill.setBackground(round(0xcc101820,18));
 batteryIcon=new BatteryIcon();batteryPill.addView(batteryIcon,new LinearLayout.LayoutParams(dp(20),dp(14)));
 batteryBadge=new TextView(this);batteryBadge.setTextSize(12);batteryBadge.setTypeface(null,android.graphics.Typeface.BOLD);batteryBadge.setPadding(dp(4),0,0,0);batteryBadge.setSingleLine(true);batteryPill.addView(batteryBadge,new LinearLayout.LayoutParams(-2,-2));
 LinearLayout.LayoutParams bp=new LinearLayout.LayoutParams(-2,-2);bp.setMargins(dp(4),0,dp(4),0);topStatus.addView(batteryPill,bp);
 LinearLayout thermalPill=new LinearLayout(this);thermalPill.setGravity(Gravity.CENTER_VERTICAL);thermalPill.setPadding(dp(6),dp(6),dp(6),dp(6));thermalPill.setBackground(round(0xcc101820,18));
 thermalIcon=new ThermalIcon();thermalPill.addView(thermalIcon,new LinearLayout.LayoutParams(dp(12),dp(15)));
 thermalBadge=new TextView(this);thermalBadge.setTextSize(12);thermalBadge.setTypeface(null,android.graphics.Typeface.BOLD);thermalBadge.setSingleLine(true);thermalBadge.setPadding(dp(3),0,0,0);thermalPill.addView(thermalBadge,new LinearLayout.LayoutParams(-2,-2));
 LinearLayout.LayoutParams thermalLp=new LinearLayout.LayoutParams(-2,-2);thermalLp.rightMargin=dp(4);topStatus.addView(thermalPill,thermalLp);
 ImageButton power=new ImageButton(this);power.setImageResource(R.drawable.ic_screen_power);power.setScaleType(ImageView.ScaleType.CENTER_INSIDE);power.setContentDescription("Éteindre l’écran");power.setTooltipText("Éteindre l’écran");power.setBackground(new android.graphics.drawable.RippleDrawable(android.content.res.ColorStateList.valueOf(0x33ffffff),round(0xdd2563eb,12),null));power.setPadding(dp(9),dp(9),dp(9),dp(9));power.setOnClickListener(v->setScreenBlanked(true));topStatus.addView(power,new LinearLayout.LayoutParams(dp(40),dp(40)));
 topStatus.addView(full,new LinearLayout.LayoutParams(dp(36),dp(40)));
 FrameLayout.LayoutParams top=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.RIGHT);top.setMargins(dp(8),dp(12),dp(8),0);root.addView(topStatus,top);updateAgentBadge();
 root.setOnApplyWindowInsetsListener((v,insets)->{
  int insetTop,insetLeft,insetRight;
  if(Build.VERSION.SDK_INT>=30){
   android.graphics.Insets safe=insets.getInsets(WindowInsets.Type.statusBars()|WindowInsets.Type.navigationBars()|WindowInsets.Type.displayCutout());
   insetTop=safe.top;insetLeft=safe.left;insetRight=safe.right;
  }else{
   insetTop=insets.getSystemWindowInsetTop();insetLeft=insets.getSystemWindowInsetLeft();insetRight=insets.getSystemWindowInsetRight();
   if(Build.VERSION.SDK_INT>=28&&insets.getDisplayCutout()!=null){DisplayCutout cut=insets.getDisplayCutout();insetTop=Math.max(insetTop,cut.getSafeInsetTop());insetLeft=Math.max(insetLeft,cut.getSafeInsetLeft());insetRight=Math.max(insetRight,cut.getSafeInsetRight());}
  }
  safeTopInset=insetTop;safeLeftInset=insetLeft;safeRightInset=insetRight;layoutTopStatus();return insets;
 });
 root.requestApplyInsets();
 root.addOnLayoutChangeListener((v,l,t,rr,b,ol,ot,orr,ob)->fitStatusBadges());topStatus.addOnLayoutChangeListener((v,l,t,rr,b,ol,ot,orr,ob)->fitStatusBadges());tallyBadge.addOnLayoutChangeListener((v,l,t,rr,b,ol,ot,orr,ob)->fitStatusBadges());
 cameraNameBadge=new TextView(this);cameraNameBadge.setTextColor(Color.WHITE);cameraNameBadge.setTextSize(15);cameraNameBadge.setTypeface(null,android.graphics.Typeface.BOLD);cameraNameBadge.setGravity(Gravity.CENTER);cameraNameBadge.setMaxLines(1);cameraNameBadge.setEllipsize(android.text.TextUtils.TruncateAt.END);cameraNameBadge.setPadding(dp(14),dp(8),dp(14),dp(8));cameraNameBadge.setBackground(round(0xcc101820,12));FrameLayout.LayoutParams np=new FrameLayout.LayoutParams(-2,-2,Gravity.BOTTOM|Gravity.CENTER_HORIZONTAL);np.setMargins(dp(12),0,dp(12),dp(16));root.addView(cameraNameBadge,np);cameraNameBadge.setVisibility(View.GONE);updateCameraNameBadge();
 histogramView=new View(this){
 final android.graphics.Paint p=new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG);
 @Override protected void onDraw(android.graphics.Canvas c){super.onDraw(c);if(histBins==null)return;int max=1;for(int n:histBins)max=Math.max(max,n);
 p.setColor(0xbb000000);c.drawRoundRect(0,0,getWidth(),getHeight(),dp(8),dp(8),p);p.setColor(0xeeffffff);float left=dp(5),top=dp(7),bottom=getHeight()-dp(6),bar=(getWidth()-2*left)/64f;for(int i=0;i<64;i++){float h=(bottom-top)*histBins[i]/max;c.drawRect(left+i*bar,bottom-h,left+(i+1)*bar,bottom,p);}
 }};histogramView.setClickable(false);FrameLayout.LayoutParams hp=new FrameLayout.LayoutParams(dp(145),dp(72),Gravity.TOP|Gravity.LEFT);hp.setMargins(dp(10),dp(48),0,0);root.addView(histogramView,hp);histogramView.setVisibility(View.GONE);
 updateBattery();
 ptzButton=new Button(this);ptzButton.setText("PTZ / VISCA");refreshViscaButton();ptzButton.setOnClickListener(v->showPtz());controls.addView(ptzButton,Math.max(0,controls.getChildCount()-2));
 micMeter=new View(this){
   final android.graphics.Paint pen=new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG);
   @Override protected void onDraw(android.graphics.Canvas c){
    super.onDraw(c);float w=getWidth(),h=getHeight();pen.setColor(0xdd101820);c.drawRoundRect(0,0,w,h,dp(6),dp(6),pen);
    float db=displayedPeak>0?(float)(20*Math.log10(displayedPeak/1000.0)):-60;
    float level=Math.max(0,Math.min(1,(db+60)/60));float top=dp(5),height=h-dp(10);
    for(int k=0;k<18;k++){pen.setColor(level>k/18f?(k>=16?0xffef4444:k>=13?0xfffbbf24:0xff22c55e):0xff303a47);c.drawRoundRect(dp(4),top+height-(k+1)*height/18,w-dp(4),top+height-k*height/18-1,dp(1),dp(1),pen);}
   }
  };
  FrameLayout.LayoutParams audioLp=new FrameLayout.LayoutParams(dp(23),dp(105),Gravity.RIGHT|Gravity.CENTER_VERTICAL);audioLp.rightMargin=dp(10);root.addView(micMeter,audioLp);micMeter.setVisibility(View.GONE);
  setContentView(root);
 start.setOnClickListener(v->{if(live)stop();else begin();});
 front.setOnCheckedChangeListener((v,c)->{requestedZoom=1f;lensId="";resetProValues();requestedMode=new VideoMode(1280,720,25);bind();});
 orientation.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener(){public void onItemSelected(AdapterView<?> parent,View item,int position,long id){if(position==orientationMode)return;orientationMode=position;getPreferences(MODE_PRIVATE).edit().putInt("orientationMode",position).apply();applyScreenOrientation();}public void onNothingSelected(AdapterView<?> parent){}});
 mic.setOnCheckedChangeListener((v,c)->{if(!live)return;if(c){if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED){requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO},2);}else startMic();}else stopMic();});
 quality.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener(){public void onItemSelected(AdapterView<?> p,View v,int i,long id){if(updatingModes||i<0||i>=videoModes.size())return;VideoMode next=videoModes.get(i);if(next.w==requestedMode.w&&next.h==requestedMode.h&&next.fps==requestedMode.fps)return;requestedMode=next;bind();}public void onNothingSelected(AdapterView<?> p){}});
 displayManager=(DisplayManager)getSystemService(DISPLAY_SERVICE);if(displayManager!=null)displayManager.registerDisplayListener(rotationListener,ui);
 applyScreenOrientation();
 if(checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED)requestPermissions(new String[]{Manifest.permission.CAMERA},1);else initCamera();
 ui.post(monitor);
 }
 private void resetProValues(){remoteFocusMode=0;focusRevision++;exposureComp=0;noiseMode=-1;edgeMode=-1;stabilization=false;manualFocus=false;manualExposure=false;aeLock=false;awbLock=false;afLock=false;focusDistance=0;iso=100;exposureNs=10000000L;wbMode=CaptureRequest.CONTROL_AWB_MODE_AUTO;flicker=CaptureRequest.CONTROL_AE_ANTIBANDING_MODE_AUTO;}
 private <T> T characteristic(CameraCharacteristics.Key<T> key){return camera==null?null:Camera2CameraInfo.from(camera.getCameraInfo()).getCameraCharacteristic(key);}
 private boolean hasMode(int[] modes,int value){if(modes!=null)for(int mode:modes)if(mode==value)return true;return false;}
 private boolean manualSensor(){return hasMode(characteristic(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES),CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES_MANUAL_SENSOR);}
 private ListenableFuture<Void> applyPro(){
 if(camera==null)return null;
 CaptureRequestOptions.Builder b=new CaptureRequestOptions.Builder();
 Float maxFocus=characteristic(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE);
 if(manualFocus&&maxFocus!=null&&maxFocus>0){b.setCaptureRequestOption(CaptureRequest.CONTROL_AF_MODE,CaptureRequest.CONTROL_AF_MODE_OFF);b.setCaptureRequestOption(CaptureRequest.LENS_FOCUS_DISTANCE,Math.max(0,Math.min(maxFocus,focusDistance)));}
 Range<Integer> ir=characteristic(CameraCharacteristics.SENSOR_INFO_SENSITIVITY_RANGE);Range<Long> er=characteristic(CameraCharacteristics.SENSOR_INFO_EXPOSURE_TIME_RANGE);
 if(manualExposure&&manualSensor()&&ir!=null&&er!=null){long limit=Math.min(er.getUpper(),1000000000L/fps);b.setCaptureRequestOption(CaptureRequest.CONTROL_AE_MODE,CaptureRequest.CONTROL_AE_MODE_OFF);b.setCaptureRequestOption(CaptureRequest.SENSOR_SENSITIVITY,ir.clamp(iso));b.setCaptureRequestOption(CaptureRequest.SENSOR_EXPOSURE_TIME,er.clamp(Math.min(exposureNs,limit)));
 if(fps==25){Long maxDuration=characteristic(CameraCharacteristics.SENSOR_INFO_MAX_FRAME_DURATION);if(maxDuration!=null&&maxDuration>=40_000_000L)b.setCaptureRequestOption(CaptureRequest.SENSOR_FRAME_DURATION,40_000_000L);}
 }
 else if(Boolean.TRUE.equals(characteristic(CameraCharacteristics.CONTROL_AE_LOCK_AVAILABLE)))b.setCaptureRequestOption(CaptureRequest.CONTROL_AE_LOCK,aeLock);
 if(!manualExposure&&captureRange!=null)b.setCaptureRequestOption(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE,captureRange);
 if(hasMode(characteristic(CameraCharacteristics.CONTROL_AWB_AVAILABLE_MODES),wbMode))b.setCaptureRequestOption(CaptureRequest.CONTROL_AWB_MODE,wbMode);
 if(Boolean.TRUE.equals(characteristic(CameraCharacteristics.CONTROL_AWB_LOCK_AVAILABLE)))b.setCaptureRequestOption(CaptureRequest.CONTROL_AWB_LOCK,awbLock);
 if(hasMode(characteristic(CameraCharacteristics.CONTROL_AE_AVAILABLE_ANTIBANDING_MODES),flicker))b.setCaptureRequestOption(CaptureRequest.CONTROL_AE_ANTIBANDING_MODE,flicker);
 if(!manualExposure){Range<Integer> ev=characteristic(CameraCharacteristics.CONTROL_AE_COMPENSATION_RANGE);if(ev!=null)b.setCaptureRequestOption(CaptureRequest.CONTROL_AE_EXPOSURE_COMPENSATION,ev.clamp(exposureComp));}
 if(hasMode(characteristic(CameraCharacteristics.NOISE_REDUCTION_AVAILABLE_NOISE_REDUCTION_MODES),noiseMode))b.setCaptureRequestOption(CaptureRequest.NOISE_REDUCTION_MODE,noiseMode);
 if(hasMode(characteristic(CameraCharacteristics.EDGE_AVAILABLE_EDGE_MODES),edgeMode))b.setCaptureRequestOption(CaptureRequest.EDGE_MODE,edgeMode);
 int stab=stabilization?CaptureRequest.CONTROL_VIDEO_STABILIZATION_MODE_ON:CaptureRequest.CONTROL_VIDEO_STABILIZATION_MODE_OFF;
 if(hasMode(characteristic(CameraCharacteristics.CONTROL_AVAILABLE_VIDEO_STABILIZATION_MODES),stab))b.setCaptureRequestOption(CaptureRequest.CONTROL_VIDEO_STABILIZATION_MODE,stab);
 ListenableFuture<Void> f=Camera2CameraControl.from(camera.getCameraControl()).setCaptureRequestOptions(b.build());
 f.addListener(()->{try{f.get();}catch(java.util.concurrent.CancellationException ignored){}catch(Exception e){if(!(e.getCause() instanceof CameraControl.OperationCanceledException))Toast.makeText(this,"Réglage PRO non appliqué",Toast.LENGTH_SHORT).show();}},ContextCompat.getMainExecutor(this));
 return f;
 }
 // SoundLive image controls: descriptors {id,min,max,value,allowedMask}; -1 mask means a range.
 private volatile int measuredIso=0;
 private volatile long measuredExposure=0;
 private int modeMask(int[] modes,int max){int mask=0;if(modes!=null)for(int v:modes)if(v>=0&&v<=max)mask|=1<<v;return mask;}
 private int[] imageRange(int id,int lo,int hi,int value){return new int[]{id,lo,hi,Math.max(lo,Math.min(hi,value)),-1};}
 private int[] imageEnum(int id,int mask,int value){
  if(mask==0)return null;
  if(value<0||value>30||(mask&(1<<value))==0)value=Integer.numberOfTrailingZeros(mask);
  return new int[]{id,0,30,value,mask};
 }
 private int[][] imageSettings(int group){
  if(camera==null)return null;
  java.util.ArrayList<int[]> list=new java.util.ArrayList<>();
  if(group==1){
   Range<Integer> ir=characteristic(CameraCharacteristics.SENSOR_INFO_SENSITIVITY_RANGE);
   Range<Long> er=characteristic(CameraCharacteristics.SENSOR_INFO_EXPOSURE_TIME_RANGE);
   long top=er==null?0:Math.min(er.getUpper(),1000000000L/Math.max(1,fps));
   if(manualSensor()&&ir!=null&&er!=null&&top>=er.getLower()&&top<=Integer.MAX_VALUE&&hasMode(characteristic(CameraCharacteristics.CONTROL_AE_AVAILABLE_MODES),0)){
    list.add(imageEnum(1,3,manualExposure?1:0));
    list.add(imageRange(2,ir.getLower(),ir.getUpper(),manualExposure||measuredIso<=0?iso:measuredIso));
    list.add(imageRange(3,(int)(long)er.getLower(),(int)top,(int)Math.min(Integer.MAX_VALUE,manualExposure||measuredExposure<=0?exposureNs:measuredExposure)));
   }
   if(Boolean.TRUE.equals(characteristic(CameraCharacteristics.CONTROL_AE_LOCK_AVAILABLE)))list.add(imageEnum(4,3,aeLock?1:0));
   Range<Integer> ev=characteristic(CameraCharacteristics.CONTROL_AE_COMPENSATION_RANGE);
   if(ev!=null&&ev.getUpper()>ev.getLower()){
    list.add(imageRange(5,ev.getLower(),ev.getUpper(),exposureComp));
    android.util.Rational step=characteristic(CameraCharacteristics.CONTROL_AE_COMPENSATION_STEP);
    if(step!=null&&step.floatValue()>0)list.add(imageRange(12,0,10000,Math.round(step.floatValue()*1000)));
   }
  }else if(group==2){
   list.add(imageEnum(6,modeMask(characteristic(CameraCharacteristics.CONTROL_AWB_AVAILABLE_MODES),8)&0x1fe,wbMode));
   if(Boolean.TRUE.equals(characteristic(CameraCharacteristics.CONTROL_AWB_LOCK_AVAILABLE)))list.add(imageEnum(7,3,awbLock?1:0));
  }else if(group==3){
   list.add(imageEnum(8,modeMask(characteristic(CameraCharacteristics.CONTROL_AE_AVAILABLE_ANTIBANDING_MODES),3),flicker));
   // 0=automatic default, 1..3=OFF/FAST/HIGH_QUALITY.
   int noise=modeMask(characteristic(CameraCharacteristics.NOISE_REDUCTION_AVAILABLE_NOISE_REDUCTION_MODES),2);
   int edge=modeMask(characteristic(CameraCharacteristics.EDGE_AVAILABLE_EDGE_MODES),2);
   if(noise!=0)list.add(imageEnum(9,1|(noise<<1),noiseMode+1));
   if(edge!=0)list.add(imageEnum(10,1|(edge<<1),edgeMode+1));
   if(hasMode(characteristic(CameraCharacteristics.CONTROL_AVAILABLE_VIDEO_STABILIZATION_MODES),1))list.add(imageEnum(11,3,stabilization?1:0));
  }else return null;
  list.removeAll(java.util.Collections.singleton(null));
  return list.toArray(new int[0][]);
 }
 private ListenableFuture<Void> changeImageSettings(int group,int[][] values){
  int[][] descriptors=imageSettings(group);if(descriptors==null)return null;
  java.util.HashSet<Integer> seen=new java.util.HashSet<>();
  for(int[] pair:values){
   if(pair.length!=2||pair[0]==12||!seen.add(pair[0]))return null;
   int[] d=null;for(int[] candidate:descriptors)if(candidate[0]==pair[0]){d=candidate;break;}
   int v=pair[1];if(d==null||v<d[1]||v>d[2]||(d[4]!=-1&&(v>30||(d[4]&(1<<v))==0)))return null;
  }
  for(int[] p:values){int v=p[1];switch(p[0]){
   case 1:manualExposure=v==1;break;case 2:iso=v;break;case 3:exposureNs=v;break;
   case 4:aeLock=v==1;break;case 5:exposureComp=v;break;case 6:wbMode=v;break;
   case 7:awbLock=v==1;break;case 8:flicker=v;break;case 9:noiseMode=v-1;break;
   case 10:edgeMode=v-1;break;case 11:stabilization=v==1;break;
  }}
  if(manualExposure)aeLock=false;
  if(wbMode!=CaptureRequest.CONTROL_AWB_MODE_AUTO)awbLock=false;
  return applyPro();
 }
 private void focusAt(float x,float y){
 if(camera==null||manualFocus||afLock||remoteFocusMode==4)return;
 remoteFocusMode=0;focusRevision++;
 MeteringPoint p=view.getMeteringPointFactory().createPoint(x,y);
 FocusMeteringAction.Builder builder=new FocusMeteringAction.Builder(p,FocusMeteringAction.FLAG_AF);
 if(!aeLock&&!manualExposure)builder.addPoint(p,FocusMeteringAction.FLAG_AE);
 FocusMeteringAction action=builder.setAutoCancelDuration(3,TimeUnit.SECONDS).build();
 if(!camera.getCameraInfo().isFocusMeteringSupported(action))return;
 FrameLayout.LayoutParams lp=(FrameLayout.LayoutParams)focusMarker.getLayoutParams();lp.leftMargin=Math.round(x-dp(27));lp.topMargin=Math.round(y-dp(27));focusMarker.setLayoutParams(lp);focusMarker.setVisibility(View.VISIBLE);focusMarker.postDelayed(()->focusMarker.setVisibility(View.GONE),1000);
 camera.getCameraControl().startFocusAndMetering(action);
 }
 private Switch proSwitch(LinearLayout box,String title,boolean value,boolean supported){Switch sw=new Switch(this);sw.setText(title);sw.setChecked(value&&supported);sw.setEnabled(supported);box.addView(sw);return sw;}
 private SeekBar proSlider(LinearLayout box,String title,int max,int value,boolean enabled,java.util.function.IntFunction<String> format){TextView label=new TextView(this);label.setText(title+" : "+format.apply(value));box.addView(label);SeekBar bar=new SeekBar(this);bar.setMax(Math.max(1,max));bar.setProgress(value);bar.setEnabled(enabled);box.addView(bar);bar.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){public void onProgressChanged(SeekBar b,int v,boolean user){label.setText(title+" : "+format.apply(v));}public void onStartTrackingTouch(SeekBar b){}public void onStopTrackingTouch(SeekBar b){}});return bar;}
 private void showProSettings(){
 if(camera==null)return;
 ScrollView scroll=new ScrollView(this);LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(20),dp(8),dp(20),dp(8));scroll.addView(box);
 TextView intro=new TextView(this);intro.setText("Appui : autofocus • Double appui : plein écran • Rapprocher deux doigts : zoom avant • Écarter : zoom arrière");box.addView(intro);
 Float focusMax=characteristic(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE);float mf=focusMax==null?0:focusMax;
 Switch focus=proSwitch(box,"Mise au point manuelle",manualFocus,mf>0);
 SeekBar distance=proSlider(box,"Distance focale",100,mf>0?Math.round(focusDistance/mf*100):0,focus.isChecked(),v->v==0?"∞":String.format(java.util.Locale.FRANCE,"%.2f m",1f/(mf*v/100f)));
 Switch lockAF=proSwitch(box,"Verrouiller autofocus (AF-L)",afLock,mf>0);
 focus.setOnCheckedChangeListener((v,c)->{distance.setEnabled(c);lockAF.setEnabled(!c&&mf>0);if(c)lockAF.setChecked(false);});
 Range<Integer> ir=characteristic(CameraCharacteristics.SENSOR_INFO_SENSITIVITY_RANGE);Range<Long> er=characteristic(CameraCharacteristics.SENSOR_INFO_EXPOSURE_TIME_RANGE);boolean sensor=manualSensor()&&ir!=null&&er!=null;
 Switch exposure=proSwitch(box,"Exposition manuelle",manualExposure,sensor);
 int lo=ir==null?100:ir.getLower(),hi=ir==null?100:ir.getUpper();
 SeekBar sensitivity=proSlider(box,"ISO",hi-lo,Math.max(0,Math.min(hi-lo,iso-lo)),exposure.isChecked(),v->String.valueOf(lo+v));
 long minNs=er==null?1000000L:er.getLower(),maxNs=er==null?10000000L:Math.max(minNs,Math.min(er.getUpper(),1000000000L/fps));
 SeekBar shutter=proSlider(box,"Obturation",100,Math.max(0,Math.min(100,(int)Math.round(100.0*Math.log(Math.max(minNs,Math.min(maxNs,exposureNs))/(double)minNs)/Math.max(0.000001,Math.log(maxNs/(double)minNs))))),exposure.isChecked(),v->String.format(java.util.Locale.FRANCE,"1/%.0f s",1e9/(minNs*Math.pow(maxNs/(double)minNs,v/100.0))));
 boolean aeSupported=Boolean.TRUE.equals(characteristic(CameraCharacteristics.CONTROL_AE_LOCK_AVAILABLE));
 Switch lockAE=proSwitch(box,"Verrouiller exposition (AE-L)",aeLock,aeSupported);
 exposure.setOnCheckedChangeListener((v,c)->{sensitivity.setEnabled(c);shutter.setEnabled(c);lockAE.setEnabled(!c&&aeSupported);if(c)lockAE.setChecked(false);});
 TextView wbl=new TextView(this);wbl.setText("Balance des blancs");box.addView(wbl);
 java.util.ArrayList<Integer> wbValues=new java.util.ArrayList<>();java.util.ArrayList<String> wbNames=new java.util.ArrayList<>();
 int[] modes={1,2,3,4,5,6,7,8};String[] names={"Auto","Incandescent","Fluorescent","Fluorescent chaud","Soleil","Nuageux","Crépuscule","Ombre"};
 for(int i=0;i<modes.length;i++)if(hasMode(characteristic(CameraCharacteristics.CONTROL_AWB_AVAILABLE_MODES),modes[i])){wbValues.add(modes[i]);wbNames.add(names[i]);}
 if(wbValues.isEmpty()){wbValues.add(1);wbNames.add("Auto");}
 Spinner wb=new Spinner(this);wb.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,wbNames));wb.setSelection(Math.max(0,wbValues.indexOf(wbMode)));box.addView(wb);
 Switch lockWB=proSwitch(box,"Verrouiller balance des blancs (AWB-L)",awbLock,Boolean.TRUE.equals(characteristic(CameraCharacteristics.CONTROL_AWB_LOCK_AVAILABLE)));
 TextView fl=new TextView(this);fl.setText("Anti-scintillement (exposition auto)");box.addView(fl);
 java.util.ArrayList<Integer> flickerValues=new java.util.ArrayList<>();java.util.ArrayList<String> flickerNames=new java.util.ArrayList<>();String[] fn={"Désactivé","50 Hz","60 Hz","Auto"};
 for(int i=0;i<4;i++)if(hasMode(characteristic(CameraCharacteristics.CONTROL_AE_AVAILABLE_ANTIBANDING_MODES),i)){flickerValues.add(i);flickerNames.add(fn[i]);}
 if(flickerValues.isEmpty()){flickerValues.add(3);flickerNames.add("Auto");}
 Spinner anti=new Spinner(this);anti.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,flickerNames));anti.setSelection(Math.max(0,flickerValues.indexOf(flicker)));box.addView(anti);
 Range<Integer> ev=characteristic(CameraCharacteristics.CONTROL_AE_COMPENSATION_RANGE);int evLo=ev==null?0:ev.getLower(),evHi=ev==null?0:ev.getUpper();
 android.util.Rational evStep=characteristic(CameraCharacteristics.CONTROL_AE_COMPENSATION_STEP);float step=evStep==null?0:evStep.floatValue();
 SeekBar evSlider=proSlider(box,"Compensation d’exposition",evHi-evLo,Math.max(0,Math.min(evHi-evLo,exposureComp-evLo)),evHi>evLo,v->String.format(java.util.Locale.FRANCE,"%+.1f EV",(evLo+v)*step));
 java.util.ArrayList<Integer> nr=new java.util.ArrayList<>(),ed=new java.util.ArrayList<>();java.util.ArrayList<String> nrLabels=new java.util.ArrayList<>(),edLabels=new java.util.ArrayList<>();
 nr.add(-1);nrLabels.add("Auto");ed.add(-1);edLabels.add("Auto");
 for(int v:new int[]{0,1,2}){if(hasMode(characteristic(CameraCharacteristics.NOISE_REDUCTION_AVAILABLE_NOISE_REDUCTION_MODES),v)){nr.add(v);nrLabels.add(new String[]{"Désactivée","Rapide","Haute qualité"}[v]);}if(hasMode(characteristic(CameraCharacteristics.EDGE_AVAILABLE_EDGE_MODES),v)){ed.add(v);edLabels.add(new String[]{"Désactivée","Rapide","Haute qualité"}[v]);}}
 TextView nl=new TextView(this);nl.setText("Réduction du bruit");box.addView(nl);Spinner noise=new Spinner(this);noise.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,nrLabels));noise.setSelection(Math.max(0,nr.indexOf(noiseMode)));noise.setEnabled(nr.size()>1);box.addView(noise);
 TextView el=new TextView(this);el.setText("Netteté (traitement du capteur)");box.addView(el);Spinner edge=new Spinner(this);edge.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,edLabels));edge.setSelection(Math.max(0,ed.indexOf(edgeMode)));edge.setEnabled(ed.size()>1);box.addView(edge);
 Switch stab=proSwitch(box,"Stabilisation vidéo",stabilization,hasMode(characteristic(CameraCharacteristics.CONTROL_AVAILABLE_VIDEO_STABILIZATION_MODES),CaptureRequest.CONTROL_VIDEO_STABILIZATION_MODE_ON));
 new android.app.AlertDialog.Builder(this).setTitle("Réglages PRO").setView(scroll).setNeutralButton("Tout en auto",(d,w)->{resetProValues();camera.getCameraControl().cancelFocusAndMetering();applyPro();}).setNegativeButton("Annuler",null).setPositiveButton("Appliquer",(d,w)->{
 exposureComp=evLo+evSlider.getProgress();noiseMode=nr.get(noise.getSelectedItemPosition());edgeMode=ed.get(edge.getSelectedItemPosition());stabilization=stab.isChecked();
 remoteFocusMode=0;focusRevision++;manualFocus=focus.isChecked();focusDistance=mf*distance.getProgress()/100f;manualExposure=exposure.isChecked();iso=lo+sensitivity.getProgress();exposureNs=Math.round(minNs*Math.pow(maxNs/(double)minNs,shutter.getProgress()/100.0));aeLock=!manualExposure&&lockAE.isChecked();awbLock=lockWB.isChecked();wbMode=wbValues.get(wb.getSelectedItemPosition());flicker=flickerValues.get(anti.getSelectedItemPosition());afLock=!manualFocus&&lockAF.isChecked();
 camera.getCameraControl().cancelFocusAndMetering();applyPro();
 if(afLock){MeteringPoint p=view.getMeteringPointFactory().createPoint(view.getWidth()/2f,view.getHeight()/2f);FocusMeteringAction a=new FocusMeteringAction.Builder(p,FocusMeteringAction.FLAG_AF).disableAutoCancel().build();if(camera.getCameraInfo().isFocusMeteringSupported(a))camera.getCameraControl().startFocusAndMetering(a);}
 }).show();
 }
 private void updateTally(int state){
 if(state==tallyState)return;
 if(state==3&&tallyEnabled&&tallyVibrate&&tallyState!=3)tallyBadge.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS);
 tallyState=state;renderTally();
 }
 private void renderTally(){
 if(tallyBorder==null)return;
 int[] colors={0xff454b55,0xff9ca3af,0xff19bd68,0xffec303d};
 String[] labels={"ARRÊT","DISPONIBLE","PRÉVISUALISATION","À L’ANTENNE"};
 int color=colors[tallyState];
 android.graphics.drawable.GradientDrawable border=new android.graphics.drawable.GradientDrawable();border.setColor(Color.TRANSPARENT);border.setStroke(dp(tallyWidth),color);tallyBorder.setBackground(border);
 tallyBorder.setVisibility(tallyEnabled?View.VISIBLE:View.GONE);
 tallyBadge.setText(labels[tallyState]);tallyBadge.setBackground(round(tallyState==1?0xff606873:color,8));tallyBadge.setVisibility(tallyEnabled&&tallyText?View.VISIBLE:View.GONE);fitStatusBadges();
 }
 private void saveTally(){getPreferences(MODE_PRIVATE).edit().putBoolean("tallyEnabled",tallyEnabled).putBoolean("tallyText",tallyText).putBoolean("tallyVibrate",tallyVibrate).putInt("tallyWidth",tallyWidth).apply();renderTally();}
 private void showTallySettings(){
 LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(20),dp(8),dp(20),dp(8));
 Switch enabled=new Switch(this),label=new Switch(this),vibrate=new Switch(this);enabled.setText("Afficher le Tally");label.setText("Afficher le statut");vibrate.setText("Vibration à l’antenne");enabled.setChecked(tallyEnabled);label.setChecked(tallyText);android.os.Vibrator hardware=(android.os.Vibrator)getSystemService(VIBRATOR_SERVICE);boolean hasHaptic=hardware!=null&&hardware.hasVibrator();vibrate.setChecked(tallyVibrate&&hasHaptic);vibrate.setEnabled(hasHaptic);if(!hasHaptic)vibrate.setText("Vibration indisponible sur cet appareil");
 for(Switch item:new Switch[]{enabled,label,vibrate})box.addView(item);
 TextView caption=new TextView(this);caption.setText("Épaisseur de la bordure");box.addView(caption);
 Spinner widths=new Spinner(this);widths.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,new String[]{"2 dp","4 dp","6 dp","10 dp"}));int[] values={2,4,6,10};for(int i=0;i<values.length;i++)if(values[i]==tallyWidth)widths.setSelection(i);box.addView(widths);
 new android.app.AlertDialog.Builder(this).setTitle("Tally NDI").setView(box).setNegativeButton("Annuler",null).setPositiveButton("Appliquer",(d,w)->{tallyEnabled=enabled.isChecked();tallyText=label.isChecked();tallyVibrate=vibrate.isChecked();tallyWidth=values[widths.getSelectedItemPosition()];saveTally();}).show();
 }
 private int dp(float v){return Math.round(v*getResources().getDisplayMetrics().density);}
 private android.graphics.drawable.GradientDrawable round(int color,int radius){android.graphics.drawable.GradientDrawable d=new android.graphics.drawable.GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));return d;}
 private String appVersion(){try{return getPackageManager().getPackageInfo(getPackageName(),0).versionName;}catch(Exception e){return "—";}}
 private void refreshOcrButton(){
  if(ocrButton==null)return;
  int activity=Scoreboard.activity();
  if(displayedOcrState==activity)return;
  displayedOcrState=activity;
  String label=activity==1?"OCR actif":activity==2?"OCR · Recherche":activity==3?"OCR · Non détecté":"Démarrer OCR";
  ocrButton.setText(activity==0?"▶  "+label:"■  "+label);
  ocrButton.setContentDescription(label+(activity==0?", démarrer":", arrêter"));
  styleButton(ocrButton,activity==1?0xff167d57:activity==2?0xffb66a14:activity==3?0xffbe343c:0xff344256);
 }
 private void toggleOcr(){
  boolean desired=!Scoreboard.enabled();
  if(!Scoreboard.setEnabled(getPreferences(MODE_PRIVATE),desired)){
   Toast.makeText(this,"Définis et enregistre au moins une zone OCR dans PTZ.",Toast.LENGTH_LONG).show();
   return;
  }
  refreshOcrButton();updateAgentBadge();agentTick=0;
  if(!desired&&!live)agent.stop();
 }
 private void styleButton(Button b,int color){b.setAllCaps(false);b.setTextColor(Color.WHITE);b.setTextSize(14);b.setTypeface(null,android.graphics.Typeface.BOLD);b.setMinHeight(dp(40));b.setMinimumHeight(dp(40));b.setPadding(dp(10),dp(4),dp(10),dp(4));b.setBackground(new android.graphics.drawable.RippleDrawable(android.content.res.ColorStateList.valueOf(0x33ffffff),round(color,12),null));}
 private DockSerial ptzDock;
 private final ExecutorService dockIo=Executors.newSingleThreadExecutor();
 private volatile boolean dockForeground=false,autoDock=true;
 private boolean dockPollBusy=false;
 private volatile boolean firmwareBusy=false,calibrationOpen=false,diagnosticOpen=false;
 private int permissionRequestedFor=-1;
 private final Object remoteDockLock=new Object();
 private volatile boolean remoteDockBusy=false,remoteDockReading=false;
 private volatile int[] remoteDockSnapshot={2,-1},remoteDockJob={0,0,0};
 private long remoteDockLastRead=0;
 private boolean remoteDockMaintenance(){return firmwareBusy||calibrationOpen||diagnosticOpen;}
 private java.util.List<com.hoho.android.usbserial.driver.UsbSerialDriver> remoteDockCandidates(){
  return ptzDock.candidates(getPreferences(MODE_PRIVATE).getInt("dockVendor",0x303a),getPreferences(MODE_PRIVATE).getInt("dockProduct",0x1001));
 }
 private void publishRemoteDockStatus(String status){
  remoteDockSnapshot=new int[]{DockProtocol.remoteState(status,ptzDock.motionAuthorized()),ptzDock.deviceId()};
  final String message=describeDock(status);ui.post(()->{if(dockForeground)updateDockStatus(message);});
 }
 private void refreshRemoteDock(){
  int[] result={2,-1};
  try{
   int id=ptzDock.deviceId();if(id>=0&&!ptzDock.attached(id)){ptzDock.close();permissionRequestedFor=-1;id=-1;}
   if(ptzDock.hasOpenPort()){
    try{publishRemoteDockStatus(ptzDock.verify());return;}catch(Exception e){ptzDock.invalidateMotion();result=new int[]{2,id};}
   }else{
    var list=remoteDockCandidates();
    if(list.isEmpty())result=new int[]{0,-1};else if(list.size()>1)result=new int[]{9,-1};
    else{var driver=list.get(0);result=new int[]{ptzDock.hasPermission(driver)?2:1,driver.getDevice().getDeviceId()};}
   }
  }catch(Exception ignored){}
  remoteDockSnapshot=result;
 }
 private int[] readRemoteDock(){
  synchronized(remoteDockLock){
   int[] job=remoteDockJob;
   if(!dockForeground||remoteDockMaintenance())return new int[]{7,-1,job[0],job[1],job[2]};
   long now=android.os.SystemClock.elapsedRealtime();
   if(!remoteDockBusy&&!remoteDockReading&&now-remoteDockLastRead>=900){
    remoteDockReading=true;remoteDockLastRead=now;
    try{dockIo.execute(()->{try{if(dockForeground&&!remoteDockMaintenance()&&!remoteDockBusy)refreshRemoteDock();}finally{synchronized(remoteDockLock){remoteDockReading=false;}}});}
    catch(RejectedExecutionException e){remoteDockReading=false;}
   }
   int[] s=remoteDockSnapshot;return new int[]{s[0],s[1],job[0],job[1],job[2]};
  }
 }
 private boolean queueRemoteDock(int op,int device,int token){
  synchronized(remoteDockLock){
   if(!dockForeground||remoteDockMaintenance()||token<=0)return false;
   if(remoteDockJob[0]==token)return true;if(remoteDockBusy)return false;
   int[] snapshot=remoteDockSnapshot;if(op==2&&(device<0||snapshot[1]!=device||snapshot[0]!=4))return false;
   remoteDockBusy=true;remoteDockJob=new int[]{token,1,0};
   try{dockIo.execute(()->{
    int failure=0;boolean success=false;
    try{
     if(!dockForeground||remoteDockMaintenance()){failure=7;throw new java.io.IOException("Gestion ESP32 occupée");}
     if(op==1){
      int old=ptzDock.deviceId();var list=remoteDockCandidates();com.hoho.android.usbserial.driver.UsbSerialDriver selected=null;
      for(var driver:list)if(driver.getDevice().getDeviceId()==old)selected=driver;
      if(selected==null){if(list.size()!=1){failure=list.isEmpty()?1:6;throw new java.io.IOException("Dock absent ou ambigu");}selected=list.get(0);}
      if(device>=0&&selected.getDevice().getDeviceId()!=device){failure=8;throw new java.io.IOException("Dock remplacé");}
      // A remote request cannot grant Android USB access or open a permission dialog.
      if(!ptzDock.hasPermission(selected)){failure=2;throw new java.io.IOException("USB non autorisé : choisir SoundLive Camera comme application USB par défaut");}
      ptzDock.close();
      if(!ptzDock.connect(selected,false)){failure=2;throw new java.io.IOException("Autorisation USB requise");}
      if(!dockForeground||remoteDockMaintenance()){failure=7;throw new java.io.IOException("Caméra inactive ou gestion ESP32 occupée");}
      publishRemoteDockStatus(ptzDock.verifyWithRetry());success=true;
     }else{
      if(!dockForeground||remoteDockMaintenance()||ptzDock.deviceId()!=device||!ptzDock.attached(device)){failure=8;throw new java.io.IOException("Dock déconnecté ou remplacé");}
      publishRemoteDockStatus(ptzDock.armRemote(device));success=true;
     }
    }catch(Exception e){if(failure==0)failure=op==1?3:4;if(op==1&&failure==3)ptzDock.invalidateMotion();android.util.Log.w("SoundLiveDock","Remote operation failed",e);if(dockForeground&&!remoteDockMaintenance())refreshRemoteDock();}
    finally{if(!dockForeground)ptzDock.close();synchronized(remoteDockLock){remoteDockJob=new int[]{token,success?2:3,failure};remoteDockBusy=false;remoteDockLastRead=android.os.SystemClock.elapsedRealtime();}}
   });return true;}catch(RejectedExecutionException e){remoteDockBusy=false;remoteDockJob=new int[]{token,3,7};return false;}
  }
 }
 private String dockStatusText="Dock USB : en attente";
 private TextView dockDialogStatus;
 private final Runnable dockPoll=new Runnable(){public void run(){
  if(!dockForeground)return;
  if(autoDock&&!dockPollBusy&&!remoteDockBusy&&!remoteDockReading&&!firmwareBusy&&!calibrationOpen&&!diagnosticOpen){dockPollBusy=true;dockIo.execute(()->{
   String message="Dock USB : en attente";
   try{
    if(ptzDock.deviceId()>=0&&!ptzDock.attached(ptzDock.deviceId())){ptzDock.close();permissionRequestedFor=-1;}
    if(ptzDock.hasOpenPort()){message=inspectDock(dockForeground&&autoDock);}
    else{
     int vendor=getPreferences(MODE_PRIVATE).getInt("dockVendor",0x303a),product=getPreferences(MODE_PRIVATE).getInt("dockProduct",0x1001);
     var candidates=ptzDock.candidates(vendor,product);
     if(candidates.isEmpty()){permissionRequestedFor=-1;message="Dock USB : ESP32 en attente";}
     else if(candidates.size()!=1)message="Plusieurs docks USB : sélectionner le bon dans le menu";
     else{
      var driver=candidates.get(0);int id=driver.getDevice().getDeviceId();
      if(ptzDock.hasPermission(driver)||permissionRequestedFor!=id){
       permissionRequestedFor=id;
       if(ptzDock.connect(driver)){if(dockForeground&&autoDock)message=inspectDock(true);else ptzDock.close();}
       else message="Dock USB : autorisation Android requise";
      }else message="Dock USB : autorisation Android requise (bouton Connecter pour réessayer)";
     }
    }
   }catch(Exception e){ptzDock.close();message="Dock USB : "+e.getMessage();}
   final String result=message;ui.post(()->{dockPollBusy=false;if(dockForeground&&autoDock)updateDockStatus(result);});
  });}
  ui.postDelayed(this,2000);
 }};
 // A firmware VERSION is sufficient to manage a board, but never to arm it.
 private String inspectDock(boolean allowSimulationArm)throws java.io.IOException{
  try{return describeDock(allowSimulationArm?ptzDock.autoArmSimulation():ptzDock.verifyWithRetry());}
  catch(java.io.IOException e){
   ptzDock.invalidateMotion();
   int firmware=ptzDock.firmwareVersionWithRetry();
   return "Dock USB connecté • FIRM V"+firmware+" • STATUS non confirmé : "+e.getMessage();
  }
 }
 // The management dialog is an explicit connection request even if automatic
 // discovery is turned off. This runs on the same serial executor as PTZ.
 private void openDockForManagement()throws java.io.IOException{
  if(!dockForeground)throw new java.io.IOException("Caméra en arrière-plan");
  int id=ptzDock.deviceId();
  if(id>=0&&!ptzDock.attached(id)){ptzDock.close();permissionRequestedFor=-1;}
  if(ptzDock.hasOpenPort())return;
  int vendor=getPreferences(MODE_PRIVATE).getInt("dockVendor",0x303a),product=getPreferences(MODE_PRIVATE).getInt("dockProduct",0x1001);
  var candidates=ptzDock.candidates(vendor,product);
  if(candidates.isEmpty())throw new java.io.IOException("Aucun port série du dock. "+ptzDock.usbDiagnostic());
  if(candidates.size()!=1)throw new java.io.IOException("Plusieurs ports USB : sélectionner le dock dans le menu PTZ / VISCA.");
  var driver=candidates.get(0);int selected=driver.getDevice().getDeviceId();
  if(!ptzDock.hasPermission(driver)){
   if(permissionRequestedFor!=selected){permissionRequestedFor=selected;ptzDock.connect(driver);}
   throw new java.io.IOException("ESP32 détecté — autorisation USB Android requise. Accepter puis actualiser.");
  }
  if(!ptzDock.connect(driver))throw new java.io.IOException("Autorisation USB requise");
 }
 private String describeDock(String s){
  boolean sim=s.matches(".* simulation=1( |$).*");
  boolean armed=s.matches("STATUS mode=(IDLE|MOVING|BRAKING) .*");
  return "Dock USB connecté • "+(sim?"SIMULATION (PWM désactivé)":"MOTEURS RÉELS")+" • "+(s.contains("cal_test=1")?"ESSAI CALIBRATION":armed&&ptzDock.motionAuthorized()?"ARMÉ":s.contains("mode=NOT_CONFIGURED")?"NON CONFIGURÉ — calibration requise":"NON ARMÉ — confirmation requise");
 }
 private void updateDockStatus(String text){
  boolean changed=!java.util.Objects.equals(dockStatusText,text);dockStatusText=text;
  if(dockDialogStatus!=null)dockDialogStatus.setText(text);
  if(dockArmButton!=null){dockArmButton.setEnabled(!calibrationOpen&&text.startsWith("Dock USB connecté")&&!text.contains("NON CONFIGURÉ")&&!text.contains("STATUS non confirmé")&&!text.contains("ESSAI CALIBRATION")&&!text.contains(" • ARMÉ"));styleButton(dockArmButton,text.contains(" • ARMÉ")?0xff166534:dockArmButton.isEnabled()?0xff344256:0xff60656f);dockArmButton.setText(text.contains(" • ARMÉ")?"Moteurs armés":"Armer les moteurs (alignement confirmé)");}
  refreshViscaButton();if(changed)refreshEspManagementButton();
 }
 private void manualDockConnect(com.hoho.android.usbserial.driver.UsbSerialDriver driver){
  if(remoteDockBusy)return;
  dockIo.execute(()->{String result;try{
   var d=driver.getDevice();permissionRequestedFor=d.getDeviceId();
   getPreferences(MODE_PRIVATE).edit().putInt("dockVendor",d.getVendorId()).putInt("dockProduct",d.getProductId()).apply();
   if(ptzDock.connect(driver)){if(!dockForeground){ptzDock.close();return;}result=inspectDock(autoDock);}
   else result="Autorisation USB requise — accepter pour connecter le dock";
  }catch(Exception e){ptzDock.close();result="Dock USB : "+e.getMessage();}
  final String message=result;ui.post(()->{if(dockForeground)updateDockStatus(message);});});
 }
 private byte[] updateAsset(String name)throws java.io.IOException{
  try(java.io.InputStream in=getAssets().open(name);java.io.ByteArrayOutputStream out=new java.io.ByteArrayOutputStream()){
   byte[] buf=new byte[4096];int n;while((n=in.read(buf))!=-1){out.write(buf,0,n);if(out.size()>8*1024*1024)throw new java.io.IOException("Fichier trop grand");}return out.toByteArray();
  }
 }
 private Button espManagementButton,dockArmButton;
 private DockFirmwareInfo bundledDockFirmware(){
  try{
   DockFirmwareInfo info=DockFirmwareInfo.parse(new String(updateAsset("dock-firmware.txt"),java.nio.charset.StandardCharsets.UTF_8));
   try(java.io.InputStream in=getAssets().open("dock_s21fe.ino.bin")){if(in.read()!=0xe9)return null;}
   return info;
  }catch(Exception e){return null;}
 }
 private void refreshEspManagementButton(){
  final Button firmware=espManagementButton;if(firmware==null)return;
  dockIo.execute(()->{
   DockFirmwareInfo pack=bundledDockFirmware();int installed=-1,soft=-1;
   boolean connected=ptzDock.managementConnected();
   if(connected){try{installed=ptzDock.firmwareVersionWithRetry();}catch(Exception ignored){}try{soft=ptzDock.softVersion();}catch(Exception ignored){}}
   boolean fp=DockFirmwareInfo.firmPending(pack,installed),sp=DockFirmwareInfo.softPending(pack,installed,soft);
   final String label=installed<0?(connected?"Version inconnue":"Non connecté"):fp?"MAJ FIRM V"+pack.version+" disponible":sp?"MAJ SOFT disponible":pack==null?"FIRM V"+installed+" • fichier MAJ absent":soft<0?"FIRM V"+installed+" • SOFT inconnue":"À jour · FIRM V"+installed+" / SOFT V"+soft;
   final int color=fp||sp?0xffb45309:installed>0&&pack!=null&&soft>=3?0xff166534:0xff344256;
   ui.post(()->{if(espManagementButton==firmware){firmware.setText("Gestion ESP32 — "+label);styleButton(firmware,color);}});
  });
 }
 private void showUpdateChoice(){
  if(firmwareBusy){Toast.makeText(this,"Mise à jour ESP32 en cours",Toast.LENGTH_SHORT).show();return;}
  LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(20),dp(12),dp(20),dp(12));
  TextView state=new TextView(this);state.setText("Vérification des versions…");box.addView(state);
  Button firm=new Button(this),soft=new Button(this),refresh=new Button(this),calibration=new Button(this),diagnostic=new Button(this);
  firm.setText("MAJ FIRM");soft.setText("MAJ SOFT");refresh.setText("Actualiser");
  firm.setEnabled(false);soft.setEnabled(false);calibration.setText("Calibration moteurs");calibration.setEnabled(false);box.addView(firm);box.addView(soft);box.addView(calibration);diagnostic.setText("Diagnostic USB / moteurs");box.addView(diagnostic);box.addView(refresh);
  ScrollView scroll=new ScrollView(this);scroll.addView(box);
  android.app.AlertDialog dialog=new android.app.AlertDialog.Builder(this).setTitle("Gestion ESP32").setView(scroll).setNegativeButton("Fermer",null).create();dialog.show();
  firm.setOnClickListener(v->{dialog.dismiss();showUpdates();});soft.setOnClickListener(v->{dialog.dismiss();showSoftUpdates();});calibration.setOnClickListener(v->{dialog.dismiss();showServoCalibration();});diagnostic.setOnClickListener(v->{dialog.dismiss();showDockDiagnostic();});
  Runnable read=new Runnable(){
   boolean reading=false;
   @Override public void run(){
    if(reading||!dialog.isShowing()||firmwareBusy)return;
    reading=true;ui.removeCallbacks(this);
    state.setText("Vérification USB et versions…");firm.setEnabled(false);soft.setEnabled(false);calibration.setEnabled(false);refresh.setEnabled(false);
    dockIo.execute(()->{
     DockFirmwareInfo pack=bundledDockFirmware();int installed=-1,detectedSoft=-1;String error="",dockMessage="";
     try{
      openDockForManagement();
      installed=ptzDock.firmwareVersionWithRetry();
      try{dockMessage=describeDock(ptzDock.verifyWithRetry());}
      catch(Exception e){ptzDock.invalidateMotion();dockMessage="Dock USB connecté • FIRM V"+installed+" • STATUS non confirmé : "+e.getMessage();error+="\nCommandes moteur non autorisées : STATUS non confirmé.";}
      try{detectedSoft=ptzDock.softVersion();}catch(Exception e){error+="\nLecture SOFT : "+e.getMessage();}
     }catch(Exception e){
      error="\n"+(ptzDock.hasOpenPort()?"USB série ouverte — réponse VERSION non confirmée : ":"")+e.getMessage()+"\n"+ptzDock.usbDiagnostic();
      if(ptzDock.hasOpenPort()&&!ptzDock.connected()){ptzDock.invalidateMotion();ptzDock.close();}
     }
     final String message=error,dockResult=dockMessage;
     final int fv=installed,sv=detectedSoft;
     final boolean fp=DockFirmwareInfo.firmPending(pack,fv),sp=DockFirmwareInfo.softPending(pack,fv,sv);
     ui.post(()->{reading=false;if(!dialog.isShowing())return;
      if(!dockResult.isEmpty()&&dockForeground)updateDockStatus(dockResult);
      state.setText((fv>0?"USB connecté — firmware identifié":"Connexion ESP32 à vérifier")+"\n\nFIRM — Firmware\nVersion actuelle : "+(fv>0?"V"+fv:"Non détectée")+
       "\n"+(pack==null?"Aucun fichier firmware valide dans cet APK":fv<0?"Firmware embarqué : V"+pack.version:fp?"Nouvelle version disponible : V"+pack.version:"Firmware à jour (embarqué V"+pack.version+")")+
       "\n\nSOFT — Logiciel embarqué\nVersion actuelle : "+(sv<0?"Non détectée":"V"+sv)+
       "\n"+(sv<0?"Version cible : V3":sv<3?"Nouvelle version disponible : V3":"Logiciel à jour")+
       (fp?"\nMAJ FIRM prioritaire : MAJ SOFT verrouillée":"")+
       (pack!=null&&pack.uncalibrated?"\nFirmware embarqué : mode réel, calibration moteurs à terminer.":"")+
       (live?"\nArrêter la diffusion NDI pour effectuer une mise à jour.":"")+message);
      firm.setEnabled(fp&&!live);soft.setEnabled(sp&&!live);calibration.setEnabled(fv>=15&&!live&&!fp);refresh.setEnabled(true);
      if(fv<0&&dockForeground)ui.postDelayed(this,2500);
     });
    });
   }
  };
  refresh.setOnClickListener(v->{dockIo.execute(()->permissionRequestedFor=-1);read.run();});
  dialog.setOnDismissListener(d->ui.removeCallbacks(read));read.run();
 }
 private void showDockDiagnostic(){
  if(firmwareBusy||diagnosticOpen)return;
  diagnosticOpen=true;
  LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(20),dp(12),dp(20),dp(12));
  TextView link=new TextView(this);link.setText("Vérification USB…");link.setTypeface(null,android.graphics.Typeface.BOLD);box.addView(link);
  TextView detail=new TextView(this);box.addView(detail);
  TextView trace=new TextView(this);box.addView(trace);
  TextView note=new TextView(this);note.setText("\nLecture seule : aucun moteur ne sera actionné par ce diagnostic. Pour vérifier le mouvement réel, utiliser la calibration sur la mécanique sécurisée et désaccouplée.");box.addView(note);
  Button refresh=new Button(this);refresh.setText("Actualiser / autoriser USB");box.addView(refresh);
  ScrollView scroll=new ScrollView(this);scroll.addView(box);
  android.app.AlertDialog dialog=new android.app.AlertDialog.Builder(this).setTitle("Diagnostic ESP32 en direct").setView(scroll).setNegativeButton("Fermer",null).create();dialog.show();
  Runnable read=new Runnable(){
   boolean reading=false;
   public void run(){
    if(reading||!dialog.isShowing()||!dockForeground||firmwareBusy)return;
    reading=true;ui.removeCallbacks(this);refresh.setEnabled(false);
    dockIo.execute(()->{
     int version=-1;String status="",report="",error="";
     String usb=ptzDock.usbDiagnostic();
     try{
      openDockForManagement();version=ptzDock.firmwareVersion();
      try{status=ptzDock.verify();}catch(Exception ex){error="STATUS non confirmé : "+ex.getMessage();}
      if(version>=16)report=ptzDock.diagnostic().summary();
      else report="Firmware antérieur à V16 : état PWM détaillé indisponible. Installer MAJ FIRM.\n"+status;
     }catch(Exception ex){error+=(error.isEmpty()?"":"\n")+ex.getMessage();}
     final boolean ok=version>0,confirmed=version>=16&&!report.isEmpty();
     final String headline=(ok?"ESP32 répond : FIRM V"+version:"ESP32 : réponse non confirmée")+"\n"+usb;
     final String body=(report.isEmpty()?"État moteurs non confirmé — aucune conclusion sur leur présence.":report)+(error.isEmpty()?"":"\n\n"+error);
     final String traffic=ptzDock.diagnosticTrace();
     ui.post(()->{reading=false;if(!dialog.isShowing())return;
      link.setText(headline);link.setTextColor(ok?0xff168047:0xffc2410c);
      detail.setText(body);trace.setText("\n"+traffic);refresh.setEnabled(true);
      if(dockForeground)ui.postDelayed(this,confirmed?1500:2500);
     });
    });
   }
  };
  refresh.setOnClickListener(v->{dockIo.execute(()->permissionRequestedFor=-1);read.run();});
  dialog.setOnDismissListener(d->{diagnosticOpen=false;ui.removeCallbacks(read);});
  read.run();
 }
 private EditText calibrationField(String hint){
  EditText field=new EditText(this);field.setSingleLine(true);field.setInputType(android.text.InputType.TYPE_CLASS_NUMBER);field.setHint(hint);return field;
 }
 private int calibrationNumber(EditText field){
  try{return Integer.parseInt(field.getText().toString().trim());}catch(NumberFormatException e){return -1;}
 }
 private void showServoCalibration(){
  if(firmwareBusy||calibrationOpen||live)return;
  calibrationOpen=true;if(dockArmButton!=null)dockArmButton.setEnabled(false);
  LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(20),dp(10),dp(20),dp(10));
  TextView info=new TextView(this);info.setText("Calibration MG995 — GPIO4 PAN / GPIO5 TILT.\nRetirer le téléphone, soutenir le plateau, désaccoupler les palonniers de la mécanique et alimenter les servos correctement. Les tests ne sont pas un balayage automatique : une seule impulsion choisie, un seul axe, coupure après 1,8 s.");box.addView(info);
  TextView state=new TextView(this);state.setText("Lecture calibration ESP32…");box.addView(state);
  CheckBox ack=new CheckBox(this);ack.setText("Téléphone retiré, mécanique désaccouplée et plateau sécurisé");box.addView(ack);
  Button prepare=new Button(this);prepare.setText("Désarmer et préparer les essais");box.addView(prepare);
  Spinner axis=new Spinner(this);axis.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,new String[]{"PAN — GPIO4","TILT — GPIO5"}));box.addView(axis);
  EditText pulse=calibrationField("Impulsion en µs");pulse.setText("1500");box.addView(pulse);
  TextView pulseInfo=new TextView(this);pulseInfo.setText("1500 µs : point de départ nominal sans charge, pas une position garantie. Avancer par petits pas en observant l'angle et s'arrêter avant toute butée.");box.addView(pulseInfo);
  LinearLayout steps=new LinearLayout(this);steps.setOrientation(LinearLayout.HORIZONTAL);box.addView(steps);
  Button minus=new Button(this),plus=new Button(this),test=new Button(this),stop=new Button(this);
  minus.setText("−10 µs");plus.setText("+10 µs");test.setText("Tester 1,8 s");stop.setText("STOP PWM");
  for(Button b:new Button[]{minus,plus,test,stop})steps.addView(b,new LinearLayout.LayoutParams(0,-2,1));
  Button memorizeMin=new Button(this),memorizeMax=new Button(this);memorizeMin.setText("Retenir min");memorizeMax.setText("Retenir max");
  LinearLayout memory=new LinearLayout(this);memory.addView(memorizeMin,new LinearLayout.LayoutParams(0,-2,1));memory.addView(memorizeMax,new LinearLayout.LayoutParams(0,-2,1));box.addView(memory);
  TextView limits=new TextView(this);limits.setText("Impulsions mesurées aux angles mécaniques. Min/max peuvent être inversés selon le sens de montage.");box.addView(limits);
  EditText panMin=calibrationField("PAN −90° (µs)"),panMax=calibrationField("PAN +90° (µs)"),tiltMin=calibrationField("TILT 0° (µs)"),tiltMax=calibrationField("TILT 60° (µs)");
  for(EditText f:new EditText[]{panMin,panMax,tiltMin,tiltMax})box.addView(f);
  Button preset=new Button(this),invertPan=new Button(this),invertTilt=new Button(this);
  preset.setText("Préremplir MG995 mesurés (500 / 1500 / 2500 µs)");box.addView(preset);
  LinearLayout inversions=new LinearLayout(this);invertPan.setText("Inverser PAN");invertTilt.setText("Inverser TILT");
  inversions.addView(invertPan,new LinearLayout.LayoutParams(0,-2,1));inversions.addView(invertTilt,new LinearLayout.LayoutParams(0,-2,1));box.addView(inversions);
  TextView presetNote=new TextView(this);presetNote.setText("Repères mesurés des deux servos : 500 µs horaire, 1500 µs milieu, 2500 µs antihoraire. PAN : 180°. TILT : proposition limitée à 60° autour de 1500 µs. Vérifier le sens et les angles réels du montage avant de confirmer.");box.addView(presetNote);
  CheckBox measured=new CheckBox(this);measured.setText("Les quatre angles ont été mesurés et les courses mécaniques vérifiées sans charge");box.addView(measured);
  Button save=new Button(this);save.setText("Enregistrer calibration dans l’ESP32");box.addView(save);
  ScrollView scroll=new ScrollView(this);scroll.addView(box);
  android.app.AlertDialog dialog=new android.app.AlertDialog.Builder(this).setTitle("Calibration moteurs ESP32").setView(scroll).setNegativeButton("Fermer",null).create();
  final boolean[] ready={false},prepared={false},busy={true};
  final int[] lastTest={-1,-1};
  Runnable controls=()->{
   boolean enabled=ready[0]&&prepared[0]&&ack.isChecked()&&!busy[0]&&!live;
   prepare.setEnabled(ready[0]&&ack.isChecked()&&!busy[0]&&!live);
   for(Button b:new Button[]{minus,plus,test,memorizeMin,memorizeMax})b.setEnabled(enabled);
   stop.setEnabled(ready[0]&&!busy[0]);save.setEnabled(enabled&&measured.isChecked());
   for(Button b:new Button[]{preset,invertPan,invertTilt})b.setEnabled(ready[0]&&!busy[0]&&!live);
  };
  Runnable fillPreset=()->{
   int[] p=DockServoCalibration.measuredMg995();
   panMin.setText(String.valueOf(p[0]));panMax.setText(String.valueOf(p[1]));tiltMin.setText(String.valueOf(p[2]));tiltMax.setText(String.valueOf(p[3]));
   measured.setChecked(false);
   state.setText("Valeurs proposées pour tes MG995. Désarme, vérifie les limites mécaniques, puis confirme et enregistre dans l’ESP32.");
  };
  preset.setOnClickListener(v->fillPreset.run());
  invertPan.setOnClickListener(v->{String old=panMin.getText().toString();panMin.setText(panMax.getText().toString());panMax.setText(old);});
  invertTilt.setOnClickListener(v->{String old=tiltMin.getText().toString();tiltMin.setText(tiltMax.getText().toString());tiltMax.setText(old);});
  java.util.function.Consumer<DockServoCalibration> display=c->{
   panMin.setText(c.panMin>0?String.valueOf(c.panMin):"");panMax.setText(c.panMax>0?String.valueOf(c.panMax):"");
   tiltMin.setText(c.tiltMin>0?String.valueOf(c.tiltMin):"");tiltMax.setText(c.tiltMax>0?String.valueOf(c.tiltMax):"");
   if(c.calibrated)state.setText("Calibration enregistrée dans l’ESP32. Désarmer avant tout nouvel essai.");else fillPreset.run();
  };
  interface CalOperation { void run() throws Exception; }
  java.util.function.BiConsumer<CalOperation,Runnable> perform=(operation,success)->{
   if(busy[0]||!dialog.isShowing()||!dockForeground||live)return;
   busy[0]=true;controls.run();
   dockIo.execute(()->{String error=null;try{if(!dockForeground||live)throw new java.io.IOException("Caméra inactive ou diffusion en cours");operation.run();}catch(Exception e){error=e.toString();}
    final String problem=error;ui.post(()->{busy[0]=false;if(!dialog.isShowing())return;if(problem!=null){state.setText("Erreur : "+problem);prepared[0]=false;}else success.run();controls.run();});});
  };
  ack.setOnCheckedChangeListener((b,on)->{if(!on){prepared[0]=false;lastTest[0]=-1;measured.setChecked(false);dockIo.execute(()->{try{ptzDock.calibrationStop();}catch(Exception ignored){}});}controls.run();});
  measured.setOnCheckedChangeListener((b,on)->controls.run());
  for(EditText f:new EditText[]{panMin,panMax,tiltMin,tiltMax})f.addTextChangedListener(new android.text.TextWatcher(){
   public void beforeTextChanged(CharSequence v,int start,int count,int after){}
   public void onTextChanged(CharSequence v,int start,int before,int count){measured.setChecked(false);}
   public void afterTextChanged(android.text.Editable v){}
  });
  prepare.setOnClickListener(v->perform.accept(()->{openDockForManagement();ptzDock.prepareCalibration();},()->{prepared[0]=ack.isChecked();lastTest[0]=-1;state.setText("Désarmement confirmé. Choisis l'axe et une impulsion, puis Tester.");}));
  minus.setOnClickListener(v->{int n=calibrationNumber(pulse);if(DockServoCalibration.pulse(n-10))pulse.setText(String.valueOf(n-10));});
  plus.setOnClickListener(v->{int n=calibrationNumber(pulse);if(DockServoCalibration.pulse(n+10))pulse.setText(String.valueOf(n+10));});
  test.setOnClickListener(v->{
   int us=calibrationNumber(pulse),which=axis.getSelectedItemPosition();
   if(!DockServoCalibration.pulse(us)){state.setText("Impulsion hors plage électrique de garde : 500–2500 µs.");return;}
   perform.accept(()->ptzDock.calibrationTest(which==0,us),()->{lastTest[0]=which;lastTest[1]=us;state.setText("ESP32 : OK CAL_TEST — "+(which==0?"PAN GPIO4":"TILT GPIO5")+" · "+us+" µs.\nPWM accepté, coupure automatique après 1,8 s. Vérifie visuellement le mouvement : pas de retour du servo.");});
  });
  stop.setOnClickListener(v->perform.accept(()->ptzDock.calibrationStop(),()->state.setText("PWM de calibration coupé.")));
  java.util.function.Consumer<Boolean> remember=min->{
   int which=axis.getSelectedItemPosition(),us=calibrationNumber(pulse);
   if(lastTest[0]!=which||lastTest[1]!=us){state.setText("Tester cette impulsion sur cet axe avant de la mémoriser.");return;}
   (which==0?(min?panMin:panMax):(min?tiltMin:tiltMax)).setText(String.valueOf(us));measured.setChecked(false);
  };
  memorizeMin.setOnClickListener(v->remember.accept(true));memorizeMax.setOnClickListener(v->remember.accept(false));
  save.setOnClickListener(v->{
   int a=calibrationNumber(panMin),b=calibrationNumber(panMax),c=calibrationNumber(tiltMin),d=calibrationNumber(tiltMax);
   if(!DockServoCalibration.valid(a,b,c,d)){state.setText("Renseigner les quatre impulsions mesurées (500–2500 µs, écart d'au moins 50 µs par axe).");return;}
   new android.app.AlertDialog.Builder(this).setTitle("Confirmer les fins de course mesurées").setMessage("Enregistrer ces quatre valeurs en mémoire ESP32 ? Cela n’arme pas les moteurs. Après remontage, aligner PAN 0° et TILT 30° avant ARM.").setNegativeButton("Annuler",null).setPositiveButton("Enregistrer",(x,y)->{
    if(!ack.isChecked()||!measured.isChecked()||!prepared[0])return;
    perform.accept(()->{ptzDock.calibrationSave(a,b,c,d);},()->{prepared[0]=false;measured.setChecked(false);state.setText("Calibration confirmée en mémoire ESP32 — ARM disponible après fermeture. Remonte et aligne les axes à PAN 0° / TILT 30° avant d’armer.");state.setTextColor(0xff168047);});
   }).show();
  });
  dialog.setOnDismissListener(x->{
   calibrationOpen=false;if(dockIo.isShutdown())return;dockIo.execute(()->{String message;try{ptzDock.calibrationStop();message=inspectDock(false);}catch(Exception e){message="Dock USB : "+e.getMessage();}final String result=message;ui.post(()->{if(dockForeground)updateDockStatus(result);});});
  });
  dialog.show();controls.run();
  dockIo.execute(()->{try{openDockForManagement();DockServoCalibration c=ptzDock.calibrationInfo();ui.post(()->{if(dialog.isShowing()){ready[0]=true;busy[0]=false;display.accept(c);controls.run();}});}catch(Exception e){ui.post(()->{if(dialog.isShowing()){busy[0]=false;state.setText("Calibration indisponible : "+e.getMessage());controls.run();}});}});
 }
 private void showSoftUpdates(){
  if(firmwareBusy)return;
  LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(20),dp(12),dp(20),dp(12));
  TextView version=new TextView(this),log=new TextView(this);version.setText("SOFT ESP32 — lecture…");box.addView(version);
  ProgressBar bar=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);bar.setMax(100);box.addView(bar);box.addView(log);
  Button update=new Button(this);update.setText("MAJ SOFT");update.setEnabled(false);box.addView(update);
  ScrollView scroll=new ScrollView(this);scroll.addView(box);
  android.app.AlertDialog dialog=new android.app.AlertDialog.Builder(this).setTitle("Mise à jour SOFT ESP32").setView(scroll).setNegativeButton("Fermer",null).create();dialog.show();
  dialog.setOnDismissListener(d->{if(!firmwareBusy)showUpdateChoice();});
  dockIo.execute(()->{try{DockFirmwareInfo pack=bundledDockFirmware();int firmware=ptzDock.firmwareVersion();if(DockFirmwareInfo.firmPending(pack,firmware))throw new java.io.IOException("MAJ FIRM prioritaire");int installed=ptzDock.softVersion();ui.post(()->{version.setText("Installée : V"+installed+"\nDisponible : V3");update.setEnabled(installed<3&&!live);if(installed>=3)log.setText("Logiciel à jour.");});}catch(Exception e){ui.post(()->log.setText("Firmware V6 requis : "+e.getMessage()));}});
  update.setOnClickListener(v->{if(firmwareBusy||live||!dockForeground||!ptzDock.managementConnected())return;firmwareBusy=true;update.setEnabled(false);dialog.setCancelable(false);dialog.getButton(-2).setEnabled(false);log.setText("");
   dockIo.execute(()->{String result;boolean ok=false;try{ptzDock.updateSoft(s->ui.post(()->log.append(s+"\n")),p->ui.post(()->bar.setProgress(p)));ok=true;result="Mise à jour SOFT réussie";}catch(Exception e){result="Échec : "+e.getMessage();}
    final boolean success=ok;final String message=result;ui.post(()->{firmwareBusy=false;refreshEspManagementButton();log.append(message);if(success)version.setText("Installée : V3\nDisponible : V3");dialog.setCancelable(true);dialog.getButton(-2).setEnabled(true);});});
  });
 }
 private void showUpdates(){
  if(firmwareBusy)return;
  LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(20),dp(12),dp(20),dp(12));
  TextView versions=new TextView(this),log=new TextView(this);
  versions.setText("FIRMWARE ESP32\nLecture des versions…");box.addView(versions);
  ProgressBar bar=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);bar.setMax(100);box.addView(bar);
  box.addView(log);Button upgrade=new Button(this);upgrade.setText("Mettre à jour le firmware");upgrade.setEnabled(false);box.addView(upgrade);
  ScrollView scroll=new ScrollView(this);scroll.addView(box);
  android.app.AlertDialog dialog=new android.app.AlertDialog.Builder(this).setTitle("Mises à jour ESP32").setView(scroll).setNegativeButton("Fermer",null).create();dialog.show();
  dialog.setOnDismissListener(d->{if(!firmwareBusy)showUpdateChoice();});
  dockIo.execute(()->{try{
   DockFirmwareInfo pack=bundledDockFirmware();if(pack==null)throw new java.io.IOException("Aucun fichier firmware valide dans cet APK");
   int target=pack.version;String md5=pack.md5;String commit=pack.commit;
   int installed=ptzDock.managementConnected()?ptzDock.firmwareVersionWithRetry():-1;
   ui.post(()->{versions.setText("FIRMWARE ESP32\nInstallée : "+(installed<0?"dock non connecté":"V"+installed)+"\nDisponible : V"+target+"\nMD5 : "+md5+"\nGit : "+commit.substring(0,12));
    upgrade.setEnabled(installed>=0&&installed<target&&!live);
    if(installed>=target)log.setText("Firmware à jour ou plus récent.");else if(live)log.setText("Arrêter la diffusion avant la mise à jour.");
    upgrade.setOnClickListener(v->new android.app.AlertDialog.Builder(this).setTitle("Confirmer la mise à jour").setMessage("Débrancher l’alimentation des servos et soutenir le plateau. Ne pas débrancher le câble USB pendant le transfert."+(pack.uncalibrated?" Le firmware V"+target+" est en mode réel, mais l’armement reste bloqué tant que la calibration des moteurs n’est pas terminée.":"")).setNegativeButton("Annuler",null).setPositiveButton("Mettre à jour",(d,w)->{
     if(firmwareBusy||live||!dockForeground||!ptzDock.managementConnected())return;
     firmwareBusy=true;upgrade.setEnabled(false);dialog.setCancelable(false);dialog.getButton(-2).setEnabled(false);log.setText("");
     dockIo.execute(()->{String result;boolean confirmed=false;try{
      ptzDock.updateFirmware(updateAsset("dock_s21fe.ino.bin"),target,md5,p->ui.post(()->bar.setProgress(p)),s->ui.post(()->log.append(s+"\n")));
      ui.post(()->log.append("7. Recherche du dock après redémarrage…\n"));
      long deadline=android.os.SystemClock.elapsedRealtime()+30000;
      while(android.os.SystemClock.elapsedRealtime()<deadline&&!confirmed){
       Thread.sleep(1000);
       int vendor=getPreferences(MODE_PRIVATE).getInt("dockVendor",0x303a),product=getPreferences(MODE_PRIVATE).getInt("dockProduct",0x1001);
        var devices=ptzDock.candidates(vendor,product);if(devices.size()!=1)continue;
       try{if(ptzDock.connect(devices.get(0))){confirmed=ptzDock.firmwareVersionWithRetry()==target;if(confirmed){try{ptzDock.verifyWithRetry();}catch(Exception ignored){ptzDock.invalidateMotion();}}else ptzDock.close();}}catch(Exception ignored){ptzDock.close();}
      }
      result=confirmed?"8. Version V"+target+" confirmée — mise à jour réussie":"Transfert accepté, version après redémarrage non confirmée. Reconnecter le dock.";
     }catch(Exception e){result="Échec : "+e.getMessage();}
     final String message=result;final boolean ok=confirmed;ui.post(()->{firmwareBusy=false;refreshEspManagementButton();log.append(message+"\n");if(ok)versions.setText("FIRMWARE ESP32\nInstallée : V"+target+"\nDisponible : V"+target+"\nMD5 : "+md5);dialog.setCancelable(true);dialog.getButton(-2).setEnabled(true);updateDockStatus(message);});
     });
    }).show());
   });
  }catch(Exception e){ui.post(()->log.setText("Vérification impossible : "+e.getMessage()));}});
 }
 private void manualDockArm(int confirmedDevice){
  if(remoteDockBusy)return;
  if(firmwareBusy||calibrationOpen)return;
  dockIo.execute(()->{String result;try{
   if(!dockForeground||!ptzDock.connected()||ptzDock.deviceId()!=confirmedDevice||!ptzDock.attached(confirmedDevice))throw new java.io.IOException("Dock déconnecté ou remplacé");
   if(!ptzDock.arm())throw new java.io.IOException("Armement refusé par le firmware");result=describeDock(ptzDock.status());
  }catch(Exception e){result="Armement : "+e.getMessage();}
  final String message=result;ui.post(()->{if(dockForeground)updateDockStatus(message);});});
 }
 private ViscaServer visca;
 private volatile int viscaZoomPosition=0;
 private volatile int zoomDirection=0;
 private long zoomDeadline=0;
 private int zoomSpeed=3;
 private final Runnable viscaZoomTick=new Runnable(){public void run(){if(zoomDirection==0||android.os.SystemClock.elapsedRealtime()>zoomDeadline){zoomDirection=0;return;}float factor=(float)Math.exp(0.005+0.009*zoomSpeed);applyZoom(requestedZoom*(zoomDirection>0?factor:1f/factor),false);ui.postDelayed(this,80);}};
 private void refreshViscaButton(){
  boolean active=visca!=null;
  if(ptzButton!=null){styleButton(ptzButton,active?0xff167d57:0xff344256);ptzButton.setText(active?"PTZ / VISCA ACTIF":"PTZ / VISCA");ptzButton.setEnabled(true);}
  if(viscaDot!=null)viscaDot.setBackground(round(active?0xff19bd68:0xff9ca3af,8));
  if(viscaBadge!=null)viscaBadge.setContentDescription((active?"Serveur VISCA actif":"Serveur VISCA arrêté")+" • "+dockStatusText);
 }
 private void stopVisca(){if(visca!=null){visca.close();visca=null;}zoomDirection=0;ui.removeCallbacks(viscaZoomTick);refreshViscaButton();}
 private void showPtz(){
  LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(20),dp(8),dp(20),dp(8));
  TextView info=new TextView(this);info.setText("VISCA Sony UDP 52381 • réseau local uniquement. Adresses des consoles autorisées séparées par une virgule (PTZ et régie). USB : connexion automatique au dock ESP32. ARM automatique uniquement en simulation ; moteurs réels après calibration et alignement physique.");box.addView(info);
  EditText remote=new EditText(this);remote.setSingleLine(true);remote.setHint("IP tablette, IP régie");remote.setText(getPreferences(MODE_PRIVATE).getString("viscaRemote",""));box.addView(remote);
  TextView independent=new TextView(this);independent.setText("VISCA fonctionne sans ESP32 : zoom, mise au point et commandes caméra. Le dock est facultatif pour PAN/TILT.");box.addView(independent);
  TextView dockState=new TextView(this);dockState.setText(dockStatusText);dockDialogStatus=dockState;box.addView(dockState);
   Button firmware=new Button(this);firmware.setText("Gestion ESP32");styleButton(firmware,0xff344256);box.addView(firmware);firmware.setOnClickListener(v->showUpdateChoice());
  espManagementButton=firmware;refreshEspManagementButton();
   Switch automatic=new Switch(this);automatic.setText("Connexion USB automatique / armement simulation");automatic.setChecked(autoDock);box.addView(automatic);automatic.setOnCheckedChangeListener((v,checked)->{autoDock=checked;getPreferences(MODE_PRIVATE).edit().putBoolean("autoDock",checked).apply();if(checked){ui.removeCallbacks(dockPoll);ui.post(dockPoll);}});
  TextView usbDefault=new TextView(this);usbDefault.setText("Pour les reconnexions à distance, branche le dock puis choisis SoundLive Camera comme application USB par défaut (Toujours utiliser). Android exige une première autorisation locale.");box.addView(usbDefault);
  Spinner devices=new Spinner(this);java.util.List<com.hoho.android.usbserial.driver.UsbSerialDriver> list=ptzDock.devices();java.util.List<String> labels=new java.util.ArrayList<>();for(var d:list)labels.add(d.getDevice().getDeviceName()+" • "+String.format(java.util.Locale.US,"%04x:%04x",d.getDevice().getVendorId(),d.getDevice().getProductId()));if(labels.isEmpty())labels.add("Aucun port USB détecté");devices.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,labels));box.addView(devices);
  Button connect=new Button(this),arm=new Button(this);connect.setText("Connecter le dock USB");arm.setText("Armer les moteurs (alignement confirmé)");styleButton(connect,0xff344256);styleButton(arm,0xff344256);box.addView(connect);box.addView(arm);connect.setEnabled(!list.isEmpty());arm.setEnabled(ptzDock.connected()&&!dockStatusText.contains("NON CONFIGURÉ")&&!dockStatusText.contains("STATUS non confirmé")&&!dockStatusText.contains("ESSAI CALIBRATION")&&!dockStatusText.contains(" • ARMÉ"));
  dockArmButton=arm;
  connect.setOnClickListener(v->{if(list.isEmpty()){updateDockStatus("Aucun port USB détecté — rouvrir le menu ou attendre la détection automatique");return;}manualDockConnect(list.get(devices.getSelectedItemPosition()));});
  arm.setOnClickListener(v->{final int confirmedDevice=ptzDock.deviceId();new android.app.AlertDialog.Builder(this).setTitle("Confirmer l’alignement physique").setMessage("La calibration doit être terminée, les axes alignés sur leur position initiale et le téléphone sécurisé. Armer maintenant ?").setNegativeButton("Annuler",null).setPositiveButton("Armer",(d,w)->manualDockArm(confirmedDevice)).show();});
  ScrollView viscaScroll=new ScrollView(this);viscaScroll.setFillViewport(true);viscaScroll.addView(box);
  android.app.AlertDialog dialog=new android.app.AlertDialog.Builder(this).setTitle("Caméra PTZ / VISCA over IP").setView(viscaScroll).setNeutralButton("Désactiver",(d,w)->{getPreferences(MODE_PRIVATE).edit().putBoolean("viscaAutoStart",false).apply();stopVisca();}).setNegativeButton("Fermer",null).setPositiveButton("Activer VISCA",(d,w)->startVisca(remote.getText().toString().trim())).create();
   dialog.setOnDismissListener(d->{if(dockDialogStatus==dockState){dockDialogStatus=null;espManagementButton=null;dockArmButton=null;}});dialog.show();
  }
  private void startVisca(String r){
   try{java.util.Set<java.net.InetAddress> allowed=ViscaServer.controllerAddresses(r);
    java.net.InetAddress bind=java.net.InetAddress.getByName("0.0.0.0");
    if(visca!=null){visca.close();visca=null;}
    final DockSerial dock=ptzDock;
    visca=new ViscaServer(bind,allowed,new ViscaServer.Control(){
     public int[] remoteDockState(){return readRemoteDock();}
     public boolean remoteDockCommand(int op,int device,int token){return queueRemoteDock(op,device,token);}
     public boolean drive(int p,int t,int ps,int ts){return dock!=null&&(!remoteDockBusy||(p==0&&t==0))&&dock.drive(p,t,ps,ts);}
     public boolean home(){return !remoteDockBusy&&dock!=null&&dock.absolute(0,30,12,10);}
     public boolean zoom(int value){ui.post(()->{int direction=value==0?0:(value==2||(value&0xf0)==0x20)?1:-1;int rate=value<16?3:value&7;boolean running=zoomDirection!=0;zoomDirection=direction;zoomSpeed=rate;zoomDeadline=android.os.SystemClock.elapsedRealtime()+1500;if(direction==0){ui.removeCallbacks(viscaZoomTick);}else if(!running){ui.removeCallbacks(viscaZoomTick);ui.post(viscaZoomTick);}});return true;}
     public boolean zoomDirect(int value){ui.post(()->{zoomDirection=0;ui.removeCallbacks(viscaZoomTick);if(camera!=null){ZoomState z=camera.getCameraInfo().getZoomState().getValue();if(z!=null)applyZoom(z.getMinZoomRatio()+(z.getMaxZoomRatio()-z.getMinZoomRatio())*value/16384f,true);}});return true;}
     public int zoomPosition(){return viscaZoomPosition;}
     // Provisional VISCA coordinate profile: 16 units per degree; tilt zero is optical horizontal.
     public boolean absolute(int p,int t,int ps,int ts){if(remoteDockBusy)return false;return dock!=null&&dock.absolute(p/16.0,t/16.0+10.0,ps,ts);}
     public String opticsStatus(){return cameraUi(()->readOpticsStatus(),null);}
      public String motorStatus(){try{return dock!=null&&dock.connected()?dock.status():null;}catch(Exception e){return null;}}
      public int[] position(){try{if(dock==null)return null;double[] pos=dock.position();return new int[]{(int)Math.round(pos[0]*16),(int)Math.round((pos[1]-10)*16)};}catch(Exception e){return null;}}
     public int tallyState(){return live?MainActivity.this.tallyState:0;}
      public boolean streaming(boolean start){return remoteStream(start);}
      public int streamingState(){return live?1:0;}
      public String streamName(){return remoteStreamName();}
      public boolean renameStream(String value){return remoteRename(value);}
      public int screenState(){return screenBlanked?1:0;}
      public boolean setScreenBlanked(boolean blank){return cameraUi(()->MainActivity.this.setScreenBlanked(blank),false);}
      public int[] cameraOptions(){return cameraUi(()->readCameraOptions(),null);}
      public int[] telemetry(){return cameraUi(()->{BatteryState b=BatteryState.read(MainActivity.this);int temperature=b.temperatureTenths==null?-1:b.temperatureTenths;return new int[]{live?connections():0,b.percent,temperature== -1?-1:1,temperature,live?(int)Math.min(Integer.MAX_VALUE,(SystemClock.elapsedRealtime()-liveStarted)/1000):0};},null);}
      public int agentState(){return cameraUi(()->!agentEnabled?0:!(live||Scoreboard.enabled())?3:agent.status().startsWith("Agent connecté")?1:agent.status().startsWith("Agent hors ligne")?2:3,-1);}
      public byte[] scoreboardConfig(){return Scoreboard.config();}
      public boolean scoreboardSet(byte[] cfg){return Scoreboard.save(getPreferences(MODE_PRIVATE),cfg);}
      public int[] scoreboardValues(){return Scoreboard.values();}
      public int scoreboardActivity(){return Scoreboard.activity();}
      public int[] scoreboardPreview(int slot){return Scoreboard.preview(slot);}
      public int[] scoreboardPreviewDetail(int slot){return Scoreboard.previewDetail(slot);}
      public byte[] scoreboardPreviewDetailPage(int token,int offset){return Scoreboard.previewDetailPage(token,offset);}
      public int overlayFlags(){return cameraUi(()->(gridEnabled?1:0)|(histogramEnabled?2:0),-1);}
      public boolean cameraOption(int id,int value,int extra){return cameraUi(()->applyCameraOption(id,value,extra),false);}
     private int recallPanSpeed=12,recallTiltSpeed=10;
     public boolean presetSpeed(int p,int t){recallPanSpeed=p;recallTiltSpeed=t;return true;}
     public int presetMask(){
       android.content.SharedPreferences prefs=getSharedPreferences("visca_presets",MODE_PRIVATE);
       int mask=0;for(int i=0;i<12;i++)if(prefs.contains("preset_"+i))mask|=1<<i;
       return mask;
      }
      private int presetCapabilities(){
       int mask=dock!=null&&dock.connected()?9:0;
       int optical=cameraUi(()->{
        if(camera==null)return 0;
        int available=2;Float max=characteristic(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE);
        if(max!=null&&max>0&&hasMode(characteristic(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES),CaptureRequest.CONTROL_AF_MODE_OFF))available|=4;
        return available;
       },0);return mask|optical;
      }
      public int[] presetOptions(int slot){
       String data=getSharedPreferences("visca_presets",MODE_PRIVATE).getString("preset_"+slot,null);
       int mask=0,speed=0,version=0;try{if(data!=null){String[] p=data.split(",");if(p.length==7&&p[0].equals("v3")){version=3;mask=Integer.parseInt(p[1]);speed=Integer.parseInt(p[6]);}else if(p.length==3||p.length==4){version=1;mask=2;int index=p.length==4?1:0;if(!p[index].equals("none"))mask|=1;}}}catch(Exception e){return null;}
       return new int[]{presetCapabilities(),mask,speed,version};
      }
      public boolean savePresetOptions(int slot,int mask,int speed){
       try{
        if((mask&~presetCapabilities())!=0)return false;
        double pan=0,tilt=0;
        if((mask&1)!=0){double[] pos=dock.position();if(pos==null||pos.length<2||!Double.isFinite(pos[0])||!Double.isFinite(pos[1]))return false;pan=pos[0];tilt=pos[1];}
        final int options=mask;
        float[] optical=cameraUi(()->{
         float z=0,distance=0;
         if((options&2)!=0){z=requestedZoom;if(!Float.isFinite(z)||z<=0)return null;}
         if((options&4)!=0){distance=manualFocus?focusDistance:observedFocusDistance;if(!Float.isFinite(distance)||distance<0)return null;}
         return new float[]{z,distance};
        },null);
        if(optical==null)return false;
        String data="v3,"+mask+","+pan+","+tilt+","+optical[0]+","+optical[1]+","+speed;
        return getSharedPreferences("visca_presets",MODE_PRIVATE).edit().putString("preset_"+slot,data).commit();
       }catch(Exception e){android.util.Log.w("SoundLivePreset","Selective save failed",e);return false;}
      }
      public boolean editPresetSpeed(int slot,int speed){
       android.content.SharedPreferences prefs=getSharedPreferences("visca_presets",MODE_PRIVATE);String key="preset_"+slot;
       String data=prefs.getString(key,null);if(data==null)return false;String[] p=data.split(",");
       if(p.length!=7||!p[0].equals("v3"))return false;
       try{int mask=Integer.parseInt(p[1]);if((mask&1)==0)return false;p[1]=Integer.toString(mask|8);p[6]=Integer.toString(speed);return prefs.edit().putString(key,String.join(",",p)).commit();}catch(Exception e){return false;}
      }
      private boolean recallSelectedPreset(String[] p)throws Exception{
       int mask=Integer.parseInt(p[1]),speed=Integer.parseInt(p[6]);double pan=Double.parseDouble(p[2]),tilt=Double.parseDouble(p[3]);
       float zoom=Float.parseFloat(p[4]),distance=Float.parseFloat(p[5]);
       if(mask<1||mask>15||(mask&7)==0||(mask&~presetCapabilities())!=0||!Double.isFinite(pan)||!Double.isFinite(tilt)||!Float.isFinite(zoom)||!Float.isFinite(distance)||((mask&2)!=0&&zoom<=0)||((mask&4)!=0&&distance<0)||((mask&8)!=0&&((mask&1)==0||speed<1||speed>100)))return false;
       if((mask&1)!=0){
        int ps=(mask&8)!=0?Math.max(1,Math.round(speed*24/100f)):recallPanSpeed;
        int ts=(mask&8)!=0?Math.max(1,Math.round(speed*20/100f)):recallTiltSpeed;
        if(!dock.absolute(pan,tilt,ps,ts))return false;
       }
       if((mask&2)!=0){
        FutureTask<ListenableFuture<Void>> task=new FutureTask<>(()->{zoomDirection=0;ui.removeCallbacks(viscaZoomTick);return applyZoom(zoom,true);});
        ui.post(task);try{ListenableFuture<Void> result=task.get(800,TimeUnit.MILLISECONDS);if(result==null)return false;result.get(900,TimeUnit.MILLISECONDS);}catch(Exception e){task.cancel(false);return false;}
       }
       if((mask&4)!=0){
        FutureTask<ListenableFuture<Void>> task=new FutureTask<>(()->{
         if(camera==null)return null;Float max=characteristic(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE);
         if(max==null||max<=0||!hasMode(characteristic(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES),CaptureRequest.CONTROL_AF_MODE_OFF))return null;
         final Camera current=camera;final long rev=++focusRevision;
         focusDistance=Math.max(0,Math.min(max,distance));manualFocus=true;afLock=false;remoteFocusMode=0;
         current.getCameraControl().cancelFocusAndMetering();
         ListenableFuture<Void> result=applyPro();if(result!=null)result.addListener(()->{if(rev==focusRevision&&camera==current)try{result.get();remoteFocusMode=3;}catch(Exception e){remoteFocusMode=0;}},ContextCompat.getMainExecutor(MainActivity.this));return result;
        });
        ui.post(task);try{ListenableFuture<Void> result=task.get(800,TimeUnit.MILLISECONDS);if(result==null)return false;result.get(900,TimeUnit.MILLISECONDS);}catch(Exception e){task.cancel(false);return false;}
       }
       return true;
      }
      public boolean preset(int operation,int number){if(remoteDockBusy&&operation==2)return false;
       String key="preset_"+number;
       android.content.SharedPreferences prefs=getSharedPreferences("visca_presets",MODE_PRIVATE);
       try{
        if(operation==0)return prefs.edit().remove(key).commit();
        if(operation==1){
         // Zoom is a volatile camera command; saving must not wait on the UI or a USB device.
         zoomDirection=0;
         ui.removeCallbacks(viscaZoomTick);
         float ratio=requestedZoom;
         if(!Float.isFinite(ratio)||ratio<=0){android.util.Log.w("SoundLivePreset","Invalid zoom "+ratio);return false;}
         double[] pos=null;
         if(dock!=null&&dock.connected()){try{pos=dock.position();}catch(Exception e){android.util.Log.w("SoundLivePreset","PAN/TILT unavailable; saving zoom only",e);}}
         String data="v2,"+(pos==null?"none,none":pos[0]+","+pos[1])+","+ratio;
         boolean saved=prefs.edit().putString(key,data).commit();
         android.util.Log.i("SoundLivePreset","SAVE slot="+number+" data="+data+" committed="+saved);
         return saved;
        }
        if(operation==2){
         String saved=prefs.getString(key,null);if(saved==null){android.util.Log.w("SoundLivePreset","Empty preset "+number);return false;}
         String[] parts=saved.split(",");
         if(parts.length==7&&parts[0].equals("v3"))return recallSelectedPreset(parts);
         boolean v2=parts.length==4&&parts[0].equals("v2");
         if(!v2&&parts.length!=3)return false;
         int offset=v2?1:0;
         final float value=Float.parseFloat(parts[offset+2]);
         if(!Float.isFinite(value)||value<0||(!v2&&value>16384))return false;
         boolean motorOk=true;
         if(!parts[offset].equals("none")&&dock!=null&&dock.connected()){
          double pan=Double.parseDouble(parts[offset]),tilt=Double.parseDouble(parts[offset+1]);
          motorOk=dock.absolute(pan,tilt,recallPanSpeed,recallTiltSpeed);
         }
         java.util.concurrent.FutureTask<ListenableFuture<Void>> task=new java.util.concurrent.FutureTask<>(()->{
          zoomDirection=0;ui.removeCallbacks(viscaZoomTick);
          if(camera==null)return null;
          ZoomState z=camera.getCameraInfo().getZoomState().getValue();if(z==null)return null;
          float ratio=v2?value:z.getMinZoomRatio()+(z.getMaxZoomRatio()-z.getMinZoomRatio())*value/16384f;
          return applyZoom(ratio,true);
         });
         ui.post(task);
         try{ListenableFuture<Void> future=task.get(800,java.util.concurrent.TimeUnit.MILLISECONDS);if(future==null)return false;future.get(500,java.util.concurrent.TimeUnit.MILLISECONDS);return motorOk;}
         catch(Exception e){task.cancel(false);android.util.Log.e("SoundLivePreset","Recall failed slot="+number,e);return false;}
        }
       }catch(Exception e){android.util.Log.e("SoundLivePreset","Preset operation="+operation+" slot="+number,e);return false;}
       return false;
      }
      @Override public int[][] imageSettings(int group){
       java.util.concurrent.FutureTask<int[][]> task=new java.util.concurrent.FutureTask<>(()->MainActivity.this.imageSettings(group));
       ui.post(task);try{return task.get(700,TimeUnit.MILLISECONDS);}catch(Exception e){task.cancel(false);return null;}
      }
      @Override public boolean imageSet(int group,int[][] values){
       java.util.concurrent.FutureTask<ListenableFuture<Void>> task=new java.util.concurrent.FutureTask<>(()->changeImageSettings(group,values));
       ui.post(task);try{ListenableFuture<Void> f=task.get(500,TimeUnit.MILLISECONDS);if(f==null)return false;f.get(850,TimeUnit.MILLISECONDS);return true;}catch(Exception e){task.cancel(false);android.util.Log.w("SoundLiveImage","Image settings not confirmed",e);return false;}
      }
      @Override public int focusMode(){return remoteFocusMode;}
      @Override public boolean focus(int mode){
       if(mode<1||mode>5)return false;
       java.util.concurrent.FutureTask<Boolean> task=new java.util.concurrent.FutureTask<>(()->{
        if(camera==null||view==null)return false;
        Float max=characteristic(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE);
        if(max==null||max<=0||!hasMode(characteristic(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES),CaptureRequest.CONTROL_AF_MODE_OFF))return false;
        final Camera current=camera;final long rev=++focusRevision;
        if(mode==2){
         manualFocus=false;afLock=false;remoteFocusMode=0;
         current.getCameraControl().cancelFocusAndMetering();
         ListenableFuture<Void> f=applyPro();
         f.addListener(()->{if(rev!=focusRevision||camera!=current)return;try{f.get();remoteFocusMode=2;}catch(Exception e){remoteFocusMode=0;}},ContextCompat.getMainExecutor(MainActivity.this));
         return true;
        }
        if(mode>=3){
         float distance=manualFocus?focusDistance:observedFocusDistance;
         if(!Float.isFinite(distance))return false;
         if(mode==4)distance+=max/40f;else if(mode==5)distance-=max/40f;
         focusDistance=Math.max(0,Math.min(max,distance));manualFocus=true;afLock=false;remoteFocusMode=0;
         current.getCameraControl().cancelFocusAndMetering();
         ListenableFuture<Void> f=applyPro();
         f.addListener(()->{if(rev!=focusRevision||camera!=current)return;try{f.get();remoteFocusMode=3;}catch(Exception e){remoteFocusMode=0;}},ContextCompat.getMainExecutor(MainActivity.this));
         return true;
        }
        if(view.getWidth()==0||view.getHeight()==0)return false;
        MeteringPoint point=view.getMeteringPointFactory().createPoint(view.getWidth()/2f,view.getHeight()/2f);
        FocusMeteringAction action=new FocusMeteringAction.Builder(point,FocusMeteringAction.FLAG_AF).disableAutoCancel().build();
        if(!current.getCameraInfo().isFocusMeteringSupported(action))return false;
        manualFocus=false;afLock=false;remoteFocusMode=4;
        current.getCameraControl().cancelFocusAndMetering();
        ListenableFuture<Void> ready=applyPro();
        ready.addListener(()->{
         if(rev!=focusRevision||camera!=current)return;
         try{ready.get();ListenableFuture<FocusMeteringResult> f=current.getCameraControl().startFocusAndMetering(action);
          f.addListener(()->{
           if(rev!=focusRevision||camera!=current)return;
           try{if(!f.get().isFocusSuccessful()){remoteFocusMode=0;return;}
            afLock=true;
            // Where the lens reports its distance, freeze that exact diopter setting.
            float measured=observedFocusDistance;
            if(Float.isFinite(measured)){
             focusDistance=Math.max(0,Math.min(max,measured));manualFocus=true;
             ListenableFuture<Void> locked=applyPro();
             locked.addListener(()->{if(rev!=focusRevision||camera!=current)return;try{locked.get();remoteFocusMode=1;}catch(Exception e){remoteFocusMode=0;}},ContextCompat.getMainExecutor(MainActivity.this));
            }else remoteFocusMode=1;
           }catch(Exception e){remoteFocusMode=0;}
          },ContextCompat.getMainExecutor(MainActivity.this));
         }catch(Exception e){remoteFocusMode=0;}
        },ContextCompat.getMainExecutor(MainActivity.this));
        return true;
       });
       ui.post(task);try{return task.get(1200,TimeUnit.MILLISECONDS);}catch(Exception e){task.cancel(false);return false;}
      }
      
      public void stop(){if(dock!=null)dock.stop();ui.post(()->{zoomDirection=0;ui.removeCallbacks(viscaZoomTick);});}
    });
    refreshViscaButton();getPreferences(MODE_PRIVATE).edit().remove("viscaLocal").putString("viscaRemote",r).putBoolean("viscaAutoStart",true).apply();Toast.makeText(this,"VISCA actif • Wi-Fi / Ethernet • UDP 52381",Toast.LENGTH_LONG).show();
   }catch(Exception e){refreshViscaButton();Toast.makeText(this,"VISCA : "+e.getMessage(),Toast.LENGTH_LONG).show();}
  }
  private String readOpticsStatus(){
  if(camera==null)return null;
  ZoomState z=camera.getCameraInfo().getZoomState().getValue();
  float distance=observedFocusDistance;
  Integer calibration=characteristic(CameraCharacteristics.LENS_INFO_FOCUS_DISTANCE_CALIBRATION);
  String unit=calibration!=null&&calibration==CameraCharacteristics.LENS_INFO_FOCUS_DISTANCE_CALIBRATION_CALIBRATED?"D":"relative";
  String mode=manualFocus?(afLock?"AF_LOCK":"MANUAL"):observedAfMode==CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE||observedAfMode==CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_VIDEO?"AF_CONTINUOUS":observedAfMode==CaptureRequest.CONTROL_AF_MODE_AUTO?"AF_AUTO":observedAfMode==CaptureRequest.CONTROL_AF_MODE_OFF?"OFF":"UNKNOWN";
  String[] states={"INACTIVE","PASSIVE_SCAN","PASSIVE_FOCUSED","ACTIVE_SCAN","FOCUSED_LOCKED","NOT_FOCUSED_LOCKED","PASSIVE_UNFOCUSED"};
  String state=observedAfState>=0&&observedAfState<states.length?states[observedAfState]:"UNKNOWN";
  return String.format(java.util.Locale.US,"OPTICS zoom=%s target=%.3f min=%s max=%s focus=%s focus_target=%s unit=%s mode=%s af=%s",
   z==null?"NA":String.format(java.util.Locale.US,"%.3f",z.getZoomRatio()),requestedZoom,z==null?"NA":String.format(java.util.Locale.US,"%.3f",z.getMinZoomRatio()),z==null?"NA":String.format(java.util.Locale.US,"%.3f",z.getMaxZoomRatio()),Float.isFinite(distance)?String.format(java.util.Locale.US,"%.4f",distance):"NA",manualFocus?String.format(java.util.Locale.US,"%.4f",focusDistance):"NA",unit,mode,state);
 }
 private void changeZoom(int direction){applyZoom(requestedZoom*(direction>0?1.12f:1f/1.12f),true);}
 private ListenableFuture<Void> applyZoom(float ratio,boolean show){
 if(camera==null)return null;
 ZoomState z=camera.getCameraInfo().getZoomState().getValue();if(z==null)return null;
 requestedZoom=Math.max(z.getMinZoomRatio(),Math.min(z.getMaxZoomRatio(),ratio));
 ListenableFuture<Void> result=camera.getCameraControl().setZoomRatio(requestedZoom);
 viscaZoomPosition=z.getMaxZoomRatio()>z.getMinZoomRatio()?Math.round(16384*(requestedZoom-z.getMinZoomRatio())/(z.getMaxZoomRatio()-z.getMinZoomRatio())):0;
 if(show){zoomBadge.setText(String.format(java.util.Locale.FRANCE,"%.1f×",requestedZoom));zoomBadge.setVisibility(View.VISIBLE);ui.removeCallbacks(hideZoom);ui.postDelayed(hideZoom,1500);}
  return result;
 }
 @Override public boolean onKeyDown(int key,KeyEvent event){if(key==KeyEvent.KEYCODE_VOLUME_UP||key==KeyEvent.KEYCODE_VOLUME_DOWN){changeZoom(key==KeyEvent.KEYCODE_VOLUME_UP?1:-1);return true;}return super.onKeyDown(key,event);}
 @Override public boolean onKeyUp(int key,KeyEvent event){if(key==KeyEvent.KEYCODE_VOLUME_UP||key==KeyEvent.KEYCODE_VOLUME_DOWN)return true;return super.onKeyUp(key,event);}
 private void updateAgentBadge(){
 if(agentDot==null||agentBadge==null||agent==null)return;
 String value=agent.status();
 int color=!agentEnabled?0xff9ca3af:!(live||Scoreboard.enabled())?0xffffa43a:value.startsWith("Agent connecté")?0xff19bd68:value.startsWith("Agent hors ligne")?0xffec303d:0xffffa43a;
 agentDot.setBackground(round(color,8));agentBadge.setContentDescription(!agentEnabled?"Agent désactivé":!(live||Scoreboard.enabled())?"Agent en attente de diffusion":value);
 }
 private final class BatteryIcon extends View {
    private final android.graphics.Paint paint=new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG);
    private int level=-1,tint=Color.WHITE;private boolean charging=false;
    BatteryIcon(){super(MainActivity.this);setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);}
    void update(int value,boolean charge,int color){if(level==value&&charging==charge&&tint==color)return;level=value;charging=charge;tint=color;invalidate();}
    @Override protected void onDraw(android.graphics.Canvas canvas){
        super.onDraw(canvas);canvas.save();canvas.scale(getWidth()/24f,getHeight()/16f);
        paint.setColor(tint);paint.setStrokeWidth(1.6f);paint.setStrokeCap(android.graphics.Paint.Cap.ROUND);paint.setStrokeJoin(android.graphics.Paint.Join.ROUND);
        paint.setStyle(android.graphics.Paint.Style.STROKE);
        if(charging){
            android.graphics.Path bolt=new android.graphics.Path();bolt.moveTo(13.5f,.5f);bolt.lineTo(5.5f,9f);bolt.lineTo(11.5f,9f);bolt.lineTo(10.5f,15.5f);bolt.lineTo(18.5f,6.5f);bolt.lineTo(12.5f,6.5f);bolt.close();paint.setStyle(android.graphics.Paint.Style.FILL);canvas.drawPath(bolt,paint);
        }else{
            canvas.drawRoundRect(1.5f,3.2f,20.2f,12.8f,2.1f,2.1f,paint);
            canvas.drawLine(23f,6.5f,23f,9.5f,paint);
            if(level>=0&&level<=100){paint.setStyle(android.graphics.Paint.Style.FILL);float width=14.9f*level/100f;if(width>0)canvas.drawRoundRect(3.4f,5.1f,3.4f+width,10.9f,.8f,.8f,paint);}
        }
        canvas.restore();
    }
 }
 private final class ThermalIcon extends View {
    private final android.graphics.Paint paint=new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG);
    private int tint=Color.WHITE;
    ThermalIcon(){super(MainActivity.this);setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);}
    void update(int color){if(tint!=color){tint=color;invalidate();}}
    @Override protected void onDraw(android.graphics.Canvas c){
        super.onDraw(c);c.save();c.scale(getWidth()/16f,getHeight()/20f);
        paint.setColor(tint);paint.setStrokeWidth(1.7f);paint.setStrokeCap(android.graphics.Paint.Cap.ROUND);paint.setStrokeJoin(android.graphics.Paint.Join.ROUND);paint.setStyle(android.graphics.Paint.Style.STROKE);
        android.graphics.Path shape=new android.graphics.Path();shape.moveTo(5,12);shape.lineTo(5,4);shape.cubicTo(5,0,11,0,11,4);shape.lineTo(11,12);shape.cubicTo(17,17,10,22,5,18);shape.cubicTo(2,16,2,14,5,12);shape.close();c.drawPath(shape,paint);c.drawLine(8,7,8,15,paint);paint.setStyle(android.graphics.Paint.Style.FILL);c.drawCircle(8,15,2.1f,paint);c.restore();
    }
 }
 private void layoutTopStatus(){
    if(topStatus==null||tallyBadge==null)return;
    FrameLayout.LayoutParams lp=(FrameLayout.LayoutParams)topStatus.getLayoutParams();
    int top=dp(12)+(immersive?0:safeTopInset),right=safeRightInset+dp(8),left=safeLeftInset+dp(8);
    if(lp.topMargin!=top||lp.rightMargin!=right||lp.leftMargin!=left){lp.topMargin=top;lp.rightMargin=right;lp.leftMargin=left;topStatus.setLayoutParams(lp);}
    fitStatusBadges();
 }
 private void fitStatusBadges(){
    if(topStatus==null||tallyBadge==null||cameraRoot==null)return;
    if(cameraRoot.getWidth()==0||topStatus.getWidth()==0)return;
    FrameLayout.LayoutParams lp=(FrameLayout.LayoutParams)tallyBadge.getLayoutParams();
    int available=cameraRoot.getWidth()-topStatus.getWidth()-safeLeftInset-safeRightInset-dp(20);
    int base=dp(12)+(immersive?0:safeTopInset);
    int statusBottom=((FrameLayout.LayoutParams)topStatus.getLayoutParams()).topMargin+topStatus.getMeasuredHeight();
    int target=tallyBadge.getVisibility()==View.VISIBLE&&tallyBadge.getMeasuredWidth()>available?statusBottom+dp(4):base;
    int left=safeLeftInset+dp(10);
    // Keep the histogram fixed. Only move TALLY if the portrait layout would overlap it.
    if(tallyBadge.getVisibility()==View.VISIBLE&&histogramView!=null&&histogramView.getVisibility()==View.VISIBLE&&getResources().getConfiguration().orientation==Configuration.ORIENTATION_PORTRAIT){
     FrameLayout.LayoutParams hp=(FrameLayout.LayoutParams)histogramView.getLayoutParams();
     if(target<hp.topMargin+hp.height&&target+tallyBadge.getMeasuredHeight()>hp.topMargin&&left<hp.leftMargin+hp.width&&left+tallyBadge.getMeasuredWidth()>hp.leftMargin){
      int beside=hp.leftMargin+hp.width+dp(6);
      if(beside+tallyBadge.getMeasuredWidth()<=cameraRoot.getWidth()-safeRightInset-dp(8))left=beside;
      else target=hp.topMargin+hp.height+dp(4);
     }
    }
    if(lp.leftMargin!=left||lp.topMargin!=target){lp.leftMargin=left;lp.topMargin=target;tallyBadge.setLayoutParams(lp);}
 }
 private void updateThermal(){
    if(thermalBadge==null||thermalIcon==null)return;
    long now=SystemClock.elapsedRealtime();if(thermalCheckedAt>=0&&now-thermalCheckedAt<3000)return;thermalCheckedAt=now;
    int tenth=batteryState!=null&&batteryState.temperatureTenths!=null?batteryState.temperatureTenths:Integer.MIN_VALUE;
    boolean measured=tenth>=-400&&tenth<=1000&&tenth!=0;
    int status=-1;
    if(Build.VERSION.SDK_INT>=29){PowerManager pm=(PowerManager)getSystemService(POWER_SERVICE);if(pm!=null)status=pm.getCurrentThermalStatus();}
    String[] labels={"Normal","Léger","Modéré","Élevé","Critique","Urgence","Arrêt"};
    String label=status>=0&&status<labels.length?labels[status]:"—";
    int color=(measured&&tenth>=450)||status>=4?0xffff5252:(measured&&tenth>=400)||status>=2?0xffffb454:measured||status>=0?0xff8de0ad:Color.WHITE;
    thermalBadge.setText(measured?String.format(java.util.Locale.FRANCE,"%.1f °C",tenth/10.0):label);
    thermalBadge.setTextColor(color);thermalIcon.update(color);
    thermalBadge.setContentDescription((measured?"Température batterie "+thermalBadge.getText():"Température batterie indisponible")+", état thermique "+label);
 }
 private void updateBattery(){
 if(batteryBadge==null||batteryManager==null)return;
 long now=SystemClock.elapsedRealtime();
 if(batteryState==null||batteryCheckedAt<0||now-batteryCheckedAt>=1000){batteryState=BatteryState.read(this);batteryCheckedAt=now;}
 int level=batteryState.percent;boolean powered=batteryState.plugged||batteryState.charging;
 int color=level>=0&&level<=20&&!powered?0xffff5252:Color.WHITE;
 batteryBadge.setText(level>=0&&level<=100?level+" %":"—");
 batteryBadge.setTextColor(color);batteryBadge.setContentDescription((level>=0&&level<=100?"Batterie "+level+" pour cent":"Batterie inconnue")+(batteryState.charging?", en charge":powered?", branchée":batteryState.known?", sur batterie":""));
 if(batteryIcon!=null)batteryIcon.update(level,powered,color);
 updateThermal();
 }
 private void showAgent(){
 LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(20),dp(10),dp(20),dp(10));
 Switch enabled=new Switch(this);enabled.setText("Agent pendant la diffusion ou la reconnaissance");enabled.setChecked(agentEnabled);box.addView(enabled);
 TextView hint=new TextView(this);hint.setText("Crée un agent dans Monitoring NDI avec le nom exact de l’émetteur : "+(activeSource.isEmpty()?machineName:activeSource.split(" \\(",2)[0])+"\n"+agent.status());box.addView(hint);
 EditText server=new EditText(this);server.setSingleLine(true);server.setHint("http://IP-régie:8765 ou HTTPS");server.setText(agentServer);box.addView(server);
 EditText token=new EditText(this);token.setSingleLine(true);token.setInputType(android.text.InputType.TYPE_CLASS_TEXT|android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD);token.setHint("Jeton agent (64 caractères)");token.setText(agentToken);box.addView(token);
 EditText ca=new EditText(this);ca.setHint("CA privée PEM/base64 (facultatif)");ca.setText(agentCA);ca.setMaxLines(3);box.addView(ca);
 TextView tls=new TextView(this);tls.setText("Découverte HTTPS automatique par l’IP locale de la régie (port 8765). Les diagnostics sont toujours envoyés en HTTPS. Certificat CA manuel facultatif.");box.addView(tls);
 Switch debug=new Switch(this);debug.setText("Mode débogage");debug.setChecked(debugEnabled);box.addView(debug);
 debug.setOnCheckedChangeListener((v,checked)->{debugEnabled=checked;agent.setDebug(checked);getPreferences(MODE_PRIVATE).edit().putBoolean("agentDebug",checked).apply();});
 Button test=new Button(this);test.setText("Tester la connexion");styleButton(test,0xff344256);box.addView(test);
 test.setOnClickListener(v->agent.test(server.getText().toString().trim(),token.getText().toString().trim().toLowerCase(java.util.Locale.ROOT),ca.getText().toString().trim(),MobileAgent.hostOf(activeSource,machineName)));
 Button journal=new Button(this);journal.setText("Journal de débogage");styleButton(journal,0xff344256);box.addView(journal);journal.setOnClickListener(v->showDebugJournal());
 ScrollView scroll=new ScrollView(this);scroll.addView(box);
 android.app.AlertDialog dialog=new android.app.AlertDialog.Builder(this).setTitle("Monitoring NDI").setView(scroll).setNegativeButton("Annuler",null).setPositiveButton("Enregistrer",null).create();
 dialog.setOnShowListener(v->dialog.getButton(android.app.AlertDialog.BUTTON_POSITIVE).setOnClickListener(b->{String address=server.getText().toString().trim(),key=token.getText().toString().trim().toLowerCase(java.util.Locale.ROOT);
 if(enabled.isChecked()&&!MobileAgent.validServer(address)){server.setError("Adresse HTTPS ou IP locale avec port 8765 requise");return;}
 if(enabled.isChecked()&&!key.matches("[0-9a-f]{64}")){token.setError("Jeton invalide");return;}
 agent.stop();agentServer=address;agentToken=key;agentCA=ca.getText().toString().trim();agentEnabled=enabled.isChecked();getPreferences(MODE_PRIVATE).edit().putString("agentServer",agentServer).putString("agentToken",agentToken).putString("agentCA",agentCA).putBoolean("agentEnabled",agentEnabled).apply();agentTick=0;dialog.dismiss();}));dialog.show();
 Runnable update=new Runnable(){public void run(){if(!dialog.isShowing())return;hint.setText("Nom à associer : "+MobileAgent.hostOf(activeSource,machineName)+"\n"+agent.status());ui.postDelayed(this,500);}};ui.post(update);
 }
 private String debugSnapshot(){
 return "SoundLive Camera "+appVersion()+" · "+Build.MODEL+" · Android "+Build.VERSION.RELEASE+"\nNom configuré : "+machineName+"\nSource NDI réelle : "+(activeSource.isEmpty()?"—":activeSource)+"\nDiffusion : "+(live?"active":"arrêtée")+" · "+sentWidth+"×"+sentHeight+" · "+String.format(java.util.Locale.ROOT,"%.1f",measuredFps)+" FPS · "+(fastYuv?"UYVY":"BGRA")+"\n"+performance+"\n"+resourceText+"\nAgent : "+agent.status()+"\n\n"+agent.journal();
 }
 private void showDebugJournal(){
 LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(16),dp(10),dp(16),dp(10));
 TextView journal=new TextView(this);journal.setTextSize(12);journal.setTypeface(android.graphics.Typeface.MONOSPACE);journal.setTextIsSelectable(true);
 ScrollView scroll=new ScrollView(this);scroll.addView(journal);box.addView(scroll,new LinearLayout.LayoutParams(-1,dp(300)));
 android.app.AlertDialog dialog=new android.app.AlertDialog.Builder(this).setTitle("Débogage SoundLive").setView(box).setNegativeButton("Fermer",null).setNeutralButton("Effacer",(d,w)->agent.clearJournal()).setPositiveButton("Copier",(d,w)->{android.content.ClipboardManager clipboard=(android.content.ClipboardManager)getSystemService(CLIPBOARD_SERVICE);clipboard.setPrimaryClip(android.content.ClipData.newPlainText("SoundLive debug",debugSnapshot()));Toast.makeText(this,"Journal copié",Toast.LENGTH_SHORT).show();}).create();
 dialog.show();Runnable update=new Runnable(){public void run(){if(!dialog.isShowing())return;journal.setText(debugSnapshot());ui.postDelayed(this,1000);}};ui.post(update);
 }
 private void applyImageControls(){
 if(live)imageControls(colorBrightness,colorContrast,colorSaturation,colorGamma,histogramEnabled);
 if(histogramView!=null){histogramView.setVisibility(live&&histogramEnabled?View.VISIBLE:View.GONE);fitStatusBadges();}
 }
 private void showVideoSettings(){
 LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(20),dp(10),dp(20),dp(10));
 Switch yuv=new Switch(this);yuv.setText("Transmission YUV optimisée");yuv.setChecked(fastYuv);box.addView(yuv);
 java.util.ArrayList<String> ids=new java.util.ArrayList<>(),labels=new java.util.ArrayList<>();ids.add("");labels.add("Objectif automatique");
 if(provider!=null)for(CameraInfo ci:provider.getAvailableCameraInfos()){
 Camera2CameraInfo c2=Camera2CameraInfo.from(ci);Integer facing=c2.getCameraCharacteristic(CameraCharacteristics.LENS_FACING);if(facing==null||facing!=(front.isChecked()?CameraCharacteristics.LENS_FACING_FRONT:CameraCharacteristics.LENS_FACING_BACK))continue;
 float[] focal=c2.getCameraCharacteristic(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS);String id=c2.getCameraId();ids.add(id);labels.add("Caméra "+id+(focal!=null&&focal.length>0?String.format(java.util.Locale.FRANCE," · %.1f mm",focal[0]):""));
 }
 Spinner lens=new Spinner(this);lens.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,labels));lens.setSelection(Math.max(0,ids.indexOf(lensId)));box.addView(lens);
 TextView profileLabel=new TextView(this);profileLabel.setText("Profil image NDI");box.addView(profileLabel);
 Spinner profile=new Spinner(this);profile.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,new String[]{"Réglages actuels","Standard","Concert","Mariage","Extérieur","Faible luminosité"}));box.addView(profile);
 SeekBar brightness=proSlider(box,"Luminosité",50,Math.round((colorBrightness+0.25f)*100),true,v->String.format(java.util.Locale.FRANCE,"%+.0f %%",v-25.0));
 SeekBar contrast=proSlider(box,"Contraste",100,Math.round((colorContrast-0.5f)*100),true,v->String.format(java.util.Locale.FRANCE,"%.2f×",0.5+v/100.0));
 SeekBar saturation=proSlider(box,"Saturation",200,Math.round(colorSaturation*100),true,v->String.format(java.util.Locale.FRANCE,"%.2f×",v/100.0));
 SeekBar gamma=proSlider(box,"Gamma",150,Math.round((colorGamma-0.5f)*100),true,v->String.format(java.util.Locale.FRANCE,"%.2f",0.5+v/100.0));
 Switch histogram=proSwitch(box,"Histogramme du flux transmis",histogramEnabled,true);
 int[][] presets={{0,0,0,0},{25,50,100,50},{23,57,90,55},{25,45,95,55},{22,52,105,50},{29,43,95,70}};
 profile.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener(){public void onItemSelected(AdapterView<?> p,View v,int i,long id){if(i>0){brightness.setProgress(presets[i][0]);contrast.setProgress(presets[i][1]);saturation.setProgress(presets[i][2]);gamma.setProgress(presets[i][3]);}}public void onNothingSelected(AdapterView<?> p){}});
 TextView processing=new TextView(this);processing.setText("Les corrections sont appliquées au flux NDI, pas à l’aperçu caméra natif. L’histogramme représente le flux corrigé. Les profils sont des points de départ et non des calibrations.");box.addView(processing);
 TextView hint=new TextView(this);hint.setText("UYVY 4:2:2 réduit les conversions. Désactive cette option si les couleurs ou les performances sont incorrectes.");box.addView(hint);
 ScrollView imageScroll=new ScrollView(this);imageScroll.addView(box);new android.app.AlertDialog.Builder(this).setTitle("Qualité d’image").setView(imageScroll).setNegativeButton("Annuler",null).setPositiveButton("Appliquer",(d,w)->{String selected=ids.get(lens.getSelectedItemPosition());boolean changed=!selected.equals(lensId)||fastYuv!=yuv.isChecked();if(!selected.equals(lensId)){lensId=selected;requestedZoom=1;resetProValues();requestedMode=new VideoMode(1280,720,25);}fastYuv=yuv.isChecked();colorBrightness=(brightness.getProgress()-25)/100f;colorContrast=0.5f+contrast.getProgress()/100f;colorSaturation=saturation.getProgress()/100f;colorGamma=0.5f+gamma.getProgress()/100f;histogramEnabled=histogram.isChecked();getPreferences(MODE_PRIVATE).edit().putBoolean("fastYuv",fastYuv).putFloat("imageBrightness",colorBrightness).putFloat("imageContrast",colorContrast).putFloat("imageSaturation",colorSaturation).putFloat("imageGamma",colorGamma).putBoolean("imageHistogram",histogramEnabled).apply();applyImageControls();if(changed)bind();}).show();
 }
 private void updateCameraNameBadge(){
 if(cameraNameBadge!=null&&name!=null){String label=name.getText().toString().trim();cameraNameBadge.setText(label.isEmpty()?"Caméra sans nom":label);}
 }
 private void showMachineName(){
 if(live)return;
 EditText field=new EditText(this);field.setSingleLine(true);field.setText(machineName);field.setSelectAllOnFocus(true);field.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(63)});
 android.app.AlertDialog dialog=new android.app.AlertDialog.Builder(this).setTitle("Nom de l’appareil NDI").setMessage("Remplace LOCALHOST. Utilise un nom unique par appareil (lettres, chiffres et tirets). Si nécessaire, ferme puis relance l’application après modification.").setView(field).setNegativeButton("Annuler",null).setPositiveButton("Enregistrer",null).create();
 dialog.setOnShowListener(v->dialog.getButton(android.app.AlertDialog.BUTTON_POSITIVE).setOnClickListener(b->{String value=field.getText().toString().trim().toUpperCase(java.util.Locale.ROOT);if(!value.matches("[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?")||value.equals("LOCALHOST")){field.setError("Nom unique valide requis");return;}machineName=value;getPreferences(MODE_PRIVATE).edit().putString("ndiMachineName",value).apply();machineButton.setText("NDI : "+value);dialog.dismiss();}));dialog.show();
 }
 private String writeNdiConfig() throws Exception{
 java.io.File dir=new java.io.File(getFilesDir(),"ndi");if(!dir.isDirectory()&&!dir.mkdirs())throw new java.io.IOException("Dossier NDI indisponible");
 org.json.JSONObject root=new org.json.JSONObject();root.put("ndi",new org.json.JSONObject().put("machinename",machineName));
 android.util.AtomicFile file=new android.util.AtomicFile(new java.io.File(dir,"ndi-config.v1.json"));java.io.FileOutputStream out=file.startWrite();
 try{out.write(root.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8));file.finishWrite(out);}catch(Exception e){file.failWrite(out);throw e;}return dir.getAbsolutePath();
 }
 // Display-only blackout: keep this Activity, camera, NDI and VISCA running.
 private void hideBlackoutBars(Window window){
  if(window==null)return;
  window.getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN|View.SYSTEM_UI_FLAG_HIDE_NAVIGATION|View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY|View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN|View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION|View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
  if(Build.VERSION.SDK_INT>=30){WindowInsetsController c=window.getInsetsController();if(c!=null){c.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);c.hide(WindowInsets.Type.systemBars());}}
 }
 private boolean setScreenBlanked(boolean blank){
  if(blank==screenBlanked)return true;
  if(!blank){
   android.app.Dialog dialog=blackoutDialog;blackoutDialog=null;screenBlanked=false;
   if(dialog!=null)dialog.dismiss();return true;
  }
  if(isFinishing()||isDestroyed())return false;
  final android.app.Dialog dialog=new android.app.Dialog(this,android.R.style.Theme_Material_NoActionBar_Fullscreen){
   @Override public void onWindowFocusChanged(boolean focused){super.onWindowFocusChanged(focused);if(focused)hideBlackoutBars(getWindow());}
  };
  View black=new View(this);black.setBackgroundColor(Color.BLACK);black.setContentDescription("Écran éteint. Appuyez deux fois pour rallumer.");black.setClickable(true);
  GestureDetector wake=new GestureDetector(this,new GestureDetector.SimpleOnGestureListener(){
   @Override public boolean onDown(MotionEvent e){return true;}
   @Override public boolean onDoubleTapEvent(MotionEvent e){if(e.getActionMasked()==MotionEvent.ACTION_UP)setScreenBlanked(false);return true;}
  });
  black.setOnTouchListener((v,e)->{wake.onTouchEvent(e);return true;});
  dialog.setCancelable(false);dialog.setCanceledOnTouchOutside(false);dialog.setContentView(black);
  Window window=dialog.getWindow();if(window==null)return false;
  window.setBackgroundDrawable(new android.graphics.drawable.ColorDrawable(Color.BLACK));window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON|WindowManager.LayoutParams.FLAG_FULLSCREEN);
  WindowManager.LayoutParams lp=window.getAttributes();lp.screenBrightness=0.01f;if(Build.VERSION.SDK_INT>=28)lp.layoutInDisplayCutoutMode=WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;window.setAttributes(lp);
  dialog.setOnDismissListener(d->{if(blackoutDialog==dialog){blackoutDialog=null;screenBlanked=false;}});
  try{dialog.show();window.setLayout(-1,-1);hideBlackoutBars(window);blackoutDialog=dialog;screenBlanked=true;return true;}catch(Exception e){dialog.dismiss();return false;}
 }
 private void setCameraFullscreen(boolean enabled){
 immersive=enabled;if(cameraNameBadge!=null){updateCameraNameBadge();cameraNameBadge.setVisibility(enabled?View.VISIBLE:View.GONE);}if(batteryBadge!=null)updateBattery();updateAgentBadge();controls.setVisibility(enabled?View.GONE:View.VISIBLE);full.setVisibility(enabled?View.GONE:View.VISIBLE);
 getWindow().getDecorView().setSystemUiVisibility(enabled?(View.SYSTEM_UI_FLAG_FULLSCREEN|View.SYSTEM_UI_FLAG_HIDE_NAVIGATION|View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY|View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN|View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION|View.SYSTEM_UI_FLAG_LAYOUT_STABLE):0);
 if(cameraRoot!=null){layoutTopStatus();cameraRoot.requestApplyInsets();}
 }
 @Override public void onBackPressed(){if(immersive)setCameraFullscreen(false);else super.onBackPressed();}
 @Override public void onRequestPermissionsResult(int r,String[] p,int[] g){super.onRequestPermissionsResult(r,p,g);if(r==1&&g.length>0&&g[0]==PackageManager.PERMISSION_GRANTED)initCamera();if(r==2){if(g.length>0&&g[0]==PackageManager.PERMISSION_GRANTED&&live&&mic.isChecked())startMic();else mic.setChecked(false);}}
 private void initCamera(){ListenableFuture<ProcessCameraProvider> f=ProcessCameraProvider.getInstance(this);f.addListener(()->{try{provider=f.get();bind();}catch(Exception e){status.setText(e.toString());}},ContextCompat.getMainExecutor(this));}
 private CameraSelector selectorForLens(){
 CameraSelector.Builder b=new CameraSelector.Builder().requireLensFacing(front.isChecked()?CameraSelector.LENS_FACING_FRONT:CameraSelector.LENS_FACING_BACK);
 if(!lensId.isEmpty())b.addCameraFilter(infos->{java.util.ArrayList<CameraInfo> out=new java.util.ArrayList<>();for(CameraInfo i:infos)if(lensId.equals(Camera2CameraInfo.from(i).getCameraId()))out.add(i);return out;});return b.build();
 }
 private void refreshVideoModes(){
 if(camera==null)return;
 android.hardware.camera2.params.StreamConfigurationMap map=characteristic(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
 Range<Integer>[] ranges=characteristic(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES);
 java.util.ArrayList<VideoMode> modes=new java.util.ArrayList<>();
 if(map!=null){
 Size[] sizes=map.getOutputSizes(android.graphics.ImageFormat.YUV_420_888);
 for(int[] size:new int[][]{{1280,720},{1920,1080},{2560,1440},{3840,2160}}){
 Size s=new Size(size[0],size[1]);if(sizes==null||!java.util.Arrays.asList(sizes).contains(s))continue;
 long min=map.getOutputMinFrameDuration(android.graphics.ImageFormat.YUV_420_888,s);
 for(int rate:new int[]{25,30,50,60}){boolean supported=rate<=30;boolean exact=false;if(ranges!=null)for(Range<Integer> range:ranges){if(range.contains(rate))exact=true;}if(rate>30)supported=exact&&min>0;
 if(supported&&(min==0||min<=1000000000.0/rate*1.03))modes.add(new VideoMode(size[0],size[1],rate));}
 }
 }
 if(modes.isEmpty())modes.add(new VideoMode(1280,720,25));
 int selected=-1;for(int i=0;i<modes.size();i++){VideoMode m=modes.get(i);if(m.w==requestedMode.w&&m.h==requestedMode.h&&m.fps==requestedMode.fps){selected=i;break;}}
 if(selected<0){modes.add(0,requestedMode);selected=0;}
 updatingModes=true;videoModes.clear();videoModes.addAll(modes);quality.setAdapter(new ArrayAdapter<VideoMode>(this,android.R.layout.simple_spinner_dropdown_item,videoModes));quality.setSelection(selected,false);updatingModes=false;
 }
 // Select an advertised Camera2 range before binding both use cases.
 private Range<Integer> chooseCaptureRange(CameraSelector selected,Size size,int target){
  try{
   java.util.List<CameraInfo> infos=selected.filter(provider.getAvailableCameraInfos());
   if(infos.isEmpty())return null;
   Camera2CameraInfo info=Camera2CameraInfo.from(infos.get(0));
   Range<Integer>[] ranges=info.getCameraCharacteristic(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES);
   if(ranges==null||ranges.length==0)return null;
   int maxRate=120;
   android.hardware.camera2.params.StreamConfigurationMap map=info.getCameraCharacteristic(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
   if(map!=null){
    try{long min=map.getOutputMinFrameDuration(android.graphics.ImageFormat.YUV_420_888,size);if(min>0)maxRate=Math.max(1,(int)Math.floor(1_030_000_000.0/min));}catch(IllegalArgumentException ignored){}
   }
   int[][] options=new int[ranges.length][2];
   for(int i=0;i<ranges.length;i++){options[i][0]=ranges[i].getLower();options[i][1]=ranges[i].getUpper();}
   int[] range=FrameCadence.selectRange(options,target,maxRate);
   return range==null?null:new Range<>(range[0],range[1]);
  }catch(Exception e){android.util.Log.w("SoundLiveCamera","Cadence caméra non disponible",e);return null;}
 }
 private void bind(){bind(true);}
 private void bind(boolean requestCadence){
 if(provider==null||view.getDisplay()==null)return;
 try{
 provider.unbindAll();
 int rotation=view.getDisplay().getRotation();
 fps=requestedMode.fps;cadence.reset();appliedCadence=null;
 Size size=new Size(requestedMode.w,requestedMode.h);
 ResolutionSelector selector=new ResolutionSelector.Builder().setAspectRatioStrategy(AspectRatioStrategy.RATIO_16_9_FALLBACK_AUTO_STRATEGY).setResolutionStrategy(new ResolutionStrategy(size,ResolutionStrategy.FALLBACK_RULE_CLOSEST_LOWER_THEN_HIGHER)).build();
 observedFocusDistance=Float.NaN;observedAfState=observedAfMode=-1;measuredIso=0;measuredExposure=0;remoteFocusMode=0;focusRevision++;afLock=false;
 CameraSelector selected=selectorForLens();
 captureRange=requestCadence?chooseCaptureRange(selected,size,fps):null;
 sensorCadence=captureRange==null?"Capteur auto → NDI "+fps+" FPS":("Capteur demandé "+captureRange.getLower()+"–"+captureRange.getUpper()+" → NDI "+fps+" FPS");
 Preview.Builder previewBuilder=new Preview.Builder().setTargetRotation(rotation).setResolutionSelector(selector);
 if(captureRange!=null)previewBuilder.setTargetFrameRate(captureRange);
 androidx.camera.camera2.interop.Camera2Interop.Extender<Preview> extender=new androidx.camera.camera2.interop.Camera2Interop.Extender<>(previewBuilder);
 if(captureRange!=null)extender.setCaptureRequestOption(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE,captureRange);
 extender.setSessionCaptureCallback(new android.hardware.camera2.CameraCaptureSession.CaptureCallback(){
  @Override public void onCaptureCompleted(android.hardware.camera2.CameraCaptureSession session,android.hardware.camera2.CaptureRequest request,android.hardware.camera2.TotalCaptureResult result){
   if(live)sensorFrames.incrementAndGet();
   Range<Integer> actual=result.get(android.hardware.camera2.CaptureResult.CONTROL_AE_TARGET_FPS_RANGE);
   if(actual!=null&&!actual.equals(appliedCadence))appliedCadence=actual;

   Integer sensitivity=result.get(android.hardware.camera2.CaptureResult.SENSOR_SENSITIVITY);Long shutter=result.get(android.hardware.camera2.CaptureResult.SENSOR_EXPOSURE_TIME);if(sensitivity!=null)measuredIso=sensitivity;if(shutter!=null)measuredExposure=shutter;
   Float distance=result.get(android.hardware.camera2.CaptureResult.LENS_FOCUS_DISTANCE);observedFocusDistance=distance!=null&&Float.isFinite(distance)?distance:Float.NaN;
   Integer af=result.get(android.hardware.camera2.CaptureResult.CONTROL_AF_STATE),mode=result.get(android.hardware.camera2.CaptureResult.CONTROL_AF_MODE);observedAfState=af==null?-1:af;observedAfMode=mode==null?-1:mode;
  }
 });
 preview=previewBuilder.build();preview.setSurfaceProvider(view.getSurfaceProvider());
 analysis=new ImageAnalysis.Builder().setTargetRotation(rotation).setResolutionSelector(selector).setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST).setOutputImageFormat(fastYuv?ImageAnalysis.OUTPUT_IMAGE_FORMAT_YUV_420_888:ImageAnalysis.OUTPUT_IMAGE_FORMAT_RGBA_8888).build();
 analysis.setAnalyzer(frames,img->{try{
  if(live){
   capturedFrames.incrementAndGet();
   int outputFps=fps;
   if(cadence.accept(img.getImageInfo().getTimestamp(),outputFps)){
    ImageProxy.PlaneProxy[] planes=img.getPlanes();int w=img.getWidth(),h=img.getHeight(),rot=img.getImageInfo().getRotationDegrees();
    if(planes.length>=3){ImageProxy.PlaneProxy y=planes[0],u=planes[1],v=planes[2];videoYuv(y.getBuffer().slice(),u.getBuffer().slice(),v.getBuffer().slice(),w,h,y.getRowStride(),u.getRowStride(),v.getRowStride(),y.getPixelStride(),u.getPixelStride(),v.getPixelStride(),rot,outputFps);}
    else if(planes.length==1){ImageProxy.PlaneProxy p=planes[0];video(p.getBuffer().slice(),w,h,p.getRowStride(),p.getPixelStride(),rot,outputFps);}
   }else pacedFrames.incrementAndGet();
  }
  if(Scoreboard.enabled()){long started=System.nanoTime();Scoreboard.analyze(img);ocrMaxNs.accumulateAndGet(System.nanoTime()-started,Math::max);}
 }finally{img.close();}});
 camera=provider.bindToLifecycle(this,selected,preview,analysis);applyZoom(requestedZoom,false);applyPro();refreshVideoModes();grid.postInvalidate();
 }catch(Exception e){camera=null;if(requestCadence&&captureRange!=null){android.util.Log.w("SoundLiveCamera","Cadence demandée refusée, mode automatique",e);ui.post(()->bind(false));return;}status.setText("Mode caméra indisponible : "+e.getMessage());if(requestedMode.w!=1280||requestedMode.fps!=25||!lensId.isEmpty()){requestedMode=new VideoMode(1280,720,25);lensId="";ui.post(this::bind);}}
 }
 private void applyScreenOrientation(){
 int target=orientationMode==1?ActivityInfo.SCREEN_ORIENTATION_PORTRAIT:orientationMode==2?ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE:ActivityInfo.SCREEN_ORIENTATION_USER;
 if(getRequestedOrientation()!=target)setRequestedOrientation(target);
 if(view!=null)view.post(this::syncCameraRotation);
 }
 private void syncCameraRotation(){
 if(view==null||view.getDisplay()==null)return;
 int rotation=view.getDisplay().getRotation();
 if(preview!=null&&preview.getTargetRotation()!=rotation)preview.setTargetRotation(rotation);
 if(analysis!=null&&analysis.getTargetRotation()!=rotation)analysis.setTargetRotation(rotation);
 if(grid!=null)grid.postInvalidate();
 }
 @Override public void onConfigurationChanged(Configuration c){super.onConfigurationChanged(c);if(view!=null)view.post(this::syncCameraRotation);}
 private static final int[] OPTION_HEIGHTS={720,1080,1440,2160},OPTION_RATES={25,30,50,60};
 private static int optionIndex(int[] values,int value){for(int i=0;i<values.length;i++)if(values[i]==value)return i;return -1;}
 private <T> T cameraUi(java.util.concurrent.Callable<T> action,T fallback){
  if(Looper.myLooper()==Looper.getMainLooper()){try{return action.call();}catch(Exception e){return fallback;}}
  FutureTask<T> task=new FutureTask<>(()->visca==null||isFinishing()||isDestroyed()?fallback:action.call());
  if(!ui.post(task))return fallback;
  try{return task.get(5,TimeUnit.SECONDS);}catch(InterruptedException e){task.cancel(false);Thread.currentThread().interrupt();return fallback;}catch(Exception e){task.cancel(false);return fallback;}
 }
 private void setGridEnabled(boolean enabled){gridEnabled=enabled;if(grid!=null)grid.invalidate();if(gridButton!=null)styleButton(gridButton,enabled?0xff167d57:0xff344256);}
 private int[] readCameraOptions(){
  if(mic==null||front==null||quality==null)return null;
  int res=optionIndex(OPTION_HEIGHTS,requestedMode.h),rate=optionIndex(OPTION_RATES,requestedMode.fps),mask=0;
  if(res<0||rate<0)return null;
  for(VideoMode m:videoModes){int h=optionIndex(OPTION_HEIGHTS,m.h),f=optionIndex(OPTION_RATES,m.fps);if(h>=0&&f>=0)mask|=1<<(h*4+f);}
  return new int[]{mic.isChecked()?1:0,gridEnabled?1:0,res,rate,orientationMode,front.isChecked()?1:0,agentEnabled?1:0,(mask>>12)&15,(mask>>8)&15,(mask>>4)&15,mask&15};
 }
 private boolean applyCameraOption(int id,int value,int extra){
  if(mic==null||front==null||quality==null||visca==null)return false;
  if(id==1){if(value>1)return false;if(value==1&&checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED)return false;mic.setChecked(value==1);return mic.isChecked()==(value==1)&&(!live||micLive==(value==1));}
  if(id==2){if(value>1)return false;setGridEnabled(value==1);return true;}
  if(id==7){if(value>1)return false;histogramEnabled=value==1;getPreferences(MODE_PRIVATE).edit().putBoolean("imageHistogram",histogramEnabled).apply();applyImageControls();return true;}
  if(id==6){if(value>1)return false;if(value==1&&(!MobileAgent.validServer(agentServer)||!agentToken.matches("[0-9a-f]{64}")))return false;agentEnabled=value==1;getPreferences(MODE_PRIVATE).edit().putBoolean("agentEnabled",agentEnabled).apply();agentTick=0;if(!agentEnabled)agent.stop();updateAgentBadge();return true;}
  // Video reconfiguration can interrupt a program feed. Never change it while on air.
  if(live&&(tally()&2)!=0)return false;
  if(id==3){
   if(value<0||value>=4||extra<0||extra>=4||provider==null)return false;
   VideoMode next=null;for(VideoMode m:videoModes)if(m.h==OPTION_HEIGHTS[value]&&m.fps==OPTION_RATES[extra]){next=m;break;}
   if(next==null)return false;if(requestedMode.h==next.h&&requestedMode.fps==next.fps)return true;
   requestedMode=next;bind();return camera!=null&&requestedMode.h==OPTION_HEIGHTS[value]&&requestedMode.fps==OPTION_RATES[extra];
  }
  if(id==4){if(value>2)return false;orientationMode=value;getPreferences(MODE_PRIVATE).edit().putInt("orientationMode",value).apply();orientation.setSelection(value);applyScreenOrientation();return true;}
  if(id==5){if(value>1||provider==null)return false;front.setChecked(value==1);return camera!=null&&front.isChecked()==(value==1);}
  return false;
 }
 private boolean remoteStream(boolean enable){
   if(Looper.myLooper()==Looper.getMainLooper()){if(enable){if(!live)begin();return live;}if(live)stop();return !live;}
   CountDownLatch latch=new CountDownLatch(1);java.util.concurrent.atomic.AtomicBoolean result=new java.util.concurrent.atomic.AtomicBoolean(false);
   ui.post(()->{try{if(enable){if(!live)begin();result.set(live);}else{if(live)stop();result.set(!live);}}catch(Exception e){android.util.Log.e("SoundLiveCamera","Remote stream command",e);}finally{latch.countDown();}});
   try{return latch.await(6,TimeUnit.SECONDS)&&result.get();}catch(InterruptedException e){Thread.currentThread().interrupt();return false;}
  }
  private String remoteStreamName(){
    if(Looper.myLooper()==Looper.getMainLooper()){String actual=live?activeSource:(name==null?"":name.getText().toString().trim());return actual==null?"":actual.trim();}
    CountDownLatch latch=new CountDownLatch(1);java.util.concurrent.atomic.AtomicReference<String> result=new java.util.concurrent.atomic.AtomicReference<>("");
    ui.post(()->{try{String actual=live?activeSource:(name==null?"":name.getText().toString().trim());result.set(actual==null?"":actual.trim());}finally{latch.countDown();}});
    try{return latch.await(3,TimeUnit.SECONDS)?result.get():"";}catch(InterruptedException e){Thread.currentThread().interrupt();return "";}
   }
   private boolean remoteRename(String value){
   String clean=value==null?"":value.trim();if(clean.isEmpty()||clean.getBytes(java.nio.charset.StandardCharsets.UTF_8).length>64||live)return false;
   if(Looper.myLooper()==Looper.getMainLooper()){if(name==null)return false;name.setText(clean);return true;}
   CountDownLatch latch=new CountDownLatch(1);java.util.concurrent.atomic.AtomicBoolean result=new java.util.concurrent.atomic.AtomicBoolean(false);
   ui.post(()->{try{if(!live&&name!=null){name.setText(clean);result.set(true);}}finally{latch.countDown();}});
   try{return latch.await(3,TimeUnit.SECONDS)&&result.get();}catch(InterruptedException e){Thread.currentThread().interrupt();return false;}
  }
  private void begin(){
 if(camera==null){status.setText("Caméra indisponible");return;}
 if(name.getText().toString().trim().isEmpty()){name.setError("Nom requis");return;}
 String configDir;try{configDir=writeNdiConfig();}catch(Exception e){status.setText("Configuration NDI : "+e.getMessage());return;}
 if(multicast!=null)multicast.acquire();
 if(!open(name.getText().toString().trim(),configDir)){if(multicast!=null&&multicast.isHeld())multicast.release();status.setText("Erreur initialisation NDI");return;}
 resetPerformance();sentWidth=0;sentHeight=0;measuredFps=0;statsTime=SystemClock.elapsedRealtime();cadence.reset();
 activeSource=sourceName();if(activeSource==null)activeSource="";agent.event("Démarrage NDI · nom configuré="+machineName+" · source réelle="+activeSource);agentTick=0;debugTick=0;liveStarted=SystemClock.elapsedRealtime();live=true;applyImageControls();updateTally(1);start.setText("■  Arrêter NDI");styleButton(start,0xffc53942);name.setEnabled(false);machineButton.setEnabled(false);
 if(mic.isChecked()){if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)==PackageManager.PERMISSION_GRANTED)startMic();else requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO},2);}
 }
 private void startMic(){
 if(micLive||!live)return;
 try{
 int bytes=AudioRecord.getMinBufferSize(48000,AudioFormat.CHANNEL_IN_MONO,AudioFormat.ENCODING_PCM_FLOAT);
 if(bytes<=0)throw new IllegalStateException("PCM indisponible");
 recorder=new AudioRecord(MediaRecorder.AudioSource.CAMCORDER,48000,AudioFormat.CHANNEL_IN_MONO,AudioFormat.ENCODING_PCM_FLOAT,Math.max(bytes,7680));
 if(recorder.getState()!=AudioRecord.STATE_INITIALIZED)throw new IllegalStateException("Micro indisponible");
 recorder.startRecording();mute(false);micLive=true;
 final AudioRecord r=recorder;
 micThread=new Thread(()->{float[] a=new float[960];while(micLive){int n=r.read(a,0,a.length,AudioRecord.READ_BLOCKING);if(n>0&&micLive){float peak=0;for(int i=0;i<n;i++)if(Float.isFinite(a[i]))peak=Math.max(peak,Math.abs(a[i]));micPeak.accumulateAndGet(Math.min(1000,Math.round(peak*1000)),Math::max);audio(a,n);}else if(n<0)break;}},"soundlive-mic");micThread.start();
 }catch(Exception e){stopMic();mic.setChecked(false);status.setText("Micro : "+e.getMessage());}
 }
 private void stopMic(){micLive=false;micPeak.set(0);mute(true);if(recorder!=null){try{recorder.stop();}catch(Exception ignored){}}
 if(micThread!=null){try{micThread.join();}catch(InterruptedException e){Thread.currentThread().interrupt();}micThread=null;}
 if(recorder!=null){recorder.release();recorder=null;}}
 private void stop(){if(live)agent.event("Arrêt diffusion NDI");live=false;liveStarted=0;histBins=null;applyImageControls();agent.stop();activeSource="";updateTally(0);stopMic();close();if(multicast!=null&&multicast.isHeld())multicast.release();start.setText("▶  Démarrer NDI");styleButton(start,0xff167d57);name.setEnabled(true);machineButton.setEnabled(true);status.setText("Hors diffusion");}
 @Override protected void onNewIntent(android.content.Intent intent){super.onNewIntent(intent);setIntent(intent);if(android.hardware.usb.UsbManager.ACTION_USB_DEVICE_ATTACHED.equals(intent.getAction())&&dockForeground&&autoDock){ui.removeCallbacks(dockPoll);ui.post(dockPoll);}}
 @Override protected void onStart(){super.onStart();dockForeground=true;ui.removeCallbacks(dockPoll);ui.post(dockPoll);android.content.SharedPreferences prefs=getPreferences(MODE_PRIVATE);String r=prefs.getString("viscaRemote","");if(visca==null&&!r.isEmpty()&&prefs.getBoolean("viscaAutoStart",true))startVisca(r);}
 @Override protected void onStop(){setScreenBlanked(false);Scoreboard.clear();dockForeground=false;ui.removeCallbacks(dockPoll);stopVisca();dockIo.execute(()->ptzDock.close());stop();super.onStop();}
 @Override protected void onDestroy(){setScreenBlanked(false);dockForeground=false;ui.removeCallbacks(dockPoll);stopVisca();dockIo.execute(()->ptzDock.close());dockIo.shutdown();agent.destroy();if(displayManager!=null)displayManager.unregisterDisplayListener(rotationListener);ui.removeCallbacks(monitor);ui.removeCallbacks(hideZoom);if(provider!=null)provider.unbindAll();frames.shutdown();super.onDestroy();}
}
