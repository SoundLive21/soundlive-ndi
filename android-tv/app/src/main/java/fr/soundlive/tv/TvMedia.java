package fr.soundlive.tv;

import android.graphics.*;
import android.media.MediaPlayer;
import android.os.*;
import android.view.*;
import android.widget.*;
import org.json.*;
import java.io.*;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.*;

final class TvMedia {
    private static final long FILE_LIMIT=256L*1024*1024, CACHE_LIMIT=4L*1024*1024*1024;
    interface Download {void get(Item item,File file,Progress progress)throws Exception;}
    interface Progress {void received(long n)throws IOException;}
    static final class Item {
        final String id,name,sha;final long size;
        Item(JSONObject j)throws JSONException{
            id=j.getString("id");name=j.getString("name");sha=j.getString("sha256");size=j.getLong("size");
            if(!id.matches("[a-f0-9]{32}")||!sha.matches("[a-f0-9]{64}")||size<1||size>FILE_LIMIT||name.length()>256||name.contains("/")||name.contains("\\"))
                throw new JSONException("Média invalide");
        }
        boolean image(){return name.toLowerCase(Locale.ROOT).matches(".*\\.(jpg|jpeg|png)$");}
    }
    private final MainActivity app;
    private final FrameLayout layer;
    private final ImageView image;
    private final TextureView video;
    private final TextView message;
    private final Handler ui=new Handler(Looper.getMainLooper());
    private final ExecutorService io=Executors.newSingleThreadExecutor();
    private final File directory;
    private final Set<String> cached=ConcurrentHashMap.newKeySet();
    private volatile Map<String,Item> catalog=Collections.emptyMap();
    private volatile boolean started,closed;
    private volatile long generation;
    private volatile String transferId="",error="";
    private volatile long received;
    private boolean syncing,active,playing;
    private String revision="",current="",configKey="";
    private List<Item> playlist=Collections.emptyList();
    private int index,imageSeconds=10,videoSeconds;
    private long playEpoch,retryAt;
    private MediaPlayer player;
    private Surface surface;
    private Bitmap bitmap;
    private boolean videoPrepared;
    private int videoWidth,videoHeight;
    private final Runnable advance=()->next();
    private final Runnable retry=()->play();
    TvMedia(MainActivity app){
        this.app=app;directory=new File(app.getFilesDir(),"media");
        layer=new FrameLayout(app);layer.setBackgroundColor(Color.BLACK);layer.setVisibility(View.GONE);
        image=new ImageView(app);image.setScaleType(ImageView.ScaleType.FIT_CENTER);image.setVisibility(View.GONE);
        video=new TextureView(app);video.setVisibility(View.INVISIBLE);
        message=new TextView(app);message.setTextColor(Color.WHITE);message.setGravity(Gravity.CENTER);message.setTextSize(24);
        layer.addView(image,new FrameLayout.LayoutParams(-1,-1));
        layer.addView(video,new FrameLayout.LayoutParams(-1,-1));
        layer.addView(message,new FrameLayout.LayoutParams(-1,-1));
        video.setSurfaceTextureListener(new TextureView.SurfaceTextureListener(){
            public void onSurfaceTextureAvailable(android.graphics.SurfaceTexture t,int w,int h){if(active&&started&&player==null)play();}
            public void onSurfaceTextureSizeChanged(android.graphics.SurfaceTexture t,int w,int h){fit();}
            public boolean onSurfaceTextureDestroyed(android.graphics.SurfaceTexture t){releasePlayer();return true;}
            public void onSurfaceTextureUpdated(android.graphics.SurfaceTexture t){}
        });
    }
    View view(){return layer;}
    void start(){started=true;settings();}
    void stop(){started=false;generation++;syncing=false;ui.removeCallbacks(advance);ui.removeCallbacks(retry);releasePlayer();releaseImage();playing=false;current="";}
    void close(){stop();closed=true;io.shutdownNow();}
    void detach(){generation++;catalog=Collections.emptyMap();playlist=Collections.emptyList();revision="";configKey="";active=false;syncing=false;settings();}
    void settings(){
        if(player!=null&&videoPrepared){float v=app.mediaVolume();try{player.setVolume(v,v);}catch(IllegalStateException ignored){}}
        boolean show=started&&active;
        app.mediaMode(show);
        layer.setVisibility(show?View.VISIBLE:View.GONE);
        if(!show||!app.mediaEnabled()){
            ui.removeCallbacks(advance);ui.removeCallbacks(retry);releasePlayer();releaseImage();playing=false;current="";
            if(show)message("Diffusion arrêtée");
            return;
        }
        if(!playing&&player==null&&!playlist.isEmpty())play();
    }
    void configure(JSONObject config,JSONArray all,String rev,Download download){
        if(config==null||all==null)return;
        Map<String,Item> next=new LinkedHashMap<>();
        List<Item> list=new ArrayList<>();
        try{
            if(all.length()>128)throw new JSONException("Catalogue trop volumineux");
            for(int i=0;i<all.length();i++){Item item=new Item(all.getJSONObject(i));next.put(item.id,item);}
            JSONArray items=config.getJSONArray("items");
            if(items.length()>20)throw new JSONException("Dossier trop volumineux");
            for(int i=0;i<items.length();i++){Item item=new Item(items.getJSONObject(i));Item stored=next.get(item.id);if(stored!=null&&stored.sha.equals(item.sha))list.add(stored);}
        }catch(JSONException e){error="Catalogue média invalide";return;}
        catalog=Collections.unmodifiableMap(next);
        String key=config.toString();
        revision=rev.matches("[a-f0-9]{64}")?rev:"";
        if(!key.equals(configKey)){
            configKey=key;active=config.optBoolean("enabled")&&!list.isEmpty();
            playlist=list;index=0;imageSeconds=Math.max(1,Math.min(3600,config.optInt("image_seconds",10)));
            videoSeconds=Math.max(0,Math.min(3600,config.optInt("video_seconds",0)));
            ui.removeCallbacks(advance);ui.removeCallbacks(retry);releasePlayer();releaseImage();playing=false;current="";
            settings();
        }
        if(!started||closed||syncing||SystemClock.elapsedRealtime()<retryAt)return;
        syncing=true;final long gen=generation;
        io.execute(()->sync(next,download,gen));
    }
    private File path(Item i){return new File(directory,i.id);}
    private static String hash(File f)throws Exception{
        MessageDigest md=MessageDigest.getInstance("SHA-256");
        try(InputStream in=new FileInputStream(f)){byte[] b=new byte[65536];int n;while((n=in.read(b))!=-1)md.update(b,0,n);}
        StringBuilder s=new StringBuilder();for(byte b:md.digest())s.append(String.format(Locale.ROOT,"%02x",b&255));return s.toString();
    }
    private void sync(Map<String,Item> items,Download download,long gen){
        boolean failed=false;
        try{
            if(!directory.isDirectory()&&!directory.mkdirs())throw new IOException("Stockage inaccessible");
            File[] files=directory.listFiles();
            if(files!=null)for(File f:files){
                if(gen!=generation||closed)return;
                String name=f.getName();
                if(name.matches("[a-f0-9]{32}")&&!catalog.containsKey(name)){f.delete();cached.remove(name);}
                else if(name.matches("[a-f0-9]{32}\\.part"))f.delete();
            }
            cached.retainAll(catalog.keySet());
            for(Item item:items.values()){
                if(gen!=generation||closed||!started)return;
                File dest=path(item);
                if(cached.contains(item.id)&&dest.isFile()&&dest.length()==item.size)continue;
                cached.remove(item.id);
                if(dest.isFile()&&dest.length()==item.size&&hash(dest).equals(item.sha)){cached.add(item.id);notifyReady(gen);continue;}
                if(dest.exists())dest.delete();
                StatFs disk=new StatFs(directory.getAbsolutePath());
                long used=0;File[] currentFiles=directory.listFiles();if(currentFiles!=null)for(File f:currentFiles)if(f.isFile())used+=f.length();
                if(item.size>disk.getAvailableBytes()-disk.getTotalBytes()/10||used+item.size>CACHE_LIMIT)throw new IOException("Espace disque TV insuffisant");
                File temp=new File(directory,item.id+".part");transferId=item.id;received=0;
                try{
                    download.get(item,temp,n->{if(gen!=generation||closed||!started||!catalog.containsKey(item.id))throw new IOException("Transfert annulé");received=n;});
                    if(temp.length()!=item.size||!hash(temp).equals(item.sha))throw new IOException("Empreinte média invalide");
                    if(gen!=generation||!catalog.containsKey(item.id))return;
                    if(!temp.renameTo(dest))throw new IOException("Enregistrement impossible");
                    cached.add(item.id);notifyReady(gen);
                }finally{temp.delete();transferId="";received=0;}
            }
        }catch(Exception e){failed=true;if(gen==generation)error=e.getMessage()==null?"Transfert média impossible":e.getMessage();}
        finally{
            final boolean failure=failed;
            ui.post(()->{if(gen==generation){syncing=false;retryAt=SystemClock.elapsedRealtime()+(failure?5000:1000);if(!failure&&error.startsWith("Transfert"))error="";}});
        }
    }
    private void notifyReady(long gen){ui.post(()->{if(gen==generation&&active&&started&&!playing&&player==null)settings();});}
    static void copy(InputStream in,Item item,File file,Progress progress)throws IOException{
        long n=0;try(FileOutputStream out=new FileOutputStream(file)){
            byte[] b=new byte[65536];int count;
            while((count=in.read(b))!=-1){n+=count;if(n>item.size)throw new IOException("Média trop volumineux");progress.received(n);out.write(b,0,count);}
        }
        if(n!=item.size)throw new IOException("Transfert média incomplet");
    }
    private void message(String s){image.setVisibility(View.GONE);video.setVisibility(View.INVISIBLE);message.setText(s);message.setVisibility(View.VISIBLE);}
    private void play(){
        if(!started||!active||!app.mediaEnabled()||playlist.isEmpty()||closed)return;
        if(playing||player!=null)return;
        ui.removeCallbacks(retry);
        Item item=playlist.get(index%playlist.size());
        if(!cached.contains(item.id)||!path(item).isFile()){message("Téléchargement des médias…");return;}
        final long epoch=++playEpoch;
        current=item.name;error="";
        if(item.image()){
            try{
                BitmapFactory.Options bounds=new BitmapFactory.Options();bounds.inJustDecodeBounds=true;BitmapFactory.decodeFile(path(item).getAbsolutePath(),bounds);
                BitmapFactory.Options opt=new BitmapFactory.Options();opt.inSampleSize=1;
                while(bounds.outWidth/opt.inSampleSize>3840||bounds.outHeight/opt.inSampleSize>2160)opt.inSampleSize*=2;
                bitmap=BitmapFactory.decodeFile(path(item).getAbsolutePath(),opt);
                if(bitmap==null)throw new IOException("Image non prise en charge");
                image.setImageBitmap(bitmap);image.setVisibility(View.VISIBLE);video.setVisibility(View.INVISIBLE);message.setVisibility(View.GONE);
                playing=true;ui.postDelayed(advance,imageSeconds*1000L);
            }catch(Exception e){playFailed("Image illisible : "+item.name);}
            return;
        }
        image.setVisibility(View.GONE);video.setVisibility(View.VISIBLE);
        if(!video.isAvailable()){message.setText("Préparation vidéo…");message.setVisibility(View.VISIBLE);return;}
        try{
            MediaPlayer p=new MediaPlayer();player=p;surface=new Surface(video.getSurfaceTexture());p.setSurface(surface);
            p.setDataSource(path(item).getAbsolutePath());
            p.setOnVideoSizeChangedListener((mp,w,h)->{if(player==mp){videoWidth=w;videoHeight=h;fit();}});
            p.setOnPreparedListener(mp->{
                if(player!=mp||epoch!=playEpoch)return;
                try{videoPrepared=true;float v=app.mediaVolume();mp.setVolume(v,v);videoWidth=mp.getVideoWidth();videoHeight=mp.getVideoHeight();fit();mp.start();playing=true;message.setVisibility(View.GONE);if(videoSeconds>0)ui.postDelayed(advance,videoSeconds*1000L);}
                catch(RuntimeException e){playFailed("Vidéo non prise en charge : "+item.name);}
            });
            p.setOnCompletionListener(mp->{if(player==mp&&epoch==playEpoch)next();});
            p.setOnErrorListener((mp,what,extra)->{if(player==mp&&epoch==playEpoch)playFailed("Vidéo non prise en charge : "+item.name);return true;});
            p.prepareAsync();
        }catch(Exception e){playFailed("Vidéo illisible : "+item.name);}
    }
    private void fit(){
        int w=video.getWidth(),h=video.getHeight();if(w<1||h<1||videoWidth<1||videoHeight<1)return;
        float scale=Math.min(w/(float)videoWidth,h/(float)videoHeight);
        Matrix matrix=new Matrix();matrix.setScale(videoWidth*scale/w,videoHeight*scale/h,w/2f,h/2f);video.setTransform(matrix);
    }
    private void releasePlayer(){
        playEpoch++;videoPrepared=false;videoWidth=videoHeight=0;
        if(player!=null){try{player.release();}catch(RuntimeException ignored){}player=null;}
        if(surface!=null){surface.release();surface=null;}
        video.setTransform(new Matrix());
    }
    private void releaseImage(){image.setImageDrawable(null);if(bitmap!=null){bitmap.recycle();bitmap=null;}}
    private void next(){ui.removeCallbacks(advance);releasePlayer();releaseImage();playing=false;current="";if(!playlist.isEmpty())index=(index+1)%playlist.size();play();}
    private void playFailed(String e){
        releasePlayer();releaseImage();playing=false;current="";error=e;message(e);
        ui.removeCallbacks(advance);ui.postDelayed(advance,5000);
    }
    void report(JSONObject r)throws JSONException{
        boolean local=active&&started;
        StatFs disk=new StatFs(app.getFilesDir().getAbsolutePath());
        long total=disk.getTotalBytes(),free=disk.getAvailableBytes();
        JSONArray ids=new JSONArray();for(String id:cached)ids.put(id);
        JSONObject status=new JSONObject().put("revision",revision).put("cached",ids).put("local",local).put("error",error)
            .put("disk",new JSONObject().put("total",total).put("used",Math.max(0,total-free)).put("free",free));
        String id=transferId;if(!id.isEmpty())status.put("transfer",new JSONObject().put("id",id).put("received",received));
        r.put("media_status",status).put("tv_media_supported",true);
        if(local){
            r.put("state",!app.mediaEnabled()?"Arrêté":playing?"Lecture":"En attente").put("active_source",playing?current:JSONObject.NULL).put("local_video",playing).put("error",error);
            JSONObject out=r.getJSONArray("outputs").getJSONObject(0);
            out.put("playing",playing).put("local",true).put("active_media",playing?current:"").put("media_error",error);
        }
    }
    void drawPreview(Canvas c){
        if(video.getVisibility()==View.VISIBLE&&playing){
            Bitmap shot=video.getBitmap(Math.max(1,Math.min(240,video.getWidth())),Math.max(1,Math.min(135,video.getHeight())));
            if(shot!=null){try{c.drawBitmap(shot,null,new Rect(0,0,layer.getWidth(),layer.getHeight()),null);}finally{shot.recycle();}return;}
        }
        layer.draw(c);
    }
}
