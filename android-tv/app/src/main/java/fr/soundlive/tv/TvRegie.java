package fr.soundlive.tv;

import android.app.ActivityManager;
import android.content.Context;
import android.content.SharedPreferences;
import android.net.*;
import android.os.*;
import org.json.*;
import java.net.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.cert.CertificateFactory;
import java.util.*;
import java.util.concurrent.*;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import javax.net.ssl.*;

final class TvRegie {
    private final MainActivity app;
    private final SharedPreferences prefs;
    private final Handler ui=new Handler(Looper.getMainLooper());
    private final ExecutorService io=Executors.newSingleThreadExecutor();
    private final ExecutorService previewIo=Executors.newSingleThreadExecutor();
    private final String boot=UUID.randomUUID().toString();
    private final String serial;
    private String address,id,token,name,mode;
    private int version;
    private volatile long epoch=0;
    private long editSeq=0;
    private volatile boolean running;
    private boolean busy,pending,online,foreground,previewBusy;
    private boolean closed;
    private long lastContact;
    private static final long OFFLINE_TIMEOUT_MS=12000;
    private String previewJob="";
    private long previousCpu=-1,previousAt=-1,previousRx=-1,previousTx=-1;
    private volatile JSONObject cachedProfile;
    private volatile String returnPath="";
    private String cachedKey="";
    private long profileAt;
    private volatile long networkRevision;
    private long profileNetworkRevision=-1;
    private ConnectivityManager connectivity;
    private ConnectivityManager.NetworkCallback networkCallback;
    private String networkSignature="";
    private double latency=-1;
    private String latencyJob="";
    private double latencyJobMs=-1;

