#pragma once
#include <atomic>
#include <thread>
#include <chrono>
#include <cstdint>
#include <cstring>
// Minimal mock of the declarations used by multiview.cpp, not the NDI SDK.
enum { NDIlib_FourCC_video_type_BGRX=1,NDIlib_FourCC_video_type_BGRA=2,NDIlib_FourCC_audio_type_FLTP=3,NDIlib_recv_color_format_BGRX_BGRA=4,NDIlib_recv_bandwidth_highest=5,NDIlib_recv_bandwidth_lowest=6,NDIlib_frame_type_video=7,NDIlib_frame_type_audio=8,NDIlib_frame_type_error=9 };
struct NDIlib_source_t {const char* p_ndi_name;const char* p_url_address;};
struct NDIlib_find_create_t {bool show_local_sources;const char* p_extra_ips;};
struct NDIlib_recv_create_v3_t {NDIlib_source_t source_to_connect_to;int color_format,bandwidth;bool allow_video_fields;};
struct NDIlib_video_frame_v2_t {int xres,yres,line_stride_in_bytes,FourCC,frame_rate_N,frame_rate_D;uint8_t* p_data;};
struct NDIlib_audio_frame_v3_t {int FourCC,no_channels,no_samples,channel_stride_in_bytes;uint8_t* p_data;};
struct NDIlib_recv_performance_t {int64_t video_frames;};
struct MockRecv{int bandwidth,pixel;};
inline std::atomic<int> activeReceivers{0},peakReceivers{0},lastBandwidth{0},created{0};
inline std::atomic<bool> noLow{false};
inline bool NDIlib_initialize(){return true;}
inline void* NDIlib_find_create_v2(NDIlib_find_create_t*){return reinterpret_cast<void*>(1);}
inline const NDIlib_source_t* NDIlib_find_get_current_sources(void*,uint32_t* n){static NDIlib_source_t sources[]={{"Camera","10.10.2.42"},{"Camera2","10.10.2.51"}};*n=2;return sources;}
inline void NDIlib_find_wait_for_sources(void*,int){std::this_thread::sleep_for(std::chrono::milliseconds(2));}
inline void NDIlib_find_destroy(void*){}
inline void* NDIlib_recv_create_v3(NDIlib_recv_create_v3_t* c){int n=++activeReceivers;++created;lastBandwidth=c->bandwidth;int old=peakReceivers;while(n>old&&!peakReceivers.compare_exchange_weak(old,n)){}return new MockRecv{c->bandwidth,std::strcmp(c->source_to_connect_to.p_ndi_name,"Camera")==0?42:51};}
inline int NDIlib_recv_capture_v3(void* raw,NDIlib_video_frame_v2_t* v,NDIlib_audio_frame_v3_t*,void*,int){std::this_thread::sleep_for(std::chrono::milliseconds(8));auto* r=static_cast<MockRecv*>(raw);bool high=r->bandwidth==NDIlib_recv_bandwidth_highest;if(noLow&&!high)return 0;static thread_local uint8_t bytes[64*48*4];std::memset(bytes,r->pixel,sizeof(bytes));int w=high?64:32,h=high?48:24;*v={w,h,w*4,NDIlib_FourCC_video_type_BGRA,25,1,bytes};return NDIlib_frame_type_video;}
inline void NDIlib_recv_free_audio_v3(void*,NDIlib_audio_frame_v3_t*){}
inline void NDIlib_recv_free_video_v2(void*,NDIlib_video_frame_v2_t*){}
inline void NDIlib_recv_get_performance(void*,NDIlib_recv_performance_t*,NDIlib_recv_performance_t*){}
inline void NDIlib_recv_destroy(void* r){delete static_cast<MockRecv*>(r);--activeReceivers;}
