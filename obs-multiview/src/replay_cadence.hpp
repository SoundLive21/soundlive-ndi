#pragma once
#include "replay_ring.hpp"
namespace sl {
// Pace against a deadline rather than the previous accepted image. Small
// jitter at equal camera/recording rates no longer drops alternate frames.
class ReplayCadence {
public:
    bool accept(Clock::time_point at,int fps){
        const auto period=std::chrono::microseconds(1000000/std::max(1,fps));
        if(!started_||fps!=fps_||at<last_||at-next_>period*4){
            started_=true;fps_=fps;next_=at+period;last_=at;return true;
        }
        if(at<=last_||at+period/4<next_)return false;
        last_=at;
        do{next_+=period;}while(next_<=at);
        return true;
    }
private:
    bool started_=false;int fps_=0;Clock::time_point next_{},last_{};
};
}
