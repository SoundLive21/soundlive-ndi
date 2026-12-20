#pragma once
#include "replay_track.hpp"
#include <cstddef>
#include <cstdint>
#include <Processing.NDI.Lib.h>
#include <Processing.NDI.DynamicLoad.h>
#include <QImage>
#include <QLibrary>
#include <QString>
#include <QStringList>
#include <atomic>
#include <chrono>
#include <memory>
#include <mutex>
#include <thread>

namespace sl {
using Clock = std::chrono::steady_clock;

class Runtime {
public:
    ~Runtime();
    bool open();
    QString error() const { return error_; }
    const NDIlib_v6 *api() const { return api_; }
    QStringList discover();
private:
    std::unique_ptr<QLibrary> library_;
    const NDIlib_v6 *api_ = nullptr;
    NDIlib_find_instance_t finder_ = nullptr;
    QString error_;
};

struct Frame {
    QImage image;
    Clock::time_point received{};
    int width = 0, height = 0;
    double fps = 0;
    bool high = false;
    bool receiverError = false;
};

class Receiver {
public:
    Receiver(const NDIlib_v6 *api, QString name, bool high);
    ~Receiver();
    Receiver(const Receiver &) = delete;
    Receiver &operator=(const Receiver &) = delete;

    void configure(bool high, bool focused);
    Frame snapshot() const;
    void stop();
    void attachReplay(std::shared_ptr<ReplayTrack> track);
private:
    void run();
    void resetFrame(bool high, bool error = false);
    const NDIlib_v6 *api_;
    const QString name_;
    std::atomic<bool> high_, focused_{false}, stopping_{false};
    mutable std::mutex mutex_;
    Frame frame_;
    // Access through atomic shared_ptr operations (C++17).
    std::shared_ptr<ReplayTrack> replay_;
    std::thread worker_;
};
}

