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
    // A late S21 receives the very same physical event 440 ms after the
    // other three. A positive correction advances only its replay timestamps.
    struct Marked {Clock::time_point time;int marker;};
    std::vector<Marked> normal,late;
    for(int i=0;i<250;++i){
        auto physical=now-seconds(10)+milliseconds(40*i);
        normal.push_back({physical,i});
        late.push_back({physical+milliseconds(440),i});
    }
    const auto fixedPlayhead=now-seconds(5);
    require(replayFrameAt(normal,fixedPlayhead)->marker!=replayFrameAt(late,fixedPlayhead)->marker);
    const auto rawLate=late;
    shiftReplayTimes(late,440);
    require(replayFrameAt(normal,fixedPlayhead)->marker==replayFrameAt(late,fixedPlayhead)->marker);
    require(normal[125].time==fixedPlayhead);
    // Fine tune a paused action, then undo. No changes to the raw ring or
    // other angles; no need to wait for the buffer to refill.
    shiftReplayTimes(late,-440);
    require(late[125].time==rawLate[125].time);
    shiftReplayTimes(late,-80);
    require(late[125].time==rawLate[125].time+milliseconds(80));
    require(replaySyncMs(3000)==2000&&replaySyncMs(-3000)==-2000);
    require(replaySyncEnd(now,440)==now-milliseconds(440));
    require(replaySyncEnd(now,-100)==now);
    // Do not let future shifted/padded frames extend the usable timeline.
    ReplayCoverage window;
    require(replayCoverageWithin(normal,now-seconds(9),now-seconds(1),window));
    require(window.first==now-seconds(9)&&window.last==now-seconds(1));
    require(!replayCoverageWithin(normal,now,now+seconds(1),window));
    shiftReplayTimes(late,520);
    require(replayCoverageWithin(late,now-seconds(9),now-seconds(1),window));
    require(window.last==now-seconds(1));
    std::cout<<"Four-angle capture selection and gap handling OK\n";
}
