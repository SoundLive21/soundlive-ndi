#include "relay_match.hpp"
#include <jni.h>
#include <android/native_window_jni.h>
#include <Processing.NDI.Lib.h>
#include <atomic>
#include <array>
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <cmath>
#include <mutex>
#include <condition_variable>
#include <memory>
#include <map>
#include <vector>
#include <utility>
#include <tuple>
#include <string>
#include <thread>

namespace {
std::once_flag ndiOnce;
bool ndiReady=false;
using Clock=std::chrono::steady_clock;
struct Receiver;
// Each window has its own rendering policy. It does not own an NDI decoder.
struct Target {
 ANativeWindow* window;
 const bool high;
 std::atomic<bool> active{true},histogramEnabled{false};
 std::atomic<int> previewFps{8};
 std::atomic<uint64_t> viewport{0};
 struct Frame { int w=0,h=0; uint64_t epoch=0; std::vector<uint8_t> pixels; };
 std::mutex pendingMutex;
 std::condition_variable pendingChanged;
 Frame pending;
 bool ready=false;
 const Receiver* owner=nullptr;
 uint64_t bindingEpoch=0;
 std::atomic<int64_t> postedAt{0};
 std::atomic<bool> renderFailed{false};
 int bufferW=0,bufferH=0;
 Clock::time_point lastSubmit{};
 Target(ANativeWindow* w,bool h):window(w),high(h){}
 ~Target(){ANativeWindow_release(window);}
 void start(const std::shared_ptr<Target>& self){
  // The renderer owns its surface until it exits; detaching a surface must
  // never join an Android buffer operation on the UI or NDI receive thread.
  std::thread([self]{self->render();}).detach();
 }
 void stop(){
  active.store(false);
  {std::lock_guard<std::mutex> g(pendingMutex);ready=false;}
  pendingChanged.notify_one();
 }
 void bind(const Receiver* source){
  std::lock_guard<std::mutex> g(pendingMutex);
  owner=source;++bindingEpoch;ready=false;lastSubmit={};postedAt=0;renderFailed=false;
 }
 void submit(const Receiver* source,const NDIlib_video_frame_v2_t& f,Clock::time_point now);
 void render();
 bool post(const Frame& f);
};
struct Receiver {
 std::string ip,name;
 const bool requestedHigh;
 std::atomic<bool> stop{false},usingHigh{false};
 std::atomic<int> state{0};
 // 0=discovering, 1=waiting for frames, 2=video, 3=unsupported video.
 std::atomic<int> phase{0};
 std::atomic<uint64_t> dimensions{0};
 std::mutex targetsMutex;
 std::vector<std::shared_ptr<Target>> targets;
 void attach(const std::shared_ptr<Target>& target){
  std::lock_guard<std::mutex> g(targetsMutex);
  targets.push_back(target);
  target->bind(this);
 }
 void detach(const std::shared_ptr<Target>& target){
  std::lock_guard<std::mutex> g(targetsMutex);
  targets.erase(std::remove(targets.begin(),targets.end(),target),targets.end());
 }
 void snapshot(std::vector<std::shared_ptr<Target>>& out){
  std::lock_guard<std::mutex> g(targetsMutex);out=targets;
 }
 int targetCount(){std::lock_guard<std::mutex> g(targetsMutex);return int(targets.size());}
 std::atomic<int> fpsMilli{0},nominalMilli{0};
 std::atomic<uint64_t> decodedBps{0},dropped{0};
 std::atomic<int> leftMilli{0},rightMilli{0};
 std::atomic<int64_t> audioAt{0},frameAt{0};
 std::atomic<bool> staticImage{false};
 std::mutex histogramMutex;
 std::array<jint,64> histogramBins{};
 bool histogramValid=false;
 void measureHistogram(const NDIlib_video_frame_v2_t& f){
  if(!f.p_data||f.xres<=0||f.yres<=0||f.line_stride_in_bytes<f.xres*4||(f.FourCC!=NDIlib_FourCC_video_type_BGRX&&f.FourCC!=NDIlib_FourCC_video_type_BGRA))return;
  std::array<jint,64> bins{};
  for(int y=0;y<f.yres;y+=std::max(1,f.yres/90)){const auto* row=f.p_data+size_t(y)*f.line_stride_in_bytes;for(int x=0;x<f.xres;x+=std::max(1,f.xres/160)){const auto* p=row+x*4;int luma=(19*p[0]+183*p[1]+54*p[2])>>8;++bins[luma>>2];}}
  std::lock_guard<std::mutex> lock(histogramMutex);histogramBins=bins;histogramValid=true;
 }
 static int64_t millis(){return std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now().time_since_epoch()).count();}
 void measureAudio(const NDIlib_audio_frame_v3_t& a){
  if(!a.p_data||a.FourCC!=NDIlib_FourCC_audio_type_FLTP||a.no_channels<1||a.no_samples<1||a.channel_stride_in_bytes<a.no_samples*int(sizeof(float)))return;
  float peaks[2]={0,0};
  for(int ch=0;ch<2;ch++){
   const auto* samples=reinterpret_cast<const float*>(a.p_data+size_t(std::min(ch,a.no_channels-1))*a.channel_stride_in_bytes);
   for(int i=0;i<a.no_samples;i++)if(std::isfinite(samples[i]))peaks[ch]=std::max(peaks[ch],std::abs(samples[i]));
  }
  leftMilli=int(std::min(1.0f,peaks[0])*1000);rightMilli=int(std::min(1.0f,peaks[1])*1000);audioAt=millis();
 }
 std::thread worker;
 Receiver(std::string a,std::string n,bool high):ip(std::move(a)),name(std::move(n)),requestedHigh(high),usingHigh(high){}
 ~Receiver(){stop=true;if(worker.joinable())worker.join();}
 void run(){
  NDIlib_find_create_t fc{};fc.show_local_sources=true;fc.p_extra_ips=ip.c_str();
  auto finder=NDIlib_find_create_v2(&fc);
  if(!finder){state=-1;return;}
  bool lowUnavailable=false;
  while(!stop){
   phase=0;
   uint32_t count=0;const auto* sources=NDIlib_find_get_current_sources(finder,&count);
   const NDIlib_source_t* chosen=nullptr;unsigned matches=0;int bestMatch=0;
   for(uint32_t i=0;sources&&i<count;i++){
    const auto& s=sources[i];std::string url=s.p_url_address?s.p_url_address:"";
    bool sameIp=url==ip||url.rfind(ip+":",0)==0||url.rfind("ndi://"+ip+":",0)==0||url.rfind("ndi://"+ip+"/",0)==0;
    int match=sameIp&&s.p_ndi_name?sl::relayMatch(s.p_ndi_name,name):0;
    if(match>bestMatch){bestMatch=match;chosen=&s;matches=1;}
    else if(match!=0&&match==bestMatch){chosen=&s;++matches;}
   }
   if(matches!=1){state=matches>1?-2:0;NDIlib_find_wait_for_sources(finder,250);continue;}
   // The receive bandwidth is a session setting, never a consequence of selection.
   const bool high=requestedHigh||lowUnavailable;
   usingHigh=high;
   NDIlib_recv_create_v3_t rc{};rc.source_to_connect_to=*chosen;
   rc.color_format=NDIlib_recv_color_format_BGRX_BGRA;rc.bandwidth=high?NDIlib_recv_bandwidth_highest:NDIlib_recv_bandwidth_lowest;rc.allow_video_fields=false;
   auto recv=NDIlib_recv_create_v3(&rc);
   if(!recv){state=-1;NDIlib_find_wait_for_sources(finder,250);continue;}
   phase=1;
   auto last=Clock::now(),sampleStart=Clock::now();
   bool gotVideo=false;
   std::vector<std::shared_ptr<Target>> currentTargets;
   uint64_t frames=0,bytes=0,lastHash=0;bool haveHash=false;auto changed=Clock::now(),lastHashCheck=Clock::time_point{};
   audioAt=0;frameAt=0;staticImage=false;
   fpsMilli=0;nominalMilli=0;decodedBps=0;dropped=0;
   while(!stop){
    NDIlib_video_frame_v2_t video{};
    NDIlib_audio_frame_v3_t audio{};
    auto type=NDIlib_recv_capture_v3(recv,&video,&audio,nullptr,100);
    if(type==NDIlib_frame_type_audio){measureAudio(audio);NDIlib_recv_free_audio_v3(recv,&audio);}
    auto now=Clock::now();
    if(type==NDIlib_frame_type_video){
     last=now;
     if(!video.p_data||video.xres<=0||video.yres<=0||video.xres>8192||video.yres>8192||video.line_stride_in_bytes<video.xres*4||(video.FourCC!=NDIlib_FourCC_video_type_BGRX&&video.FourCC!=NDIlib_FourCC_video_type_BGRA)){
      phase=3;state=0;NDIlib_recv_free_video_v2(recv,&video);
      if(!high&&!gotVideo&&now-sampleStart>std::chrono::seconds(5))break;
      continue;
     }
     gotVideo=true;phase=2;state=1;frameAt=millis();
     if(video.xres>0&&video.yres>0)dimensions.store((uint64_t(uint32_t(video.xres))<<32)|uint32_t(video.yres));
     snapshot(currentTargets);
     if(now-lastHashCheck>=std::chrono::milliseconds(500)&&video.p_data&&video.xres>0&&video.yres>0&&video.line_stride_in_bytes>=video.xres*4&&(video.FourCC==NDIlib_FourCC_video_type_BGRX||video.FourCC==NDIlib_FourCC_video_type_BGRA)){
      uint64_t hash=1469598103934665603ULL;
      for(int y=0;y<16;y++)for(int x=0;x<16;x++){const auto* p=video.p_data+size_t(y)*video.yres/16*video.line_stride_in_bytes+size_t(x)*video.xres/16*4;for(int k=0;k<3;k++){hash^=p[k];hash*=1099511628211ULL;}}
      if(!haveHash||hash!=lastHash){changed=now;lastHash=hash;haveHash=true;}
      staticImage=now-changed>=std::chrono::seconds(8);
      if(std::any_of(currentTargets.begin(),currentTargets.end(),[](const auto& t){return t->active.load()&&t->histogramEnabled.load();}))measureHistogram(video);
      lastHashCheck=now;
     }
     ++frames;if(video.line_stride_in_bytes>0&&video.yres>0)bytes+=uint64_t(video.line_stride_in_bytes)*uint64_t(video.yres);
     if(video.frame_rate_D>0)nominalMilli=int(1000.0*video.frame_rate_N/video.frame_rate_D);
     const double seconds=std::chrono::duration<double>(now-sampleStart).count();
     if(seconds>=1.0){fpsMilli=int(frames*1000.0/seconds);decodedBps=uint64_t(bytes*8.0/seconds);NDIlib_recv_performance_t total{},lost{};NDIlib_recv_get_performance(recv,&total,&lost);dropped=uint64_t(std::max<int64_t>(0,lost.video_frames));frames=0;bytes=0;sampleStart=now;}
     for(const auto& t:currentTargets)t->submit(this,video,now);
     currentTargets.clear();
     NDIlib_recv_free_video_v2(recv,&video);
    }
    // Give the SDK time to recover a disconnected sender itself. Only a
    // startup without a usable LOW frame triggers the one-time HD fallback.
    if(type==NDIlib_frame_type_error||(!high&&!gotVideo&&now-sampleStart>std::chrono::seconds(5))||now-last>std::chrono::seconds(15))break;
   }
   NDIlib_recv_destroy(recv);state=0;audioAt=0;frameAt=0;staticImage=false;
   // Some senders do not provide a usable LOW stream. Retry in HD, never
   // open both bandwidths simultaneously. Keep the successful fallback.
   if(!stop&&!high&&!gotVideo)lowUnavailable=true;
   if(!stop)NDIlib_find_wait_for_sources(finder,250);
  }
  NDIlib_find_destroy(finder);
 }
};
void Target::submit(const Receiver* source,const NDIlib_video_frame_v2_t& f,Clock::time_point now) {
  if(!active.load())return;
  if(!f.p_data||f.xres<=0||f.yres<=0||f.xres>8192||f.yres>8192||f.line_stride_in_bytes<f.xres*4)return;
  if(f.FourCC!=NDIlib_FourCC_video_type_BGRX&&f.FourCC!=NDIlib_FourCC_video_type_BGRA)return;
  const bool portrait=f.yres>f.xres;
  const int maxW=portrait?(high?720:180):(high?1280:320),maxH=portrait?(high?1280:320):(high?720:180);
  int cropW=f.xres,cropH=f.yres;
  const uint64_t vp=viewport.load();const int vw=int(vp>>32),vh=int(uint32_t(vp));
  if(!high&&!portrait&&vw>0&&vh>0){const double target=double(vw)/vh;if(double(cropW)/cropH>target)cropW=std::max(1,int(cropH*target));else cropH=std::max(1,int(cropW/target));}
  const int offsetX=(f.xres-cropW)/2,offsetY=(f.yres-cropH)/2;
  double ratio=std::min(double(maxW)/cropW,double(maxH)/cropH);
  ratio=std::min(1.0,ratio);
  int w=std::max(1,int(cropW*ratio)),h=std::max(1,int(cropH*ratio));
  // Prepare a compact RGBA image with a bounded latest-frame queue.
  // Never call Android Surface/BufferQueue from the NDI receive thread.
  {
   std::lock_guard<std::mutex> g(pendingMutex);
   if(!active.load()||owner!=source||now-lastSubmit<std::chrono::milliseconds(high?33:1000/std::max(1,previewFps.load())))return;
   pending.w=w;pending.h=h;pending.epoch=bindingEpoch;
   try{pending.pixels.resize(size_t(w)*h*4);}catch(...){ready=false;renderFailed=true;return;}
   for(int y=0;y<h;y++){
    const auto* src=f.p_data+(size_t(offsetY)+size_t(y)*cropH/h)*f.line_stride_in_bytes;
    auto* row=pending.pixels.data()+size_t(y)*w*4;
    for(int x=0;x<w;x++){
     const auto* p=src+(size_t(offsetX)+size_t(x)*cropW/w)*4;
     row[x*4]=p[2];row[x*4+1]=p[1];row[x*4+2]=p[0];row[x*4+3]=255;
    }
   }
   ready=true;lastSubmit=now;
  }
  pendingChanged.notify_one();
 }
