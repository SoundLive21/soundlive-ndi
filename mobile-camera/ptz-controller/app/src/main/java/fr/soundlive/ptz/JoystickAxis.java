package fr.soundlive.ptz;

/** Screen-space projection, shared by joystick drawing and VISCA direction. */
enum JoystickAxis {
 FREE("Libre","Joystick libre",0,0),
 HORIZONTAL("↔","Horizontal : panoramique uniquement",1,0),
 VERTICAL("↕","Vertical : inclinaison uniquement",0,1),
 RISING("↗↙","Diagonale montante",0.70710678f,-0.70710678f),
 FALLING("↖↘","Diagonale descendante",0.70710678f,0.70710678f),
 CUSTOM("∠","Axe personnalisé",0.8660254f,-0.5f);

 static final float DEFAULT_ANGLE=30f;
 final String label,description;
 final float unitX,unitY;
 JoystickAxis(String label,String description,float unitX,float unitY){this.label=label;this.description=description;this.unitX=unitX;this.unitY=unitY;}

 static boolean validAngle(float angle){return Float.isFinite(angle)&&angle>=0f&&angle<=180f;}
 private static float exactZero(double v){return Math.abs(v)<1e-6?0f:(float)v;}
 float axisX(float angle){return this==CUSTOM?exactZero(Math.cos(Math.toRadians(validAngle(angle)?angle:DEFAULT_ANGLE))):unitX;}
 float axisY(float angle){return this==CUSTOM?exactZero(-Math.sin(Math.toRadians(validAngle(angle)?angle:DEFAULT_ANGLE))):unitY;}

 Motion project(float x,float y){return project(x,y,DEFAULT_ANGLE);}
 Motion project(float x,float y,float customAngle){
  float ux=axisX(customAngle),uy=axisY(customAngle);
  if(this!=FREE){float along=x*ux+y*uy;x=along*ux;y=along*uy;}
  float len=(float)Math.hypot(x,y);
  if(len>1){x/=len;y/=len;}
  int pan,tilt;
  if(this==FREE){pan=direction(x);tilt=-direction(y);}
  else if(len<=.22f){pan=tilt=0;}
  else{pan=x<0?-1:x>0?1:0;tilt=y<0?1:y>0?-1:0;}
  return new Motion(x,y,Math.max(.15f,Math.min(1,len)),pan,tilt);
 }
 static int speedLevel(int percent,int max){return Math.max(1,Math.min(max,Math.round(Math.max(1,Math.min(100,percent))*max/100f)));}
 // Locked lines use proportional angular rates, rather than equal VISCA
 // levels, within both selected limits. VISCA quantizes each nonzero axis.
 int panRate(int panMax,int tiltMax,float power,float angle){
  return rate(panMax,tiltMax,power,angle,true);
 }
 int tiltRate(int panMax,int tiltMax,float power,float angle){
  return rate(panMax,tiltMax,power,angle,false);
 }
 private int rate(int panMax,int tiltMax,float power,float angle,boolean pan){
  int limit=pan?panMax:tiltMax;
  if(this==FREE)return Math.max(1,Math.min(limit,Math.round(limit*power)));
  double x=Math.abs(axisX(angle)),y=Math.abs(axisY(angle));
  double component=pan?x:y;
  if(component==0.0)return 1; // Drive direction is zero on this axis.
  double total=Math.min(x>0?panMax*2.5/x:Double.POSITIVE_INFINITY,y>0?tiltMax*2.25/y:Double.POSITIVE_INFINITY);
  double degPerSecond=total*component*Math.max(0,Math.min(1,power));
  return Math.max(1,Math.min(limit,(int)Math.round(degPerSecond/(pan?2.5:2.25))));
 }
 private static int direction(float value){return value<-.22f?-1:value>.22f?1:0;}
 static final class Motion {
  final float x,y,power;final int pan,tilt;
  Motion(float x,float y,float power,int pan,int tilt){this.x=x;this.y=y;this.power=power;this.pan=pan;this.tilt=tilt;}
 }
}
