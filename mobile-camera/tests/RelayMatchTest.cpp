#include "relay_match.hpp"
#include <cassert>
int main(){
 assert(sl::relayMatch("PC (SL RELAY - S21 (CAM1))","@sl-relay:S21 (CAM1)")==2);
 assert(sl::relayMatch("PC (SL RELAY - S21 (CAM1))","@sl-relay:CAM1")==1);
 assert(sl::relayMatch("PC (SL RELAY - S21 (CAM1))","@sl-relay:OTHER (CAM1)")==0);
 assert(sl::relayMatch("S21 (CAM1)","@sl-relay:CAM1")==0);
 assert(sl::relayMatch("PC (SL RELAY - S21 (CAM1))","@sl-relay:")==0);
 assert(sl::relayMatch("SL RELAY - S21 (CAM1)","@sl-relay:S21 (CAM1)")==2);
 assert(sl::relayMatch("S21 (CAM1)","S21 (CAM1)")==2);
 assert(sl::relayMatch("S21 (CAM1)","CAM1")==0);
}
