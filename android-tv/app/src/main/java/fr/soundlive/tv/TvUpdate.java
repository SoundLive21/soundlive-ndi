package fr.soundlive.tv;

import android.app.AlertDialog;
import android.app.PendingIntent;
import android.app.admin.DevicePolicyManager;
import android.content.Context;
import android.content.pm.PackageInstaller;
import android.os.Build;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.provider.Settings;
import android.net.Uri;
import org.json.*;
import java.io.*;
import java.net.*;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.*;

final class TvUpdate {
    private static final String REPO="https://api.github.com/repos/SoundLive21/soundlive-ndi/releases?per_page=100";
    private static final String DOWNLOAD="https://github.com/SoundLive21/soundlive-ndi/releases/download/";
    private static final long MAX=150L*1024*1024;
    private static final int ALLOW=413, INSTALL=414;
    private final MainActivity app;
    private final SharedPreferences prefs;
    private final TvRegie regie;
    private final ExecutorService io=Executors.newSingleThreadExecutor();
    private Release latest;
    private boolean checked,busy,ready;
    private volatile boolean closed;
    private int targetCode;
    private static java.lang.ref.WeakReference<TvUpdate> current=new java.lang.ref.WeakReference<>(null);
    private String job="",jobVersion="",state="",message="",offered="";
    interface Download{void get(File file)throws Exception;}
    private static final class Release{
        final String version,url,digest;final long size;
        Release(String v,String u,String d,long n){version=v;url=u;digest=d;size=n;}
    }
    TvUpdate(MainActivity a,SharedPreferences p,TvRegie r){
        app=a;prefs=p;regie=r;current=new java.lang.ref.WeakReference<>(this);job=p.getString("tv_update_job","");jobVersion=p.getString("tv_update_version","");
        if(!job.isEmpty()){
            if(compare(BuildConfig.VERSION_NAME,jobVersion)>=0)setState("updated","Nouvelle version installée");
            else setState("failed","Installation non confirmée");
        }
    }
    private static String abi(){return android.os.Process.is64Bit()?"arm64-v8a":"armeabi-v7a";}
    private static boolean version(String s){return s.matches("[0-9]{1,6}(\\.[0-9]{1,6}){2}");}
    private static int compare(String a,String b){
        if(!version(a)||!version(b))return -1;
        String[] x=a.split("\\."),y=b.split("\\.");
        for(int i=0;i<3;i++){int c=Integer.compare(Integer.parseInt(x[i]),Integer.parseInt(y[i]));if(c!=0)return c;}return 0;
    }
    void start(){
        if(regie.paired()||checked||closed)return;checked=true;
        io.execute(()->{
            Release r=null;try{r=find();}catch(Exception ignored){}
            final Release found=r;
            app.runOnUiThread(()->{if(closed)return;latest=found;offer();});
        });
    }
    void resumed(){offer();}
    void close(){closed=true;if(current.get()==this)current.clear();io.shutdownNow();}
    static boolean deviceOwner(Context context){
        DevicePolicyManager d=(DevicePolicyManager)context.getSystemService(Context.DEVICE_POLICY_SERVICE);
        return d!=null&&d.isDeviceOwnerApp(context.getPackageName());
    }
    static boolean deliverInstallStatus(int status,String detail,Intent confirmation){
        TvUpdate u=current.get();
        if(u==null||u.closed)return false;
        if(status==PackageInstaller.STATUS_PENDING_USER_ACTION){
            u.setState("installing","Confirmation Android requise");
            if(confirmation==null){u.fail("Confirmation Android indisponible");return true;}
            if(!u.app.updateVisible())return false;
            try{u.app.startActivity(confirmation);return true;}
            catch(RuntimeException e){return false;}
        }
        if(status==PackageInstaller.STATUS_SUCCESS){
            u.setState("installing","Installation terminée · relance du lecteur");
            return true;
        }
        u.fail(detail==null||detail.isEmpty()?"Installation refusée (Android "+status+")":detail);return true;
    }
    void report(JSONObject r)throws JSONException{
        r.put("tv_update_abi",abi()).put("tv_update_supported",true)
            .put("tv_silent_install",deviceOwner(app)||Build.VERSION.SDK_INT>=31)
            .put("tv_device_owner",deviceOwner(app))
            .put("tv_restart_allowed",TvInstallReceiver.restartAllowed(app))
            .put("tv_restart_status",prefs.getString("tv_restart_status",""));
        if(!job.isEmpty()&&!state.isEmpty())r.put("update_result",new JSONObject().put("id",job).put("state",state).put("message",message));
    }
    private void setState(String s,String m){state=s;message=m;}
    void remote(JSONObject request,Download source){
        String id=request.optString("id"),v=request.optString("version"),digest=request.optString("sha256");
        long size=request.optLong("size");
        if(!regie.paired()||!id.matches("[a-f0-9]{32}")||id.equals(job)||busy||closed||!app.updateVisible())return;
        if(!version(v)||compare(v,BuildConfig.VERSION_NAME)<=0||!digest.matches("[a-f0-9]{64}")||size<1||size>MAX)return;
        job=id;jobVersion=v;prefs.edit().putString("tv_update_job",job).putString("tv_update_version",jobVersion).apply();
        download(new Release(v,"",digest,size),source);
    }
    private void offer(){
        if(regie.paired()||closed||busy||latest==null||!app.updateVisible()||latest.version.equals(offered))return;
        offered=latest.version;final Release r=latest;
        new AlertDialog.Builder(app).setTitle("Mise à jour SoundLive TV")
            .setMessage("Version "+r.version+" disponible. Installer maintenant ?")
            .setNegativeButton("Plus tard",null).setPositiveButton("Mettre à jour",(d,w)->{
                if(!busy&&!regie.paired()){job="";jobVersion="";prefs.edit().remove("tv_update_job").remove("tv_update_version").apply();download(r,file->github(r,file));}
            }).show();
    }
    private Release find()throws Exception{
        String filename="SoundLive-TV-"+abi()+".apk";
        HttpURLConnection c=open(REPO);
        byte[] raw;try(InputStream in=c.getInputStream()){raw=read(in,8*1024*1024);}finally{c.disconnect();}
        JSONArray releases=new JSONArray(new String(raw,java.nio.charset.StandardCharsets.UTF_8));Release best=null;
        for(int i=0;i<releases.length();i++){
            JSONObject r=releases.getJSONObject(i);String tag=r.optString("tag_name");
            if(r.optBoolean("draft")||r.optBoolean("prerelease")||!tag.startsWith("tv-v")||!version(tag.substring(4)))continue;
            String v=tag.substring(4);
            if(compare(v,BuildConfig.VERSION_NAME)<=0||(best!=null&&compare(v,best.version)<=0))continue;
            JSONArray assets=r.optJSONArray("assets");if(assets==null)continue;
            for(int j=0;j<assets.length();j++){
                JSONObject a=assets.getJSONObject(j);String url=a.optString("browser_download_url"),digest=a.optString("digest");
                long n=a.optLong("size");
                if(filename.equals(a.optString("name"))&&url.equals(DOWNLOAD+tag+"/"+filename)&&digest.matches("sha256:[a-f0-9]{64}")&&n>0&&n<=MAX)
                    best=new Release(v,url,digest.substring(7),n);
            }
        }
        return best;
    }
    private static HttpURLConnection open(String url)throws Exception{
        URL u=new URL(url);
        if(!"https".equals(u.getProtocol())||u.getUserInfo()!=null)throw new IOException("HTTPS requis");
        HttpURLConnection c=(HttpURLConnection)u.openConnection();
        c.setConnectTimeout(6000);c.setReadTimeout(15000);c.setInstanceFollowRedirects(false);
        c.setRequestProperty("User-Agent","SoundLive-TV/"+BuildConfig.VERSION_NAME);
        return c;
    }
    private static byte[] read(InputStream in,int max)throws IOException{
        ByteArrayOutputStream out=new ByteArrayOutputStream();byte[] b=new byte[8192];int n;
        while((n=in.read(b))!=-1){if(out.size()+n>max)throw new IOException("Réponse trop grande");out.write(b,0,n);}return out.toByteArray();
    }
    static void copy(InputStream in,File file,long expected)throws IOException{
        if(expected<1||expected>MAX)throw new IOException("Taille APK invalide");
        long total=0;try(FileOutputStream out=new FileOutputStream(file)){
            byte[] b=new byte[65536];int n;
            while((n=in.read(b))!=-1){total+=n;if(total>expected||Thread.currentThread().isInterrupted())throw new IOException("Transfert APK interrompu");out.write(b,0,n);}
        }
        if(total!=expected)throw new IOException("APK incomplet");
    }
    private static void github(Release r,File file)throws Exception{
        String url=r.url;
        for(int redirects=0;redirects<5;redirects++){
            HttpURLConnection c=open(url);
            try{
                int code=c.getResponseCode();
                if(code==200){try(InputStream in=c.getInputStream()){copy(in,file,r.size);}return;}
                String next=c.getHeaderField("Location");
                if(code<300||code>=400||next==null)throw new IOException("Téléchargement indisponible");
                URL u=new URL(new URL(url),next);String host=u.getHost();
                if(!"https".equals(u.getProtocol())||u.getUserInfo()!=null||!(host.equals("github.com")||host.equals("release-assets.githubusercontent.com")||host.equals("objects.githubusercontent.com")))throw new IOException("Redirection invalide");
                url=u.toString();
            }finally{c.disconnect();}
        }
        throw new IOException("Trop de redirections");
    }
    private void download(Release r,Download source){
        if(busy)return;busy=true;ready=false;offered=r.version;setState("installing","Téléchargement de la mise à jour");
        app.regieNotice("Téléchargement de SoundLive TV "+r.version);
        io.execute(()->{
            File temp=new File(app.getCacheDir(),"tv-update.part"),dest=new File(app.getCacheDir(),"tv-update.apk");
            try{
                source.get(temp);
                MessageDigest hash=MessageDigest.getInstance("SHA-256");
                try(InputStream in=new FileInputStream(temp)){byte[] b=new byte[65536];int n;while((n=in.read(b))!=-1)hash.update(b,0,n);}
                StringBuilder hex=new StringBuilder();for(byte b:hash.digest())hex.append(String.format(Locale.ROOT,"%02x",b&255));
                if(temp.length()!=r.size||!r.digest.equals(hex.toString()))throw new IOException("Empreinte APK invalide");
                int code=verify(temp,r.version);
                if(dest.exists()&&!dest.delete())throw new IOException("Cache inaccessible");
                if(!temp.renameTo(dest))throw new IOException("Cache inaccessible");
                app.runOnUiThread(()->{if(!closed){targetCode=code;ready=true;install();}});
            }catch(Exception e){app.runOnUiThread(()->{if(!closed)fail(e.getMessage()==null?"Téléchargement impossible":e.getMessage());});}
            finally{temp.delete();}
        });
    }
    @SuppressWarnings("deprecation") private int verify(File apk,String version)throws Exception{
        PackageManager pm=app.getPackageManager();
        PackageInfo archive=pm.getPackageArchiveInfo(apk.getAbsolutePath(),PackageManager.GET_SIGNATURES);
        PackageInfo installed=pm.getPackageInfo(app.getPackageName(),PackageManager.GET_SIGNATURES);
        if(archive==null||!app.getPackageName().equals(archive.packageName)||!version.equals(archive.versionName)
            ||archive.versionCode<=installed.versionCode||archive.signatures==null||installed.signatures==null
            ||archive.signatures.length==0||!new HashSet<Signature>(Arrays.asList(archive.signatures)).equals(new HashSet<Signature>(Arrays.asList(installed.signatures))))
            throw new IOException("APK incompatible ou signature différente");
        return archive.versionCode;
    }
    @SuppressWarnings("deprecation") private void install(){
        if(closed||!ready)return;
        if(!app.updateVisible()){fail("Application TV non affichée");return;}
        try{
            boolean owner=deviceOwner(app);
            if(!owner&&!app.getPackageManager().canRequestPackageInstalls()){
                setState("installing","Autorisation Android requise");
                app.startActivityForResult(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,Uri.parse("package:"+app.getPackageName())),ALLOW);return;
            }
            if(!prefs.edit().putInt("tv_restart_code",targetCode).putLong("tv_restart_until",System.currentTimeMillis()+1800000L)
                    .putString("tv_restart_status","Installation en attente").commit())
                throw new IOException("Impossible de mémoriser la relance");
            if(owner||Build.VERSION.SDK_INT>=31){
                setState("installing","Installation automatique demandée");
                ready=false;
                io.execute(this::installSession);
                return;
            }
            setState("installing","Confirmation sur la TV requise");
            Intent intent=new Intent(Intent.ACTION_INSTALL_PACKAGE).setData(TvUpdateProvider.URI)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION).putExtra(Intent.EXTRA_RETURN_RESULT,true);
            app.startActivityForResult(intent,INSTALL);
        }catch(Exception e){fail("Installateur Android indisponible");}
    }
    private void installSession(){
        PackageInstaller installer=app.getPackageManager().getPackageInstaller();
        int id=-1;
        try{
            PackageInstaller.SessionParams params=new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
            params.setAppPackageName(app.getPackageName());
            File apk=new File(app.getCacheDir(),"tv-update.apk");
            params.setSize(apk.length());
            if(Build.VERSION.SDK_INT>=31)params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED);
            id=installer.createSession(params);
            if(!prefs.edit().putInt("tv_install_session",id).commit())throw new IOException("Session non mémorisée");
            try(PackageInstaller.Session session=installer.openSession(id)){
                try(InputStream in=new FileInputStream(apk);OutputStream out=session.openWrite("base.apk",0,apk.length())){
                    byte[] data=new byte[65536];int n;while((n=in.read(data))!=-1)out.write(data,0,n);session.fsync(out);
                }
                if(closed)throw new IOException("Lecteur fermé");
                Intent callback=new Intent(app,TvInstallReceiver.class).setAction(TvInstallReceiver.STATUS).putExtra("soundlive_session",id);
                int flags=PendingIntent.FLAG_UPDATE_CURRENT|(Build.VERSION.SDK_INT>=31?PendingIntent.FLAG_MUTABLE:0);
                PendingIntent pending=PendingIntent.getBroadcast(app,id,callback,flags);
                session.commit(pending.getIntentSender());
            }
        }catch(Exception error){
            if(id>=0){try{installer.abandonSession(id);}catch(RuntimeException ignored){}}
            app.runOnUiThread(()->{if(!closed)fail("Installation automatique impossible : "+error.getMessage());});
        }
    }
    void activityResult(int request,int result){
        if(request==ALLOW){if(app.getPackageManager().canRequestPackageInstalls())install();else fail("Autorisation d’installation refusée");}
        else if(request==INSTALL){
            if(result==android.app.Activity.RESULT_OK){setState("installing","Installation terminée · relance SoundLive TV");busy=false;ready=false;}
            else fail("Installation annulée ou refusée");
        }
    }
    private void fail(String error){busy=false;ready=false;prefs.edit().remove("tv_restart_code").remove("tv_restart_until").remove("tv_install_session").apply();setState("failed",error);app.regieNotice(error);}
}
