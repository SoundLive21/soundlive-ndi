package fr.soundlive.camera;
public final class DockServoCalibrationTest {
 private static void check(boolean b){if(!b)throw new AssertionError();}
 public static void main(String[] args)throws Exception{
  check(!DockServoCalibration.parse("OK CAL_INFO calibrated=0 pan_min_us=0 pan_max_us=0 tilt_min_us=0 tilt_max_us=0 test=0").calibrated);
  DockServoCalibration info=DockServoCalibration.parse("OK CAL_INFO calibrated=1 pan_min_us=700 pan_max_us=2300 tilt_min_us=1600 tilt_max_us=1000 test=0");
  check(info.calibrated&&info.panMin==700&&info.tiltMax==1000&&!info.testing);
  check(DockServoCalibration.valid(700,2300,1600,1000));
  check(!DockServoCalibration.valid(700,730,1600,1000)&&!DockServoCalibration.valid(0,2300,1600,1000));
  try{DockServoCalibration.parse("OK CAL_INFO calibrated=1 pan_min_us=0 pan_max_us=0 tilt_min_us=0 tilt_max_us=0 test=0");throw new AssertionError();}catch(java.io.IOException expected){}
  System.out.println("Servo calibration metadata tests passed");
 }
}
