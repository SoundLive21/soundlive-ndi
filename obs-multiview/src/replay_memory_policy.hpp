#pragma once
#include <algorithm>
#include <cstddef>
namespace sl {
constexpr std::size_t MiB=1024u*1024u;
// Equal shares keep eight cameras bounded. This is a cap, not a reservation;
// JPEG sizes vary with scene detail. The frozen clip is reported separately.
inline std::size_t replayTrackBudget(int seconds,std::size_t cameras,std::size_t totalMiB){
    const std::size_t wanted=seconds<=15?64:seconds<=30?128:seconds<=60?256:512;
    return std::min(wanted*MiB,totalMiB*MiB/std::max<std::size_t>(1,cameras));
}
}
