#pragma once
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
typedef struct sl_sender sl_sender;
sl_sender* sl_open(const char* name, const char* config_dir);
const char* sl_source_name(sl_sender* sender);
void sl_close(sl_sender* sender);
void sl_mute(sl_sender* sender, int muted);
int sl_video(sl_sender* sender, const uint8_t* bgra, int width, int height, int stride, int fps);
int sl_video_uyvy(sl_sender* sender, const uint8_t* uyvy, int width, int height, int stride, int fps);
int sl_audio(sl_sender* sender, const float* interleaved, int frames, int channels, int rate);
int sl_connections(sl_sender* sender);
// bit 0 = preview, bit 1 = program
int sl_tally(sl_sender* sender);
#ifdef __cplusplus
}
#endif
