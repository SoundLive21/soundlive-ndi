package fr.soundlive.ptz;

import android.app.*;
import android.content.Context;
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
 private static final String[] NAMES={"Score domicile","Score extérieur","Chronomètre","Période"};
 private final String ip,source;
 private final boolean receiveHigh;private final IntConsumer onOcrState;
 private final Handler ui=new Handler(Looper.getMainLooper());
 private final ExecutorService io=Executors.newSingleThreadExecutor();
 private byte[] config,saved;private int selected=0;private boolean ready,updating,busy,closed;
 private long receiver;private int videoW,videoH;
 private SurfaceView video;private FrameLayout frame;private Regions regions;
 private Switch enabled,invert;private Spinner zone,digits,channel,engine;private SeekBar threshold;
 private TextView status,reading,thresholdLabel;private Button save,clear,loadProfile,saveProfile;
 private int[] values={-1,-1,-1,-1};
 private final int[] colors={0xff4ade80,0xff38bdf8,0xfffbbf24,0xffe879f9};
 ScoreboardDialog(Activity context,String ip,String source,boolean receiveHigh,IntConsumer onOcrState){super(context);this.ip=ip;this.source=source;this.receiveHigh=receiveHigh;this.onOcrState=onOcrState;}
 private int dp(float s){return Math.round(s*getContext().getResources().getDisplayMetrics().density);}
 private TextView text(String t){TextView v=new TextView(getContext());v.setText(t);v.setTextColor(Color.WHITE);v.setTextSize(15);return v;}
 private Button button(String t,Runnable action){Button b=new Button(getContext());b.setText(t);b.setTypeface(null,Typeface.BOLD);b.setOnClickListener(v->action.run());return b;}
 private Spinner spinner(String[] options){Spinner sp=new Spinner(getContext());ArrayAdapter<String> a=new ArrayAdapter<>(getContext(),android.R.layout.simple_spinner_dropdown_item,options);sp.setAdapter(a);return sp;}
 private LinearLayout row(){LinearLayout r=new LinearLayout(getContext());r.setOrientation(LinearLayout.HORIZONTAL);r.setGravity(Gravity.CENTER_VERTICAL);return r;}
 private int at(){return 3+selected*17;}
 private static int u(byte b){return b&255;}
 private int get(int i,int n){int v=0;for(int j=0;j<n;j++)v=(v<<4)|u(config[i+j]);return v;}
 private void put(int i,int n,int v){for(int j=n-1;j>=0;j--){config[i+j]=(byte)(v&15);v>>=4;}}
 private int orientation(){return videoW==0?0:videoH>videoW?1:2;}
 private void drawRect(int left,int top,int right,int bottom){
  if(!ready||busy||orientation()==0)return;
  if(right-left<8||bottom-top<8)return;
  if(config[2]!=0&&config[2]!=orientation()){
   status.setText("L’orientation a changé : redessine toutes les zones.");Arrays.fill(config,3,config.length,(byte)0);
  }
  config[2]=(byte)orientation();
  int a=at();put(a,3,left);put(a+3,3,top);put(a+6,3,right-left);put(a+9,3,bottom-top);
  if(config[a+12]==0){config[a+12]=(byte)(selected==2?4:selected==3?1:2);put(a+13,2,100);config[a+15]=4;}
  syncControls();regions.invalidate();dirty();
 }
 private void dirty(){save.setEnabled(ready&&!busy);status.setText(Arrays.equals(config,saved)?"Configuration enregistrée":"Modifications non enregistrées");}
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
 private void syncSelected(int slot){selected=slot;if(ready){syncControls();regions.invalidate();}}
 private void listener(Spinner s,IntConsumer cb){s.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener(){public void onNothingSelected(android.widget.AdapterView<?> p){}public void onItemSelected(android.widget.AdapterView<?> p,View v,int i,long id){if(s.getSelectedItemPosition()==i)cb.accept(i);}});}
 @Override protected void onCreate(Bundle b){
  super.onCreate(b);getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);getWindow().setBackgroundDrawableResource(android.R.color.black);
  LinearLayout root=new LinearLayout(getContext());root.setOrientation(LinearLayout.VERTICAL);root.setPadding(dp(12),dp(8),dp(12),dp(8));root.setBackgroundColor(0xff151b25);
  TextView title=text("RECONNAISSANCE OCR · "+ip);title.setTypeface(null,Typeface.BOLD);root.addView(title);
  status=text("Lecture de la configuration caméra…");root.addView(status);
  frame=new FrameLayout(getContext());frame.setBackgroundColor(Color.BLACK);root.addView(frame,new LinearLayout.LayoutParams(-1,0,1));
  video=new SurfaceView(getContext());frame.addView(video,new FrameLayout.LayoutParams(1,1,Gravity.CENTER));
  regions=new Regions(getContext());frame.addView(regions,new FrameLayout.LayoutParams(-1,-1));
  video.getHolder().addCallback(new SurfaceHolder.Callback(){
   public void surfaceCreated(SurfaceHolder h){if(!closed&&NdiReceiver.AVAILABLE)receiver=NdiReceiver.open(h.getSurface(),ip,source,true,receiveHigh);}
   public void surfaceChanged(SurfaceHolder h,int format,int w,int ht){}
   public void surfaceDestroyed(SurfaceHolder h){closePreview();}
  });
  frame.addOnLayoutChangeListener((v,l,t,r,bt,ol,ot,or,ob)->fit());
  reading=text("Domicile —  |  Extérieur —  |  Temps —  |  Période —");root.addView(reading);
  ScrollView scroll=new ScrollView(getContext());LinearLayout tools=new LinearLayout(getContext());tools.setOrientation(LinearLayout.VERTICAL);scroll.addView(tools);root.addView(scroll,new LinearLayout.LayoutParams(-1,dp(200)));
  LinearLayout first=row();enabled=new Switch(getContext());enabled.setText("Reconnaissance active");enabled.setTextColor(Color.WHITE);first.addView(enabled,new LinearLayout.LayoutParams(0,-2,1));zone=spinner(NAMES);first.addView(zone,new LinearLayout.LayoutParams(0,-2,1));clear=button("Effacer la zone",()->edit(()->{Arrays.fill(config,at(),at()+17,(byte)0);syncControls();}));first.addView(clear);tools.addView(first);
  LinearLayout second=row();second.addView(text("Chiffres "));digits=spinner(new String[]{"1","2","3","4"});second.addView(digits);second.addView(text("Canal "));channel=spinner(new String[]{"Luminosité","Rouge","Vert","Bleu","Automatique (contraste)"});second.addView(channel,new LinearLayout.LayoutParams(0,-2,1));invert=new Switch(getContext());invert.setText("Inverser");invert.setTextColor(Color.WHITE);second.addView(invert);tools.addView(second);
  LinearLayout family=row();family.addView(text("Lecture "));engine=spinner(new String[]{"Automatique","7 segments","Police classique"});family.addView(engine,new LinearLayout.LayoutParams(0,-2,1));tools.addView(family);
  LinearLayout third=row();thresholdLabel=text("Seuil");third.addView(thresholdLabel);threshold=new SeekBar(getContext());threshold.setMax(254);third.addView(threshold,new LinearLayout.LayoutParams(0,-2,1));third.addView(button("Diagnostic OCR",this::diagnostic));tools.addView(third);
  tools.addView(text("Trace le rectangle autour des chiffres. Canal Automatique : choisit le meilleur contraste, la polarité et le seuil (caméra à jour requise). En manuel, Inverser = chiffres sombres sur fond clair ; seuil = séparation chiffres/fond. Police classique : tableaux graphiques et nombre maximal de chiffres pour les scores. 7 segments : afficheurs LED. Temps : 3 ou 4 chiffres (M:SS ou MM:SS). Démarre NDI pour le cadrage initial. Agent HTTPS requis pour les overlays."));
  LinearLayout actions=row();loadProfile=button("Charger profil",this::load);saveProfile=button("Sauver profil",this::profile);save=button("ENREGISTRER SUR CAMÉRA",this::save);actions.addView(loadProfile);actions.addView(saveProfile);actions.addView(save,new LinearLayout.LayoutParams(0,-2,1));actions.addView(button("Fermer",this::requestClose));root.addView(actions);
  enabled.setOnCheckedChangeListener((v,on)->edit(()->config[1]=(byte)(on?1:0)));
  listener(zone,this::syncSelected);listener(digits,i->edit(()->{if(get(at()+6,3)>0)config[at()+12]=(byte)(i+1);}));
  listener(channel,i->{edit(()->{if(get(at()+6,3)>0)config[at()+15]=(byte)i;});refreshContrastControls();});
  listener(engine,i->edit(()->{if(get(at()+6,3)>0)config[at()+16]=(byte)((u(config[at()+16])&1)|(i<<1));}));
  invert.setOnCheckedChangeListener((v,on)->edit(()->{if(get(at()+6,3)>0)config[at()+16]=(byte)((u(config[at()+16])&6)|(on?1:0));}));
  threshold.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){public void onStartTrackingTouch(SeekBar s){}public void onStopTrackingTouch(SeekBar s){}public void onProgressChanged(SeekBar bar,int v,boolean user){refreshContrastControls();if(user)edit(()->{if(get(at()+6,3)>0)put(at()+13,2,Math.max(1,v));});}});
  setContentView(root);save.setEnabled(false);setCancelable(false);
  io.execute(()->{try(ViscaClient c=ViscaClient.scoreboardPeer(ip)){byte[] cfg=c.scoreboardConfig();ui.post(()->{if(closed)return;config=cfg;saved=cfg.clone();onOcrState.accept(cfg[1]);ready=true;syncControls();dirty();regions.invalidate();});}catch(Exception e){failure("Mettre à jour la caméra : "+e.getMessage());}});
  ui.post(tick);
 }
 @Override public void show(){super.show();getWindow().setLayout(-1,-1);}
 private void failure(String message){ui.post(()->{if(!closed){status.setText(message);busy=false;save.setEnabled(ready);}});}
 private void fit(){
  if(frame==null||videoW<=0||videoH<=0)return;
  float scale=Math.min(frame.getWidth()/(float)videoW,frame.getHeight()/(float)videoH);if(scale<=0)return;
  FrameLayout.LayoutParams p=(FrameLayout.LayoutParams)video.getLayoutParams();int w=Math.max(1,(int)(videoW*scale)),h=Math.max(1,(int)(videoH*scale));
  if(p.width!=w||p.height!=h){p.width=w;p.height=h;video.setLayoutParams(p);}regions.invalidate();
 }
 private void closePreview(){if(receiver!=0){long handle=receiver;receiver=0;NdiReceiver.close(handle);}}
 private String formatted(int n,int i){return n<0?"—":i==2?String.format(java.util.Locale.ROOT,"%02d:%02d",n/100,n%100):String.valueOf(n);}
 private boolean polling;
 private final Runnable tick=new Runnable(){public void run(){
  if(closed)return;
  if(receiver!=0&&NdiReceiver.status(receiver)==1){long dims=NdiReceiver.dimensions(receiver);int w=(int)(dims>>>32),h=(int)dims;if(w>0&&h>0&&(w!=videoW||h!=videoH)){videoW=w;videoH=h;fit();}}
  else if(videoW!=0){videoW=videoH=0;regions.invalidate();}
  if(ready&&!busy&&!polling){polling=true;io.execute(()->{try(ViscaClient c=ViscaClient.scoreboardPeer(ip)){int[] v=c.scoreboardValues();ui.post(()->{if(closed)return;polling=false;values=v;reading.setText("Domicile "+formatted(v[0],0)+"  |  Extérieur "+formatted(v[1],1)+"  |  Temps "+formatted(v[2],2)+"  |  Période "+formatted(v[3],3));regions.invalidate();});}catch(Exception e){ui.post(()->{if(closed)return;polling=false;Arrays.fill(values,-1);reading.setText("Lecture caméra indisponible");regions.invalidate();});}});}
  ui.postDelayed(this,500);
 }};
 private void diagnostic(){
  if(!ready||busy)return;
  if(!Arrays.equals(config,saved)){status.setText("Enregistre le cadrage sur la caméra avant le diagnostic.");return;}
  final int slot=selected;
  busy=true;save.setEnabled(false);status.setText("Lecture du diagnostic…");
  io.execute(()->{
   try(ViscaClient c=ViscaClient.scoreboardPeer(ip)){
    ViscaClient.ScorePreview preview=c.scoreboardPreview(slot);
    ui.post(()->{if(closed)return;busy=false;dirty();showDiagnostic(slot,preview);});
   }catch(Exception e){failure("Diagnostic : "+e.getMessage()+" (mets aussi à jour la caméra)");}
  });
 }
 private void showDiagnostic(int slot,ViscaClient.ScorePreview preview){
  int[] v=preview.info;
  LinearLayout body=new LinearLayout(getContext());body.setOrientation(LinearLayout.VERTICAL);body.setPadding(dp(16),dp(10),dp(16),dp(10));
  String state=v[0]==0?"Reconnaissance désactivée":v[6]==2?"Orientation différente":v[1]==0?"Aucune image analysée":v[2]>1500?"Dernière image trop ancienne":v[8]==0?"Zone non configurée":"Images analysées";
  String mode=v[11]==4?"police classique · clair":v[11]==5?"police classique · sombre":v[11]==2?"contraste couleur":v[11]==3?"seuil adaptatif":v[11]==1?"seuil manuel":v[11]==-1?"zone trop petite":"—";
  String[] channels={"Luminosité","Rouge","Vert","Bleu","Contraste rouge","Contraste vert","Contraste bleu"};
  String actualChannel=v[13]>=0&&v[13]<channels.length?channels[v[13]]:"—";
  TextView info=new TextView(getContext());
  info.setText(state+"\nImages : "+v[1]+" · âge : "+v[2]+" ms · "+v[3]+"×"+v[4]+" · rotation "+v[5]+"°\nChiffres : "+v[8]+" · candidat : "+formatted(v[9],slot)+" · confirmé : "+formatted(v[12],slot)+"\nSeuil : "+v[10]+" · "+mode+"\nCanal utilisé : "+actualChannel+" · chiffres "+(v[14]==1?"sombres":"clairs"));
  body.addView(info);
  TextView label=new TextView(getContext());label.setText((preview.detailed?"Aperçu du canal utilisé · ":"Aperçu de secours (HD indisponible) · ")+preview.width+" × "+preview.height+" px");body.addView(label);
  int[] gray=new int[preview.pixels.length];for(int i=0;i<gray.length;i++){int n=preview.pixels[i];gray[i]=Color.rgb(n,n,n);}
  Bitmap bmp=Bitmap.createBitmap(gray,preview.width,preview.height,Bitmap.Config.ARGB_8888);
  android.graphics.drawable.BitmapDrawable drawable=new android.graphics.drawable.BitmapDrawable(getContext().getResources(),bmp);drawable.setFilterBitmap(false);
  ImageView image=new ImageView(getContext());image.setImageDrawable(drawable);image.setScaleType(ImageView.ScaleType.FIT_CENTER);body.addView(image,new LinearLayout.LayoutParams(-1,dp(220)));
  new AlertDialog.Builder(getContext()).setTitle("Diagnostic OCR – "+NAMES[slot]).setView(body).setPositiveButton("Fermer",null).setNeutralButton("Actualiser",(d,w)->diagnostic()).show();
 }
 private void save(){
  if(!ready||busy)return;
  if(config[1]!=0&&orientation()!=0&&config[2]!=orientation()){status.setText("Orientation différente : redessine les zones");return;}
  if(config[1]!=0){boolean any=false;for(int i=0;i<4;i++){int a=3+17*i;if(config[a+12]!=0){any=true;if(i==2&&u(config[a+12])<3){status.setText("Chronomètre : choisir 3 ou 4 chiffres");return;}}}if(!any){status.setText("Trace au moins une zone avant l’activation");return;}}
  byte[] next=config.clone();busy=true;save.setEnabled(false);status.setText("Enregistrement…");
  io.execute(()->{try(ViscaClient c=ViscaClient.scoreboardPeer(ip)){c.scoreboardSet(next);byte[] actual=c.scoreboardConfig();if(!Arrays.equals(actual,next))throw new java.io.IOException("Configuration non confirmée");ui.post(()->{if(closed)return;busy=false;saved=actual;onOcrState.accept(actual[1]);dirty();});}catch(Exception e){failure("Enregistrement refusé : "+e.getMessage());}});
 }
 private android.content.SharedPreferences profiles(){return getContext().getSharedPreferences("scoreboard_profiles",Context.MODE_PRIVATE);}
 private void profile(){if(!ready||busy)return;EditText name=new EditText(getContext());name.setSingleLine(true);name.setHint("Nom de la salle / du profil");new AlertDialog.Builder(getContext()).setTitle("Sauvegarder le cadrage").setView(name).setNegativeButton("Annuler",null).setPositiveButton("Enregistrer",(d,w)->{String n=name.getText().toString().trim();if(!n.isEmpty()){profiles().edit().putString(n,android.util.Base64.encodeToString(config,android.util.Base64.NO_WRAP)).apply();status.setText("Profil enregistré : "+n);}}).show();}
 private void load(){if(!ready||busy)return;String[] names=profiles().getAll().keySet().toArray(new String[0]);Arrays.sort(names);if(names.length==0){status.setText("Aucun profil enregistré");return;}new AlertDialog.Builder(getContext()).setTitle("Charger un profil").setItems(names,(d,w)->{try{byte[] next=android.util.Base64.decode(profiles().getString(names[w],""),android.util.Base64.NO_WRAP);if(next.length!=71||next[0]!=1)throw new IllegalArgumentException();config=next;syncControls();dirty();regions.invalidate();}catch(Exception e){status.setText("Profil incompatible");}}).setNegativeButton("Annuler",null).show();}
 private void requestClose(){if(busy)return;if(ready&&!Arrays.equals(config,saved))new AlertDialog.Builder(getContext()).setTitle("Abandonner les modifications ?").setNegativeButton("Annuler",null).setPositiveButton("Fermer",(d,w)->dismiss()).show();else dismiss();}
 @Override public void onBackPressed(){requestClose();}
 @Override protected void onStop(){closed=true;ui.removeCallbacks(tick);closePreview();io.shutdownNow();super.onStop();}
 private final class Regions extends View{
  final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);float sx,sy,ex,ey;boolean dragging;
  Regions(Context c){super(c);}
  private RectF bounds(){return new RectF(video.getLeft(),video.getTop(),video.getRight(),video.getBottom());}
  private RectF rect(int a){RectF b=bounds();float x=b.left+get(a,3)*b.width()/1000,y=b.top+get(a+3,3)*b.height()/1000;return new RectF(x,y,x+get(a+6,3)*b.width()/1000,y+get(a+9,3)*b.height()/1000);}
  @Override protected void onDraw(Canvas c){super.onDraw(c);if(!ready||videoW<=0){p.setColor(Color.WHITE);p.setTextSize(dp(14));c.drawText("Aperçu NDI indisponible",dp(12),dp(24),p);return;}for(int i=0;i<4;i++){int a=3+17*i;if(config[a+12]==0)continue;RectF r=rect(a);p.setStyle(Paint.Style.STROKE);p.setStrokeWidth(dp(i==selected?3:1));p.setColor(colors[i]);c.drawRect(r,p);p.setStyle(Paint.Style.FILL);p.setTextSize(dp(13));c.drawText(NAMES[i]+" : "+formatted(values[i],i),r.left,Math.max(dp(14),r.top-3),p);}if(dragging){p.setStyle(Paint.Style.STROKE);p.setStrokeWidth(dp(2));p.setColor(colors[selected]);c.drawRect(Math.min(sx,ex),Math.min(sy,ey),Math.max(sx,ex),Math.max(sy,ey),p);p.setStyle(Paint.Style.FILL);}}
  @Override public boolean onTouchEvent(android.view.MotionEvent e){if(!ready||busy||videoW<=0)return false;RectF b=bounds();if(b.width()<2||b.height()<2)return false;float x=Math.max(b.left,Math.min(b.right,e.getX())),y=Math.max(b.top,Math.min(b.bottom,e.getY()));if(e.getAction()==MotionEvent.ACTION_DOWN){if(!b.contains(e.getX(),e.getY()))return false;sx=ex=x;sy=ey=y;dragging=true;}else if(e.getAction()==MotionEvent.ACTION_MOVE&&dragging){ex=x;ey=y;}else if(e.getAction()==MotionEvent.ACTION_UP&&dragging){dragging=false;ex=x;ey=y;drawRect(Math.round((Math.min(sx,ex)-b.left)*1000/b.width()),Math.round((Math.min(sy,ey)-b.top)*1000/b.height()),Math.round((Math.max(sx,ex)-b.left)*1000/b.width()),Math.round((Math.max(sy,ey)-b.top)*1000/b.height()));performClick();}else if(e.getAction()==MotionEvent.ACTION_CANCEL)dragging=false;invalidate();return true;}
  @Override public boolean performClick(){super.performClick();return true;}
 }
}
