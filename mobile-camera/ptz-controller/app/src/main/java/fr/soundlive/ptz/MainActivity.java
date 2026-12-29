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
 private TextView status,speedLabel;
 private boolean fullscreen=false;private Button fullscreenButton;
 private void applyFullscreen(){getWindow().getDecorView().setSystemUiVisibility(fullscreen?(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY|View.SYSTEM_UI_FLAG_FULLSCREEN|View.SYSTEM_UI_FLAG_HIDE_NAVIGATION):0);if(fullscreenButton!=null){fullscreenButton.setText(fullscreen?"Quitter plein écran":"Plein écran");fullscreenButton.setBackground(shape(fullscreen?0xff23794b:BLUE,12));}}
 @Override public void onWindowFocusChanged(boolean hasFocus){super.onWindowFocusChanged(hasFocus);if(hasFocus)applyFullscreen();}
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
  refreshDockRecovery();
 }
 private AlertDialog absoluteDialog;
 private boolean opticsDebug=false,opticsDebugBusy=false;
 private String hdZoom="—";private long hdZoomAt,hdFocusAt;private int hdOpticsFocus;
 private final int[] lastCalledPresets={-1,-1,-1,-1,-1,-1,-1,-1};
 private final String[] lastCalledAddresses=new String[8];
 private int pendingPresetRecall=-1;
 private void syncPtzHud(){
  if(multiview==null)return;
  int cam=connectedCamera;
  String preset="—";
  if(cam>=0&&!connecting){
   if(pendingPresetRecall>=0)preset="Rappel P"+(pendingPresetRecall+1)+"…";
   else if(lastPreset>=0)preset="P"+(lastPreset+1)+" · "+presetName(cam,lastPreset);
   else if(lastCalledPresets[cam]>=0&&java.util.Objects.equals(lastCalledAddresses[cam],cameraAddress(cam)))preset="Dernier P"+(lastCalledPresets[cam]+1)+" · "+presetName(cam,lastCalledPresets[cam]);
  }
  boolean confirmed=SystemClock.elapsedRealtime()-hdFocusAt<2500&&hdFocusAt>0;
  multiview.setPtzHud(cam,cam>=0?cameraAddress(cam):"",hdZoom,hdZoomAt,confirmed?focusMode:hdOpticsFocus,confirmed?hdFocusAt:hdZoomAt,preset,currentMotorTravel(),motorTravelAt);
 }
 private Button opticsDebugButton;
 private TextView opticsDebugText;
 private String opticsValue(String status,String key,String suffix){
  try{double v=Double.parseDouble(motorField(status,key));return Double.isFinite(v)?String.format(Locale.FRANCE,"%.3f",v)+suffix:"—";}catch(Exception e){return "—";}
 }
 private int opticsFocusMode(String telemetry){
  if(telemetry==null)return 0;
  String mode=motorField(telemetry,"mode"),af=motorField(telemetry,"af");
  if("AF_CONTINUOUS".equals(mode))return 2;
  if("MANUAL".equals(mode))return 3;
  if("AF_LOCK".equals(mode))return 1;
  if("AF_AUTO".equals(mode)&&("ACTIVE_SCAN".equals(af)||"PASSIVE_SCAN".equals(af)||"ADJUSTING".equals(af)))return 4;
  return 0;
 }
 private void opticsMessage(String value,int color){if(opticsDebugText!=null){opticsDebugText.setText(value);opticsDebugText.setTextColor(color);}}
 private final Runnable opticsDebugPoll=new Runnable(){public void run(){
  if(!foreground||(!opticsDebug&&multiview==null))return;
  final int cam=connectedCamera;final long g=generation;
  if(cam<0||connecting){hdZoom="—";hdZoomAt=0;hdOpticsFocus=0;syncPtzHud();if(opticsDebug)opticsMessage("Sélectionne une caméra",WHITE);}
  else if(!opticsDebugBusy){
   opticsDebugBusy=true;final String address=cameraAddress(cam);
   cameraProbes.execute(()->{
    String status=null,error=null;try{status=ViscaClient.readOpticsStatus(address);}catch(Exception e){error=e.getMessage();}
    final String telemetry=status,failure=error;
    ui.post(()->{opticsDebugBusy=false;if(!foreground||isDestroyed()||g!=generation||cam!=connectedCamera)return;
     hdZoom=telemetry==null?"—":opticsValue(telemetry,"zoom","×");hdZoomAt=SystemClock.elapsedRealtime();hdOpticsFocus=opticsFocusMode(telemetry);syncPtzHud();if(!opticsDebug)return;
     if(telemetry==null){opticsMessage("TÉLÉMÉTRIE OPTIQUE INDISPONIBLE • "+(failure==null?"Sans réponse":failure)+"\nVérifier VISCA et version caméra.",0xfff87171);return;}
     String unit=motorField(telemetry,"unit"),suffix="D".equals(unit)?" D":"normalized".equals(unit)?" (0–1)":" (relatif)";
     String text="ZOOM "+opticsValue(telemetry,"zoom","×")+" • cible "+opticsValue(telemetry,"target","×")
      +"\nPlage : "+opticsValue(telemetry,"min","×")+" – "+opticsValue(telemetry,"max","×")
      +"\nFOCUS "+opticsValue(telemetry,"focus",suffix)+" • cible "+opticsValue(telemetry,"focus_target",suffix)
      +"\nMode : "+motorField(telemetry,"mode")+" • AF : "+motorField(telemetry,"af");
     opticsMessage(text,0xff86efac);
    });
   });
  }
  ui.postDelayed(this,zoomDemand!=0||pendingPresetRecall>=0?250:750);
 }};
 private void refreshOpticsDebug(){
  if(opticsDebugButton!=null){opticsDebugButton.setText("DEBUG\nZOOM");opticsDebugButton.setContentDescription("Debug zoom et mise au point "+(opticsDebug?"actif":"inactif"));opticsDebugButton.setBackground(shape(opticsDebug?0xff23794b:BLUE,12));}
  if(opticsDebugText!=null)opticsDebugText.setVisibility(opticsDebug?View.VISIBLE:View.GONE);
  ui.removeCallbacks(opticsDebugPoll);if(foreground&&(opticsDebug||multiview!=null)){if(opticsDebug)opticsMessage("Lecture caméra…",WHITE);ui.post(opticsDebugPoll);}
 }
 private boolean motorDebug=false,motorDebugBusy=false;
 private PtzTravel motorTravel;
 private long motorTravelAt;
 private int motorTravelFailures;
 private void setMotorTravel(PtzTravel travel){motorTravel=travel;motorTravelAt=SystemClock.elapsedRealtime();if(joystick!=null)joystick.invalidate();syncPtzHud();}
 private PtzTravel currentMotorTravel(){return motorTravel!=null&&SystemClock.elapsedRealtime()-motorTravelAt<2500?motorTravel:null;}
 private Button motorDebugButton;
 private TextView motorDebugText;
 private String motorField(String status,String key){
  java.util.regex.Matcher m=java.util.regex.Pattern.compile("(?:^| )"+java.util.regex.Pattern.quote(key)+"=([^ ]+)").matcher(status);return m.find()?m.group(1):"—";
 }
 private String motorAngle(String status,String key){
  try{return String.format(Locale.FRANCE,"%+.2f°",Double.parseDouble(motorField(status,key)));}catch(Exception e){return "—";}
 }
 private void motorDebugMessage(String value,int color){if(motorDebugText!=null){motorDebugText.setText(value);motorDebugText.setTextColor(color);}}
 private final Runnable motorDebugPoll=new Runnable(){public void run(){
  if(!foreground)return;
  final int cam=connectedCamera;final long g=generation;
  if(cam<0||connecting){setMotorTravel(null);if(motorDebug)motorDebugMessage("Sélectionne une caméra PTZ",WHITE);}
  else if(!motorDebugBusy){
   motorDebugBusy=true;final String address=cameraAddress(cam);
   cameraProbes.execute(()->{
    String status=null,error=null;
    try{status=ViscaClient.readMotorStatus(address);}catch(Exception e){error=e.getMessage();}
    final String telemetry=status,failure=error;
    ui.post(()->{motorDebugBusy=false;if(!foreground||isDestroyed()||g!=generation||cam!=connectedCamera)return;
     if(telemetry==null)motorTravelFailures++;else motorTravelFailures=0;
     setMotorTravel(PtzTravel.fromStatus(telemetry));
     if(!motorDebug)return;
     if(telemetry==null){motorDebugMessage("DOCK / TÉLÉMÉTRIE INDISPONIBLE • "+(failure==null?"Sans réponse":failure)+"\nVérifier USB, VISCA et version caméra.",0xfff87171);return;}
     String simulation=motorField(telemetry,"simulation"),mode=motorField(telemetry,"mode");
     String state="1".equals(simulation)?"SIMULATION • PWM désactivé":"0".equals(simulation)?"MODE MOTEURS":"MODE NON IDENTIFIÉ";
     String text=state+"  |  "+mode+"\nPAN "+motorAngle(telemetry,"pan_cmd")+" → "+motorAngle(telemetry,"pan_target")
      +"    TILT "+motorAngle(telemetry,"tilt_cmd")+" → "+motorAngle(telemetry,"tilt_target")
      +"\nVitesses limites : PAN "+motorField(telemetry,"pan_speed_limit")+"°/s • TILT "+motorField(telemetry,"tilt_speed_limit")+"°/s"
      +"\nFile : "+motorField(telemetry,"queued")+" • TX perdus : "+motorField(telemetry,"tx_dropped")+" • Feedback : "+motorField(telemetry,"feedback")
      +"\nConsignes actuelles → cibles. TILT correspond à l’ouverture du plateau.";
     motorDebugMessage(text,"DISARMED".equals(mode)||"NOT_CONFIGURED".equals(mode)?0xfffbbf24:0xff86efac);
    });
   });
  }
  PtzTravel travel=currentMotorTravel();
  ui.postDelayed(this,motorTravelFailures>=2?2500:(directionX!=0||directionY!=0||travel!=null&&travel.moving?350:750));
 }};
 private void refreshMotorDebug(){
  if(motorDebugButton!=null){motorDebugButton.setText("DEBUG\nMOTEURS");motorDebugButton.setContentDescription("Debug moteurs "+(motorDebug?"actif":"inactif"));motorDebugButton.setBackground(shape(motorDebug?0xff23794b:BLUE,12));}
  if(motorDebugText!=null)motorDebugText.setVisibility(motorDebug?View.VISIBLE:View.GONE);
  ui.removeCallbacks(motorDebugPoll);
  if(foreground){if(motorDebug)motorDebugMessage("Lecture du dock…",WHITE);ui.post(motorDebugPoll);}
 }
 private SeekBar speed;
 private boolean airLock=true;private float joystickPower=1f;
 private Button speedModeButton,lockButton;
 private Joystick joystick;
 private JoystickAxis joystickAxis=JoystickAxis.FREE;
 private float customAxisAngle=JoystickAxis.DEFAULT_ANGLE;
 private final Button[] axisButtons=new Button[JoystickAxis.values().length];
 private String angleLabel(float angle){return angle==(int)angle?Integer.toString((int)angle):String.format(Locale.FRANCE,"%.1f",angle);}
 private void showCustomAxisDialog(){
  LinearLayout fields=column();fields.setPadding(dp(18),dp(8),dp(18),dp(8));fields.setBackgroundColor(PANEL);
  add(fields,label("0° = horizontal • 90° = vertical • 180° = horizontal. Les angles intermédiaires verrouillent une diagonale.",14));
  EditText input=field("Angle 0–180°");input.setInputType(android.text.InputType.TYPE_CLASS_NUMBER|android.text.InputType.TYPE_NUMBER_FLAG_DECIMAL);
  input.setText(String.format(Locale.US,"%.1f",customAxisAngle));add(fields,input);
  for(int[] values:new int[][]{{15,30,45,60},{75,105,120,150}}){
   LinearLayout choices=row();for(int value:values){Button b=button(value+"°",BLUE,()->input.setText(Integer.toString(value)));b.setMinWidth(0);b.setMinimumWidth(0);b.setTextSize(13);cell(choices,b);}add(fields,choices);
  }
  AlertDialog dialog=new AlertDialog.Builder(this).setTitle("Angle du verrouillage").setView(fields).setNegativeButton("Annuler",null).setPositiveButton("Appliquer",null).create();
  dialog.setOnShowListener(v->dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(w->{
   float angle;try{angle=Float.parseFloat(input.getText().toString().trim().replace(',','.'));}catch(Exception e){input.setError("Angle de 0 à 180°");return;}
   if(!JoystickAxis.validAngle(angle)){input.setError("Angle de 0 à 180°");return;}
   if(directionX!=0||directionY!=0||(joystick!=null&&joystick.pointer>=0))cancelJoystick();
   customAxisAngle=angle;getPreferences(MODE_PRIVATE).edit().putFloat("ptz_custom_axis",angle).apply();joystickAxis=JoystickAxis.CUSTOM;refreshAxisButtons();dialog.dismiss();
  }));dialog.show();
 }
 private void refreshAxisButtons(){
  for(JoystickAxis axis:JoystickAxis.values()){Button b=axisButtons[axis.ordinal()];if(b!=null){boolean selected=axis==joystickAxis;b.setBackground(shape(selected?0xff23794b:BLUE,12));if(axis==JoystickAxis.CUSTOM)b.setText("∠ "+angleLabel(customAxisAngle)+"°");b.setContentDescription(axis.description+(axis==JoystickAxis.CUSTOM?" "+angleLabel(customAxisAngle)+"°":"")+(selected?" • actif":""));}}
  if(joystick!=null)joystick.invalidate();
 }
 private void selectJoystickAxis(JoystickAxis axis){
  if(axis==joystickAxis)return;
  if(directionX!=0||directionY!=0||(joystick!=null&&joystick.pointer>=0))cancelJoystick();
  joystickAxis=axis;refreshAxisButtons();
 }
 private void cancelJoystick(){if(joystick!=null)joystick.cancelGesture();stopJoystick();}

 private final int[] overlayFlags={0,0,0,0,0,0,0,0};
 private final int[] cameraTally={-1,-1,-1,-1,-1,-1,-1,-1};
 private volatile boolean motionLocked=false;
 private boolean protectedCamera(){if(motionLocked){notifyMessage("Caméra protégée • verrouillage antenne",RED);return true;}return false;}
 private void refreshAirLock(){boolean next=airLock&&connectedCamera>=0&&cameraTally[connectedCamera]==3;if(next&&!motionLocked){cancelJoystick();stopFocusRepeat();stopZoomControl();}motionLocked=next;refreshFocus();if(lockButton!=null){lockButton.setText(next?"ANTENNE VERROUILLÉE":airLock?"Protection antenne : ON":"Protection antenne : OFF");lockButton.setBackground(shape(next?RED:airLock?0xff23794b:BLUE,12));}refreshPresets();refreshDockRecovery();}
 private TextView dockStateText;
 private Button reconnectDockButton,armDockButton;
 private DockRecovery dockRecovery;
 private void renderDockIdle(){
  if(dockStateText==null)return;
  dockStateText.setText(connecting?"ESP32 • connexion caméra…":"ESP32 • sélectionne une caméra");
  dockStateText.setTextColor(WHITE);
  reconnectDockButton.setEnabled(false);armDockButton.setEnabled(false);
  reconnectDockButton.setAlpha(0.55f);armDockButton.setAlpha(0.55f);armDockButton.setBackground(shape(BLUE,12));
 }
 private void stopDockRecovery(){
  DockRecovery previous=dockRecovery;dockRecovery=null;
  if(previous!=null)ui.removeCallbacks(previous);
  renderDockIdle();
 }
 private void refreshDockRecovery(){
  if(dockStateText==null)return;
  int cam=connectedCamera;
  if(!foreground||isDestroyed()||connecting||cam<0){stopDockRecovery();return;}
  if(dockRecovery!=null&&dockRecovery.active()){dockRecovery.render();return;}
  stopDockRecovery();dockRecovery=new DockRecovery(cam,generation);
  dockRecovery.render();ui.post(dockRecovery);
 }
 private void requestDockRecovery(int op){
  if(dockRecovery!=null)dockRecovery.request(op);
 }
 private final class DockRecovery implements Runnable{
  final int cam;final long g;final String address;
  final String[] states={"ESP32 absent","Autorisation USB Android requise","Connexion USB / STATUS non confirmé","Calibration requise","Connecté • armement requis","Connecté • moteurs armés","Connecté • simulation armée","Gestion ESP32 occupée","Attendre l’arrêt des moteurs","Plusieurs docks détectés"};
  final String[] errors={"","ESP32 absent","Autorisation USB Android requise","Connexion ou STATUS non confirmé","Armement refusé ou non confirmé","","Plusieurs docks : sélectionner localement","Gestion ESP32 occupée","Dock déconnecté ou remplacé"};
  int[] actual=null;int pending=0;long deadline=0;boolean reading=false,sending=false;String message="";
  DockRecovery(int cam,long g){this.cam=cam;this.g=g;this.address=cameraAddress(cam);}
  boolean active(){return dockRecovery==this&&g==generation&&cam==connectedCamera&&!connecting&&foreground&&!isDestroyed()&&address.equals(cameraAddress(cam));}
  boolean busy(){return pending!=0||sending||(actual!=null&&actual[3]==1);}
  boolean allowed(){return active()&&!busy()&&!motionLocked&&cameraOnline[cam]&&actual!=null&&actual[0]>=0&&actual[0]!=7;}
  void render(){
   if(!active())return;
   int state=actual==null?-1:actual[0];boolean busy=busy();
   String text=state<0?"ESP32 • indisponible":"ESP32 • "+states[state];
   if(reading&&actual==null)text="ESP32 • lecture…";
   if(busy)text+=" • commande en cours…";if(!message.isEmpty())text+="\n"+message;
   dockStateText.setText(text);dockStateText.setTextColor(state==5||state==6?0xff86efac:state==0||state==2||state==3?0xfff87171:state<0?WHITE:0xfffbbf24);
   boolean enabled=allowed();reconnectDockButton.setEnabled(enabled);armDockButton.setEnabled(enabled&&state==4&&actual[1]>=0);
   reconnectDockButton.setAlpha(reconnectDockButton.isEnabled()?1f:0.55f);armDockButton.setAlpha(armDockButton.isEnabled()?1f:0.55f);
   armDockButton.setBackground(shape(state==5||state==6?0xff23794b:BLUE,12));
  }
  void request(int op){
   if(!allowed()||protectedCamera())return;if(op==2&&(actual[0]!=4||actual[1]<0))return;
   final int device=actual[1],token=java.util.concurrent.ThreadLocalRandom.current().nextInt(1,Integer.MAX_VALUE);
   String title=op==1?"Reconnecter l’ESP32 ?":"Confirmer l’alignement physique";
   String note=op==1?"La liaison USB sera fermée puis rouverte avec une commande STOP avant fermeture. La diffusion NDI reste active.":"Vérifie que la calibration est terminée, les axes physiquement alignés sur PAN 0° / TILT 30° et le téléphone sécurisé. Si l’ESP32 est déjà armé, seul le droit de pilotage est restauré.";
   new AlertDialog.Builder(MainActivity.this).setTitle(title).setMessage(note).setNegativeButton("Annuler",null).setPositiveButton(op==1?"Reconnecter":"Armer",(d,w)->{
    if(!allowed()||protectedCamera()||(op==2&&(actual[0]!=4||actual[1]!=device)))return;
    stopAll();message="";sending=true;pending=token;deadline=SystemClock.elapsedRealtime()+20000;render();
    cameraProbes.execute(()->{
     String error=null;
     try(ViscaClient peer=ViscaClient.scoreboardPeer(address)){
      if(!foreground||g!=generation||cam!=connectedCamera||motionLocked)throw new java.io.IOException("Caméra changée ou protégée");
      peer.remoteDockCommand(op,device,token);
     }catch(Exception e){error=e.getMessage();}
     final String failure=error;ui.post(()->{sending=false;if(!active())return;if(failure!=null)message="Confirmation en attente ("+failure+")";render();read();});
    });
   }).show();
  }
  void read(){
   if(!active()||reading)return;reading=true;if(actual==null)render();
   cameraProbes.execute(()->{
    int[] value=null;try(ViscaClient peer=ViscaClient.scoreboardPeer(address)){value=peer.remoteDockState();}catch(Exception ignored){}
    final int[] result=value;ui.post(()->{reading=false;if(!active())return;actual=result;
     if(pending!=0&&result!=null&&result[2]==pending&&(result[3]==2||result[3]==3)){
      message=result[3]==2?"Commande confirmée":"Échec • "+(result[4]<errors.length&&!errors[result[4]].isEmpty()?errors[result[4]]:"commande non confirmée");pending=0;
     }else if(pending!=0&&!sending&&SystemClock.elapsedRealtime()>deadline){pending=0;message="Résultat non confirmé — vérifier l’état avant de réessayer";}
     render();
    });
   });
  }
  @Override public void run(){
   if(!active())return;
   // Dock recovery polling is read-only and must not queue movement commands.
   if(pending!=0||directionX==0&&directionY==0)read();
   ui.postDelayed(this,pending!=0?800:actual==null?3500:1500);
  }
 }
 private String presetKey(int camera,int slot){return "preset_meta_"+cameraAddress(camera)+"_"+slot;}
 private int positionSpeed(String key,int fallback){int saved=getPreferences(MODE_PRIVATE).getInt(key+"_speed_percent",-1);return saved>=1&&saved<=100?saved:fallback;}
 private String savedSpeedLabel(String key){int percent=positionSpeed(key,-1);return percent<0?"Vitesse : réglage PTZ actuel":"Vitesse mémorisée : "+speedName(percent)+" "+percent+"%";}
 private void editPresetSpeed(int slot){
  int cam=connectedCamera;if(cam<0||pendingPreset>=0||(savedPresetMask&(1<<slot))==0){notifyMessage("Enregistre d’abord cette position",RED);return;}
  final long g=generation;final String key=presetKey(cam,slot);
  LinearLayout fields=column();fields.setPadding(dp(18),dp(10),dp(18),dp(10));fields.setBackgroundColor(PANEL);
  TextView info=label("",15);add(fields,info);
  SeekBar bar=new SeekBar(this);bar.setMin(1);bar.setMax(100);bar.setProgress(positionSpeed(key,speedPercent()));add(fields,bar);
  Runnable update=()->info.setText(speedName(bar.getProgress())+" "+bar.getProgress()+"%");
  bar.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){public void onStartTrackingTouch(SeekBar s){}public void onStopTrackingTouch(SeekBar s){}public void onProgressChanged(SeekBar s,int v,boolean user){update.run();}});update.run();
  LinearLayout options=row();for(int percent:new int[]{30,50,100}){Button b=button(speedName(percent)+" "+percent+"%",BLUE,()->bar.setProgress(percent));b.setTextSize(11);b.setMinWidth(0);b.setMinimumWidth(0);b.setPadding(dp(2),dp(2),dp(2),dp(2));cell(options,b);}add(fields,options);
  new AlertDialog.Builder(this).setTitle("Vitesse du preset "+presetName(cam,slot)).setView(fields).setNegativeButton("Annuler",null).setPositiveButton("Enregistrer",(d,w)->{if(g==generation&&(savedPresetMask&(1<<slot))!=0){int speed=bar.getProgress();network.execute(()->{
    String error=null;int nextMask=-1;
    try{ViscaClient c=client;if(g!=generation||c==null)throw new java.io.IOException("Caméra déconnectée");
     int known=getPreferences(MODE_PRIVATE).getInt(key+"_options",-1);int[] remote=null;try{remote=c.presetOptions(slot);}catch(java.io.IOException e){if(known>=0)throw e;}
     if(remote!=null){if((remote[1]&1)==0)throw new java.io.IOException("Ce preset ne contient pas de PAN/TILT");if(remote[3]==3){c.editPresetSpeed(slot,speed);int[] confirmed=c.presetOptions(slot);if(confirmed[2]!=speed||(confirmed[1]&8)==0)throw new java.io.IOException("Vitesse non confirmée");nextMask=confirmed[1];}}
     getPreferences(MODE_PRIVATE).edit().putInt(key+"_speed_percent",speed).apply();if(nextMask>=0)getPreferences(MODE_PRIVATE).edit().putInt(key+"_options",nextMask).apply();
    }catch(Exception e){error=e.getMessage();}
    final String failure=error;ui.post(()->{if(g==generation)notifyMessage(failure==null?"Vitesse du preset enregistrée • "+speed+"%":failure,failure==null?0xff23794b:RED);});
   });}}).show();
 }
 private String presetName(int camera,int slot){return camera<0?"P"+(slot+1):getPreferences(MODE_PRIVATE).getString(presetKey(camera,slot)+"_name","P"+(slot+1));}
 private void renamePreset(int slot){final int cam=connectedCamera;if(cam<0)return;EditText e=field("Nom du preset");e.setText(presetName(cam,slot));new AlertDialog.Builder(this).setTitle("Nom du preset P"+(slot+1)).setView(e).setNegativeButton("Annuler",null).setPositiveButton("Enregistrer",(d,w)->{String n=e.getText().toString().trim();getPreferences(MODE_PRIVATE).edit().putString(presetKey(cam,slot)+"_name",n.isEmpty()?"P"+(slot+1):n.substring(0,Math.min(32,n.length()))).apply();refreshPresets();}).show();}
 private String presetPositionLabel(String key){
  var prefs=getPreferences(MODE_PRIVATE);
  String openingLabel=prefs.getString(key+"_position_plateau",null);
  if(openingLabel!=null)return openingLabel;

  String legacy=prefs.getString(key+"_position","Angles indisponibles");
  var tilt=java.util.regex.Pattern.compile("( • TILT )(-?[0-9]+(?:[,.][0-9]+)?)°").matcher(legacy);
  if(!tilt.find())return legacy;
  double opening=Double.parseDouble(tilt.group(2).replace(',','.'))+ViscaClient.LEGACY_TILT_ZERO_DEGREES;
  if(opening<0||opening>60)return "Angles indisponibles";
  return legacy.substring(0,tilt.start(2))+String.format(Locale.FRANCE,"%.1f",opening)+legacy.substring(tilt.end(2));
 }
 private void showPresetDetails(int slot){int cam=connectedCamera;if(cam<0)return;String key=presetKey(cam,slot);String pos=presetPositionLabel(key);LinearLayout box=column();box.setPadding(dp(16),dp(10),dp(16),dp(10));add(box,label(pos,15));add(box,label(presetOptionsLabel(getPreferences(MODE_PRIVATE).getInt(key+"_options",-1)),14));add(box,label(savedSpeedLabel(key),14));java.io.File f=new java.io.File(getFilesDir(),key+".jpg");if(f.isFile()){ImageView image=new ImageView(this);image.setImageBitmap(BitmapFactory.decodeFile(f.getAbsolutePath()));image.setAdjustViewBounds(true);box.addView(image,new LinearLayout.LayoutParams(-1,dp(180)));}new AlertDialog.Builder(this).setTitle(presetName(cam,slot)).setView(box).setPositiveButton("Fermer",null).show();}
 private void savePresetPreview(int cam,int slot){if(multiview==null)return;final String key=presetKey(cam,slot);multiview.captureSelected(cam,bitmap->{if(bitmap==null)return;try(java.io.FileOutputStream out=openFileOutput(key+".jpg",MODE_PRIVATE)){bitmap.compress(Bitmap.CompressFormat.JPEG,85,out);}catch(Exception e){android.util.Log.w("SoundLivePTZ","Preset image",e);}finally{bitmap.recycle();}if(cam==connectedCamera)refreshPresets();});}
 private static final int PRESET_COUNT=12;
 private int cameraPresetCount=8;
 private final Button[] presetButtons=new Button[PRESET_COUNT];
 private final int[] streamStates={-1,-1,-1,-1,-1,-1,-1,-1};
 private final String[] streamNames=new String[8];
 private Button streamButton,streamRenameButton,ocrButton;private TextView streamStatus;private boolean streamBusy=false;
 // OCR state is explicit per selected camera, independent of NDI streaming.
 private int ocrState=-1,ocrActivity=-1;
 private long ocrRevision;
 private boolean ocrReadInFlight;
 private void setOcrState(int state){setOcrActivity(state,-1);}
 private void setOcrActivity(int state,int activity){ocrRevision++;ocrState=state;ocrActivity=activity;refreshStreamControls();}
 private final Runnable ocrPoll=new Runnable(){public void run(){
  if(!foreground)return;
  final int cam=connectedCamera;final long g=generation,rev=ocrRevision;
  if(cam>=0&&!connecting&&!streamBusy&&!ocrReadInFlight){
   final String address=cameraAddress(cam);ocrReadInFlight=true;
   cameraProbes.execute(()->{
    int state=-1,activity=-1;try(ViscaClient peer=ViscaClient.scoreboardPeer(address)){
     try{activity=peer.scoreboardActivity();state=activity==0?0:1;}catch(java.io.IOException unsupported){state=peer.scoreboardEnabled();}
    }catch(Exception ignored){}
    final int result=state,reportedActivity=activity;
    ui.post(()->{ocrReadInFlight=false;if(!foreground||isDestroyed()||g!=generation||rev!=ocrRevision||cam!=connectedCamera||!address.equals(cameraAddress(cam)))return;
     setOcrActivity(result,reportedActivity);
    });
   });
  }
  ui.postDelayed(this,2500);
 }};
 private void restartOcrPoll(){ui.removeCallbacks(ocrPoll);if(foreground)ui.post(ocrPoll);}

 private int lastPreset=-1;
 private int savedPresetMask=0,knownPresetMask=0,presetErrorMask=0;
 private TextView presetLegend;
 private int pendingPreset=-1;
 private final Button[] cameraButtons=new Button[8];
 private final ExecutorService cameraProbes=Executors.newFixedThreadPool(8);
 private final boolean[] cameraOnline=new boolean[8],cameraProbeBusy=new boolean[8];
 private final int[] cameraMisses=new int[8];
 private final int[][] cameraTelemetry=new int[8][];
 private final int[] agentStates={-1,-1,-1,-1,-1,-1,-1,-1};
 private final long[] cameraProbeRevision=new long[8];
 private final Runnable cameraPoll=new Runnable(){public void run(){if(!foreground)return;probeCameras();ui.postDelayed(this,3000);}};
 private void probeCameras(){
  for(int i=0;i<8;i++){
   final int slot=i;final String address=cameraAddress(i);
   if(address.isEmpty()||cameraProbeBusy[i])continue;
   cameraProbeBusy[i]=true;final long rev=cameraProbeRevision[i];
   cameraProbes.execute(()->{
    boolean online=ViscaClient.available(address);
    int agentState=online?ViscaClient.readAgentState(address):-1;
     int[] telemetry=online?ViscaClient.readTelemetry(address):null;
    int tally=online?ViscaClient.readTally(address):-1;
    int stream=online?ViscaClient.readStreamState(address):-1;
     int overlays=online?ViscaClient.readOverlayFlags(address):-1;
     String source=online?ViscaClient.readStreamName(address):"";
    ui.post(()->{if(isDestroyed()||rev!=cameraProbeRevision[slot])return;
     cameraProbeBusy[slot]=false;if(!foreground||!address.equals(cameraAddress(slot)))return;
     agentStates[slot]=agentState;cameraTelemetry[slot]=telemetry;
     if(multiview!=null)multiview.setTelemetry(slot,address,telemetry);
     if(tally>=0||!online)cameraTally[slot]=tally;streamStates[slot]=online?stream:-1;if(!source.isEmpty())saveCameraSource(slot,source);if(multiview!=null)multiview.setTally(slot,address,tally);if(overlays>=0||!online)setOverlays(slot,Math.max(0,overlays));refreshAirLock();
     boolean wasOnline=cameraOnline[slot];
     if(online){cameraMisses[slot]=0;cameraOnline[slot]=true;}
     else if(++cameraMisses[slot]>=2)cameraOnline[slot]=false;
     refreshCameraButtons();refreshConnectionStatus();refreshStreamControls();if(slot==connectedCamera&&wasOnline!=cameraOnline[slot])notifyMessage(cameraName(slot)+(cameraOnline[slot]?" • de nouveau disponible":" • connexion perdue"),cameraOnline[slot]?0xff23794b:RED);
    });
   });
  }
 }
 private void resetCameraProbe(int slot){cameraTelemetry[slot]=null;if(multiview!=null)multiview.setTelemetry(slot,cameraAddress(slot),null);agentStates[slot]=-1;setOverlays(slot,0);streamStates[slot]=-1;cameraTally[slot]=-1;cameraProbeRevision[slot]++;cameraProbeBusy[slot]=false;cameraOnline[slot]=false;cameraMisses[slot]=0;}
 private void stopCameraPoll(){ui.removeCallbacks(cameraPoll);for(int i=0;i<8;i++)resetCameraProbe(i);refreshCameraButtons();}
 private int selectedCamera=-1;
 private volatile int connectedCamera=-1;
 private boolean connecting=false;
 private android.hardware.display.DisplayManager displays;
 private Multiview multiview;
 private boolean multiviewHigh(){return getPreferences(MODE_PRIVATE).getBoolean("multiviewReceiveHigh",false);}
 private String relayHost(){return getPreferences(MODE_PRIVATE).getString("obsRelayHost","");}
 private String hdmiQuality(){return (relayHost().isEmpty()?"":"RELAIS OBS · ")+(multiviewHigh()?"HD":"LOW");}
 private void configurePreview(String relay,boolean high){
  getPreferences(MODE_PRIVATE).edit().putBoolean("multiviewReceiveHigh",high).putString("obsRelayHost",relay).apply();
  closeHdmi();refreshHdmi();notifyMessage("Multiview • "+hdmiQuality(),0xff23794b);
 }
 private void selectMultiviewQuality(){
  int current=(relayHost().isEmpty()?0:2)+(multiviewHigh()?1:0);
  new AlertDialog.Builder(this).setTitle("Origine vidéo du PTZ")
   .setSingleChoiceItems(new String[]{"CAMÉRAS DIRECT · GROS PLAN LOW","CAMÉRAS DIRECT · GROS PLAN HD","RELAIS OBS · GROS PLAN LOW (recommandé)","RELAIS OBS · GROS PLAN HD"},current,(dialog,choice)->{
    dialog.dismiss();
    if(choice<2){configurePreview("",choice==1);return;}
    EditText ip=field("Adresse IPv4 du PC OBS");
    ip.setText(relayHost().isEmpty()?"10.10.2.162":relayHost());ip.setSingleLine(true);ip.setInputType(android.text.InputType.TYPE_CLASS_PHONE);
    AlertDialog address=new AlertDialog.Builder(this).setTitle("PC OBS · relais vidéo").setMessage("Activez Caméras OBS locales et Relais NDI vers PTZ dans SoundLive Multiview. Le pilotage VISCA reste connecté aux caméras. Aucun retour automatique vers le flux direct.").setView(ip).setNegativeButton("Annuler",null).setPositiveButton("Enregistrer",null).create();
    address.setOnShowListener(v->address.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(w->{
     String value=ip.getText().toString().trim();String[] parts=value.split("\\.",-1);boolean ok=parts.length==4;
     for(String part:parts)try{if(part.isEmpty()||!part.matches("[0-9]{1,3}")||Integer.parseInt(part)>255)ok=false;}catch(Exception e){ok=false;}
     if(!ok){ip.setError("Adresse IPv4 invalide");return;}
     address.dismiss();configurePreview(value,choice==3);
    }));address.show();
   }).setNegativeButton("Annuler",null).show();
 }
 private android.net.wifi.WifiManager.MulticastLock ndiMulticast;
 private volatile boolean foreground=false;
 private TextView hdmiStatus,focusStatus;
 private Button focusOnce,focusAuto,focusManual;
 private FocusSlider focusSlider;
 private int focusMode=0;
 private boolean focusBusy=false;
 private volatile int focusHeld=0;
 private int focusLevel=0;
 private final Runnable focusRepeat=new Runnable(){public void run(){if(focusHeld==0||!foreground||connecting||connectedCamera<0||motionLocked)return;if(!focusBusy)focusCommand(0x81,1,4,8,focusHeld,255);if(focusHeld!=0)ui.postDelayed(this,560-60*focusLevel);}};
 private final Runnable focusPoll=new Runnable(){public void run(){if(foreground&&!connecting&&connectedCamera>=0&&!focusBusy&&focusHeld==0&&directionX==0&&directionY==0)queryFocus();if(foreground)ui.postDelayed(this,1500);}};
 private final android.hardware.display.DisplayManager.DisplayListener displayListener=new android.hardware.display.DisplayManager.DisplayListener(){public void onDisplayAdded(int id){refreshHdmi();}public void onDisplayRemoved(int id){refreshHdmi();}public void onDisplayChanged(int id){refreshHdmi();}};
 private int directionX,directionY;
 private boolean joystickBusy;
 private volatile long joystickEpoch;
 private long sentDriveEpoch=-1;
 private int sentDriveX,sentDriveY,sentDriveP,sentDriveT;
 private static final long DRIVE_REPEAT_MS=120;
 private final Runnable repeat=new Runnable(){public void run(){if(directionX==0&&directionY==0)return;sendDrive(directionX,directionY);ui.postDelayed(this,DRIVE_REPEAT_MS);}};
 interface Job {void run(ViscaClient c)throws Exception;}
 private int dp(float v){return Math.round(v*getResources().getDisplayMetrics().density);}
 private GradientDrawable shape(int color,int radius){GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));return d;}
 private TextView label(String t,int size){TextView v=new TextView(this);v.setText(t);v.setTextColor(WHITE);v.setTextSize(size);return v;}
 private Button button(String t,int color,Runnable click){Button b=new Button(this);b.setText(t);b.setAllCaps(false);b.setTextColor(WHITE);b.setTypeface(null,Typeface.BOLD);b.setBackground(shape(color,12));b.setOnClickListener(v->click.run());return b;}
 private Button imageMenuButton(String title,int kind,Runnable click){
  Button b=button(title,BLUE,click);int size=dp(20);
  android.graphics.drawable.Drawable glyph=new android.graphics.drawable.Drawable(){
   private final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);
   @Override public void draw(Canvas canvas){
    canvas.save();canvas.translate(getBounds().left,getBounds().top);canvas.scale(getBounds().width()/24f,getBounds().height()/24f);
    p.setColor(WHITE);p.setStyle(Paint.Style.STROKE);p.setStrokeWidth(1.7f);p.setStrokeCap(Paint.Cap.ROUND);p.setStrokeJoin(Paint.Join.ROUND);
    if(kind==1){canvas.drawCircle(12,12,4,p);for(int i=0;i<8;i++){double a=i*Math.PI/4;canvas.drawLine(12+7*(float)Math.cos(a),12+7*(float)Math.sin(a),12+10*(float)Math.cos(a),12+10*(float)Math.sin(a),p);}}
    else if(kind==2){Path path=new Path();path.moveTo(12,2);path.cubicTo(5,2,2,7,2,12);path.cubicTo(2,18,7,22,12,22);path.cubicTo(16,22,16,19,15,17);path.cubicTo(14,15,16,14,18,14);path.cubicTo(22,14,23,10,20,6);path.cubicTo(18,3,15,2,12,2);canvas.drawPath(path,p);p.setStyle(Paint.Style.FILL);for(float[] dot:new float[][]{{7,9},{12,6},{17,8},{6,14}})canvas.drawCircle(dot[0],dot[1],1.4f,p);}
    else{for(int i=0;i<3;i++){float y=5+7*i,x=i==1?16:8;canvas.drawLine(3,y,x-3,y,p);canvas.drawLine(x+3,y,21,y,p);canvas.drawCircle(x,y,3,p);}}
    canvas.restore();
   }
   @Override public void setAlpha(int a){p.setAlpha(a);}
   @Override public void setColorFilter(ColorFilter f){p.setColorFilter(f);}
   @Override public int getOpacity(){return PixelFormat.TRANSLUCENT;}
  };
  glyph.setBounds(0,0,size,size);b.setCompoundDrawables(glyph,null,null,null);b.setCompoundDrawablePadding(dp(6));b.setPadding(dp(10),dp(2),dp(10),dp(2));b.setTextSize(13);return b;
 }
 private LinearLayout row(){LinearLayout l=new LinearLayout(this);l.setGravity(Gravity.CENTER_VERTICAL);return l;}
 private LinearLayout column(){LinearLayout l=new LinearLayout(this);l.setOrientation(LinearLayout.VERTICAL);return l;}
 private void add(LinearLayout l,View v){LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.setMargins(0,dp(4),0,dp(4));l.addView(v,p);}
 private void cell(LinearLayout l,View v){LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(0,dp(48),1);p.setMargins(dp(4),dp(3),dp(4),dp(3));l.addView(v,p);}
 private void addTight(LinearLayout l,View v){LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.setMargins(0,dp(1),0,dp(1));l.addView(v,p);}
 private EditText field(String hint){EditText e=new EditText(this);e.setSingleLine(true);e.setHint(hint);e.setTextColor(WHITE);e.setHintTextColor(0xff9aaabd);return e;}
 private void report(String text){ui.post(()->{if(!isDestroyed())notifyMessage(text,RED);});}
 private void run(Job job){run(job,null);}
 private void run(Job job,String success){if(connecting||connectedCamera<0)return;final long g=generation;network.execute(()->{ViscaClient c=client;if(g!=generation||c==null)return;try{job.run(c);if(success!=null)ui.post(()->{if(g==generation)notifyMessage(success,0xff23794b);});}catch(Exception e){if(g==generation)report("VISCA • "+e.getMessage());}});}
 private void command(int... p){if(!(p.length>=5&&p[2]==4&&p[3]==7&&p[4]==0)&&protectedCamera())return;if(p.length>=5&&((p[2]==4&&p[3]==7&&p[4]!=0)||(p[2]==6&&p[3]==4)))clearActivePreset();run(c->c.command(p),p.length>=5&&p[2]==6&&p[3]==4?"HOME • commande acceptée":null);}
 private String cameraSource(int slot){return getPreferences(MODE_PRIVATE).getString("ndi"+slot,"");}
 private void saveCameraSource(int slot,String source){if(source==null||source.trim().isEmpty())return;String value=source.trim();if(value.equals(streamNames[slot]))return;streamNames[slot]=value;getPreferences(MODE_PRIVATE).edit().putString("ndi"+slot,value).apply();if(multiview!=null)syncMultiview();if(slot==connectedCamera)refreshStreamControls();}
 private void setOverlays(int slot,int flags){overlayFlags[slot]=flags;if(multiview!=null)multiview.setOverlays(slot,cameraAddress(slot),flags);}
 private void syncMultiview(){
  if(multiview==null)return;
  String[] addresses=new String[8],names=new String[8],ndi=new String[8];
  for(int i=0;i<8;i++){addresses[i]=cameraAddress(i);names[i]=cameraName(i);ndi[i]=cameraSource(i);}
  multiview.configure(addresses,names,ndi,selectedCamera);for(int i=0;i<8;i++){multiview.setOverlays(i,addresses[i],overlayFlags[i]);multiview.setTelemetry(i,addresses[i],cameraTelemetry[i]);multiview.setExpectedObsHd(i,addresses[i],getPreferences(MODE_PRIVATE).getBoolean("obs_hd"+i,true));}syncPtzHud();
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
  if(target==null){boolean wasActive=multiview!=null;closeHdmi();if(wasActive)notifyMessage("HDMI • écran déconnecté",0xffb66a16);if(hdmiStatus!=null)hdmiStatus.setText("HDMI : aucun écran • "+hdmiQuality()+" ▾");return;}
  if(multiview!=null&&multiview.isShowing()&&multiview.getDisplay().getDisplayId()==target.getDisplayId()){syncMultiview();return;}
  closeHdmi();
  try{
   android.net.wifi.WifiManager wifi=(android.net.wifi.WifiManager)getApplicationContext().getSystemService(WIFI_SERVICE);
   if(wifi!=null){ndiMulticast=wifi.createMulticastLock("SoundLivePTZ-NDI");ndiMulticast.setReferenceCounted(false);ndiMulticast.acquire();}
   multiview=new Multiview(this,target,multiviewHigh(),relayHost());syncMultiview();multiview.show();refreshOpticsDebug();
   if(hdmiStatus!=null)hdmiStatus.setText("HDMI : multiview "+hdmiQuality()+" ▾");notifyMessage("HDMI • multiview actif",0xff23794b);
  }catch(RuntimeException e){closeHdmi();if(hdmiStatus!=null)hdmiStatus.setText("HDMI : erreur");notifyMessage("HDMI • "+e.getMessage(),RED);}
 }
 private String cameraAddress(int slot){return getPreferences(MODE_PRIVATE).getString("ip"+slot,"");}
 private String cameraName(int slot){return getPreferences(MODE_PRIVATE).getString("name"+slot,"Caméra "+(slot+1));}
 private void refreshCameraButtons(){
  for(int i=0;i<8;i++){Button b=cameraButtons[i];if(b==null)continue;String address=cameraAddress(i);
   boolean active=i==selectedCamera&&cameraOnline[i],busy=i==selectedCamera&&connecting;
   boolean offline=!cameraOnline[i]&&cameraMisses[i]>=2;
   String label=busy?"Connexion…":address.isEmpty()?"+ Configurer":offline?"Hors connexion":active?"● Active":cameraOnline[i]?"Disponible":"Vérification…";
   int color=busy?0xffb66a16:address.isEmpty()?0xff434b57:offline?RED:active?0xfffacc15:cameraOnline[i]?0xff2563b8:0xff434b57;
   String agentLabel=agentStates[i]==1?"Agent connecté":agentStates[i]==2?"Agent hors ligne":agentStates[i]==3?"Agent en attente":agentStates[i]==0?"Agent désactivé":"Agent inconnu";
   String base=cameraName(i)+"\n"+label+"\n"+agentLabel;
   int[] t=cameraTelemetry[i];String extra="";
   if(t!=null&&cameraOnline[i]){
    String battery=t[1]>=0&&t[1]<=100?t[1]+"%":"—";
    String thermal=t[2]==1?String.format(java.util.Locale.FRANCE,"%.1f°",t[3]/10.0):t[2]==2&&t[3]>=0&&t[3]<4?new String[]{"Normal","Tiède","Chaud","Critique"}[t[3]]:"—";
    String time=t[4]>=0?String.format(java.util.Locale.ROOT,"%02d:%02d:%02d",t[4]/3600,(t[4]/60)%60,t[4]%60):"—";
    extra="\nNDI "+(t[0]>=0?t[0]:"—")+" (total)\n"+battery+" · "+thermal+"\n"+time;
   }
   android.text.SpannableString caption=new android.text.SpannableString(base+extra);
   caption.setSpan(new android.text.style.ForegroundColorSpan(agentStates[i]==1?0xff86efac:agentStates[i]==2?0xfffecaca:agentStates[i]==3?0xfffed7aa:0xffd1d5db),base.length()-agentLabel.length(),base.length(),0);b.setText(caption);
   b.setBackground(shape(color,12));b.setTextColor(active&&!busy&&!offline?0xff151b25:WHITE);
   b.setContentDescription(cameraName(i)+" • "+label);
  }
 }
 private void editCamera(int slot){
  LinearLayout fields=column();fields.setPadding(dp(20),dp(8),dp(20),dp(8));
  EditText name=field("Nom de la caméra"),address=field("Adresse IPv4"),ndiName=field("Nom NDI exact (facultatif)");ndiName.setText(cameraSource(slot));name.setText(cameraName(slot));address.setText(cameraAddress(slot));address.setInputType(android.text.InputType.TYPE_CLASS_PHONE);add(fields,name);add(fields,address);add(fields,ndiName);
  CheckBox obsHd=new CheckBox(this);obsHd.setText("Estimer 1 client OBS en HD");obsHd.setTextColor(WHITE);obsHd.setChecked(getPreferences(MODE_PRIVATE).getBoolean("obs_hd"+slot,true));add(fields,obsHd);
  add(fields,label("Une connexion NDI supplémentaire peut être comptée comme OBS HD. Les autres restent non classées.",12));
  AlertDialog.Builder builder=new AlertDialog.Builder(this).setTitle("Configurer caméra "+(slot+1)).setView(fields).setNegativeButton("Annuler",null).setPositiveButton("Enregistrer",null);
  if(!cameraAddress(slot).isEmpty())builder.setNeutralButton("Supprimer",(dialog,which)->new AlertDialog.Builder(this).setTitle("Supprimer "+cameraName(slot)+" ?").setMessage("La caméra sera retirée du PTZ et du multiview. Sa diffusion NDI et ses presets sur la caméra seront conservés.").setNegativeButton("Annuler",null).setPositiveButton("Supprimer",(x,y)->removeCamera(slot)).show());
  AlertDialog d=builder.create();
  d.setOnShowListener(v->d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(w->{
   String ip=address.getText().toString().trim(),n=name.getText().toString().trim();
   if(!ip.matches("[0-9]{1,3}(\\.[0-9]{1,3}){3}")){address.setError("Adresse IPv4 requise");return;}
   String[] parts=ip.split("\\.");for(String p:parts)if(Integer.parseInt(p)>255){address.setError("Adresse IPv4 invalide");return;}
   int first=Integer.parseInt(parts[0]),second=Integer.parseInt(parts[1]);if(!(first==10||first==172&&second>=16&&second<=31||first==192&&second==168)){address.setError("Adresse privée requise");return;}
   getPreferences(MODE_PRIVATE).edit().putString("ip"+slot,ip).putString("name"+slot,n.isEmpty()?"Caméra "+(slot+1):n).putString("ndi"+slot,ndiName.getText().toString().trim()).putBoolean("obs_hd"+slot,obsHd.isChecked()).apply();resetCameraProbe(slot);d.dismiss();connect(slot);
  }));d.show();
 }
 private void removeCamera(int slot){
  String name=cameraName(slot);
  if(slot==selectedCamera||slot==connectedCamera){
   resetZoomControl();stopFocusRepeat();ui.removeCallbacks(repeat);directionX=directionY=0;
   ++generation;hdFocusAt=0;setMotorTravel(null);selectedCamera=-1;connectedCamera=-1;connecting=false;streamBusy=false;setOcrState(-1);if(joystick!=null)joystick.cancelGesture();motionLocked=false;focusMode=0;focusBusy=false;
   lastPreset=-1;pendingPreset=-1;cameraPresetCount=8;savedPresetMask=knownPresetMask=presetErrorMask=0;
   if(absoluteDialog!=null)absoluteDialog.dismiss();
   network.execute(()->{ViscaClient old=client;client=null;if(old!=null){try{old.drive(0,0,1,1);}catch(Exception ignored){}try{old.command(0x81,1,4,7,0,255);}catch(Exception ignored){}old.close();}});
  }
  getPreferences(MODE_PRIVATE).edit().remove("ip"+slot).remove("name"+slot).remove("ndi"+slot).remove("obs_hd"+slot).apply();
  streamNames[slot]="";resetCameraProbe(slot);
  refreshAirLock();refreshCameraButtons();refreshConnectionStatus();refreshStreamControls();refreshFocus();refreshPresets();syncMultiview();
  notifyMessage(name+" • supprimée",0xff23794b);
 }
 private void refreshStreamControls(){
  if(streamButton==null)return;int cam=connectedCamera;boolean enabled=cam>=0&&!connecting&&cameraOnline[cam]&&!streamBusy;int state=cam>=0?streamStates[cam]:-1;
  streamButton.setEnabled(enabled&&state>=0);streamButton.setText(streamBusy?"COMMANDE EN COURS…":state==1?"ARRÊTER LA DIFFUSION":state==0?"DÉMARRER LA DIFFUSION":"ÉTAT INDISPONIBLE");streamButton.setBackground(shape(state==0?0xff167d57:RED,12));
  if(streamStatus!=null){String source=cam<0?"":(streamNames[cam]==null||streamNames[cam].isEmpty()?cameraSource(cam):streamNames[cam]);streamStatus.setText(cam<0?"Sélectionne une caméra":"Source NDI : "+(source.isEmpty()?"Nom non communiqué":source)+" · "+(state==1?"en diffusion":state==0?"à l’arrêt":"état non confirmé"));}
  if(streamRenameButton!=null)streamRenameButton.setEnabled(cam>=0&&!connecting&&!streamBusy&&cameraOnline[cam]);
  if(ocrButton!=null){
   boolean online=cam>=0&&!connecting&&cameraOnline[cam];
   ocrButton.setEnabled(online&&!streamBusy);
   int activity=online?ocrActivity:-1;
   String label=activity==1?"ACTIF":activity==2?"RECHERCHE":activity==3?"NON DÉTECTÉ":online&&ocrState==0?"DÉSACTIVÉ":online&&ocrState==1?"ACTIVÉ":"ÉTAT INCONNU";
   ocrButton.setText("OCR\n"+label);
   ocrButton.setBackground(shape(activity==1?0xff23794b:activity==2?0xffb66a14:activity==3?RED:online&&ocrState==0?0xff344256:online&&ocrState==1?0xff23794b:BLUE,12));
   ocrButton.setContentDescription("Reconnaissance OCR • "+label);
  }
 }
 private void toggleStream(){
  if(connectedCamera<0||connecting||streamBusy||!cameraOnline[connectedCamera])return;final int cam=connectedCamera;final long g=generation;streamBusy=true;refreshStreamControls();
  network.execute(()->{String error=null,source="";int next=-1;try{ViscaClient c=client;if(g!=generation||c==null)throw new java.io.IOException("Caméra déconnectée");int current=c.streamingState();if(current<0)throw new java.io.IOException("État NDI inconnu");c.setStreaming(current==0);next=c.streamingState();if(next!=(current==0?1:0))throw new java.io.IOException("Changement d'état non confirmé");source=c.streamName();}catch(Exception e){error=e.getMessage()==null?"Commande refusée":e.getMessage();}
   final int result=next;final String actual=source,failure=error;ui.post(()->{if(g!=generation||isDestroyed())return;streamBusy=false;if(failure==null){streamStates[cam]=result;saveCameraSource(cam,actual);notifyMessage(cameraName(cam)+(result==1?" • diffusion démarrée":" • diffusion arrêtée"),0xff23794b);}else notifyMessage("Diffusion • "+failure,RED);refreshStreamControls();});
  });
 }
 private static final String[] OPTION_RES={"720p","1080p","1440p","4K"},OPTION_FPS={"25 FPS","30 FPS","50 FPS","60 FPS"};
 private Switch optionSwitch(LinearLayout box,String title,boolean value){Switch sw=new Switch(this);sw.setText(title);sw.setTextColor(WHITE);sw.setTypeface(null,Typeface.BOLD);sw.setChecked(value);add(box,sw);return sw;}
 private Spinner optionSpinner(LinearLayout box,String title,String[] names,int selected){
  add(box,label(title,14));Spinner sp=new Spinner(this,Spinner.MODE_DROPDOWN);ArrayAdapter<String> adapter=new ArrayAdapter<>(this,android.R.layout.simple_spinner_item,names);adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);sp.setAdapter(adapter);sp.setSelection(selected);add(box,sp);return sp;
 }
 private void openScoreboard(){
  int cam=connectedCamera;if(cam<0||connecting||!cameraOnline[cam]){notifyMessage("Sélectionne une caméra connectée",RED);return;}
  if(!NdiReceiver.AVAILABLE){notifyMessage("Aperçu NDI indisponible",RED);return;}
  String source=streamNames[cam]==null||streamNames[cam].isEmpty()?cameraSource(cam):streamNames[cam];
  final long g=generation;
  new ScoreboardDialog(this,cameraAddress(cam),source,multiviewHigh(),relayHost(),value->{if(g==generation&&cam==connectedCamera)setOcrState(value);}).show();
 }
 private void openCameraOptions(){
  if(connectedCamera<0||connecting||streamBusy||!cameraOnline[connectedCamera])return;
  final int cam=connectedCamera;final long g=generation;streamBusy=true;refreshStreamControls();
  network.execute(()->{
   int[] settings=null;String error=null;int live=-1;
   try{ViscaClient c=client;if(g!=generation||c==null)throw new java.io.IOException("Caméra déconnectée");live=c.streamingState();settings=java.util.Arrays.copyOf(c.cameraOptionsWithOverlays(),14);settings[12]=-1;settings[13]=-1;
    try{settings[13]=c.screenState();}catch(java.io.IOException ignored){}
    try{settings[12]=c.scoreboardEnabled();}catch(java.io.IOException ignored){}}
   catch(Exception e){error=e.getMessage();}
   final int[] values=settings;final String failure=error;final int state=live;
   ui.post(()->{if(g!=generation||isDestroyed()||!foreground)return;streamBusy=false;refreshStreamControls();if(values==null){notifyMessage("Options indisponibles • mets à jour la caméra"+(failure==null?"":" • "+failure),RED);return;}streamStates[cam]=state;setOverlays(cam,values[1]|(values[11]==1?2:0));refreshStreamControls();setOcrState(values[12]);showCameraOptions(cam,g,values,state);});
  });
 }
 private void showCameraOptions(int cam,long g,int[] old,int state){
  ScrollView scroll=new ScrollView(this);LinearLayout box=column();box.setPadding(dp(18),dp(10),dp(18),dp(10));box.setBackgroundColor(PANEL);scroll.addView(box);
  Button rename=button("Renommer le flux NDI",BLUE,()->{});rename.setEnabled(state==0);add(box,rename);
  Button screenPower=button("",BLUE,()->{});add(box,screenPower);
  Switch mic=optionSwitch(box,"SON • Microphone NDI",old[0]==1),grid=optionSwitch(box,"GRILLE",old[1]==1);
   Switch histogram=optionSwitch(box,"HISTOGRAMME",old[11]==1);histogram.setEnabled(old[11]>=0);
  Switch ocr=optionSwitch(box,old[12]<0?"RECONNAISSANCE OCR • indisponible":"RECONNAISSANCE OCR",old[12]==1);ocr.setEnabled(old[12]>=0);
  int mask=(old[7]<<12)|(old[8]<<8)|(old[9]<<4)|old[10];
  java.util.ArrayList<Integer> resolutions=new java.util.ArrayList<>();java.util.ArrayList<String> resolutionLabels=new java.util.ArrayList<>();
  for(int h=0;h<4;h++)if(((mask>>(4*h))&15)!=0||h==old[2]){resolutions.add(h);resolutionLabels.add(OPTION_RES[h]);}
  Spinner res=optionSpinner(box,"RÉSOLUTION",resolutionLabels.toArray(new String[0]),Math.max(0,resolutions.indexOf(old[2])));
  add(box,label("FPS",14));Spinner fps=new Spinner(this,Spinner.MODE_DROPDOWN);add(box,fps);
  java.util.ArrayList<Integer> rates=new java.util.ArrayList<>();
  Runnable refreshRates=()->{int i=res.getSelectedItemPosition();if(i<0||i>=resolutions.size())return;int h=resolutions.get(i);int selected=rates.isEmpty()?old[3]:rates.get(Math.max(0,Math.min(rates.size()-1,fps.getSelectedItemPosition())));rates.clear();java.util.ArrayList<String> labels=new java.util.ArrayList<>();for(int f=0;f<4;f++)if((mask&(1<<(h*4+f)))!=0||h==old[2]&&f==old[3]){rates.add(f);labels.add(OPTION_FPS[f]);}ArrayAdapter<String> adapter=new ArrayAdapter<>(this,android.R.layout.simple_spinner_item,labels);adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);fps.setAdapter(adapter);fps.setSelection(Math.max(0,rates.indexOf(selected)));};
  refreshRates.run();res.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener(){public void onNothingSelected(AdapterView<?> p){}public void onItemSelected(AdapterView<?> p,View v,int i,long id){refreshRates.run();}});
  Spinner orientation=optionSpinner(box,"ORIENTATION",new String[]{"Auto","Portrait","Paysage"},old[4]);
  Spinner facing=optionSpinner(box,"CAMÉRA",new String[]{"Arrière","Avant"},old[5]);
  Switch agent=optionSwitch(box,"AGENT",old[6]==1);
  boolean onAir=cameraTally[cam]==3;res.setEnabled(!onAir);fps.setEnabled(!onAir);orientation.setEnabled(!onAir);facing.setEnabled(!onAir);
  AlertDialog dialog=new AlertDialog.Builder(this,android.R.style.Theme_Material_Dialog_Alert).setTitle("OPTIONS CAMÉRA").setView(scroll).setNegativeButton("Fermer",null).setPositiveButton("Appliquer",null).create();
  // Read back the live state, including a double tap directly on the camera.
  final class ScreenPower implements Runnable {
   int actual=old[13],revision=0;boolean busy=false,polling=false;
   final String address=cameraAddress(cam);
   boolean active(){return g==generation&&cam==connectedCamera&&foreground&&!isDestroyed()&&dialog.isShowing();}
   void render(){
    screenPower.setText(busy?"ÉCRAN • en cours…":actual==1?"Rallumer l’écran":actual==0?"Éteindre l’écran":"ÉCRAN • indisponible");
    screenPower.setEnabled(!busy&&actual>=0);screenPower.setAlpha(!busy&&actual>=0?1f:0.55f);
    screenPower.setBackground(shape(actual==1?0xff23794b:BLUE,12));
   }
   void request(boolean change){
    if(!active()||busy||(!change&&polling))return;
    final boolean blank=actual==0;if(change&&actual<0)return;
    if(change){busy=true;revision++;render();}else polling=true;
    final int rev=revision;
    cameraProbes.execute(()->{
     int value=-1;String error=null;
     try(ViscaClient peer=ViscaClient.scoreboardPeer(address)){value=change?peer.setScreenBlanked(blank):peer.screenState();}catch(Exception e){error=e.getMessage();}
     final int result=value;final String failure=error;
     ui.post(()->{if(change)busy=false;else polling=false;if(!active()||rev!=revision)return;actual=result;render();
      if(change&&result<0)Toast.makeText(MainActivity.this,"Écran : "+(failure==null?"commande non confirmée":failure),Toast.LENGTH_SHORT).show();
     });
    });
   }
   @Override public void run(){if(!active())return;request(false);ui.postDelayed(this,1500);}
  }
  ScreenPower power=new ScreenPower();power.render();
  screenPower.setOnClickListener(v->power.request(true));
  dialog.setOnDismissListener(v->ui.removeCallbacks(power));
  rename.setOnClickListener(v->{dialog.dismiss();if(g==generation)renameStream();});
  dialog.setOnShowListener(v->dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(w->{
   if(g!=generation||streamBusy){dialog.dismiss();return;}
   int hi=res.getSelectedItemPosition(),fi=fps.getSelectedItemPosition();if(hi<0||hi>=resolutions.size()||fi<0||fi>=rates.size())return;
   int[] wanted={mic.isChecked()?1:0,grid.isChecked()?1:0,resolutions.get(hi),rates.get(fi),orientation.getSelectedItemPosition(),facing.getSelectedItemPosition(),agent.isChecked()?1:0,0,0,0,0,old[11]<0?-1:histogram.isChecked()?1:0,old[12]<0?-1:ocr.isChecked()?1:0};
   dialog.dismiss();applyCameraOptions(cam,g,old,wanted);
  }));dialog.show();ui.postDelayed(power,1500);
 }
 private void applyCameraOptions(int cam,long g,int[] old,int[] wanted){
  if(g!=generation||streamBusy)return;streamBusy=true;refreshStreamControls();
  network.execute(()->{
   java.util.ArrayList<String> failed=new java.util.ArrayList<>();ViscaClient c=client;
   int[][] commands={{1,0},{2,1},{5,5},{3,2},{4,4},{6,6},{7,11}};String[] names={"","Son","Grille","Résolution/FPS","Orientation","Caméra","Agent","Histogramme"};
   for(int[] cmd:commands){if(g!=generation||c==null)return;int id=cmd[0],idx=cmd[1];if(id==3?old[2]==wanted[2]&&old[3]==wanted[3]&&old[5]==wanted[5]:old[idx]==wanted[idx])continue;
    try{c.setCameraOption(id,wanted[idx],id==3?wanted[3]:-1);}catch(Exception e){failed.add(names[id]);}
   }
   int ocrActual=old[12];
   if(g!=generation||c==null)return;
   if(wanted[12]>=0&&wanted[12]!=old[12]){
    try{ocrActual=c.setScoreboardEnabled(wanted[12]==1);}
    catch(Exception e){failed.add("OCR"+(e.getMessage()==null?"":" ("+e.getMessage()+")"));ocrActual=-1;try{ocrActual=c.scoreboardEnabled();}catch(Exception ignored){}}
   }else if(wanted[12]>=0){
    // If the operator changed OCR locally while Options was open, do not overwrite it.
    try{ocrActual=c.scoreboardEnabled();}catch(Exception ignored){ocrActual=-1;}
   }
   final int confirmedOcr=ocrActual;
   int[] actual=null;try{actual=c.cameraOptionsWithOverlays();}catch(Exception ignored){}
   final int[] confirmed=actual;
   if(actual!=null){for(int[] cmd:commands){int id=cmd[0],idx=cmd[1];if((actual[idx]!=wanted[idx]||id==3&&actual[3]!=wanted[3])&&!failed.contains(names[id]))failed.add(names[id]);}}
   final String failure=String.join(", ",failed);
   ui.post(()->{if(g!=generation||isDestroyed())return;streamBusy=false;if(confirmed!=null)setOverlays(cam,confirmed[1]|(confirmed[11]==1?2:0));setOcrState(confirmedOcr);if(confirmed==null)notifyMessage("Options envoyées • lecture de confirmation impossible"+(failure.isEmpty()?"":" • "+failure),RED);else if(failure.isEmpty())notifyMessage("Réglages caméra confirmés",0xff23794b);else notifyMessage("Options non confirmées : "+failure,RED);});
  });
 }
 private void renameStream(){
  if(connectedCamera<0||connecting||streamBusy)return;
  final int cam=connectedCamera;final long g=generation;
  if(streamStates[cam]==1){notifyMessage("Arrête la diffusion avant de renommer le flux NDI",RED);return;}
  streamBusy=true;refreshStreamControls();notifyMessage("Lecture du nom NDI depuis la caméra…",0xffb66a16);
  network.execute(()->{
   String current="",error=null;
   try{ViscaClient c=client;if(g!=generation||c==null)throw new java.io.IOException("Caméra déconnectée");if(c.streamingState()!=0)throw new java.io.IOException("La diffusion doit être arrêtée");current=c.streamName();}
   catch(Exception e){error=e.getMessage()==null?"Lecture du nom impossible":e.getMessage();}
   final String actual=current,problem=error;
   ui.post(()->{if(g!=generation||isDestroyed())return;streamBusy=false;if(problem!=null){notifyMessage("Lecture du nom NDI • "+problem,RED);refreshStreamControls();return;}saveCameraSource(cam,actual);showRenameStreamDialog(cam,g,actual);});
  });
 }
 private void showRenameStreamDialog(int cam,long g,String current){
  EditText input=field("Nom de la source NDI");input.setText(current);
  new AlertDialog.Builder(this).setTitle("Renommer la source NDI").setView(input).setNegativeButton("Annuler",null).setPositiveButton("Enregistrer",(d,w)->{
   String requested=input.getText().toString().trim();if(requested.isEmpty()||requested.getBytes(java.nio.charset.StandardCharsets.UTF_8).length>64){notifyMessage("Nom requis (64 octets UTF-8 maximum)",RED);return;}
   streamBusy=true;refreshStreamControls();network.execute(()->{
    String actual="",error=null;
    try{ViscaClient c=client;if(g!=generation||c==null)throw new java.io.IOException("Caméra déconnectée");if(c.streamingState()!=0)throw new java.io.IOException("La diffusion doit être arrêtée");c.renameStream(requested);actual=c.streamName();if(!actual.equals(requested))throw new java.io.IOException("La caméra confirme un autre nom : "+actual);}
    catch(Exception e){error=e.getMessage()==null?"Renommage refusé":e.getMessage();}
    final String confirmed=actual,failure=error;
    ui.post(()->{if(g!=generation||isDestroyed())return;streamBusy=false;if(failure==null){saveCameraSource(cam,confirmed);notifyMessage("Nom NDI confirmé par la caméra : "+confirmed,0xff23794b);}else notifyMessage("Renommage • "+failure,RED);refreshStreamControls();refreshCameraButtons();});
   });
  }).show();
 }
