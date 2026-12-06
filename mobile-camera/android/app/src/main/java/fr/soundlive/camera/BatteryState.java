package fr.soundlive.camera;

import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.BatteryManager;

/** The sticky battery broadcast distinguishes external power from active charging. */
final class BatteryState {
    final int percent;
    final boolean plugged;
    final boolean charging;
    final boolean known;
    final Integer temperatureTenths;
    private BatteryState(int percent, boolean plugged, boolean charging, boolean known, Integer temperatureTenths) {
        this.percent=percent; this.plugged=plugged; this.charging=charging;
        this.known=known; this.temperatureTenths=temperatureTenths;
    }
    static BatteryState read(Context context) {
        BatteryManager bm=(BatteryManager)context.getSystemService(Context.BATTERY_SERVICE);
        int percent=bm==null?-1:bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY);
        boolean charging=bm!=null&&bm.isCharging();
        boolean plugged=charging;
        boolean known=charging;
        Integer temperature=null;
        Intent state=context.registerReceiver(null,new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
        if(state!=null){
            int status=state.getIntExtra(BatteryManager.EXTRA_STATUS,BatteryManager.BATTERY_STATUS_UNKNOWN);
            if(state.hasExtra(BatteryManager.EXTRA_PLUGGED)){
                plugged=state.getIntExtra(BatteryManager.EXTRA_PLUGGED,0)!=0;
                known=true;
            }
            if(status!=BatteryManager.BATTERY_STATUS_UNKNOWN){
                charging=status==BatteryManager.BATTERY_STATUS_CHARGING;
                if(status==BatteryManager.BATTERY_STATUS_FULL||charging){plugged=true;known=true;}
            }
            if(percent<0||percent>100){
                int level=state.getIntExtra(BatteryManager.EXTRA_LEVEL,-1);
                int scale=state.getIntExtra(BatteryManager.EXTRA_SCALE,-1);
                if(level>=0&&scale>0&&level<=scale)percent=Math.round(100f*level/scale);
            }
            int raw=state.getIntExtra(BatteryManager.EXTRA_TEMPERATURE,Integer.MIN_VALUE);
            if(raw>=-400&&raw<=1000&&raw!=0)temperature=raw;
        }
        if(percent<0||percent>100)percent=-1;
        return new BatteryState(percent,plugged,charging,known,temperature);
    }
}
