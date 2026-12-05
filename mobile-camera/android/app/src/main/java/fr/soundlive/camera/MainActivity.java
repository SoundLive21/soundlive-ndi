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

public class MainActivity extends ComponentActivity {
 static {System.loadLibrary("soundlive_jni");}
 static native boolean open(String n);
 static native void close();
 static native void mute(boolean m);
 static native int connections();
 static native int tally();
 static native void video(ByteBuffer b,int w,int h,int row,int pixel,int rotation,int fps);
 static native void audio(float[] a,int n);
 private final ExecutorService frames=Executors.newSingleThreadExecutor();
 private final Handler ui=new Handler(Looper.getMainLooper());
 private volatile boolean live=false,micLive=false;
 private Thread micThread;
 private AudioRecord recorder;
 private ProcessCameraProvider provider;
 private ImageAnalysis analysis;
 private Preview preview;
 private Camera camera;
 private PreviewView view;
 private LinearLayout controls;
 private Button full;
 private boolean immersive=false;
 private TextView zoomBadge;
 private View grid;
 private View tallyBorder;
 private TextView tallyBadge;
 private boolean tallyEnabled=true, tallyVibrate=false;
 private int tallyWidth=4, tallyState=0;
 private boolean tallyText=true;
 private boolean gridEnabled=false;
 private float requestedZoom=1f;
 private final Runnable hideZoom=()->{if(zoomBadge!=null)zoomBadge.setVisibility(View.GONE);};
 private EditText name;
 private Switch mic,front,portrait;
 private Spinner quality;
 private Button start;
 private TextView status;
 private NsdManager nsd;
 private WifiManager.MulticastLock multicast;
 private volatile int fps=25;
 private long lastFrame=0;
 private final Runnable monitor=new Runnable(){public void run(){
 if(live){int count=connections(), bits=tally();status.setText("EN DIRECT • "+count+" récepteur(s)");updateTally((bits&2)!=0?4:(bits&1)!=0?3:count>0?2:1);}else updateTally(0);
 ui.postDelayed(this,250);
 }};
 @Override public void onCreate(Bundle savedInstanceState){
 super.onCreate(savedInstanceState);
 getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
 nsd=(NsdManager)getSystemService(NSD_SERVICE);
 WifiManager wifi=(WifiManager)getApplicationContext().getSystemService(WIFI_SERVICE);
 if(wifi!=null){multicast=wifi.createMulticastLock("soundlive-ndi");multicast.setReferenceCounted(false);}
 FrameLayout root=new FrameLayout(this);root.setBackgroundColor(Color.BLACK);
 view=new PreviewView(this);view.setScaleType(PreviewView.ScaleType.FIT_CENTER);view.setImplementationMode(PreviewView.ImplementationMode.COMPATIBLE);root.addView(view,new FrameLayout.LayoutParams(-1,-1));
 grid=new View(this){
 private final android.graphics.Paint paint=new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG);
 @Override protected void onDraw(android.graphics.Canvas c){super.onDraw(c);if(!gridEnabled)return;
 android.graphics.RectF bounds=new android.graphics.RectF(0,0,getWidth(),getHeight());
 float aspect=portrait!=null&&portrait.isChecked()?9f/16f:16f/9f;
 if(analysis!=null&&analysis.getResolutionInfo()!=null){androidx.camera.core.ResolutionInfo info=analysis.getResolutionInfo();android.util.Size size=info.getResolution();aspect=info.getRotationDegrees()%180==0?(float)size.getWidth()/size.getHeight():(float)size.getHeight()/size.getWidth();}
 float w=getWidth(),h=getHeight();if(w<=0||h<=0)return;
 if(w/h>aspect){float fitted=h*aspect;bounds.left=(w-fitted)/2;bounds.right=bounds.left+fitted;}else{float fitted=w/aspect;bounds.top=(h-fitted)/2;bounds.bottom=bounds.top+fitted;}
 paint.setColor(0xaaffffff);paint.setStrokeWidth(dp(1));for(int i=1;i<3;i++){float x=bounds.left+bounds.width()*i/3f,y=bounds.top+bounds.height()*i/3f;c.drawLine(x,bounds.top,x,bounds.bottom,paint);c.drawLine(bounds.left,y,bounds.right,y,paint);}
 }};grid.setClickable(false);grid.setFocusable(false);root.addView(grid,new FrameLayout.LayoutParams(-1,-1));
 controls=new LinearLayout(this);controls.setOrientation(LinearLayout.VERTICAL);controls.setPadding(dp(12),dp(6),dp(12),dp(6));controls.setBackground(round(0xe619202c,16));
 FrameLayout.LayoutParams panel=new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM);root.addView(controls,panel);
 TextView title=new TextView(this);title.setText("SOUNDLIVE  /  CAMERA");title.setTextSize(16);title.setTypeface(null,android.graphics.Typeface.BOLD);title.setTextColor(Color.WHITE);controls.addView(title);
 name=new EditText(this);name.setSingleLine(true);name.setText("SoundLive "+Build.MODEL);controls.addView(name);
 LinearLayout switches=new LinearLayout(this);switches.setOrientation(LinearLayout.HORIZONTAL);
 mic=new Switch(this);mic.setText("Micro");front=new Switch(this);front.setText("Avant");portrait=new Switch(this);portrait.setText("Portrait");portrait.setChecked(true);
 for(Switch s:new Switch[]{mic,front,portrait}){switches.addView(s,new LinearLayout.LayoutParams(0,-2,1));}controls.addView(switches);
 quality=new Spinner(this);quality.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,new String[]{"720p / 25 FPS","1080p / 25 FPS","720p / 30 FPS","1080p / 30 FPS"}));controls.addView(quality);
 status=new TextView(this);status.setText("Hors diffusion");controls.addView(status);
 start=new Button(this);start.setText("▶  Démarrer la diffusion");styleButton(start,0xff167d57);controls.addView(start);
 TextView legal=new TextView(this);legal.setText("NDI® is a registered trademark of Vizrt NDI AB. https://ndi.video/");Linkify.addLinks(legal,Linkify.WEB_URLS);legal.setMovementMethod(LinkMovementMethod.getInstance());controls.addView(legal);
 full=new Button(this);full.setText("⛶  Plein écran");styleButton(full,0xdd263345);full.setTextSize(12);FrameLayout.LayoutParams fp=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.RIGHT);fp.setMargins(dp(8),dp(8),dp(8),dp(8));root.addView(full,fp);
 zoomBadge=new TextView(this);zoomBadge.setTextColor(Color.WHITE);zoomBadge.setTextSize(18);zoomBadge.setPadding(dp(16),dp(8),dp(16),dp(8));zoomBadge.setBackground(round(0xcc101820,24));FrameLayout.LayoutParams zp=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.CENTER_HORIZONTAL);zp.topMargin=dp(55);root.addView(zoomBadge,zp);zoomBadge.setVisibility(View.GONE);
 LinearLayout zoomRow=new LinearLayout(this);Button minus=new Button(this),plus=new Button(this),reset=new Button(this);minus.setText("−");plus.setText("+");reset.setText("1×");for(Button b:new Button[]{minus,reset,plus}){styleButton(b,0xff344256);LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,dp(42),1);lp.setMargins(dp(3),dp(2),dp(3),dp(2));zoomRow.addView(b,lp);}Button gridButton=new Button(this);gridButton.setText("Grille");styleButton(gridButton,0xff344256);LinearLayout.LayoutParams gp=new LinearLayout.LayoutParams(0,dp(42),1);gp.setMargins(dp(3),dp(2),dp(3),dp(2));zoomRow.addView(gridButton,gp);gridButton.setOnClickListener(v->{gridEnabled=!gridEnabled;grid.invalidate();styleButton(gridButton,gridEnabled?0xff167d57:0xff344256);});controls.addView(zoomRow,Math.max(0,controls.getChildCount()-2));minus.setOnClickListener(v->changeZoom(-1));plus.setOnClickListener(v->changeZoom(1));reset.setOnClickListener(v->applyZoom(1f,true));
 full.setOnClickListener(v->setCameraFullscreen(!immersive));view.setOnClickListener(v->setCameraFullscreen(!immersive));
 tallyBorder=new View(this);tallyBorder.setClickable(false);tallyBorder.setFocusable(false);root.addView(tallyBorder,new FrameLayout.LayoutParams(-1,-1));
 tallyBadge=new TextView(this);tallyBadge.setTextColor(Color.WHITE);tallyBadge.setTextSize(13);tallyBadge.setTypeface(null,android.graphics.Typeface.BOLD);tallyBadge.setPadding(dp(10),dp(5),dp(10),dp(5));FrameLayout.LayoutParams tp=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.LEFT);tp.setMargins(dp(10),dp(10),dp(10),dp(10));root.addView(tallyBadge,tp);
 Button tallyButton=new Button(this);tallyButton.setText("Tally");styleButton(tallyButton,0xff344256);controls.addView(tallyButton,Math.max(0,controls.getChildCount()-2));tallyButton.setOnClickListener(v->showTallySettings());
 android.content.SharedPreferences prefs=getPreferences(MODE_PRIVATE);tallyEnabled=prefs.getBoolean("tallyEnabled",true);tallyText=prefs.getBoolean("tallyText",true);tallyVibrate=prefs.getBoolean("tallyVibrate",false);tallyWidth=prefs.getInt("tallyWidth",4);
 renderTally();
 setContentView(root);
 start.setOnClickListener(v->{if(live)stop();else begin();});
 front.setOnCheckedChangeListener((v,c)->{requestedZoom=1f;bind();});
 portrait.setOnCheckedChangeListener((v,c)->{setRequestedOrientation(c?ActivityInfo.SCREEN_ORIENTATION_PORTRAIT:ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE);view.postDelayed(this::bind,300);});
 mic.setOnCheckedChangeListener((v,c)->{if(!live)return;if(c){if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED){requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO},2);}else startMic();}else stopMic();});
 quality.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener(){public void onItemSelected(AdapterView<?> p,View v,int i,long id){fps=i>=2?30:25;bind();}public void onNothingSelected(AdapterView<?> p){}});
 setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT);
 if(checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED)requestPermissions(new String[]{Manifest.permission.CAMERA},1);else initCamera();
 ui.post(monitor);
 }
 private void updateTally(int state){
 if(state==tallyState)return;
 if(state==4&&tallyEnabled&&tallyVibrate&&tallyState!=4)tallyBadge.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS);
 tallyState=state;renderTally();
 }
 private void renderTally(){
 if(tallyBorder==null)return;
 int[] colors={0xff606873,0xffeeeeee,0xff2889ef,0xff19bd68,0xffec303d};
 String[] labels={"ARRÊT","DISPONIBLE","CONNECTÉ","PREVIEW","À L’ANTENNE"};
 int color=colors[tallyState];
 android.graphics.drawable.GradientDrawable border=new android.graphics.drawable.GradientDrawable();border.setColor(Color.TRANSPARENT);border.setStroke(dp(tallyWidth),color);tallyBorder.setBackground(border);
 tallyBorder.setVisibility(tallyEnabled?View.VISIBLE:View.GONE);
 tallyBadge.setText(labels[tallyState]);tallyBadge.setBackground(round(tallyState==1?0xff454b55:color,8));tallyBadge.setVisibility(tallyEnabled&&tallyText?View.VISIBLE:View.GONE);
 }
 private void saveTally(){getPreferences(MODE_PRIVATE).edit().putBoolean("tallyEnabled",tallyEnabled).putBoolean("tallyText",tallyText).putBoolean("tallyVibrate",tallyVibrate).putInt("tallyWidth",tallyWidth).apply();renderTally();}
 private void showTallySettings(){
 LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(20),dp(8),dp(20),dp(8));
 Switch enabled=new Switch(this),label=new Switch(this),vibrate=new Switch(this);enabled.setText("Afficher le Tally");label.setText("Afficher le statut");vibrate.setText("Vibration à l’antenne");enabled.setChecked(tallyEnabled);label.setChecked(tallyText);vibrate.setChecked(tallyVibrate);
 for(Switch item:new Switch[]{enabled,label,vibrate})box.addView(item);
 TextView caption=new TextView(this);caption.setText("Épaisseur de la bordure");box.addView(caption);
 Spinner widths=new Spinner(this);widths.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,new String[]{"2 dp","4 dp","6 dp","10 dp"}));int[] values={2,4,6,10};for(int i=0;i<values.length;i++)if(values[i]==tallyWidth)widths.setSelection(i);box.addView(widths);
 new android.app.AlertDialog.Builder(this).setTitle("Tally NDI").setView(box).setNegativeButton("Annuler",null).setPositiveButton("Appliquer",(d,w)->{tallyEnabled=enabled.isChecked();tallyText=label.isChecked();tallyVibrate=vibrate.isChecked();tallyWidth=values[widths.getSelectedItemPosition()];saveTally();}).show();
 }
 private int dp(float v){return Math.round(v*getResources().getDisplayMetrics().density);}
 private android.graphics.drawable.GradientDrawable round(int color,int radius){android.graphics.drawable.GradientDrawable d=new android.graphics.drawable.GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));return d;}
 private void styleButton(Button b,int color){b.setAllCaps(false);b.setTextColor(Color.WHITE);b.setTextSize(14);b.setTypeface(null,android.graphics.Typeface.BOLD);b.setMinHeight(dp(40));b.setMinimumHeight(dp(40));b.setPadding(dp(10),dp(4),dp(10),dp(4));b.setBackground(new android.graphics.drawable.RippleDrawable(android.content.res.ColorStateList.valueOf(0x33ffffff),round(color,12),null));}
 private void changeZoom(int direction){applyZoom(requestedZoom*(direction>0?1.12f:1f/1.12f),true);}
 private void applyZoom(float ratio,boolean show){
 if(camera==null)return;
 ZoomState z=camera.getCameraInfo().getZoomState().getValue();if(z==null)return;
 requestedZoom=Math.max(z.getMinZoomRatio(),Math.min(z.getMaxZoomRatio(),ratio));
 camera.getCameraControl().setZoomRatio(requestedZoom);
 if(show){zoomBadge.setText(String.format(java.util.Locale.FRANCE,"%.1f×",requestedZoom));zoomBadge.setVisibility(View.VISIBLE);ui.removeCallbacks(hideZoom);ui.postDelayed(hideZoom,1500);}
 }
 @Override public boolean onKeyDown(int key,KeyEvent event){if(key==KeyEvent.KEYCODE_VOLUME_UP||key==KeyEvent.KEYCODE_VOLUME_DOWN){changeZoom(key==KeyEvent.KEYCODE_VOLUME_UP?1:-1);return true;}return super.onKeyDown(key,event);}
 @Override public boolean onKeyUp(int key,KeyEvent event){if(key==KeyEvent.KEYCODE_VOLUME_UP||key==KeyEvent.KEYCODE_VOLUME_DOWN)return true;return super.onKeyUp(key,event);}
 private void setCameraFullscreen(boolean enabled){
 immersive=enabled;controls.setVisibility(enabled?View.GONE:View.VISIBLE);full.setVisibility(enabled?View.GONE:View.VISIBLE);
 getWindow().getDecorView().setSystemUiVisibility(enabled?(View.SYSTEM_UI_FLAG_FULLSCREEN|View.SYSTEM_UI_FLAG_HIDE_NAVIGATION|View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY|View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN|View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION|View.SYSTEM_UI_FLAG_LAYOUT_STABLE):0);
 }
 @Override public void onBackPressed(){if(immersive)setCameraFullscreen(false);else super.onBackPressed();}
 @Override public void onRequestPermissionsResult(int r,String[] p,int[] g){super.onRequestPermissionsResult(r,p,g);if(r==1&&g.length>0&&g[0]==PackageManager.PERMISSION_GRANTED)initCamera();if(r==2){if(g.length>0&&g[0]==PackageManager.PERMISSION_GRANTED&&live&&mic.isChecked())startMic();else mic.setChecked(false);}}
 private void initCamera(){ListenableFuture<ProcessCameraProvider> f=ProcessCameraProvider.getInstance(this);f.addListener(()->{try{provider=f.get();bind();}catch(Exception e){status.setText(e.toString());}},ContextCompat.getMainExecutor(this));}
 private void bind(){
 if(provider==null||view.getDisplay()==null)return;
 try{
 provider.unbindAll();
 int rotation=view.getDisplay().getRotation();
 int q=quality.getSelectedItemPosition();
 Size size=q%2==1?new Size(1920,1080):new Size(1280,720);
 ResolutionSelector selector=new ResolutionSelector.Builder().setAspectRatioStrategy(AspectRatioStrategy.RATIO_16_9_FALLBACK_AUTO_STRATEGY).setResolutionStrategy(new ResolutionStrategy(size,ResolutionStrategy.FALLBACK_RULE_CLOSEST_LOWER_THEN_HIGHER)).build();
 preview=new Preview.Builder().setTargetRotation(rotation).setResolutionSelector(selector).build();preview.setSurfaceProvider(view.getSurfaceProvider());
 analysis=new ImageAnalysis.Builder().setTargetRotation(rotation).setResolutionSelector(selector).setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST).setOutputImageFormat(ImageAnalysis.OUTPUT_IMAGE_FORMAT_RGBA_8888).build();
 analysis.setAnalyzer(frames,img->{try{long now=System.nanoTime();if(live&&(lastFrame==0||now>=lastFrame)){long period=1000000000L/fps;lastFrame=lastFrame==0||now-lastFrame>period?now+period:lastFrame+period;ImageProxy.PlaneProxy p=img.getPlanes()[0];video(p.getBuffer().slice(),img.getWidth(),img.getHeight(),p.getRowStride(),p.getPixelStride(),img.getImageInfo().getRotationDegrees(),fps);}}finally{img.close();}});
 camera=provider.bindToLifecycle(this,front.isChecked()?CameraSelector.DEFAULT_FRONT_CAMERA:CameraSelector.DEFAULT_BACK_CAMERA,preview,analysis);applyZoom(requestedZoom,false);grid.postInvalidate();
 }catch(Exception e){status.setText("Caméra : "+e.getMessage());}
 }
 @Override public void onConfigurationChanged(Configuration c){super.onConfigurationChanged(c);view.post(this::bind);grid.postInvalidate();}
 private void begin(){
 if(camera==null){status.setText("Caméra indisponible");return;}
 if(name.getText().toString().trim().isEmpty()){name.setError("Nom requis");return;}
 if(multicast!=null)multicast.acquire();
 if(!open(name.getText().toString().trim())){if(multicast!=null&&multicast.isHeld())multicast.release();status.setText("Erreur initialisation NDI");return;}
 live=true;updateTally(1);start.setText("■  Arrêter la diffusion");styleButton(start,0xffc53942);name.setEnabled(false);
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
 micThread=new Thread(()->{float[] a=new float[960];while(micLive){int n=r.read(a,0,a.length,AudioRecord.READ_BLOCKING);if(n>0&&micLive)audio(a,n);else if(n<0)break;}},"soundlive-mic");micThread.start();
 }catch(Exception e){stopMic();mic.setChecked(false);status.setText("Micro : "+e.getMessage());}
 }
 private void stopMic(){micLive=false;mute(true);if(recorder!=null){try{recorder.stop();}catch(Exception ignored){}}
 if(micThread!=null){try{micThread.join();}catch(InterruptedException e){Thread.currentThread().interrupt();}micThread=null;}
 if(recorder!=null){recorder.release();recorder=null;}}
 private void stop(){live=false;updateTally(0);stopMic();close();if(multicast!=null&&multicast.isHeld())multicast.release();start.setText("▶  Démarrer la diffusion");styleButton(start,0xff167d57);name.setEnabled(true);status.setText("Hors diffusion");}
 @Override protected void onStop(){stop();super.onStop();}
 @Override protected void onDestroy(){ui.removeCallbacks(monitor);ui.removeCallbacks(hideZoom);if(provider!=null)provider.unbindAll();frames.shutdown();super.onDestroy();}
}
