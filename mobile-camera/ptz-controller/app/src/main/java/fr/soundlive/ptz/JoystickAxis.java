package fr.soundlive.ptz;

/** Screen-space projection, shared by the joystick drawing and VISCA direction. */
enum JoystickAxis {
 FREE("Libre","Joystick libre",0,0),
 HORIZONTAL("↔","Horizontal : panoramique uniquement",1,0),
 VERTICAL("↕","Vertical : inclinaison uniquement",0,1),
 RISING("↗↙","Diagonale montante",0.70710678f,-0.70710678f),
 FALLING("↖↘","Diagonale descendante",0.70710678f,0.70710678f);

 final String label,description;
 final float unitX,unitY;
 JoystickAxis(String label,String description,float unitX,float unitY){this.label=label;this.description=description;this.unitX=unitX;this.unitY=unitY;}

 Motion project(float x,float y){
  if(this!=FREE){float along=x*unitX+y*unitY;x=along*unitX;y=along*unitY;}
  float len=(float)Math.hypot(x,y);
  if(len>1){x/=len;y/=len;}
  // Apply the original component dead zone in free mode. On a constrained
  // line the projected distance determines the speed and the dead zone.
  int pan,tilt;
  if(this==FREE){pan=direction(x);tilt=-direction(y);}
  else if(len<=.22f){pan=tilt=0;}
  else{pan=x<0?-1:x>0?1:0;tilt=y<0?1:y>0?-1:0;}
  return new Motion(x,y,Math.max(.15f,Math.min(1,len)),pan,tilt);
 }
 private static int direction(float value){return value<-.22f?-1:value>.22f?1:0;}
 static final class Motion {
  final float x,y,power;final int pan,tilt;
  Motion(float x,float y,float power,int pan,int tilt){this.x=x;this.y=y;this.power=power;this.pan=pan;this.tilt=tilt;}
 }
}
