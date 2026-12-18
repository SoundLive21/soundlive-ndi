#include "../native/scoreboard.h"
#include <array>
#include <cassert>
#include <chrono>
#include <iostream>
#include <thread>
#include <vector>
using namespace std::chrono_literals;
constexpr int W=640,H=360;
using Config=std::array<uint8_t,SL_SCORE_CONFIG_SIZE>;
void put(Config& c,int at,int n,int value){for(int i=n-1;i>=0;--i){c[at+i]=value&15;value>>=4;}}
void zone(Config& c,int i,int x,int y,int w,int h,int digits,int color=0){
 int a=3+i*17;put(c,a,3,x);put(c,a+3,3,y);put(c,a+6,3,w);put(c,a+9,3,h);c[a+12]=digits;put(c,a+13,2,100);c[a+15]=color;
}
struct Image{
 std::vector<uint8_t> data=std::vector<uint8_t>(W*H*4,0);
 void rect(double x,double y,double w,double h,int r=255,int g=255,int b=255){
  for(int j=std::max(0,int(y));j<std::min(H,int(y+h));j++)for(int i=std::max(0,int(x));i<std::min(W,int(x+w));i++){auto a=(j*W+i)*4;data[a]=r;data[a+1]=g;data[a+2]=b;data[a+3]=255;}
 }
 void digit(double x,double y,double w,double h,int d,int color=0){
  constexpr double centres[7][2]={{.50,.09},{.88,.28},{.88,.72},{.50,.91},{.12,.72},{.12,.28},{.50,.50}};
  constexpr int masks[]={0x3f,0x06,0x5b,0x4f,0x66,0x6d,0x7d,0x07,0x7f,0x6f};
  for(int s=0;s<7;s++)if(masks[d]&(1<<s)){bool horizontal=s==0||s==3||s==6;double rw=(horizontal?.19:.075)*w,rh=(horizontal?.06:.16)*h;rect(x+centres[s][0]*w-rw,y+centres[s][1]*h-rh,2*rw,2*rh,255,color?0:255,color?0:255);}
 }
 void number(int x,int y,int w,int h,int digits,int val,bool clock=false,int color=0){
  double left=x*W/1000.,top=y*H/1000.,cell=w*W/1000./(digits+(clock?.5:0)),height=h*H/1000.;
  for(int i=digits-1;i>=0;i--){digit(left+(i+(clock&&i>=digits-2?.5:0))*cell,top,cell,height,val%10,color);val/=10;}
 }
 void process(int count=3){for(int i=0;i<count;i++){sl_score_frame(data.data(),nullptr,nullptr,W,H,W*4,4,0,0,0,0,0,0);std::this_thread::sleep_for(100ms);}}
};
int main(){
 Config c{};c[0]=1;c[1]=1;c[2]=2;zone(c,0,10,10,200,220,2,1);zone(c,1,700,10,200,220,2);zone(c,2,250,10,400,220,4);zone(c,3,400,500,130,220,1);
 assert(sl_score_configure(c.data(),c.size()));
 Config copy{};assert(sl_score_config(copy.data(),copy.size())==int(c.size())&&copy==c);
 Image image;image.number(10,10,200,220,2,23,false,1);image.number(700,10,200,220,2,19);image.number(250,10,400,220,4,1245,true);image.number(400,500,130,220,1,2);
 int32_t result[4];image.process(1);sl_score_values(result,4);assert(result[0]==-1);image.process(2);sl_score_values(result,4);
 assert(result[0]==23&&result[1]==19&&result[2]==1245&&result[3]==2);
 // All ten digits, same fixed region.
 for(int i=0;i<10;i++){Image changed;changed.number(10,10,200,220,2,i*11,false,1);changed.process();sl_score_values(result,4);assert(result[0]==i*11);}
 // Seconds over 59, obstruction or absent segments never create new valid values.
 Image invalid;invalid.number(250,10,400,220,4,1269,true);invalid.process();std::this_thread::sleep_for(1250ms);sl_score_values(result,4);assert(result[0]==-1&&result[2]==-1);
 // Rotation mismatch invalidates the current measurement.
 image.process();sl_score_frame(image.data.data(),nullptr,nullptr,W,H,W*4,4,0,0,0,0,0,90);sl_score_values(result,4);assert(result[0]==-1);
 // Reject malformed settings without altering the installed configuration.
 Config malformed=c;malformed[3]=16;assert(!sl_score_configure(malformed.data(),malformed.size()));sl_score_config(copy.data(),copy.size());assert(copy==c);
 c[1]=0;assert(sl_score_configure(c.data(),c.size())&&!sl_score_enabled());image.process();sl_score_values(result,4);assert(result[0]==-1);
 std::cout<<"Scoreboard: validation, digits, clock, stale, orientation, disable OK\n";
}
