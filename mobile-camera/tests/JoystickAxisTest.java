package fr.soundlive.ptz;

public final class JoystickAxisTest {
 private static void close(float actual,float expected){if(Math.abs(actual-expected)>1e-5f)throw new AssertionError(actual+" != "+expected);}
 private static void check(JoystickAxis axis,float x,float y,int pan,int tilt){
  JoystickAxis.Motion m=axis.project(x,y);
  if(m.pan!=pan||m.tilt!=tilt)throw new AssertionError(axis+" -> "+m.pan+","+m.tilt+" expected "+pan+","+tilt);
  if(Math.hypot(m.x,m.y)>1.00001||m.power<.15f||m.power>1f)throw new AssertionError("bounds");
  if(axis!=JoystickAxis.FREE)close(m.x*axis.unitY-m.y*axis.unitX,0);
 }
 public static void main(String[] args){
  check(JoystickAxis.FREE,1,1,1,-1);check(JoystickAxis.FREE,-1,-1,-1,1);
  check(JoystickAxis.HORIZONTAL,.8f,-.5f,1,0);check(JoystickAxis.HORIZONTAL,-.8f,.5f,-1,0);
  check(JoystickAxis.HORIZONTAL,0,1,0,0);check(JoystickAxis.HORIZONTAL,.1f,1,0,0);
  check(JoystickAxis.VERTICAL,.8f,-.5f,0,1);check(JoystickAxis.VERTICAL,-.8f,.5f,0,-1);
  check(JoystickAxis.VERTICAL,1,0,0,0);
  check(JoystickAxis.RISING,1,-1,1,1);check(JoystickAxis.RISING,-1,1,-1,-1);
  check(JoystickAxis.RISING,1,1,0,0);check(JoystickAxis.RISING,.2f,-.2f,1,1);
  check(JoystickAxis.FALLING,1,1,1,-1);check(JoystickAxis.FALLING,-1,-1,-1,1);
  check(JoystickAxis.FALLING,1,-1,0,0);
  for(JoystickAxis axis:JoystickAxis.values())check(axis,0,0,0,0);
  close(JoystickAxis.HORIZONTAL.project(.4f,.9f).power,.4f);
  close(JoystickAxis.VERTICAL.project(.9f,.4f).power,.4f);
  close(JoystickAxis.RISING.project(0.5f,-0.5f).power,(float)Math.sqrt(.5));
  for(float angle:new float[]{0,15,30,45,75,90,120,150,180}){
   JoystickAxis axis=JoystickAxis.CUSTOM;
   float x=axis.axisX(angle),y=axis.axisY(angle);
   JoystickAxis.Motion m=axis.project(x,y,angle);
   close(m.x,x);close(m.y,y);close(m.power,1f);
   close(axis.project(-y,x,angle).power,.15f);
   if(m.pan!=(x==0?0:x>0?1:-1)||m.tilt!=(y==0?0:y>0?-1:1))throw new AssertionError("angle "+angle);
   int p=axis.panRate(24,20,1,angle),t=axis.tiltRate(24,20,1,angle);
   if(p<1||p>24||t<1||t>20)throw new AssertionError("rate limits");
  }
  if(!JoystickAxis.validAngle(0)||!JoystickAxis.validAngle(180)||JoystickAxis.validAngle(-1)||JoystickAxis.validAngle(181)||JoystickAxis.validAngle(Float.NaN))throw new AssertionError("angle bounds");
  if(JoystickAxis.speedLevel(30,24)!=7||JoystickAxis.speedLevel(30,20)!=6||JoystickAxis.speedLevel(50,24)!=12||JoystickAxis.speedLevel(50,20)!=10||JoystickAxis.speedLevel(100,24)!=24||JoystickAxis.speedLevel(100,20)!=20)throw new AssertionError("speed presets");
  int pan=JoystickAxis.CUSTOM.panRate(24,20,1,30),tilt=JoystickAxis.CUSTOM.tiltRate(24,20,1,30);
  double actual=Math.toDegrees(Math.atan2(tilt*2.25,pan*2.5));if(Math.abs(actual-30)>2)throw new AssertionError("30 degree ratio "+actual);
  System.out.println("Joystick fixed / custom angles, proportional rates and speed presets OK");
 }
}
