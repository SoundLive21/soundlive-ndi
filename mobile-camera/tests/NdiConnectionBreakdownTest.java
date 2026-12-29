package fr.soundlive.ptz;

public final class NdiConnectionBreakdownTest {
 private static void expect(NdiConnectionBreakdown b,int hd,int low,int unknown,int obs){
  if(b.hd!=hd||b.low!=low||b.unclassified!=unknown||b.assumedObsHd!=obs)throw new AssertionError("Unexpected NDI client breakdown");
 }
 public static void main(String[] args){
  expect(NdiConnectionBreakdown.of(3,1,1,true,true),2,1,0,1);
  expect(NdiConnectionBreakdown.of(4,1,1,true,true),2,1,1,1);
  expect(NdiConnectionBreakdown.of(2,1,1,true,true),1,1,0,0);
  expect(NdiConnectionBreakdown.of(3,1,1,true,false),1,1,1,0);
  expect(NdiConnectionBreakdown.of(3,1,1,false,true),1,0,2,1);
  expect(NdiConnectionBreakdown.of(1,1,1,true,true),1,1,-1,-1);
  expect(NdiConnectionBreakdown.of(-1,1,1,true,true),1,1,-1,-1);
  System.out.println("NDI camera breakdown: OBS estimate, unknown clients, relay and stale totals OK");
 }
}
