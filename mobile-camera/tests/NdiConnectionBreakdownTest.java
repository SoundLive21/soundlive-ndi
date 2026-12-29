package fr.soundlive.ptz;

public final class NdiConnectionBreakdownTest {
 private static void expect(NdiConnectionBreakdown b,int hd,int low,int unknown,int obs){
  if(b.hd!=hd||b.low!=low||b.unclassified!=unknown||b.assumedObsHd!=obs)throw new AssertionError("Unexpected NDI client breakdown");
 }
 private static void expectRate(long expected,NdiConnectionBreakdown b){
  if(b.estimatedCameraMbps()!=expected)throw new AssertionError("Unexpected NDI camera TX estimate: "+b.estimatedCameraMbps());
 }
 public static void main(String[] args){
  expect(NdiConnectionBreakdown.of(3,1,1,true,true),2,1,0,1);
  expect(NdiConnectionBreakdown.of(4,1,1,true,true),2,1,1,1);
  expect(NdiConnectionBreakdown.of(2,1,1,true,true),1,1,0,0);
  expect(NdiConnectionBreakdown.of(3,1,1,true,false),1,1,1,0);
  expect(NdiConnectionBreakdown.of(3,1,1,false,true),1,0,2,1);
  expect(NdiConnectionBreakdown.of(1,1,1,true,true),1,1,-1,-1);
  expect(NdiConnectionBreakdown.of(-1,1,1,true,true),1,1,-1,-1);
  expectRate(105,NdiConnectionBreakdown.of(3,1,1,true,true));
  expectRate(105,NdiConnectionBreakdown.of(4,1,1,true,true));
  expectRate(55,NdiConnectionBreakdown.of(2,1,1,true,true));
  expectRate(50,NdiConnectionBreakdown.of(3,1,1,false,true));
  expectRate(0,NdiConnectionBreakdown.of(0,0,0,true,true));
  expectRate(-1,NdiConnectionBreakdown.of(-1,1,1,true,true));
  expectRate(-1,NdiConnectionBreakdown.of(1,1,1,true,true));
  System.out.println("NDI camera breakdown and TX estimation: OK");
 }
}