private void selectCamera(int slot){if(cameraAddress(slot).isEmpty())editCamera(slot);else if(slot!=connectedCamera||connecting||!cameraOnline[slot])connect(slot);}
 private void connect(int slot){
  resetZoomControl();
  stopFocusRepeat();
  ui.removeCallbacks(repeat);directionX=directionY=0;
  final long g=++generation;final String address=cameraAddress(slot);
  selectedCamera=slot;connectedCamera=-1;hdZoom="—";hdZoomAt=hdFocusAt=0;hdOpticsFocus=0;pendingPresetRecall=-1;motorTravelFailures=0;setMotorTravel(null);motionLocked=false;connecting=true;streamBusy=false;if(joystick!=null)joystick.cancelGesture();setOcrState(-1);focusMode=0;focusBusy=false;refreshFocus();lastPreset=-1;pendingPreset=-1;cameraPresetCount=8;savedPresetMask=knownPresetMask=presetErrorMask=0;refreshPresets();refreshCameraButtons();syncMultiview();
  refreshConnectionStatus();notifyMessage("Connexion • "+cameraName(slot),0xffb66a16);if(absoluteDialog!=null)absoluteDialog.dismiss();if(motorDebug)motorDebugMessage("Lecture du dock…",WHITE);if(opticsDebug)opticsMessage("Lecture caméra…",WHITE);
  network.execute(()->{
   ViscaClient old=client;client=null;
   if(old!=null){try{old.drive(0,0,1,1);}catch(Exception ignored){}try{old.command(0x81,1,4,7,0,255);}catch(Exception ignored){}old.close();}
   if(g!=generation)return;
   ViscaClient fresh=null;try{fresh=new ViscaClient(address,52381);fresh.reset();if(g!=generation){fresh.close();return;}client=fresh;
    int mask=-1,capacity=8,stream=-1;try{int[] presets=fresh.presetState();mask=presets[0];capacity=presets[1];}catch(java.io.IOException ignored){}try{stream=fresh.streamingState();}catch(java.io.IOException ignored){}String source="";try{source=fresh.streamName();}catch(java.io.IOException ignored){}final String initialSource=source;
    final int initialMask=mask,initialCapacity=capacity,initialStream=stream;
    ui.post(()->{if(g!=generation||isDestroyed())return;cameraPresetCount=initialCapacity;savedPresetMask=initialMask<0?0:initialMask;knownPresetMask=initialMask<0?0:(1<<initialCapacity)-1;streamStates[slot]=initialStream;if(!initialSource.isEmpty())saveCameraSource(slot,initialSource);connectedCamera=slot;connecting=false;cameraOnline[slot]=true;cameraMisses[slot]=0;refreshAirLock();refreshPresets();refreshCameraButtons();refreshConnectionStatus();refreshStreamControls();notifyMessage("Connecté • "+cameraName(slot),0xff23794b);refreshMotorDebug();refreshOpticsDebug();restartOcrPoll();queryFocus();});
   }catch(Exception e){if(fresh!=null)fresh.close();ui.post(()->{if(g!=generation||isDestroyed())return;connectedCamera=-1;connecting=false;cameraOnline[slot]=false;cameraMisses[slot]=2;streamStates[slot]=-1;refreshPresets();refreshCameraButtons();refreshConnectionStatus();refreshStreamControls();notifyMessage("Connexion impossible • "+e.getMessage(),RED);});}
  });
 }
 private int speedPercent(){return speed==null?50:Math.max(1,speed.getProgress());}
 private int ps(){return JoystickAxis.speedLevel(speedPercent(),24);}
 private int ts(){return JoystickAxis.speedLevel(speedPercent(),20);}
 private String speedName(int percent){switch(percent){case 30:return "LENT";case 50:return "MODÉRÉ";case 100:return "RAPIDE";default:return "PERSONNALISÉ";}}
 private void refreshSpeedLabel(){
  if(speedLabel==null||speed==null)return;
  int percent=speedPercent();
  speedLabel.setText(String.format(Locale.FRANCE,"Vitesse : %d%%  •  PAN %.1f°/s  /  TILT %.1f°/s",percent,ps()*60.0/24,ts()*45.0/20));
  if(speedModeButton!=null){speedModeButton.setText(speedName(percent)+" "+percent+"% ▾");speedModeButton.setContentDescription("Vitesse PTZ "+speedName(percent)+" "+percent+" pour cent, choisir");}
 }
 private void saveSpeed(){getPreferences(MODE_PRIVATE).edit().putInt("ptz_speed_percent",speedPercent()).apply();}
 private void showSpeedMenu(){
  PopupMenu menu=new PopupMenu(this,speedModeButton);
  for(int percent:new int[]{30,50,100})menu.getMenu().add(0,percent,percent,speedName(percent)+" "+percent+"%");
  menu.setOnMenuItemClickListener(item->{speed.setProgress(item.getItemId());saveSpeed();refreshSpeedLabel();sendDriveIfChanged();return true;});
  menu.show();
 }
 private int drivePanSpeed(){return joystickAxis.panRate(ps(),ts(),joystickPower,customAxisAngle);}
 private int driveTiltSpeed(){return joystickAxis.tiltRate(ps(),ts(),joystickPower,customAxisAngle);}
 private void sendDriveIfChanged(){
  if(directionX==0&&directionY==0)return;
  if(sentDriveEpoch!=joystickEpoch||sentDriveX!=directionX||sentDriveY!=directionY||sentDriveP!=drivePanSpeed()||sentDriveT!=driveTiltSpeed())sendDrive(directionX,directionY);
 }
 private void sendDrive(int x,int y){
  if(joystickBusy||connecting||connectedCamera<0||motionLocked||(x==0&&y==0))return;
  clearActivePreset();joystickBusy=true;
  final int p=drivePanSpeed(),t=driveTiltSpeed();final long g=generation,epoch=joystickEpoch;
  sentDriveEpoch=epoch;sentDriveX=x;sentDriveY=y;sentDriveP=p;sentDriveT=t;
  network.execute(()->{
   try{ViscaClient c=client;if(c!=null&&g==generation&&epoch==joystickEpoch&&!motionLocked)c.drive(x,y,p,t);}
   catch(Exception e){if(g==generation&&epoch==joystickEpoch)report("Joystick • "+e.getMessage());}
   finally{ui.post(()->{joystickBusy=false;if(!isDestroyed()&&foreground)sendDriveIfChanged();});}
  });
 }
 private void stopJoystick(){ui.removeCallbacks(repeat);directionX=directionY=0;joystickEpoch++;run(c->c.drive(0,0,1,1));}
 private void setDirection(int x,int y){
  if(x==directionX&&y==directionY){sendDriveIfChanged();return;}
  directionX=x;directionY=y;ui.removeCallbacks(repeat);
  if(x==0&&y==0){stopJoystick();return;}
  sendDrive(x,y);ui.postDelayed(repeat,DRIVE_REPEAT_MS);
 }
 private void stopAll(){cancelJoystick();stopZoomControl();}
 private void refreshFocus(){
  if(focusStatus==null)return;
  boolean enabled=connectedCamera>=0&&!connecting&&!focusBusy;
  for(Button b:new Button[]{focusOnce,focusAuto,focusManual})if(b!=null)b.setEnabled(enabled&&focusHeld==0);
  if(focusSlider!=null){focusSlider.setEnabled(connectedCamera>=0&&!connecting&&!motionLocked);focusSlider.invalidate();}
  focusOnce.setBackground(shape(focusMode==1?0xff23794b:focusMode==4?0xffb66a16:BLUE,12));
  focusAuto.setBackground(shape(focusMode==2?0xff23794b:BLUE,12));
  focusManual.setBackground(shape(focusMode==3?0xff23794b:BLUE,12));
  syncPtzHud();
  focusStatus.setText(focusBusy?"Mise au point • commande en cours…":focusMode==1?"AF ponctuel • verrouillé":focusMode==2?"AF continu • actif":focusMode==3?"Mise au point manuelle • active":focusMode==4?"AF ponctuel • recherche…":"Mise au point • état non confirmé");
 }
 private void applyFocusFeedback(int mode){
  int previous=focusMode;focusMode=mode;hdFocusAt=SystemClock.elapsedRealtime();if(previous==mode)return;
  if(mode==1)notifyMessage("AF ponctuel • verrouillé",0xff23794b);
  else if(mode==2)notifyMessage("AF continu • actif",0xff23794b);
  else if(mode==3)notifyMessage("Mise au point manuelle • active",0xff23794b);
  else if(mode==4)notifyMessage("AF ponctuel • recherche…",0xffb66a16);
  else if(previous!=0)notifyMessage("Mise au point • état non confirmé",RED);
 }
 private void queryFocus(){
  if(focusBusy||connecting||connectedCamera<0)return;final long g=generation;final String address=cameraAddress(connectedCamera);focusBusy=true;
  // Read-only focus polling must not queue ahead of a motor command.
  cameraProbes.execute(()->{int mode=0;try(ViscaClient probe=ViscaClient.scoreboardPeer(address)){if(g==generation)mode=probe.focusMode();}catch(Exception ignored){}final int m=mode;
   ui.post(()->{if(g!=generation||isDestroyed())return;focusBusy=false;applyFocusFeedback(m);refreshFocus();});});
 }
 private void stopFocusRepeat(){focusHeld=0;ui.removeCallbacks(focusRepeat);if(focusSlider!=null)focusSlider.reset();refreshFocus();}
 private void requestManualFocus(int direction,int level){
  if(direction!=0&&(connecting||connectedCamera<0||motionLocked))return;
  boolean changed=direction!=focusHeld||level!=focusLevel;focusHeld=direction;focusLevel=level;
  if(!changed)return;ui.removeCallbacks(focusRepeat);if(direction!=0)ui.post(focusRepeat);refreshFocus();
 }
 private final class FocusSlider extends View {
  final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);float position=0;boolean held=false;
  FocusSlider(){super(MainActivity.this);setContentDescription("Netteté manuelle progressive : près à gauche, loin à droite");}
  void reset(){position=0;held=false;invalidate();}
  float left(){return Math.min(dp(26),getWidth()/4f);}
  float right(){return Math.max(left()+1,getWidth()-left());}
  @Override protected void onDraw(Canvas c){
   super.onDraw(c);float l=left(),r=right(),mid=(l+r)/2,y=getHeight()/2f,half=(r-l)/2;
   p.setColor(0xff475970);p.setStrokeWidth(dp(10));p.setStrokeCap(Paint.Cap.ROUND);c.drawLine(l,y,r,y,p);
   p.setColor(isEnabled()?RED:0xff707985);c.drawLine(mid,y,mid+position*half,y,p);
   p.setColor(0xff9aaabd);p.setStrokeWidth(dp(3));c.drawLine(mid,y-dp(15),mid,y+dp(15),p);
   p.setColor(isEnabled()?RED:0xff707985);c.drawCircle(mid+position*half,y,dp(21),p);
   p.setColor(WHITE);p.setTextSize(dp(14));p.setTypeface(Typeface.DEFAULT_BOLD);p.setTextAlign(Paint.Align.CENTER);
   c.drawText("PRÈS",l,y+dp(39),p);c.drawText("LOIN",r,y+dp(39),p);
   c.drawText(position==0?"STOP":(position<0?"PRÈS":"LOIN")+" "+(focusLevel+1)+"/8",mid,y-dp(30),p);
  }
  @Override public boolean onTouchEvent(MotionEvent e){
   switch(e.getActionMasked()){
    case MotionEvent.ACTION_DOWN:
     if(!isEnabled()||connecting||connectedCamera<0||protectedCamera())return true;held=true;getParent().requestDisallowInterceptTouchEvent(true);
    case MotionEvent.ACTION_MOVE:
     if(!held)return true;float l=left(),r=right();position=Math.max(-1,Math.min(1,2*(e.getX()-l)/(r-l)-1));
     if(Math.abs(position)<=.12f)position=0;
     int level=Math.max(0,Math.min(7,(int)((Math.abs(position)-.12f)/.88f*8)));
     requestManualFocus(position==0?0:position<0?3:2,level);invalidate();return true;
    case MotionEvent.ACTION_UP:case MotionEvent.ACTION_CANCEL:
     reset();requestManualFocus(0,0);getParent().requestDisallowInterceptTouchEvent(false);return true;
    default:return true;
   }
  }
 }
 private void focusCommand(int... p){
  if(connecting||connectedCamera<0||focusBusy||protectedCamera())return;final long g=generation;focusBusy=true;refreshFocus();
  network.execute(()->{String error=null;int mode=0;try{if(g!=generation||client==null)return;if(motionLocked||(p.length>=6&&p[2]==4&&p[3]==8&&focusHeld!=p[4])){mode=client.focusMode();}else{client.command(p);mode=client.focusMode();}}catch(Exception e){error=e.getMessage();}
   final String failure=error;final int m=mode;
   ui.post(()->{if(g!=generation||isDestroyed())return;focusBusy=false;if(failure==null)applyFocusFeedback(m);else focusMode=m;refreshFocus();if(failure!=null){stopFocusRepeat();notifyMessage("AF • "+failure,RED);}});});
 }
 private ZoomSlider zoomSlider;
 private volatile int zoomDemand=0;
 private boolean zoomInFlight=false;
 private int zoomLastSent=0;
 private long zoomLastAt=0;
 private final Runnable zoomRepeat=new Runnable(){public void run(){if(zoomDemand!=0){dispatchZoom();ui.postDelayed(this,200);}}};
 private void dispatchZoom(){
  if(zoomInFlight||connecting||connectedCamera<0)return;
  final int value=zoomDemand;
  if(value!=0&&motionLocked)return;
  if(value==zoomLastSent&&(value==0||SystemClock.elapsedRealtime()-zoomLastAt<350))return;
  final long g=generation;zoomInFlight=true;zoomLastSent=value;zoomLastAt=SystemClock.elapsedRealtime();
  network.execute(()->{try{ViscaClient c=client;if(g==generation&&c!=null&&(value==0||(!motionLocked&&zoomDemand==value)))c.command(0x81,1,4,7,value,255);}
   catch(Exception e){if(g==generation)report("Zoom • "+e.getMessage());}
   finally{ui.post(()->{zoomInFlight=false;if(g!=generation){zoomLastSent=0;}if(zoomDemand!=zoomLastSent)dispatchZoom();});}});
 }
 private void requestZoom(int value){
  if(value!=0&&(connecting||connectedCamera<0||motionLocked))return;
  if(value!=0)clearActivePreset();
  if(zoomDemand==value)return;
  zoomDemand=value;ui.removeCallbacks(zoomRepeat);dispatchZoom();if(value!=0)ui.postDelayed(zoomRepeat,200);
 }
 private void resetZoomControl(){
  ui.removeCallbacks(zoomRepeat);zoomDemand=0;zoomLastSent=0;
  if(zoomSlider!=null)zoomSlider.reset();
 }
 private void stopZoomControl(){resetZoomControl();run(c->c.command(0x81,1,4,7,0,255));}
 private final class ZoomSlider extends View {
  final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);float position=0;boolean held=false;
  ZoomSlider(){super(MainActivity.this);setContentDescription("Zoom progressif, retour au centre pour arrêter");}
  void reset(){position=0;held=false;invalidate();}
  float left(){return Math.min(dp(26),getWidth()/4f);}
  float right(){return Math.max(left()+1,getWidth()-left());}
  @Override protected void onDraw(Canvas c){
   super.onDraw(c);float l=left(),r=right(),mid=(l+r)/2,y=getHeight()/2f,half=(r-l)/2;
   p.setColor(0xff475970);p.setStrokeWidth(dp(10));p.setStrokeCap(Paint.Cap.ROUND);c.drawLine(l,y,r,y,p);
   p.setColor(0xffb72834);c.drawLine(mid,y,mid+position*half,y,p);
   p.setColor(0xff9aaabd);p.setStrokeWidth(dp(3));c.drawLine(mid,y-dp(15),mid,y+dp(15),p);
   p.setColor(0xffb72834);c.drawCircle(mid+position*half,y,dp(21),p);
   p.setColor(WHITE);p.setTextSize(dp(20));p.setTypeface(Typeface.DEFAULT_BOLD);p.setTextAlign(Paint.Align.CENTER);
   c.drawText("−",l,y+dp(39),p);c.drawText("+",r,y+dp(39),p);
   p.setTextSize(dp(14));c.drawText(position==0?"STOP":(position>0?"+":"−")+Math.min(8,1+(int)((Math.abs(position)-.12f)/.88f*8)),mid,y-dp(30),p);
  }
  @Override public boolean onTouchEvent(MotionEvent e){
   switch(e.getActionMasked()){
    case MotionEvent.ACTION_DOWN:
     if(connecting||connectedCamera<0||protectedCamera())return true;held=true;getParent().requestDisallowInterceptTouchEvent(true);
    case MotionEvent.ACTION_MOVE:
     if(!held)return true;float l=left(),r=right();position=Math.max(-1,Math.min(1,2*(e.getX()-l)/(r-l)-1));
     if(Math.abs(position)<=.12f)position=0;
     int level=Math.max(0,Math.min(7,(int)((Math.abs(position)-.12f)/.88f*8)));
     requestZoom(position==0?0:(position>0?0x20:0x30)+level);invalidate();return true;
    case MotionEvent.ACTION_UP:case MotionEvent.ACTION_CANCEL:
     reset();requestZoom(0);getParent().requestDisallowInterceptTouchEvent(false);return true;
    default:return true;
   }
  }
 }
 private void homeAction(boolean save){
  final int cam=connectedCamera;
  if(cam<0||connecting||!cameraOnline[cam]){notifyMessage("Sélectionne une caméra disponible",RED);return;}
  if(!save&&protectedCamera())return;
  if(pendingPreset>=0||directionX!=0||directionY!=0){notifyMessage("HOME • termine le déplacement en cours",RED);return;}
  final long g=generation;
  final String key="home_position_"+cameraAddress(cam);
  final android.content.SharedPreferences prefs=getPreferences(MODE_PRIVATE);
  final int requestedSpeed=speedPercent();
  if(save){
   notifyMessage("HOME • enregistrement de la position…",0xffb66a16);
   run(c->{
    int[] pos=c.position();
    if(pos[0]< -90*16||pos[0]>90*16||pos[1]<0||pos[1]>60*16)throw new java.io.IOException("Position HOME hors limites");
    if(g!=generation)return;
    if(!prefs.edit().putInt(key+"_pan",pos[0]).putInt(key+"_tilt",pos[1]).putInt(key+"_speed_percent",requestedSpeed).commit())throw new java.io.IOException("Enregistrement HOME impossible");
    final String message=String.format(Locale.FRANCE,"HOME enregistré • PAN %.1f° • TILT %.1f° • Vitesse %d%%",pos[0]/16.0,pos[1]/16.0,requestedSpeed);
    ui.post(()->{if(g==generation)notifyMessage(message,0xff23794b);});
   });
  }else{
   clearActivePreset();
   run(c->{
    if(motionLocked)throw new java.io.IOException("Caméra protégée • verrouillage antenne");
    String message="HOME • commande acceptée";
    if(prefs.contains(key+"_pan")&&prefs.contains(key+"_tilt")){
     int pan=prefs.getInt(key+"_pan",0),tilt=prefs.getInt(key+"_tilt",0);
     if(pan< -90*16||pan>90*16||tilt<0||tilt>60*16)throw new java.io.IOException("Position HOME hors limites • réenregistre-la");
     int recallSpeed=positionSpeed(key,requestedSpeed);
     c.absolute(pan,tilt,JoystickAxis.speedLevel(recallSpeed,24),JoystickAxis.speedLevel(recallSpeed,20));
     message+=" • "+recallSpeed+"%";
    }else c.command(0x81,1,6,4,255);
    final String confirmed=message;ui.post(()->{if(g==generation)notifyMessage(confirmed,0xff23794b);});
   });
  }
 }
 private void showAbsolutePosition(){
  if(connectedCamera<0||connecting||!cameraOnline[connectedCamera]){notifyMessage("Sélectionne une caméra disponible",RED);return;}
  final long g=generation;
  LinearLayout box=column();box.setPadding(dp(18),dp(10),dp(18),dp(10));box.setBackgroundColor(PANEL);
  LinearLayout coords=row();EditText pan=field("PAN °"),tilt=field("Ouverture °");
  for(EditText e:new EditText[]{pan,tilt}){e.setInputType(android.text.InputType.TYPE_CLASS_NUMBER|android.text.InputType.TYPE_NUMBER_FLAG_SIGNED|android.text.InputType.TYPE_NUMBER_FLAG_DECIMAL);coords.addView(e,new LinearLayout.LayoutParams(0,-2,1));}
  add(box,label("PAN −90° à +90° / TILT 0° bas · 30° horizontal · 60° haut",14));add(box,coords);
  TextView info=label("Angles non lus",12);add(box,info);
  LinearLayout actions=row();
  Runnable read=()->{if(g!=generation)return;run(c->{int[] p=c.position();ui.post(()->{if(g!=generation||absoluteDialog==null||!absoluteDialog.isShowing())return;String text=String.format(Locale.FRANCE,"PAN %.1f° • TILT %.1f° (consignes)",p[0]/16.0,p[1]/16.0);info.setText(text);pan.setText(String.format(Locale.US,"%.1f",p[0]/16.0));tilt.setText(String.format(Locale.US,"%.1f",p[1]/16.0));});});};
  cell(actions,button("Lire position",BLUE,read));
  cell(actions,button("Déplacer",RED,()->{
   if(g!=generation||protectedCamera())return;
   try{double p=Double.parseDouble(pan.getText().toString().replace(',','.')),t=Double.parseDouble(tilt.getText().toString().replace(',','.'));if(!Double.isFinite(p)||!Double.isFinite(t)||p< -90||p>90||t<0||t>60)throw new IllegalArgumentException();int x=(int)Math.round(p*16),y=(int)Math.round(t*16),pSpeed=ps(),tSpeed=ts();clearActivePreset();run(c->c.absolute(x,y,pSpeed,tSpeed),"Position absolue • commande acceptée");}catch(Exception e){notifyMessage("PAN −90° à +90° • TILT 0° à 60°",RED);}
  }));add(box,actions);
  AlertDialog dialog=new AlertDialog.Builder(this,android.R.style.Theme_Material_Dialog_Alert).setTitle("POSITION ABSOLUE").setView(box).setNegativeButton("Fermer",null).create();
  absoluteDialog=dialog;dialog.setOnDismissListener(d->{if(absoluteDialog==dialog)absoluteDialog=null;});dialog.show();read.run();
 }
 private void refreshPresets(){
  boolean enabled=connectedCamera>=0&&!connecting&&pendingPreset<0&&!motionLocked;
  for(int i=0;i<PRESET_COUNT;i++){
   Button b=presetButtons[i];if(b==null)continue;boolean supported=i<cameraPresetCount;
   b.setText(presetName(connectedCamera,i));b.setTextSize(14);b.setEnabled(enabled&&supported);b.setAlpha(enabled&&supported||i==pendingPreset?1f:0.6f);
   b.setBackground(shape(!supported?0xff434b57:i==pendingPreset?0xffb66a16:((presetErrorMask&(1<<i))!=0||(knownPresetMask&(1<<i))==0)?RED:i==lastPreset?0xff23794b:(savedPresetMask&(1<<i))!=0?0xff2563b8:0xff434b57,12));
   b.setContentDescription("Preset "+(i+1)+(!supported?" • nécessite la mise à jour de la caméra":i==pendingPreset?" en cours":(presetErrorMask&(1<<i))!=0?" problème":(knownPresetMask&(1<<i))==0?" état inconnu":i==lastPreset?" actif":(savedPresetMask&(1<<i))!=0?" disponible":" non enregistré"));
   b.setTooltipText(supported?null:"Mets à jour SoundLive Camera pour utiliser P9 à P12.");
  }
  syncPtzHud();
 }
 private String imageTitle(int group){return group==1?"Exposition":group==2?"Balance des blancs":"Traitement image";}
 private String imageName(int id){switch(id){
  case 1:return "Exposition";case 2:return "ISO";case 3:return "Obturation";case 4:return "Verrouillage AE";case 5:return "Compensation EV";
  case 6:return "Balance des blancs";case 7:return "Verrouillage AWB";case 8:return "Anti-scintillement";case 9:return "Réduction du bruit";case 10:return "Netteté";case 11:return "Stabilisation vidéo";default:return "Réglage";
 }}
 private String imageChoice(int id,int value){
  if(id==1)return value==0?"Automatique":"Manuelle";
  if(id==6)return new String[]{"Off","Auto","Incandescent","Fluorescent","Fluorescent chaud","Soleil","Nuageux","Crépuscule","Ombre"}[value];
  if(id==8)return new String[]{"Désactivé","50 Hz","60 Hz","Auto"}[value];
  if(id==9||id==10)return new String[]{"Auto","Désactivé","Rapide","Haute qualité"}[value];
  return value==0?"Désactivé":"Activé";
 }
 private String imageValue(int id,int value,int evStep){
  if(id==3)return String.format(Locale.FRANCE,"1/%.0f s • %.3f ms",1e9/Math.max(1,value),value/1e6);
  if(id==5)return evStep>0?String.format(Locale.FRANCE,"%+.2f EV",value*evStep/1000.0):String.format(Locale.FRANCE,"%+d crans",value);
  return String.valueOf(value);
 }
 private int sliderValue(int[] d,int pos){if(d[0]==3)return (int)Math.round(d[1]*Math.pow(d[2]/(double)Math.max(1,d[1]),pos/1000.0));return (int)Math.round(d[1]+(d[2]-(double)d[1])*pos/1000.0);}
 private int sliderPosition(int[] d){if(d[2]==d[1])return 0;if(d[0]==3&&d[1]>0)return (int)Math.round(1000*Math.log(d[3]/(double)d[1])/Math.log(d[2]/(double)d[1]));return (int)Math.round(1000*(d[3]-(double)d[1])/(d[2]-(double)d[1]));}
 private boolean imageMenuBusy=false;
 private void openImageMenu(int group){
  if(connecting||connectedCamera<0||!cameraOnline[connectedCamera]){notifyMessage("Sélectionne une caméra disponible",RED);return;}
  if(imageMenuBusy)return;imageMenuBusy=true;final long g=generation;final String name=cameraName(connectedCamera);
  notifyMessage(imageTitle(group)+" • lecture…",0xffb66a16);
  network.execute(()->{
   try{ViscaClient c=client;if(c==null||g!=generation)throw new java.io.IOException("Caméra déconnectée");int[][] rows=c.imageSettings(group);
    ui.post(()->{imageMenuBusy=false;if(g!=generation||isDestroyed()||!foreground)return;hideToast.run();showImageDialog(group,name,g,rows);});
   }catch(Exception e){ui.post(()->{imageMenuBusy=false;if(g==generation)notifyMessage("Réglages image • "+e.getMessage(),RED);});}
  });
 }
 private void showImageDialog(int group,String name,long g,int[][] rows){
  if(rows.length==0){notifyMessage("Aucun réglage compatible sur cet objectif",0xffb66a16);return;}
  ScrollView scroll=new ScrollView(this);LinearLayout fields=column();fields.setPadding(dp(18),dp(10),dp(18),dp(10));fields.setBackgroundColor(PANEL);scroll.addView(fields);
  ImageLiveChanges values=new ImageLiveChanges();
  java.util.HashMap<Integer,View> widgets=new java.util.HashMap<>();
  TextView applyStatus=label("Application automatique des réglages",13);add(fields,applyStatus);
  int step=0;for(int[] d:rows)if(d[0]==12)step=d[3];final int evStep=step;
  Runnable dependencies=()->{
   for(int id:new int[]{2,3,4,5,7}){View w=widgets.get(id);if(w!=null){boolean enabled=values.enabled(id);w.setEnabled(enabled);w.setAlpha(enabled?1f:.45f);}}
  };
  // Envoi immédiat des choix et cadence limitée pendant le glissement.
  // Une seule requête VISCA à la fois; la dernière position est toujours conservée.
  class LiveSession {
   boolean scheduled,sending,closed,failed;
   final Runnable sendTask=()->{scheduled=false;send();};
   void status(String message,int color){applyStatus.setText(message);applyStatus.setTextColor(color);}
   boolean active(){return g==generation&&!isDestroyed()&&foreground;}
   void changed(int id,int value,boolean immediate){
    if(closed||!active()||!values.change(id,value))return;
    dependencies.run();failed=false;schedule(immediate);
   }
   void schedule(boolean immediate){
    if(!active()||sending||failed)return;
    if(immediate){ui.removeCallbacks(sendTask);scheduled=false;send();}
    else if(!scheduled){scheduled=true;ui.postDelayed(sendTask,120);}
   }
   void send(){
    if(!active()||sending||failed)return;
    final int[][] pairs=values.pending();if(pairs.length==0)return;
    if(motionLocked){failure("Caméra protégée • verrouillage antenne");return;}
    sending=true;imageMenuBusy=true;status("Application en cours…",0xffe6a14a);
    network.execute(()->{
     try{ViscaClient c=client;if(g!=generation||c==null||!foreground)throw new java.io.IOException("Caméra déconnectée");
      if(motionLocked)throw new java.io.IOException("Caméra protégée • verrouillage antenne");
      c.imageSet(group,pairs);
      ui.post(()->{sending=false;imageMenuBusy=false;if(!active())return;values.confirm(pairs);
       if(values.pending().length>0)schedule(closed);
       else{status("Réglages appliqués",0xff56ce87);if(closed)notifyMessage(imageTitle(group)+" • réglages appliqués",0xff23794b);}
      });
     }catch(Exception e){ui.post(()->{sending=false;imageMenuBusy=false;if(active())failure(e.getMessage());});}
    });
   }
   void failure(String message){failed=true;status("Application non confirmée : "+message,0xfffc8c95);if(closed)notifyMessage(imageTitle(group)+" • "+message,RED);}
   void close(){closed=true;if(failed){notifyMessage(applyStatus.getText().toString(),RED);return;}schedule(true);}
  }
  LiveSession live=new LiveSession();
  for(int[] d:rows){final int id=d[0];if(id<1||id>11||d[1]>d[2])continue;values.add(id,d[3]);
   if(d[4]!=-1){
    add(fields,label(imageName(id),15));java.util.ArrayList<Integer> options=new java.util.ArrayList<>();java.util.ArrayList<String> labels=new java.util.ArrayList<>();
    int max=id==6?8:id==8||id==9||id==10?3:1;
    for(int v=0;v<=max;v++)if((d[4]&(1<<v))!=0){options.add(v);labels.add(imageChoice(id,v));}
    if(options.isEmpty()){values.remove(id);continue;}
    Spinner selector=new Spinner(this,Spinner.MODE_DROPDOWN);android.widget.ArrayAdapter<String> adapter=new android.widget.ArrayAdapter<String>(this,android.R.layout.simple_spinner_item,labels){
     @Override public View getView(int p,View old,android.view.ViewGroup parent){View v=super.getView(p,old,parent);if(v instanceof TextView)((TextView)v).setTextColor(WHITE);return v;}
    };adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);selector.setAdapter(adapter);final int initialIndex=Math.max(0,options.indexOf(d[3]));selector.setSelection(initialIndex);selector.setBackgroundTintList(android.content.res.ColorStateList.valueOf(WHITE));widgets.put(id,selector);add(fields,selector);
    selector.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener(){boolean initial=true;public void onNothingSelected(AdapterView<?> p){}public void onItemSelected(AdapterView<?> p,View v,int i,long item){if(initial){initial=false;if(i==initialIndex)return;}if(selector.isEnabled())live.changed(id,options.get(i),true);}});
   }else{
    TextView readout=label(imageName(id)+" : "+imageValue(id,d[3],evStep),15);add(fields,readout);
    SeekBar bar=new SeekBar(this);bar.setMax(id==5?Math.max(1,d[2]-d[1]):1000);bar.setProgress(id==5?d[3]-d[1]:sliderPosition(d));widgets.put(id,bar);add(fields,bar);
    bar.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){public void onStartTrackingTouch(SeekBar b){}public void onStopTrackingTouch(SeekBar b){live.schedule(true);}public void onProgressChanged(SeekBar b,int v,boolean user){if(!user||!b.isEnabled())return;int n=id==5?d[1]+v:sliderValue(d,v);n=Math.max(d[1],Math.min(d[2],n));readout.setText(imageName(id)+" : "+imageValue(id,n,evStep));live.changed(id,n,false);}});
   }
  }
  dependencies.run();
  AlertDialog dialog=new AlertDialog.Builder(this,android.R.style.Theme_Material_Dialog_Alert).setTitle(imageTitle(group)+" • "+name).setView(scroll).setNegativeButton("Fermer",null).create();
  dialog.setOnDismissListener(d->live.close());dialog.show();
 }
 private void clearActivePreset(){if(lastPreset>=0){lastPreset=-1;refreshPresets();}}
 private void presetMenu(int slot){
  if(connectedCamera<0||connecting||pendingPreset>=0||slot<0||slot>=cameraPresetCount)return;
  final long g=generation;
  new AlertDialog.Builder(this).setTitle("Preset "+(slot+1)+" • "+cameraName(connectedCamera))
   .setItems(new String[]{"Enregistrer la position actuelle","Renommer","Voir position et aperçu","Modifier la vitesse mémorisée","Effacer le preset"},(d,w)->{
    if(g!=generation)return;
    if(w==0)choosePresetOptions(slot);
    else if(w==1)renamePreset(slot);else if(w==2)showPresetDetails(slot);else if(w==3)editPresetSpeed(slot);else new AlertDialog.Builder(this).setTitle("Effacer le preset "+(slot+1)+" ?").setNegativeButton("Annuler",null).setPositiveButton("Effacer",(x,y)->{if(g==generation)memory(0,slot);}).show();
   }).setNegativeButton("Annuler",null).show();
 }
 private String presetOptionsLabel(int mask){
  if(mask<0)return "Ancien preset • options non renseignées";
  if(mask==0)return "Aucun paramètre mémorisé";
  java.util.ArrayList<String> values=new java.util.ArrayList<>();
  if((mask&1)!=0)values.add("PAN/TILT");if((mask&2)!=0)values.add("Zoom");if((mask&4)!=0)values.add("Mise au point");if((mask&8)!=0)values.add("Vitesse");return String.join(" • ",values);
 }
 private void choosePresetOptions(int slot){
  if(connectedCamera<0||connecting||pendingPreset>=0||protectedCamera())return;
  final int cam=connectedCamera;final long g=generation;final String address=cameraAddress(cam);
  notifyMessage("Lecture des options du preset…",BLUE);
  cameraProbes.execute(()->{
   int[] values=null;try(ViscaClient peer=ViscaClient.scoreboardPeer(address)){values=peer.presetOptions(slot);}catch(Exception ignored){}
   final int[] options=values;
   ui.post(()->{
    if(g!=generation||cam!=connectedCamera||!foreground||isDestroyed()||pendingPreset>=0)return;
    if(options==null){new AlertDialog.Builder(this).setTitle("Sauvegarde classique").setMessage("La sauvegarde sélective et la mise au point nécessitent la dernière version de SoundLive Camera. Tu peux conserver la sauvegarde classique pour cette caméra.").setNegativeButton("Annuler",null).setPositiveButton("Enregistrer classique",(d,w)->{if(g==generation)memory(1,slot);}).show();return;}
    LinearLayout box=column();box.setPadding(dp(18),dp(10),dp(18),dp(10));box.setBackgroundColor(PANEL);
    add(box,label("Choisis ce que le preset doit mémoriser. Les options décochées ne seront pas modifiées au rappel.",14));
    int caps=options[0],stored=options[1],selected=stored==0?caps:stored&caps;
    if(options[3]==1&&(stored&1)!=0&&positionSpeed(presetKey(cam,slot),-1)>0)selected|=caps&8;
    String[] labels={"Position PAN / TILT","Zoom","Mise au point (distance actuelle, rappel en manuel)","Vitesse de déplacement ("+speedPercent()+"%)"};
    CheckBox[] checks=new CheckBox[4];for(int i=0;i<4;i++){int bit=1<<i;CheckBox check=new CheckBox(this);check.setText(labels[i]);check.setTextColor(WHITE);check.setTextSize(15);check.setEnabled((caps&bit)!=0);check.setChecked((selected&bit)!=0);checks[i]=check;add(box,check);}
    checks[3].setEnabled(checks[0].isChecked()&&(caps&8)!=0);
    checks[0].setOnCheckedChangeListener((v,checked)->{if(!checked)checks[3].setChecked(false);checks[3].setEnabled(checked&&(caps&8)!=0);});
    if(!checks[0].isChecked())checks[3].setChecked(false);
    AlertDialog dialog=new AlertDialog.Builder(this).setTitle("Enregistrer • "+presetName(cam,slot)).setView(box).setNegativeButton("Annuler",null).setPositiveButton("Enregistrer",null).create();
    dialog.setOnShowListener(v->dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(w->{
     if(g!=generation||cam!=connectedCamera){dialog.dismiss();return;}
     int mask=0;for(int i=0;i<4;i++)if(checks[i].isChecked()&&checks[i].isEnabled())mask|=1<<i;
     if((mask&7)==0){notifyMessage("Coche au moins une position, le zoom ou la mise au point",RED);return;}
     dialog.dismiss();memory(1,slot,mask);
    }));dialog.show();
   });
  });
 }
 private void memory(int op,int slot){memory(op,slot,0);}
 private void memory(int op,int slot,int selectedMask){
  if(connecting||connectedCamera<0||pendingPreset>=0||protectedCamera()||slot<0||slot>=cameraPresetCount)return;
  stopZoomControl();final int cam=connectedCamera;final String meta=presetKey(cam,slot);final int currentSpeed=speedPercent(),presetPercent=op==2?positionSpeed(meta,currentSpeed):currentSpeed;final long g=generation;pendingPreset=slot;pendingPresetRecall=op==2?slot:-1;refreshPresets();
  if(op==2&&multiview!=null){ui.removeCallbacks(opticsDebugPoll);ui.post(opticsDebugPoll);}
  notifyMessage("Preset "+(slot+1)+" • "+(op==1?"Enregistrement":op==2?"Rappel":"Suppression")+"…",0xffb66a16);
  network.execute(()->{
   if(g!=generation)return;ViscaClient c=client;
   String error=null;String angles=null;boolean acceptedSpeed=true;int optionsMask=selectedMask;int recalledSpeed=presetPercent;
   try{
    if(c==null||motionLocked)throw new java.io.IOException("Caméra indisponible ou protégée");
    if(op==1&&selectedMask==0){
     c.command(0x81,1,4,0x3f,1,slot,255);getPreferences(MODE_PRIVATE).edit().remove(meta+"_options").putInt(meta+"_speed_percent",presetPercent).apply();
     try{int[] pos=c.position();angles=String.format(Locale.FRANCE,"PAN %.1f° • TILT %.1f° (consignes)",pos[0]/16.0,pos[1]/16.0);}catch(Exception ignored){angles="Angles indisponibles (zoom seul)";}
     optionsMask=-1;
    }else if(op==1){
     int speed=(selectedMask&8)!=0?presetPercent:0;
     c.savePresetOptions(slot,selectedMask,speed);
     int[] actual=c.presetOptions(slot);if(actual[1]!=selectedMask||actual[2]!=speed||actual[3]!=3)throw new java.io.IOException("Sauvegarde non confirmée");
     android.content.SharedPreferences.Editor edit=getPreferences(MODE_PRIVATE).edit().putInt(meta+"_options",actual[1]);
     if(speed>0)edit.putInt(meta+"_speed_percent",speed);else edit.remove(meta+"_speed_percent");edit.apply();
     if((actual[1]&1)!=0)try{int[] pos=c.position();angles=String.format(Locale.FRANCE,"PAN %.1f° • TILT %.1f° (consignes)",pos[0]/16.0,pos[1]/16.0);}catch(Exception ignored){angles="PAN/TILT mémorisés";}
     else angles="PAN/TILT non mémorisés";
    }else if(op==2){
     int chosen=presetPercent;
     try{int[] remote=c.presetOptions(slot);optionsMask=remote[1];if(remote[2]>0)chosen=remote[2];else if(remote[3]==3)chosen=currentSpeed;
      if(remote[3]==3){android.content.SharedPreferences.Editor e=getPreferences(MODE_PRIVATE).edit().putInt(meta+"_options",remote[1]);if(remote[2]>0)e.putInt(meta+"_speed_percent",remote[2]);else e.remove(meta+"_speed_percent");e.apply();}}catch(java.io.IOException ignored){}
     recalledSpeed=chosen;
     if(optionsMask==0||(optionsMask&1)!=0)try{c.presetSpeed(JoystickAxis.speedLevel(chosen,24),JoystickAxis.speedLevel(chosen,20));}catch(java.io.IOException unsupported){acceptedSpeed=false;}
     c.recallPreset(slot);
    }else{c.command(0x81,1,4,0x3f,0,slot,255);getPreferences(MODE_PRIVATE).edit().remove(meta+"_speed_percent").remove(meta+"_options").apply();}
   }catch(Exception e){error=e.getMessage()==null?"Commande refusée":e.getMessage();}
   final String failure=error;final String storedAngles=angles;final boolean confirmedSpeed=acceptedSpeed;final int finalOptions=optionsMask,finalSpeed=recalledSpeed;
   ui.post(()->{if(g!=generation||isDestroyed())return;pendingPreset=-1;pendingPresetRecall=-1;
    if(failure==null){if(op==1){getPreferences(MODE_PRIVATE).edit().putString(meta+"_position_plateau",storedAngles).remove(meta+"_position").apply();deleteFile(meta+".jpg");savePresetPreview(cam,slot);}else if(op==0){getPreferences(MODE_PRIVATE).edit().remove(meta+"_position_plateau").remove(meta+"_position").remove(meta+"_name").apply();deleteFile(meta+".jpg");}presetErrorMask&=~(1<<slot);knownPresetMask|=1<<slot;if(op==0){savedPresetMask&=~(1<<slot);if(lastPreset==slot)lastPreset=-1;if(lastCalledPresets[cam]==slot)lastCalledPresets[cam]=-1;}else{savedPresetMask|=1<<slot;if(op==2){lastPreset=slot;lastCalledPresets[cam]=slot;lastCalledAddresses[cam]=cameraAddress(cam);}else if(lastPreset==slot)lastPreset=-1;}
     notifyMessage("Preset "+(slot+1)+" • "+(op==1?"Enregistré • "+(finalOptions<0?"classique • "+presetPercent+"%":presetOptionsLabel(finalOptions)):op==2?"Rappelé"+((finalOptions&1)!=0||finalOptions==0?" • "+(confirmedSpeed?finalSpeed+"%":"vitesse par défaut caméra"):""):"Effacé"),op==2&&!confirmedSpeed?0xffb66a16:0xff23794b);
    }else{presetErrorMask|=1<<slot;if(lastPreset==slot)lastPreset=-1;notifyMessage("Preset "+(slot+1)+" • "+failure,RED);}
    refreshPresets();
   });
  });
 }
 @Override public void onCreate(Bundle state){super.onCreate(state);getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);getWindow().setStatusBarColor(BG);getWindow().setNavigationBarColor(BG);
  LinearLayout root=column();root.setPadding(dp(16),dp(8),dp(16),dp(8));root.setBackgroundColor(BG);
  LinearLayout header=row();TextView title=label("SoundLive  |  PTZ",25);title.setTypeface(null,Typeface.BOLD);header.addView(title,new LinearLayout.LayoutParams(0,-2,1));LinearLayout connectionInfo=column();connectionInfo.setGravity(Gravity.RIGHT);status=label("Hors connexion",14);status.setGravity(Gravity.RIGHT);connectionInfo.addView(status);hdmiStatus=label("HDMI : aucun écran • "+hdmiQuality()+" ▾",12);hdmiStatus.setGravity(Gravity.RIGHT);hdmiStatus.setOnClickListener(v->selectMultiviewQuality());hdmiStatus.setContentDescription("Origine vidéo et qualité du PTZ");connectionInfo.addView(hdmiStatus);header.addView(connectionInfo);fullscreen=getPreferences(MODE_PRIVATE).getBoolean("fullscreen",false);fullscreenButton=button("Plein écran",BLUE,()->{fullscreen=!fullscreen;getPreferences(MODE_PRIVATE).edit().putBoolean("fullscreen",fullscreen).apply();applyFullscreen();});fullscreenButton.setTextSize(12);LinearLayout.LayoutParams fullLp=new LinearLayout.LayoutParams(-2,dp(42));fullLp.leftMargin=dp(10);header.addView(fullscreenButton,fullLp);add(root,header);
  LinearLayout shortcuts=row();for(int i=0;i<8;i++){final int slot=i;Button b=button("",BLUE,()->selectCamera(slot));b.setTextSize(12);b.setMaxLines(6);b.setMinWidth(0);b.setMinimumWidth(0);b.setPadding(dp(3),dp(2),dp(3),dp(2));b.setOnLongClickListener(v->{editCamera(slot);return true;});cameraButtons[i]=b;LinearLayout.LayoutParams cp=new LinearLayout.LayoutParams(0,dp(118),1);cp.setMargins(dp(3),0,dp(3),0);shortcuts.addView(b,cp);}add(root,shortcuts);refreshCameraButtons();
  ScrollView scroll=new ScrollView(this);scroll.setFillViewport(true);root.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));LinearLayout body=row();body.setGravity(Gravity.TOP);scroll.addView(body);
  LinearLayout left=column(),right=column();for(LinearLayout p:new LinearLayout[]{left,right}){p.setBackground(shape(PANEL,16));p.setPadding(dp(12),dp(8),dp(12),dp(8));LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,LinearLayout.LayoutParams.MATCH_PARENT,1);lp.setMargins(dp(5),dp(4),dp(5),dp(4));body.addView(p,lp);}
  // Both control columns meet at the bottom, even when the right-hand settings are taller.
  left.setGravity(Gravity.BOTTOM|Gravity.START);
  add(right,label("DIFFUSION CAMÉRA",19));
  LinearLayout streamRow=row();
  streamButton=button("ÉTAT INDISPONIBLE",RED,this::toggleStream);
  ocrButton=button("RECONNAISSANCE\nOCR",BLUE,this::openScoreboard);
  streamRenameButton=button("Options",BLUE,this::openCameraOptions);
  Button[] streamControls={streamButton,ocrButton,streamRenameButton};float[] streamWeights={2.2f,2f,1.15f};
  for(int i=0;i<streamControls.length;i++){
   Button b=streamControls[i];b.setMinWidth(0);b.setMinimumWidth(0);b.setPadding(dp(3),dp(2),dp(3),dp(2));b.setMaxLines(2);
   b.setAutoSizeTextTypeUniformWithConfiguration(9,12,1,android.util.TypedValue.COMPLEX_UNIT_SP);
   LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,dp(52),streamWeights[i]);lp.setMargins(dp(3),dp(3),dp(3),dp(3));streamRow.addView(b,lp);
  }
  add(right,streamRow);streamStatus=label("Sélectionne une caméra",12);add(right,streamStatus);refreshStreamControls();
  airLock=getPreferences(MODE_PRIVATE).getBoolean("air_lock",true);
  customAxisAngle=getPreferences(MODE_PRIVATE).getFloat("ptz_custom_axis",JoystickAxis.DEFAULT_ANGLE);if(!JoystickAxis.validAngle(customAxisAngle))customAxisAngle=JoystickAxis.DEFAULT_ANGLE;
  add(left,label("ESP32 / MOTEURS",19));
  dockStateText=label("ESP32 • sélectionne une caméra",14);add(left,dockStateText);
  LinearLayout dockActions=row();reconnectDockButton=button("Reconnecter ESP32",BLUE,()->requestDockRecovery(1));armDockButton=button("Réarmer les moteurs",BLUE,()->requestDockRecovery(2));cell(dockActions,reconnectDockButton);cell(dockActions,armDockButton);add(left,dockActions);renderDockIdle();
  add(left,label("PAN / TILT",19));
  LinearLayout modes=row();
  speedModeButton=button("MODÉRÉ 50% ▾",0xff2563b8,this::showSpeedMenu);speedModeButton.setTextSize(12);speedModeButton.setMinWidth(0);speedModeButton.setMinimumWidth(0);speedModeButton.setPadding(dp(3),dp(2),dp(3),dp(2));speedModeButton.setMaxLines(2);cell(modes,speedModeButton);
  Button home=button("HOME",0xff2563b8,()->homeAction(false));home.setLongClickable(true);
  // Prevent a parent ScrollView from intercepting a held finger.
  home.setOnTouchListener((v,e)->{int a=e.getActionMasked();if(a==MotionEvent.ACTION_DOWN)v.getParent().requestDisallowInterceptTouchEvent(true);else if(a==MotionEvent.ACTION_UP||a==MotionEvent.ACTION_CANCEL)v.getParent().requestDisallowInterceptTouchEvent(false);return false;});
  home.setOnLongClickListener(v->{homeAction(true);return true;});
  home.setContentDescription("HOME • appui court : rappeler la position • appui long : enregistrer la position");cell(modes,home);
  cell(modes,button("Position absolue",BLUE,this::showAbsolutePosition));add(left,modes);
  speedLabel=label("",15);speedLabel.setTypeface(null,Typeface.BOLD);add(left,speedLabel);
  int oldSpeed=getPreferences(MODE_PRIVATE).getBoolean("slow_mode",false)?30:Math.round(getPreferences(MODE_PRIVATE).getInt("ptz_speed",12)*100f/24);
  speed=new SeekBar(this);speed.setMin(1);speed.setMax(100);speed.setProgress(Math.max(1,Math.min(100,getPreferences(MODE_PRIVATE).getInt("ptz_speed_percent",oldSpeed))));
  // Larger speed track and thumb, without changing its range or listeners.
  GradientDrawable speedTrack=shape(0xff475970,5),speedFill=shape(0xff2563b8,5);
  android.graphics.drawable.ClipDrawable speedProgress=new android.graphics.drawable.ClipDrawable(speedFill,Gravity.LEFT,android.graphics.drawable.ClipDrawable.HORIZONTAL);
  android.graphics.drawable.LayerDrawable speedLayers=new android.graphics.drawable.LayerDrawable(new android.graphics.drawable.Drawable[]{speedTrack,speedProgress});
  speedLayers.setId(0,android.R.id.background);speedLayers.setId(1,android.R.id.progress);
  for(int i=0;i<2;i++){speedLayers.setLayerHeight(i,dp(10));speedLayers.setLayerGravity(i,Gravity.FILL_HORIZONTAL|Gravity.CENTER_VERTICAL);}
  speed.setProgressDrawable(speedLayers);
  GradientDrawable speedThumb=new GradientDrawable();speedThumb.setShape(GradientDrawable.OVAL);speedThumb.setSize(dp(36),dp(36));speedThumb.setColor(0xff60a5fa);speed.setThumb(speedThumb);
  speed.setPadding(dp(20),dp(6),dp(20),dp(6));
  speed.setContentDescription("Vitesse de déplacement PAN / TILT");refreshSpeedLabel();
  speed.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){
   public void onStartTrackingTouch(SeekBar s){}
   public void onStopTrackingTouch(SeekBar s){saveSpeed();}
   public void onProgressChanged(SeekBar s,int v,boolean user){refreshSpeedLabel();if(user){saveSpeed();sendDriveIfChanged();}}
  });LinearLayout.LayoutParams speedLp=new LinearLayout.LayoutParams(-1,dp(60));speedLp.setMargins(0,dp(4),0,dp(4));left.addView(speed,speedLp);
  LinearLayout axisRow=row();
  for(JoystickAxis axis:JoystickAxis.values()){
   Button b=button(axis.label,BLUE,()->{if(axis==JoystickAxis.CUSTOM)showCustomAxisDialog();else selectJoystickAxis(axis);});b.setTextSize(axis==JoystickAxis.CUSTOM?12:15);b.setMinWidth(0);b.setMinimumWidth(0);b.setPadding(dp(2),0,dp(2),0);axisButtons[axis.ordinal()]=b;cell(axisRow,b);
  }
  add(left,axisRow);
  LinearLayout joyRow=row();joystick=new Joystick();joyRow.addView(joystick,new LinearLayout.LayoutParams(0,dp(340),1));refreshAxisButtons();
  LinearLayout safety=column();safety.setGravity(Gravity.CENTER_VERTICAL);safety.setPadding(dp(6),0,0,0);
  lockButton=button("Protection antenne",BLUE,()->{airLock=!airLock;getPreferences(MODE_PRIVATE).edit().putBoolean("air_lock",airLock).apply();refreshAirLock();});  lockButton.setTextSize(12);lockButton.setMinWidth(0);lockButton.setMinimumWidth(0);lockButton.setPadding(dp(4),dp(2),dp(4),dp(2));
  safety.addView(lockButton,new LinearLayout.LayoutParams(-1,dp(64)));
  Button stopButton=button("STOP",RED,()->{resetZoomControl();ui.removeCallbacks(repeat);directionX=directionY=0;joystickEpoch++;if(joystick!=null)joystick.cancelGesture();stopFocusRepeat();run(c->{c.drive(0,0,1,1);c.command(0x81,1,4,7,0,255);},"STOP • commandes acceptées");});LinearLayout.LayoutParams stopLp=new LinearLayout.LayoutParams(-1,dp(56));stopLp.topMargin=dp(8);safety.addView(stopButton,stopLp);
  motorDebugButton=button("DEBUG\nMOTEURS",BLUE,()->{motorDebug=!motorDebug;refreshMotorDebug();});motorDebugButton.setTextSize(11);motorDebugButton.setPadding(dp(3),dp(2),dp(3),dp(2));LinearLayout.LayoutParams debugLp=new LinearLayout.LayoutParams(-1,dp(40));debugLp.topMargin=dp(6);safety.addView(motorDebugButton,debugLp);
  joyRow.addView(safety,new LinearLayout.LayoutParams(dp(132),dp(252)));add(left,joyRow);refreshAirLock();
  motorDebugText=label("Lecture du dock…",12);motorDebugText.setTypeface(Typeface.MONOSPACE);motorDebugText.setPadding(dp(8),dp(8),dp(8),dp(8));motorDebugText.setBackground(shape(BG,10));motorDebugText.setVisibility(View.GONE);add(left,motorDebugText);

  add(right,label("RÉGLAGES IMAGE",19));LinearLayout imageMenus=row();cell(imageMenus,imageMenuButton("Exposition",1,()->openImageMenu(1)));cell(imageMenus,imageMenuButton("Balance blancs",2,()->openImageMenu(2)));cell(imageMenus,imageMenuButton("Image",3,()->openImageMenu(3)));add(right,imageMenus);
  // Keep the right-hand controls together at the bottom of the longer column.
  // Both panels have MATCH_PARENT height inside the horizontal scroll content,
  // so this spacer absorbs only the height difference, not another scroll area.
  View controlSpacer=new View(this);controlSpacer.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
  right.addView(controlSpacer,new LinearLayout.LayoutParams(-1,0,1));
  LinearLayout opticsControls=column();
  addTight(opticsControls,label("POSITIONS MÉMORISÉES",19));
  for(int line=0;line<PRESET_COUNT/4;line++){LinearLayout pr=row();for(int i=0;i<4;i++){final int slot=line*4+i;Button b=button("P"+(slot+1),BLUE,()->memory(2,slot));b.setTextSize(20);b.setOnLongClickListener(v->{presetMenu(slot);return true;});presetButtons[slot]=b;cell(pr,b);}addTight(opticsControls,pr);}refreshPresets();
  // Inline the section label with the AF buttons to save a full row, keeping
  // the existing touch heights of the buttons and the enlarged focus slider.
  LinearLayout afr=row();TextView focusHeading=label("MISE AU POINT",16);focusHeading.setMaxLines(2);focusHeading.setTypeface(null,Typeface.BOLD);afr.addView(focusHeading,new LinearLayout.LayoutParams(0,-2,1.15f));
  focusOnce=button("AF ponctuel",BLUE,()->focusCommand(0x81,1,4,0x18,1,255));focusAuto=button("AF continu",BLUE,()->focusCommand(0x81,1,4,0x38,2,255));
  for(Button b:new Button[]{focusOnce,focusAuto}){b.setMinWidth(0);b.setMinimumWidth(0);b.setPadding(dp(4),dp(2),dp(4),dp(2));b.setMaxLines(2);b.setAutoSizeTextTypeUniformWithConfiguration(11,14,1,android.util.TypedValue.COMPLEX_UNIT_SP);cell(afr,b);}
  addTight(opticsControls,afr);
  focusManual=button("Manuel",BLUE,()->focusCommand(0x81,1,4,0x38,3,255));
  LinearLayout mfr=row();LinearLayout.LayoutParams manualLp=new LinearLayout.LayoutParams(0,dp(48),1);manualLp.setMargins(dp(4),dp(3),dp(4),dp(3));mfr.addView(focusManual,manualLp);focusSlider=new FocusSlider();mfr.addView(focusSlider,new LinearLayout.LayoutParams(0,dp(100),3));addTight(opticsControls,mfr);
  focusStatus=label("",12);refreshFocus();
  // The zoom label and its debug button share the left side of the slider.
  LinearLayout zoomRow=row(),zoomSide=column();zoomSide.setGravity(Gravity.CENTER);
  TextView zoomHeading=label("ZOOM",18);zoomHeading.setGravity(Gravity.CENTER);zoomSide.addView(zoomHeading,new LinearLayout.LayoutParams(-1,-2));
  opticsDebugButton=button("DEBUG\nZOOM",BLUE,()->{opticsDebug=!opticsDebug;refreshOpticsDebug();});opticsDebugButton.setTextSize(11);opticsDebugButton.setMinWidth(0);opticsDebugButton.setMinimumWidth(0);opticsDebugButton.setPadding(dp(3),dp(2),dp(3),dp(2));
  LinearLayout.LayoutParams opticsDebugLp=new LinearLayout.LayoutParams(-1,dp(44));opticsDebugLp.topMargin=dp(4);zoomSide.addView(opticsDebugButton,opticsDebugLp);
  zoomRow.addView(zoomSide,new LinearLayout.LayoutParams(dp(76),-2));
  zoomSlider=new ZoomSlider();zoomRow.addView(zoomSlider,new LinearLayout.LayoutParams(0,dp(100),1));addTight(opticsControls,zoomRow);
  right.addView(opticsControls,new LinearLayout.LayoutParams(-1,-2));
  opticsDebugText=label("Lecture caméra…",12);opticsDebugText.setTypeface(Typeface.MONOSPACE);opticsDebugText.setPadding(dp(8),dp(8),dp(8),dp(8));opticsDebugText.setBackground(shape(BG,10));opticsDebugText.setVisibility(View.GONE);add(right,opticsDebugText);
  toastHost=new FrameLayout(this);toastHost.addView(root,new FrameLayout.LayoutParams(-1,-1));
  toastView=label("",15);toastView.setTypeface(null,Typeface.BOLD);toastView.setPadding(dp(18),dp(12),dp(18),dp(12));toastView.setMaxWidth(dp(440));toastView.setElevation(dp(8));toastView.setVisibility(View.GONE);toastView.setClickable(false);
  FrameLayout.LayoutParams toastParams=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.RIGHT);toastParams.setMargins(dp(12),dp(64),dp(20),0);toastHost.addView(toastView,toastParams);
  setContentView(toastHost);applyFullscreen();displays=(android.hardware.display.DisplayManager)getSystemService(DISPLAY_SERVICE);if(displays!=null)displays.registerDisplayListener(displayListener,ui);
 }
 private final class Joystick extends View{
  final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);float x=0,y=0;int pointer=-1;
  Joystick(){super(MainActivity.this);setContentDescription("Joystick panoramique et inclinaison");}
  void cancelGesture(){pointer=-1;x=y=0;if(getParent()!=null)getParent().requestDisallowInterceptTouchEvent(false);invalidate();}
  private float outerRadius(){return Math.min(getWidth(),getHeight())*.455f;}
  private float bandWidth(){return Math.min(dp(34),outerRadius()*.29f);}
  private float driveRadius(){return Math.max(1,(outerRadius()-bandWidth()-dp(3))/1.30f);}
  private int travelColor(int percent,boolean blinkOn){
   switch(PtzTravel.zone(percent)){case 1:return 0xff24456b;case 2:return 0xff2563b8;case 3:return 0xffc06a14;case 4:return 0xffc22938;case 5:return blinkOn?0xffef3345:0xff581b27;default:return 0xff344256;}
  }
  private void drawTravel(Canvas c,float cx,float cy,float radius,float width,PtzTravel travel){
   RectF arc=new RectF(cx-radius,cy-radius,cx+radius,cy+radius);
   int[] centers={180,270,0,90};
   boolean blinkOn=(SystemClock.elapsedRealtime()/350)%2==0;
   p.setStrokeWidth(width);p.setStrokeCap(Paint.Cap.ROUND);p.setStyle(Paint.Style.STROKE);
   for(int dir=0;dir<4;dir++){
    int percent=travel==null?-1:travel.percent(dir);
    p.setColor(travelColor(percent,blinkOn));c.drawArc(arc,centers[dir]-29,58,false,p);
   }
   p.setStrokeCap(Paint.Cap.BUTT);p.setStyle(Paint.Style.FILL);p.setTypeface(Typeface.DEFAULT_BOLD);p.setTextAlign(Paint.Align.CENTER);p.setTextSize(Math.min(dp(14),width*.52f));p.setColor(WHITE);
   float textOffset=-(p.ascent()+p.descent())/2;
   for(int dir=0;dir<4;dir++){
    int percent=travel==null?-1:travel.percent(dir);double a=Math.toRadians(centers[dir]);
    c.drawText(percent<0?"—":percent+"%",cx+(float)Math.cos(a)*radius,cy+(float)Math.sin(a)*radius+textOffset,p);
   }
   if(travel!=null&&travel.limit()&&foreground)postInvalidateDelayed(250);
  }
  @Override protected void onDraw(Canvas c){
   super.onDraw(c);float cx=getWidth()/2f,cy=getHeight()/2f,r=driveRadius(),band=bandWidth(),outer=outerRadius();
   PtzTravel travel=currentMotorTravel();
   if(outer>band&&band>0)drawTravel(c,cx,cy,outer-band/2,band,travel);
   p.setStyle(Paint.Style.FILL);p.setColor(0xff151b25);c.drawCircle(cx,cy,r,p);p.setColor(0xff475970);p.setStyle(Paint.Style.STROKE);p.setStrokeWidth(dp(2));c.drawCircle(cx,cy,r,p);
   c.drawLine(cx-r,cy,cx+r,cy,p);c.drawLine(cx,cy-r,cx,cy+r,p);
   if(joystickAxis!=JoystickAxis.FREE){p.setColor(0xff4ade80);p.setStrokeWidth(dp(3));float dx=joystickAxis.axisX(customAxisAngle)*r,dy=joystickAxis.axisY(customAxisAngle)*r;c.drawLine(cx-dx,cy-dy,cx+dx,cy+dy,p);}
   p.setStyle(Paint.Style.FILL);p.setColor(RED);c.drawCircle(cx+x*r,cy+y*r,r*0.30f,p);
  }
  @Override public boolean onTouchEvent(MotionEvent e){
   int a=e.getActionMasked();
   if(a==MotionEvent.ACTION_CANCEL||a==MotionEvent.ACTION_UP||(a==MotionEvent.ACTION_POINTER_UP&&e.getPointerId(e.getActionIndex())==pointer)){
    if(pointer>=0){cancelGesture();stopJoystick();}return true;
   }
   if(a==MotionEvent.ACTION_DOWN){
    if(connecting||connectedCamera<0||protectedCamera())return true;
    pointer=e.getPointerId(e.getActionIndex());getParent().requestDisallowInterceptTouchEvent(true);
   }
   if((a==MotionEvent.ACTION_DOWN||a==MotionEvent.ACTION_MOVE)&&pointer>=0){
    if(connecting||connectedCamera<0||protectedCamera()){cancelJoystick();return true;}
    int index=e.findPointerIndex(pointer);if(index<0){cancelJoystick();return true;}
    float r=driveRadius();if(r<=0)return true;
    JoystickAxis.Motion motion=joystickAxis.project((e.getX(index)-getWidth()/2f)/r,(e.getY(index)-getHeight()/2f)/r,customAxisAngle);
    x=motion.x;y=motion.y;joystickPower=motion.power;setDirection(motion.pan,motion.tilt);invalidate();
   }
   return true;
  }
 }
 @Override protected void onResume(){super.onResume();applyFullscreen();foreground=true;refreshDockRecovery();refreshMotorDebug();refreshOpticsDebug();refreshHdmi();ui.removeCallbacks(focusPoll);ui.post(focusPoll);ui.removeCallbacks(cameraPoll);ui.post(cameraPoll);restartOcrPoll();}
 @Override protected void onPause(){foreground=false;stopDockRecovery();setMotorTravel(null);ui.removeCallbacks(ocrPoll);setOcrState(-1);ui.removeCallbacks(motorDebugPoll);ui.removeCallbacks(opticsDebugPoll);ui.removeCallbacks(hideToast);hideToast.run();stopCameraPoll();stopFocusRepeat();ui.removeCallbacks(focusPoll);closeHdmi();stopAll();super.onPause();}
 @Override protected void onDestroy(){foreground=false;stopDockRecovery();ui.removeCallbacks(ocrPoll);ui.removeCallbacks(motorDebugPoll);ui.removeCallbacks(opticsDebugPoll);ui.removeCallbacks(hideToast);stopCameraPoll();cameraProbes.shutdownNow();stopFocusRepeat();ui.removeCallbacks(focusPoll);closeHdmi();if(displays!=null)displays.unregisterDisplayListener(displayListener);ui.removeCallbacks(repeat);network.execute(()->{if(client!=null)client.close();client=null;});network.shutdown();super.onDestroy();}
}
