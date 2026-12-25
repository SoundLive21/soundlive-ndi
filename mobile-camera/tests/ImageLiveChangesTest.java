package fr.soundlive.ptz;

import java.util.Arrays;

public final class ImageLiveChangesTest {
 private static void expect(ImageLiveChanges c,int[]... expected){
  if(!Arrays.deepEquals(c.pending(),expected))throw new AssertionError("Expected "+Arrays.deepToString(expected)+" but got "+Arrays.deepToString(c.pending()));
 }
 public static void main(String[] args){
  ImageLiveChanges exposure=new ImageLiveChanges();
  exposure.add(1,0);exposure.add(2,100);exposure.add(3,10000000);exposure.add(4,1);exposure.add(5,0);
  expect(exposure);
  if(exposure.change(2,200))throw new AssertionError("ISO must be disabled in auto");
  exposure.change(5,1);expect(exposure,new int[]{5,1});
  exposure.confirm(exposure.pending());expect(exposure);
  exposure.change(1,1);
  expect(exposure,new int[]{1,1},new int[]{2,100},new int[]{3,10000000});
  int[][] sent=exposure.pending();
  exposure.change(2,200);exposure.change(2,300);
  exposure.confirm(sent);expect(exposure,new int[]{2,300});
  exposure.confirm(exposure.pending());expect(exposure);
  exposure.change(1,0);expect(exposure,new int[]{1,0},new int[]{4,1});
  exposure.confirm(exposure.pending());expect(exposure);
  ImageLiveChanges wb=new ImageLiveChanges();wb.add(6,1);wb.add(7,1);
  wb.change(6,5);if(wb.change(7,0))throw new AssertionError("AWB lock disabled in preset");
  expect(wb,new int[]{6,5});wb.confirm(wb.pending());expect(wb);
  wb.change(6,1);expect(wb,new int[]{6,1},new int[]{7,1});
  wb.confirm(wb.pending());expect(wb);
  ImageLiveChanges image=new ImageLiveChanges();image.add(8,3);image.add(9,0);image.add(10,0);image.add(11,1);
  image.change(9,1);image.change(10,3);image.change(9,0);expect(image,new int[]{10,3});
  image.confirm(image.pending());expect(image);
  image.change(11,0);int[][] first=image.pending();image.change(11,1);image.confirm(first);expect(image,new int[]{11,1});
  image.confirm(image.pending());expect(image);
  System.out.println("ImageLiveChanges OK");
 }
}
