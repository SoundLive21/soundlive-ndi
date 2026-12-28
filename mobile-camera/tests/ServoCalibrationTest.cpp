#include "ServoCalibration.h"
#include <cassert>
#include <cstdio>
int main(){
 using namespace ServoCalibration;
 assert(pulse(500)&&pulse(2500)&&!pulse(499)&&!pulse(2501));
 assert(valid(700,2300,1600,1000)); // reversed TILT is allowed
 assert(!valid(0,2300,1600,1000)&&!valid(1500,1500,1600,1000));
 assert(!valid(700,730,1600,1000)&&!valid(700,2300,1600,4000));
 Record r{MAGIC,700,2300,1600,1000};
 assert(valid(r));r.magic=0;assert(!valid(r));r.magic=MAGIC;r.panMin=0;assert(!valid(r));
 std::puts("Servo calibration record and bounds tests passed");
}
