#include <jni.h>
#include <android/native_window_jni.h>
#include <android/native_window.h>
#include <Processing.NDI.Lib.h>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <memory>
#include <string>
#include <vector>
#if defined(__ARM_NEON) || defined(__aarch64__)
#include <arm_neon.h>
#endif

struct Receiver {
    NDIlib_recv_instance_t ndi = nullptr;
    ANativeWindow* window = nullptr;
    int width=0, height=0, rateN=0, rateD=1;
    int geometryW=0, geometryH=0, received=0, rendered=0, dropped=0;
    std::vector<jshort> audio;
    ~Receiver() {
        if (ndi) NDIlib_recv_destroy(ndi);
        if (window) ANativeWindow_release(window);
    }
};
static Receiver* receiver(jlong p) { return reinterpret_cast<Receiver*>(p); }
static NDIlib_find_instance_t finder(jlong p) { return reinterpret_cast<NDIlib_find_instance_t>(p); }

static bool render(Receiver& r, const NDIlib_video_frame_v2_t& f) {
    if (!r.window || !f.p_data || f.xres<=0 || f.yres<=0 ||
        f.xres>4096 || f.yres>2160 || f.line_stride_in_bytes<f.xres*4 ||
        (f.FourCC!=NDIlib_FourCC_type_BGRX && f.FourCC!=NDIlib_FourCC_type_BGRA)) return false;
    if (r.geometryW!=f.xres || r.geometryH!=f.yres) {
        if (ANativeWindow_setBuffersGeometry(r.window,f.xres,f.yres,WINDOW_FORMAT_RGBA_8888)!=0) return false;
        r.geometryW=f.xres; r.geometryH=f.yres;
    }
    ANativeWindow_Buffer dst{};
    if (ANativeWindow_lock(r.window,&dst,nullptr)!=0) return false;
    bool ok=dst.bits && dst.width>=f.xres && dst.height>=f.yres && dst.stride>=f.xres
        && dst.format==WINDOW_FORMAT_RGBA_8888;
    if (ok) {
        for (int y=0;y<f.yres;y++) {
            const uint8_t* src=f.p_data+static_cast<size_t>(y)*f.line_stride_in_bytes;
            auto* out=static_cast<uint8_t*>(dst.bits)+static_cast<size_t>(y)*dst.stride*4;
            int x=0;
#if defined(__ARM_NEON) || defined(__aarch64__)
            for (;x+16<=f.xres;x+=16) {
                uint8x16x4_t px=vld4q_u8(src+x*4);
                std::swap(px.val[0],px.val[2]);
                px.val[3]=vdupq_n_u8(255);
                vst4q_u8(out+x*4,px);
            }
#endif
            for (;x<f.xres;x++) {
                out[4*x]=src[4*x+2]; out[4*x+1]=src[4*x+1];
                out[4*x+2]=src[4*x]; out[4*x+3]=255;
            }
        }
    }
    return ANativeWindow_unlockAndPost(r.window)==0 && ok;
}

extern "C" JNIEXPORT jlong JNICALL Java_fr_soundlive_tv_MainActivity_nativeFinder(JNIEnv* e,jclass,jstring ips) {
    if (!NDIlib_initialize()) return 0;
    const char* extra=ips?e->GetStringUTFChars(ips,nullptr):nullptr;
    NDIlib_find_create_t cfg{};
    cfg.show_local_sources=true;
    cfg.p_extra_ips=extra&&*extra?extra:nullptr;
    auto f=NDIlib_find_create_v2(&cfg);
    if (extra) e->ReleaseStringUTFChars(ips,extra);
    if (!f) NDIlib_destroy();
    return reinterpret_cast<jlong>(f);
}
extern "C" JNIEXPORT void JNICALL Java_fr_soundlive_tv_MainActivity_nativeCloseFinder(JNIEnv*,jclass,jlong p) {
    if(p){NDIlib_find_destroy(finder(p));NDIlib_destroy();}
}
extern "C" JNIEXPORT jobjectArray JNICALL Java_fr_soundlive_tv_MainActivity_nativeSources(JNIEnv* e,jclass,jlong p) {
    uint32_t count=0;
    const auto* list=NDIlib_find_get_current_sources(finder(p),&count);
    count=std::min(count,static_cast<uint32_t>(256));
    jclass cls=e->FindClass("java/lang/String");
    if (!cls) return nullptr;
    auto result=e->NewObjectArray(static_cast<jsize>(count),cls,nullptr);
    if(!result) return nullptr;
    for(uint32_t i=0;i<count;i++){
        auto name=e->NewStringUTF(list[i].p_ndi_name?list[i].p_ndi_name:"");
        e->SetObjectArrayElement(result,i,name);
        e->DeleteLocalRef(name);
        if(e->ExceptionCheck())break;
    }
    return result;
}
extern "C" JNIEXPORT jlong JNICALL Java_fr_soundlive_tv_MainActivity_nativeOpen(JNIEnv* e,jclass,jlong find,jstring source,jboolean low,jobject surface) {
    if(!find||!source||!surface)return 0;
    const char* name=e->GetStringUTFChars(source,nullptr);
    if(!name)return 0;
    uint32_t count=0;
    const auto* list=NDIlib_find_get_current_sources(finder(find),&count);
    NDIlib_recv_create_v3_t cfg{};
    bool found=false;
    for(uint32_t i=0;i<count;i++){
        if(list[i].p_ndi_name && std::strcmp(list[i].p_ndi_name,name)==0){
            cfg.source_to_connect_to=list[i];found=true;break;
        }
    }
    std::unique_ptr<Receiver> r(new Receiver());
    if(found){
        cfg.color_format=NDIlib_recv_color_format_BGRX_BGRA;
        cfg.bandwidth=low?NDIlib_recv_bandwidth_lowest:NDIlib_recv_bandwidth_highest;
        cfg.allow_video_fields=false;
        cfg.p_ndi_recv_name="SoundLive TV";
        r->window=ANativeWindow_fromSurface(e,surface);
        if(r->window)r->ndi=NDIlib_recv_create_v3(&cfg);
    }
    e->ReleaseStringUTFChars(source,name);
    if(!r->ndi)return 0;
    return reinterpret_cast<jlong>(r.release());
}
extern "C" JNIEXPORT void JNICALL Java_fr_soundlive_tv_MainActivity_nativeClose(JNIEnv*,jclass,jlong p){delete receiver(p);}

