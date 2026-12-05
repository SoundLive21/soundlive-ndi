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
 if(live)status.setText("EN DIRECT • "+connections()+" récepteur(s)");
 ui.postDelayed(this,1000);
 }};
 @Override public void onCreate(Bundle b){
 super.onCreate(b);
 getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
 nsd=(NsdManager)getSystemService(NSD_SERVICE);
 WifiManager wifi=(WifiManager)getApplicationContext().getSystemService(WIFI_SERVICE);
 if(wifi!=null){multicast=wifi.createMulticastLock("soundlive-ndi");multicast.setReferenceCounted(false);}
 FrameLayout root=new FrameLayout(this);root.setBackgroundColor(Color.BLACK);
 view=new PreviewView(this);view.setScaleType(PreviewView.ScaleType.FIT_CENTER);view.setImplementationMode(PreviewView.ImplementationMode.COMPATIBLE);root.addView(view,new FrameLayout.LayoutParams(-1,-1));
 controls=new LinearLayout(this);controls.setOrientation(LinearLayout.VERTICAL);controls.setPadding(8,4,8,4);controls.setBackgroundColor(0xdd17191f);
 FrameLayout.LayoutParams panel=new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM);root.addView(controls,panel);
 TextView title=new TextView(this);title.setText("SOUNDLIVE  /  CAMERA");title.setTextSize(22);title.setTextColor(Color.WHITE);controls.addView(title);
 name=new EditText(this);name.setSingleLine(true);name.setText("SoundLive "+Build.MODEL);controls.addView(name);
 LinearLayout switches=new LinearLayout(this);switches.setOrientation(LinearLayout.HORIZONTAL);
 mic=new Switch(this);mic.setText("Micro");front=new Switch(this);front.setText("Avant");portrait=new Switch(this);portrait.setText("Portrait");portrait.setChecked(true);
 for(Switch s:new Switch[]{mic,front,portrait}){switches.addView(s,new LinearLayout.LayoutParams(0,-2,1));}controls.addView(switches);
 quality=new Spinner(this);quality.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,new String[]{"720p / 25 FPS","1080p / 25 FPS","720p / 30 FPS","1080p / 30 FPS"}));controls.addView(quality);
 status=new TextView(this);status.setText("Hors diffusion");controls.addView(status);
 start=new Button(this);start.setText("Démarrer la diffusion");controls.addView(start);
 TextView legal=new TextView(this);legal.setText("NDI® is a registered trademark of Vizrt NDI AB. https://ndi.video/");Linkify.addLinks(legal,Linkify.WEB_URLS);legal.setMovementMethod(LinkMovementMethod.getInstance());controls.addView(legal);
 full=new Button(this);full.setText("Plein écran");full.setTextSize(12);FrameLayout.LayoutParams fp=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.RIGHT);root.addView(full,fp);
 full.setOnClickListener(v->setCameraFullscreen(!immersive));view.setOnClickListener(v->setCameraFullscreen(!immersive));
 setContentView(root);
 start.setOnClickListener(v->{if(live)stop();else begin();});
 front.setOnCheckedChangeListener((v,c)->bind());
 portrait.setOnCheckedChangeListener((v,c)->{setRequestedOrientation(c?ActivityInfo.SCREEN_ORIENTATION_PORTRAIT:ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE);view.postDelayed(this::bind,300);});
 mic.setOnCheckedChangeListener((v,c)->{if(!live)return;if(c){if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED){requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO},2);}else startMic();}else stopMic();});
 quality.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener(){public void onItemSelected(AdapterView<?> p,View v,int i,long id){fps=i>=2?30:25;bind();}public void onNothingSelected(AdapterView<?> p){}});
 setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT);
 if(checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED)requestPermissions(new String[]{Manifest.permission.CAMERA},1);else initCamera();
 ui.post(monitor);
 }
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
 camera=provider.bindToLifecycle(this,front.isChecked()?CameraSelector.DEFAULT_FRONT_CAMERA:CameraSelector.DEFAULT_BACK_CAMERA,preview,analysis);
 }catch(Exception e){status.setText("Caméra : "+e.getMessage());}
 }
 @Override public void onConfigurationChanged(Configuration c){super.onConfigurationChanged(c);view.post(this::bind);}
 private void begin(){
 if(camera==null){status.setText("Caméra indisponible");return;}
 if(name.getText().toString().trim().isEmpty()){name.setError("Nom requis");return;}
 if(multicast!=null)multicast.acquire();
 if(!open(name.getText().toString().trim())){if(multicast!=null&&multicast.isHeld())multicast.release();status.setText("Erreur initialisation NDI");return;}
 live=true;start.setText("Arrêter la diffusion");name.setEnabled(false);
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
 private void stop(){live=false;stopMic();close();if(multicast!=null&&multicast.isHeld())multicast.release();start.setText("Démarrer la diffusion");name.setEnabled(true);status.setText("Hors diffusion");}
 @Override protected void onStop(){stop();super.onStop();}
 @Override protected void onDestroy(){ui.removeCallbacks(monitor);if(provider!=null)provider.unbindAll();frames.shutdown();super.onDestroy();}
}
