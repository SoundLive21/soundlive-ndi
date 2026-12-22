#pragma once
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
typedef struct sl_queued_sender sl_queued_sender;
sl_queued_sender* sl_queued_open(const char* name,const char* config_dir);
void sl_queued_close(sl_queued_sender* sender);
const char* sl_queued_name(sl_queued_sender* sender);
int sl_queued_video(sl_queued_sender* sender,const uint8_t* data,int w,int h,int stride,int fps,int uyvy);
void sl_queued_audio(sl_queued_sender* sender,const float* pcm,int frames,int channels,int rate);
void sl_queued_mute(sl_queued_sender* sender,int muted);
void sl_queued_image_controls(sl_queued_sender* sender,float b,float c,float s,float g,int histogram);
int sl_queued_histogram(sl_queued_sender* sender,uint32_t* bins,int count);
int sl_queued_connections(sl_queued_sender* sender);
int sl_queued_tally(sl_queued_sender* sender);
// Same eight metrics as the Android JNI transmissionStats().
int sl_queued_stats(sl_queued_sender* sender,int64_t* values,int count);
#ifdef __cplusplus
}
#endif
