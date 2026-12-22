#include <algorithm>
#include <cassert>
#include <iostream>
#include "Processing.NDI.Lib.h"
#include "../android/app/src/main/cpp/ndi_session.h"
using namespace std::chrono_literals;
template<class F> void until(F f){auto end=std::chrono::steady_clock::now()+2s;while(!f()){assert(std::chrono::steady_clock::now()<end);std::this_thread::sleep_for(5ms);}}
int main(){
 auto* sender=sl_open("test",nullptr);assert(sender);sl_enable_async_video(sender);
#if defined(SL_NDI_HAS_ASYNC_VIDEO_V2)
 auto& calls=asyncCalls;
#else
 auto& calls=syncCalls;
#endif
 {
  NdiSession session(sender);
  auto submit=[&](uint8_t val){assert(session.submit(32,24,25,true,[&](uint8_t* pixels){std::fill_n(pixels,32*24*2,val);}));};
  submit(1);until([&]{return calls==1;});
  // Simulate OBS adding a preview receiver while the SDK is stalled.
  preview=true;blockSend=true;submit(2);until([&]{return entered.load();});
  auto start=std::chrono::steady_clock::now();
  for(uint8_t n=3;n<=30;n++)submit(n);
  assert(std::chrono::steady_clock::now()-start<100ms);
  std::this_thread::sleep_for(230ms);
  auto stats=session.stats();assert(stats[0]==1&&stats[1]==1&&stats[4]==27&&stats[7]>=200);
  blockSend=false;until([&]{return calls==3&&lastPixel==30;});
  until([&]{return session.tally()==1&&session.receivers()==3;});
  auto after=session.stats();assert(after[0]==2&&after[1]==2&&after[5]==32&&after[6]==24);
  session.imageControls(0.1,1,1,1,true);submit(95);until([&]{return calls==4;});
 }
#if defined(SL_NDI_HAS_ASYNC_VIDEO_V2)
 assert(flushes==1&&syncCalls==0);
#else
 assert(flushes==0&&syncCalls==4&&asyncCalls==0);
#endif
 // 25 FPS output is paced separately from capture. The queue stays
 // latest-only even if frames arrive too quickly, and capture never waits
 // for the next 40 ms send deadline.
 {
  auto* paced=sl_open("paced",nullptr);assert(paced);sl_enable_async_video(paced);
  NdiSession session(paced);
  int baseline=calls;
  auto submit=[&](uint8_t val){assert(session.submit(32,24,25,true,[&](uint8_t* pixels){std::fill_n(pixels,32*24*2,val);}));};
  submit(40);until([&]{return calls==baseline+1;});
  auto first=std::chrono::steady_clock::now();
  submit(41);submit(42);
  until([&]{return calls==baseline+2&&lastPixel==42;});
  assert(std::chrono::steady_clock::now()-first>=25ms);
  std::this_thread::sleep_for(90ms);
  assert(calls==baseline+2); // no duplicate frames while capture is stalled
 }
 int previousSync=syncCalls;
 // Non-Android callers still use the synchronous API unless explicitly opted in.
 auto* sync=sl_open("test",nullptr);uint8_t rgba[16]{};assert(sl_video(sync,rgba,2,2,8,25));
 sl_close(sync);assert(syncCalls==previousSync+1);
 std::cout<<"Android sender: nonblocking capture, latest-frame queue, accurate SDK statistics, SDK API compatibility and synchronous default OK\n";
}
