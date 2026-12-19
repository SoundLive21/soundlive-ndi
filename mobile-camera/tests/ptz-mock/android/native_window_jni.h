#pragma once
#include <jni.h>
#include <atomic>
#include <thread>
#include <chrono>
#include <vector>
struct ANativeWindow {int w=0,h=0;std::atomic<int> draws{0},refs{0},insideLock{0},lastPixel{-1};std::atomic<bool> blocked{false};std::vector<unsigned char> data;};
struct ANativeWindow_Buffer {int width,height,stride;void* bits;};
enum {WINDOW_FORMAT_RGBA_8888=1};
inline ANativeWindow* ANativeWindow_fromSurface(JNIEnv*,jobject obj){auto* w=static_cast<ANativeWindow*>(obj);if(w)++w->refs;return w;}
inline void ANativeWindow_release(ANativeWindow* w){--w->refs;}
inline int ANativeWindow_setBuffersGeometry(ANativeWindow* w,int x,int y,int){w->w=x;w->h=y;w->data.resize(x*y*4);return 0;}
inline int ANativeWindow_lock(ANativeWindow* w,ANativeWindow_Buffer* b,void*){++w->insideLock;while(w->blocked)std::this_thread::sleep_for(std::chrono::milliseconds(2));--w->insideLock;*b={w->w,w->h,w->w,w->data.data()};return 0;}
inline int ANativeWindow_unlockAndPost(ANativeWindow* w){w->lastPixel=w->data.empty()?-1:w->data[0];++w->draws;return 0;}
