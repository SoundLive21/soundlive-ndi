package fr.soundlive.ptz;

import android.app.*;
import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.*;
import android.os.*;
import android.view.*;
import android.widget.*;
import java.util.Arrays;
import java.util.concurrent.*;
import java.util.function.IntConsumer;

/** Dedicated uncropped NDI calibration preview.
 * Coordinates are normalized to the actual video, not the tablet or HDMI display.
 */
final class ScoreboardDialog extends Dialog {
 private static final String[] NAMES={"Score domicile","Score extérieur","Chronomètre","Période","2 min domicile 1","2 min domicile 2","2 min domicile 3","2 min extérieur 1","2 min extérieur 2","2 min extérieur 3"};
 private final String ip,source,relayHost;
 private final boolean receiveHigh;private final IntConsumer onOcrState;
 private final Handler ui=new Handler(Looper.getMainLooper());
 private final ExecutorService io=Executors.newSingleThreadExecutor();
 private byte[] config,saved;private int selected=0;private boolean ready,updating,busy,closed;
 private long receiver;private int videoW,videoH;
 private TextureView video;private Surface previewSurface;private FrameLayout frame;private Regions regions;
 private int perspectiveEdit=0; // 0 zones, 1 board corners, 2 selected zone corners
 private float[] editPoints;
 private Button boardPerspective,zonePerspective,perspectiveReset;
 private float calibrationZoom=1f,zoomCenterX=500f,zoomCenterY=500f;
 private TextView zoomLabel;
 private void resetCalibrationZoom(){calibrationZoom=1f;zoomCenterX=zoomCenterY=500f;refreshCalibrationZoom();}
 private void refreshCalibrationZoom(){
  if(zoomLabel!=null)zoomLabel.setText(String.format(java.util.Locale.FRANCE,"Zoom ×%.1f",calibrationZoom));
  applyVideoTransform();if(regions!=null)regions.invalidate();
 }
 private void zoomAt(float next,float fromX,float fromY,float toX,float toY){
  if(video==null||video.getWidth()<=0||video.getHeight()<=0)return;
  float w=video.getWidth(),h=video.getHeight(),cx=video.getLeft()+w/2,cy=video.getTop()+h/2;
  float anchorX=OcrGeometry.normalized(fromX,zoomCenterX,w,calibrationZoom,cx),anchorY=OcrGeometry.normalized(fromY,zoomCenterY,h,calibrationZoom,cy);
  calibrationZoom=OcrGeometry.clamp(next,1f,5f);
  zoomCenterX=OcrGeometry.zoomCenter(anchorX,toX,w,calibrationZoom,cx);
  zoomCenterY=OcrGeometry.zoomCenter(anchorY,toY,h,calibrationZoom,cy);
  refreshCalibrationZoom();
 }
 private void zoomStep(float scale){if(video==null)return;float x=video.getLeft()+video.getWidth()/2f,y=video.getTop()+video.getHeight()/2f;zoomAt(calibrationZoom*scale,x,y,x,y);}
 private Switch enabled,invert;private Spinner zone,digits,channel,engine;private SeekBar threshold;
 private TextView status,reading,thresholdLabel;private Button save,clear,loadProfile,saveProfile,deleteProfile;
 private static final int BLUE=0xff17679a,TEAL=0xff18766e,GREEN=0xff17784e,RED=0xffb52c42,PURPLE=0xff7443a2,AMBER=0xff9a5d19,GRAY=0xff445266;
 private int[] values={-1,-1,-1,-1,-1,-1,-1,-1,-1,-1};
 private final int[] colors={0xff4ade80,0xff38bdf8,0xfffbbf24,0xffe879f9,0xff4ade80,0xff4ade80,0xff4ade80,0xff38bdf8,0xff38bdf8,0xff38bdf8};
 ScoreboardDialog(Activity context,String ip,String source,boolean receiveHigh,String relayHost,IntConsumer onOcrState){super(context);this.ip=ip;this.source=source;this.relayHost=relayHost;this.receiveHigh=receiveHigh;this.onOcrState=onOcrState;}
 private int dp(float s){return Math.round(s*getContext().getResources().getDisplayMetrics().density);}
 private TextView text(String t){TextView v=new TextView(getContext());v.setText(t);v.setTextColor(Color.WHITE);v.setTextSize(15);return v;}
 private void buttonColor(Button b,int color){
  b.setBackgroundTintList(new ColorStateList(new int[][]{new int[]{-android.R.attr.state_enabled},new int[]{}},new int[]{0xff39424e,color}));
  b.setTextColor(new ColorStateList(new int[][]{new int[]{-android.R.attr.state_enabled},new int[]{}},new int[]{0xffa4aeb9,Color.WHITE}));
 }
 private Button button(String t,int color,Runnable action){Button b=new Button(getContext());b.setText(t);b.setTypeface(null,Typeface.BOLD);buttonColor(b,color);b.setOnClickListener(v->action.run());return b;}
 private Spinner spinner(String[] options){Spinner sp=new Spinner(getContext());ArrayAdapter<String> a=new ArrayAdapter<>(getContext(),android.R.layout.simple_spinner_dropdown_item,options);sp.setAdapter(a);return sp;}
 private LinearLayout row(){LinearLayout r=new LinearLayout(getContext());r.setOrientation(LinearLayout.HORIZONTAL);r.setGravity(Gravity.CENTER_VERTICAL);return r;}
 private int at(){return OcrGeometry.rect(selected);}
 private static int u(byte b){return b&255;}
 private int get(int i,int n){int v=0;for(int j=0;j<n;j++)v=(v<<4)|u(config[i+j]);return v;}
 private void put(int i,int n,int v){for(int j=n-1;j>=0;j--){config[i+j]=(byte)(v&15);v>>=4;}}
 private int orientation(){return videoW==0?0:videoH>videoW?1:2;}
 private boolean boardEnabled(){return OcrGeometry.enabled(config,OcrGeometry.BOARD)&&orientation()!=0&&config[2]==orientation();}
 private boolean correctedView(){return boardEnabled()&&perspectiveEdit!=1;}
 private boolean hasZones(){for(int i=0;i<OcrGeometry.count(config);i++)if(config[OcrGeometry.rect(i)+12]!=0)return true;return false;}
 private void clearZones(){
  Arrays.fill(config,3,71,(byte)0);
  if(config.length>=OcrGeometry.V2)Arrays.fill(config,OcrGeometry.zone(0),config.length,(byte)0);
  config=OcrGeometry.compact(config);
 }
 private void prepareOrientation(){
  if(config[2]!=0&&config[2]!=orientation()){
   Arrays.fill(config,3,config.length,(byte)0);config=OcrGeometry.compact(config);
   status.setText("L’orientation a changé : redessine toutes les zones.");
  }
  config[2]=(byte)orientation();
 }
 private void updatePerspectiveControls(){
  if(boardPerspective==null||!ready)return;
  boolean editing=perspectiveEdit!=0;
  boardPerspective.setText(perspectiveEdit==1?"Valider les coins":OcrGeometry.enabled(config,OcrGeometry.BOARD)?"Perspective tableau ✓":"Perspective tableau");
  zonePerspective.setText(perspectiveEdit==2?"Valider la zone":OcrGeometry.enabled(config,OcrGeometry.zone(selected))?"Quadrilatère ✓":"Quadrilatère zone");
  perspectiveReset.setText(editing?"Annuler":"Retirer perspective");
  buttonColor(boardPerspective,perspectiveEdit==1?GREEN:BLUE);buttonColor(zonePerspective,perspectiveEdit==2?GREEN:TEAL);buttonColor(perspectiveReset,editing?GRAY:AMBER);
  boardPerspective.setEnabled(!busy&&perspectiveEdit!=2);zonePerspective.setEnabled(!busy&&perspectiveEdit!=1);
  perspectiveReset.setEnabled(!busy&&(editing||OcrGeometry.enabled(config,OcrGeometry.BOARD)));
  zone.setEnabled(!editing);clear.setEnabled(!editing&&!busy);saveProfile.setEnabled(!editing&&!busy);loadProfile.setEnabled(!editing&&!busy);deleteProfile.setEnabled(!editing&&!busy);save.setEnabled(!editing&&!busy);
 }
 private void beginPerspective(int mode){
  if(!ready||busy||orientation()==0)return;
  if(perspectiveEdit==mode){confirmCorners();return;}
  if(perspectiveEdit!=0)return;
  if(config[2]!=0&&config[2]!=orientation()&&(hasZones()||OcrGeometry.enabled(config,OcrGeometry.BOARD))){
   new AlertDialog.Builder(getContext()).setTitle("Orientation différente").setMessage("La calibration précédente devra être redessinée. Continuer ?").setNegativeButton("Annuler",null).setPositiveButton("Continuer",(d,w)->{prepareOrientation();startCorners(mode);}).show();return;
  }
  prepareOrientation();startCorners(mode);
 }
 private void startCorners(int mode){
  perspectiveEdit=mode;if(mode==1)resetCalibrationZoom();int offset=mode==1?OcrGeometry.BOARD:OcrGeometry.zone(selected);
  if(OcrGeometry.enabled(config,offset))editPoints=OcrGeometry.corners(config,offset);
  else if(mode==2&&config[at()+12]!=0){int a=at();editPoints=OcrGeometry.rectangle(get(a,3),get(a+3,3),get(a,3)+get(a+6,3),get(a+3,3)+get(a+9,3));}
  else editPoints=mode==1?OcrGeometry.rectangle(100,100,900,900):OcrGeometry.rectangle(300,350,700,650);
  fit();updatePerspectiveControls();regions.invalidate();status.setText("Déplace les 4 coins : haut gauche, haut droit, bas droit, bas gauche. Pince pour zoomer, déplace à deux doigts.");
 }
 private void confirmCorners(){
  if(perspectiveEdit==0||editPoints==null)return;
  if(orientation()==0||config[2]!=orientation()){status.setText("Image indisponible ou orientation modifiée : annule et recommence.");return;}
  float[] points=OcrGeometry.rounded(editPoints);
  if(!OcrGeometry.valid(points)){status.setText("Coins invalides : évite le croisement ou une zone trop étroite.");return;}
  if(perspectiveEdit==1&&!OcrGeometry.enabled(config,OcrGeometry.BOARD)&&hasZones()){
   new AlertDialog.Builder(getContext()).setTitle("Redessiner les zones OCR ?").setMessage("Le nouveau repère redressé remplace le repère image. Les anciennes zones seront effacées dans cette édition ; la caméra ne changera qu’à l’enregistrement.").setNegativeButton("Annuler",null).setPositiveButton("Valider",(d,w)->{clearZones();applyCorners(points);}).show();
  }else applyCorners(points);
 }
 private void applyCorners(float[] points){
  int editing=perspectiveEdit;
  if(editing==1)config=OcrGeometry.write(config,OcrGeometry.BOARD,points);
  else {
   int l=1000,t=1000,r=0,b=0;for(int i=0;i<8;i+=2){l=Math.min(l,(int)points[i]);r=Math.max(r,(int)points[i]);t=Math.min(t,(int)points[i+1]);b=Math.max(b,(int)points[i+1]);}
   setZoneRect(l,t,r,b);config=OcrGeometry.write(config,OcrGeometry.zone(selected),points);
  }
  perspectiveEdit=0;editPoints=null;if(editing==1)resetCalibrationZoom();fit();syncControls();dirty();regions.invalidate();
 }
 private void resetPerspective(){
  if(perspectiveEdit!=0){boolean board=perspectiveEdit==1;perspectiveEdit=0;editPoints=null;if(board)resetCalibrationZoom();fit();dirty();regions.invalidate();return;}
  if(!OcrGeometry.enabled(config,OcrGeometry.BOARD))return;
  new AlertDialog.Builder(getContext()).setTitle("Retirer le redressement ?").setMessage("Les zones doivent être redessinées sur l’image brute. La modification ne sera envoyée qu’à l’enregistrement.").setNegativeButton("Annuler",null).setPositiveButton("Retirer",(d,w)->{clearZones();config=OcrGeometry.clear(config,OcrGeometry.BOARD);resetCalibrationZoom();fit();syncControls();dirty();regions.invalidate();}).show();
 }
 private void drawRect(int left,int top,int right,int bottom){
  if(!ready||busy||orientation()==0)return;
  if(right-left<8||bottom-top<8)return;
  prepareOrientation();config=OcrGeometry.clear(config,OcrGeometry.zone(selected));
  setZoneRect(left,top,right,bottom);syncControls();regions.invalidate();dirty();
 }
 private void setZoneRect(int left,int top,int right,int bottom){
  int a=at();put(a,3,left);put(a+3,3,top);put(a+6,3,right-left);put(a+9,3,bottom-top);
  if(config[a+12]==0){config[a+12]=(byte)(selected>=4?3:selected==2?4:selected==3?1:2);put(a+13,2,100);config[a+15]=4;}
 }
 private void dirty(){updatePerspectiveControls();status.setText(Arrays.equals(config,saved)?(OcrGeometry.count(config)==4?"Configuration enregistrée · mettre à jour la caméra pour les 2 min":"Configuration enregistrée"):"Modifications non enregistrées");}
 private void edit(Runnable action){if(!ready||updating||busy)return;action.run();regions.invalidate();dirty();}
 private void syncControls(){
  updating=true;int a=at();enabled.setChecked(config[1]==1);digits.setSelection(Math.max(0,u(config[a+12])-1));threshold.setProgress(get(a+13,2));channel.setSelection(u(config[a+15]));invert.setChecked((config[a+16]&1)!=0);engine.setSelection(Math.min(2,u(config[a+16])>>1));
  refreshContrastControls();updating=false;
 }
 private void refreshContrastControls(){
  boolean automatic=channel.getSelectedItemPosition()==4;
  invert.setEnabled(!automatic);threshold.setEnabled(!automatic);
  thresholdLabel.setText(automatic?"Seuil : auto":"Seuil : "+threshold.getProgress());
 }
 private void syncSelected(int slot){if(!ready||slot>=OcrGeometry.count(config))return;selected=slot;if(ready){syncControls();updatePerspectiveControls();regions.invalidate();}}
 private void listener(Spinner s,IntConsumer cb){s.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener(){public void onNothingSelected(android.widget.AdapterView<?> p){}public void onItemSelected(android.widget.AdapterView<?> p,View v,int i,long id){if(s.getSelectedItemPosition()==i)cb.accept(i);}});}
 @Override protected void onCreate(Bundle b){
  super.onCreate(b);getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);getWindow().setBackgroundDrawableResource(android.R.color.black);
  LinearLayout root=new LinearLayout(getContext());root.setOrientation(LinearLayout.VERTICAL);root.setPadding(dp(12),dp(8),dp(12),dp(8));root.setBackgroundColor(0xff151b25);
  TextView title=text("RECONNAISSANCE OCR · "+ip+(relayHost.isEmpty()?"":" · VIDÉO RELAIS OBS (non recadrée)"));title.setTypeface(null,Typeface.BOLD);root.addView(title);
  status=text("Lecture de la configuration caméra…");root.addView(status);
  frame=new FrameLayout(getContext());frame.setBackgroundColor(Color.BLACK);root.addView(frame,new LinearLayout.LayoutParams(-1,0,1));
  video=new TextureView(getContext());frame.addView(video,new FrameLayout.LayoutParams(1,1,Gravity.CENTER));
  regions=new Regions(getContext());frame.addView(regions,new FrameLayout.LayoutParams(-1,-1));
  video.setSurfaceTextureListener(new TextureView.SurfaceTextureListener(){
   public void onSurfaceTextureAvailable(SurfaceTexture t,int w,int h){if(!closed&&NdiReceiver.AVAILABLE&&(relayHost.isEmpty()||!source.isEmpty())){previewSurface=new Surface(t);receiver=NdiReceiver.open(previewSurface,relayHost.isEmpty()?ip:relayHost,relayHost.isEmpty()?source:"@sl-relay:"+source,true,receiveHigh);}}
   public void onSurfaceTextureSizeChanged(SurfaceTexture t,int w,int h){applyVideoTransform();}
   public boolean onSurfaceTextureDestroyed(SurfaceTexture t){closePreview();return true;}
   public void onSurfaceTextureUpdated(SurfaceTexture t){}
  });
  video.addOnLayoutChangeListener((v,l,t,r,bt,ol,ot,or,ob)->applyVideoTransform());
  frame.addOnLayoutChangeListener((v,l,t,r,bt,ol,ot,or,ob)->fit());
  LinearLayout zoomRow=row();zoomRow.addView(button("−",BLUE,()->zoomStep(.8f)));zoomLabel=text("Zoom ×1,0");zoomLabel.setGravity(Gravity.CENTER);zoomRow.addView(zoomLabel,new LinearLayout.LayoutParams(0,-2,1));zoomRow.addView(button("+",BLUE,()->zoomStep(1.25f)));zoomRow.addView(button("1×",GRAY,this::resetCalibrationZoom));Button debug=button("DEBUG OCR",PURPLE,this::diagnostic);debug.setContentDescription("Diagnostic OCR : image réellement captée par la caméra");debug.setMinHeight(dp(44));zoomRow.addView(debug);root.addView(zoomRow);
  zoomLabel.setContentDescription("Zoom local de calibration ; pincer ou déplacer à deux doigts");
  reading=text("Domicile —  |  Extérieur —  |  Temps —  |  Période —");root.addView(reading);
  ScrollView scroll=new ScrollView(getContext());LinearLayout tools=new LinearLayout(getContext());tools.setOrientation(LinearLayout.VERTICAL);scroll.addView(tools);root.addView(scroll,new LinearLayout.LayoutParams(-1,dp(200)));
  LinearLayout first=row();enabled=new Switch(getContext());enabled.setText("Reconnaissance active");enabled.setTextColor(Color.WHITE);first.addView(enabled,new LinearLayout.LayoutParams(0,-2,1));zone=spinner(Arrays.copyOf(NAMES,4));first.addView(zone,new LinearLayout.LayoutParams(0,-2,1));clear=button("Effacer la zone",RED,()->edit(()->{Arrays.fill(config,at(),at()+17,(byte)0);config=OcrGeometry.clear(config,OcrGeometry.zone(selected));syncControls();}));first.addView(clear);tools.addView(first);
  LinearLayout perspective=row();boardPerspective=button("Perspective tableau",BLUE,()->beginPerspective(1));zonePerspective=button("Quadrilatère zone",TEAL,()->beginPerspective(2));perspectiveReset=button("Retirer perspective",AMBER,this::resetPerspective);
  perspective.addView(boardPerspective,new LinearLayout.LayoutParams(0,-2,1));perspective.addView(zonePerspective,new LinearLayout.LayoutParams(0,-2,1));perspective.addView(perspectiveReset,new LinearLayout.LayoutParams(0,-2,1));tools.addView(perspective);
  boardPerspective.setEnabled(false);zonePerspective.setEnabled(false);perspectiveReset.setEnabled(false);
  LinearLayout second=row();second.addView(text("Chiffres "));digits=spinner(new String[]{"1","2","3","4"});second.addView(digits);second.addView(text("Canal "));channel=spinner(new String[]{"Luminosité","Rouge","Vert","Bleu","Automatique (contraste)"});second.addView(channel,new LinearLayout.LayoutParams(0,-2,1));invert=new Switch(getContext());invert.setText("Inverser");invert.setTextColor(Color.WHITE);second.addView(invert);tools.addView(second);
  LinearLayout family=row();family.addView(text("Lecture "));engine=spinner(new String[]{"Automatique","7 segments","Police classique"});family.addView(engine,new LinearLayout.LayoutParams(0,-2,1));tools.addView(family);
  LinearLayout third=row();thresholdLabel=text("Seuil");third.addView(thresholdLabel);threshold=new SeekBar(getContext());threshold.setMax(254);third.addView(threshold,new LinearLayout.LayoutParams(0,-2,1));tools.addView(third);
  tools.addView(text("Trace le rectangle autour des chiffres. Zoom −/+ ou pince ; déplace à deux doigts ; 1× revient à la vue entière. Canal Automatique : choisit le meilleur contraste, la polarité et le seuil (caméra à jour requise). En manuel, Inverser = chiffres sombres sur fond clair ; seuil = séparation chiffres/fond. Police classique : tableaux graphiques et nombre maximal de chiffres pour les scores. 7 segments : afficheurs LED. Temps : 3 ou 4 chiffres (M:SS ou MM:SS). Démarre NDI pour le cadrage initial. Agent HTTPS requis pour les overlays."));
  LinearLayout profileActions=row();loadProfile=button("Charger profil",BLUE,this::load);saveProfile=button("Sauver profil",TEAL,this::profile);deleteProfile=button("Supprimer profil",RED,this::deleteProfile);
  for(Button b2:new Button[]{loadProfile,saveProfile,deleteProfile}){b2.setMinWidth(0);b2.setTextSize(13);profileActions.addView(b2,new LinearLayout.LayoutParams(0,-2,1));}
  tools.addView(profileActions,0);
  LinearLayout actions=row();save=button("ENREGISTRER SUR CAMÉRA",GREEN,this::save);actions.addView(save,new LinearLayout.LayoutParams(0,-2,1));actions.addView(button("Fermer",GRAY,this::requestClose));root.addView(actions);
  enabled.setOnCheckedChangeListener((v,on)->edit(()->config[1]=(byte)(on?1:0)));
  listener(zone,this::syncSelected);listener(digits,i->edit(()->{if(get(at()+6,3)>0)config[at()+12]=(byte)(i+1);}));
  listener(channel,i->{edit(()->{if(get(at()+6,3)>0)config[at()+15]=(byte)i;});refreshContrastControls();});
  listener(engine,i->edit(()->{if(get(at()+6,3)>0)config[at()+16]=(byte)((u(config[at()+16])&1)|(i<<1));}));
  invert.setOnCheckedChangeListener((v,on)->edit(()->{if(get(at()+6,3)>0)config[at()+16]=(byte)((u(config[at()+16])&6)|(on?1:0));}));
  threshold.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){public void onStartTrackingTouch(SeekBar s){}public void onStopTrackingTouch(SeekBar s){}public void onProgressChanged(SeekBar bar,int v,boolean user){refreshContrastControls();if(user)edit(()->{if(get(at()+6,3)>0)put(at()+13,2,Math.max(1,v));});}});
  setContentView(root);save.setEnabled(false);setCancelable(false);
  io.execute(()->{try(ViscaClient c=ViscaClient.scoreboardPeer(ip)){byte[] cfg=c.scoreboardConfig();ui.post(()->{if(closed)return;config=cfg;saved=cfg.clone();onOcrState.accept(cfg[1]);ready=true;zone.setAdapter(new ArrayAdapter<String>(getContext(),android.R.layout.simple_spinner_dropdown_item,Arrays.copyOf(NAMES,OcrGeometry.count(cfg))));fit();syncControls();dirty();regions.invalidate();});}catch(Exception e){failure("Mettre à jour la caméra : "+e.getMessage());}});
  ui.post(tick);
 }
 @Override public void show(){super.show();getWindow().setLayout(-1,-1);}
 private void failure(String message){ui.post(()->{if(!closed){status.setText(message);busy=false;updatePerspectiveControls();}});}
 private void fit(){
  if(frame==null||videoW<=0||videoH<=0)return;
  float[] dims=correctedView()?OcrGeometry.dimensions(OcrGeometry.corners(config,OcrGeometry.BOARD),videoW,videoH):new float[]{videoW,videoH};
  float scale=Math.min(frame.getWidth()/dims[0],frame.getHeight()/dims[1]);if(scale<=0)return;
  FrameLayout.LayoutParams p=(FrameLayout.LayoutParams)video.getLayoutParams();int w=Math.max(1,(int)(dims[0]*scale)),h=Math.max(1,(int)(dims[1]*scale));
  if(p.width!=w||p.height!=h){p.width=w;p.height=h;video.setLayoutParams(p);}applyVideoTransform();regions.invalidate();
 }
 private void applyVideoTransform(){
  if(video==null||video.getWidth()<=0||video.getHeight()<=0)return;
  Matrix transform=new Matrix();
  if(correctedView()){
   float w=video.getWidth(),h=video.getHeight();float[] source=OcrGeometry.corners(config,OcrGeometry.BOARD);
   for(int i=0;i<8;i++)source[i]*=(i%2==0?w:h)/1000f;
   transform.setPolyToPoly(source,0,new float[]{0,0,w,0,w,h,0,h},0,4);
  }
  // Zoom is display-only, in the rectified (or raw) coordinate system.
  // Multiply AFTER the board homography so the overlay uses the same mapping.
  float w=video.getWidth(),h=video.getHeight();
  Matrix zoom=new Matrix();zoom.setScale(calibrationZoom,calibrationZoom);
  zoom.postTranslate(w/2-zoomCenterX*w*calibrationZoom/1000,h/2-zoomCenterY*h*calibrationZoom/1000);
  Matrix composed=new Matrix();composed.setConcat(zoom,transform);video.setTransform(composed);
 }
 private void closePreview(){if(receiver!=0){long handle=receiver;receiver=0;NdiReceiver.close(handle);}if(previewSurface!=null){previewSurface.release();previewSurface=null;}}
 private String formatted(int n,int i){return n<0?"—":(i==2||i>=4)?String.format(java.util.Locale.ROOT,"%02d:%02d",n/100,n%100):String.valueOf(n);}
 private boolean polling;
 private final Runnable tick=new Runnable(){public void run(){
  if(closed)return;
  if(receiver!=0&&NdiReceiver.status(receiver)==1){long dims=NdiReceiver.dimensions(receiver);int w=(int)(dims>>>32),h=(int)dims;if(w>0&&h>0&&(w!=videoW||h!=videoH)){boolean changed=videoW>0&&((videoW>videoH)!=(w>h));videoW=w;videoH=h;if(changed)resetCalibrationZoom();fit();}}
  else if(videoW!=0){videoW=videoH=0;regions.invalidate();}
  if(ready&&!busy&&!polling){polling=true;io.execute(()->{try(ViscaClient c=ViscaClient.scoreboardPeer(ip)){int[] v=c.scoreboardValues();ui.post(()->{if(closed)return;polling=false;values=new int[10];Arrays.fill(values,-1);System.arraycopy(v,0,values,0,Math.min(v.length,10));String output="Domicile "+formatted(v[0],0)+"  |  Extérieur "+formatted(v[1],1)+"  |  Temps "+formatted(v[2],2)+"  |  Période "+formatted(v[3],3);if(v.length==10)output+="\n2 min DOM "+formatted(v[4],4)+" / "+formatted(v[5],5)+" / "+formatted(v[6],6)+"  |  EXT "+formatted(v[7],7)+" / "+formatted(v[8],8)+" / "+formatted(v[9],9);reading.setText(output);regions.invalidate();});}catch(Exception e){ui.post(()->{if(closed)return;polling=false;Arrays.fill(values,-1);reading.setText("Lecture caméra indisponible");regions.invalidate();});}});}
  ui.postDelayed(this,500);
 }};
 private void diagnostic(){diagnostic(selected);}
 private void diagnostic(final int slot){
  if(!ready){status.setText("Attends la lecture de la configuration caméra.");return;}
  if(busy)return;
  if(slot<0||slot>=OcrGeometry.count(saved)){status.setText("Zone indisponible sur cette caméra.");return;}
  // Read the active camera calibration without sending or discarding a draft.
  final boolean draft=!Arrays.equals(config,saved)||perspectiveEdit!=0;
  busy=true;save.setEnabled(false);status.setText("Lecture du diagnostic…");
  io.execute(()->{
   try(ViscaClient c=ViscaClient.scoreboardPeer(ip)){
    ViscaClient.ScorePreview preview=c.scoreboardPreview(slot);
    ui.post(()->{if(closed)return;busy=false;dirty();showDiagnostic(slot,preview,draft);});
   }catch(Exception e){failure("Diagnostic : "+e.getMessage()+" (mets aussi à jour la caméra)");}
  });
 }
 private void showDiagnostic(int slot,ViscaClient.ScorePreview preview,boolean draft){
  int[] v=preview.info;
  LinearLayout body=new LinearLayout(getContext());body.setOrientation(LinearLayout.VERTICAL);body.setPadding(dp(16),dp(10),dp(16),dp(10));
  String state=v[0]==0?"Reconnaissance désactivée":v[6]==2?"Orientation différente":v[1]==0?"Aucune image analysée":v[2]>1500?"Dernière image trop ancienne":v[8]==0?"Zone non configurée":"Images analysées";
  String mode=v[11]==6?"seuil adaptatif par chiffre":v[11]==4?"police classique · clair":v[11]==5?"police classique · sombre":v[11]==2?"contraste couleur":v[11]==3?"seuil adaptatif":v[11]==1?"seuil manuel":v[11]==-1?"zone trop petite":"—";
  String[] channels={"Luminosité","Rouge","Vert","Bleu","Contraste rouge","Contraste vert","Contraste bleu"};
  String actualChannel=v[13]>=0&&v[13]<channels.length?channels[v[13]]:"—";
  TextView info=new TextView(getContext());
  info.setText(state+"\nImages : "+v[1]+" · âge : "+v[2]+" ms · "+v[3]+"×"+v[4]+" · rotation "+v[5]+"°\nChiffres : "+v[8]+" · candidat : "+formatted(v[9],slot)+" · confirmé : "+formatted(v[12],slot)+"\nSeuil : "+(v[11]==6?"individuel":String.valueOf(v[10]))+" · "+mode+"\nCanal utilisé : "+actualChannel+" · chiffres "+(v[14]==1?"sombres":"clairs"));
  if(draft){TextView note=new TextView(getContext());note.setText("Cadrage enregistré sur la caméra (modifications locales non appliquées). Enregistre pour tester le nouveau cadrage.");body.addView(note);}
  body.addView(info);
  TextView label=new TextView(getContext());label.setText((preview.detailed?"Aperçu du canal utilisé · ":"Aperçu de secours (HD indisponible) · ")+preview.width+" × "+preview.height+" px");body.addView(label);
  if(preview.detailed&&(slot==2||slot>=4)&&v[8]>=3){
   float pxPerDigit=preview.width/(v[8]+.5f);
   if(preview.height<32||pxPerDigit<12){
    TextView quality=new TextView(getContext());
    quality.setText("Chronomètre éloigné : détail limité ("+String.format(java.util.Locale.FRANCE,"%.1f",pxPerDigit)+" px/chiffre). Le zoom PTZ n’ajoute pas de pixels. Si possible, augmente la résolution de capture de la caméra (1080p) ou rapproche le cadrage optique.");
    quality.setTextColor(0xffc77716);body.addView(quality);
   }
  }
  int[] gray=new int[preview.pixels.length];for(int i=0;i<gray.length;i++){int n=preview.pixels[i];gray[i]=Color.rgb(n,n,n);}
  Bitmap bmp=Bitmap.createBitmap(gray,preview.width,preview.height,Bitmap.Config.ARGB_8888);
  android.graphics.drawable.BitmapDrawable drawable=new android.graphics.drawable.BitmapDrawable(getContext().getResources(),bmp);drawable.setFilterBitmap(false);
  ImageView image=new ImageView(getContext());image.setImageDrawable(drawable);image.setScaleType(ImageView.ScaleType.FIT_CENTER);body.addView(image,new LinearLayout.LayoutParams(-1,dp(220)));
  new AlertDialog.Builder(getContext()).setTitle("Diagnostic OCR – "+NAMES[slot]).setView(body).setPositiveButton("Fermer",null).setNeutralButton("Actualiser",(d,w)->diagnostic(slot)).show();
 }
 private void save(){
  if(!ready||busy||perspectiveEdit!=0)return;
  if(config[1]!=0&&orientation()!=0&&config[2]!=orientation()){status.setText("Orientation différente : redessine les zones");return;}
  if(config[1]!=0){boolean any=false;for(int i=0;i<OcrGeometry.count(config);i++){int a=OcrGeometry.rect(i);if(config[a+12]!=0){any=true;if((i==2||i>=4)&&u(config[a+12])<3){status.setText("Chronomètre : choisir 3 ou 4 chiffres");return;}}}if(!any){status.setText("Trace au moins une zone avant l’activation");return;}}
  byte[] next=config.clone();busy=true;save.setEnabled(false);status.setText("Enregistrement…");
  io.execute(()->{try(ViscaClient c=ViscaClient.scoreboardPeer(ip)){c.scoreboardSet(next);byte[] actual=c.scoreboardConfig();if(!Arrays.equals(actual,next))throw new java.io.IOException("Configuration non confirmée");ui.post(()->{if(closed)return;busy=false;saved=actual;onOcrState.accept(actual[1]);dirty();});}catch(Exception e){failure("Enregistrement refusé : "+e.getMessage());}});
 }
 private android.content.SharedPreferences profiles(){return getContext().getSharedPreferences("scoreboard_profiles",Context.MODE_PRIVATE);}
 private void profile(){if(!ready||busy)return;EditText name=new EditText(getContext());name.setSingleLine(true);name.setHint("Nom de la salle / du profil");new AlertDialog.Builder(getContext()).setTitle("Sauvegarder le cadrage").setView(name).setNegativeButton("Annuler",null).setPositiveButton("Enregistrer",(d,w)->{String n=name.getText().toString().trim();if(!n.isEmpty()){profiles().edit().putString(n,android.util.Base64.encodeToString(config,android.util.Base64.NO_WRAP)).apply();status.setText("Profil enregistré : "+n);}}).show();}
 private void load(){if(!ready||busy)return;String[] names=profiles().getAll().keySet().toArray(new String[0]);Arrays.sort(names);if(names.length==0){status.setText("Aucun profil enregistré");return;}new AlertDialog.Builder(getContext()).setTitle("Charger un profil").setItems(names,(d,w)->{try{byte[] next=android.util.Base64.decode(profiles().getString(names[w],""),android.util.Base64.NO_WRAP);if(!OcrGeometry.validConfig(next))throw new IllegalArgumentException();if(OcrGeometry.count(saved)==10)next=OcrGeometry.upgrade(next);else if(OcrGeometry.count(next)==10)throw new IllegalArgumentException();config=next;resetCalibrationZoom();fit();syncControls();dirty();regions.invalidate();}catch(Exception e){status.setText("Profil incompatible");}}).setNegativeButton("Annuler",null).show();}
 private void deleteProfile(){
  if(busy||perspectiveEdit!=0)return;
  String[] names=profiles().getAll().keySet().toArray(new String[0]);Arrays.sort(names);
  if(names.length==0){status.setText("Aucun profil enregistré");return;}
  new AlertDialog.Builder(getContext()).setTitle("Supprimer un profil").setItems(names,(dialog,index)->{
   String name=names[index];
   new AlertDialog.Builder(getContext()).setTitle("Supprimer « "+name+" » ?").setMessage("Seul le profil enregistré sur ce PTZ sera supprimé. La configuration active de la caméra ne changera pas.")
     .setNegativeButton("Annuler",null).setPositiveButton("Supprimer",(confirm,which)->{
      profiles().edit().remove(name).apply();status.setText("Profil supprimé : "+name);
     }).show();
  }).setNegativeButton("Annuler",null).show();
 }
 private void requestClose(){if(busy)return;if(perspectiveEdit!=0){resetPerspective();return;}if(ready&&!Arrays.equals(config,saved))new AlertDialog.Builder(getContext()).setTitle("Abandonner les modifications ?").setNegativeButton("Annuler",null).setPositiveButton("Fermer",(d,w)->dismiss()).show();else dismiss();}
 @Override public void onBackPressed(){requestClose();}
 @Override protected void onStop(){closed=true;ui.removeCallbacks(tick);closePreview();io.shutdownNow();super.onStop();}
 private final class Regions extends View{
  final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);float sx,sy,ex,ey;boolean dragging,multiTouch;int handle=-1;float lastSpan,lastFocusX,lastFocusY,handleOffsetX,handleOffsetY;float[] beforeCornerDrag;
  Regions(Context c){super(c);}
  private RectF bounds(){return new RectF(video.getLeft(),video.getTop(),video.getRight(),video.getBottom());}
  private float[] pointsForZone(int i){
   int a=OcrGeometry.rect(i);
   return OcrGeometry.enabled(config,OcrGeometry.zone(i))?OcrGeometry.corners(config,OcrGeometry.zone(i)):OcrGeometry.rectangle(get(a,3),get(a+3,3),get(a,3)+get(a+6,3),get(a+3,3)+get(a+9,3));
  }
  private float[] display(float[] pts){RectF b=bounds();float[] result=pts.clone();for(int i=0;i<8;i+=2){result[i]=OcrGeometry.display(result[i],zoomCenterX,b.width(),calibrationZoom,b.centerX());result[i+1]=OcrGeometry.display(result[i+1],zoomCenterY,b.height(),calibrationZoom,b.centerY());}return result;}
  private float normalizedX(float x,RectF b){return OcrGeometry.clamp(OcrGeometry.normalized(x,zoomCenterX,b.width(),calibrationZoom,b.centerX()),0,1000);}
  private float normalizedY(float y,RectF b){return OcrGeometry.clamp(OcrGeometry.normalized(y,zoomCenterY,b.height(),calibrationZoom,b.centerY()),0,1000);}
  private boolean onPinch(MotionEvent e){
   int action=e.getActionMasked();
   if(action==MotionEvent.ACTION_DOWN){multiTouch=false;lastSpan=0;return false;}
   if(e.getPointerCount()>=2&&(action==MotionEvent.ACTION_POINTER_DOWN||action==MotionEvent.ACTION_MOVE)){
    // Two-finger gestures never commit a rectangle or move a corner.
    if(!multiTouch&&beforeCornerDrag!=null)editPoints=beforeCornerDrag;beforeCornerDrag=null;dragging=false;handle=-1;multiTouch=true;
    float fx=(e.getX(0)+e.getX(1))/2,fy=(e.getY(0)+e.getY(1))/2;
    float span=(float)Math.hypot(e.getX(0)-e.getX(1),e.getY(0)-e.getY(1));
    if(action==MotionEvent.ACTION_MOVE&&lastSpan>dp(8)&&span>dp(8))
     zoomAt(calibrationZoom*span/lastSpan,lastFocusX,lastFocusY,fx,fy);
    lastSpan=span;lastFocusX=fx;lastFocusY=fy;invalidate();return true;
   }
   if(multiTouch){if(action==MotionEvent.ACTION_POINTER_UP)lastSpan=0;else if(action==MotionEvent.ACTION_UP||action==MotionEvent.ACTION_CANCEL){multiTouch=false;lastSpan=0;}return true;}
   return false;
  }
  private void outline(Canvas c,float[] pts,int color,boolean handles){
   float[] q=display(pts);Path path=new Path();path.moveTo(q[0],q[1]);for(int i=2;i<8;i+=2)path.lineTo(q[i],q[i+1]);path.close();
   p.setColor(color);p.setStyle(Paint.Style.STROKE);p.setStrokeWidth(dp(handles?3:2));c.drawPath(path,p);p.setStyle(Paint.Style.FILL);
   if(handles)for(int i=0;i<4;i++){c.drawCircle(q[i*2],q[i*2+1],dp(9),p);p.setColor(Color.BLACK);p.setTextSize(dp(11));c.drawText(String.valueOf(i+1),q[i*2]-dp(3),q[i*2+1]+dp(4),p);p.setColor(color);}
  }
  @Override protected void onDraw(Canvas c){
   super.onDraw(c);if(!ready||videoW<=0){p.setColor(Color.WHITE);p.setTextSize(dp(14));c.drawText("Aperçu NDI indisponible",dp(12),dp(24),p);return;}
   if(config[2]!=0&&config[2]!=orientation()&&perspectiveEdit==0){p.setColor(Color.WHITE);p.setTextSize(dp(14));c.drawText("Orientation différente : redessine les zones.",dp(12),dp(24),p);return;}
   c.save();c.clipRect(bounds());
   if(perspectiveEdit!=0&&editPoints!=null){
    outline(c,editPoints,OcrGeometry.valid(OcrGeometry.rounded(editPoints))?(perspectiveEdit==1?0xff4ade80:colors[selected]):Color.RED,true);c.restore();return;
   }
   for(int i=0;i<OcrGeometry.count(config);i++){
    int a=OcrGeometry.rect(i);if(config[a+12]==0)continue;float[] pts=pointsForZone(i);outline(c,pts,colors[i],false);
    float[] screen=display(pts);p.setColor(colors[i]);p.setTextSize(dp(13));c.drawText(NAMES[i]+" : "+formatted(values[i],i),screen[0],Math.max(dp(14),screen[1]-3),p);
   }
   if(dragging){p.setStyle(Paint.Style.STROKE);p.setStrokeWidth(dp(2));p.setColor(colors[selected]);c.drawRect(Math.min(sx,ex),Math.min(sy,ey),Math.max(sx,ex),Math.max(sy,ey),p);p.setStyle(Paint.Style.FILL);}
   c.restore();
  }
  @Override public boolean onTouchEvent(MotionEvent e){
   if(!ready||busy||videoW<=0)return false;RectF b=bounds();if(b.width()<2||b.height()<2)return false;
   if(onPinch(e))return true;
   float x=Math.max(b.left,Math.min(b.right,e.getX())),y=Math.max(b.top,Math.min(b.bottom,e.getY()));int action=e.getActionMasked();
   if(perspectiveEdit!=0&&editPoints!=null){
    if(action==MotionEvent.ACTION_DOWN){
     handle=-1;beforeCornerDrag=null;float[] q=display(editPoints);double best=dp(42);for(int i=0;i<4;i++){double d=Math.hypot(e.getX()-q[2*i],e.getY()-q[2*i+1]);if(d<best){best=d;handle=i;}}
     if(handle>=0){beforeCornerDrag=editPoints.clone();handleOffsetX=q[handle*2]-x;handleOffsetY=q[handle*2+1]-y;}
    }else if((action==MotionEvent.ACTION_MOVE||action==MotionEvent.ACTION_UP)&&handle>=0){
     editPoints[handle*2]=normalizedX(x+handleOffsetX,b);editPoints[handle*2+1]=normalizedY(y+handleOffsetY,b);
     if(action==MotionEvent.ACTION_UP){handle=-1;beforeCornerDrag=null;performClick();}
    }else if(action==MotionEvent.ACTION_CANCEL){if(beforeCornerDrag!=null)editPoints=beforeCornerDrag;beforeCornerDrag=null;handle=-1;}
    invalidate();return true;
   }
   if(action==MotionEvent.ACTION_DOWN){if(!b.contains(e.getX(),e.getY()))return false;sx=ex=x;sy=ey=y;dragging=true;}
   else if(action==MotionEvent.ACTION_MOVE&&dragging){ex=x;ey=y;}
   else if(action==MotionEvent.ACTION_UP&&dragging){dragging=false;ex=x;ey=y;drawRect(Math.round(normalizedX(Math.min(sx,ex),b)),Math.round(normalizedY(Math.min(sy,ey),b)),Math.round(normalizedX(Math.max(sx,ex),b)),Math.round(normalizedY(Math.max(sy,ey),b)));performClick();}
   else if(action==MotionEvent.ACTION_CANCEL)dragging=false;invalidate();return true;
  }
  @Override public boolean performClick(){super.performClick();return true;}
 }
}
