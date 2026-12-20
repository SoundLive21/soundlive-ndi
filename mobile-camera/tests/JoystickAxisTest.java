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
  System.out.println("Joystick free / horizontal / vertical / both diagonal projections OK");
 }
}
