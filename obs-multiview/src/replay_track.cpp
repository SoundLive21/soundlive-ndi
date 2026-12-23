#include "replay_track.hpp"
#include "replay_capture_policy.hpp"
#include <QBuffer>

namespace sl {
ReplayTrack::ReplayTrack(int seconds, int fps)
    : seconds_(std::clamp(seconds, 15, 120)), fps_(std::clamp(fps, 25, 60)),
      worker_([this] { run(); }) {}
ReplayTrack::~ReplayTrack() {
    {
        std::lock_guard<std::mutex> lock(mutex_);
        stopping_ = true;
        pending_.clear();
    }
    cv_.notify_one();
    if (worker_.joinable()) worker_.join();
}
void ReplayTrack::configure(int seconds, int fps) {
    std::lock_guard<std::mutex> lock(mutex_);
    seconds_ = std::clamp(seconds, 15, 120);
    fps_ = std::clamp(fps, 25, 60);
    ring_.trim(Clock::now(), std::chrono::seconds(seconds_));
}
void ReplayTrack::submit(const QImage &view, Clock::time_point time) {
    {
        std::lock_guard<std::mutex> lock(mutex_);
        // The small tolerance avoids losing alternate frames to scheduling jitter.
        if (time - last_ < std::chrono::microseconds(900000 / fps_)) return;
        last_ = time;
        if (stopping_) return;
    }
    // Own the pixels before NDI releases its frame; cap work to 720p.
    const QSize limit(1280, 720);
    auto image = view.width() <= limit.width() && view.height() <= limit.height()
        ? view.copy() : view.scaled(limit, Qt::KeepAspectRatio, Qt::FastTransformation);
    std::lock_guard<std::mutex> lock(mutex_);
    if (stopping_ || image.isNull()) return;
    if (pending_.size() >= 2) { pending_.pop_front(); ++dropped_; }
    pending_.push_back({std::move(image), time});
    cv_.notify_one();
}
void ReplayTrack::run() {
    for (;;) {
        Pending item;
        {
            std::unique_lock<std::mutex> lock(mutex_);
            cv_.wait(lock, [this] { return stopping_ || !pending_.empty(); });
            if (stopping_) return;
            item = std::move(pending_.front());
            pending_.pop_front();
        }
        auto data = std::make_shared<QByteArray>();
        QBuffer buffer(data.get());
        buffer.open(QIODevice::WriteOnly);
        const bool ok = item.image.save(&buffer, "JPEG", 80);
        std::lock_guard<std::mutex> lock(mutex_);
        if (!ok || !ring_.push({item.time, data, static_cast<std::size_t>(data->size())},
                               std::chrono::seconds(seconds_))) ++dropped_;
    }
}
ReplayTrack::Clip ReplayTrack::capture(Clock::time_point begin, Clock::time_point end) {
    std::lock_guard<std::mutex> lock(mutex_);
    ring_.trim(Clock::now(), std::chrono::seconds(seconds_));
    return ring_.capture(begin, end);
}
ReplayTrack::Stats ReplayTrack::stats() {
    std::lock_guard<std::mutex> lock(mutex_);
    const auto now = Clock::now();
    ring_.trim(now, std::chrono::seconds(seconds_));
    const auto *first=ring_.first(),*last=ring_.last();
    const double seconds=first&&last?std::chrono::duration<double>(last->time-first->time).count():0.0;
    return {ring_.bytes(),dropped_,seconds,last&&now-last->time<=kReplayFresh,
        seconds>0?(ring_.size()-1)/seconds:0.0,
        last?static_cast<long long>(std::chrono::duration_cast<std::chrono::milliseconds>(now-last->time).count()):-1};
}
}
