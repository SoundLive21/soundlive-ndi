package fr.soundlive.tv;

import android.app.Activity;
import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioTrack;
import android.net.nsd.NsdManager;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.View;
import android.view.WindowManager;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.TextView;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity implements SurfaceHolder.Callback {
    private static native long nativeFinder(String ips);
    private static native void nativeCloseFinder(long finder);
    private static native String[] nativeSources(long finder);
    private static native long nativeOpen(long finder,String source,boolean low,Surface surface);
    private static native void nativeClose(long receiver);
    private native int nativePump(long receiver);
    private static native int[] nativeStats(long receiver);
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private NsdManager nsd;
    private WifiManager.MulticastLock multicast;
    private volatile long generation=0, surfaceEpoch=0;
    private volatile Surface surface;
    private volatile String source="", extraIps="";
    private volatile boolean low=true, muted=false, enabled=false;
    private volatile int volume=100;
    private TvRegie regie;
    private TvUpdate updater;
    private TvMedia media;
    private volatile boolean mediaMode,returnMode;
    private static final String RETURN_SOURCE="SoundLive-Retour";
    private static final String RETURN_PAGE="https://retour.soundlive.invalid/plateau";
    private volatile WebView returnView;
    private boolean returnReady=false;
    private long returnLoadAt=0;
    private volatile long returnEpoch=0;
    private boolean playingNow=false, identified=false, previewActive=false;
    private String activeSource="", waitingName="", lastRegieState="Autonome";
    private TextView regieInfo, identification;
    private Button regieButton, volumeButton;
    private SharedPreferences prefs;
    private FrameLayout root;
    private SurfaceView video;
    private LinearLayout menu;
    private WaitingScreen waiting;
    private TextView status, info, lockBanner;
    private ListView sourceList;
    private ArrayAdapter<String> adapter;
    private Button quality, sound, stop, fullscreen, quit, applyIp;
    private int consumedKey=KeyEvent.KEYCODE_UNKNOWN;
    private EditText ips;
    private boolean nativeReady=false;
    private String loadFailure="";
    private int frameWidth=0,frameHeight=0;
    // Access the audio track only from the receiver worker.
    private AudioTrack audio;
    private int audioRate=0,audioChannels=0;
    private boolean audioWasMuted=false;
    private long audioDropped=0;
    private String audioProblem="";

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        try{android.app.NotificationManager n=(android.app.NotificationManager)getSystemService(NOTIFICATION_SERVICE);if(n!=null)n.cancel(414);}catch(RuntimeException ignored){}
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        prefs=getSharedPreferences("soundlive_tv",MODE_PRIVATE);
        source=prefs.getString("source","");
        extraIps=prefs.getString("ips","");
        low=prefs.getBoolean("low",true);
        muted=prefs.getBoolean("muted",false);
        enabled=prefs.getBoolean("enabled",!source.isEmpty());
        volume=prefs.getInt("volume",100);
        regie=new TvRegie(this,prefs);
        updater=new TvUpdate(this,prefs,regie);
        nsd=(NsdManager)getSystemService(Context.NSD_SERVICE);
        try {
            System.loadLibrary("ndi");
            System.loadLibrary("soundlive_tv");
            nativeReady=true;
        } catch (LinkageError error) { loadFailure=error.getMessage(); }
        createUi();
        immersive();
        if(!nativeReady){waiting.setText("SDK NDI non disponible");status.setText(loadFailure);}
    }
    private int dp(float v){return Math.round(v*getResources().getDisplayMetrics().density);}
    private TextView label(String text,int size){
        TextView t=new TextView(this);t.setText(text);t.setTextSize(size);t.setTextColor(Color.WHITE);
        t.setPadding(dp(6),dp(4),dp(6),dp(4));return t;
    }
    private Button button(String text,Runnable action){
        Button b=new Button(this);b.setId(View.generateViewId());b.setText(text);b.setAllCaps(false);
        b.setFocusable(true);
        b.setTextColor(Color.WHITE);
        android.content.res.ColorStateList tint=new android.content.res.ColorStateList(
            new int[][]{new int[]{android.R.attr.state_focused},new int[]{}},new int[]{0xff176c9e,0xff293a48});
        b.setBackgroundTintList(tint);
        b.setOnClickListener(v->action.run());return b;
    }
    private void createUi(){
        root=new FrameLayout(this);root.setBackgroundColor(Color.BLACK);
        root.setFocusableInTouchMode(true);
        video=new SurfaceView(this);
        video.getHolder().addCallback(this);
        root.addView(video,new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER));
        createReturnView();
        waiting=new WaitingScreen(this);
        waiting.setText(waitingText());
        if(regie.paired()){
            waiting.setConnection("Vérification du rattachement…",0xffdfcbd1);
            try{waiting.setDetails(new org.json.JSONObject(prefs.getString("regie_waiting","{}")),regie.name());}
            catch(org.json.JSONException e){waiting.setDetails(null,regie.name());}
        }
        root.addView(waiting,new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER));
        media=new TvMedia(this);
        root.addView(media.view(),new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER));

        menu=new LinearLayout(this);menu.setOrientation(LinearLayout.VERTICAL);
        menu.setPadding(dp(20),dp(12),dp(20),dp(12));menu.setBackgroundColor(0xf0101820);
        FrameLayout.LayoutParams mp=new FrameLayout.LayoutParams(-1,-1);
        mp.setMargins(dp(24),dp(16),dp(24),dp(16));
        root.addView(menu,mp);
        TextView heading=label("SoundLive TV  ·  "+BuildConfig.VERSION_NAME,23);heading.setTypeface(null,android.graphics.Typeface.BOLD);
        menu.addView(heading);
        status=label("Recherche de sources…",16);menu.addView(status);
        info=label(Build.MODEL+"  ·  Android "+Build.VERSION.RELEASE+"  ·  "+String.join(" / ",Build.SUPPORTED_ABIS),12);
        menu.addView(info);
        regieInfo=label("Autonome",13);menu.addView(regieInfo);
        lockBanner=label("Verrouillé par la régie — commandes locales désactivées",16);
        lockBanner.setTypeface(null,android.graphics.Typeface.BOLD);
        lockBanner.setGravity(Gravity.CENTER);lockBanner.setBackgroundColor(0xff9f2438);
        lockBanner.setPadding(dp(8),dp(8),dp(8),dp(8));
        lockBanner.setVisibility(View.GONE);menu.addView(lockBanner);
        LinearLayout row=new LinearLayout(this);row.setGravity(Gravity.CENTER_VERTICAL);
        quality=button(low?"Qualité : Low":"Qualité : High",()->{
            if(regie.locked())return;
            low=!low;localChanged();
        });
        sound=button(muted?"Son coupé":"Son actif",()->{
            if(regie.locked())return;
            muted=!muted;localChanged();
        });
        row.addView(quality,new LinearLayout.LayoutParams(0,-2,1));
        row.addView(sound,new LinearLayout.LayoutParams(0,-2,1));
        stop=button(enabled?"Arrêter":"Reprendre",()->{if(regie.locked()||(source.isEmpty()&&!mediaMode))return;enabled=!enabled;localChanged();});
        fullscreen=button("Plein écran",()->showMenu(false));
        quit=button("Quitter",()->{if(regie.canQuit())finish();});
        row.addView(stop,new LinearLayout.LayoutParams(0,-2,1));
        row.addView(fullscreen,new LinearLayout.LayoutParams(0,-2,1));
        row.addView(quit,new LinearLayout.LayoutParams(0,-2,1));
        menu.addView(row);

        LinearLayout ipRow=new LinearLayout(this);
        ips=new EditText(this);ips.setId(View.generateViewId());ips.setSingleLine(true);ips.setText(extraIps);
        ips.setTextColor(Color.WHITE);ips.setHintTextColor(0xff9aaab7);
        ips.setHint("IP source NDI facultative (ex. 192.168.56.10)");
        ips.setInputType(android.text.InputType.TYPE_CLASS_TEXT);
        ipRow.addView(ips,new LinearLayout.LayoutParams(0,-2,1));
        applyIp=button("Appliquer",()->{
            if(regie.locked())return;
            String v=ips.getText().toString().trim();
            if(!v.isEmpty()&&!v.matches("[0-9., ]{1,160}")){ips.setError("Adresse(s) IPv4 séparées par une virgule");return;}
            extraIps=v;prefs.edit().putString("ips",v).apply();
            ((android.view.inputmethod.InputMethodManager)getSystemService(INPUT_METHOD_SERVICE)).hideSoftInputFromWindow(ips.getWindowToken(),0);
            applyIp.requestFocus();
        });
        ipRow.addView(applyIp);
        volumeButton=button("Volume : "+volume+" %",this::volumeDialog);
        regieButton=button("Régie",this::regieDialog);
        ipRow.addView(volumeButton);ipRow.addView(regieButton);
        menu.addView(ipRow);
        menu.addView(label("Sources NDI — choisir avec les flèches et OK",14));
        adapter=new ArrayAdapter<>(this,android.R.layout.simple_list_item_activated_1,new ArrayList<>());
        sourceList=new ListView(this);sourceList.setId(View.generateViewId());sourceList.setAdapter(adapter);
        sourceList.setFocusable(true);
        sourceList.setSelector(new android.graphics.drawable.ColorDrawable(0xff176c9e));
        sourceList.setDrawSelectorOnTop(false);
        sourceList.setChoiceMode(ListView.CHOICE_MODE_SINGLE);
        sourceList.setOnItemClickListener((parent,v,pos,id)->{
            if(regie.locked())return;
            if(regie.offlineFallback()&&mediaMode)media.detach();
            source=adapter.getItem(pos);enabled=true;localChanged();
            waiting.setText(waitingText());waiting.setVisibility(View.VISIBLE);
            showMenu(false);
        });
        menu.addView(sourceList,new LinearLayout.LayoutParams(-1,0,1));
        Button[] options={quality,sound,stop,fullscreen,quit};
        for(int i=0;i<options.length;i++){
            options[i].setNextFocusLeftId(options[Math.max(0,i-1)].getId());
            options[i].setNextFocusRightId(options[Math.min(options.length-1,i+1)].getId());
            options[i].setNextFocusUpId(options[i].getId());
            options[i].setNextFocusDownId(i<2?ips.getId():i==2?applyIp.getId():i==3?volumeButton.getId():regieButton.getId());
        }
        ips.setNextFocusUpId(quality.getId());
        ips.setNextFocusDownId(sourceList.getId());
        applyIp.setNextFocusUpId(quality.getId());
        applyIp.setNextFocusLeftId(ips.getId());
        applyIp.setNextFocusDownId(sourceList.getId());
        ips.setNextFocusRightId(applyIp.getId());applyIp.setNextFocusRightId(volumeButton.getId());
        volumeButton.setNextFocusLeftId(applyIp.getId());volumeButton.setNextFocusRightId(regieButton.getId());
        regieButton.setNextFocusLeftId(volumeButton.getId());volumeButton.setNextFocusUpId(fullscreen.getId());regieButton.setNextFocusUpId(fullscreen.getId());
        volumeButton.setNextFocusDownId(sourceList.getId());regieButton.setNextFocusDownId(sourceList.getId());
        sourceList.setNextFocusUpId(quality.getId());
        menu.addView(label("↑ depuis la première source : options · OK / Retour / Menu : réglages en plein écran.",12));
        identification=label("",40);identification.setGravity(Gravity.CENTER);identification.setBackgroundColor(0xe0176c9e);
        identification.setVisibility(View.GONE);identification.setClickable(false);
        root.addView(identification,new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER));
        setContentView(root);
        updateControls();
        root.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob)->fitVideo());
        showMenu(!regie.paired()&&source.isEmpty());
    }
    private void createReturnView(){
        try{
            WebView web=new WebView(this);
            web.setBackgroundColor(Color.BLACK);
            web.setFocusable(false);web.setFocusableInTouchMode(false);
            web.getSettings().setJavaScriptEnabled(true);
            web.getSettings().setAllowFileAccess(false);
            web.getSettings().setAllowContentAccess(false);
            web.getSettings().setCacheMode(android.webkit.WebSettings.LOAD_NO_CACHE);
            web.getSettings().setMixedContentMode(android.webkit.WebSettings.MIXED_CONTENT_NEVER_ALLOW);
            web.setWebViewClient(new WebViewClient(){
                @Override public boolean shouldOverrideUrlLoading(WebView v,WebResourceRequest request){return !RETURN_PAGE.equals(request.getUrl().toString());}
                @Override public WebResourceResponse shouldInterceptRequest(WebView v,WebResourceRequest request){
                    String url=request.getUrl().toString();
                    boolean state=(RETURN_PAGE+"/state").equals(url);
                    if(!"GET".equals(request.getMethod())||(!state&&!RETURN_PAGE.equals(url))||!returnMode)
                        return response("text/plain",403,"Forbidden",new byte[0]);
                    long epoch=returnEpoch;
                    try{
                        byte[] body=regie.returnResource(state);
                        if(state){
                            org.json.JSONObject data=new org.json.JSONObject(new String(body,StandardCharsets.UTF_8));
                            if(!data.has("server_time"))throw new java.io.IOException("État Retour invalide");
                            runOnUiThread(()->{
                                if(returnMode&&returnEpoch==epoch&&returnView!=null){
                                    returnReady=true;playingNow=true;activeSource=RETURN_SOURCE;
                                    waiting.setVisibility(View.GONE);status.setText("SoundLive-Retour · Lecture");
                                }
                            });
                        }
                        return response(state?"application/json":"text/html",200,"OK",body);
                    }catch(Exception e){
                        return response("text/plain",503,"Unavailable",new byte[0]);
                    }
                }
            });
            web.setVisibility(View.GONE);
            returnView=web;
            root.addView(web,new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER));
        }catch(RuntimeException|LinkageError e){returnView=null;android.util.Log.w("SoundLiveTV","WebView Retour indisponible",e);}
    }
    private static WebResourceResponse response(String mime,int code,String reason,byte[] body){
        return new WebResourceResponse(mime,"UTF-8",code,reason,java.util.Collections.singletonMap("Cache-Control","no-store"),new ByteArrayInputStream(body));
    }
    void syncReturn(){
        if(returnView==null||waiting==null)return;
        boolean wanted=enabled&&!mediaMode&&RETURN_SOURCE.equals(source);
        if(wanted!=returnMode){
            returnMode=wanted;returnEpoch++;returnReady=false;returnLoadAt=0;playingNow=false;activeSource="";
            if(!wanted){
                returnView.stopLoading();returnView.setVisibility(View.GONE);
                video.setVisibility(mediaMode?View.INVISIBLE:View.VISIBLE);
                if(!mediaMode){waiting.setText(waitingText());waiting.setVisibility(View.VISIBLE);}
                return;
            }
        }
        if(!wanted)return;
        video.setVisibility(View.INVISIBLE);returnView.setVisibility(View.VISIBLE);
        long now=SystemClock.elapsedRealtime();
        if(regie.hasReturnPath()&&!returnReady&&(returnLoadAt==0||now-returnLoadAt>=12000)){
            returnLoadAt=now;returnView.loadUrl(RETURN_PAGE);
        }
        if(returnReady){playingNow=true;activeSource=RETURN_SOURCE;waiting.setVisibility(View.GONE);}
        else{waiting.setText(waitingText());waiting.setVisibility(View.VISIBLE);}
    }
    private void localChanged(){saveSettings();updateControls();regie.changed();
        media.settings();syncReturn();
        if(!enabled&&!mediaMode){playingNow=false;activeSource="";waiting.setText(waitingText());waiting.setVisibility(View.VISIBLE);}
    }
    private void saveSettings(){
        prefs.edit().putString("source",source).putBoolean("enabled",enabled).putBoolean("low",low)
            .putBoolean("muted",muted).putInt("volume",volume).apply();
    }
    private void updateControls(){
        boolean allowed=!regie.locked();
        boolean offline=regie.offlineFallback();
        lockBanner.setVisibility(!allowed||offline?View.VISIBLE:View.GONE);
        lockBanner.setText(offline?"Régie indisponible — commandes locales temporaires":"Verrouillé par la régie — commandes locales désactivées");
        lockBanner.setBackgroundColor(offline?0xff8a561d:0xff9f2438);
        quality.setText(low?"Qualité : Low":"Qualité : High");
        sound.setText(muted?"Son coupé":"Son actif");
        stop.setText(enabled?"Arrêter":"Reprendre");
        volumeButton.setText("Volume : "+volume+" %");
        for(View v:new View[]{quality,sound,stop,volumeButton,ips,applyIp,sourceList})v.setEnabled(allowed);
        quit.setEnabled(regie.canQuit());
        if(!allowed&&menu.getVisibility()==View.VISIBLE&&!menu.hasFocus())regieButton.requestFocus();
    }
    private String waitingText(){return enabled?(RETURN_SOURCE.equals(source)?"En attente du retour plateau":"En attente du flux vidéo"):"Diffusion arrêtée";}
    void setWaitingDetails(org.json.JSONObject details,String fallback){
        if(details==null){prefs.edit().remove("regie_waiting").apply();}
        else if(!details.toString().equals(prefs.getString("regie_waiting",""))){prefs.edit().putString("regie_waiting",details.toString()).apply();}
        waiting.setDetails(details,fallback);
    }
    void regieState(String text,boolean locked){
        lastRegieState=text;regieInfo.setText(text);updateControls();
        if(text.startsWith("Régie connectée"))waiting.setConnection("Lecteur rattaché à la régie",0xff95e6b3);
        else if(text.startsWith("Vérification")||text.startsWith("Association en cours"))waiting.setConnection("Vérification du rattachement…",0xffdfcbd1);
        else if(regie.paired())waiting.setConnection("Régie indisponible · commandes locales temporaires",0xffffc78a);
        else waiting.setConnection("Lecteur non associé à la régie",0xffffacb8);
    }
    void updateReport(org.json.JSONObject report)throws org.json.JSONException{updater.report(report);media.report(report);}
    void updateMedia(org.json.JSONObject config,org.json.JSONArray catalog,String revision,TvMedia.Download source){
        media.configure(config,catalog,revision,source);
    }
    void clearMedia(){media.detach();}
    void mediaMode(boolean active){
        if(mediaMode==active)return;
        mediaMode=active;playingNow=false;activeSource="";
        video.setVisibility(active?View.INVISIBLE:View.VISIBLE);
        waiting.setVisibility(active?View.GONE:View.VISIBLE);
        waiting.setText(waitingText());syncReturn();
    }
    boolean mediaEnabled(){return enabled;}
    float mediaVolume(){return muted?0:volume/100f;}
    void remoteUpdate(org.json.JSONObject request,TvUpdate.Download source){updater.remote(request,source);}
    void standaloneUpdate(){updater.start();}
    boolean updateVisible(){return previewActive&&!isFinishing()&&!isDestroyed();}
    void regieNotice(String text){android.widget.Toast.makeText(this,text,android.widget.Toast.LENGTH_LONG).show();}
    private void restartPermission(){
        if(TvUpdate.deviceOwner(this)||android.provider.Settings.canDrawOverlays(this)){
            regieNotice("Relance après mise à jour autorisée");return;
        }
        new android.app.AlertDialog.Builder(this).setTitle("Relance après mise à jour")
            .setMessage("Pour permettre à SoundLive TV de rouvrir son lecteur après le remplacement de l’APK, Android peut demander l’autorisation d’affichage par-dessus les autres applications. Aucun affichage flottant n’est utilisé. Cette autorisation est facultative et ne supprime pas la confirmation d’installation sur Android 11.")
            .setNegativeButton("Annuler",null).setPositiveButton("Autoriser",(d,w)->{
                try{startActivity(new android.content.Intent(android.provider.Settings.ACTION_MANAGE_OVERLAY_PERMISSION,android.net.Uri.parse("package:"+getPackageName())));}
                catch(RuntimeException e){regieNotice("Cette autorisation n’est pas disponible sur ce téléviseur");}
            }).show();
    }
    private void regieDialog(){
        if(regie.paired()){
            android.app.AlertDialog.Builder d=new android.app.AlertDialog.Builder(this).setTitle("Régie SoundLive")
                .setMessage(lastRegieState+"\n"+regie.name()+"\n"+regie.address()+"\n"+(TvUpdate.deviceOwner(this)?"Installation silencieuse : appareil administré":Build.VERSION.SDK_INT>=31?"Installation silencieuse : selon autorisation Android":"Installation : confirmation Android requise")+"\nRelance après MAJ : "+(TvInstallReceiver.restartAllowed(this)?"autorisée":"autorisation requise")+"\n"+prefs.getString("tv_restart_status","")).setPositiveButton("Fermer",null)
                .setNegativeButton("Relance après MAJ",(dialog,which)->restartPermission());
            if(regie.canDetach())d.setNeutralButton("Mode autonome",(dialog,which)->new android.app.AlertDialog.Builder(this)
                .setTitle("Dissocier cette télévision ?").setMessage("La lecture locale continue. Supprime ensuite l’ancienne fiche depuis la régie.")
                .setNegativeButton("Annuler",null).setPositiveButton("Dissocier",(x,y)->regie.detach()).show());
            d.show();return;
        }
        LinearLayout form=new LinearLayout(this);form.setOrientation(LinearLayout.VERTICAL);form.setPadding(dp(20),dp(10),dp(20),dp(10));
        EditText address=new EditText(this);address.setSingleLine(true);address.setHint("IPv4 de la régie (ex. 10.10.2.161)");
        address.setInputType(android.text.InputType.TYPE_CLASS_TEXT|android.text.InputType.TYPE_TEXT_VARIATION_URI);
        address.setText(regie.address().replace("http://",""));
        EditText code=new EditText(this);code.setSingleLine(true);code.setHint("Code d’association");
        code.setInputType(android.text.InputType.TYPE_CLASS_TEXT|android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD);
        TextView explanation=new TextView(this);explanation.setText("Découverte : port HTTP 8765. Association et commandes sécurisées automatiquement en HTTPS. Régie 1.4.218 minimum.");form.addView(explanation);form.addView(address);form.addView(code);
        new android.app.AlertDialog.Builder(this).setTitle("Associer à la régie").setView(form)
            .setNeutralButton("Relance après MAJ",(d,w)->restartPermission())
            .setNegativeButton("Annuler",null).setPositiveButton("Associer",(d,w)->regie.pair(address.getText().toString(),code.getText().toString().trim())).show();
    }
    private void volumeDialog(){
        if(regie.locked())return;
        LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(20),dp(10),dp(20),dp(10));
        TextView value=label(volume+" %",18);
        android.widget.SeekBar bar=new android.widget.SeekBar(this);bar.setMax(100);bar.setProgress(volume);bar.setKeyProgressIncrement(5);bar.setFocusable(true);
        bar.setOnSeekBarChangeListener(new android.widget.SeekBar.OnSeekBarChangeListener(){
            public void onProgressChanged(android.widget.SeekBar s,int progress,boolean user){value.setText(progress+" %");}
            public void onStartTrackingTouch(android.widget.SeekBar s){}
            public void onStopTrackingTouch(android.widget.SeekBar s){}
        });
        box.addView(value);box.addView(bar);
        android.app.AlertDialog dialog=new android.app.AlertDialog.Builder(this).setTitle("Volume NDI").setView(box)
            .setNegativeButton("Annuler",null).setPositiveButton("Appliquer",(d,w)->{if(!regie.locked()){volume=bar.getProgress();localChanged();}}).create();
        dialog.show();bar.requestFocus();
    }
    org.json.JSONObject controlOptions(){
        try{return new org.json.JSONObject().put("source",source.isEmpty()?"Aucune source":source)
            .put("bandwidth",low?"1":"0").put("volume",volume).put("enabled",enabled&&(mediaMode||!source.isEmpty())).put("muted",muted);}
        catch(org.json.JSONException e){throw new IllegalStateException(e);}
    }
    void applyRegieOptions(org.json.JSONObject o){
        String next=o.optString("source","");
        if("Aucune source".equals(next))next="";
        boolean nextEnabled=o.optBoolean("enabled",false),nextLow="1".equals(o.optString("bandwidth","1"));
        boolean changed=!source.equals(next)||enabled!=nextEnabled||low!=nextLow;
        source=next;enabled=nextEnabled;low=nextLow;muted=o.optBoolean("muted",false);
        if(changed&&!mediaMode){playingNow=false;activeSource="";waiting.setText(waitingText());waiting.setVisibility(View.VISIBLE);}
        volume=Math.max(0,Math.min(100,o.optInt("volume",100)));
        saveSettings();updateControls();media.settings();syncReturn();
        int index=adapter.getPosition(source);if(index>=0)sourceList.setItemChecked(index,true);else sourceList.clearChoices();
    }
    void identify(boolean show,String name){
        waitingName=name;identified=show;
        identification.setText(name.isEmpty()?"SoundLive TV":name);
        identification.setVisibility(show?View.VISIBLE:View.GONE);
    }
    org.json.JSONObject readerReport(){
        try{
            org.json.JSONArray sources=new org.json.JSONArray();
            for(int i=0;i<adapter.getCount()&&sources.length()<32;i++)if(!RETURN_SOURCE.equals(adapter.getItem(i)))sources.put(adapter.getItem(i));
            android.util.DisplayMetrics metrics=new android.util.DisplayMetrics();
            getWindowManager().getDefaultDisplay().getRealMetrics(metrics);
            org.json.JSONObject display=new org.json.JSONObject().put("width",Math.max(1,metrics.widthPixels)).put("height",Math.max(1,metrics.heightPixels))
                .put("model",Build.MODEL).put("connector","Écran intégré").put("estimated",true);
            org.json.JSONObject output=new org.json.JSONObject(display.toString()).put("id","0").put("playing",playingNow&&enabled);
            org.json.JSONObject result=new org.json.JSONObject().put("sources",sources).put("display",display)
                .put("outputs",new org.json.JSONArray().put(output)).put("state",!enabled?"Arrêté":playingNow?"Lecture":"En attente")
                .put("active_source",playingNow&&enabled?activeSource:org.json.JSONObject.NULL)
                .put("identification",new org.json.JSONObject().put("visible",identified))
                .put("display_capture",previewActive&&root.getWidth()>0&&root.getHeight()>0)
                .put("display_preview_kind","player").put("capture_needs_consent",false).put("return_supported",returnView!=null);
            return result;
        }catch(org.json.JSONException e){throw new IllegalStateException(e);}
    }
    // On-demand capture of this Activity only; never Android's home screen or other apps.
    java.util.concurrent.CompletableFuture<android.graphics.Bitmap> capturePreview(){
        java.util.concurrent.CompletableFuture<android.graphics.Bitmap> result=new java.util.concurrent.CompletableFuture<>();
        runOnUiThread(()->{
            if(!previewActive||root.getWidth()<1||root.getHeight()<1){result.completeExceptionally(new IllegalStateException("Application TV non affichée"));return;}
            int rw=root.getWidth(),rh=root.getHeight();
            double factor=Math.min(240.0/rw,135.0/rh);
            int w=Math.max(1,(int)Math.round(rw*factor)),h=Math.max(1,(int)Math.round(rh*factor));
            android.graphics.Bitmap image=android.graphics.Bitmap.createBitmap(w,h,android.graphics.Bitmap.Config.ARGB_8888);
            image.eraseColor(Color.BLACK);
            if(returnMode||mediaMode||waiting.getVisibility()==View.VISIBLE||!playingNow){
                finishPreview(result,image,null,rw,rh,0,0);return;
            }
            if(!video.getHolder().getSurface().isValid()||video.getWidth()<1||video.getHeight()<1){
                image.recycle();result.completeExceptionally(new IllegalStateException("Signal vidéo non disponible"));return;
            }
            int vx=Math.round(video.getLeft()*w/(float)rw),vy=Math.round(video.getTop()*h/(float)rh);
            int vw=Math.max(1,Math.round(video.getWidth()*w/(float)rw)),vh=Math.max(1,Math.round(video.getHeight()*h/(float)rh));
            android.graphics.Bitmap frame=android.graphics.Bitmap.createBitmap(vw,vh,android.graphics.Bitmap.Config.ARGB_8888);
            try{
                android.view.PixelCopy.request(video,frame,code->{
                    if(code!=android.view.PixelCopy.SUCCESS||!previewActive||root.getWidth()!=rw||root.getHeight()!=rh){
                        frame.recycle();image.recycle();result.completeExceptionally(new IllegalStateException("Capture vidéo indisponible ("+code+")"));return;
                    }
                    finishPreview(result,image,frame,rw,rh,vx,vy);
                },new android.os.Handler(android.os.Looper.getMainLooper()));
            }catch(RuntimeException e){frame.recycle();image.recycle();result.completeExceptionally(e);}
        });
        return result;
    }
    private void finishPreview(java.util.concurrent.CompletableFuture<android.graphics.Bitmap> result,android.graphics.Bitmap image,android.graphics.Bitmap frame,int rw,int rh,int vx,int vy){
        try{
            if(!previewActive||result.isCancelled())throw new IllegalStateException("Application TV non affichée");
            android.graphics.Canvas c=new android.graphics.Canvas(image);
            if(frame!=null)c.drawBitmap(frame,vx,vy,null);
            c.scale(image.getWidth()/(float)rw,image.getHeight()/(float)rh);
            // SurfaceView uses a separate surface; compose actual rendered overlays above it.
            if(mediaMode)media.drawPreview(c);
            else if(returnMode){drawPreviewLayer(c,returnView);drawPreviewLayer(c,waiting);}
            else if(waiting.getVisibility()==View.VISIBLE||!playingNow)drawPreviewLayer(c,waiting);
            else if(frame==null)throw new IllegalStateException("Signal vidéo en cours de reprise");
            drawPreviewLayer(c,menu);drawPreviewLayer(c,identification);
            if(!result.complete(image))image.recycle();
        }catch(RuntimeException e){image.recycle();result.completeExceptionally(e);}
        finally{if(frame!=null)frame.recycle();}
    }
    private static void drawPreviewLayer(android.graphics.Canvas c,View layer){
        if(layer.getVisibility()!=View.VISIBLE)return;
        c.save();c.translate(layer.getLeft(),layer.getTop());layer.draw(c);c.restore();
    }
    private void fitVideo(){
        int w=root.getWidth(),h=root.getHeight();
        if(w<=0||h<=0||frameWidth<=0||frameHeight<=0)return;
        double scale=Math.min((double)w/frameWidth,(double)h/frameHeight);
        int targetW=Math.max(1,(int)Math.round(frameWidth*scale)),targetH=Math.max(1,(int)Math.round(frameHeight*scale));
        FrameLayout.LayoutParams p=(FrameLayout.LayoutParams)video.getLayoutParams();
        if(p.width!=targetW||p.height!=targetH){
            p.width=targetW;p.height=targetH;p.gravity=Gravity.CENTER;video.setLayoutParams(p);
        }
    }
    private void immersive(){
        getWindow().getDecorView().setSystemUiVisibility(
            View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY|View.SYSTEM_UI_FLAG_FULLSCREEN|View.SYSTEM_UI_FLAG_HIDE_NAVIGATION|
            View.SYSTEM_UI_FLAG_LAYOUT_STABLE|View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN|View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
    }
    private void showMenu(boolean show){
        menu.setVisibility(show?View.VISIBLE:View.GONE);
        if(show){(regie.locked()?regieButton:quality).requestFocus();menu.post(()->{if(menu.getVisibility()==View.VISIBLE&&!menu.hasFocus())(regie.locked()?regieButton:quality).requestFocus();});}
        else root.requestFocus();
        immersive();
    }
    @Override public boolean dispatchKeyEvent(KeyEvent e){
        int key=e.getKeyCode();
        if(e.getAction()==KeyEvent.ACTION_UP&&key==consumedKey){
            consumedKey=KeyEvent.KEYCODE_UNKNOWN;
            return true;
        }
        if(e.getAction()==KeyEvent.ACTION_DOWN){
            if(key==consumedKey)return true;
            boolean showing=menu.getVisibility()==View.VISIBLE;
            if(key==KeyEvent.KEYCODE_BACK||key==KeyEvent.KEYCODE_MENU||
                (!showing&&(key==KeyEvent.KEYCODE_DPAD_CENTER||key==KeyEvent.KEYCODE_ENTER))){
                if(e.getRepeatCount()==0){consumedKey=key;showMenu(!showing);}
                return true;
            }
            if(showing&&key==KeyEvent.KEYCODE_DPAD_UP&&sourceList.hasFocus()&&sourceList.getSelectedItemPosition()<=0){
                consumedKey=key;quality.requestFocus();return true;
            }
            if(showing&&key==KeyEvent.KEYCODE_DPAD_DOWN&&!regie.locked()&&(ips.hasFocus()||applyIp.hasFocus()||volumeButton.hasFocus()||regieButton.hasFocus())&&adapter.getCount()>0){
                consumedKey=key;
                sourceList.requestFocus();
                int selected=adapter.getPosition(source);
                sourceList.setSelection(selected>=0?selected:0);
                return true;
            }
        }
        return super.dispatchKeyEvent(e);
    }
    @Override public void surfaceCreated(SurfaceHolder h){surface=h.getSurface();surfaceEpoch++;}
    @Override public void surfaceChanged(SurfaceHolder h,int format,int w,int height){surface=h.getSurface();}
    @Override public void surfaceDestroyed(SurfaceHolder h){surface=null;surfaceEpoch++;}
    @Override protected void onStart(){
        super.onStart();
        previewActive=true;
        regie.start();
        media.start();
        if(returnView!=null)returnView.onResume();syncReturn();
        updater.start();
        if(!nativeReady)return;
        try{
            WifiManager wifi=(WifiManager)getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            if(wifi!=null){multicast=wifi.createMulticastLock("SoundLiveTV-NDI");multicast.setReferenceCounted(false);multicast.acquire();}
        }catch(RuntimeException ignored){}
        long gen=++generation;
        worker.execute(()->receive(gen));
    }
    @Override protected void onStop(){
        previewActive=false;
        media.stop();
        if(returnView!=null)returnView.onPause();
        regie.stop();generation++;playingNow=false;
        if(multicast!=null){try{if(multicast.isHeld())multicast.release();}catch(RuntimeException ignored){}multicast=null;}
        super.onStop();
    }
    @Override protected void onResume(){super.onResume();TvInstallReceiver.confirmResumed(this);if(updater!=null)updater.resumed();}
    @Override protected void onActivityResult(int request,int result,android.content.Intent data){super.onActivityResult(request,result,data);if(updater!=null)updater.activityResult(request,result);}
    @Override protected void onDestroy(){generation++;returnEpoch++;if(returnView!=null){root.removeView(returnView);returnView.destroy();returnView=null;}regie.close();updater.close();media.close();worker.shutdown();super.onDestroy();}
    @Override public void onWindowFocusChanged(boolean focus){super.onWindowFocusChanged(focus);if(focus)immersive();}
    private void ui(long gen,Runnable action){runOnUiThread(()->{if(generation==gen)action.run();});}
    private void list(long gen,String[] names){
        final List<String> sorted=new ArrayList<>(Arrays.asList(names));
        sorted.removeIf(x->x==null||x.isEmpty()||RETURN_SOURCE.equals(x));
        sorted.sort(String.CASE_INSENSITIVE_ORDER);
        if(returnView!=null&&regie.paired())sorted.add(0,RETURN_SOURCE);
        ui(gen,()->{
            List<String> current=new ArrayList<>();
            for(int i=0;i<adapter.getCount();i++)current.add(adapter.getItem(i));
            if(!sorted.equals(current)){
                String focused=sourceList.getSelectedItem() instanceof String?(String)sourceList.getSelectedItem():source;
                adapter.clear();adapter.addAll(sorted);adapter.notifyDataSetChanged();
                int pos=sorted.indexOf(focused);
                if(sourceList.hasFocus()){
                    if(sorted.isEmpty())quality.requestFocus();
                    else sourceList.setSelection(pos>=0?pos:0);
                }
            }
            int selected=sorted.indexOf(source);
            if(selected>=0)sourceList.setItemChecked(selected,true);
            else sourceList.clearChoices();
        });
    }
    private void receive(long gen){
        long finder=0,recv=0,lastScan=0,lastStats=0,lastFrame=0,lastTry=0,epoch=-1;
        long disconnectedSince=-1;
        int previousRendered=0,reconnects=0;
        String finderIps=null,selected=null;
        boolean selectedLow=true;
        Surface selectedSurface=null;
        try{
            while(generation==gen){
                long now=SystemClock.elapsedRealtime();
                String requestedIps=extraIps,requested=enabled&&!mediaMode&&!RETURN_SOURCE.equals(source)?source:"";
                Surface target=surface;
                if(finder==0||!requestedIps.equals(finderIps)){
                    if(recv!=0){nativeClose(recv);recv=0;}
                    releaseAudio();
                    if(finder!=0){nativeCloseFinder(finder);finder=0;}
                    finder=nativeFinder(requestedIps);
                    if(finder==0){ui(gen,()->{status.setText("Initialisation NDI impossible");waiting.setText("NDI non compatible ou indisponible");waiting.setVisibility(View.VISIBLE);});return;}
                    finderIps=requestedIps;lastScan=0;lastTry=0;lastFrame=0;lastStats=0;disconnectedSince=-1;previousRendered=0;
                }
                if(now-lastScan>=1000||lastScan==0){
                    String[] names=nativeSources(finder);if(names!=null)list(gen,names);
                    lastScan=now;
                }
                long currentEpoch=surfaceEpoch;
                boolean changed=!requested.equals(selected)||selectedLow!=low||target!=selectedSurface||epoch!=currentEpoch;
                if(changed){
                    if(recv!=0){nativeClose(recv);recv=0;}
                    releaseAudio();
                    selected=requested;selectedLow=low;selectedSurface=target;epoch=currentEpoch;
                    lastTry=0;lastFrame=0;lastStats=0;previousRendered=0;disconnectedSince=-1;reconnects=0;
                    final String name=selected;
                    ui(gen,()->{if(mediaMode||returnMode||RETURN_SOURCE.equals(source)||!(enabled?source:"").equals(name))return;playingNow=false;activeSource="";waiting.setText(waitingText());waiting.setVisibility(View.VISIBLE);});
                }
                if(recv==0&&!requested.isEmpty()&&target!=null&&target.isValid()&&(lastTry==0||now-lastTry>=1000)){
                    lastTry=now;recv=nativeOpen(finder,requested,selectedLow,target);previousRendered=0;lastStats=0;disconnectedSince=-1;
                }
                if(recv!=0){
                    int result=nativePump(recv);
                    if(result==1)lastFrame=SystemClock.elapsedRealtime();
                    if(result<0){
                        android.util.Log.w("SoundLiveTV","Erreur transport NDI, nouvelle connexion : "+selected);
                        nativeClose(recv);recv=0;releaseAudio();lastTry=SystemClock.elapsedRealtime();lastFrame=0;lastStats=0;disconnectedSince=-1;reconnects++;
                    }
                }else SystemClock.sleep(80);
                now=SystemClock.elapsedRealtime();
                if(lastStats==0||now-lastStats>=1000){
                    int[] s=recv==0?null:nativeStats(recv);
                    // Screen Capture may send frames only on a change: never reconnect merely because the image is static.
                    final boolean hasConnection=s!=null&&s.length>7&&s[7]>0;
                    if(recv!=0&&s!=null&&s.length>7&&!hasConnection){
                        if(disconnectedSince<0)disconnectedSince=now;
                        if(now-disconnectedSince>=5000){
                            android.util.Log.w("SoundLiveTV","Transport NDI absent depuis 5 s, reconnexion : "+selected);
                            nativeClose(recv);recv=0;releaseAudio();lastTry=now;lastFrame=0;lastStats=0;disconnectedSince=-1;reconnects++;continue;
                        }
                    }else disconnectedSince=-1;
                    final boolean playing=lastFrame>0&&(hasConnection||now-lastFrame<5000);
                    final int retries=reconnects;
                    final double fps=s!=null&&lastStats!=0?1000.0*(s[5]-previousRendered)/Math.max(1,now-lastStats):0;
                    previousRendered=s==null?0:s[5];lastStats=now;
                    final String name=selected,mode=selectedLow?"Low":"High";
                    final long lostAudio=audioDropped;
                    final String soundError=audioProblem;
                    ui(gen,()->{
                        if(mediaMode||returnMode||RETURN_SOURCE.equals(source)||!(enabled?source:"").equals(name))return;
                        playingNow=playing;activeSource=playing?name:"";
                        waiting.setVisibility(playing?View.GONE:View.VISIBLE);
                        if(!playing)waiting.setText(waitingText());
                        if(s!=null&&s[0]>0&&s[1]>0){
                            frameWidth=s[0];frameHeight=s[1];fitVideo();
                            status.setText(String.format(Locale.FRANCE,"%s · %s · %d × %d · %.1f FPS affichés · %d images non affichées · %d échantillons audio ignorés%s",
                                playing?"Lecture":"Signal interrompu",mode,s[0],s[1],fps,s[6],lostAudio,(soundError.isEmpty()?"":" · "+soundError)+(retries>0?" · Reconnexions : "+retries:"")));
                        }else status.setText(name.isEmpty()?"Choisir une source NDI":("Recherche / connexion · "+name+" · "+mode+(retries>0?" · Reconnexions : "+retries:"")));
                    });
                }
            }
        }catch(RuntimeException|LinkageError error){
            ui(gen,()->{if(mediaMode||returnMode)return;status.setText("Erreur NDI : "+error.getMessage());waiting.setText("Lecture interrompue");waiting.setVisibility(View.VISIBLE);showMenu(true);});
        }finally{
            releaseAudio();
            if(recv!=0)nativeClose(recv);
            if(finder!=0)nativeCloseFinder(finder);
        }
    }
    // Called by nativePump on the worker thread, never the main UI thread.
    private void onPcm(short[] samples,int rate,int channels){
        if(muted||mediaMode||returnMode){
            if(!audioWasMuted&&audio!=null){try{audio.pause();audio.flush();}catch(IllegalStateException ignored){}}
            audioWasMuted=true;return;
        }
        try{
            if(audio==null||rate!=audioRate||channels!=audioChannels){
                releaseAudio();
                int mask=channels==1?AudioFormat.CHANNEL_OUT_MONO:AudioFormat.CHANNEL_OUT_STEREO;
                int minimum=AudioTrack.getMinBufferSize(rate,mask,AudioFormat.ENCODING_PCM_16BIT);
                if(minimum<=0){audioProblem="Format audio non pris en charge";return;}
                audio=new AudioTrack.Builder().setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_MOVIE).build())
                    .setAudioFormat(new AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(rate).setChannelMask(mask).build())
                    .setBufferSizeInBytes(Math.max(minimum,rate*channels*2/12)).setTransferMode(AudioTrack.MODE_STREAM).build();
                if(audio.getState()!=AudioTrack.STATE_INITIALIZED){releaseAudio();audioProblem="Audio indisponible";return;}
                audioRate=rate;audioChannels=channels;audio.play();audioProblem="";
            }else if(audioWasMuted||audio.getPlayState()!=AudioTrack.PLAYSTATE_PLAYING)audio.play();
            audioWasMuted=false;audio.setVolume(volume/100f);
            int n=audio.write(samples,0,samples.length,AudioTrack.WRITE_NON_BLOCKING);
            if(n<0){releaseAudio();audioProblem="Sortie audio interrompue";}
            else audioDropped+=samples.length-n;
        }catch(RuntimeException error){releaseAudio();audioProblem="Audio indisponible";}
    }
    private void releaseAudio(){
        if(audio!=null){try{audio.stop();}catch(RuntimeException ignored){}try{audio.release();}catch(RuntimeException ignored){}audio=null;}
        audioRate=0;audioChannels=0;audioWasMuted=false;audioDropped=0;audioProblem="";
    }
}
