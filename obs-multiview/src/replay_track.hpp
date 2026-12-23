#pragma once
#include "replay_ring.hpp"
#include <QByteArray>
#include <QImage>
#include <QSize>
#include <condition_variable>
#include <mutex>
#include <thread>
#include <utility>

namespace sl {
// One compressor per armed receiver. The receiver never waits for JPEG
// encoding. If it gets ahead, the oldest pending image is dropped.
class ReplayTrack {
public:
    using Ring = ReplayRing<QByteArray>;
    using Clip = Ring::Clip;
    struct Stats { std::size_t bytes = 0; std::uint64_t dropped = 0; double seconds = 0; bool fresh = false; double recordedFps = 0; long long lastAgeMs = -1; };
    static constexpr std::size_t MaxBytes = 96u * 1024u * 1024u;
    ReplayTrack(int seconds, int fps);
    ~ReplayTrack();
    void submit(const QImage &view, Clock::time_point time);
    void configure(int seconds, int fps);
    Clip capture(Clock::time_point begin, Clock::time_point end);
    Stats stats();
private:
    void run();
    struct Pending { QImage image; Clock::time_point time; };
    std::mutex mutex_;
    std::condition_variable cv_;
    std::deque<Pending> pending_;
    Ring ring_{MaxBytes};
    bool stopping_ = false;
    int seconds_, fps_;
    Clock::time_point last_{};
    std::uint64_t dropped_ = 0;
    std::thread worker_;
};
}
