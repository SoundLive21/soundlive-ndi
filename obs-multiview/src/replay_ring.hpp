#pragma once
#include <algorithm>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <deque>
#include <memory>
#include <iterator>
#include <utility>
#include <vector>

namespace sl {
using Clock = std::chrono::steady_clock;

// Payload can be a compressed image or an encoded video packet. Storage is
// reference-counted so a saved action survives eviction without copying bytes.
template<class Payload> class ReplayRing {
public:
    struct Entry {
        Clock::time_point time;
        std::shared_ptr<const Payload> payload;
        std::size_t bytes;
    };
    using Clip = std::vector<Entry>;
    explicit ReplayRing(std::size_t maxBytes) : maxBytes_(maxBytes) {}
    void clear() { entries_.clear(); bytes_ = 0; }
    void trim(Clock::time_point now, Clock::duration span) {
        while (!entries_.empty() &&
               (entries_.front().time < now - span || bytes_ > maxBytes_)) {
            bytes_ -= entries_.front().bytes;
            entries_.pop_front();
        }
    }
    bool push(Entry e, Clock::duration span) {
        if (!e.payload || e.bytes == 0 || e.bytes > maxBytes_ ||
            (!entries_.empty() && e.time <= entries_.back().time)) return false;
        const auto now = e.time;
        bytes_ += e.bytes;
        entries_.push_back(std::move(e));
        trim(now, span);
        return true;
    }
    Clip capture(Clock::time_point begin, Clock::time_point end) const {
        Clip result;
        for (const auto &entry : entries_) {
            if (entry.time > end) break;
            if (entry.time >= begin) result.push_back(entry);
        }
        return result;
    }
    static const Entry *at(const Clip &clip, Clock::time_point time) {
        const auto it = std::upper_bound(clip.begin(), clip.end(), time,
            [](auto t, const auto &entry) { return t < entry.time; });
        return it == clip.begin() ? nullptr : &*std::prev(it);
    }
    // Never display a stale frame or a future frame for a synchronized angle.
    static const Entry *atFresh(const Clip &clip, Clock::time_point time,
                                Clock::duration maxAge) {
        const auto *entry = at(clip,time);
        return entry && time-entry->time <= maxAge ? entry : nullptr;
    }
    std::size_t bytes() const { return bytes_; }
    std::size_t size() const { return entries_.size(); }
    std::size_t limit() const { return maxBytes_; }
    void setLimit(std::size_t bytes, Clock::time_point now, Clock::duration span) { maxBytes_=bytes; trim(now,span); }
    const Entry *first()const{return entries_.empty()?nullptr:&entries_.front();}
    const Entry *last()const{return entries_.empty()?nullptr:&entries_.back();}
private:
    std::size_t maxBytes_, bytes_ = 0;
    std::deque<Entry> entries_;
};
}
