#pragma once
#include <stdint.h>

namespace ServoCalibration {
// Absolute electrical guard for explicit, unloaded bench tests only.
// These are NOT measured endpoints, nor a guarantee of safe mechanical travel.
constexpr unsigned MIN_US=500, MAX_US=2500, MIN_SPAN_US=50;
constexpr uint32_t MAGIC=0x534c4301;
struct Record { uint32_t magic; uint16_t panMin,panMax,tiltMin,tiltMax; };
inline bool pulse(unsigned n){return n>=MIN_US&&n<=MAX_US;}
inline bool pair(unsigned a,unsigned b){return pulse(a)&&pulse(b)&&((a>b?a-b:b-a)>=MIN_SPAN_US);}
inline bool valid(unsigned a,unsigned b,unsigned c,unsigned d){return pair(a,b)&&pair(c,d);}
inline bool valid(const Record& r){return r.magic==MAGIC&&valid(r.panMin,r.panMax,r.tiltMin,r.tiltMax);}
}
