#include "sender.h"
#include <Processing.NDI.Lib.h>
#include <mutex>
#include <vector>
#include <new>
#include <cstdlib>
struct sl_sender {
    NDIlib_send_instance_t instance = nullptr;
    std::mutex lock;
    bool muted = true;
    std::vector<float> planar;
};
static std::mutex runtime_lock;
static unsigned users = 0;
extern "C" sl_sender* sl_open(const char* name, const char* config_dir) {
    if (!name || !*name) return nullptr;
    auto* s = new (std::nothrow) sl_sender;
    if (!s) return nullptr;
    std::lock_guard<std::mutex> guard(runtime_lock);
    // The standard SDK loads ndi-config.v1.json from NDI_CONFIG_DIR.
    // Configure the process before any NDI initialization.
    if (!users) {
        if (config_dir && *config_dir && setenv("NDI_CONFIG_DIR", config_dir, 1) != 0) { delete s; return nullptr; }
        if (!NDIlib_initialize()) { delete s; return nullptr; }
    }
    NDIlib_send_create_t config{};
    config.p_ndi_name = name;
    config.clock_video = false;
    config.clock_audio = false;
    s->instance = NDIlib_send_create(&config);
    if (!s->instance) {
        if (!users) NDIlib_destroy();
        delete s; return nullptr;
    }
    ++users;
    return s;
}
extern "C" const char* sl_source_name(sl_sender* s) {
    if (!s) return nullptr;
    const auto* source=NDIlib_send_get_source_name(s->instance);
    return source ? source->p_ndi_name : nullptr;
}
extern "C" void sl_close(sl_sender* s) {
    if (!s) return;
    // Caller must stop and join capture callbacks before closing.
    NDIlib_send_destroy(s->instance);
    delete s;
    std::lock_guard<std::mutex> guard(runtime_lock);
    if (--users == 0) NDIlib_destroy();
}
extern "C" void sl_mute(sl_sender* s, int muted) {
    if (!s) return;
    std::lock_guard<std::mutex> guard(s->lock);
    s->muted = muted != 0;
}
static int send_video(sl_sender* s, const uint8_t* data, int w, int h, int stride, int fps, bool uyvy) {
    if (!s || !data || w < 2 || h < 2 || w > 8192 || h > 8192 || (uyvy && (w & 1)) || stride < w*(uyvy ? 2 : 4) || fps < 1 || fps > 120) return 0;
    std::lock_guard<std::mutex> guard(s->lock);
    NDIlib_video_frame_v2_t f{};
    f.xres=w; f.yres=h; f.FourCC=uyvy ? NDIlib_FourCC_video_type_UYVY : NDIlib_FourCC_video_type_BGRA;
    f.frame_rate_N=fps; f.frame_rate_D=1;
    f.picture_aspect_ratio=static_cast<float>(w)/h;
    f.frame_format_type=NDIlib_frame_format_type_progressive;
    f.timecode=NDIlib_send_timecode_synthesize;
    f.p_data=const_cast<uint8_t*>(data); f.line_stride_in_bytes=stride;
    NDIlib_send_send_video_v2(s->instance,&f);
    return 1;
}
extern "C" int sl_video(sl_sender* s, const uint8_t* data, int w, int h, int stride, int fps) {
    return send_video(s,data,w,h,stride,fps,false);
}
extern "C" int sl_video_uyvy(sl_sender* s, const uint8_t* data, int w, int h, int stride, int fps) {
    return send_video(s,data,w,h,stride,fps,true);
}
extern "C" int sl_audio(sl_sender* s, const float* data, int frames, int channels, int rate) {
    if (!s || !data || frames < 1 || frames > 65536 || channels < 1 || channels > 2 || rate < 8000 || rate > 192000) return 0;
    std::lock_guard<std::mutex> guard(s->lock);
    if (s->muted) return 0;
    try { s->planar.resize(static_cast<size_t>(frames)*channels); } catch (...) { return 0; }
    for (int c=0;c<channels;++c)
        for (int i=0;i<frames;++i) s->planar[c*frames+i]=data[i*channels+c];
    NDIlib_audio_frame_v2_t f{};
    f.sample_rate=rate; f.no_channels=channels; f.no_samples=frames;
    f.timecode=NDIlib_send_timecode_synthesize;
    f.p_data=s->planar.data(); f.channel_stride_in_bytes=frames*sizeof(float);
    NDIlib_send_send_audio_v2(s->instance,&f);
    return 1;
}
extern "C" int sl_connections(sl_sender* s) {
    if (!s) return 0;
    std::lock_guard<std::mutex> guard(s->lock);
    return NDIlib_send_get_no_connections(s->instance,0);
}

extern "C" int sl_tally(sl_sender* s) {
    if (!s) return 0;
    std::lock_guard<std::mutex> guard(s->lock);
    NDIlib_tally_t tally{};
    NDIlib_send_get_tally(s->instance, &tally, 0);
    return (tally.on_preview ? 1 : 0) | (tally.on_program ? 2 : 0);
}