void Target::render(){
 Frame local;
 while(active.load()){
  {
   std::unique_lock<std::mutex> g(pendingMutex);
   pendingChanged.wait(g,[this]{return ready||!active.load();});
   if(!active.load())break;
   std::swap(local,pending);ready=false;
  }
  if(!active.load())break;
  bool ok=post(local);
  {std::lock_guard<std::mutex> g(pendingMutex);
   if(local.epoch==bindingEpoch){renderFailed=!ok;if(ok)postedAt=Receiver::millis();}
  }
 }
}
bool Target::post(const Frame& f){
 const int w=f.w,h=f.h;
 if(w!=bufferW||h!=bufferH){if(ANativeWindow_setBuffersGeometry(window,w,h,WINDOW_FORMAT_RGBA_8888)!=0)return false;bufferW=w;bufferH=h;}
 ANativeWindow_Buffer buf{};
 if(ANativeWindow_lock(window,&buf,nullptr)!=0)return false;
 const bool valid=buf.bits&&buf.width>=w&&buf.height>=h&&buf.stride>=w;
 if(valid){
  auto* dst=static_cast<uint8_t*>(buf.bits);
  for(int y=0;y<h;y++)std::memcpy(dst+size_t(y)*buf.stride*4,f.pixels.data()+size_t(y)*w*4,size_t(w)*4);
 }
 const int result=ANativeWindow_unlockAndPost(window);
 return valid&&result==0;
}

