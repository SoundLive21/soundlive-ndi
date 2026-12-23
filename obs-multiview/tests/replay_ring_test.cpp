#include "replay_ring.hpp"
#include "replay_memory_policy.hpp"
#include "replay_cadence.hpp"
#include <iostream>
#include <cstdlib>
using namespace sl;
using namespace std::chrono_literals;
void require(bool ok) { if (!ok) std::abort(); }
int main() {
    ReplayRing<int> ring(12);
    auto t = Clock::now();
    auto add = [&](int n, int value, unsigned bytes) {
        return ring.push({t + n * 1s, std::make_shared<int>(value), bytes}, 5s);
    };
    require(add(0, 1, 4));
    require(add(1, 2, 4));
    auto saved = ring.capture(t, t+1s);
    require(saved.size() == 2);
    require(add(2, 3, 4));
    require(add(3, 4, 4));
    require(ring.bytes() == 12);
    require(ring.capture(t,t+3s).size() == 3);
    require(*saved.front().payload == 1);
    require(!add(2, 99, 4));
    require(!add(4, 99, 13));
    require(ReplayRing<int>::at(saved, t-1s) == nullptr);
    require(*ReplayRing<int>::at(saved, t+500ms)->payload == 1);
    require(*ReplayRing<int>::at(saved, t+2s)->payload == 2);
    // Two cameras with differing receive cadence share exactly the same playhead.
    ReplayRing<int>::Clip second{{t+100ms,std::make_shared<int>(10),4},
                                 {t+1100ms,std::make_shared<int>(20),4}};
    require(ReplayRing<int>::atFresh(second,t,300ms)==nullptr);
    require(*ReplayRing<int>::atFresh(saved,t+200ms,300ms)->payload==1);
    require(*ReplayRing<int>::atFresh(second,t+200ms,300ms)->payload==10);
    require(ReplayRing<int>::atFresh(second,t+500ms,300ms)==nullptr);
    require(*ReplayRing<int>::atFresh(second,t+1200ms,300ms)->payload==20);
    require(ReplayRing<int>::atFresh(saved,t+2s,300ms)==nullptr);
    ring.trim(t+10s, 5s);
    require(ring.bytes() == 0);
    require(saved.size() == 2);
    require(replayTrackBudget(60,4,1024)==256*MiB);
    require(replayTrackBudget(60,8,1024)==128*MiB);
    require(replayTrackBudget(120,8,2048)==256*MiB);
    require(replayTrackBudget(30,4,1024)==128*MiB);
    ReplayRing<int> resized(12);
    require(resized.push({t,std::make_shared<int>(1),4},60s));
    require(resized.push({t+1s,std::make_shared<int>(2),4},60s));
    resized.setLimit(4,t+1s,60s);
    require(resized.size()==1&&resized.limit()==4);
    resized.setLimit(12,t+1s,60s);
    require(resized.push({t+2s,std::make_shared<int>(3),4},60s));
    require(resized.size()==2);
    ReplayCadence gate;
    int accepted=0;
    for(int i=0;i<100;++i)if(gate.accept(t+i*40ms+(i%2?7ms:0ms),25))++accepted;
    require(accepted==100);
    ReplayCadence thirty;
    accepted=0;
    for(int i=0;i<300;++i)if(thirty.accept(t+i*33333us,25))++accepted;
    require(accepted>=249&&accepted<=252);
    require(thirty.accept(t+20s,25));
    std::cout << "Replay ring, memory budget and cadence OK\n";
}
