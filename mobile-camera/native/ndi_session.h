#pragma once
#include "sender.h"
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <deque>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

// Shared mobile sender session. Capture owns its image only while packing
// into the latest-frame slot; all SDK operations run on a different worker.
class NdiSession {
 using Clock=std::chrono::steady_clock;
 struct Video { std::vector<uint8_t> bytes; int w=0,h=0,fps=0; bool uyvy=false; };
 struct Audio { std::vector<float> samples;int frames=0,channels=1,rate=48000; };
 struct Controls { float b=0,c=1,s=1,g=1;bool histogram=false; };
 sl_sender* sender_;
 std::mutex queueMutex_,statsMutex_;
 std::condition_variable changed_;
 bool stopped_=false,ready_=false,controlsDirty_=false,muteDirty_=false,muted_=true;
 Video pending_;
 Controls controls_;
 std::deque<Audio> audio_;
 std::thread worker_;
 std::string source_;
 std::atomic<int> receivers_{0},tally_{0};
 std::array<uint32_t,64> histogram_{};
 bool histogramValid_=false;
 int64_t sent_=0,attempted_=0,totalNs_=0,maxNs_=0,dropped_=0;
 int width_=0,height_=0;
 Clock::time_point sending_{};
 void loop(){
  Video frame;
  auto pollAt=Clock::time_point{};
  auto next25=Clock::time_point{};
  const auto period25=std::chrono::milliseconds(40);
  // A bounded 27 ms startup phase absorbs the 30->25 sensor selection
  // jitter. No duplicate frames, no FIFO backlog, no catch-up bursts.
  for(;;){
   Controls settings;bool apply=false,applyMute=false,mute=true,video=false;
   std::deque<Audio> audio;
   {
    std::unique_lock<std::mutex> g(queueMutex_);
    const auto idleUntil=Clock::now()+std::chrono::milliseconds(100);
    while(!stopped_){
     auto now=Clock::now();
     if(ready_&&pending_.fps!=25)next25={};
     if(ready_&&pending_.fps==25&&next25==Clock::time_point{})
      next25=now+std::chrono::milliseconds(27);
     if((ready_&&(pending_.fps!=25||now>=next25))||controlsDirty_||
        muteDirty_||!audio_.empty()||now>=idleUntil)break;
     auto wake=(ready_&&pending_.fps==25)?std::min(idleUntil,next25):idleUntil;
     changed_.wait_until(g,wake); // releases the queue lock while pacing
    }
    if(stopped_)break;
    if(controlsDirty_){settings=controls_;apply=true;controlsDirty_=false;}
    if(muteDirty_){mute=muted_;applyMute=true;muteDirty_=false;}
    if(ready_&&(pending_.fps!=25||Clock::now()>=next25)){
     std::swap(frame,pending_);ready_=false;video=true;
     if(frame.fps==25)next25+=period25;
    }
    audio.swap(audio_);
   }
   if(apply)sl_image_controls(sender_,settings.b,settings.c,settings.s,settings.g,settings.histogram);
   if(applyMute)sl_mute(sender_,mute);
   for(auto& pcm:audio)sl_audio(sender_,pcm.samples.data(),pcm.frames,pcm.channels,pcm.rate);
   if(video){
    auto start=Clock::now();
    // If SDK/audio blocked us, rephase instead of sending a burst.
    if(frame.fps==25&&next25<start+std::chrono::milliseconds(35))
     next25=start+period25;
    {std::lock_guard<std::mutex> g(statsMutex_);sending_=start;++attempted_;}
    int ok=frame.uyvy?sl_video_uyvy(sender_,frame.bytes.data(),frame.w,frame.h,frame.w*2,frame.fps):sl_video(sender_,frame.bytes.data(),frame.w,frame.h,frame.w*4,frame.fps);
    auto duration=std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now()-start).count();
    {std::lock_guard<std::mutex> g(statsMutex_);sending_={};totalNs_+=duration;maxNs_=std::max(maxNs_,int64_t(duration));if(ok){++sent_;width_=frame.w;height_=frame.h;}}
   }
   auto now=Clock::now();
   if(now-pollAt>=std::chrono::milliseconds(250)){
    receivers_=sl_connections(sender_);tally_=sl_tally(sender_);
    uint32_t bins[64]{};bool valid=sl_histogram(sender_,bins,64)!=0;
    {std::lock_guard<std::mutex> g(statsMutex_);histogramValid_=valid;if(valid)std::copy(bins,bins+64,histogram_.begin());}
    pollAt=now;
   }
  }
 }
