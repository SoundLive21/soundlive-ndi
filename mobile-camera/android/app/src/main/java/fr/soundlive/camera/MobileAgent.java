package fr.soundlive.camera;

import android.app.ActivityManager;
import android.content.Context;
import android.net.ConnectivityManager;
import android.net.NetworkCapabilities;
import android.net.TrafficStats;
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
    private volatile boolean busy=false;
    private volatile int generation=0;
    private volatile String status="Agent inactif";
    private Double latency;
    private long previousTx=-1,previousRx=-1,previousAt=0;
    MobileAgent(Context c){context=c.getApplicationContext();}
    String status(){return status;}
    void stop(){generation++;status="Agent inactif";}
    void destroy(){stop();worker.shutdownNow();}
    static boolean validServer(String value){
        try{
            URI u=new URI(value.trim());
            return "https".equalsIgnoreCase(u.getScheme())&&u.getHost()!=null&&u.getUserInfo()==null&&u.getQuery()==null&&u.getFragment()==null&&(u.getPath()==null||u.getPath().isEmpty()||u.getPath().equals("/"));
        }catch(Exception e){return false;}
    }
    private static byte[] hexBytes(String value){
        byte[] key=new byte[value.length()/2];for(int i=0;i<key.length;i++)key[i]=(byte)Integer.parseInt(value.substring(i*2,i*2+2),16);return key;
    }
    private static String hmac(String token,byte[] body)throws Exception{
        Mac mac=Mac.getInstance("HmacSHA256");mac.init(new SecretKeySpec(hexBytes(token),"HmacSHA256"));
        StringBuilder out=new StringBuilder();for(byte b:mac.doFinal(body))out.append(String.format(java.util.Locale.ROOT,"%02x",b&255));return out.toString();
    }
    private JSONObject metrics(String source,int width,int height,double fps,int tally,int receivers,boolean mic,String format)throws Exception{
        JSONObject d=new JSONObject();
        d.put("os","Android "+Build.VERSION.RELEASE+" · "+Build.MODEL);d.put("architecture",Build.SUPPORTED_ABIS[0]);
        ActivityManager am=(ActivityManager)context.getSystemService(Context.ACTIVITY_SERVICE);ActivityManager.MemoryInfo m=new ActivityManager.MemoryInfo();am.getMemoryInfo(m);
        d.put("ram_total",m.totalMem);d.put("ram_used",Math.max(0,m.totalMem-m.availMem));
        StatFs disk=new StatFs(context.getFilesDir().getAbsolutePath());d.put("disk_total",disk.getTotalBytes());d.put("disk_free",disk.getAvailableBytes());d.put("disk_used",disk.getTotalBytes()-disk.getAvailableBytes());
        BatteryManager bm=(BatteryManager)context.getSystemService(Context.BATTERY_SERVICE);
        int battery=bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY);if(battery>=0&&battery<=100)d.put("battery_pct",battery);
        d.put("charging",bm.isCharging());
        if(Build.VERSION.SDK_INT>=29){PowerManager pm=(PowerManager)context.getSystemService(Context.POWER_SERVICE);d.put("thermal",pm.getCurrentThermalStatus());}
        d.put("camera_source",source);d.put("camera_width",width);d.put("camera_height",height);d.put("camera_fps",fps);d.put("camera_tally",tally);d.put("camera_receivers",receivers);d.put("camera_audio",mic);d.put("camera_format",format);
        ConnectivityManager cm=(ConnectivityManager)context.getSystemService(Context.CONNECTIVITY_SERVICE);
        NetworkCapabilities nc=cm.getNetworkCapabilities(cm.getActiveNetwork());
        String kind=nc!=null&&nc.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)?"wifi":nc!=null&&nc.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)?"ethernet":"other";
        JSONObject link=new JSONObject().put("name","Trafic de l’application").put("kind",kind).put("connected",nc!=null).put("to_regie",true);
        long now=SystemClock.elapsedRealtime(),tx=TrafficStats.getUidTxBytes(android.os.Process.myUid()),rx=TrafficStats.getUidRxBytes(android.os.Process.myUid());
        if(previousAt>0&&now>previousAt&&tx>=previousTx&&rx>=previousRx&&previousTx>=0&&previousRx>=0){link.put("tx_mbps",(tx-previousTx)*0.008/(now-previousAt));link.put("rx_mbps",(rx-previousRx)*0.008/(now-previousAt));}
        previousAt=now;previousTx=tx;previousRx=rx;d.put("interfaces",new JSONArray().put(link));return d;
    }
    void poll(String server,String token,String ca,String source,int width,int height,double fps,int tally,int receivers,boolean mic,String format){
        if(busy||!validServer(server)||!token.matches("[0-9a-f]{64}"))return;
        int split=source.indexOf(" (");if(split<1){status="Nom NDI non identifié";return;}
        String host=source.substring(0,split);int epoch=generation;busy=true;
        worker.execute(()->{
            HttpsURLConnection connection=null;
            try{
                JSONObject data=new JSONObject().put("host",host).put("version","mobile-0.3").put("timestamp",System.currentTimeMillis()/1000).put("diagnostic",metrics(source,width,height,fps,tally,receivers,mic,format));
                if(latency!=null)data.put("latency_ms",latency);
                byte[] body=data.toString().getBytes(StandardCharsets.UTF_8);
                connection=(HttpsURLConnection)new URL(server.replaceAll("/+$","")+"/api/emetteur/poll").openConnection(java.net.Proxy.NO_PROXY);
                if(!ca.trim().isEmpty()){
                    String pem=ca.trim();
                    byte[] der=android.util.Base64.decode(pem.replace("-----BEGIN CERTIFICATE-----","").replace("-----END CERTIFICATE-----","").replaceAll("\\s",""),android.util.Base64.DEFAULT);
                    java.security.cert.Certificate cert=CertificateFactory.getInstance("X.509").generateCertificate(new ByteArrayInputStream(der));
                    KeyStore store=KeyStore.getInstance(KeyStore.getDefaultType());store.load(null);store.setCertificateEntry("soundlive",cert);
                    TrustManagerFactory tm=TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());tm.init(store);
                    SSLContext ssl=SSLContext.getInstance("TLS");ssl.init(null,tm.getTrustManagers(),null);connection.setSSLSocketFactory(ssl.getSocketFactory());
                }
                connection.setInstanceFollowRedirects(false);connection.setConnectTimeout(3500);connection.setReadTimeout(3500);connection.setRequestMethod("POST");connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type","application/json");connection.setRequestProperty("X-SoundLive-Agent",hmac(token,body));
                if(epoch!=generation)return;
                long started=SystemClock.elapsedRealtime();try(OutputStream out=connection.getOutputStream()){out.write(body);}
                int code=connection.getResponseCode();if(code!=200)throw new IOException("HTTP "+code);
                latency=(double)(SystemClock.elapsedRealtime()-started);if(epoch==generation)status="Agent connecté";
            }catch(Exception e){latency=null;if(epoch==generation)status="Agent hors ligne : "+e.getClass().getSimpleName()+(e instanceof IOException&&e.getMessage()!=null&&e.getMessage().startsWith("HTTP ")? " "+e.getMessage():"");}
            finally{if(connection!=null)connection.disconnect();busy=false;}
        });
    }
}
