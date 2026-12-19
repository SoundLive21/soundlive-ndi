#include "../native/scoreboard.h"
#include <array>
#include <cmath>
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
 // Reproduces a neutral grey display with red slanted digits and a centred 1.
 void tiltedDigit(double x,double y,double w,double h,int d,bool white=false){
  constexpr double centres[7][2]={{.50,.09},{.88,.28},{.88,.72},{.50,.91},{.12,.72},{.12,.28},{.50,.50}};
  constexpr int masks[]={0x3f,0x06,0x5b,0x4f,0x66,0x6d,0x7d,0x07,0x7f,0x6f};
  for(int j=std::max(0,int(y));j<std::min(H,int(y+h));++j){
   double ny=(j-y)/h,shift=(.5-ny)*.09;
   for(int i=std::max(0,int(x));i<std::min(W,int(x+w));++i){
    double nx=(i-x)/w-shift;bool on=false;
    if(d==1){on=std::abs(nx-.5)<.055&&ny>.08&&ny<.92;}
    else for(int k=0;k<7;++k)if(masks[d]&(1<<k)){
     bool horiz=k==0||k==3||k==6;
     on|=std::abs(nx-centres[k][0])<(horiz?.26:.075)&&std::abs(ny-centres[k][1])<(horiz?.062:.16);
    }
    if(on){auto a=(j*W+i)*4;data[a]=235;data[a+1]=white?235:65;data[a+2]=white?235:72;data[a+3]=255;}
   }
  }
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
 // Grey background, tilted red segments, narrow centred 1 and manual threshold
 // above the actual luma. Colour-contrast fallback must decode 108.
 Config grey{};grey[0]=1;grey[1]=1;grey[2]=2;zone(grey,0,100,100,450,300,3,1);put(grey,3+13,2,180);
 assert(sl_score_configure(grey.data(),grey.size()));
 Image board;board.rect(0,0,W,H,126,126,126);
 double left=100*W/1000.,top=100*H/1000.,cell=450*W/1000./3,height=300*H/1000.;
 board.tiltedDigit(left,top,cell,height,1);board.tiltedDigit(left+cell,top,cell,height,0);board.tiltedDigit(left+2*cell,top,cell,height,8);
 board.process();sl_score_values(result,4);
 if(result[0]!=108)std::cerr<<"grey 108 result="<<result[0]<<"\n";
 assert(result[0]==108);
 int32_t diag[SL_SCORE_DIAGNOSTIC_SIZE]{};sl_score_diagnostics(diag,SL_SCORE_DIAGNOSTIC_SIZE);
 assert(diag[0]==3&&diag[4]==1&&diag[5]==108&&diag[13]==2);
 int32_t info[SL_SCORE_PREVIEW_INFO]{};uint8_t crop[SL_SCORE_PREVIEW_SIZE]{};
 assert(sl_score_preview(0,info,SL_SCORE_PREVIEW_INFO,crop,SL_SCORE_PREVIEW_SIZE));
 assert(info[0]==1&&info[1]==3&&info[3]==W&&info[4]==H&&info[8]==3&&info[9]==108&&info[11]==2&&info[12]==108);
 int minimum=255,maximum=0;for(auto v:crop){minimum=std::min(minimum,int(v));maximum=std::max(maximum,int(v));}
 assert(maximum-minimum>100);
 assert(!sl_score_preview(4,info,SL_SCORE_PREVIEW_INFO,crop,SL_SCORE_PREVIEW_SIZE));

 // The photographed scoreboard uses proportional spacing: its narrow 1
 // is followed by a 0 whose left edge crosses the first nominal cell.
 Image proportional;proportional.rect(0,0,W,H,126,126,126);
 proportional.tiltedDigit(left-cell*.10,top,cell,height,1);
 proportional.tiltedDigit(left+cell*.80,top,cell,height,0);
 proportional.tiltedDigit(left+cell*1.94,top,cell,height,8);
 sl_score_clear();proportional.process();sl_score_values(result,4);
 if(result[0]!=108)std::cerr<<"proportional 108 result="<<result[0]<<"\n";
 assert(result[0]==108);
 Image away;away.rect(0,0,W,H,126,126,126);
 away.tiltedDigit(left-cell*.10,top,cell,height,1);
 away.tiltedDigit(left+cell*.80,top,cell,height,3);
 away.tiltedDigit(left+cell*1.94,top,cell,height,9);
 sl_score_clear();away.process();sl_score_values(result,4);assert(result[0]==139);
 // Intermittent recognition: keep the confirmed score with fresh images,
 // accept repeated candidates despite a single unreadable frame.
 Image blank;blank.rect(0,0,W,H,126,126,126);
 sl_score_clear();proportional.process(1);blank.process(1);proportional.process(1);blank.process(1);proportional.process(1);
 sl_score_values(result,4);assert(result[0]==108);
 blank.process(13);sl_score_values(result,4);assert(result[0]==108);
 away.process();sl_score_values(result,4);assert(result[0]==139);
 // A real clock separator and narrow centred first digit, with unequal spacing.
 Config clock{};clock[0]=1;clock[1]=1;clock[2]=2;zone(clock,2,100,100,600,300,4);
 assert(sl_score_configure(clock.data(),clock.size()));
 double cw=600*W/1000.;
 Image clockBoard;clockBoard.rect(0,0,W,H,126,126,126);
 clockBoard.tiltedDigit(left-.04*cw,top,.24*cw,height,1,true);
 clockBoard.tiltedDigit(left+.17*cw,top,.24*cw,height,9,true);
 clockBoard.rect(left+.44*cw,top+.30*height,.028*cw,.09*height,235,235,235);
 clockBoard.rect(left+.44*cw,top+.61*height,.028*cw,.09*height,235,235,235);
 clockBoard.tiltedDigit(left+.50*cw,top,.24*cw,height,4,true);
 clockBoard.tiltedDigit(left+.75*cw,top,.24*cw,height,6,true);
 clockBoard.process();sl_score_values(result,4);
 if(result[2]!=1946)std::cerr<<"clock 19:46 result="<<result[2]<<"\n";
 assert(result[2]==1946);
 blank.process(4);sl_score_values(result,4);assert(result[2]==1946);
 blank.process(15);sl_score_values(result,4);assert(result[2]==-1);
 // Three-digit clock (M:SS) with the separator shifted left.
 zone(clock,2,100,100,600,300,3);assert(sl_score_configure(clock.data(),clock.size()));
 Image shortClock;shortClock.rect(0,0,W,H,126,126,126);
 shortClock.tiltedDigit(left+.01*cw,top,.27*cw,height,9,true);
 shortClock.rect(left+.32*cw,top+.30*height,.035*cw,.09*height,235,235,235);
 shortClock.rect(left+.32*cw,top+.61*height,.035*cw,.09*height,235,235,235);
 shortClock.tiltedDigit(left+.40*cw,top,.27*cw,height,4,true);
 shortClock.tiltedDigit(left+.72*cw,top,.27*cw,height,6,true);
 shortClock.process();sl_score_values(result,4);
 if(result[2]!=946)std::cerr<<"clock 9:46 result="<<result[2]<<"\n";
 assert(result[2]==946);
 assert(sl_score_configure(grey.data(),grey.size()));
 // Test the planar YUV path also used by the Android high-speed mode.
 std::vector<uint8_t> yy(W*H),uu(W*H/4),vv(W*H/4);
 auto byte=[](double x){return uint8_t(std::max(0.,std::min(255.,x)));};
 for(int j=0;j<H;++j)for(int i=0;i<W;++i){
  auto a=(j*W+i)*4;auto r=proportional.data[a],g=proportional.data[a+1],b=proportional.data[a+2];
  yy[j*W+i]=byte(16+.257*r+.504*g+.098*b);
  if(j%2==0&&i%2==0){uu[(j/2)*(W/2)+i/2]=byte(128-.148*r-.291*g+.439*b);vv[(j/2)*(W/2)+i/2]=byte(128+.439*r-.368*g-.071*b);}
 }
 sl_score_clear();
 for(int i=0;i<3;++i){sl_score_frame(yy.data(),uu.data(),vv.data(),W,H,W,1,W/2,1,W/2,1,3,0);std::this_thread::sleep_for(100ms);}
 sl_score_values(result,4);assert(result[0]==108);
 // A tight single-digit rectangle must be sufficient as well.
 zone(grey,0,400,100,150,300,1,1);put(grey,3+13,2,180);assert(sl_score_configure(grey.data(),grey.size()));
 board.process();sl_score_values(result,4);assert(result[0]==8);
 // A uniform grey field must not be interpreted as all segments lit.
 Image flat;flat.rect(0,0,W,H,180,180,180);flat.process();std::this_thread::sleep_for(1250ms);sl_score_values(result,4);assert(result[0]==-1);
 assert(sl_score_configure(c.data(),c.size()));
 // Reject malformed settings without altering the installed configuration.
 Config malformed=c;malformed[3]=16;assert(!sl_score_configure(malformed.data(),malformed.size()));sl_score_config(copy.data(),copy.size());assert(copy==c);
 c[1]=0;assert(sl_score_configure(c.data(),c.size())&&!sl_score_enabled());image.process();sl_score_values(result,4);assert(result[0]==-1);
 std::cout<<"Scoreboard: validation, digits, clock, stale, orientation, disable OK\n";
}