    TvRegie(MainActivity app,SharedPreferences prefs){
        this.app=app;this.prefs=prefs;
        serial=prefs.getString("tv_serial","tv-"+UUID.randomUUID().toString());
        prefs.edit().putString("tv_serial",serial).apply();
        address=prefs.getString("regie_address","");id=prefs.getString("regie_id","");
        token=prefs.getString("regie_token","");name=prefs.getString("regie_name","");
        mode=prefs.getString("regie_mode","hybrid");
        version=prefs.getInt("regie_version",-1);
        pending=prefs.getBoolean("regie_pending",false);
    }
    boolean paired(){return !id.isEmpty()&&!token.isEmpty();}
    boolean locked(){return paired()&&online&&"locked".equals(mode);}
    boolean offlineFallback(){return paired()&&!online;}
    boolean canDetach(){return paired()&&online&&!"locked".equals(mode);}
    boolean canQuit(){return !paired()||!"locked".equals(mode);}
    String address(){return address;}
    String name(){return name;}
    private String state(){return !paired()?"Autonome":!online?"Régie hors ligne · commandes locales temporaires": "Régie connectée · "+(locked()?"verrouillée":"manuel autorisé");}
    private void updateUi(){app.regieState(state(),locked());}
    // The local control lock is independent of the authenticated heartbeat.
    // Keep an associated reader connected while its Activity is stopped but
    // still alive (e.g. Android TV overlays/settings or a lost window focus).
    void start(){
        if(closed)return;
        watchNetwork();
        foreground=true;
        if(!running){
            running=true;online=false;
            if(paired())app.regieState("Vérification du rattachement…",locked());else updateUi();
        }
        ui.removeCallbacks(tick);ui.post(tick);
    }
    void stop(){
        foreground=false;
        if(!paired()){running=false;ui.removeCallbacks(tick);}
    }
    void close(){
        closed=true;foreground=false;running=false;ui.removeCallbacks(tick);
        ui.removeCallbacks(networkChanged);
        if(connectivity!=null&&networkCallback!=null){try{connectivity.unregisterNetworkCallback(networkCallback);}catch(RuntimeException ignored){}}
        networkCallback=null;
        epoch++;io.shutdownNow();previewIo.shutdownNow();
    }
    // DHCP can change an IPv4 address without replacing the Android Network.
    // Observe LinkProperties as well as network arrival/loss. A network change
    // invalidates only the transport cache, never the reader ID or token.
    private String networkSignature(){
        ConnectivityManager cm=connectivity;
        if(cm==null)return "";
        List<String> links=new ArrayList<>();
        for(Network n:cm.getAllNetworks()){
            NetworkCapabilities nc=cm.getNetworkCapabilities(n);
            LinkProperties lp=cm.getLinkProperties(n);
            if(nc==null||lp==null||!(nc.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)||nc.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)))continue;
            List<String> addresses=new ArrayList<>();
            for(LinkAddress a:lp.getLinkAddresses())if(a.getAddress() instanceof Inet4Address)addresses.add(a.toString());
            Collections.sort(addresses);
            List<String> routes=new ArrayList<>();
            for(RouteInfo route:lp.getRoutes())if(route.getDestination().getAddress() instanceof Inet4Address)routes.add(route.toString());
            Collections.sort(routes);
            links.add(n.getNetworkHandle()+":"+lp.getInterfaceName()+":"+addresses+":"+routes);
        }
        Collections.sort(links);
        Network active=cm.getActiveNetwork();
        return (active==null?"-":Long.toString(active.getNetworkHandle()))+"|"+links;
    }
    private final Runnable networkChanged=()->{
        if(closed)return;
        try{
            String signature=networkSignature();
            if(signature.equals(networkSignature))return;
            networkSignature=signature;networkRevision++;
            android.util.Log.i("SoundLiveTV","Changement réseau : nouvelle découverte de la régie");
            if(running){ui.removeCallbacks(this.tick);ui.post(this.tick);}
        }catch(RuntimeException e){android.util.Log.w("SoundLiveTV","Vérification des interfaces réseau",e);}
    };
    private void watchNetwork(){
        if(networkCallback!=null)return;
        try{
            connectivity=(ConnectivityManager)app.getSystemService(Context.CONNECTIVITY_SERVICE);
            if(connectivity==null)return;
            networkSignature=networkSignature();
            ConnectivityManager.NetworkCallback callback=new ConnectivityManager.NetworkCallback(){
                private void changed(){ui.removeCallbacks(networkChanged);ui.postDelayed(networkChanged,300);}
                @Override public void onAvailable(Network n){changed();}
                @Override public void onLost(Network n){changed();}
                @Override public void onLinkPropertiesChanged(Network n,LinkProperties p){changed();}
                @Override public void onCapabilitiesChanged(Network n,NetworkCapabilities c){changed();}
            };
            connectivity.registerNetworkCallback(new NetworkRequest.Builder()
                .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
                .addTransportType(NetworkCapabilities.TRANSPORT_ETHERNET).build(),callback);
            networkCallback=callback;
        }catch(RuntimeException e){android.util.Log.w("SoundLiveTV","Surveillance réseau indisponible",e);}
    }
    void changed(){
        if(paired()&&online&&!locked()){editSeq++;pending=true;prefs.edit().putBoolean("regie_pending",true).apply();}
        else if(offlineFallback()){pending=false;prefs.edit().putBoolean("regie_pending",false).apply();}
    }
    private void offline(String detail){
        boolean wasOnline=online;
        online=false;pending=false;editSeq++;
        prefs.edit().putBoolean("regie_pending",false).apply();
        app.regieState(state()+(detail.isEmpty()?"":" · "+detail),false);
        if(wasOnline)app.identify(false,"");
    }
    void detach(){
        if(!canDetach()||busy)return;
        epoch++;id="";token="";name="";mode="hybrid";version=-1;pending=false;online=false;returnPath="";
        persist();app.clearMedia();app.setWaitingDetails(null,"");app.identify(false,"");updateUi();app.standaloneUpdate();
    }
    private void persist(){
        prefs.edit().putString("regie_address",address).putString("regie_id",id).putString("regie_token",token)
            .putString("regie_name",name).putString("regie_mode",mode).putInt("regie_version",version)
            .putBoolean("regie_pending",pending).apply();
    }
    void pair(String input,String code){
        if(busy||paired())return;
        final String origin;
        try{origin=origin(input);}
        catch(Exception e){app.regieState("Adresse invalide · IPv4 locale et port de découverte requis",false);app.regieNotice("Saisir l’IPv4 locale de la régie, par exemple 10.10.2.161:8765");return;}
        if(!code.matches("[A-Za-z0-9_-]{8,100}")){app.regieState("Code d’association invalide",false);app.regieNotice("Vérifier le code d’association de la régie");return;}
        address=origin;prefs.edit().putString("regie_address",address).apply();
        busy=true;long requestEpoch=++epoch;
        final JSONObject settings=app.controlOptions();
        try{settings.put("orientation","landscape");}catch(JSONException impossible){}
        app.regieState("Association en cours…",false);
        io.execute(()->{
            try{
                JSONObject data=new JSONObject().put("serial",serial).put("kind","android-tv").put("options",settings).put("code",code);
                JSONObject result=post(origin,"pair","",code,"/api/enroll",data);
                String newId=result.getString("id"),newToken=result.getString("token"),newName=result.getString("name");
                ui.post(()->{if(epoch!=requestEpoch)return;busy=false;address=origin;id=newId;token=newToken;name=newName;mode="hybrid";version=-1;pending=false;online=true;lastContact=SystemClock.elapsedRealtime();persist();app.setWaitingDetails(null,name);updateUi();app.regieNotice("TV associée : "+name);});
            }catch(Exception e){ui.post(()->{if(epoch==requestEpoch){busy=false;String message="Association impossible : "+safeError(e);app.regieState(message,false);app.regieNotice(message);}});}
        });
    }
    private final Runnable tick=new Runnable(){public void run(){
        if(!running)return;
        try{
            if(paired()&&online&&SystemClock.elapsedRealtime()-lastContact>=OFFLINE_TIMEOUT_MS)offline("délai de réponse dépassé");
            if(paired()&&!busy)poll();
        }
        catch(RuntimeException e){busy=false;android.util.Log.w("SoundLiveTV","Préparation du rapport régie",e);}
        finally{if(running)ui.postDelayed(this,2000);}
    }};
    private void poll(){
        busy=true;
        final long requestEpoch=epoch,seq=editSeq,requestNetwork=networkRevision;
        final String host=address,reader=id,secret=token;
        final int base=version;
        final boolean send=online&&pending&&base>=0&&!locked();
        final JSONObject report;
        try{
            report=app.readerReport();
            report.put("id",reader).put("boot",boot).put("kind","android-tv")
                .put("client_release",BuildConfig.VERSION_NAME).put("can_update",false)
                .put("can_reboot",false).put("can_poweroff",false).put("os_capability","unsupported");
            try{app.updateReport(report);}catch(JSONException|RuntimeException e){android.util.Log.w("SoundLiveTV","Informations complémentaires indisponibles, heartbeat conservé",e);}
            if(send)report.put("local_options",app.controlOptions()).put("local_version",base);
        }catch(JSONException|RuntimeException e){busy=false;android.util.Log.w("SoundLiveTV","Rapport lecteur invalide",e);return;}
        io.execute(()->{
            try{
                try{report.put("diagnostic",diagnostic());}
                catch(Exception e){android.util.Log.w("SoundLiveTV","Diagnostic indisponible, maintien du heartbeat",e);}
                if(latency>=0)report.put("latency_ms",latency);
                if(!latencyJob.isEmpty())report.put("latency_test",new JSONObject().put("id",latencyJob).put("ms",latencyJobMs));
                long begin=SystemClock.elapsedRealtime();
                JSONObject result=post(host,"reader",reader,secret,"/api/poll",report);
                latency=SystemClock.elapsedRealtime()-begin;
                latencyJob=result.isNull("latency_test")?"":result.optString("latency_test","");latencyJobMs=latency;
                final JSONObject update=result.optJSONObject("tv_update");
                final JSONObject profile=cachedProfile;
                ui.post(()->{
                    if(epoch!=requestEpoch)return;
                    busy=false;
                    // A valid authenticated reply remains useful if another interface
                    // changed while the request was in flight. Refresh discovery next poll.
                    boolean reconnecting=!online;
                    int newVersion=result.optInt("version",-1);
                    JSONObject options=result.optJSONObject("options");
                    if(newVersion<0||options==null){offline("régie incompatible (1.4.218 minimum)");return;}
                    online=true;lastContact=SystemClock.elapsedRealtime();
                    String nextMode=result.optString("tv_mode","hybrid");
                    mode="locked".equals(nextMode)?"locked":"hybrid";
                    if(locked()){pending=false;prefs.edit().putString("regie_mode",mode).putBoolean("regie_pending",false).apply();}
                    boolean accepted=result.optBoolean("local_accepted",false);
                    boolean newerLocal=editSeq!=seq;
                    boolean conflict=send&&!accepted;
                    boolean remoteChanged=base>=0&&newVersion!=base&&!accepted;
                    boolean preserveLocal=!reconnecting&&!locked()&&!conflict&&!remoteChanged&&(newerLocal||(!send&&pending));
                    version=newVersion;
                    String requestedPath=result.optString("return_path","");
                    returnPath=requestedPath.matches("/retour-ecran/[a-f0-9]{48}")?requestedPath:"";
                    if(preserveLocal){pending=true;}
                    else{
                        pending=false;
                        try{app.applyRegieOptions(options);}
                        catch(RuntimeException e){android.util.Log.w("SoundLiveTV","Application des réglages régie",e);}
                    }
                    JSONObject waiting=result.optJSONObject("waiting");
                    if(waiting!=null){name=waiting.optString("name",name);app.setWaitingDetails(waiting,name);}
                    app.syncReturn();
                    app.identify(result.optBoolean("identify"),name);
                    persist();updateUi();
                    if(reconnecting)app.regieNotice("Régie reconnectée · réglages réappliqués");
                    else if(conflict&&!locked())app.regieNotice("Réglages de la régie prioritaires");
                    if(foreground&&update!=null&&profile!=null)app.remoteUpdate(update,file->downloadApk(profile,reader,secret,update.getString("id"),file,update.getLong("size")));
                    if(foreground&&profile!=null)app.updateMedia(result.optJSONObject("media"),result.optJSONArray("media_catalog"),result.optString("media_revision",""),(item,file,progress)->downloadMedia(profile,reader,secret,item,file,progress));
                    JSONObject preview=result.optJSONObject("preview_request");
                    if(foreground&&!previewBusy&&preview!=null){
                        String job=preview.optString("id","");
                        if(preview.optBoolean("screen")&&"0".equals(preview.optString("output","0"))&&job.matches("[a-f0-9]{24}")&&!job.equals(previewJob)){
                            previewJob=job;sendPreview(profile,reader,secret,job,requestEpoch);
                        }
                    }
                });
            }catch(Exception e){
                android.util.Log.w("SoundLiveTV","Heartbeat régie : "+safeError(e));
                ui.post(()->{if(epoch==requestEpoch){busy=false;if(networkRevision!=requestNetwork){ui.removeCallbacks(tick);ui.post(tick);}else offline(safeError(e));}});
            }
        });
    }
    private void sendPreview(JSONObject profile,String reader,String secret,String job,long requestEpoch){
        if(profile==null)return;
        previewBusy=true;
        final CompletableFuture<android.graphics.Bitmap> capture;
        try{capture=app.capturePreview();}
        catch(RuntimeException e){previewBusy=false;android.util.Log.w("SoundLiveTV","Capture aperçu",e);return;}
        previewIo.execute(()->{
            try{
                JSONObject payload=new JSONObject().put("id",reader).put("job",job);
                android.graphics.Bitmap bitmap=null;
                try{
                    bitmap=capture.get(4,TimeUnit.SECONDS);
                    payload.put("image",android.util.Base64.encodeToString(PreviewPng.encode(bitmap),android.util.Base64.NO_WRAP));
                }catch(Exception e){
                    capture.cancel(false);
                    payload.put("error","Capture de l’application SoundLive TV indisponible. Réessayer.");
                }finally{if(bitmap!=null)bitmap.recycle();}
                if(running&&epoch==requestEpoch){
                    for(String key:new String[]{"private"}){
                        String endpoint=profile.optString(key);if(endpoint.isEmpty())continue;
                        try{request(endpoint.replaceAll("/+$","")+"/api/preview-result","private".equals(key)?profile.getString("ca"):"",secret,payload,false);break;}
                        catch(HttpFailure e){throw e;}catch(Exception e){if(Thread.currentThread().isInterrupted())throw e;}
                    }
                }
            }catch(Exception ignored){}
            finally{ui.post(()->{if(epoch==requestEpoch)previewBusy=false;});}
        });
    }
    private JSONObject diagnostic()throws Exception{
        JSONObject d=new JSONObject();
        int cores=Math.max(1,Runtime.getRuntime().availableProcessors());
        d.put("hostname",Build.MODEL).put("model",Build.MODEL).put("os","Android TV "+Build.VERSION.RELEASE+" (CPU : application)")
          .put("architecture",android.os.Process.is64Bit()?"ARM64":"ARM32").put("cores",cores);
        long now=SystemClock.elapsedRealtime(),cpu=android.os.Process.getElapsedCpuTime();
        long rx=TrafficStats.getUidRxBytes(android.os.Process.myUid()),tx=TrafficStats.getUidTxBytes(android.os.Process.myUid());
        if(previousAt>=0&&now>previousAt&&cpu>=previousCpu)d.put("cpu_pct",Math.min(100.0,100.0*(cpu-previousCpu)/(now-previousAt)/cores));
        ActivityManager.MemoryInfo mem=new ActivityManager.MemoryInfo();
        ((ActivityManager)app.getSystemService(Context.ACTIVITY_SERVICE)).getMemoryInfo(mem);
        d.put("ram_total",mem.totalMem).put("ram_used",Math.max(0,mem.totalMem-mem.availMem));
        StatFs disk=new StatFs(app.getFilesDir().getAbsolutePath());
        d.put("disk_total",disk.getTotalBytes()).put("disk_free",disk.getAvailableBytes()).put("disk_used",disk.getTotalBytes()-disk.getAvailableBytes());
        ConnectivityManager cm=(ConnectivityManager)app.getSystemService(Context.CONNECTIVITY_SERVICE);
        NetworkCapabilities nc=cm.getNetworkCapabilities(cm.getActiveNetwork());
        String type=nc!=null&&nc.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)?"ethernet":nc!=null&&nc.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)?"wifi":"other";
        JSONObject link=new JSONObject().put("id","app").put("name","Trafic de SoundLive TV").put("kind",type).put("connected",nc!=null).put("to_regie",true);
        if(previousAt>=0&&now>previousAt&&previousRx>=0&&rx>=previousRx&&previousTx>=0&&tx>=previousTx){
            link.put("rx_mbps",(rx-previousRx)*0.008/(now-previousAt)).put("tx_mbps",(tx-previousTx)*0.008/(now-previousAt));
        }
        previousAt=now;previousCpu=cpu;previousRx=rx;previousTx=tx;
        d.put("interfaces",new JSONArray().put(link));return d;
    }
    private static String safeError(Exception e){
        if(e instanceof SSLHandshakeException){
            for(Throwable cause=e;cause!=null;cause=cause.getCause()){
                if(cause instanceof java.security.cert.CertificateNotYetValidException)return "certificat HTTPS pas encore valide · vérifier date/heure TV";
                if(cause instanceof java.security.cert.CertificateExpiredException)return "certificat HTTPS expiré · vérifier date/heure TV et régie";
            }
            return "certificat HTTPS invalide";
        }
        if(e instanceof SocketTimeoutException)return "délai dépassé";
        if(e instanceof ConnectException)return "connexion refusée";
        if(e instanceof SecurityException)return "profil HTTPS non authentifié";
        if(e instanceof HttpFailure)return e.getMessage();
        return e.getClass().getSimpleName();
    }
    private static boolean privateIP(String host){
        if(host==null||!host.matches("[0-9]{1,3}(\\.[0-9]{1,3}){3}"))return false;
        String[] parts=host.split("\\.");int[] n=new int[4];
        for(int i=0;i<4;i++){n[i]=Integer.parseInt(parts[i]);if(n[i]>255)return false;}
        return n[0]==10||n[0]==172&&n[1]>=16&&n[1]<=31||n[0]==192&&n[1]==168||n[0]==169&&n[1]==254;
    }
    private static String origin(String input)throws Exception{
        String raw=input.trim();if(!raw.contains("://"))raw="http://"+raw;
        URI u=new URI(raw);
        boolean https="https".equalsIgnoreCase(u.getScheme());
        if(!("http".equalsIgnoreCase(u.getScheme())||https)||!privateIP(u.getHost())||u.getUserInfo()!=null||u.getQuery()!=null||u.getFragment()!=null||
            !("".equals(u.getPath())||"/".equals(u.getPath())))throw new IOException("IPv4 locale requise");
        int port=u.getPort()<0?8765:u.getPort();
        // L'adresse de découverte n'est jamais utilisée pour transmettre le code ou le jeton.
        // Une URL HTTPS standard copiée de la régie est ramenée au port de découverte.
        if(https){if(port!=8765&&port!=8766)throw new IOException("Indiquer le port HTTP de découverte");port=8765;}
        if(port<1||port>65535)throw new IOException("Port invalide");
        return "http://"+u.getHost()+":"+port;
    }
    private static String quote(String s){
        StringBuilder b=new StringBuilder("\"");
        for(char c:s.toCharArray()){
            switch(c){case '"':b.append("\\\"");break;case '\\':b.append("\\\\");break;case '\b':b.append("\\b");break;case '\f':b.append("\\f");break;case '\n':b.append("\\n");break;case '\r':b.append("\\r");break;case '\t':b.append("\\t");break;
                default:if(c<32||c>=127)b.append(String.format(Locale.ROOT,"\\u%04x",(int)c));else b.append(c);}
        }return b.append('"').toString();
    }
    private static String proof(String secret,String purpose,JSONObject obj)throws Exception{
        TreeSet<String> keys=new TreeSet<>();obj.keys().forEachRemaining(keys::add);
        StringBuilder body=new StringBuilder("[").append(quote(purpose)).append(",{");boolean first=true;
        for(String key:keys){Object v=obj.get(key);if(!(v instanceof String))throw new SecurityException("Profil non textuel");if(!first)body.append(',');first=false;body.append(quote(key)).append(':').append(quote((String)v));}
        body.append("}]");Mac mac=Mac.getInstance("HmacSHA256");mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8),"HmacSHA256"));
        return hex(mac.doFinal(body.toString().getBytes(StandardCharsets.US_ASCII)));
    }
    private static String hex(byte[] bytes){StringBuilder b=new StringBuilder();for(byte x:bytes)b.append(String.format(Locale.ROOT,"%02x",x&255));return b.toString();}
    private static SSLSocketFactory tls(String ca)throws Exception{
        java.security.cert.Certificate cert=CertificateFactory.getInstance("X.509").generateCertificate(new ByteArrayInputStream(ca.getBytes(StandardCharsets.US_ASCII)));
        KeyStore ks=KeyStore.getInstance(KeyStore.getDefaultType());ks.load(null);ks.setCertificateEntry("soundlive",cert);
        TrustManagerFactory tm=TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());tm.init(ks);
        SSLContext ssl=SSLContext.getInstance("TLS");ssl.init(null,tm.getTrustManagers(),null);return ssl.getSocketFactory();
    }
    private static final class HttpFailure extends IOException{HttpFailure(int code,String path){super("HTTP "+code+" · "+("/api/transport".equals(path)?"découverte":"/api/enroll".equals(path)?"association":"communication"));}}
    private JSONObject request(String endpoint,String ca,String bearer,JSONObject payload,boolean discovery)throws Exception{
        URL url=new URL(endpoint);
        boolean https="https".equals(url.getProtocol());
        if(!https&&!(discovery&&"http".equals(url.getProtocol())&&privateIP(url.getHost())&&"/api/transport".equals(url.getPath())&&bearer==null))throw new SecurityException("HTTPS obligatoire");
        if(url.getUserInfo()!=null)throw new SecurityException("URL invalide");
        HttpURLConnection conn=connect(url);
        try{
            if(https&&!ca.isEmpty())((HttpsURLConnection)conn).setSSLSocketFactory(tls(ca));
            conn.setInstanceFollowRedirects(false);conn.setConnectTimeout(3500);conn.setReadTimeout(3500);
            conn.setRequestMethod("POST");conn.setDoOutput(true);conn.setRequestProperty("Content-Type","application/json");
            // Avoid reusing a TCP connection established before a DHCP change.
            conn.setRequestProperty("Connection","close");
            if(bearer!=null)conn.setRequestProperty("Authorization","Bearer "+bearer);
            try(OutputStream out=conn.getOutputStream()){out.write(payload.toString().getBytes(StandardCharsets.UTF_8));}
            int status=conn.getResponseCode();if(status!=200)throw new HttpFailure(status,url.getPath());
            try(InputStream in=conn.getInputStream();ByteArrayOutputStream out=new ByteArrayOutputStream()){
                byte[] buffer=new byte[4096];int n;while((n=in.read(buffer))!=-1){if(out.size()+n>2097152)throw new IOException("Réponse trop longue");out.write(buffer,0,n);}
                return new JSONObject(out.toString("UTF-8"));
            }
        }finally{conn.disconnect();}
    }
    private HttpURLConnection connect(URL url)throws Exception{
        HttpURLConnection conn=null;
        if(privateIP(url.getHost())){
            ConnectivityManager cm=(ConnectivityManager)app.getSystemService(Context.CONNECTIVITY_SERVICE);
            InetAddress ip=InetAddress.getByName(url.getHost());
            Network selected=null,active=cm.getActiveNetwork();int prefix=0;
            for(Network n:cm.getAllNetworks()){
                LinkProperties lp=cm.getLinkProperties(n);NetworkCapabilities nc=cm.getNetworkCapabilities(n);
                if(lp==null||nc==null||!(nc.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)||nc.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)))continue;
                for(RouteInfo route:lp.getRoutes())if(route.matches(ip)){
                    int bits=route.getDestination().getPrefixLength();
                    if(bits>0&&(bits>prefix||(bits==prefix&&n.equals(active)))){prefix=bits;selected=n;}
                }
            }
            if(selected!=null)conn=(HttpURLConnection)selected.openConnection(url,java.net.Proxy.NO_PROXY);
        }
        return conn==null?(HttpURLConnection)url.openConnection(java.net.Proxy.NO_PROXY):conn;
    }
    boolean hasReturnPath(){return !returnPath.isEmpty();}
    byte[] returnResource(boolean state)throws Exception{
        JSONObject profile=cachedProfile;
        String path=returnPath;
        if(profile==null||!path.matches("/retour-ecran/[a-f0-9]{48}"))throw new IOException("Retour non affecté");
        Exception last=null;
        for(String kind:new String[]{"private"}){
            String endpoint=profile.optString(kind);
            if(endpoint.isEmpty())continue;
            URL url=new URL(endpoint.replaceAll("/+$","")+path+(state?"/state":""));
            if(!"https".equals(url.getProtocol())||url.getUserInfo()!=null)throw new SecurityException("HTTPS obligatoire");
            HttpURLConnection conn=null;
            try{
                conn=connect(url);
                if("private".equals(kind))((HttpsURLConnection)conn).setSSLSocketFactory(tls(profile.getString("ca")));
                conn.setInstanceFollowRedirects(false);conn.setConnectTimeout(3500);conn.setReadTimeout(3500);
                conn.setRequestProperty("Accept",state?"application/json":"text/html");
                int code=conn.getResponseCode();
                if(code!=200)throw new HttpFailure(code,url.getPath());
                try(InputStream in=conn.getInputStream();ByteArrayOutputStream out=new ByteArrayOutputStream()){
                    byte[] buffer=new byte[4096];int n;
                    while((n=in.read(buffer))!=-1){if(out.size()+n>1048576)throw new IOException("Retour trop volumineux");out.write(buffer,0,n);}
                    return out.toByteArray();
                }
            }catch(HttpFailure e){throw e;}catch(Exception e){last=e;}
            finally{if(conn!=null)conn.disconnect();}
        }
        if(last!=null)throw last;throw new IOException("Retour indisponible");
    }
    private void downloadMedia(JSONObject profile,String reader,String secret,TvMedia.Item item,File file,TvMedia.Progress progress)throws Exception{
        Exception last=null;
        for(String k:new String[]{"private"}){
            String endpoint=profile.optString(k);if(endpoint.isEmpty())continue;
            URL url=new URL(endpoint.replaceAll("/+$","")+"/api/client-media?id="+Uri.encode(reader)+"&file="+Uri.encode(item.id));
            if(!"https".equals(url.getProtocol())||url.getUserInfo()!=null)throw new SecurityException("HTTPS obligatoire");
            HttpURLConnection conn=null;
            try{
                conn=connect(url);
                if("private".equals(k))((HttpsURLConnection)conn).setSSLSocketFactory(tls(profile.getString("ca")));
                conn.setInstanceFollowRedirects(false);conn.setConnectTimeout(6000);conn.setReadTimeout(15000);
                conn.setRequestProperty("Authorization","Bearer "+secret);
                int status=conn.getResponseCode();if(status!=200)throw new HttpFailure(status,url.getPath());
                try(InputStream in=conn.getInputStream()){TvMedia.copy(in,item,file,progress);}
                return;
            }catch(HttpFailure e){throw e;}catch(Exception e){last=e;if(Thread.currentThread().isInterrupted())throw e;}
            finally{if(conn!=null)conn.disconnect();}
        }
        if(last!=null)throw last;throw new IOException("HTTPS indisponible");
    }
    private void downloadApk(JSONObject profile,String reader,String secret,String job,File file,long size)throws Exception{
        Exception last=null;
        for(String k:new String[]{"private"}){
            String endpoint=profile.optString(k);if(endpoint.isEmpty())continue;
            URL url=new URL(endpoint.replaceAll("/+$","")+"/api/tv-apk?id="+Uri.encode(reader)+"&job="+Uri.encode(job));
            if(!"https".equals(url.getProtocol())||url.getUserInfo()!=null)throw new SecurityException("HTTPS obligatoire");
            HttpURLConnection conn=null;
            try{
                conn=connect(url);
                if("private".equals(k))((HttpsURLConnection)conn).setSSLSocketFactory(tls(profile.getString("ca")));
                conn.setInstanceFollowRedirects(false);conn.setConnectTimeout(6000);conn.setReadTimeout(15000);
                conn.setRequestProperty("Authorization","Bearer "+secret);
                int status=conn.getResponseCode();if(status!=200)throw new HttpFailure(status,url.getPath());
                try(InputStream in=conn.getInputStream()){TvUpdate.copy(in,file,size);}
                return;
            }catch(HttpFailure e){throw e;}catch(Exception e){last=e;}
            finally{if(conn!=null)conn.disconnect();}
        }
        if(last!=null)throw last;throw new IOException("HTTPS indisponible");
    }
    private static boolean validPrivateEndpoint(String endpoint){
        try{
            URL url=new URL(endpoint);
            return "https".equals(url.getProtocol())&&privateIP(url.getHost())&&url.getUserInfo()==null;
        }catch(MalformedURLException e){return false;}
    }
    private JSONObject discover(String origin,String kind,String identity,String secret)throws Exception{
        String key=origin+"\n"+kind+"\n"+identity+"\n"+secret;
        long revision=networkRevision;
        if(!key.equals(cachedKey)){cachedKey=key;cachedProfile=null;}
        if(profileNetworkRevision!=revision){profileAt=0;profileNetworkRevision=revision;}
        long now=SystemClock.elapsedRealtime();
        if(cachedProfile!=null&&profileAt>0&&now-profileAt<60000)return cachedProfile;
        byte[] rnd=new byte[32];new SecureRandom().nextBytes(rnd);String nonce=hex(rnd);
        JSONObject challenge=new JSONObject().put("kind",kind).put("identity",identity).put("nonce",nonce);
        challenge.put("proof",proof(secret,"transport-request",challenge));
        JSONObject p;
        try{p=request(origin+"/api/transport","",null,challenge,true);}
        catch(IOException e){
            JSONObject cached=cachedProfile;
            if(cached==null||e instanceof HttpFailure)throw e;
            String endpoint=cached.optString("private");
            if(validPrivateEndpoint(endpoint)){
                URL localUrl=new URL(endpoint);
                String alternate="http://"+localUrl.getHost()+":8765";
                if(!alternate.equals(origin)){
                    try{p=request(alternate+"/api/transport","",null,challenge,true);}
                    catch(IOException retry){if(retry instanceof HttpFailure)throw retry;return cached;}
                }else return cached;
            }else throw e;
        }
        String signature=p.getString("proof");p.remove("proof");
        if(!nonce.equals(p.optString("nonce"))||!MessageDigest.isEqual(signature.getBytes(StandardCharsets.US_ASCII),proof(secret,"transport-response",p).getBytes(StandardCharsets.US_ASCII)))throw new SecurityException("Profil non authentifié");
        String local=p.optString("private");
        if(!validPrivateEndpoint(local)||p.optString("ca").isEmpty())throw new SecurityException("Profil HTTPS privé invalide");
        cachedProfile=p;profileAt=revision==networkRevision?now:0;return p;
    }
    private JSONObject post(String origin,String kind,String identity,String secret,String path,JSONObject payload)throws Exception{
        JSONObject p=discover(origin,kind,identity,secret);Exception last=null;
        String bearer="reader".equals(kind)?secret:null;
        for(String k:new String[]{"private"}){
            String endpoint=p.optString(k);if(endpoint.isEmpty())continue;
            try{return request(endpoint.replaceAll("/+$","")+path,"private".equals(k)?p.getString("ca"):"",bearer,payload,false);}
            catch(HttpFailure e){throw e;}catch(Exception e){last=e;}
        }
        profileAt=0; // Renew the signed LAN profile on the next heartbeat.
        if(last!=null)throw last;throw new IOException("HTTPS privé indisponible");
    }
}
