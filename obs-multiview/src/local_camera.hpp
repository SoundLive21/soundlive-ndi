#pragma once
#include "receiver.hpp"
#include <obs.h>
#include <media-io/video-scaler.h>
#include <util/bmem.h>
#include <condition_variable>
#include <map>
#include <thread>
#include <cmath>

namespace sl {
inline constexpr char kTapId[]="soundlive_local_camera_tap";
inline QString relayLabel(const QString &source) {
    return QString("SL RELAY - ")+source;
}
inline bool relayName(const QString &name) {
    return name.startsWith("SL RELAY - ")||name.contains(" (SL RELAY - ");
}
struct ObsFrameDeleter {
    void operator()(obs_source_frame *f) const {obs_source_frame_destroy(f);}
};
using OwnedObsFrame=std::unique_ptr<obs_source_frame,ObsFrameDeleter>;

// Receive the frames OBS actually processes. Copy only when a worker can
// accept one; the filter always returns the original frame untouched.
class LocalFrames {
public:
    LocalFrames():worker_([this]{run();}){}
    ~LocalFrames(){
        {std::lock_guard<std::mutex> l(m_);stopping_=true;pending_.reset();}
        cv_.notify_one();
        worker_.join();
    }
    void attach(std::shared_ptr<ReplayTrack> t){std::atomic_store(&track_,std::move(t));}
    Frame snapshot() const {
        std::lock_guard<std::mutex> l(m_);
        return frame_;
    }
    struct Stats {double fps=0;std::uint64_t dropped=0;long long age=-1;};
    Stats stats() const {
        auto last=lastInput_.load(),now=stamp(Clock::now());
        return {last&&now-last<1500?inputFps_.load():0.0,drops_.load(),last?std::max(0LL,now-last):-1};
    }
    void receive(const obs_source_frame *frame){
        if(!frame||!frame->data[0]||frame->width<2||frame->height<2||frame->width>4096||frame->height>4096)return;
        const auto at=Clock::now();
        // OBS can send the same frame through the filter during a preload.
        if(frame->timestamp&&frame->timestamp==lastTimestamp_)return;
        lastTimestamp_=frame->timestamp;
        lastInput_.store(stamp(at));
        if(!sampleStart_)sampleStart_=stamp(at);
        ++sampleCount_;
        const auto elapsed=stamp(at)-sampleStart_;
        if(elapsed>=1000){inputFps_.store(1000.0*sampleCount_/elapsed);sampleStart_=stamp(at);sampleCount_=0;}
        std::unique_lock<std::mutex> l(m_,std::try_to_lock);
        if(!l.owns_lock()){++drops_;return;}
        if(stopping_||pending_){++drops_;return;}
        switch(frame->format){
        case VIDEO_FORMAT_BGRA:case VIDEO_FORMAT_BGRX:case VIDEO_FORMAT_RGBA:case VIDEO_FORMAT_UYVY:case VIDEO_FORMAT_I420:case VIDEO_FORMAT_NV12:break;
        default:++drops_;return;
        }
        auto copy=std::move(spare_);
        if(!copy||copy->format!=frame->format||copy->width!=frame->width||copy->height!=frame->height)
            copy.reset(obs_source_frame_create(frame->format,frame->width,frame->height));
        if(!copy||!copy->data[0]){++drops_;return;}
        obs_source_frame_copy(copy.get(),frame);
        pending_=std::move(copy);pendingTime_=at;
        cv_.notify_one();
    }
private:
    static long long stamp(Clock::time_point t){return std::chrono::duration_cast<std::chrono::milliseconds>(t.time_since_epoch()).count();}
    struct Scaler {
        video_scaler_t *value=nullptr;
        video_format format=VIDEO_FORMAT_NONE;
        uint32_t w=0,h=0;bool full=false;
        ~Scaler(){if(value)video_scaler_destroy(value);}
        bool prepare(const obs_source_frame &f,QSize target){
            if(value&&format==f.format&&w==f.width&&h==f.height&&full==f.full_range)return true;
            if(value){video_scaler_destroy(value);value=nullptr;}
            format=f.format;w=f.width;h=f.height;full=f.full_range;
            video_scale_info src{},dst{};
            const bool rgb=format==VIDEO_FORMAT_BGRA||format==VIDEO_FORMAT_BGRX||format==VIDEO_FORMAT_RGBA;
            src.format=format;src.width=w;src.height=h;src.range=full||rgb?VIDEO_RANGE_FULL:VIDEO_RANGE_PARTIAL;src.colorspace=VIDEO_CS_709;
            dst.format=VIDEO_FORMAT_BGRA;dst.width=target.width();dst.height=target.height();dst.range=VIDEO_RANGE_FULL;dst.colorspace=VIDEO_CS_709;
            return video_scaler_create(&value,&dst,&src,VIDEO_SCALE_FAST_BILINEAR)==0&&value;
        }
    };
    void run(){
        Scaler scaler;
        for(;;){
            OwnedObsFrame f;Clock::time_point at;
            {std::unique_lock<std::mutex> l(m_);cv_.wait(l,[&]{return stopping_||pending_;});
             if(stopping_)return;f=std::move(pending_);at=pendingTime_;}
            auto size=QSize(f->width,f->height);
            if(size.width()>1280||size.height()>720)size=size.scaled(1280,720,Qt::KeepAspectRatio);
            size=QSize(std::max(2,size.width()&~1),std::max(2,size.height()&~1));
            if(!scaler.prepare(*f,size)){++drops_;continue;}
            QImage img(size,QImage::Format_RGB32);
            if(img.isNull()){++drops_;continue;}
            uint8_t *out[MAX_AV_PLANES]={img.bits()};
            uint32_t stride[MAX_AV_PLANES]={static_cast<uint32_t>(img.bytesPerLine())};
            const uint8_t *in[MAX_AV_PLANES]{};
            for(std::size_t i=0;i<MAX_AV_PLANES;++i)in[i]=f->data[i];
            if(!video_scaler_scale(scaler.value,out,stride,in,f->linesize)){++drops_;continue;}
            if(f->flip)img=img.mirrored(false,true);
            if(auto track=std::atomic_load(&track_))track->submitOwned(img,at);
            Frame next;next.image=std::move(img);next.received=at;next.width=f->width;next.height=f->height;
            next.fps=inputFps_.load();next.high=true;
            {std::lock_guard<std::mutex> l(m_);frame_=std::move(next);if(!spare_)spare_=std::move(f);}
        }
    }
    mutable std::mutex m_;
    std::condition_variable cv_;
    bool stopping_=false;
    OwnedObsFrame pending_,spare_;
    Clock::time_point pendingTime_;
    Frame frame_;
    std::shared_ptr<ReplayTrack> track_;
    std::atomic<long long> lastInput_{0};
    std::atomic<double> inputFps_{0};
    std::atomic<std::uint64_t> drops_{0};
    uint64_t lastTimestamp_=0;long long sampleStart_=0;int sampleCount_=0;
    std::thread worker_;
};
struct TapContext {std::shared_ptr<LocalFrames> target;obs_source_t *self;};
inline std::mutex tapMutex;
inline std::map<obs_source_t*,TapContext*> taps;
inline bool setTapTarget(obs_source_t *filter,std::shared_ptr<LocalFrames> target){
    std::lock_guard<std::mutex> l(tapMutex);const auto it=taps.find(filter);
    if(it==taps.end())return false;
    std::atomic_store(&it->second->target,std::move(target));return true;
}
inline void registerLocalCameraTap(){
    obs_source_info info{};
    info.id=kTapId;info.type=OBS_SOURCE_TYPE_FILTER;
    info.output_flags=OBS_SOURCE_ASYNC_VIDEO;
    info.get_name=[](void*)->const char*{return "SoundLive - observation caméra OBS (sans effet)";};
    info.create=[](obs_data_t*,obs_source_t *self)->void*{
        auto *ctx=new TapContext{{},self};std::lock_guard<std::mutex> l(tapMutex);taps[self]=ctx;return ctx;
    };
    info.destroy=[](void *data){
        auto *ctx=static_cast<TapContext*>(data);
        {std::lock_guard<std::mutex> l(tapMutex);taps.erase(ctx->self);}delete ctx;
    };
    info.filter_video=[](void *data,obs_source_frame *f)->obs_source_frame*{
        try{if(auto t=std::atomic_load(&static_cast<TapContext*>(data)->target))t->receive(f);}catch(...){}
        return f; // NEVER consume or replace a frame used by the live scene.
    };
    obs_register_source(&info);
}

// Relay sends ONLY from the already captured OBS frames, never from a
// separate NDI receiver. Network sending is isolated from replay compression.
class CameraRelay {
public:
    CameraRelay(const NDIlib_v6 *api,const QString &name,std::shared_ptr<LocalFrames> frames)
        :api_(api),frames_(std::move(frames)){
        if(!api_||name.isEmpty())return;
        const auto utf8=relayLabel(name).toUtf8();
        NDIlib_send_create_t cfg{};cfg.p_ndi_name=utf8.constData();cfg.clock_video=false;cfg.clock_audio=false;
        send_=api_->send_create(&cfg);
        if(send_)worker_=std::thread([this]{run();});
    }
    ~CameraRelay(){stop_=true;if(worker_.joinable())worker_.join();if(send_)api_->send_destroy(send_);}
    bool running()const{return send_!=nullptr;}
    int clients()const{return clients_.load();}
private:
    void run(){
        auto last=Clock::time_point{};
        while(!stop_.load()){
            clients_=api_->send_get_no_connections(send_,0);
            auto f=frames_->snapshot();
            if((clients_.load()>0||Clock::now()-last>std::chrono::seconds(1))&&!f.image.isNull()&&f.received!=last&&Clock::now()-f.received<std::chrono::milliseconds(750)){
                NDIlib_video_frame_v2_t video{};
                video.xres=f.image.width();video.yres=f.image.height();video.FourCC=NDIlib_FourCC_video_type_BGRX;
                video.frame_rate_N=15;video.frame_rate_D=1;
                video.picture_aspect_ratio=static_cast<float>(video.xres)/video.yres;
                video.frame_format_type=NDIlib_frame_format_type_progressive;
                video.line_stride_in_bytes=f.image.bytesPerLine();
                video.p_data=const_cast<uint8_t*>(f.image.constBits());
                video.timecode=NDIlib_send_timecode_synthesize;
                api_->send_send_video_v2(send_,&video);last=f.received;
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(66));
        }
    }
    const NDIlib_v6 *api_;std::shared_ptr<LocalFrames> frames_;
    NDIlib_send_instance_t send_=nullptr;
    std::atomic<bool> stop_{false};std::atomic<int> clients_{0};std::thread worker_;
};

class LocalCamera {
public:
    explicit LocalCamera(obs_source_t *source):source_(obs_source_get_ref(source)),frames_(std::make_shared<LocalFrames>()){
        if(!source_)return;
        // Reuse a saved inert tap if OBS persisted it during a previous session.
        obs_source_enum_filters(source_,[](obs_source_t*,obs_source_t *filter,void *data){
            auto *self=static_cast<LocalCamera*>(data);
            const auto *id=obs_source_get_unversioned_id(filter);
            if(!self->filter_&&id&&QByteArray(id)==kTapId)self->filter_=obs_source_get_ref(filter);
        },this);
        if(!filter_){filter_=obs_source_create_private(kTapId,"SoundLive capture locale",nullptr);
            if(filter_)obs_source_filter_add(source_,filter_);}
        if(filter_)attached_=setTapTarget(filter_,frames_);
        // Do NOT increment showing or active counts: that would falsify tally.
        // Set the DistroAV source's behavior to keep active in OBS properties.
    }
    ~LocalCamera(){
        relay_.reset();
        if(filter_){setTapTarget(filter_,{});if(source_)obs_source_filter_remove(source_,filter_);obs_source_release(filter_);}
        frames_.reset();if(source_)obs_source_release(source_);
    }
    bool matches(obs_source_t *s)const{return source_==s;}
    bool attached()const{return attached_;}
    void attach(std::shared_ptr<ReplayTrack> t){frames_->attach(std::move(t));}
    Frame snapshot()const{return frames_->snapshot();}
    LocalFrames::Stats stats()const{return frames_->stats();}
    void relay(const NDIlib_v6 *api,const QString &name,bool enabled){
        if(!enabled){relay_.reset();return;}
        if(attached_&&!relay_)relay_=std::make_unique<CameraRelay>(api,name,frames_);
    }
    int relayClients()const{return relay_?relay_->clients():0;}
private:
    obs_source_t *source_=nullptr,*filter_=nullptr;
    bool attached_=false;
    std::shared_ptr<LocalFrames> frames_;
    std::unique_ptr<CameraRelay> relay_;
};
}
