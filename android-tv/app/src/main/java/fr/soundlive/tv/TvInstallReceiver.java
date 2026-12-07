package fr.soundlive.tv;

import android.app.*;
import android.content.*;
import android.content.pm.PackageInstaller;
import android.os.Build;

public final class TvInstallReceiver extends BroadcastReceiver {
    static final String STATUS="fr.soundlive.tv.INSTALL_STATUS";
    private static final String CHANNEL="soundlive_update";
    @Override public void onReceive(Context c,Intent intent){
        SharedPreferences p=c.getSharedPreferences("soundlive_tv",Context.MODE_PRIVATE);
        String action=intent.getAction();
        if(Intent.ACTION_MY_PACKAGE_REPLACED.equals(action)){
            scheduleRestart(c,p);return;
        }
        if(!STATUS.equals(action)||!intent.hasExtra(PackageInstaller.EXTRA_STATUS))return;
        int session=intent.getIntExtra("soundlive_session",-1);
        if(session<0||session!=p.getInt("tv_install_session",-2))return;
        int status=intent.getIntExtra(PackageInstaller.EXTRA_STATUS,PackageInstaller.STATUS_FAILURE);
        String detail=intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE);
        @SuppressWarnings("deprecation") Intent confirmation=intent.getParcelableExtra(Intent.EXTRA_INTENT);
        if(status==PackageInstaller.STATUS_SUCCESS){scheduleRestart(c,p);return;}
        boolean delivered=TvUpdate.deliverInstallStatus(status,detail,confirmation);
        if(status==PackageInstaller.STATUS_PENDING_USER_ACTION){
            if(!delivered&&confirmation!=null){
                PendingIntent pi=PendingIntent.getActivity(c,session,confirmation,PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
                notify(c,"Confirmation de mise à jour requise","Android demande de confirmer l’installation de SoundLive TV.",pi);
            }
            return;
        }
        p.edit().remove("tv_restart_code").remove("tv_restart_until").remove("tv_install_session").apply();
        if(!delivered)notify(c,"Échec de la mise à jour",detail==null?"Ouvrir SoundLive TV pour réessayer.":detail,launchIntent(c));
    }
    private static Intent launch(Context c){
        return new Intent(c,MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK|Intent.FLAG_ACTIVITY_CLEAR_TOP|Intent.FLAG_ACTIVITY_SINGLE_TOP)
            .putExtra("soundlive_after_update",true);
    }
    private static PendingIntent launchIntent(Context c){
        return PendingIntent.getActivity(c,0,launch(c),PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
    }
    static boolean restartAllowed(Context c){
        return TvUpdate.deviceOwner(c)||android.provider.Settings.canDrawOverlays(c);
    }
    static void confirmResumed(Context c){
        SharedPreferences p=c.getSharedPreferences("soundlive_tv",Context.MODE_PRIVATE);
        int expected=p.getInt("tv_restart_code",-1);
        if(expected<1||BuildConfig.VERSION_CODE<expected)return;
        p.edit().remove("tv_restart_code").remove("tv_restart_until").remove("tv_install_session")
            .putString("tv_restart_status","Lecteur relancé · "+BuildConfig.VERSION_NAME).commit();
        android.util.Log.i("SoundLiveTV","Lecteur ouvert après mise à jour");
    }
    private static boolean pending(SharedPreferences p){
        int expected=p.getInt("tv_restart_code",-1);
        return expected>0&&BuildConfig.VERSION_CODE>=expected&&System.currentTimeMillis()<=p.getLong("tv_restart_until",0);
    }
    private void scheduleRestart(Context context,SharedPreferences p){
        if(!pending(p))return;
        Context c=context.getApplicationContext();
        // Keep the marker until the new activity actually resumes. The installer
        // can still be visible when Android delivers MY_PACKAGE_REPLACED.
        if(!restartAllowed(c)){
            p.edit().putString("tv_restart_status","Autorisation de relance absente").commit();
            notify(c,"SoundLive TV mis à jour","Ouvrir le lecteur après mise à jour.",launchIntent(c));
            return;
        }
        final PendingResult result=goAsync();
        android.os.Handler handler=new android.os.Handler(android.os.Looper.getMainLooper());
        Runnable attempt=()->{
            if(!pending(p))return;
            p.edit().putString("tv_restart_status","Relance demandée · "+BuildConfig.VERSION_NAME).commit();
            try{c.startActivity(launch(c));}
            catch(RuntimeException e){
                p.edit().putString("tv_restart_status","Relance refusée par Android").commit();
                android.util.Log.w("SoundLiveTV","Relance après mise à jour refusée",e);
            }
        };
        handler.postDelayed(attempt,1500);
        handler.postDelayed(attempt,4500);
        handler.postDelayed(()->{
            try{
                if(pending(p)){
                    p.edit().putString("tv_restart_status","Relance non confirmée par Android").commit();
                    notify(c,"SoundLive TV mis à jour","Ouvrir le lecteur si la relance automatique est bloquée.",launchIntent(c));
                }
            }finally{result.finish();}
        },6500);
    }
    private static void notify(Context c,String title,String message,PendingIntent pi){
        try{
            NotificationManager n=(NotificationManager)c.getSystemService(Context.NOTIFICATION_SERVICE);
            if(n==null||!n.areNotificationsEnabled())return;
            n.createNotificationChannel(new NotificationChannel(CHANNEL,"Mises à jour SoundLive TV",NotificationManager.IMPORTANCE_DEFAULT));
            n.notify(414,new Notification.Builder(c,CHANNEL).setSmallIcon(android.R.drawable.stat_sys_download_done)
                .setContentTitle(title).setContentText(message).setContentIntent(pi).setAutoCancel(true).build());
        }catch(RuntimeException ignored){}
    }
}
