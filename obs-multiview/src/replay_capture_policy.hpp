#pragma once
#include "replay_ring.hpp"

namespace sl {
inline constexpr auto kReplayFrameHold = std::chrono::milliseconds(600);
inline constexpr auto kReplayFrameWarning = std::chrono::milliseconds(250);
inline constexpr auto kReplayFresh = std::chrono::milliseconds(1500);
struct ReplayCoverage {
    Clock::time_point first, last;
};
struct ReplaySelection {
    Clock::time_point begin{}, end{};
    std::vector<std::size_t> indices;
};

// A positive lag means the camera delivered its images late. Subtract
// that lag from its receipt timestamps, on copies of the saved frames only.
// The OBS live input, NDI relay and rolling buffer are never modified.
inline constexpr int kReplayMaxSyncMs=2000;
inline int replaySyncMs(int value){return std::clamp(value,-kReplayMaxSyncMs,kReplayMaxSyncMs);}
template<class Clip>
void shiftReplayTimes(Clip &clip,int lagMs){
    const auto lag=std::chrono::milliseconds(lagMs);
    for(auto &entry:clip)entry.time-=lag;
}
// Only offer real recorded frames up to the common logical capture end.
// Extra frames retained on either side allow re-timing a paused action
// without re-encoding or changing its master playhead.
template<class Clip>
bool replayCoverageWithin(const Clip &clip,Clock::time_point begin,Clock::time_point end,ReplayCoverage &coverage){
    const auto first=std::lower_bound(clip.begin(),clip.end(),begin,[](const auto &e,auto t){return e.time<t;});
    const auto last=std::upper_bound(first,clip.end(),end,[](auto t,const auto &e){return t<e.time;});
    if(std::distance(first,last)<2)return false;
    coverage={first->time,std::prev(last)->time};
    return true;
}
inline Clock::time_point replaySyncEnd(Clock::time_point receivedNow,int maxLagMs){
    return receivedNow-std::chrono::milliseconds(std::max(0,replaySyncMs(maxLagMs)));
}

template<class Clip>
const typename Clip::value_type *replayFrameAt(const Clip &clip, Clock::time_point time) {
    const auto it=std::upper_bound(clip.begin(),clip.end(),time,
        [](auto t,const auto &entry){return t<entry.time;});
    if(it==clip.begin())return nullptr;
    const auto &entry=*std::prev(it);
    return time-entry.time<=kReplayFrameHold?&entry:nullptr;
}
template<class Clip>
bool replayClipPartial(const Clip &clip, Clock::time_point begin, Clock::time_point end) {
    if(!replayFrameAt(clip,begin)||!replayFrameAt(clip,end))return true;
    for(std::size_t i=1;i<clip.size();++i)
        if(clip[i].time-clip[i-1].time>kReplayFrameHold &&
           clip[i-1].time+kReplayFrameHold<end && clip[i].time>begin)return true;
    return false;
}

// Keep the longest recent action as the master timeline. Only align the
// small offsets of cameras that cover almost all of it. Retain other angles
// wherever their recorded timestamps intersect; never splice in live frames.
inline ReplaySelection selectReplayWindow(const std::vector<ReplayCoverage> &coverage,
                                          Clock::time_point now, Clock::duration requested)
{
    using namespace std::chrono;
    ReplaySelection result;
    std::size_t best=coverage.size();
    Clock::duration longest{};
    for(std::size_t i=0;i<coverage.size();++i){
        const auto &c=coverage[i];
        const auto length=c.last-std::max(c.first,now-requested);
        if(c.last>now || now-c.last>kReplayFresh || length<milliseconds(500))continue;
        if(best==coverage.size()||length>longest){best=i;longest=length;}
    }
    if(best==coverage.size())return result;
    result.begin=std::max(coverage[best].first,now-requested);
    result.end=coverage[best].last;
    const auto anchorBegin=result.begin,anchorEnd=result.end;
    for(std::size_t i=0;i<coverage.size();++i){
        if(i==best)continue;
        const auto &c=coverage[i];
        if(c.last>now || now-c.last>kReplayFresh ||
           c.first>anchorBegin+milliseconds(750)||c.last<anchorEnd-milliseconds(750))continue;
        const auto begin=std::max(result.begin,c.first),end=std::min(result.end,c.last);
        if(end-begin<milliseconds(500))continue;
        result.begin=begin;result.end=end;
    }
    result.indices.push_back(best);
    for(std::size_t i=0;i<coverage.size();++i){
        if(i==best)continue;
        const auto &c=coverage[i];
        if(c.last<=now&&std::min(result.end,c.last)-std::max(result.begin,c.first)>=milliseconds(500))
            result.indices.push_back(i);
    }
    return result;
}
}
