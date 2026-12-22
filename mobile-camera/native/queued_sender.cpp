#include "queued_sender.h"
#include "ndi_session.h"
#include <cstring>

struct sl_queued_sender { NdiSession worker; explicit sl_queued_sender(sl_sender* sender):worker(sender){} };

extern "C" sl_queued_sender* sl_queued_open(const char* name,const char* config_dir){
 auto* raw=sl_open(name,config_dir);if(!raw)return nullptr;
 // Async SDK send is enabled only on builds that advertise the API.
 sl_enable_async_video(raw);
 try{return new sl_queued_sender(raw);}catch(...){sl_close(raw);return nullptr;}
}
extern "C" void sl_queued_close(sl_queued_sender* sender){delete sender;}
extern "C" const char* sl_queued_name(sl_queued_sender* sender){return sender?sender->worker.name().c_str():nullptr;}
extern "C" int sl_queued_video(sl_queued_sender* sender,const uint8_t* data,int w,int h,int stride,int fps,int uyvy){
 const int bytes=uyvy?2:4;
 if(!sender||!data||w<2||h<2||w>8192||h>8192||(uyvy&&(w&1))||stride<w*bytes)return 0;
 return sender->worker.submit(w,h,fps,uyvy!=0,[&](uint8_t* dst){
  size_t rowBytes=size_t(w)*bytes;
  for(int row=0;row<h;row++)std::memcpy(dst+size_t(row)*rowBytes,data+size_t(row)*stride,rowBytes);
 })?1:0;
}
extern "C" void sl_queued_audio(sl_queued_sender* sender,const float* pcm,int frames,int channels,int rate){if(sender)sender->worker.audio(pcm,frames,channels,rate);}
extern "C" void sl_queued_mute(sl_queued_sender* sender,int muted){if(sender)sender->worker.mute(muted!=0);}
extern "C" void sl_queued_image_controls(sl_queued_sender* sender,float b,float c,float s,float g,int histogram){if(sender)sender->worker.imageControls(b,c,s,g,histogram!=0);}
extern "C" int sl_queued_histogram(sl_queued_sender* sender,uint32_t* bins,int count){return sender&&bins&&count==64&&sender->worker.histogram(bins)?1:0;}
extern "C" int sl_queued_connections(sl_queued_sender* sender){return sender?sender->worker.receivers():0;}
extern "C" int sl_queued_tally(sl_queued_sender* sender){return sender?sender->worker.tally():0;}
extern "C" int sl_queued_stats(sl_queued_sender* sender,int64_t* values,int count){
 if(!sender||!values||count!=8)return 0;
 auto stats=sender->worker.stats();std::copy(stats.begin(),stats.end(),values);return 1;
}
