#include "sender.h"
#include <Processing.NDI.Lib.h>
#include <mutex>
#include <vector>
#include <new>
#include <cstdlib>
#include <array>
#include <algorithm>
#include <cmath>
#include <cstring>
struct sl_sender {
    NDIlib_send_instance_t instance = nullptr;
    std::mutex lock;
    bool muted = true;
    std::vector<float> planar;
    std::vector<uint8_t> corrected;
    bool async_video=false;
    std::array<std::vector<uint8_t>,2> async_frames;
    unsigned async_slot=0;
    std::array<uint8_t,256> y_lut{},rgb_lut{},uv_lut{};
    std::array<uint32_t,64> histogram{};
    bool color_enabled=false,histogram_enabled=false,histogram_valid=false;
    unsigned histogram_tick=0;
    float saturation=1.0f;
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
#if defined(SL_NDI_HAS_ASYNC_VIDEO_V2)
    if(s->async_video)NDIlib_send_send_video_async_v2(s->instance,nullptr);
#endif
    NDIlib_send_destroy(s->instance);
    delete s;
    std::lock_guard<std::mutex> guard(runtime_lock);
    if (--users == 0) NDIlib_destroy();
}
extern "C" void sl_enable_async_video(sl_sender* s){
#if defined(SL_NDI_HAS_ASYNC_VIDEO_V2)
    if(s){std::lock_guard<std::mutex> guard(s->lock);s->async_video=true;}
#else
    (void)s; // Still submitted by the independent Android sender thread.
#endif
}
extern "C" void sl_mute(sl_sender* s, int muted) {
    if (!s) return;
    std::lock_guard<std::mutex> guard(s->lock);
    s->muted = muted != 0;
}
static uint8_t clamp_byte(float v,int lo=0,int hi=255){
    return static_cast<uint8_t>(std::lround(std::clamp(v,static_cast<float>(lo),static_cast<float>(hi))));
}
extern "C" void sl_image_controls(sl_sender* s,float brightness,float contrast,float saturation,float gamma,int histogram){
    if(!s||!std::isfinite(brightness)||!std::isfinite(contrast)||!std::isfinite(saturation)||!std::isfinite(gamma))return;
    std::lock_guard<std::mutex> guard(s->lock);
    brightness=std::clamp(brightness,-0.25f,0.25f);contrast=std::clamp(contrast,0.5f,1.5f);
    gamma=std::clamp(gamma,0.5f,2.0f);saturation=std::clamp(saturation,0.0f,2.0f);
    s->saturation=saturation;
    s->color_enabled=std::abs(brightness)>0.0001f||std::abs(contrast-1)>0.0001f||std::abs(saturation-1)>0.0001f||std::abs(gamma-1)>0.0001f;
    if(s->histogram_enabled!=(histogram!=0)){s->histogram_valid=false;s->histogram_tick=0;}
    s->histogram_enabled=histogram!=0;
    auto tone=[&](float x){return std::pow(std::clamp((x-0.5f)*contrast+0.5f+brightness,0.0f,1.0f),1.0f/gamma);};
    for(int i=0;i<256;++i){s->y_lut[i]=clamp_byte(16+219*tone((i-16)/219.0f),16,235);s->rgb_lut[i]=clamp_byte(255*tone(i/255.0f));s->uv_lut[i]=clamp_byte(128+(i-128)*saturation,16,240);}
}
extern "C" int sl_histogram(sl_sender* s,uint32_t* bins,int count){
    if(!s||!bins||count!=64)return 0;
    std::lock_guard<std::mutex> guard(s->lock);
    if(!s->histogram_valid)return 0;
    std::copy(s->histogram.begin(),s->histogram.end(),bins);return 1;
}
static int send_video(sl_sender* s, const uint8_t* data, int w, int h, int stride, int fps, bool uyvy) {
    if (!s || !data || w < 2 || h < 2 || w > 8192 || h > 8192 || (uyvy && (w & 1)) || stride < w*(uyvy ? 2 : 4) || fps < 1 || fps > 120) return 0;
    std::lock_guard<std::mutex> guard(s->lock);
    const int bytes=uyvy?2:4;
    if(s->color_enabled){
        try{s->corrected.resize(static_cast<size_t>(w)*h*bytes);}catch(...){return 0;}
        for(int row=0;row<h;++row){
            const auto* src=data+static_cast<size_t>(row)*stride;
            auto* dst=s->corrected.data()+static_cast<size_t>(row)*w*bytes;
            if(uyvy){
                for(int x=0;x<w;x+=2){dst[2*x]=s->uv_lut[src[2*x]];dst[2*x+1]=s->y_lut[src[2*x+1]];dst[2*x+2]=s->uv_lut[src[2*x+2]];dst[2*x+3]=s->y_lut[src[2*x+3]];}
            }else{
                for(int x=0;x<w;++x){const auto* p=src+x*4;auto* q=dst+x*4;float l=0.0722f*p[0]+0.7152f*p[1]+0.2126f*p[2];
                    for(int c=0;c<3;++c){q[c]=s->rgb_lut[clamp_byte(l+(p[c]-l)*s->saturation)];}q[3]=p[3];}
            }
        }
        data=s->corrected.data();stride=w*bytes;
    }
    if(s->histogram_enabled&&(s->histogram_tick++%std::max(1,fps/5)==0)){
        s->histogram.fill(0);
        const int step=std::max(1,std::max(w,h)/320);
        for(int y=0;y<h;y+=step){const auto* row=data+static_cast<size_t>(y)*stride;
            for(int x=0;x<w;x+=step){int l=uyvy?std::clamp((static_cast<int>(row[2*x+1])-16)*255/219,0,255):(19*row[4*x]+183*row[4*x+1]+54*row[4*x+2])/256;
                ++s->histogram[std::min(63,l/4)];}
        }
        s->histogram_valid=true;
    }
    NDIlib_video_frame_v2_t f{};
    f.xres=w; f.yres=h; f.FourCC=uyvy ? NDIlib_FourCC_video_type_UYVY : NDIlib_FourCC_video_type_BGRA;
    f.frame_rate_N=fps; f.frame_rate_D=1;
    f.picture_aspect_ratio=static_cast<float>(w)/h;
    f.frame_format_type=NDIlib_frame_format_type_progressive;
    f.timecode=NDIlib_send_timecode_synthesize;
    f.p_data=const_cast<uint8_t*>(data); f.line_stride_in_bytes=stride;
#if defined(SL_NDI_HAS_ASYNC_VIDEO_V2)
    if(s->async_video){
        // The SDK retains the previous frame until the next async call.
        // Never overwrite or resize the previous slot while it is in flight.
        auto& dst=s->async_frames[s->async_slot];
        try{dst.resize(size_t(w)*h*bytes);}catch(...){return 0;}
        if(stride==w*bytes)std::memcpy(dst.data(),data,dst.size());
        else for(int row=0;row<h;row++)std::memcpy(dst.data()+size_t(row)*w*bytes,data+size_t(row)*stride,size_t(w)*bytes);
        f.p_data=dst.data();f.line_stride_in_bytes=w*bytes;
        NDIlib_send_send_video_async_v2(s->instance,&f);
        s->async_slot^=1;
    }else
#endif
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
