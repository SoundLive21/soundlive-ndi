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
    private volatile boolean low=true, muted=false;
    private SharedPreferences prefs;
    private FrameLayout root;
    private SurfaceView video;
    private LinearLayout menu;
    private TextView waiting, status, info;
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
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        prefs=getSharedPreferences("soundlive_tv",MODE_PRIVATE);
        source=prefs.getString("source","");
        extraIps=prefs.getString("ips","");
        low=prefs.getBoolean("low",true);
        muted=prefs.getBoolean("muted",false);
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
        waiting=label("SoundLive TV\nRecherche de sources NDI…",22);
        waiting.setGravity(Gravity.CENTER);waiting.setBackgroundColor(Color.BLACK);
        root.addView(waiting,new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER));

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
        LinearLayout row=new LinearLayout(this);row.setGravity(Gravity.CENTER_VERTICAL);
        quality=button(low?"Qualité : Low":"Qualité : High",()->{
            low=!low;quality.setText(low?"Qualité : Low":"Qualité : High");prefs.edit().putBoolean("low",low).apply();
        });
        sound=button(muted?"Son coupé":"Son actif",()->{
            muted=!muted;sound.setText(muted?"Son coupé":"Son actif");prefs.edit().putBoolean("muted",muted).apply();
        });
        row.addView(quality,new LinearLayout.LayoutParams(0,-2,1));
        row.addView(sound,new LinearLayout.LayoutParams(0,-2,1));
        stop=button("Arrêter",()->{source="";prefs.edit().remove("source").apply();waiting.setText("SoundLive TV\nEn attente");waiting.setVisibility(View.VISIBLE);});
        fullscreen=button("Plein écran",()->showMenu(false));
        quit=button("Quitter",this::finish);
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
            String v=ips.getText().toString().trim();
            if(!v.isEmpty()&&!v.matches("[0-9., ]{1,160}")){ips.setError("Adresse(s) IPv4 séparées par une virgule");return;}
            extraIps=v;prefs.edit().putString("ips",v).apply();
            ((android.view.inputmethod.InputMethodManager)getSystemService(INPUT_METHOD_SERVICE)).hideSoftInputFromWindow(ips.getWindowToken(),0);
            applyIp.requestFocus();
        });
        ipRow.addView(applyIp);
        menu.addView(ipRow);
        menu.addView(label("Sources NDI — choisir avec les flèches et OK",14));
        adapter=new ArrayAdapter<>(this,android.R.layout.simple_list_item_activated_1,new ArrayList<>());
        sourceList=new ListView(this);sourceList.setId(View.generateViewId());sourceList.setAdapter(adapter);
        sourceList.setFocusable(true);
        sourceList.setSelector(new android.graphics.drawable.ColorDrawable(0xff176c9e));
        sourceList.setDrawSelectorOnTop(false);
        sourceList.setChoiceMode(ListView.CHOICE_MODE_SINGLE);
        sourceList.setOnItemClickListener((parent,v,pos,id)->{
            source=adapter.getItem(pos);
            prefs.edit().putString("source",source).apply();
            waiting.setText("Connexion à\n"+source);waiting.setVisibility(View.VISIBLE);
            showMenu(false);
        });
        menu.addView(sourceList,new LinearLayout.LayoutParams(-1,0,1));
        Button[] options={quality,sound,stop,fullscreen,quit};
        for(int i=0;i<options.length;i++){
            options[i].setNextFocusLeftId(options[Math.max(0,i-1)].getId());
            options[i].setNextFocusRightId(options[Math.min(options.length-1,i+1)].getId());
            options[i].setNextFocusUpId(options[i].getId());
            options[i].setNextFocusDownId(i<3?ips.getId():applyIp.getId());
        }
        ips.setNextFocusUpId(quality.getId());
        ips.setNextFocusDownId(sourceList.getId());
        applyIp.setNextFocusUpId(quality.getId());
        applyIp.setNextFocusLeftId(ips.getId());
        applyIp.setNextFocusDownId(sourceList.getId());
        sourceList.setNextFocusUpId(quality.getId());
        menu.addView(label("↑ depuis la première source : options · OK / Retour / Menu : réglages en plein écran.",12));
        setContentView(root);
        root.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob)->fitVideo());
        showMenu(source.isEmpty());
        if(source.isEmpty())quality.requestFocus();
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
        if(show){quality.requestFocus();menu.post(()->{if(menu.getVisibility()==View.VISIBLE&&!menu.hasFocus())quality.requestFocus();});}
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
            if(showing&&key==KeyEvent.KEYCODE_DPAD_DOWN&&(ips.hasFocus()||applyIp.hasFocus())&&adapter.getCount()>0){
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
        if(!nativeReady)return;
        try{
            WifiManager wifi=(WifiManager)getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            if(wifi!=null){multicast=wifi.createMulticastLock("SoundLiveTV-NDI");multicast.setReferenceCounted(false);multicast.acquire();}
        }catch(RuntimeException ignored){}
        long gen=++generation;
        worker.execute(()->receive(gen));
    }
    @Override protected void onStop(){
        generation++;
        if(multicast!=null){try{if(multicast.isHeld())multicast.release();}catch(RuntimeException ignored){}multicast=null;}
        super.onStop();
    }
    @Override protected void onDestroy(){generation++;worker.shutdown();super.onDestroy();}
    @Override public void onWindowFocusChanged(boolean focus){super.onWindowFocusChanged(focus);if(focus)immersive();}
    private void ui(long gen,Runnable action){runOnUiThread(()->{if(generation==gen)action.run();});}
    private void list(long gen,String[] names){
        final List<String> sorted=new ArrayList<>(Arrays.asList(names));
        sorted.removeIf(x->x==null||x.isEmpty());
        sorted.sort(String.CASE_INSENSITIVE_ORDER);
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
        int previousRendered=0;
        String finderIps=null,selected=null;
        boolean selectedLow=true;
        Surface selectedSurface=null;
        try{
            while(generation==gen){
                long now=SystemClock.elapsedRealtime();
                String requestedIps=extraIps,requested=source;
                Surface target=surface;
                if(finder==0||!requestedIps.equals(finderIps)){
                    if(recv!=0){nativeClose(recv);recv=0;}
                    releaseAudio();
                    if(finder!=0){nativeCloseFinder(finder);finder=0;}
                    finder=nativeFinder(requestedIps);
                    if(finder==0){ui(gen,()->{status.setText("Initialisation NDI impossible");waiting.setText("NDI non compatible ou indisponible");waiting.setVisibility(View.VISIBLE);});return;}
                    finderIps=requestedIps;lastScan=0;lastTry=0;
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
                    lastTry=0;lastFrame=0;lastStats=0;previousRendered=0;
                    final String name=selected;
                    ui(gen,()->{waiting.setText(name.isEmpty()?"SoundLive TV\nEn attente":"Connexion à\n"+name);waiting.setVisibility(View.VISIBLE);});
                }
                if(recv==0&&!requested.isEmpty()&&target!=null&&target.isValid()&&(lastTry==0||now-lastTry>=1000)){
                    lastTry=now;recv=nativeOpen(finder,requested,selectedLow,target);previousRendered=0;lastStats=0;
                }
                if(recv!=0){
                    int result=nativePump(recv);
                    if(result==1)lastFrame=SystemClock.elapsedRealtime();
                }else SystemClock.sleep(80);
                now=SystemClock.elapsedRealtime();
                if(lastStats==0||now-lastStats>=1000){
                    int[] s=recv==0?null:nativeStats(recv);
                    final boolean playing=lastFrame>0&&now-lastFrame<2500;
                    final double fps=s!=null&&lastStats!=0?1000.0*(s[5]-previousRendered)/Math.max(1,now-lastStats):0;
                    previousRendered=s==null?0:s[5];lastStats=now;
                    final String name=selected,mode=selectedLow?"Low":"High";
                    final long lostAudio=audioDropped;
                    final String soundError=audioProblem;
                    ui(gen,()->{
                        if(!source.equals(name))return;
                        waiting.setVisibility(playing?View.GONE:View.VISIBLE);
                        if(!playing)waiting.setText(name.isEmpty()?"SoundLive TV\nEn attente":"En attente du signal NDI\n"+name);
                        if(s!=null&&s[0]>0&&s[1]>0){
                            frameWidth=s[0];frameHeight=s[1];fitVideo();
                            status.setText(String.format(Locale.FRANCE,"%s · %s · %d × %d · %.1f FPS affichés · %d images non affichées · %d échantillons audio ignorés%s",
                                playing?"Lecture":"Signal interrompu",mode,s[0],s[1],fps,s[6],lostAudio,soundError.isEmpty()?"":" · "+soundError));
                        }else status.setText(name.isEmpty()?"Choisir une source NDI":("Recherche / connexion · "+name+" · "+mode));
                    });
                }
            }
        }catch(RuntimeException|LinkageError error){
            ui(gen,()->{status.setText("Erreur NDI : "+error.getMessage());waiting.setText("Lecture interrompue");waiting.setVisibility(View.VISIBLE);showMenu(true);});
        }finally{
            releaseAudio();
            if(recv!=0)nativeClose(recv);
            if(finder!=0)nativeCloseFinder(finder);
        }
    }
    // Called by nativePump on the worker thread, never the main UI thread.
    private void onPcm(short[] samples,int rate,int channels){
        if(muted){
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
            audioWasMuted=false;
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
