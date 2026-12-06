package fr.soundlive.camera;

import android.app.ActivityManager;
import android.content.Context;
import android.net.ConnectivityManager;
import android.net.NetworkCapabilities;
import android.net.TrafficStats;
import android.net.Network;
import android.net.LinkProperties;
import android.net.RouteInfo;
import android.os.*;
import org.json.*;
import java.net.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.security.cert.CertificateFactory;
import java.util.concurrent.*;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import javax.net.ssl.*;

final class MobileAgent {
    private final Context context;
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private volatile boolean busy=false, debug=false;
    private volatile int generation=0;
    private volatile String status="Agent inactif";
    private Double latency;
    private long previousTx=-1,previousRx=-1,previousAt=0;
    private long previousCpu=-1,previousCpuAt=-1;
    private int previousCores=0;
    private String profileKey="";
    private JSONObject profile;
    private long profileUntil=0;
    private final java.util.ArrayDeque<String> logs=new java.util.ArrayDeque<>();
    MobileAgent(Context c){context=c.getApplicationContext();}
    String status(){return status;}
    boolean isDebug(){return debug;}
    void setDebug(boolean enabled){debug=enabled;if(enabled)log("Mode débogage activé");}
    synchronized String journal(){return String.join("\n",logs);}
    synchronized void clearJournal(){logs.clear();}
    private synchronized void log(String message){
        if(!debug)return;
        // Never log tokens, signatures, nonces, certificate bodies or raw HTTP bodies.
        String safe=message.replaceAll("(?i)[0-9a-f]{64,}","[masqué]");
        String time=new java.text.SimpleDateFormat("HH'h'mm's'ss.SSS",java.util.Locale.FRANCE).format(new java.util.Date());
        String line=time+"  "+safe;
        logs.addLast(line);while(logs.size()>160)logs.removeFirst();
        android.util.Log.d("SoundLiveAgent",line);
    }
    void event(String message){log(message);}
    private void state(int epoch,String value){if(epoch==generation){status=value;log(value);}}
    void stop(){generation++;status="Agent inactif";log("Arrêt agent");}
    void destroy(){stop();worker.shutdownNow();}
    private static boolean privateIPv4(String host){
        if(host==null||!host.matches("[0-9]{1,3}(\\.[0-9]{1,3}){3}"))return false;
        String[] parts=host.split("\\.");int[] n=new int[4];
        for(int i=0;i<4;i++){n[i]=Integer.parseInt(parts[i]);if(n[i]>255)return false;}
        return n[0]==10||(n[0]==172&&n[1]>=16&&n[1]<=31)||(n[0]==192&&n[1]==168)||(n[0]==169&&n[1]==254);
    }
    static boolean validServer(String value){
        try{
            URI u=new URI(value.trim());
            return ("https".equalsIgnoreCase(u.getScheme())||("http".equalsIgnoreCase(u.getScheme())&&privateIPv4(u.getHost())&&(u.getPort()==8765||u.getPort()==-1)))&&u.getHost()!=null&&u.getUserInfo()==null&&u.getQuery()==null&&u.getFragment()==null&&(u.getPath()==null||u.getPath().isEmpty()||u.getPath().equals("/"))&&(u.getPort()==-1||u.getPort()>0&&u.getPort()<=65535);
        }catch(Exception e){return false;}
    }
    private static byte[] hexBytes(String value){
        byte[] key=new byte[value.length()/2];for(int i=0;i<key.length;i++)key[i]=(byte)Integer.parseInt(value.substring(i*2,i*2+2),16);return key;
    }
    private static String hmac(String token,byte[] body)throws Exception{return sign(hexBytes(token),body);}
    private static String sign(byte[] key,byte[] body)throws Exception{
        Mac mac=Mac.getInstance("HmacSHA256");mac.init(new SecretKeySpec(key,"HmacSHA256"));
        StringBuilder out=new StringBuilder();for(byte b:mac.doFinal(body))out.append(String.format(java.util.Locale.ROOT,"%02x",b&255));return out.toString();
    }
    // Match Python json.dumps(sort_keys=True,separators=(",",":"),ensure_ascii=True).
    private static String quote(String value){
        StringBuilder b=new StringBuilder("\"");
        for(int i=0;i<value.length();i++){
            char c=value.charAt(i);
            switch(c){case '"':b.append("\\\"");break;case '\\':b.append("\\\\");break;case '\b':b.append("\\b");break;case '\f':b.append("\\f");break;case '\n':b.append("\\n");break;case '\r':b.append("\\r");break;case '\t':b.append("\\t");break;default:if(c<32||c>=127)b.append(String.format(java.util.Locale.ROOT,"\\u%04x",(int)c));else b.append(c);}
        }return b.append('"').toString();
    }
    private static String canonical(JSONObject object)throws Exception{
        java.util.TreeSet<String> keys=new java.util.TreeSet<>();object.keys().forEachRemaining(keys::add);
        StringBuilder b=new StringBuilder("{");boolean first=true;
        for(String key:keys){Object v=object.get(key);if(!(v instanceof String))throw new IOException("Profil TLS inattendu");if(!first)b.append(',');first=false;b.append(quote(key)).append(':').append(quote((String)v));}
        return b.append('}').toString();
    }
    private static String proof(String token,String purpose,JSONObject value)throws Exception{
        return sign(token.getBytes(StandardCharsets.US_ASCII),("["+quote(purpose)+","+canonical(value)+"]").getBytes(StandardCharsets.US_ASCII));
    }
    private static boolean same(String a,String b){return java.security.MessageDigest.isEqual(a.getBytes(StandardCharsets.US_ASCII),b.getBytes(StandardCharsets.US_ASCII));}
    private static SSLSocketFactory privateTLS(String ca)throws Exception{
        String pem=ca.trim();
        byte[] der=android.util.Base64.decode(pem.replace("-----BEGIN CERTIFICATE-----","").replace("-----END CERTIFICATE-----","").replaceAll("\\s",""),android.util.Base64.DEFAULT);
        java.security.cert.Certificate cert=CertificateFactory.getInstance("X.509").generateCertificate(new ByteArrayInputStream(der));
        KeyStore store=KeyStore.getInstance(KeyStore.getDefaultType());store.load(null);store.setCertificateEntry("soundlive",cert);
        TrustManagerFactory tm=TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());tm.init(store);
        SSLContext ssl=SSLContext.getInstance("TLS");ssl.init(null,tm.getTrustManagers(),null);return ssl.getSocketFactory();
    }
    private HttpURLConnection request(String endpoint,String ca,byte[] body,String signature)throws Exception{
        URL url=new URL(endpoint);
        // No diagnostics over cleartext; discovery is restricted to RFC1918/link-local IPv4.
        if(!"https".equals(url.getProtocol())&&!(signature==null&&"http".equals(url.getProtocol())&&privateIPv4(url.getHost())&&url.getPort()==8765&&"/api/transport".equals(url.getPath())))throw new IOException("Transport non autorisé");
        HttpURLConnection c=null;
        if(privateIPv4(url.getHost())){
            // Isolated Wi-Fi may not be Android's default Internet network.
            ConnectivityManager cm=(ConnectivityManager)context.getSystemService(Context.CONNECTIVITY_SERVICE);
            InetAddress ip=InetAddress.getByName(url.getHost());
            Network selected=null;int prefix=-1;
            for(Network n:cm.getAllNetworks()){
                NetworkCapabilities caps=cm.getNetworkCapabilities(n);LinkProperties lp=cm.getLinkProperties(n);
                if(caps==null||lp==null||!(caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)||caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)))continue;
                for(RouteInfo route:lp.getRoutes())if(route.getDestination().getPrefixLength()>prefix&&route.getDestination().getPrefixLength()>0&&route.matches(ip)){
                    selected=n;prefix=route.getDestination().getPrefixLength();
                }
            }
            if(selected!=null){c=(HttpURLConnection)selected.openConnection(url,Proxy.NO_PROXY);log("Réseau Wi-Fi/Ethernet local sélectionné");}
        }
        if(c==null)c=(HttpURLConnection)url.openConnection(Proxy.NO_PROXY);
        try{
            if(c instanceof HttpsURLConnection&&!ca.trim().isEmpty())((HttpsURLConnection)c).setSSLSocketFactory(privateTLS(ca));
            c.setInstanceFollowRedirects(false);c.setConnectTimeout(3500);c.setReadTimeout(3500);c.setRequestMethod("POST");c.setDoOutput(true);
            c.setRequestProperty("Content-Type","application/json");
            if(signature!=null)c.setRequestProperty("X-SoundLive-Agent",signature);
            try(OutputStream out=c.getOutputStream()){out.write(body);}
            return c;
        }catch(Exception e){c.disconnect();throw e;}
    }
    private static final class HttpFailure extends IOException {
        final int code;
        HttpFailure(int code,String path){super("HTTP "+code+" — "+(code==403?"nom/jeton refusé ou IP bloquée":code==400?"requête ou horodatage invalide":code==426?"HTTPS obligatoire":"réponse régie inattendue")+" ("+path+")");this.code=code;}
    }
    private String readResponse(HttpURLConnection c)throws Exception{
        int code=c.getResponseCode();log(c.getURL().getPath()+" → HTTP "+code);
        if(code!=200)throw new HttpFailure(code,c.getURL().getPath());
        try(InputStream in=c.getInputStream();ByteArrayOutputStream out=new ByteArrayOutputStream()){
            byte[] buf=new byte[2048];int n;while((n=in.read(buf))!=-1){if(out.size()+n>32768)throw new IOException("Réponse trop longue");out.write(buf,0,n);}return out.toString("UTF-8");
        }
    }
    private JSONObject discover(String server,String token,String ca,String host,boolean force)throws Exception{
        String key=server+"\n"+host+"\n"+token+"\n"+ca;
        if(!key.equals(profileKey)){profileKey=key;profile=null;profileUntil=0;}
        long now=SystemClock.elapsedRealtime();if(!force&&profile!=null&&now<profileUntil)return profile;
        byte[] random=new byte[32];new java.security.SecureRandom().nextBytes(random);
        StringBuilder nonce=new StringBuilder();for(byte b:random)nonce.append(String.format(java.util.Locale.ROOT,"%02x",b&255));
        JSONObject challenge=new JSONObject().put("kind","agent").put("identity",host).put("nonce",nonce.toString());
        String signature=proof(token,"transport-request",challenge);challenge.put("proof",signature);
        byte[] body=challenge.toString().getBytes(StandardCharsets.UTF_8);
        URI uri=new URI(server);String origin=server.replaceAll("/+$","");
        java.util.LinkedHashMap<String,String> candidates=new java.util.LinkedHashMap<>();
        if(privateIPv4(uri.getHost()))candidates.put("http://"+uri.getHost()+":8765","");
        if(profile!=null&&profile.has("private"))candidates.put(profile.getString("private"),profile.getString("ca"));
        if("https".equalsIgnoreCase(uri.getScheme()))candidates.put(origin,ca);
        Exception last=null;
        for(java.util.Map.Entry<String,String> candidate:candidates.entrySet()){
            HttpURLConnection c=null;
            try{
                log("Découverte : "+candidate.getKey()+" · "+host);
                c=request(candidate.getKey()+"/api/transport",candidate.getValue(),body,null);
                JSONObject data=new JSONObject(readResponse(c));String signed=data.getString("proof");data.remove("proof");
                if(!nonce.toString().equals(data.optString("nonce"))||!same(signed,proof(token,"transport-response",data)))throw new SecurityException("Profil HTTPS non authentifié");
                String local=data.optString("private"),pub=data.optString("public");
                if(!local.isEmpty()&&(!validServer(local)||!local.startsWith("https://")||data.optString("ca").isEmpty()))throw new SecurityException("Profil HTTPS privé invalide");
                if(!pub.isEmpty()&&(!validServer(pub)||!pub.startsWith("https://")))throw new SecurityException("Profil HTTPS public invalide");
                if(local.isEmpty()&&pub.isEmpty())throw new IOException("HTTPS indisponible sur la régie");
                log("Profil authentifié · privé="+(local.isEmpty()?"—":local)+" · public="+(pub.isEmpty()?"—":pub));
                profile=data;profileUntil=now+60000;return profile;
            }catch(HttpFailure e){log(message(e));if(e.code==403)throw e;last=e;}catch(SecurityException e){throw e;}catch(Exception e){log("Découverte : "+message(e));last=e;}finally{if(c!=null)c.disconnect();}
        }
        if(!force&&profile!=null){profileUntil=now+15000;log("Profil HTTPS authentifié conservé");return profile;}
        if(!force&&"https".equalsIgnoreCase(uri.getScheme())){
            log("Essai direct HTTPS configuré");
            return new JSONObject().put(ca.trim().isEmpty()?"public":"private",origin).put("ca",ca);
        }
        throw new IOException("Découverte régie impossible"+(last==null?"":" : "+message(last)),last);
    }
    private static String message(Exception e){
        if(e instanceof SSLHandshakeException)return "Certificat HTTPS non reconnu ou invalide";
        if(e instanceof SSLPeerUnverifiedException)return "Nom/IP du certificat HTTPS incorrect";
        if(e instanceof java.net.UnknownHostException)return "Nom DNS introuvable";
        if(e instanceof java.net.ConnectException)return "Connexion refusée ou réseau inaccessible";
        if(e instanceof java.net.SocketTimeoutException)return "Délai de connexion dépassé";
        if(e instanceof HttpFailure||e instanceof IOException||e instanceof SecurityException){String detail=e.getMessage();if(detail!=null)return detail.substring(0,Math.min(detail.length(),180)).replaceAll("(?i)[0-9a-f]{64,}","[masqué]");}
        return e.getClass().getSimpleName();
    }
    private JSONObject metrics(String source,int width,int height,double fps,int tally,int receivers,boolean mic,String format)throws Exception{
        JSONObject d=new JSONObject();
        d.put("os","Android "+Build.VERSION.RELEASE+" · "+Build.MODEL);d.put("architecture",Build.SUPPORTED_ABIS[0]);
        // CPU time of this process (Java + native NDI threads), normalized to the
        // total time available on the logical CPUs visible to the application.
        // Android restricts access to device-wide /proc/stat for ordinary apps.
        int cores=Math.max(1,Runtime.getRuntime().availableProcessors());
        long cpu=android.os.Process.getElapsedCpuTime(),cpuAt=SystemClock.elapsedRealtime();
        d.put("cpu_scope","process");d.put("cpu_cores",cores);
        if(previousCpu>=0&&cpu>=previousCpu&&cpuAt>previousCpuAt&&cores==previousCores){
            double pct=Math.min(100.0,Math.max(0.0,100.0*(cpu-previousCpu)/(cpuAt-previousCpuAt)/cores));
            d.put("cpu_pct",pct);log(String.format(java.util.Locale.ROOT,"CPU application : %.1f %% (%d CPU logiques)",pct,cores));
        }
        previousCpu=cpu;previousCpuAt=cpuAt;previousCores=cores;
        ActivityManager am=(ActivityManager)context.getSystemService(Context.ACTIVITY_SERVICE);ActivityManager.MemoryInfo m=new ActivityManager.MemoryInfo();am.getMemoryInfo(m);
        d.put("ram_total",m.totalMem);d.put("ram_used",Math.max(0,m.totalMem-m.availMem));
        StatFs disk=new StatFs(context.getFilesDir().getAbsolutePath());d.put("disk_total",disk.getTotalBytes());d.put("disk_free",disk.getAvailableBytes());d.put("disk_used",disk.getTotalBytes()-disk.getAvailableBytes());
        BatteryManager bm=(BatteryManager)context.getSystemService(Context.BATTERY_SERVICE);
        int battery=bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY);if(battery>=0&&battery<=100)d.put("battery_pct",battery);
        d.put("charging",bm.isCharging());
        android.content.Intent batteryState=context.registerReceiver(null,new android.content.IntentFilter(android.content.Intent.ACTION_BATTERY_CHANGED));
        if(batteryState!=null&&batteryState.hasExtra(BatteryManager.EXTRA_TEMPERATURE)){
            int tenth=batteryState.getIntExtra(BatteryManager.EXTRA_TEMPERATURE,Integer.MIN_VALUE);
            if(tenth>=-400&&tenth<=1000&&tenth!=0){d.put("battery_temp_c",tenth/10.0);log(String.format(java.util.Locale.ROOT,"Température batterie : %.1f °C",tenth/10.0));}
        }
        d.put("thermal_platform","android");
        if(Build.VERSION.SDK_INT>=29){PowerManager pm=(PowerManager)context.getSystemService(Context.POWER_SERVICE);d.put("thermal",pm.getCurrentThermalStatus());}
        d.put("camera_source",source);d.put("camera_width",width);d.put("camera_height",height);d.put("camera_fps",fps);d.put("camera_tally",tally);d.put("camera_receivers",receivers);d.put("camera_audio",mic);d.put("camera_format",format);
        ConnectivityManager cm=(ConnectivityManager)context.getSystemService(Context.CONNECTIVITY_SERVICE);
        NetworkCapabilities nc=cm.getNetworkCapabilities(cm.getActiveNetwork());
        String kind=nc!=null&&nc.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)?"wifi":nc!=null&&nc.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)?"ethernet":"other";
        JSONObject link=new JSONObject().put("name","Trafic de l’application").put("kind",kind).put("connected",nc!=null).put("to_regie",true);
        long now=SystemClock.elapsedRealtime(),tx=TrafficStats.getUidTxBytes(android.os.Process.myUid()),rx=TrafficStats.getUidRxBytes(android.os.Process.myUid());
        if(previousAt>0&&now>previousAt&&tx>=previousTx&&rx>=previousRx&&previousTx>=0&&previousRx>=0){link.put("tx_mbps",(tx-previousTx)*0.008/(now-previousAt));link.put("rx_mbps",(rx-previousRx)*0.008/(now-previousAt));}
        previousAt=now;previousTx=tx;previousRx=rx;d.put("traffic_scope","process");d.put("interfaces",new JSONArray().put(link));return d;
    }
    static String hostOf(String source,String fallback){int split=source.indexOf(" (");return split>0?source.substring(0,split).trim():fallback.trim();}
    void test(String server,String token,String ca,String host){
        submit(server,token,ca,host,"",0,0,0,0,0,false,"",true);
    }
    void poll(String server,String token,String ca,String source,String fallback,int width,int height,double fps,int tally,int receivers,boolean mic,String format){
        submit(server,token,ca,hostOf(source,fallback),source,width,height,fps,tally,receivers,mic,format,false);
    }
    private void submit(String server,String token,String ca,String host,String source,int width,int height,double fps,int tally,int receivers,boolean mic,String format,boolean test){
        if(busy){if(test)log("Test ignoré : requête déjà en cours");return;}
        int epoch=generation;
        if(!validServer(server)){state(epoch,"Agent hors ligne : adresse régie invalide");return;}
        if(!token.matches("[0-9a-f]{64}")){state(epoch,"Agent hors ligne : jeton invalide");return;}
        if(host.isEmpty()){state(epoch,"Agent hors ligne : nom NDI non identifié");return;}
        busy=true;
        worker.execute(()->{
            try{
                if(epoch!=generation)return;
                log((test?"Test":"Diagnostic")+" · émetteur="+host+(test?"":" · source="+source+" · "+width+"×"+height+" "+String.format(java.util.Locale.ROOT,"%.1f",fps)+" FPS · "+format+" · tally="+tally+" · récepteurs="+receivers));
                JSONObject endpoints=discover(server,token,ca,host,test);
                if(epoch!=generation)return;
                if(test){state(epoch,"Test OK : nom/jeton validés, profil HTTPS authentifié");return;}
                JSONObject data=new JSONObject().put("host",host).put("version","mobile-0.3.6").put("timestamp",System.currentTimeMillis()/1000).put("diagnostic",metrics(source,width,height,fps,tally,receivers,mic,format));
                if(latency!=null)data.put("latency_ms",latency);
                byte[] body=data.toString().getBytes(StandardCharsets.UTF_8);
                Exception last=null;
                for(String kind:new String[]{"private","public"}){
                    String address=endpoints.optString(kind);if(address.isEmpty())continue;
                    HttpURLConnection c=null;
                    try{
                        if(epoch!=generation)return;
                        log("Envoi HTTPS "+kind+" : "+address);
                        long started=SystemClock.elapsedRealtime();
                        c=request(address+"/api/emetteur/poll",kind.equals("private")?endpoints.optString("ca"):"",body,hmac(token,body));
                        readResponse(c);
                        latency=(double)(SystemClock.elapsedRealtime()-started);
                        state(epoch,"Agent connecté · HTTPS "+(kind.equals("private")?"privé":"public")+" · "+Math.round(latency)+" ms");
                        return;
                    }catch(HttpFailure e){throw e;}catch(Exception e){log("Échec HTTPS "+kind+" : "+message(e));last=e;}finally{if(c!=null)c.disconnect();}
                }
                if(last!=null)throw last;throw new IOException("Aucune adresse HTTPS disponible");
            }catch(Exception e){latency=null;state(epoch,"Agent hors ligne : "+message(e));}
            finally{busy=false;}
        });
    }
}
