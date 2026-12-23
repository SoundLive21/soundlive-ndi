#pragma once
#include "replay_ring.hpp"

namespace sl {
struct ReplayCoverage {
    Clock::time_point first, last;
};
struct ReplaySelection {
    Clock::time_point begin{}, end{};
    std::vector<std::size_t> indices;
};

// Do not offer a clip that crosses a recent receiver/compressor outage.
template<class Clip>
std::size_t contiguousReplayTail(const Clip &clip, Clock::duration maxGap=std::chrono::milliseconds(300)){
    if(clip.empty())return 0;
    auto first=clip.size()-1;
    while(first>0&&clip[first].time-clip[first-1].time<=maxGap)--first;
    return first;
}

// Keep a new or stalled angle from cutting a fully buffered action to its
// last few frames. Align healthy angles by receipt time, never by frame index.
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
        if(c.last>now || now-c.last>milliseconds(750) || length<milliseconds(500))continue;
        if(best==coverage.size()||length>longest){best=i;longest=length;}
    }
    if(best==coverage.size())return result;
    result.begin=std::max(coverage[best].first,now-requested);
    result.end=coverage[best].last;
    const auto earliest=result.begin;
    result.indices.push_back(best);
    for(std::size_t i=0;i<coverage.size();++i){
        if(i==best)continue;
        const auto &c=coverage[i];
        if(c.last>now || now-c.last>milliseconds(750) || c.last-c.first<milliseconds(500) ||
           c.first>earliest+milliseconds(750))continue;
        const auto begin=std::max(result.begin,c.first),end=std::min(result.end,c.last);
        if(end-begin<milliseconds(500))continue;
        result.begin=begin;result.end=end;result.indices.push_back(i);
    }
    return result;
}
}
