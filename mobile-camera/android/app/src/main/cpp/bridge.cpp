#include <jni.h>
#include "sender.h"
#include <vector>
#include <mutex>
#include <cstring>
#if defined(__aarch64__)
#include <arm_neon.h>
#endif
static std::mutex lock;
static sl_sender* sender=nullptr;
extern "C" JNIEXPORT jboolean JNICALL Java_fr_soundlive_camera_MainActivity_open(JNIEnv* e,jclass,jstring name,jstring configDir){
 std::lock_guard<std::mutex> g(lock);
 if(sender) return JNI_FALSE;
 const char* n=e->GetStringUTFChars(name,nullptr); if(!n)return JNI_FALSE;
 const char* d=e->GetStringUTFChars(configDir,nullptr);
 if(!d){e->ReleaseStringUTFChars(name,n);return JNI_FALSE;}
 sender=sl_open(n,d); e->ReleaseStringUTFChars(configDir,d); e->ReleaseStringUTFChars(name,n); return sender!=nullptr;
}
extern "C" JNIEXPORT void JNICALL Java_fr_soundlive_camera_MainActivity_close(JNIEnv*,jclass){
 std::lock_guard<std::mutex> g(lock); sl_close(sender);sender=nullptr;
}
extern "C" JNIEXPORT void JNICALL Java_fr_soundlive_camera_MainActivity_mute(JNIEnv*,jclass,jboolean m){
 std::lock_guard<std::mutex> g(lock); sl_mute(sender,m);
}
extern "C" JNIEXPORT jint JNICALL Java_fr_soundlive_camera_MainActivity_connections(JNIEnv*,jclass){
 std::lock_guard<std::mutex> g(lock); return sl_connections(sender);
}
extern "C" JNIEXPORT void JNICALL Java_fr_soundlive_camera_MainActivity_video(JNIEnv* e,jclass,jobject buffer,jint w,jint h,jint stride,jint pixel,jint rotation,jint fps){
 auto* p=(uint8_t*)e->GetDirectBufferAddress(buffer);
 auto cap=e->GetDirectBufferCapacity(buffer);
 if(!p||w<1||h<1||pixel<4||stride<0||cap<(int64_t)(h-1)*stride+(int64_t)(w-1)*pixel+4)return;
 if(rotation!=0&&rotation!=90&&rotation!=180&&rotation!=270)return;
 int ow=rotation%180?h:w,oh=rotation%180?w:h;
 std::lock_guard<std::mutex> g(lock); if(!sender)return;
 static std::vector<uint8_t> out;out.resize((size_t)ow*oh*4);
 if(rotation==0 && pixel==4){
  for(int y=0;y<h;y++){
   const uint8_t* src=p+(size_t)y*stride;
   uint8_t* dst=out.data()+(size_t)y*w*4;
   int x=0;
#if defined(__aarch64__)
   for(;x+16<=w;x+=16){
    uint8x16x4_t rgba=vld4q_u8(src+x*4);
    uint8x16x4_t bgra;
    bgra.val[0]=rgba.val[2];bgra.val[1]=rgba.val[1];bgra.val[2]=rgba.val[0];bgra.val[3]=vdupq_n_u8(255);
    vst4q_u8(dst+x*4,bgra);
   }
#endif
   for(;x<w;x++){dst[4*x]=src[4*x+2];dst[4*x+1]=src[4*x+1];dst[4*x+2]=src[4*x];dst[4*x+3]=255;}
  }
 }else{
 for(int y=0;y<h;y++)for(int x=0;x<w;x++){
 int dx=x,dy=y;
 if(rotation==90){dx=h-1-y;dy=x;}
 if(rotation==180){dx=w-1-x;dy=h-1-y;}
 if(rotation==270){dx=y;dy=w-1-x;}
 auto* src=p+y*stride+x*pixel;auto* dst=&out[((size_t)dy*ow+dx)*4];
 dst[0]=src[2];dst[1]=src[1];dst[2]=src[0];dst[3]=255;
 }
 }
 sl_video(sender,out.data(),ow,oh,ow*4,fps);
}
extern "C" JNIEXPORT void JNICALL Java_fr_soundlive_camera_MainActivity_audio(JNIEnv* e,jclass,jfloatArray samples,jint n){
 if(n<1||n>e->GetArrayLength(samples))return;
 std::lock_guard<std::mutex> g(lock);if(!sender)return;
 auto* p=e->GetFloatArrayElements(samples,nullptr);if(!p)return;
 sl_audio(sender,p,n,1,48000);e->ReleaseFloatArrayElements(samples,p,JNI_ABORT);
}

extern "C" JNIEXPORT jint JNICALL Java_fr_soundlive_camera_MainActivity_tally(JNIEnv*,jclass){
 std::lock_guard<std::mutex> g(lock);return sl_tally(sender);
}
