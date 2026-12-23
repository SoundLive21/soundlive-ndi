#pragma once
#include "receiver.hpp"
#include <obs.h>
#include <algorithm>
#include <cmath>

namespace sl {
// Native program output, scaled by libobs. No NDI loopback and no scene
// changes; the callback only copies a small RGB frame on OBS's video thread.
class LocalProgram {
public:
    ~LocalProgram(){stop();}
    bool running()const{return connected_;}
    bool start(){
        if(connected_)return true;
        obs_video_info info{};
        if(!obs_get_video_info(&info)||!info.output_width||!info.output_height||!info.fps_den)return false;
        const auto scale=std::min({1.0,960.0/info.output_width,540.0/info.output_height});
        width_=std::max(2,static_cast<int>(info.output_width*scale)&~1);
        height_=std::max(2,static_cast<int>(info.output_height*scale)&~1);
        const auto divisor=std::max(1u,static_cast<unsigned>(std::ceil(double(info.fps_num)/info.fps_den/15.0)));
        fps_=double(info.fps_num)/info.fps_den/divisor;
        video_scale_info conversion{};
        conversion.format=VIDEO_FORMAT_BGRA;
        conversion.width=width_;conversion.height=height_;
        conversion.range=VIDEO_RANGE_FULL;conversion.colorspace=VIDEO_CS_DEFAULT;
        // Set all callback state before connecting; OBS may immediately deliver.
        connected_=true;
        obs_add_raw_video_callback2(&conversion,divisor,&LocalProgram::onFrame,this);
        return true;
    }
    void stop(){
        if(connected_){
            obs_remove_raw_video_callback(&LocalProgram::onFrame,this);
            connected_=false;
        }
        std::lock_guard<std::mutex> lock(mutex_);
        frame_=Frame{};
    }
    Frame snapshot()const{
        std::lock_guard<std::mutex> lock(mutex_);return frame_;
    }
private:
    static void onFrame(void *param,video_data *data){
        auto *self=static_cast<LocalProgram *>(param);
        if(!data||!data->data[0]||data->linesize[0]<static_cast<unsigned>(self->width_*4))return;
        const QImage view(data->data[0],self->width_,self->height_,data->linesize[0],QImage::Format_RGB32);
        Frame next;next.image=view.copy();
        if(next.image.isNull())return;
        next.received=Clock::now();next.width=self->width_;next.height=self->height_;next.fps=self->fps_;
        std::lock_guard<std::mutex> lock(self->mutex_);self->frame_=std::move(next);
    }
    bool connected_=false;
    int width_=0,height_=0;double fps_=0;
    mutable std::mutex mutex_;Frame frame_;
};
}
