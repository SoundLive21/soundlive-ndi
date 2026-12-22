package fr.soundlive.camera;

/** Sensor-clock frame selection, independent of ImageAnalysis callback jitter. */
public final class FrameCadence {
    private long anchor=-1,last=-1,slot=-1;
    private int rate=0;
    public synchronized void reset(){anchor=last=slot=-1;rate=0;}
    public synchronized boolean accept(long timestampNs,int fps){
        if(timestampNs<0||fps<=0)return false;
        if(rate!=fps||anchor<0||timestampNs<last){
            rate=fps;anchor=last=timestampNs;slot=0;return true;
        }
        if(timestampNs==last)return false;
        last=timestampNs;
        long period=1_000_000_000L/fps;
        // A small early window tolerates native cadence jitter (e.g. 39.9 ms
        // at 25 FPS). Slots are anchored to the sensor, not the last callback.
        long early=period/5;
        long next=(timestampNs-anchor+early)/period;
        if(next<=slot)return false;
        slot=next;return true; // never catch up by emitting old frames
    }

    /** Return a supported AE range. Prefer a native fixed rate, then a close
     * fixed faster rate, then the narrowest suitable variable rate. */
    public static int[] selectRange(int[][] allowed,int target,int maxRate){
        if(allowed==null||target<=0)return null;
        int[] best=null;
        long score=Long.MAX_VALUE;
        for(int[] r:allowed){
            if(r==null||r.length!=2||r[0]<=0||r[1]<r[0]||r[0]>maxRate)continue;
            int lo=r[0],hi=r[1],effectiveHi=Math.min(hi,maxRate);
            long rank;
            if(lo==target&&hi==target)rank=0;
            else if(lo==hi&&lo>target&&lo*4<=target*5)rank=100L+lo-target;
            else if(effectiveHi>=target&&lo<=target)rank=1000L+10L*(effectiveHi-target)+(hi-lo);
            else if(effectiveHi>=target)rank=10000L+10L*(effectiveHi-target)+(hi-lo);
            else rank=100000L+10L*(target-effectiveHi)+(hi-lo);
            if(rank<score){score=rank;best=r;}
        }
        return best==null?null:best.clone();
    }
}
