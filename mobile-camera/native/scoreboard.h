#pragma once
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
// SoundLive VISCA private scoreboard protocol v1. Config: version, enabled,
// orientation (0 any, 1 portrait, 2 landscape), then four 17-byte zones:
// x,y,width,height (3 nibbles each, 0..1000), digits (0 disabled), threshold
// (2 nibbles), channel (0 luma, 1 red, 2 green, 3 blue, 4 auto contrast/polarity), flags (bit 0 invert, bits 1–2 engine: 0 auto, 1 seven-segment, 2 classic font).
// Former configurations with flags 0/1 retain automatic recognition.
// Version 2 extends the same 71-byte prefix with five geometry blocks:
 // one board and four optional zone quadrilaterals, 25 bytes each (enabled,
 // TL/TR/BR/BL coordinates, two 3-nibble values per corner, normalized 0..1000).
 // Board corners refer to the raw oriented image; zone corners refer to the
 // board plane (or raw image when board correction is disabled).
// V3 appends six 17-byte exclusion zones, then six 25-byte quadrilaterals.
// First four diagnostic values in each group retain their V1/V2 offsets.
enum { SL_SCORE_CONFIG_SIZE = 71, SL_SCORE_CONFIG_V2_SIZE = 196, SL_SCORE_CONFIG_V3_SIZE = 448, SL_SCORE_COUNT = 10, SL_SCORE_DIAGNOSTIC_SIZE = 35 };
int sl_score_configure(const uint8_t* config, int size);
int sl_score_config(uint8_t* config, int size);
int sl_score_enabled(void);
enum { SL_SCORE_DISABLED=0, SL_SCORE_ACTIVE=1, SL_SCORE_SEARCHING=2, SL_SCORE_MISSING=3 };
// Lock-free status and target minimum interval between queued OCR frames.
int sl_score_activity(void);
int sl_score_interval_ms(void);
void sl_score_values(int32_t* values, int count);
void sl_score_clear(void);
// Frames processed, oriented width/height, rotation, status (0 no frame,
// 1 processed, 2 orientation mismatch), 4 candidates, 4 thresholds, 4 modes
// (0 unset, 1 manual, 2 colour contrast, 3 automatic luminance/channel,
// 4 common font bright, 5 common font dark,
// -1 zone too small). Diagnostic only, never used for overlay values.
void sl_score_diagnostics(int32_t* values, int count);
// Read-only diagnostic snapshot of one configured zone, in the channel
// actually used by the decoder. Fields 13/14 contain effective channel
// (0 luma, 1–3 RGB, 4–6 RGB color contrast) and polarity (0 bright, 1 dark).
// Fixed 32x24 raster, in-memory only.
enum { SL_SCORE_PREVIEW_W = 32, SL_SCORE_PREVIEW_H = 24, SL_SCORE_PREVIEW_SIZE = 768, SL_SCORE_PREVIEW_INFO = 15 };
int sl_score_preview(int slot, int32_t* info, int info_count, uint8_t* pixels, int pixel_count);

// Full-detail diagnostic, limited to the actual zone size and these bounds.
// First 15 fields match the legacy snapshot; then width, height, transfer token.
// Pages belong to one frozen snapshot and contain raw 8-bit channel samples.
enum { SL_SCORE_DETAIL_MAX_W = 256, SL_SCORE_DETAIL_MAX_H = 160, SL_SCORE_DETAIL_MAX_PIXELS = 40960, SL_SCORE_DETAIL_INFO = 18, SL_SCORE_DETAIL_PAGE = 1024 };
int sl_score_preview_detail(int slot, int32_t* info, int info_count);
int sl_score_preview_detail_page(int32_t token, int offset, uint8_t* pixels, int count);

// 0=RGBA, 1=BGRA, 2=UYVY, 3=YUV420 planar (Android).
// Coordinates refer to the displayed, rotated full NDI frame.
void sl_score_frame(const uint8_t* p, const uint8_t* u, const uint8_t* v,
    int width, int height, int row, int pixel, int urow, int upixel,
    int vrow, int vpixel, int format, int rotation);
// Mobile capture path: copy at most one frame per adaptive interval (90–500 ms) for a low-priority
// OCR worker. Never wait for the worker; drop OCR frames under load.
// Returns 1 if accepted. Caller can release its camera buffer immediately.
int sl_score_enqueue_frame(const uint8_t* p, const uint8_t* u, const uint8_t* v,
    int width, int height, int row, int pixel, int urow, int upixel,
    int vrow, int vpixel, int format, int rotation);
#ifdef __cplusplus
}
#endif