extern "C" JNIEXPORT jint JNICALL Java_fr_soundlive_tv_MainActivity_nativePump(JNIEnv* e,jobject activity,jlong p) {
    auto* r=receiver(p);
    if(!r)return 0;
    NDIlib_video_frame_v2_t video{};
    NDIlib_audio_frame_v2_t audio{};
    auto type=NDIlib_recv_capture_v2(r->ndi,&video,&audio,nullptr,50);
    if(type==NDIlib_frame_type_error)return -1;
    if(type==NDIlib_frame_type_video){
        r->received++;
        r->width=video.xres;r->height=video.yres;r->rateN=video.frame_rate_N;r->rateD=video.frame_rate_D;
        const bool ok=render(*r,video);
        if(ok)r->rendered++;else r->dropped++;
        NDIlib_recv_free_video_v2(r->ndi,&video);
        return ok?1:2;
    }
    if(type==NDIlib_frame_type_audio){
        const int channels=std::min(audio.no_channels,2);
        if(audio.p_data && channels>=1 && audio.no_samples>0 && audio.no_samples<=8192 &&
           audio.sample_rate>=8000 && audio.sample_rate<=192000 &&
           audio.channel_stride_in_bytes>=audio.no_samples*static_cast<int>(sizeof(float))){
            const int count=channels*audio.no_samples;
            r->audio.resize(count);
            for(int i=0;i<audio.no_samples;i++)for(int c=0;c<channels;c++){
                const auto* plane=reinterpret_cast<const float*>(reinterpret_cast<const uint8_t*>(audio.p_data)+static_cast<size_t>(c)*audio.channel_stride_in_bytes);
                float v=plane[i];
                if(!std::isfinite(v))v=0;
                r->audio[i*channels+c]=static_cast<jshort>(std::lrint(std::clamp(v,-1.0f,1.0f)*32767.0f));
            }
            auto samples=e->NewShortArray(count);
            if(samples){
                e->SetShortArrayRegion(samples,0,count,r->audio.data());
                jclass cls=e->GetObjectClass(activity);
                jmethodID method=e->GetMethodID(cls,"onPcm","([SII)V");
                if(method && !e->ExceptionCheck())e->CallVoidMethod(activity,method,samples,audio.sample_rate,channels);
                e->DeleteLocalRef(cls);
                e->DeleteLocalRef(samples);
            }
        }
        NDIlib_recv_free_audio_v2(r->ndi,&audio);
    }
    return 0;
}
extern "C" JNIEXPORT jintArray JNICALL Java_fr_soundlive_tv_MainActivity_nativeStats(JNIEnv* e,jclass,jlong p) {
    auto* r=receiver(p);
    if(!r)return nullptr;
    jint stats[]={r->width,r->height,r->rateN,r->rateD,r->received,r->rendered,r->dropped,NDIlib_recv_get_no_connections(r->ndi)};
    auto a=e->NewIntArray(8);
    if(a)e->SetIntArrayRegion(a,0,8,stats);
    return a;
}
