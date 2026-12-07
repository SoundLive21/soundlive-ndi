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
            restart(c,p);return;
        }
        if(!STATUS.equals(action)||!intent.hasExtra(PackageInstaller.EXTRA_STATUS))return;
        int session=intent.getIntExtra("soundlive_session",-1);
        if(session<0||session!=p.getInt("tv_install_session",-2))return;
        int status=intent.getIntExtra(PackageInstaller.EXTRA_STATUS,PackageInstaller.STATUS_FAILURE);
        String detail=intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE);
        @SuppressWarnings("deprecation") Intent confirmation=intent.getParcelableExtra(Intent.EXTRA_INTENT);
        if(status==PackageInstaller.STATUS_SUCCESS){restart(c,p);return;}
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
        return new Intent(c,MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK|Intent.FLAG_ACTIVITY_CLEAR_TOP);
    }
    private static PendingIntent launchIntent(Context c){
        return PendingIntent.getActivity(c,0,launch(c),PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
    }
    private static void restart(Context c,SharedPreferences p){
        int expected=p.getInt("tv_restart_code",-1);
        if(expected<1||BuildConfig.VERSION_CODE<expected)return;
        long until=p.getLong("tv_restart_until",0);
        p.edit().remove("tv_restart_code").remove("tv_restart_until").remove("tv_install_session").commit();
        if(System.currentTimeMillis()>until)return;
        // A managed device may launch directly; other firmware may block background starts.
        if(!TvUpdate.deviceOwner(c)&&!android.provider.Settings.canDrawOverlays(c))notify(c,"SoundLive TV mis à jour","Ouvrir le lecteur si Android ne le relance pas automatiquement.",launchIntent(c));
        try{c.startActivity(launch(c));}catch(RuntimeException ignored){}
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
