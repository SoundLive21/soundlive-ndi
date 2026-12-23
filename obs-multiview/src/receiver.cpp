#include "receiver.hpp"
#include <QByteArray>
#include <QDir>
#include <QFileInfo>
#include <QSize>
#include <QtGlobal>
#include <algorithm>
#include <utility>

namespace sl {
Runtime::~Runtime()
{
    if (finder_) api_->find_destroy(finder_);
    if (api_) api_->destroy();
    // The library stays loaded until all receivers and the finder have been destroyed.
    library_.reset();
}

bool Runtime::open()
{
    if (finder_) return true;
    QStringList candidates;
    const auto name = QString::fromLatin1(NDILIB_LIBRARY_NAME);
    const auto env = qEnvironmentVariable(NDILIB_REDIST_FOLDER);
    if (!env.isEmpty()) candidates << QDir(env).filePath(name);

#ifdef Q_OS_WIN
    const auto programFiles = qEnvironmentVariable("ProgramFiles", "C:/Program Files");
    candidates << QDir(programFiles).filePath("NDI/NDI 6 Runtime/v6/" + name)
               << QDir(programFiles).filePath("NDI/NDI 6 Tools/Runtime/" + name);
#else
    candidates << "/usr/local/lib/" + name << "/usr/lib/" + name
               << "/usr/lib/x86_64-linux-gnu/" + name << "/usr/lib64/" + name
               << "/app/plugins/DistroAV/extra/lib/" + name;
#endif
    candidates << name;
    candidates.removeDuplicates();
    for (const auto &candidate : candidates) {
        auto lib = std::make_unique<QLibrary>(candidate);
        if (!lib->load()) continue;
        using Load = const NDIlib_v6 *(*)();
        const auto load = reinterpret_cast<Load>(lib->resolve("NDIlib_v6_load"));
        const auto *api = load ? load() : nullptr;
        if (!api || !api->initialize || !api->initialize()) continue;
        NDIlib_find_create_t cfg{};
        cfg.show_local_sources = true;
        auto finder = api->find_create_v2(&cfg);
        if (!finder) {
            api->destroy();
            continue;
        }
        library_ = std::move(lib);
        api_ = api;
        finder_ = finder;
        error_.clear();
        return true;
    }
    error_ = QStringLiteral("Runtime NDI 6 introuvable ou non initialisable. Installez NDI Runtime 6 puis relancez OBS.");
    return false;
}

QStringList Runtime::discover()
{
    QStringList result;
    if (!finder_) return result;
    uint32_t count = 0;
    const auto *sources = api_->find_get_current_sources(finder_, &count);
    for (uint32_t i = 0; sources && i < count; ++i) {
        if (sources[i].p_ndi_name && *sources[i].p_ndi_name)
            result << QString::fromUtf8(sources[i].p_ndi_name);
    }
    result.removeDuplicates();
    return result;
}

Receiver::Receiver(const NDIlib_v6 *api, QString name, bool high)
    : api_(api), name_(std::move(name)), high_(high)
{
    frame_.high = high;
    worker_ = std::thread([this] { run(); });
}

Receiver::~Receiver()
{
    stop();
    if (worker_.joinable()) worker_.join();
}

void Receiver::stop() { stopping_.store(true); }

void Receiver::attachReplay(std::shared_ptr<ReplayTrack> track)
{
    std::atomic_store(&replay_, std::move(track));
}

void Receiver::configure(bool high, bool focused)
{
    high_.store(high);
    focused_.store(focused);
}

Frame Receiver::snapshot() const
{
    std::lock_guard<std::mutex> lock(mutex_);
    return frame_; // implicit QImage sharing; only the newest frame is retained
}

void Receiver::resetFrame(bool high, bool error)
{
    std::lock_guard<std::mutex> lock(mutex_);
    // Keep the most recent image through a short reconnect. Its original
    // reception timestamp still expires in the UI, never masquerading as live.
    frame_.high = high;
    frame_.receiverError = error;
}

void Receiver::run()
{
    const auto source = name_.toUtf8();
    const auto receiverName = QString("SoundLive Multiview - %1").arg(name_).toUtf8();
    while (!stopping_.load()) {
        const bool high = high_.load();
        NDIlib_recv_create_v3_t cfg{};
        cfg.source_to_connect_to.p_ndi_name = source.constData();
        cfg.source_to_connect_to.p_url_address = nullptr;
        cfg.color_format = NDIlib_recv_color_format_BGRX_BGRA;
        cfg.bandwidth = high ? NDIlib_recv_bandwidth_highest : NDIlib_recv_bandwidth_lowest;
        cfg.allow_video_fields = false;
        cfg.p_ndi_recv_name = receiverName.constData();
        const auto receiver = api_->recv_create_v3(&cfg);
        if (!receiver) {
            resetFrame(high, true);
            for (int i = 0; i < 10 && !stopping_.load() && high_.load() == high; ++i)
                std::this_thread::sleep_for(std::chrono::milliseconds(100));
            continue;
        }
        auto lastPaint = Clock::time_point{};
        auto lastVideo = Clock::now();
        while (!stopping_.load() && high_.load() == high) {
            NDIlib_video_frame_v2_t video{};
            // NDI audio and metadata are not needed by this independent monitor.
            const auto type = api_->recv_capture_v3(receiver, &video, nullptr, nullptr, 100);
            if (type == NDIlib_frame_type_error) {
                // A failed receiver may return errors immediately; recreate it
                // after a short backoff rather than spinning the CPU.
                break;
            }
            if (type != NDIlib_frame_type_video) {
                if(Clock::now()-lastVideo>std::chrono::seconds(8))break;
                continue;
            }
            const auto now = Clock::now();
            if (video.p_data && video.xres > 0 && video.yres > 0 &&
                video.xres <= 8192 && video.yres <= 8192 &&
                video.line_stride_in_bytes >= video.xres * 4 &&
                (video.FourCC == NDIlib_FourCC_video_type_BGRX ||
                 video.FourCC == NDIlib_FourCC_video_type_BGRA)) {
                const QImage view(video.p_data, video.xres, video.yres,
                                  video.line_stride_in_bytes, QImage::Format_RGB32);
                lastVideo=now;
                // Replay records all available frames at its configured cadence.
                // The live mosaic is only a monitor: reduce redundant copies
                // and scaling while the independent compressor is active.
                auto track=high?std::atomic_load(&replay_):nullptr;
                if(track)track->submit(view,now);
                const auto paintInterval=track?std::chrono::milliseconds(65):std::chrono::milliseconds(32);
                if (now - lastPaint >= paintInterval) {
                // Keep copies bounded; full NDI reception still uses the selected bandwidth.
                const bool focused = focused_.load();
                const QSize limit = track?(focused?QSize(1280,720):QSize(640,360)):
                    (focused?QSize(1920,1080):QSize(960,540));
                const QSize size = view.size().boundedTo(limit);
                // Preserve portrait and non-16:9 sources, never stretch them.
                QImage image;
                if (size == view.size()) image = view.copy();
                else image = view.scaled(limit, Qt::KeepAspectRatio, Qt::FastTransformation);
                Frame next;
                next.image = std::move(image);
                next.received = now;
                next.width = video.xres;
                next.height = video.yres;
                next.fps = video.frame_rate_D > 0
                    ? static_cast<double>(video.frame_rate_N) / video.frame_rate_D : 0;
                next.high = high;
                {
                    std::lock_guard<std::mutex> lock(mutex_);
                    frame_ = std::move(next);
                }
                lastPaint = now;
                }
            }
            api_->recv_free_video_v2(receiver, &video);
            if(Clock::now()-lastVideo>std::chrono::seconds(8))break;
        }
        api_->recv_destroy(receiver);
        if (!stopping_.load() && high_.load() == high){
            resetFrame(high,true);
            for(int i=0;i<5&&!stopping_.load()&&high_.load()==high;++i)
                std::this_thread::sleep_for(std::chrono::milliseconds(100));
        }
    }
}
}

