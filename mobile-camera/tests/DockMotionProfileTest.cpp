#include "MotionProfile.h"
#include <algorithm>
#include <cassert>
#include <cmath>
#include <iostream>

using DockMotion::AxisProfile;

static void normal(double origin, double goal, double speed, double accel, double jerk) {
  AxisProfile a;
  a.reset(origin);
  assert(a.start(goal,speed,accel,jerk));
  constexpr double step=0.001;
  double prev=origin, prevA=0;
  unsigned i=0;
  while(a.moving()) {
    a.tick(step);
    assert(++i<1000000);
    const double pos=a.position(),v=a.velocity(),ac=a.acceleration();
    assert(pos>=std::min(origin,goal)-1e-8 && pos<=std::max(origin,goal)+1e-8);
    assert((goal>=origin?pos-prev:prev-pos)>=-1e-8);
    assert(std::abs(v)<=speed+1e-8 && std::abs(ac)<=accel+1e-8);
    assert(std::abs(ac-prevA)/step<=jerk+1e-5);
    prev=pos;prevA=ac;
  }
  assert(std::abs(a.position()-goal)<1e-8 && a.velocity()==0 && a.acceleration()==0);
}

static void brake(double wait, double target) {
  AxisProfile a;
  a.reset(0);
  assert(a.start(target,30,90,360));
  for(double t=0;t<wait;t+=0.01)a.tick(0.01);
  const double start=a.position();
  a.stop(0.6);
  unsigned i=0;
  double previous=start;
  while(a.moving()) {
    a.tick(0.01);assert(++i<=61);
    assert(a.position()>=std::min(0.0,target)-1e-8 && a.position()<=std::max(0.0,target)+1e-8);
    assert((target>0?a.position()-previous:previous-a.position())>=-1e-8);
    previous=a.position();
  }
  assert(a.velocity()==0 && a.acceleration()==0);
  assert(a.start(-target,30,90,360));
}

int main() {
  for(double speed: {2.5, 12.5, 30.0, 60.0}) {
    normal(-90,90,speed,90,360);
    normal(90,-90,speed,90,360);
    normal(0,0.01,speed,90,360);
  }
  normal(0,60,45,60,240);
  normal(60,0,45,60,240);
  normal(30,30,15,60,240);
  for(double time:{0.0,0.1,0.6,1.3,2.9}) {brake(time,90);brake(time,-90);}
  AxisProfile a;
  a.reset(0);assert(a.start(90,30,90,360));
  for(int i=0;i<20;i++)a.tick(0.01);
  const double first=a.position();
  assert(first>0.3);
  assert(!a.start(50,30,90,360));
  a.reset(0);assert(!a.start(90,0,90,360));assert(!a.start(90,30,-1,360));
  std::cout<<"Dock motion OK: speed/acceleration/jerk limits, direction, short moves, braking; at 200 ms: "<<first<<" degrees\n";
}
