#include "replay_capture_policy.hpp"
#include <cassert>
#include <chrono>
#include <iostream>

int main(){
    using namespace std::chrono;
    using namespace sl;
    const auto now=Clock::time_point{}+seconds(100);
    auto c=[&](int first,int last){return ReplayCoverage{now-milliseconds(first),now-milliseconds(last)};};
    auto full=selectReplayWindow({c(10000,40),c(9960,80),c(9920,40),c(9880,120)},now,seconds(10));
    assert(full.indices.size()==4);
    assert(full.begin==now-milliseconds(9880));
    assert(full.end==now-milliseconds(120));
    // The fourth camera is new; preserve the full action from the other three.
    auto warming=selectReplayWindow({c(10000,40),c(9960,80),c(9920,40),c(1050,40)},now,seconds(10));
    assert(warming.indices.size()==3);
    assert(warming.end-warming.begin>seconds(9));
    // A disconnected camera must not cut or blank the healthy angles.
    auto lost=selectReplayWindow({c(10000,40),c(10000,950),c(9950,100),c(9980,75)},now,seconds(10));
    assert(lost.indices.size()==3);
    // Initial buffer fill: a shorter replay is fine if all four angles align.
    auto startup=selectReplayWindow({c(2000,40),c(1950,80),c(1900,100),c(1800,40)},now,seconds(10));
    assert(startup.indices.size()==4);
    assert(startup.end-startup.begin==milliseconds(1700));
    assert(selectReplayWindow({c(300,0),c(5000,1000)},now,seconds(10)).indices.empty());
    // Clip timestamps must not extend outside the requested duration.
    auto clipped=selectReplayWindow({c(20000,100),c(5000,80)},now,seconds(5));
    assert(clipped.begin==now-seconds(5));
    assert(clipped.indices.size()==2);
    struct Entry{Clock::time_point time;};
    std::vector<Entry> gap={{now-seconds(5)},{now-seconds(4)},{now-milliseconds(120)},{now-milliseconds(80)},{now-milliseconds(40)}};
    assert(contiguousReplayTail(gap)==2);
    assert(contiguousReplayTail(std::vector<Entry>{})==0);
    std::cout<<"Four-angle capture selection OK\n";
}
