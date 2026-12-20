package fr.soundlive.ptz;

/** Pure Java checks for normalized calibration geometry, without Android. */
public final class OcrGeometryTest {
 private static void near(float actual,float expected){if(Math.abs(actual-expected)>.001f)throw new AssertionError(actual+" != "+expected);}
 public static void main(String[] args){
  float[] quad={100,200,850,100,900,800,150,900};
  if(!OcrGeometry.valid(quad)||OcrGeometry.valid(new float[]{100,100,900,900,900,100,100,900}))throw new AssertionError("quad");
  byte[] legacy=new byte[71];legacy[0]=1;
  byte[] cfg=OcrGeometry.write(legacy,OcrGeometry.BOARD,quad);
  if(!OcrGeometry.validConfig(cfg)||cfg.length!=196)throw new AssertionError("config");
  for(int i=0;i<8;i++)near(OcrGeometry.corners(cfg,OcrGeometry.BOARD)[i],quad[i]);
  if(!java.util.Arrays.equals(legacy,OcrGeometry.clear(cfg,OcrGeometry.BOARD)))throw new AssertionError("legacy");
  for(float zoom:new float[]{1,1.25f,2,5})for(float point:new float[]{0,138,500,852,1000}){
   float display=OcrGeometry.display(point,530,1024,zoom,600);
   near(OcrGeometry.normalized(display,530,1024,zoom,600),point);
  }
  float anchor=OcrGeometry.normalized(450,500,1000,1,500);
  float newCenter=OcrGeometry.zoomCenter(anchor,550,1000,2,500);
  near(OcrGeometry.display(anchor,newCenter,1000,2,500),550);
  near(OcrGeometry.zoomCenter(0,500,1000,5,500),100);
  near(OcrGeometry.zoomCenter(1000,500,1000,5,500),900);
  near(OcrGeometry.zoomCenter(0,100,1000,1,500),500);
  System.out.println("OCR geometry and calibration zoom tests passed");
 }
}
