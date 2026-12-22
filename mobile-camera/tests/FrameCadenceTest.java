package fr.soundlive.camera;

import java.util.Arrays;

public final class FrameCadenceTest {
    static void check(boolean ok,String message){if(!ok)throw new AssertionError(message);}
    static void range(int[][] ranges,int target,int max,int... expected){
        check(Arrays.equals(FrameCadence.selectRange(ranges,target,max),expected),
            "Wrong supported range for "+target);
    }
    public static void main(String[] args){
        range(new int[][]{{15,30},{30,30},{25,25}},25,30,25,25);
        range(new int[][]{{15,30},{30,30}},25,30,30,30);
        range(new int[][]{{15,30},{30,30}},25,25,15,30);
        range(new int[][]{{15,20},{10,15}},25,30,15,20);
        range(new int[][]{{30,30},{60,60}},30,60,30,30);
        check(FrameCadence.selectRange(null,25,30)==null,"Unknown capabilities");
        FrameCadence p=new FrameCadence();
        long t=5_000_000_000L;
        int n=0;
        for(int i=0;i<250;i++){
            // Native 25 FPS, including an alternate +/-1 ms timestamp jitter.
            if(p.accept(t+i*40_000_000L+(i%2==1?-1_000_000L:0),25))n++;
        }
        check(n==250,"All native frames should pass: "+n);
        p.reset();n=0;
        for(int i=0;i<300;i++)if(p.accept(t+(i*1_000_000_000L)/30,25))n++;
        check(n>=249&&n<=250,"30->25 cadence: "+n);
        check(!p.accept(t+299*1_000_000_000L/30,25),"Duplicate timestamp");
        check(p.accept(t+20_000_000_000L,25),"Resume after capture stall");
        check(!p.accept(t+20_000_000_000L+1_000_000L,25),"No catch-up burst");
        check(p.accept(t,25),"Sensor clock restart");
        p.reset();check(p.accept(t,30),"Rate change");
        check(!p.accept(t+10_000_000L,30),"Reject extra frames");
        check(p.accept(t+33_000_000L,30),"Maintain 30 FPS");
        System.out.println("FrameCadence: native/fallback ranges, 25 FPS, 30->25, jitter and restart OK");
    }
}
