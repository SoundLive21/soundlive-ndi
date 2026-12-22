#include <algorithm>
#include <array>
#include <cassert>
#include <iostream>
#include "Processing.NDI.Lib.h"
#include "queued_sender.h"
using namespace std::chrono_literals;
template<class F> void until(F f){
 auto end=std::chrono::steady_clock::now()+2s;
 while(!f()){assert(std::chrono::steady_clock::now()<end);std::this_thread::sleep_for(5ms);}
}
int main(){
 auto* sender=sl_queued_open("iOS",nullptr);assert(sender);
 assert(sl_queued_name(sender));
#if defined(SL_NDI_HAS_ASYNC_VIDEO_V2)
 auto& videoCalls=asyncCalls;
#else
 auto& videoCalls=syncCalls;
#endif
 std::array<uint8_t,40*24*2> raw{};
 auto submit=[&](uint8_t v){
  raw.fill(v);assert(sl_queued_video(sender,raw.data(),32,24,80,25,1));
  raw.fill(255); // capture buffer reused immediately; queue must own a copy
 };
 submit(1);until([&]{return videoCalls==1&&lastPixel==1;});
 sl_queued_mute(sender,0);
 float pcm[4]={0.1f,0.2f,0.3f,0.4f};
 sl_queued_audio(sender,pcm,2,2,44100);
 until([&]{return audioCalls==1;});
 assert(audioChannels==2&&audioRate==44100&&audioFrames==2);
 blockSend=true;submit(2);until([&]{return entered.load();});
 auto start=std::chrono::steady_clock::now();
 for(uint8_t n=3;n<=30;n++)submit(n);
 assert(std::chrono::steady_clock::now()-start<100ms);
 std::this_thread::sleep_for(230ms);
 int64_t stats[8]={};
 assert(sl_queued_stats(sender,stats,8)&&stats[0]==1&&stats[4]==27&&stats[7]>=200);
 blockSend=false;until([&]{return videoCalls==3&&lastPixel==30;});
 sl_queued_close(sender);
 assert(!sl_queued_video(nullptr,raw.data(),32,24,80,25,1));
 std::cout<<"Queued iOS sender: copied frames, blocked SDK isolation, 25 FPS, stereo PCM and teardown OK\n";
}
