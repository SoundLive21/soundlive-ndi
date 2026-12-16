package fr.soundlive.ptz;

import android.app.*;
import android.os.*;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.view.*;
import android.widget.*;
import java.util.concurrent.*;
import java.util.Locale;

public final class MainActivity extends Activity {
 private final ExecutorService network=Executors.newSingleThreadExecutor();
 private final Handler ui=new Handler(Looper.getMainLooper());
 private final int BG=0xff151b25,PANEL=0xff232d3b,RED=0xffb72834,BLUE=0xff394b61,WHITE=0xfff0f3f8;
 private volatile ViscaClient client;
 private volatile long generation;
 private TextView status,speedLabel,positionLabel;
 private FrameLayout toastHost;
 private TextView toastView;
 private String lastToast="";
 private long lastToastAt;
 private final Runnable hideToast=()->{if(toastView!=null)toastView.setVisibility(View.GONE);};
 private void notifyMessage(String message,int color){
  if(!foreground||isDestroyed()||toastView==null)return;
  long now=SystemClock.elapsedRealtime();
  if(message.equals(lastToast)&&now-lastToastAt<2500)return;
  lastToast=message;lastToastAt=now;
  toastView.setText(message);toastView.setBackground(shape(color,12));toastView.setVisibility(View.VISIBLE);
  toastView.announceForAccessibility(message);ui.removeCallbacks(hideToast);ui.postDelayed(hideToast,color==RED?4200:2600);
 }
 private void refreshConnectionStatus(){
  if(status==null)return;
  status.setText(connecting?"Connexion…":connectedCamera>=0&&cameraOnline[connectedCamera]?"Connecté • "+cameraName(connectedCamera):"Hors connexion");
 }
 private EditText pan,tilt;
 private SeekBar speed;
 private final Button[] presetButtons=new Button[8];
 private int lastPreset=-1;
 private int savedPresetMask=0,knownPresetMask=0,presetErrorMask=0;
 private TextView presetLegend;
 private int pendingPreset=-1;
 private final Button[] cameraButtons=new Button[8];
 private final ExecutorService cameraProbes=Executors.newFixedThreadPool(8);
 private final boolean[] cameraOnline=new boolean[8],cameraProbeBusy=new boolean[8];
 private final int[] cameraMisses=new int[8];
 private final long[] cameraProbeRevision=new long[8];
 private final Runnable cameraPoll=new Runnable(){public void run(){if(!foreground)return;probeCameras();ui.postDelayed(this,3000);}};
 private void probeCameras(){
  for(int i=0;i<8;i++){
   final int slot=i;final String address=cameraAddress(i);
   if(address.isEmpty()||cameraProbeBusy[i])continue;
   cameraProbeBusy[i]=true;final long rev=cameraProbeRevision[i];
   cameraProbes.execute(()->{
    boolean online=ViscaClient.available(address);
    ui.post(()->{if(isDestroyed()||rev!=cameraProbeRevision[slot])return;
     cameraProbeBusy[slot]=false;if(!foreground||!address.equals(cameraAddress(slot)))return;
     boolean wasOnline=cameraOnline[slot];
     if(online){cameraMisses[slot]=0;cameraOnline[slot]=true;}
     else if(++cameraMisses[slot]>=2)cameraOnline[slot]=false;
     refreshCameraButtons();refreshConnectionStatus();if(slot==connectedCamera&&wasOnline!=cameraOnline[slot])notifyMessage(cameraName(slot)+(cameraOnline[slot]?" • de nouveau disponible":" • connexion perdue"),cameraOnline[slot]?0xff23794b:RED);
    });
   });
  }
 }
 private void resetCameraProbe(int slot){cameraProbeRevision[slot]++;cameraProbeBusy[slot]=false;cameraOnline[slot]=false;cameraMisses[slot]=0;}
 private void stopCameraPoll(){ui.removeCallbacks(cameraPoll);for(int i=0;i<8;i++)resetCameraProbe(i);refreshCameraButtons();}
 private int selectedCamera=-1;
 private volatile int connectedCamera=-1;
 private boolean connecting=false;
 private android.hardware.display.DisplayManager displays;
 private Multiview multiview;
 private android.net.wifi.WifiManager.MulticastLock ndiMulticast;
 private boolean foreground=false;
 private TextView hdmiStatus,focusStatus;
 private Button focusOnce,focusAuto,focusManual,focusNear,focusFar;
 private int focusMode=0;
 private boolean focusBusy=false;
 private int focusHeld=0;
 private final Runnable focusRepeat=new Runnable(){public void run(){if(focusHeld==0||!foreground||connecting||connectedCamera<0)return;if(!focusBusy)focusCommand(0x81,1,4,8,focusHeld,255);if(focusHeld!=0)ui.postDelayed(this,180);}};
 private final Runnable focusPoll=new Runnable(){public void run(){if(foreground&&!connecting&&connectedCamera>=0&&!focusBusy&&focusHeld==0)queryFocus();if(foreground)ui.postDelayed(this,1500);}};
 private final android.hardware.display.DisplayManager.DisplayListener displayListener=new android.hardware.display.DisplayManager.DisplayListener(){public void onDisplayAdded(int id){refreshHdmi();}public void onDisplayRemoved(int id){refreshHdmi();}public void onDisplayChanged(int id){refreshHdmi();}};
 private int directionX,directionY;
 private boolean joystickBusy;
 private final Runnable repeat=new Runnable(){public void run(){if(directionX==0&&directionY==0)return;sendDrive(directionX,directionY);ui.postDelayed(this,350);}};
 interface Job {void run(ViscaClient c)throws Exception;}
 private int dp(float v){return Math.round(v*getResources().getDisplayMetrics().density);}
 private GradientDrawable shape(int color,int radius){GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));return d;}
 private TextView label(String t,int size){TextView v=new TextView(this);v.setText(t);v.setTextColor(WHITE);v.setTextSize(size);return v;}
 private Button button(String t,int color,Runnable click){Button b=new Button(this);b.setText(t);b.setAllCaps(false);b.setTextColor(WHITE);b.setTypeface(null,Typeface.BOLD);b.setBackground(shape(color,12));b.setOnClickListener(v->click.run());return b;}
 private LinearLayout row(){LinearLayout l=new LinearLayout(this);l.setGravity(Gravity.CENTER_VERTICAL);return l;}
 private LinearLayout column(){LinearLayout l=new LinearLayout(this);l.setOrientation(LinearLayout.VERTICAL);return l;}
 private void add(LinearLayout l,View v){LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.setMargins(0,dp(4),0,dp(4));l.addView(v,p);}
 private void cell(LinearLayout l,View v){LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(0,dp(48),1);p.setMargins(dp(4),dp(3),dp(4),dp(3));l.addView(v,p);}
 private EditText field(String hint){EditText e=new EditText(this);e.setSingleLine(true);e.setHint(hint);e.setTextColor(WHITE);e.setHintTextColor(0xff9aaabd);return e;}
 private void report(String text){ui.post(()->{if(!isDestroyed())notifyMessage(text,RED);});}
 private void run(Job job){run(job,null);}
 private void run(Job job,String success){if(connecting||connectedCamera<0)return;final long g=generation;network.execute(()->{ViscaClient c=client;if(g!=generation||c==null)return;try{job.run(c);if(success!=null)ui.post(()->{if(g==generation)notifyMessage(success,0xff23794b);});}catch(Exception e){if(g==generation)report("VISCA • "+e.getMessage());}});}
 private void command(int... p){if(p.length>=5&&((p[2]==4&&p[3]==7&&p[4]!=0)||(p[2]==6&&p[3]==4)))clearActivePreset();run(c->c.command(p),p.length>=5&&p[2]==6&&p[3]==4?"HOME • commande acceptée":null);}
 private String cameraSource(int slot){return getPreferences(MODE_PRIVATE).getString("ndi"+slot,"");}
 private void syncMultiview(){
  if(multiview==null)return;
  String[] addresses=new String[8],names=new String[8],ndi=new String[8];
  for(int i=0;i<8;i++){addresses[i]=cameraAddress(i);names[i]=cameraName(i);ndi[i]=cameraSource(i);}
  multiview.configure(addresses,names,ndi,selectedCamera);
 }
 private void closeHdmi(){
  if(multiview!=null){Multiview old=multiview;multiview=null;old.dismiss();}
  if(ndiMulticast!=null){if(ndiMulticast.isHeld())ndiMulticast.release();ndiMulticast=null;}
 }
 private void refreshHdmi(){
  if(!foreground||displays==null)return;
  Display[] candidates=displays.getDisplays(android.hardware.display.DisplayManager.DISPLAY_CATEGORY_PRESENTATION);
  Display target=null;int local=getWindowManager().getDefaultDisplay().getDisplayId();
  for(Display d:candidates)if(d.getDisplayId()!=local&&d.isValid()){target=d;break;}
  if(target==null){boolean wasActive=multiview!=null;closeHdmi();if(wasActive)notifyMessage("HDMI • écran déconnecté",0xffb66a16);if(hdmiStatus!=null)hdmiStatus.setText("HDMI : aucun écran secondaire");return;}
  if(multiview!=null&&multiview.isShowing()&&multiview.getDisplay().getDisplayId()==target.getDisplayId()){syncMultiview();return;}
  closeHdmi();
  try{
   android.net.wifi.WifiManager wifi=(android.net.wifi.WifiManager)getApplicationContext().getSystemService(WIFI_SERVICE);
   if(wifi!=null){ndiMulticast=wifi.createMulticastLock("SoundLivePTZ-NDI");ndiMulticast.setReferenceCounted(false);ndiMulticast.acquire();}
   multiview=new Multiview(this,target);syncMultiview();multiview.show();
   if(hdmiStatus!=null)hdmiStatus.setText("HDMI : multiview actif");notifyMessage("HDMI • multiview actif",0xff23794b);
  }catch(RuntimeException e){closeHdmi();if(hdmiStatus!=null)hdmiStatus.setText("HDMI : erreur");notifyMessage("HDMI • "+e.getMessage(),RED);}
 }
 private String cameraAddress(int slot){return getPreferences(MODE_PRIVATE).getString("ip"+slot,"");}
 private String cameraName(int slot){return getPreferences(MODE_PRIVATE).getString("name"+slot,"Caméra "+(slot+1));}
 private void refreshCameraButtons(){
  for(int i=0;i<8;i++){Button b=cameraButtons[i];if(b==null)continue;String address=cameraAddress(i);
   boolean active=i==connectedCamera&&cameraOnline[i],busy=i==selectedCamera&&connecting;
   b.setText(cameraName(i)+"\n"+(busy?"Connexion…":address.isEmpty()?"+ Configurer":active?"● Active":cameraOnline[i]?"Disponible":address));
   b.setBackground(shape(busy?0xffb66a16:address.isEmpty()?0xff434b57:active?RED:cameraOnline[i]?0xff23794b:0xff2563b8,12));
   b.setContentDescription(cameraName(i)+" • "+(busy?"connexion en cours":address.isEmpty()?"non configurée":active?"active":cameraOnline[i]?"disponible":"enregistrée, hors ligne ou non vérifiée"));
  }
 }
 private void editCamera(int slot){
  LinearLayout fields=column();fields.setPadding(dp(20),dp(8),dp(20),dp(8));
  EditText name=field("Nom de la caméra"),address=field("Adresse IPv4"),ndiName=field("Nom NDI exact (facultatif)");ndiName.setText(cameraSource(slot));name.setText(cameraName(slot));address.setText(cameraAddress(slot));address.setInputType(android.text.InputType.TYPE_CLASS_PHONE);add(fields,name);add(fields,address);add(fields,ndiName);
  AlertDialog d=new AlertDialog.Builder(this).setTitle("Configurer caméra "+(slot+1)).setView(fields).setNegativeButton("Annuler",null).setPositiveButton("Enregistrer",null).create();
  d.setOnShowListener(v->d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(w->{
   String ip=address.getText().toString().trim(),n=name.getText().toString().trim();
   if(!ip.matches("[0-9]{1,3}(\\.[0-9]{1,3}){3}")){address.setError("Adresse IPv4 requise");return;}
   String[] parts=ip.split("\\.");for(String p:parts)if(Integer.parseInt(p)>255){address.setError("Adresse IPv4 invalide");return;}
   int first=Integer.parseInt(parts[0]),second=Integer.parseInt(parts[1]);if(!(first==10||first==172&&second>=16&&second<=31||first==192&&second==168)){address.setError("Adresse privée requise");return;}
   getPreferences(MODE_PRIVATE).edit().putString("ip"+slot,ip).putString("name"+slot,n.isEmpty()?"Caméra "+(slot+1):n).putString("ndi"+slot,ndiName.getText().toString().trim()).apply();resetCameraProbe(slot);d.dismiss();connect(slot);
  }));d.show();
 }
 private void selectCamera(int slot){if(cameraAddress(slot).isEmpty())editCamera(slot);else if(slot!=connectedCamera||connecting||!cameraOnline[slot])connect(slot);}
 private void connect(int slot){
  stopFocusRepeat();
  ui.removeCallbacks(repeat);directionX=directionY=0;
  final long g=++generation;final String address=cameraAddress(slot);
  selectedCamera=slot;connectedCamera=-1;connecting=true;focusMode=0;focusBusy=false;refreshFocus();lastPreset=-1;pendingPreset=-1;savedPresetMask=knownPresetMask=presetErrorMask=0;refreshPresets();refreshCameraButtons();syncMultiview();
  refreshConnectionStatus();notifyMessage("Connexion • "+cameraName(slot),0xffb66a16);positionLabel.setText("");positionLabel.setVisibility(View.GONE);
  network.execute(()->{
   ViscaClient old=client;client=null;
   if(old!=null){try{old.drive(0,0,1,1);}catch(Exception ignored){}try{old.command(0x81,1,4,7,0,255);}catch(Exception ignored){}old.close();}
   if(g!=generation)return;
   ViscaClient fresh=null;try{fresh=new ViscaClient(address,52381);fresh.reset();if(g!=generation){fresh.close();return;}client=fresh;
    int mask=-1;try{mask=fresh.presetMask();}catch(java.io.IOException ignored){}
    final int initialMask=mask;
    ui.post(()->{if(g!=generation||isDestroyed())return;savedPresetMask=initialMask<0?0:initialMask;knownPresetMask=initialMask<0?0:255;connectedCamera=slot;connecting=false;cameraOnline[slot]=true;cameraMisses[slot]=0;refreshPresets();refreshCameraButtons();refreshConnectionStatus();notifyMessage("Connecté • "+cameraName(slot),0xff23794b);queryFocus();});
   }catch(Exception e){if(fresh!=null)fresh.close();ui.post(()->{if(g!=generation||isDestroyed())return;connectedCamera=-1;connecting=false;cameraOnline[slot]=false;refreshPresets();refreshCameraButtons();refreshConnectionStatus();notifyMessage("Connexion impossible • "+e.getMessage(),RED);});}
  });
 }
 private int ps(){return Math.max(1,speed.getProgress());}
 private int ts(){return Math.max(1,Math.round(ps()*20f/24));}
 private void sendDrive(int x,int y){
  if(joystickBusy||connecting||connectedCamera<0)return;if(x!=0||y!=0)clearActivePreset();joystickBusy=true;final int p=ps(),t=ts();final long g=generation;
  network.execute(()->{try{ViscaClient c=client;if(c!=null&&g==generation)c.drive(x,y,p,t);}catch(Exception e){if(g==generation)report("Joystick • "+e.getMessage());}finally{ui.post(()->joystickBusy=false);}});
 }
 private void stopJoystick(){ui.removeCallbacks(repeat);directionX=directionY=0;run(c->c.drive(0,0,1,1));}
 private void setDirection(int x,int y){if(x==directionX&&y==directionY)return;directionX=x;directionY=y;ui.removeCallbacks(repeat);if(x==0&&y==0){stopJoystick();return;}sendDrive(x,y);ui.postDelayed(repeat,350);}
 private void stopAll(){stopJoystick();command(0x81,1,4,7,0,255);}
 private void refreshFocus(){
  if(focusStatus==null)return;
  boolean enabled=connectedCamera>=0&&!connecting&&!focusBusy;
  for(Button b:new Button[]{focusOnce,focusAuto,focusManual})if(b!=null)b.setEnabled(enabled&&focusHeld==0);
  for(Button b:new Button[]{focusNear,focusFar})if(b!=null)b.setEnabled(connectedCamera>=0&&!connecting);
  focusOnce.setBackground(shape(focusMode==1?0xff23794b:focusMode==4?0xffb66a16:BLUE,12));
  focusAuto.setBackground(shape(focusMode==2?0xff23794b:BLUE,12));
  focusManual.setBackground(shape(focusMode==3?0xff23794b:BLUE,12));
  focusStatus.setText(focusBusy?"Mise au point • commande en cours…":focusMode==1?"AF ponctuel • verrouillé":focusMode==2?"AF continu • actif":focusMode==3?"Mise au point manuelle • active":focusMode==4?"AF ponctuel • recherche…":"Mise au point • état non confirmé");
 }
 private void applyFocusFeedback(int mode){
  int previous=focusMode;focusMode=mode;if(previous==mode)return;
  if(mode==1)notifyMessage("AF ponctuel • verrouillé",0xff23794b);
  else if(mode==2)notifyMessage("AF continu • actif",0xff23794b);
  else if(mode==3)notifyMessage("Mise au point manuelle • active",0xff23794b);
  else if(mode==4)notifyMessage("AF ponctuel • recherche…",0xffb66a16);
  else if(previous!=0)notifyMessage("Mise au point • état non confirmé",RED);
 }
 private void queryFocus(){
  if(focusBusy||connecting||connectedCamera<0)return;final long g=generation;focusBusy=true;
  network.execute(()->{int mode=0;try{if(g==generation&&client!=null)mode=client.focusMode();}catch(Exception ignored){}final int m=mode;
   ui.post(()->{if(g!=generation||isDestroyed())return;focusBusy=false;applyFocusFeedback(m);refreshFocus();});});
 }
 private void stopFocusRepeat(){focusHeld=0;ui.removeCallbacks(focusRepeat);if(focusNear!=null)focusNear.setPressed(false);if(focusFar!=null)focusFar.setPressed(false);refreshFocus();}
 private void bindFocusHold(Button b,int mode){
  b.setOnTouchListener((v,e)->{switch(e.getActionMasked()){
   case MotionEvent.ACTION_DOWN:
    if(!foreground||connecting||connectedCamera<0)return true;
    v.getParent().requestDisallowInterceptTouchEvent(true);stopFocusRepeat();focusHeld=mode;b.setPressed(true);ui.post(focusRepeat);return true;
   case MotionEvent.ACTION_MOVE:
    if(e.getX()<0||e.getY()<0||e.getX()>v.getWidth()||e.getY()>v.getHeight()){stopFocusRepeat();}return true;
   case MotionEvent.ACTION_UP:case MotionEvent.ACTION_CANCEL:
    stopFocusRepeat();v.getParent().requestDisallowInterceptTouchEvent(false);return true;
   default:return true;
  }});
 }
 private void focusCommand(int... p){
  if(connecting||connectedCamera<0||focusBusy)return;final long g=generation;focusBusy=true;refreshFocus();
  network.execute(()->{String error=null;int mode=0;try{if(g!=generation||client==null)return;client.command(p);mode=client.focusMode();}catch(Exception e){error=e.getMessage();}
   final String failure=error;final int m=mode;
   ui.post(()->{if(g!=generation||isDestroyed())return;focusBusy=false;if(failure==null)applyFocusFeedback(m);else focusMode=m;refreshFocus();if(failure!=null){stopFocusRepeat();notifyMessage("AF • "+failure,RED);}});});
 }
 private void zoomButton(Button b,int mode){
  b.setOnTouchListener((v,e)->{switch(e.getActionMasked()){
   case MotionEvent.ACTION_DOWN:command(0x81,1,4,7,mode,255);return true;
   case MotionEvent.ACTION_UP:case MotionEvent.ACTION_CANCEL:command(0x81,1,4,7,0,255);v.performClick();return true;
   default:return true;
  }});
 }
 private void absolute(){try{double p=Double.parseDouble(pan.getText().toString().replace(',','.')),t=Double.parseDouble(tilt.getText().toString().replace(',','.'));if(!Double.isFinite(p)||!Double.isFinite(t)||p< -90||p>90||t< -10||t>50)throw new IllegalArgumentException();int a=(int)Math.round(p*16),b=(int)Math.round(t*16),s=ps(),v=ts();clearActivePreset();run(c->c.absolute(a,b,s,v),"Position absolue • commande acceptée");}catch(Exception e){report("PAN -90 à 90° • TILT -10 à 50°");}}
 private void readPosition(){final long g=generation;run(c->{int[] p=c.position();ui.post(()->{if(g!=generation)return;notifyMessage(String.format(Locale.FRANCE,"PAN %.1f° • TILT %.1f° (consignes)",p[0]/16.0,p[1]/16.0),0xff23794b);pan.setText(String.format(Locale.US,"%.1f",p[0]/16.0));tilt.setText(String.format(Locale.US,"%.1f",p[1]/16.0));});});}
 private void refreshPresets(){
  boolean enabled=connectedCamera>=0&&!connecting&&pendingPreset<0;
  for(int i=0;i<8;i++){Button b=presetButtons[i];if(b==null)continue;b.setEnabled(enabled);b.setAlpha(enabled||i==pendingPreset?1f:0.6f);b.setBackground(shape(i==pendingPreset?0xffb66a16:((presetErrorMask&(1<<i))!=0||(knownPresetMask&(1<<i))==0)?RED:i==lastPreset?0xff23794b:(savedPresetMask&(1<<i))!=0?0xff2563b8:0xff434b57,12));b.setContentDescription("Preset "+(i+1)+(i==pendingPreset?" en cours":(presetErrorMask&(1<<i))!=0?" problème":(knownPresetMask&(1<<i))==0?" état inconnu":i==lastPreset?" actif":(savedPresetMask&(1<<i))!=0?" disponible":" non enregistré"));}
 }
 private void clearActivePreset(){if(lastPreset>=0){lastPreset=-1;refreshPresets();}}
 private void presetMenu(int slot){
  if(connectedCamera<0||connecting||pendingPreset>=0)return;
  final long g=generation;
  new AlertDialog.Builder(this).setTitle("Preset "+(slot+1)+" • "+cameraName(connectedCamera))
   .setItems(new String[]{"Enregistrer la position actuelle","Effacer le preset"},(d,w)->{
    if(g!=generation)return;
    if(w==0)new AlertDialog.Builder(this).setTitle("Enregistrer le preset "+(slot+1)+" ?").setMessage("La position mémorisée sera remplacée par le zoom et, si disponibles, les angles PAN/TILT actuels.").setNegativeButton("Annuler",null).setPositiveButton("Enregistrer",(x,y)->{if(g==generation)memory(1,slot);}).show();
    else new AlertDialog.Builder(this).setTitle("Effacer le preset "+(slot+1)+" ?").setNegativeButton("Annuler",null).setPositiveButton("Effacer",(x,y)->{if(g==generation)memory(0,slot);}).show();
   }).setNegativeButton("Annuler",null).show();
 }
 private void memory(int op,int slot){
  if(connecting||connectedCamera<0||pendingPreset>=0)return;
  final long g=generation;pendingPreset=slot;refreshPresets();
  notifyMessage("Preset "+(slot+1)+" • "+(op==1?"Enregistrement":op==2?"Rappel":"Suppression")+"…",0xffb66a16);
  network.execute(()->{
   if(g!=generation)return;ViscaClient c=client;
   String error=null;
   try{if(c==null)throw new java.io.IOException("Caméra déconnectée");c.command(0x81,1,4,0x3f,op,slot,255);}catch(Exception e){error=e.getMessage()==null?"Commande refusée":e.getMessage();}
   final String failure=error;
   ui.post(()->{if(g!=generation||isDestroyed())return;pendingPreset=-1;
    if(failure==null){presetErrorMask&=~(1<<slot);knownPresetMask|=1<<slot;if(op==0){savedPresetMask&=~(1<<slot);if(lastPreset==slot)lastPreset=-1;}else{savedPresetMask|=1<<slot;if(op==2)lastPreset=slot;else if(lastPreset==slot)lastPreset=-1;}
     notifyMessage("Preset "+(slot+1)+" • "+(op==1?"Enregistré":op==2?"Rappelé":"Effacé"),0xff23794b);
    }else{presetErrorMask|=1<<slot;if(lastPreset==slot)lastPreset=-1;notifyMessage("Preset "+(slot+1)+" • "+failure,RED);}
    refreshPresets();
   });
  });
 }
 @Override public void onCreate(Bundle state){super.onCreate(state);getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);getWindow().setStatusBarColor(BG);getWindow().setNavigationBarColor(BG);
  LinearLayout root=column();root.setPadding(dp(16),dp(8),dp(16),dp(8));root.setBackgroundColor(BG);
  LinearLayout header=row();TextView title=label("SoundLive  |  PTZ",25);title.setTypeface(null,Typeface.BOLD);header.addView(title,new LinearLayout.LayoutParams(0,-2,1));LinearLayout connectionInfo=column();connectionInfo.setGravity(Gravity.RIGHT);status=label("Hors connexion",14);status.setGravity(Gravity.RIGHT);connectionInfo.addView(status);hdmiStatus=label("HDMI : aucun écran secondaire",12);hdmiStatus.setGravity(Gravity.RIGHT);connectionInfo.addView(hdmiStatus);header.addView(connectionInfo);add(root,header);
  LinearLayout cameraHeader=row();TextView cameraTitle=label("CAMÉRAS",13);cameraHeader.addView(cameraTitle,new LinearLayout.LayoutParams(0,-2,1));add(root,cameraHeader);
  LinearLayout shortcuts=row();for(int i=0;i<8;i++){final int slot=i;Button b=button("",BLUE,()->selectCamera(slot));b.setTextSize(12);b.setMaxLines(2);b.setMinWidth(0);b.setMinimumWidth(0);b.setPadding(dp(3),dp(2),dp(3),dp(2));b.setOnLongClickListener(v->{editCamera(slot);return true;});cameraButtons[i]=b;LinearLayout.LayoutParams cp=new LinearLayout.LayoutParams(0,dp(60),1);cp.setMargins(dp(3),0,dp(3),0);shortcuts.addView(b,cp);}add(root,shortcuts);refreshCameraButtons();
  ScrollView scroll=new ScrollView(this);scroll.setFillViewport(true);root.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));LinearLayout body=row();body.setGravity(Gravity.TOP);scroll.addView(body);
  LinearLayout left=column(),right=column();for(LinearLayout p:new LinearLayout[]{left,right}){p.setBackground(shape(PANEL,16));p.setPadding(dp(12),dp(8),dp(12),dp(8));LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1);lp.setMargins(dp(5),dp(4),dp(5),dp(4));body.addView(p,lp);}
  add(left,label("PAN / TILT",19));Joystick stick=new Joystick();LinearLayout.LayoutParams jp=new LinearLayout.LayoutParams(-1,dp(220));left.addView(stick,jp);
  speedLabel=label("Vitesse : 12 / 24",14);add(left,speedLabel);speed=new SeekBar(this);speed.setMax(24);speed.setProgress(12);speed.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){public void onStartTrackingTouch(SeekBar s){}public void onStopTrackingTouch(SeekBar s){}public void onProgressChanged(SeekBar s,int v,boolean user){speedLabel.setText("Vitesse : "+Math.max(1,v)+" / 24");}});add(left,speed);
  LinearLayout actions=row();cell(actions,button("HOME",BLUE,()->command(0x81,1,6,4,255)));cell(actions,button("STOP",RED,()->{ui.removeCallbacks(repeat);directionX=directionY=0;stopFocusRepeat();run(c->{c.drive(0,0,1,1);c.command(0x81,1,4,7,0,255);},"STOP • commandes acceptées");}));add(left,actions);
  add(left,label("POSITION ABSOLUE",19));LinearLayout coords=row();pan=field("PAN °");tilt=field("TILT °");for(EditText e:new EditText[]{pan,tilt}){e.setInputType(android.text.InputType.TYPE_CLASS_NUMBER|android.text.InputType.TYPE_NUMBER_FLAG_SIGNED|android.text.InputType.TYPE_NUMBER_FLAG_DECIMAL);e.setText("0");coords.addView(e,new LinearLayout.LayoutParams(0,-2,1));}add(left,coords);
  LinearLayout ar=row();cell(ar,button("Déplacer",RED,this::absolute));cell(ar,button("Lire position",BLUE,this::readPosition));add(left,ar);positionLabel=label("",12);positionLabel.setVisibility(View.GONE);
  add(right,label("ZOOM",19));LinearLayout zr=row();Button minus=button("ZOOM −",BLUE,()->{}),plus=button("ZOOM +",BLUE,()->{});zoomButton(minus,3);zoomButton(plus,2);cell(zr,minus);cell(zr,plus);add(right,zr);
  add(right,label("MISE AU POINT",19));LinearLayout afr=row();focusOnce=button("AF ponctuel",BLUE,()->focusCommand(0x81,1,4,0x18,1,255));focusAuto=button("AF continu",BLUE,()->focusCommand(0x81,1,4,0x38,2,255));cell(afr,focusOnce);cell(afr,focusAuto);add(right,afr);
  focusManual=button("Manuel",BLUE,()->focusCommand(0x81,1,4,0x38,3,255));
  LinearLayout mfr=row();focusNear=button("NETTETÉ PRÈS",BLUE,()->focusCommand(0x81,1,4,8,3,255));focusFar=button("NETTETÉ LOIN",BLUE,()->focusCommand(0x81,1,4,8,2,255));bindFocusHold(focusNear,3);bindFocusHold(focusFar,2);cell(mfr,focusNear);cell(mfr,focusManual);cell(mfr,focusFar);add(right,mfr);
  focusStatus=label("",12);refreshFocus();
  add(right,label("POSITIONS MÉMORISÉES",19));
  for(int line=0;line<2;line++){LinearLayout pr=row();for(int i=0;i<4;i++){final int slot=line*4+i;Button b=button("P"+(slot+1),BLUE,()->memory(2,slot));b.setTextSize(20);b.setOnLongClickListener(v->{presetMenu(slot);return true;});presetButtons[slot]=b;cell(pr,b);}add(right,pr);}refreshPresets();
  toastHost=new FrameLayout(this);toastHost.addView(root,new FrameLayout.LayoutParams(-1,-1));
  toastView=label("",15);toastView.setTypeface(null,Typeface.BOLD);toastView.setPadding(dp(18),dp(12),dp(18),dp(12));toastView.setMaxWidth(dp(440));toastView.setElevation(dp(8));toastView.setVisibility(View.GONE);toastView.setClickable(false);
  FrameLayout.LayoutParams toastParams=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.RIGHT);toastParams.setMargins(dp(12),dp(64),dp(20),0);toastHost.addView(toastView,toastParams);
  setContentView(toastHost);displays=(android.hardware.display.DisplayManager)getSystemService(DISPLAY_SERVICE);if(displays!=null)displays.registerDisplayListener(displayListener,ui);
 }
 private final class Joystick extends View{
  final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);float x=0,y=0;
  Joystick(){super(MainActivity.this);setContentDescription("Joystick panoramique et inclinaison");}
  @Override protected void onDraw(Canvas c){super.onDraw(c);float cx=getWidth()/2f,cy=getHeight()/2f,r=Math.min(cx,cy)*0.85f;p.setColor(0xff151b25);c.drawCircle(cx,cy,r,p);p.setColor(0xff475970);p.setStyle(Paint.Style.STROKE);p.setStrokeWidth(dp(2));c.drawCircle(cx,cy,r,p);c.drawLine(cx-r,cy,cx+r,cy,p);c.drawLine(cx,cy-r,cx,cy+r,p);p.setStyle(Paint.Style.FILL);p.setColor(RED);c.drawCircle(cx+x*r,cy+y*r,r*0.24f,p);}
  @Override public boolean onTouchEvent(android.view.MotionEvent e){int a=e.getActionMasked();if(a==MotionEvent.ACTION_UP||a==MotionEvent.ACTION_CANCEL){x=y=0;setDirection(0,0);invalidate();return true;}if(a==MotionEvent.ACTION_DOWN||a==MotionEvent.ACTION_MOVE){if(connecting||connectedCamera<0)return true;getParent().requestDisallowInterceptTouchEvent(true);float r=Math.min(getWidth(),getHeight())*.425f;x=(e.getX()-getWidth()/2f)/r;y=(e.getY()-getHeight()/2f)/r;float len=(float)Math.hypot(x,y);if(len>1){x/=len;y/=len;}setDirection(x<-.22?-1:x>.22?1:0,y<-.22?1:y>.22?-1:0);invalidate();return true;}return true;}
 }
 @Override protected void onResume(){super.onResume();foreground=true;refreshHdmi();ui.removeCallbacks(focusPoll);ui.post(focusPoll);ui.removeCallbacks(cameraPoll);ui.post(cameraPoll);}
 @Override protected void onPause(){foreground=false;ui.removeCallbacks(hideToast);hideToast.run();stopCameraPoll();stopFocusRepeat();ui.removeCallbacks(focusPoll);closeHdmi();stopAll();super.onPause();}
 @Override protected void onDestroy(){foreground=false;ui.removeCallbacks(hideToast);stopCameraPoll();cameraProbes.shutdownNow();stopFocusRepeat();ui.removeCallbacks(focusPoll);closeHdmi();if(displays!=null)displays.unregisterDisplayListener(displayListener);ui.removeCallbacks(repeat);network.execute(()->{if(client!=null)client.close();client=null;});network.shutdown();super.onDestroy();}
}
