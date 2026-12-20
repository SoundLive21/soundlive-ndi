#include "replay_output.hpp"
#include <obs-module.h>
#include <util/platform.h>
#include <QPainter>
#include <mutex>
#include <cstdint>

namespace sl {
namespace {
std::mutex outputMutex;
QImage outputImage;
std::uint64_t outputSerial = 0;
struct Instance {
    obs_source_t *source;
    std::uint64_t serial = 0;
};
const char *name(void *) { return "SoundLive Replay (vidéo seule)"; }
void *create(obs_data_t *, obs_source_t *source) { return new Instance{source}; }
void destroy(void *data) { delete static_cast<Instance *>(data); }
void tick(void *data, float) {
    auto *instance = static_cast<Instance *>(data);
    QImage image;
    {
        std::lock_guard<std::mutex> lock(outputMutex);
        if (instance->serial == outputSerial || outputImage.isNull()) return;
        instance->serial = outputSerial;
        image = outputImage;
    }
    obs_source_frame frame{};
    frame.data[0] = image.bits();
    frame.linesize[0] = static_cast<uint32_t>(image.bytesPerLine());
    frame.width = static_cast<uint32_t>(image.width());
    frame.height = static_cast<uint32_t>(image.height());
    frame.format = VIDEO_FORMAT_BGRX;
    frame.timestamp = os_gettime_ns();
    frame.full_range = true;
    obs_source_output_video(instance->source, &frame);
}
}
void registerReplaySource() {
    obs_source_info info{};
    info.id = ReplaySourceId;
    info.type = OBS_SOURCE_TYPE_INPUT;
    info.output_flags = OBS_SOURCE_ASYNC_VIDEO;
    info.get_name = name;
    info.create = create;
    info.destroy = destroy;
    info.video_tick = tick;
    obs_register_source(&info);
    QImage blank(1280,720,QImage::Format_RGB32);
    blank.fill(Qt::black);
    publishReplayImage(blank);
}
void publishReplayImage(const QImage &image) {
    if (image.isNull()) return;
    QImage frame(1280,720,QImage::Format_RGB32);
    frame.fill(Qt::black);
    const auto size = image.size().scaled(frame.size(), Qt::KeepAspectRatio);
    {
        QPainter p(&frame);
        p.drawImage(QRect(QPoint((1280-size.width())/2, (720-size.height())/2), size), image);
    }
    std::lock_guard<std::mutex> lock(outputMutex);
    outputImage = std::move(frame);
    ++outputSerial;
}
}