// The registry is keyed by exact IP, NDI name AND requested bandwidth.
// A LOW thumbnail and HD program view of the same source may coexist,
// while all views of the same bandwidth continue to share a single receiver.
struct Handle {
 std::shared_ptr<Receiver> source;
 std::shared_ptr<Target> target;
 ~Handle(){if(target){if(source)source->detach(target);target->stop();}}
};
std::mutex registryMutex;
std::map<std::tuple<std::string,std::string,bool>,std::weak_ptr<Receiver>> registry;
Handle* handle(jlong h){return reinterpret_cast<Handle*>(h);}
std::shared_ptr<Receiver> acquire(const std::string& address,const std::string& name,bool receiveHigh){
 std::lock_guard<std::mutex> g(registryMutex);
 for(auto it=registry.begin();it!=registry.end();){if(it->second.expired())it=registry.erase(it);else ++it;}
 const auto key=std::make_tuple(address,name,receiveHigh);
 auto it=registry.find(key);
 if(it!=registry.end())if(auto source=it->second.lock())return source;
 // Closing the previous HD receiver can wait inside the SDK. Never block
 // the UI thread when the camera selection changes. The worker's raw pointer
 // remains valid until its destructor has joined the receive thread.
 auto source=std::shared_ptr<Receiver>(new Receiver(address,name,receiveHigh),[](Receiver* r){
  r->stop.store(true);
  try{std::thread([r]{delete r;}).detach();}catch(...){delete r;}
 });
 registry[key]=source;
 auto* r=source.get();r->worker=std::thread([r]{r->run();});
 return source;
}
std::string str(JNIEnv* env,jstring s){if(!s)return {};const char* p=env->GetStringUTFChars(s,nullptr);if(!p)return {};std::string result(p);env->ReleaseStringUTFChars(s,p);return result;}
}
extern "C" JNIEXPORT jlong JNICALL Java_fr_soundlive_ptz_NdiReceiver_open(JNIEnv* env,jclass,jobject surface,jstring ip,jstring name,jboolean high,jboolean receiveHigh){
 std::call_once(ndiOnce,[]{ndiReady=NDIlib_initialize();});
 if(!ndiReady)return 0;
 auto address=str(env,ip),source=str(env,name);
 auto* window=ANativeWindow_fromSurface(env,surface);if(!window)return 0;
 std::shared_ptr<Target> target;
 try{target=std::make_shared<Target>(window,high!=0);}
 catch(...){ANativeWindow_release(window);return 0;}
 try{
  auto result=std::make_unique<Handle>();result->target=target;
  target->start(target);
  result->source=acquire(address,source,receiveHigh!=0);
  result->source->attach(target);
  return reinterpret_cast<jlong>(result.release());
 }catch(...){return 0;}
}
// A pin owns a connection independently of the current Android surfaces.
// Vignettes and the main preview can disappear/reappear without a restart.
extern "C" JNIEXPORT jlong JNICALL Java_fr_soundlive_ptz_NdiReceiver_pin(JNIEnv* env,jclass,jstring ip,jstring name,jboolean receiveHigh){
 std::call_once(ndiOnce,[]{ndiReady=NDIlib_initialize();});
 if(!ndiReady)return 0;
 try{auto result=std::make_unique<Handle>();result->source=acquire(str(env,ip),str(env,name),receiveHigh!=0);return reinterpret_cast<jlong>(result.release());}catch(...){return 0;}
}
extern "C" JNIEXPORT jboolean JNICALL Java_fr_soundlive_ptz_NdiReceiver_rebind(JNIEnv* env,jclass,jlong h,jstring ip,jstring name,jboolean receiveHigh){
 if(!h||!handle(h)->target)return false;
 try{
  auto* entry=handle(h);
  auto next=acquire(str(env,ip),str(env,name),receiveHigh!=0);
  if(next==entry->source)return true;
  next->attach(entry->target);
  entry->source->detach(entry->target);
  entry->source=std::move(next);
  return true;
 }catch(...){return false;}
}
extern "C" JNIEXPORT jint JNICALL Java_fr_soundlive_ptz_NdiReceiver_status(JNIEnv*,jclass,jlong h){return h?handle(h)->source->state.load():-1;}
extern "C" JNIEXPORT jlong JNICALL Java_fr_soundlive_ptz_NdiReceiver_dimensions(JNIEnv*,jclass,jlong h){return h?static_cast<jlong>(handle(h)->source->dimensions.load()):0;}
extern "C" JNIEXPORT jint JNICALL Java_fr_soundlive_ptz_NdiReceiver_quality(JNIEnv*,jclass,jlong h){return h&&handle(h)->source->usingHigh.load()?1:0;}
extern "C" JNIEXPORT jint JNICALL Java_fr_soundlive_ptz_NdiReceiver_phase(JNIEnv*,jclass,jlong h){return h?handle(h)->source->phase.load():0;}
extern "C" JNIEXPORT jint JNICALL Java_fr_soundlive_ptz_NdiReceiver_renderStatus(JNIEnv*,jclass,jlong h){
 if(!h)return 0;
 auto* t=handle(h)->target.get();
 auto last=t->postedAt.load();
 if(last>0&&Receiver::millis()-last<=1500)return 1;
 return t->renderFailed.load()?-1:last>0?-2:0;
}
extern "C" JNIEXPORT jlong JNICALL Java_fr_soundlive_ptz_NdiReceiver_sessionId(JNIEnv*,jclass,jlong h){return h?reinterpret_cast<jlong>(handle(h)->source.get()):0;}
extern "C" JNIEXPORT jint JNICALL Java_fr_soundlive_ptz_NdiReceiver_consumers(JNIEnv*,jclass,jlong h){return h?handle(h)->source->targetCount():0;}
extern "C" JNIEXPORT void JNICALL Java_fr_soundlive_ptz_NdiReceiver_previewFps(JNIEnv*,jclass,jlong h,jint fps){if(h)handle(h)->target->previewFps.store(std::max(1,std::min(10,int(fps))));}
extern "C" JNIEXPORT void JNICALL Java_fr_soundlive_ptz_NdiReceiver_viewport(JNIEnv*,jclass,jlong h,jint w,jint v){if(h&&w>0&&v>0)handle(h)->target->viewport.store((uint64_t(uint32_t(w))<<32)|uint32_t(v));}
extern "C" JNIEXPORT jlongArray JNICALL Java_fr_soundlive_ptz_NdiReceiver_stats(JNIEnv* env,jclass,jlong h){
 if(!h)return nullptr;
 auto* r=handle(h)->source.get();
 jlong data[]={r->fpsMilli.load(),r->nominalMilli.load(),static_cast<jlong>(r->decodedBps.load()),static_cast<jlong>(r->dropped.load())};
 auto out=env->NewLongArray(4);if(out)env->SetLongArrayRegion(out,0,4,data);return out;
}
extern "C" JNIEXPORT jintArray JNICALL Java_fr_soundlive_ptz_NdiReceiver_monitor(JNIEnv* env,jclass,jlong h){
 if(!h)return nullptr;
 auto* r=handle(h)->source.get();auto now=Receiver::millis();auto audio=r->audioAt.load(),frame=r->frameAt.load();
 jint data[]={audio>0&&now-audio<1500?r->leftMilli.load():-1,audio>0&&now-audio<1500?r->rightMilli.load():-1,frame>0?int(std::min<int64_t>(60000,std::max<int64_t>(0,now-frame))):-1,r->staticImage.load()?1:0};
 auto out=env->NewIntArray(4);if(out)env->SetIntArrayRegion(out,0,4,data);return out;
}
extern "C" JNIEXPORT void JNICALL Java_fr_soundlive_ptz_NdiReceiver_histogramEnabled(JNIEnv*,jclass,jlong h,jboolean enabled){
 if(!h)return;
 auto* entry=handle(h);bool previous=entry->target->histogramEnabled.exchange(enabled!=0);
 if(previous!=(enabled!=0)){auto* r=entry->source.get();std::lock_guard<std::mutex> lock(r->histogramMutex);r->histogramValid=false;}
}
extern "C" JNIEXPORT jintArray JNICALL Java_fr_soundlive_ptz_NdiReceiver_histogram(JNIEnv* env,jclass,jlong h){
 if(!h)return nullptr;
 auto* entry=handle(h);auto* r=entry->source.get();std::lock_guard<std::mutex> lock(r->histogramMutex);if(!r->histogramValid||!entry->target->histogramEnabled.load())return nullptr;auto out=env->NewIntArray(64);if(out)env->SetIntArrayRegion(out,0,64,r->histogramBins.data());return out;
}
extern "C" JNIEXPORT void JNICALL Java_fr_soundlive_ptz_NdiReceiver_close(JNIEnv*,jclass,jlong h){delete handle(h);}
