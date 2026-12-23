#pragma once
#include "replay_ring.hpp"
#include "replay_cadence.hpp"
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
    struct Stats { std::size_t bytes = 0; std::uint64_t dropped = 0; double seconds = 0; bool fresh = false; double recordedFps = 0; long long lastAgeMs = -1; std::size_t limit = 0; };
    static constexpr std::size_t DefaultBytes = 96u * 1024u * 1024u;
    ReplayTrack(int seconds, int fps, std::size_t bytes=DefaultBytes);
    ~ReplayTrack();
    void submit(const QImage &view, Clock::time_point time);
    void submitOwned(QImage image, Clock::time_point time);
    void configure(int seconds, int fps, std::size_t bytes);
    Clip capture(Clock::time_point begin, Clock::time_point end);
    Stats stats();
private:
    void run();
    struct Pending { QImage image; Clock::time_point time; };
    std::mutex mutex_;
    std::condition_variable cv_;
    std::deque<Pending> pending_;
    Ring ring_;
    bool stopping_ = false;
    int seconds_, fps_;
    ReplayCadence cadence_;
    bool accept(Clock::time_point time);
    void enqueue(QImage image,Clock::time_point time);
    std::uint64_t dropped_ = 0;
    std::thread worker_;
};
}
