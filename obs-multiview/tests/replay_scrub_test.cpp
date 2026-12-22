#include "replay_scrub.hpp"
#include <iostream>
int main() {
    sl::ReplayScrub scrub;
    if(scrub.active() || scrub.end())return 1;
    if(!scrub.begin(true,true,true)||!scrub.remote())return 2;
    if(scrub.begin(true,false,true))return 3;
    if(!scrub.end()||scrub.active()||scrub.remote())return 4;
    if(!scrub.begin(true,false,false)||scrub.remote()||scrub.end())return 5;
    if(!scrub.begin(false,true,true)||scrub.end())return 6;
    scrub.begin(true,true,true);scrub.cancel();
    if(scrub.active()||scrub.end())return 7;
    std::cout<<"Replay scrub: air resume, pause, direct and cancellation OK\n";
}
