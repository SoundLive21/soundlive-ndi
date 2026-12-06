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
extern "C" JNIEXPORT jstring JNICALL Java_fr_soundlive_camera_MainActivity_sourceName(JNIEnv* e,jclass){
 std::lock_guard<std::mutex> g(lock);const char* n=sl_source_name(sender);return n?e->NewStringUTF(n):nullptr;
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
// CameraX YUV_420_888: honor each plane's row/pixel stride and rotate luma/chroma
// together. Output limited-range packed 4:2:2 (UYVY), without an RGB conversion.
extern "C" JNIEXPORT jboolean JNICALL Java_fr_soundlive_camera_MainActivity_videoYuv(JNIEnv* e,jclass,jobject yb,jobject ub,jobject vb,jint w,jint h,jint yr,jint ur,jint vr,jint yp,jint up,jint vp,jint rotation,jint fps){
 if(w<2||h<2||w>8192||h>8192||(w&1)||(h&1))return JNI_FALSE;
 if(rotation!=0&&rotation!=90&&rotation!=180&&rotation!=270)return JNI_FALSE;
 auto* y=(const uint8_t*)e->GetDirectBufferAddress(yb);
 auto* u=(const uint8_t*)e->GetDirectBufferAddress(ub);
 auto* v=(const uint8_t*)e->GetDirectBufferAddress(vb);
 auto valid=[&](jobject b,int width,int height,int row,int pixel){
    return row>0&&pixel>0&&e->GetDirectBufferCapacity(b)>=(int64_t)(height-1)*row+(int64_t)(width-1)*pixel+1;
 };
 if(!y||!u||!v||!valid(yb,w,h,yr,yp)||!valid(ub,w/2,h/2,ur,up)||!valid(vb,w/2,h/2,vr,vp))return JNI_FALSE;
 int ow=rotation%180?h:w,oh=rotation%180?w:h;
 std::lock_guard<std::mutex> g(lock);if(!sender)return JNI_FALSE;
 static std::vector<uint8_t> packed;
 try{packed.resize((size_t)ow*oh*2);}catch(...){return JNI_FALSE;}
 auto coordinate=[&](int dx,int dy,int& sx,int& sy){
    switch(rotation){case 90:sx=dy;sy=h-1-dx;break;case 180:sx=w-1-dx;sy=h-1-dy;break;case 270:sx=w-1-dy;sy=dx;break;default:sx=dx;sy=dy;}
 };
 for(int dy=0;dy<oh;++dy){
    auto* out=packed.data()+(size_t)dy*ow*2;
    if(rotation==0 && yp==1){
      int dx=0;
#if defined(__aarch64__)
      if(up==1&&vp==1){
       for(;dx+16<=ow;dx+=16){
        uint8x8x4_t p;
        auto yy=vld2_u8(y+(size_t)dy*yr+dx);
        p.val[0]=vld1_u8(u+(size_t)(dy/2)*ur+dx/2);p.val[1]=yy.val[0];
        p.val[2]=vld1_u8(v+(size_t)(dy/2)*vr+dx/2);p.val[3]=yy.val[1];
        vst4_u8(out+2*dx,p);
       }
      }
#endif
      for(;dx<ow;dx+=2){out[2*dx]=u[(size_t)(dy/2)*ur+(dx/2)*up];out[2*dx+1]=y[(size_t)dy*yr+dx];out[2*dx+2]=v[(size_t)(dy/2)*vr+(dx/2)*vp];out[2*dx+3]=y[(size_t)dy*yr+dx+1];}
    }else{
      for(int dx=0;dx<ow;dx+=2){int ax,ay,bx,by;coordinate(dx,dy,ax,ay);coordinate(dx+1,dy,bx,by);
        out[2*dx]=(u[(size_t)(ay/2)*ur+(ax/2)*up]+u[(size_t)(by/2)*ur+(bx/2)*up]+1)/2;
        out[2*dx+1]=y[(size_t)ay*yr+ax*yp];
        out[2*dx+2]=(v[(size_t)(ay/2)*vr+(ax/2)*vp]+v[(size_t)(by/2)*vr+(bx/2)*vp]+1)/2;
        out[2*dx+3]=y[(size_t)by*yr+bx*yp];
      }
    }
 }
 return sl_video_uyvy(sender,packed.data(),ow,oh,ow*2,fps)?JNI_TRUE:JNI_FALSE;
}
extern "C" JNIEXPORT void JNICALL Java_fr_soundlive_camera_MainActivity_audio(JNIEnv* e,jclass,jfloatArray samples,jint n){
 if(n<1||n>e->GetArrayLength(samples))return;
 std::lock_guard<std::mutex> g(lock);if(!sender)return;
 auto* p=e->GetFloatArrayElements(samples,nullptr);if(!p)return;
 sl_audio(sender,p,n,1,48000);e->ReleaseFloatArrayElements(samples,p,JNI_ABORT);
}

extern "C" JNIEXPORT void JNICALL Java_fr_soundlive_camera_MainActivity_imageControls(JNIEnv*,jclass,jfloat brightness,jfloat contrast,jfloat saturation,jfloat gamma,jboolean histogram){
 std::lock_guard<std::mutex> g(lock);sl_image_controls(sender,brightness,contrast,saturation,gamma,histogram?1:0);
}
extern "C" JNIEXPORT jintArray JNICALL Java_fr_soundlive_camera_MainActivity_histogram(JNIEnv* e,jclass){
 std::lock_guard<std::mutex> g(lock);uint32_t bins[64]{};if(!sl_histogram(sender,bins,64))return nullptr;
 jint data[64];for(int i=0;i<64;i++)data[i]=static_cast<jint>(bins[i]);jintArray out=e->NewIntArray(64);if(out)e->SetIntArrayRegion(out,0,64,data);return out;
}
extern "C" JNIEXPORT jint JNICALL Java_fr_soundlive_camera_MainActivity_tally(JNIEnv*,jclass){
 std::lock_guard<std::mutex> g(lock);return sl_tally(sender);
}
