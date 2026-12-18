#include "scoreboard.h"
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstring>
#include <mutex>

namespace {
using Clock = std::chrono::steady_clock;
struct Zone { int x,y,w,h,digits,threshold,channel,invert; };
struct Reading { int candidate=-1, consecutive=0, value=-1; Clock::time_point last{}; };
std::mutex mutex;
std::array<uint8_t,SL_SCORE_CONFIG_SIZE> config=[]{
    std::array<uint8_t,SL_SCORE_CONFIG_SIZE> a{}; a[0]=1; return a;
}();
std::array<Zone,SL_SCORE_COUNT> zones{};
std::array<Reading,SL_SCORE_COUNT> readings{};
Clock::time_point lastFrame{};
int nibble(const uint8_t* p,int n){int x=0;for(int i=0;i<n;++i){if(p[i]>15)return -1;x=(x<<4)|p[i];}return x;}
bool decode(const uint8_t* p,int size,std::array<Zone,SL_SCORE_COUNT>& out){
    if(!p||size!=SL_SCORE_CONFIG_SIZE||p[0]!=1||p[1]>1||p[2]>2)return false;
    bool any=false;
    for(int i=0;i<SL_SCORE_COUNT;++i){
        auto r=p+3+17*i;
        Zone z{nibble(r,3),nibble(r+3,3),nibble(r+6,3),nibble(r+9,3),r[12],nibble(r+13,2),r[15],r[16]};
        if(z.x<0||z.y<0||z.w<0||z.h<0||z.x+z.w>1000||z.y+z.h>1000||z.digits>4||z.threshold<0||z.channel>3||z.invert>1)return false;
        if(z.digits && (z.w<8||z.h<8||z.threshold<1||z.threshold>254||(i==2&&z.digits<3)))return false;
        any|=z.digits!=0;
        out[i]=z;
    }
    return !p[1]||any;
}
int clamp8(int x){return std::clamp(x,0,255);}
struct Frame {
    const uint8_t *p,*u,*v;
    int w,h,row,pixel,ur,up,vr,vp,fmt,rot;
    int ow()const{return rot%180?h:w;} int oh()const{return rot%180?w:h;}
    int sample(int x,int y,int channel)const{
        int sx=x,sy=y;
        if(rot==90){sx=y;sy=h-1-x;}else if(rot==180){sx=w-1-x;sy=h-1-y;}else if(rot==270){sx=w-1-y;sy=x;}
        sx=std::clamp(sx,0,w-1);sy=std::clamp(sy,0,h-1);
        int r,g,b,luma,cb,cr;
        if(fmt<2){
            const auto* q=p+size_t(sy)*row+size_t(sx)*pixel;
            r=q[fmt==0?0:2];g=q[1];b=q[fmt==0?2:0];
            luma=(77*r+150*g+29*b)>>8;
        }else{
            if(fmt==2){const auto* q=p+size_t(sy)*row+size_t(sx/2)*4;cb=q[0]-128;cr=q[2]-128;luma=q[(sx&1)?3:1];}
            else{luma=p[size_t(sy)*row+size_t(sx)*pixel];cb=u?u[size_t(sy/2)*ur+size_t(sx/2)*up]-128:0;cr=v?v[size_t(sy/2)*vr+size_t(sx/2)*vp]-128:0;}
            int y8=std::max(0,luma-16)*298;
            r=clamp8((y8+409*cr+128)>>8);g=clamp8((y8-100*cb-208*cr+128)>>8);b=clamp8((y8+516*cb+128)>>8);
            luma=clamp8((y8+128)>>8);
        }
        return channel==1?r:channel==2?g:channel==3?b:luma;
    }
};
// Segment centers, in conventional order a,b,c,d,e,f,g. Sample a small
// patch instead of a single pixel to tolerate LED dots and minor misalignment.
constexpr double centers[7][2]={{.50,.09},{.88,.28},{.88,.72},{.50,.91},{.12,.72},{.12,.28},{.50,.50}};
constexpr int masks[10]={0x3f,0x06,0x5b,0x4f,0x66,0x6d,0x7d,0x07,0x7f,0x6f};
int readZone(const Frame& f,const Zone& z,int slot){
    if(!z.digits)return -1;
    double x=z.x*f.ow()/1000.0,y=z.y*f.oh()/1000.0,w=z.w*f.ow()/1000.0,h=z.h*f.oh()/1000.0;
    // The clock has a half-digit gap for its colon before the last two digits.
    const double cell=w/(z.digits+(slot==2?.5:0));
    if(cell<8||h<16)return -1;
    int result=0;
    for(int d=0;d<z.digits;++d){
        double left=x+(d+(slot==2&&d>=z.digits-2?.5:0))*cell;
        int mask=0;
        for(int s=0;s<7;++s){
            int lit=0, samples=0;
            const bool horizontal=(s==0||s==3||s==6);
            const double rx=horizontal?.11:.045,ry=horizontal?.035:.09;
            for(int j=-2;j<=2;++j)for(int k=-2;k<=2;++k){
                int px=int(left+(centers[s][0]+k*rx/2)*cell);
                int py=int(y+(centers[s][1]+j*ry/2)*h);
                int val=f.sample(px,py,z.channel);
                lit+=(z.invert?val<z.threshold:val>=z.threshold);++samples;
            }
            // Indeterminate segments should not produce a new score.
            if(lit>=15)mask|=1<<s;
            else if(lit>10)return -1;
        }
        int digit=-1;
        for(int n=0;n<10;++n)if(mask==masks[n]){digit=n;break;}
        // Leading blank on some scoreboards (never accept a blank last digit).
        if(mask==0&&result==0&&d<z.digits-1&&slot!=2)digit=0;
        if(digit<0)return -1;
        result=result*10+digit;
    }
    if(slot==2&&result%100>=60)return -1;
    return result;
}
}
extern "C" int sl_score_configure(const uint8_t* p,int n){
    std::array<Zone,SL_SCORE_COUNT> next{};if(!decode(p,n,next))return 0;
    std::lock_guard<std::mutex> g(mutex);
    std::copy(p,p+n,config.begin());zones=next;readings={};lastFrame={};return 1;
}
extern "C" int sl_score_config(uint8_t* p,int n){
    if(!p||n<SL_SCORE_CONFIG_SIZE)return 0;
    std::lock_guard<std::mutex> g(mutex);std::copy(config.begin(),config.end(),p);return SL_SCORE_CONFIG_SIZE;
}
extern "C" int sl_score_enabled(){std::lock_guard<std::mutex> g(mutex);return config[1];}
extern "C" void sl_score_clear(){std::lock_guard<std::mutex> g(mutex);readings={};lastFrame={};}
extern "C" void sl_score_values(int32_t* v,int n){
    if(!v||n<SL_SCORE_COUNT)return;
    std::lock_guard<std::mutex> g(mutex);const auto now=Clock::now();
    for(int i=0;i<SL_SCORE_COUNT;++i)v[i]=config[1]&&now-readings[i].last<std::chrono::milliseconds(1200)?readings[i].value:-1;
}
extern "C" void sl_score_frame(const uint8_t* p,const uint8_t* u,const uint8_t* v,int w,int h,int row,int pixel,int ur,int up,int vr,int vp,int fmt,int rot){
    if(!p||w<2||h<2||w>8192||h>8192||fmt<0||fmt>3||
       (rot!=0&&rot!=90&&rot!=180&&rot!=270)||pixel<1||
       (fmt<2&&(pixel<4||row<(w-1)*pixel+4))||
       (fmt==2&&((w&1)||row<w*2))||(fmt==3&&row<(w-1)*pixel+1))return;
    std::lock_guard<std::mutex> g(mutex);
    if(!config[1])return;
    auto now=Clock::now();if(now-lastFrame<std::chrono::milliseconds(90))return;lastFrame=now;
    Frame f{p,u,v,w,h,row,pixel,ur,up,vr,vp,fmt,rot};
    if(config[2]&&config[2]!=(f.oh()>f.ow()?1:2)){readings={};return;}
    for(int i=0;i<SL_SCORE_COUNT;++i){
        int value=readZone(f,zones[i],i);auto& r=readings[i];
        if(value<0){r.candidate=-1;r.consecutive=0;continue;}
        if(value!=r.candidate){r.candidate=value;r.consecutive=1;}
        else if(r.consecutive<3)++r.consecutive;
        if(r.consecutive>=3){r.value=value;r.last=now;}
    }
}
