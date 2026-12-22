#pragma once
#include <atomic>
#include <algorithm>
#include <cassert>
#include <chrono>
#include <cstdint>
#include <thread>
#include <vector>
// Test double only: not the NDI SDK.
struct NDIlib_source_t {const char* p_ndi_name;};
struct NDIlib_send_create_t {const char* p_ndi_name;bool clock_video,clock_audio;};
struct NDIlib_video_frame_v2_t {int xres,yres,FourCC,frame_rate_N,frame_rate_D;float picture_aspect_ratio;int frame_format_type;int64_t timecode;uint8_t* p_data;int line_stride_in_bytes;};
struct NDIlib_audio_frame_v2_t {int sample_rate,no_channels,no_samples;int64_t timecode;float* p_data;int channel_stride_in_bytes;};
struct NDIlib_tally_t {bool on_program,on_preview;};
struct MockSender{NDIlib_source_t source{"Mock"};const uint8_t* previous=nullptr;std::vector<uint8_t> expected;};
using NDIlib_send_instance_t=MockSender*;
enum{NDIlib_FourCC_video_type_UYVY,NDIlib_FourCC_video_type_BGRA,NDIlib_frame_format_type_progressive};
inline constexpr int64_t NDIlib_send_timecode_synthesize=INT64_MAX;
inline std::atomic<bool> blockSend{false},entered{false},preview{false};
inline std::atomic<int> asyncCalls{0},syncCalls{0},lastPixel{-1},flushes{0};
inline bool NDIlib_initialize(){return true;}
inline void NDIlib_destroy(){}
inline NDIlib_send_instance_t NDIlib_send_create(NDIlib_send_create_t*){return new MockSender;}
inline const NDIlib_source_t* NDIlib_send_get_source_name(NDIlib_send_instance_t s){return &s->source;}
inline void NDIlib_send_destroy(NDIlib_send_instance_t s){assert(!s->previous);delete s;}
inline void NDIlib_send_send_video_v2(NDIlib_send_instance_t,const NDIlib_video_frame_v2_t* f){entered=true;while(blockSend)std::this_thread::sleep_for(std::chrono::milliseconds(2));entered=false;++syncCalls;lastPixel=f->p_data[0];}
#ifndef SL_NDI_MOCK_NO_ASYNC
inline void NDIlib_send_send_video_async_v2(NDIlib_send_instance_t s,const NDIlib_video_frame_v2_t* f){
 if(s->previous){assert(std::equal(s->expected.begin(),s->expected.end(),s->previous));}
 entered=true;while(blockSend)std::this_thread::sleep_for(std::chrono::milliseconds(2));entered=false;
 if(s->previous){assert(std::equal(s->expected.begin(),s->expected.end(),s->previous));}
 if(!f){++flushes;s->previous=nullptr;s->expected.clear();return;}
 ++asyncCalls;lastPixel=f->p_data[0];s->previous=f->p_data;s->expected.assign(f->p_data,f->p_data+f->line_stride_in_bytes*f->yres);
}
#endif
inline std::atomic<int> audioCalls{0},audioChannels{0},audioRate{0},audioFrames{0};
inline void NDIlib_send_send_audio_v2(NDIlib_send_instance_t,const NDIlib_audio_frame_v2_t* f){
 audioChannels=f->no_channels;audioRate=f->sample_rate;audioFrames=f->no_samples;++audioCalls;
}
inline int NDIlib_send_get_no_connections(NDIlib_send_instance_t,int){return preview?3:2;}
inline bool NDIlib_send_get_tally(NDIlib_send_instance_t,NDIlib_tally_t* t,int){t->on_preview=preview;t->on_program=false;return true;}