public:
 explicit NdiSession(sl_sender* sender):sender_(sender){
  const char* name=sl_source_name(sender_);if(name)source_=name;
  worker_=std::thread([this]{loop();});
 }
 ~NdiSession(){stop();sl_close(sender_);}
 NdiSession(const NdiSession&)=delete;NdiSession& operator=(const NdiSession&)=delete;
 void stop(){
  {std::lock_guard<std::mutex> g(queueMutex_);stopped_=true;ready_=false;audio_.clear();}
  changed_.notify_one();
  if(worker_.joinable())worker_.join();
 }
 const std::string& name()const{return source_;}
 int receivers()const{return receivers_.load();}
 int tally()const{return tally_.load();}
 template<class Fill> bool submit(int w,int h,int fps,bool uyvy,Fill fill){
  if(w<2||h<2||w>8192||h>8192||fps<1||fps>120)return false;
  std::unique_lock<std::mutex> g(queueMutex_);
  if(stopped_)return false;
  bool replaced=ready_;ready_=false;
  try{
   pending_.bytes.resize(size_t(w)*h*(uyvy?2:4));
   fill(pending_.bytes.data());
  }catch(...){if(replaced){std::lock_guard<std::mutex> st(statsMutex_);++dropped_;}return false;}
  pending_.w=w;pending_.h=h;pending_.fps=fps;pending_.uyvy=uyvy;ready_=true;
  if(replaced){std::lock_guard<std::mutex> st(statsMutex_);++dropped_;}
  g.unlock();changed_.notify_one();return true;
 }
 void mute(bool value){std::lock_guard<std::mutex> g(queueMutex_);if(stopped_)return;muted_=value;muteDirty_=true;if(value)audio_.clear();changed_.notify_one();}
 void imageControls(float b,float c,float s,float gamma,bool hist){std::lock_guard<std::mutex> g(queueMutex_);if(stopped_)return;controls_={b,c,s,gamma,hist};controlsDirty_=true;changed_.notify_one();}
 void audio(const float* pcm,int frames,int channels=1,int rate=48000){
  if(!pcm||frames<1||frames>65536||channels<1||channels>2||rate<8000||rate>192000)return;
  std::lock_guard<std::mutex> g(queueMutex_);if(stopped_||muted_)return;
  // Bound audio latency too; retain at most ten capture blocks.
  try{
   if(audio_.size()>=10)audio_.pop_front();
   Audio block;block.frames=frames;block.channels=channels;block.rate=rate;
   block.samples.assign(pcm,pcm+size_t(frames)*channels);
   audio_.push_back(std::move(block));
  }catch(...){return;}
  changed_.notify_one();
 }
 bool histogram(uint32_t* bins){std::lock_guard<std::mutex> g(statsMutex_);if(!histogramValid_)return false;std::copy(histogram_.begin(),histogram_.end(),bins);return true;}
 std::array<int64_t,8> stats(){
  std::lock_guard<std::mutex> g(statsMutex_);
  auto age=sending_==Clock::time_point{}?0:std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now()-sending_).count();
  // Attempts are completed calls only, plus the age of an unfinished call.
  auto completed=attempted_-(sending_!=Clock::time_point{}?1:0);
  std::array<int64_t,8> result{sent_,completed,totalNs_,maxNs_,dropped_,width_,height_,int64_t(age)};
  sent_=totalNs_=maxNs_=dropped_=0;attempted_-=completed;
  return result;
 }
};
