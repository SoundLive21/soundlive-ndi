#include "replay_capture_policy.hpp"
#include <cstdlib>
#include <chrono>
#include <iostream>

void require(bool ok){if(!ok)std::abort();}
int main(){
    using namespace std::chrono;
    using namespace sl;
    const auto now=Clock::time_point{}+seconds(100);
    auto c=[&](int first,int last){return ReplayCoverage{now-milliseconds(first),now-milliseconds(last)};};
    auto full=selectReplayWindow({c(10000,40),c(9960,80),c(9920,40),c(9880,120)},now,seconds(10));
    require(full.indices.size()==4);
    require(full.begin==now-milliseconds(9880));
    require(full.end==now-milliseconds(120));
    // Keep a partial angle without reducing the other three.
    auto warming=selectReplayWindow({c(10000,40),c(9960,80),c(9920,40),c(1050,40)},now,seconds(10));
    require(warming.indices.size()==4);
    require(warming.end-warming.begin>seconds(9));
    // A disconnected camera still has useful recorded images.
    auto lost=selectReplayWindow({c(10000,40),c(10000,3500),c(9950,100),c(9980,75)},now,seconds(10));
    require(lost.indices.size()==4);
    require(lost.end==now-milliseconds(100));
    auto startup=selectReplayWindow({c(2000,40),c(1950,80),c(1900,100),c(1800,40)},now,seconds(10));
    require(startup.indices.size()==4);
    require(startup.end-startup.begin==milliseconds(1700));
    require(selectReplayWindow({c(300,0),c(5000,2000)},now,seconds(10)).indices.empty());
    require(selectReplayWindow({c(5000,100)},now,seconds(10)).indices.size()==1);
    require(selectReplayWindow({c(10000,40),c(400,0)},now,seconds(10)).indices.size()==1);
    auto clipped=selectReplayWindow({c(20000,100),c(5000,80)},now,seconds(5));
    require(clipped.begin==now-seconds(5));
    require(clipped.indices.size()==2);
    struct Entry{Clock::time_point time;};
    const auto t=now-seconds(5);
    std::vector<Entry> gap={{t},{t+milliseconds(400)},{t+milliseconds(1400)},{t+milliseconds(1600)}};
    require(replayFrameAt(gap,t-milliseconds(1))==nullptr);
    require(replayFrameAt(gap,t+milliseconds(350))==&gap[0]);
    require(replayFrameAt(gap,t+milliseconds(1000))==&gap[1]);
    require(replayFrameAt(gap,t+milliseconds(1001))==nullptr);
    require(replayFrameAt(gap,t+milliseconds(1400))==&gap[2]);
    require(replayClipPartial(gap,t,t+milliseconds(1600)));
    require(!replayClipPartial(gap,t,t+milliseconds(900)));
    require(!replayClipPartial(gap,t+milliseconds(1400),t+milliseconds(1600)));
    require(replayClipPartial(gap,t-milliseconds(1),t));
    require(replayClipPartial(gap,t+milliseconds(1400),t+milliseconds(2300)));
    std::cout<<"Four-angle capture selection and gap handling OK\n";
}
