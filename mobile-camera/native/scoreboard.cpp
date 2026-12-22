#include "scoreboard.h"
#include "scoreboard_digits.h"
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstring>
#include <mutex>
#include <atomic>
#include <condition_variable>
#include <thread>
#include <vector>
#if defined(__ANDROID__)
#include <sys/resource.h>
#elif defined(__APPLE__)
#include <pthread.h>
#endif

namespace {
using Clock = std::chrono::steady_clock;
struct Zone { int x,y,w,h,digits,threshold,channel,invert; int engine=0; };
struct Point {double x=0,y=0;};
struct Perspective {
    bool enabled=false;
    std::array<Point,4> points{};
    // Unit-square to quadrilateral homography, last coefficient fixed at 1.
    double a=1,b=0,c=0,d=0,e=1,f=0,g=0,h=0;
    Point map(double x,double y)const{
        double denom=g*x+h*y+1;
        return {(a*x+b*y+c)/denom,(d*x+e*y+f)/denom};
    }
    int width(int w,int h)const{return std::max(1,int(std::lround((distance(0,1,w,h)+distance(3,2,w,h))*.5)));}
    int height(int w,int h)const{return std::max(1,int(std::lround((distance(0,3,w,h)+distance(1,2,w,h))*.5)));}
    double distance(int i,int j,int w,int h)const{return std::hypot((points[i].x-points[j].x)*w,(points[i].y-points[j].y)*h);}
};
std::array<Perspective,11> geometry{};
struct Reading { int candidate=-1, consecutive=0, value=-1; bool graphicLocked=false; Clock::time_point last{},candidateStart{},candidateSeen{},blankSince{},lastDecrease{}; };
std::mutex mutex;
std::atomic<bool> enabledFast{false};
std::atomic<uint64_t> generation{1};
// Adaptive OCR is independent of the capture/NDI cadence. The capture
// thread reads only atomics and skips a frame before copying its pixels.
std::atomic<int> ocrActivity{SL_SCORE_SEARCHING},ocrInterval{90};
std::atomic<int64_t> lastScanMs{0};
std::atomic<bool> detailBoost{false};
Clock::time_point searchStarted{},lastConfirmed{},recoveryUntil{},nextRecovery{};
int64_t monotonicMs(Clock::time_point t){
    return std::chrono::duration_cast<std::chrono::milliseconds>(t.time_since_epoch()).count();
}
void resetCadence(){
    searchStarted=Clock::now();lastConfirmed={};recoveryUntil={};nextRecovery={};
    lastScanMs.store(monotonicMs(searchStarted));ocrActivity.store(SL_SCORE_SEARCHING);ocrInterval.store(90);
}
void observeCadence(Clock::time_point now,bool candidate,bool confirmed){
    lastScanMs.store(monotonicMs(now));
    if(confirmed)lastConfirmed=now;
    const auto age=now-(lastConfirmed==Clock::time_point{}?searchStarted:lastConfirmed);
    if(confirmed||(lastConfirmed!=Clock::time_point{}&&age<std::chrono::milliseconds(600))){
        ocrActivity.store(SL_SCORE_ACTIVE);ocrInterval.store(90);return;
    }
    const bool missing=age>=std::chrono::seconds(3);
    ocrActivity.store(missing?SL_SCORE_MISSING:SL_SCORE_SEARCHING);
    // A plausible observation during a slow search gets a short burst to
    // confirm it. Cool down between unsuccessful bursts on moving scenery.
    if(candidate&&missing&&now>=nextRecovery){
        recoveryUntil=now+std::chrono::seconds(1);nextRecovery=now+std::chrono::seconds(3);
    }
    ocrInterval.store(age<std::chrono::milliseconds(600)||now<recoveryUntil?90:missing?500:200);
}
std::condition_variable detailReady;
std::array<uint8_t,SL_SCORE_CONFIG_V3_SIZE> config=[]{
    std::array<uint8_t,SL_SCORE_CONFIG_V3_SIZE> a{}; a[0]=3; return a;
}();
int configSize=SL_SCORE_CONFIG_V3_SIZE;
int zoneCount(int size){return size==SL_SCORE_CONFIG_V3_SIZE?10:4;}
int zoneOffset(int slot){return slot<4?3+17*slot:196+17*(slot-4);}
int geomOffset(int block){return block<5?71+25*block:298+25*(block-5);}
int diagIndex(int group,int slot){return slot<4?5+4*group+slot:17+6*group+slot-4;}
std::array<Zone,SL_SCORE_COUNT> zones{};
std::array<Reading,SL_SCORE_COUNT> readings{};
std::array<int,SL_SCORE_COUNT> previewChannels{},previewInverts{};
Clock::time_point lastFrame{};
std::array<int32_t,SL_SCORE_DIAGNOSTIC_SIZE> diagnostics{};
std::array<std::array<uint8_t,SL_SCORE_PREVIEW_SIZE>,SL_SCORE_COUNT> previews{};
struct DetailPreview {
    int w=0,h=0;
    std::array<uint8_t,SL_SCORE_DETAIL_MAX_PIXELS> pixels{};
    std::array<int32_t,SL_SCORE_PREVIEW_INFO> info{};
    Clock::time_point captured{};
};
std::array<DetailPreview,SL_SCORE_COUNT> detailPreviews{};
std::array<bool,SL_SCORE_COUNT> detailRequested{};
DetailPreview detailTransfer{};
int32_t detailToken=0,nextDetailToken=0;
Clock::time_point detailExpires{};
void clearDetail(){for(auto& p:detailPreviews)p.w=p.h=0;detailRequested={};detailBoost.store(false);detailToken=0;detailReady.notify_all();}
void resetDiagnostics(){diagnostics={};previews={};previewChannels={};previewInverts={};clearDetail();for(int i=0;i<SL_SCORE_COUNT;++i)diagnostics[diagIndex(0,i)]=-1;}
int confirmedValue(int slot,Clock::time_point now){
    const auto& r=readings[slot];
    // Scores/period may remain visible briefly during unreadable live frames,
    // but no value survives loss of live frames or an orientation change.
    auto hold=(slot==2||slot>=4)?std::chrono::milliseconds(1500):std::chrono::milliseconds(5000);
    return config[1]&&diagnostics[4]==1&&now-lastFrame<std::chrono::milliseconds(1200)&&now-r.last<hold?r.value:-1;
}

int nibble(const uint8_t* p,int n){int x=0;for(int i=0;i<n;++i){if(p[i]>15)return -1;x=(x<<4)|p[i];}return x;}
bool decodePerspective(const uint8_t* p,Perspective& out){
    if(p[0]>1)return false;
    if(!p[0])return true;
    auto& q=out.points;
    for(int i=0;i<4;i++){
        int x=nibble(p+1+i*6,3),y=nibble(p+4+i*6,3);
        if(x<0||y<0||x>1000||y>1000)return false;
        q[i]={x/1000.,y/1000.};
    }
    // Reject crossing, collapsed, reversed or nearly collinear polygons.
    for(int i=0;i<4;i++){
        const auto& a=q[i];const auto& b=q[(i+1)%4];const auto& c=q[(i+2)%4];
        if(std::hypot(b.x-a.x,b.y-a.y)<.008||
           (b.x-a.x)*(c.y-b.y)-(b.y-a.y)*(c.x-b.x)<=.00001)return false;
    }
    const double dx1=q[1].x-q[2].x,dx2=q[3].x-q[2].x,dx3=q[0].x-q[1].x+q[2].x-q[3].x;
    const double dy1=q[1].y-q[2].y,dy2=q[3].y-q[2].y,dy3=q[0].y-q[1].y+q[2].y-q[3].y;
    const double determinant=dx1*dy2-dx2*dy1;
    if(std::abs(determinant)<1e-8)return false;
    out.g=(dx3*dy2-dx2*dy3)/determinant;out.h=(dx1*dy3-dx3*dy1)/determinant;
    if(1+out.g<.02||1+out.h<.02||1+out.g+out.h<.02)return false;
    out.a=q[1].x-q[0].x+out.g*q[1].x;out.b=q[3].x-q[0].x+out.h*q[3].x;out.c=q[0].x;
    out.d=q[1].y-q[0].y+out.g*q[1].y;out.e=q[3].y-q[0].y+out.h*q[3].y;out.f=q[0].y;
    out.enabled=true;return true;
}
bool decode(const uint8_t* p,int size,std::array<Zone,SL_SCORE_COUNT>& out,std::array<Perspective,11>& geom){
    if(!p||!((size==SL_SCORE_CONFIG_SIZE&&p[0]==1)||(size==SL_SCORE_CONFIG_V2_SIZE&&p[0]==2)||(size==SL_SCORE_CONFIG_V3_SIZE&&p[0]==3))||p[1]>1||p[2]>2)return false;
    if(size>=SL_SCORE_CONFIG_V2_SIZE){
        for(int i=0;i<zoneCount(size)+1;i++)if(!decodePerspective(p+geomOffset(i),geom[i]))return false;
        if(!p[2]&&std::any_of(geom.begin(),geom.end(),[](auto& g){return g.enabled;}))return false;
    }
    bool any=false;
    for(int i=0;i<zoneCount(size);++i){
        auto r=p+zoneOffset(i);
        Zone z{nibble(r,3),nibble(r+3,3),nibble(r+6,3),nibble(r+9,3),r[12],nibble(r+13,2),r[15],r[16]&1,r[16]>>1};
        if(z.x<0||z.y<0||z.w<0||z.h<0||z.x+z.w>1000||z.y+z.h>1000||z.digits>4||z.threshold<0||z.channel>4||r[16]>5)return false;
        if(z.digits && (z.w<8||z.h<8||z.threshold<1||z.threshold>254||((i==2||i>=4)&&z.digits<3)))return false;
        if(geom[i+1].enabled&&!z.digits)return false;
        any|=z.digits!=0;
        out[i]=z;
    }
    return !p[1]||any;
}
int clamp8(int x){return std::clamp(x,0,255);}
struct Frame {
    const uint8_t *p,*u,*v;
    int w,h,row,pixel,ur,up,vr,vp,fmt,rot;
    const Perspective* board=nullptr;const Perspective* local=nullptr;
    int virtualW=0,virtualH=0;
    int rawW()const{return rot%180?h:w;} int rawH()const{return rot%180?w:h;}
    int ow()const{return virtualW?virtualW:rawW();} int oh()const{return virtualH?virtualH:rawH();}
    int sample(int x,int y,int channel)const{
        if(board||local){
            Point point{(x+.5)/ow(),(y+.5)/oh()};
            if(local)point=local->map(point.x,point.y);
            if(board)point=board->map(point.x,point.y);
            x=std::clamp(int(point.x*rawW()),0,rawW()-1);
            y=std::clamp(int(point.y*rawH()),0,rawH()-1);
        }
        return rawSample(x,y,channel);
    }
    // A small, distant display loses strokes when a rectified coordinate
    // is rounded twice. Interpolate directly in the original sensor frame.
    int linearSample(double x,double y,int channel)const{
        Point point{x/ow(),y/oh()};
        if(local)point=local->map(point.x,point.y);
        if(board)point=board->map(point.x,point.y);
        double px=std::clamp(point.x*rawW()-.5,0.,double(rawW()-1));
        double py=std::clamp(point.y*rawH()-.5,0.,double(rawH()-1));
        int ix=int(px),iy=int(py),jx=std::min(ix+1,rawW()-1),jy=std::min(iy+1,rawH()-1);
        double dx=px-ix,dy=py-iy;
        double a=rawSample(ix,iy,channel)*(1-dx)+rawSample(jx,iy,channel)*dx;
        double b=rawSample(ix,jy,channel)*(1-dx)+rawSample(jx,jy,channel)*dx;
        return int(std::lround(a*(1-dy)+b*dy));
    }
    int rawSample(int x,int y,int channel)const{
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
        if(channel==4)return std::max(0,r-std::max(g,b));
        if(channel==5)return std::max(0,g-std::max(r,b));
        if(channel==6)return std::max(0,b-std::max(r,g));
        return channel==1?r:channel==2?g:channel==3?b:luma;
    }
};
// Only transform the sample coordinates, never allocate a rectified video
// frame or change the NDI sender. Local quadrilaterals compose with the board.
Frame boardFrame(Frame raw){
    if(geometry[0].enabled){raw.board=&geometry[0];raw.virtualW=raw.board->width(raw.rawW(),raw.rawH());raw.virtualH=raw.board->height(raw.rawW(),raw.rawH());}
    return raw;
}
Frame zoneFrame(Frame board,int slot,Zone& z){
    if(geometry[slot+1].enabled){
        const auto& q=geometry[slot+1];int w=q.width(board.ow(),board.oh()),h=q.height(board.ow(),board.oh());
        board.local=&q;board.virtualW=w;board.virtualH=h;
        z.x=z.y=0;z.w=z.h=1000;
    }
    return board;
}
// Fixed-size sampling makes recognition independent of the camera resolution.
// All calculations are deterministic: colour contrast, projections, seven segments.
constexpr int GW=40, GH=64, GS=GW*GH;
using Cell=std::array<uint8_t,GS>;
using Cells=std::array<Cell,4>;
constexpr int masks[10]={0x3f,0x06,0x5b,0x4f,0x66,0x6d,0x7d,0x07,0x7f,0x6f};

int automaticThreshold(const Cells& cells,int digits,int minContrast,int minFractionDivisor=50){
    std::array<int,256> histogram{};
    int sum=0,total=digits*GS;
    for(int d=0;d<digits;++d)for(auto v:cells[d]){++histogram[v];sum+=v;}
    int lowCount=0,lowSum=0,best=-1;double bestScore=0;
    for(int t=0;t<255;++t){
        lowCount+=histogram[t];lowSum+=t*histogram[t];
        int highCount=total-lowCount;
        if(lowCount<total/minFractionDivisor||highCount<total/minFractionDivisor)continue;
        double a=double(lowSum)/lowCount,b=double(sum-lowSum)/highCount;
        if(b-a<minContrast)continue;
        double score=double(lowCount)*highCount*(b-a)*(b-a);
        if(score>bestScore){bestScore=score;best=std::clamp(int((a+b)/2+0.5),t+1,255);}
    }
    return best;
}
int digitFromMask(const Cell& cell,int threshold,bool invert){
    std::array<uint8_t,GS> on{};
    std::array<int,GW> cols{};std::array<int,GH> rows{};
    int count=0;
    for(int y=0;y<GH;++y)for(int x=0;x<GW;++x){
        bool lit=invert?cell[y*GW+x]<threshold:cell[y*GW+x]>=threshold;
        if(lit){on[y*GW+x]=1;cols[x]++;rows[y]++;count++;}
    }
    if(count<GS/60)return -2; // possible leading blank, never a valid last digit
    if(count>GS*3/4)return -1;
    int x0=0,x1=GW-1,y0=0,y1=GH-1;
    while(x0<GW&&cols[x0]<3)++x0;
    while(x1>=0&&cols[x1]<3)--x1;
    while(y0<GH&&rows[y0]<2)++y0;
    while(y1>=0&&rows[y1]<2)--y1;
    if(x1<x0||y1<y0)return -1;
    int w=x1-x0+1,h=y1-y0+1;
    if(h<GH/2||w<2)return -1;
    // Some displays centre a single vertical stroke for the digit 1.
    if(w<=GW*0.38&&count>=w*h/4){
        int longRows=0;
        for(int y=y0;y<=y1;++y){int n=0;for(int x=x0;x<=x1;++x)n+=on[y*GW+x];longRows+=n>=std::max(1,w/5);}
        if(longRows>=h*0.72)return 1;
    }
    if(w<GW*0.30)return -1;
    auto box=[&](double l,double t,double r,double b){
        return std::array<int,4>{x0+int(l*(w-1)),y0+int(t*(h-1)),x0+int(r*(w-1)),y0+int(b*(h-1))};
    };
    auto horizontal=[&](double top,double bottom){
        auto a=box(.23,top,.77,bottom);int strong=0;
        for(int y=a[1];y<=a[3];++y){int n=0;for(int x=a[0];x<=a[2];++x)n+=on[y*GW+x];strong+=n>=std::max(2,int((a[2]-a[0]+1)*.52));}
        return strong>=2?1:strong==0?0:-1;
    };
    auto vertical=[&](double left,double right,double top,double bottom){
        auto a=box(left,top,right,bottom);int strong=0;
        for(int y=a[1];y<=a[3];++y){int n=0;for(int x=a[0];x<=a[2];++x)n+=on[y*GW+x];strong+=n>=std::max(1,int((a[2]-a[0]+1)*.16));}
        double fraction=double(strong)/(a[3]-a[1]+1);
        return fraction>=.60?1:fraction<=.34?0:-1;
    };
    std::array<int,7> segments{horizontal(0,.23),vertical(.68,1,.20,.43),vertical(.68,1,.57,.80),
        horizontal(.77,1),vertical(0,.32,.57,.80),vertical(0,.32,.20,.43),horizontal(.35,.65)};
    int mask=0;for(int i=0;i<7;++i){if(segments[i]<0)return -1;mask|=segments[i]<<i;}
    for(int i=0;i<10;++i)if(mask==masks[i])return i;
    return -1;
}
// Treat the samples as a single horizontal image, detect real blank columns,
// and only split at clearly separated gaps. The expected number of digits
// limits segmentation; no learned templates or inferred replacement values.
int decodeProjection(const Cells& cells,int digits,int slot,int threshold,bool invert,bool& reliable,bool fullClock=false){
    reliable=false;
    if(digits<2||threshold<1||threshold>255)return -1;
    const int width=digits*GW;
    int colonFirst=-1,colonLast=-1;
    auto lit=[&](int x,int y){
        if(colonFirst>=0&&x>=colonFirst&&x<=colonLast)return false;
        int v=cells[x/GW][y*GW+x%GW];
        return invert?v<threshold:v>=threshold;
    };
    std::array<int,4*GW> projection{};
    for(int x=0;x<width;++x)for(int y=0;y<GH;++y)projection[x]+=lit(x,y);
    if(fullClock){
        // Locate the separator by its short, narrow two-dot silhouette.
        // Its x position is not assumed to be a fixed half-digit gap.
        int matches=0,foundFirst=-1,foundLast=-1;
        double expected=double(digits-2)/digits;
        for(int x=0;x<width;){
            if(projection[x]<2){++x;continue;}
            int a=x;while(x<width&&projection[x]>=2)++x;
            int b=x-1,span=b-a+1;
            double center=(a+b+1)*.5/width;
            if(span>GW*.55||center<expected-.22||center>expected+.22)continue;
            std::array<int,GH> rows{};
            for(int j=0;j<GH;++j)for(int k=a;k<=b;++k)rows[j]+=lit(k,j);
            int y0=0,y1=GH-1;
            while(y0<GH&&rows[y0]==0)++y0;
            while(y1>=0&&rows[y1]==0)--y1;
            if(y1-y0<GH*.12||y0<GH*.13||y1>GH*.88||y1-y0>GH*.70)continue;
            int groups=0,lastEnd=-1;bool valid=true;
            for(int j=y0;j<=y1;){
                if(!rows[j]){++j;continue;}
                int start=j;while(j<=y1&&rows[j])++j;
                if(j-start<2)continue;
                if(lastEnd>=0&&start-lastEnd<2){valid=false;break;}
                ++groups;lastEnd=j-1;
            }
            // On a slanted or slightly defocused display the two dots can touch
            // in the threshold mask. Their combined mark is still short and
            // isolated, unlike a digit. The digit partition below additionally
            // requires it to fall between minutes and seconds.
            bool compactMark=groups==1&&y1-y0<=GH*.40&&span<=GW*.38&&y0>=GH*.22;
            if(valid&&(groups==2||compactMark)){foundFirst=a;foundLast=b;++matches;}
        }
        if(matches!=1)return -1;
        colonFirst=foundFirst;colonLast=foundLast;
        std::fill(projection.begin()+colonFirst,projection.begin()+colonLast+1,0);
    }
    int left=0,right=width-1;
    while(left<width&&projection[left]<3)++left;
    while(right>=0&&projection[right]<3)--right;
    if(left>=right)return -1;
    struct Gap {int first,last;int width()const{return last-first+1;}};
    std::array<Gap,4*GW> gaps{};
    int count=0;
    for(int x=left;x<=right;){
        if(projection[x]>=3){++x;continue;}
        int start=x;
        while(x<=right&&projection[x]<3)++x;
        if(x-start>=2)gaps[count++]={start,x-1};
    }
    const int cuts=digits-1;
    if(count<cuts)return -1;
    std::sort(gaps.begin(),gaps.begin()+count,[](const Gap& a,const Gap& b){return a.width()>b.width();});
    // A cut must be a true space, not a short gap between LED segments.
    // Where several similar gaps compete, keep the old conservative fixed
    // cell decoder instead of splitting a digit into unrelated strokes.
    if(gaps[cuts-1].width()<3)return -1;
    if(count>cuts&&gaps[cuts-1].width()<gaps[cuts].width()+2)return -1;
    std::sort(gaps.begin(),gaps.begin()+cuts,[](const Gap& a,const Gap& b){return a.first<b.first;});
    if(fullClock){
        const auto& separator=gaps[digits-3];
        if(separator.first>colonFirst||separator.last<colonLast)return -1;
    }
    std::array<int,4> a{},b{};
    for(int d=0;d<digits;++d){
        a[d]=d==0?left:gaps[d-1].last+1;
        b[d]=d==cuts?right:gaps[d].first-1;
        int g=b[d]-a[d]+1;
        if(g<2||g>GW*1.50)return -1;
    }
    // A marked partition is authoritative: a failed glyph must not be
    // replaced by a conflicting fixed-cell interpretation.
    reliable=true;
    int result=0;
    for(int d=0;d<digits;++d){
        int span=b[d]-a[d]+1;
        Cell normalized{};
        // Preserve the actual width of a slim digit (especially a centred
        // 1), but fit a wider glyph into a single analysis cell.
        int inner=std::min(GW-2,span);
        if(span<=GW*0.42)inner=std::min(inner,int(GW*.35));
        int offset=(GW-inner)/2;
        for(int y=0;y<GH;++y)for(int x=0;x<inner;++x){
            int src=a[d]+std::min(span-1,int((x+.5)*span/inner));
            normalized[y*GW+offset+x]=lit(src,y)?255:0;
        }
        int digit=digitFromMask(normalized,128,false);
        if(digit<0)return -1;
        result=result*10+digit;
    }
    return slot==2&&result%100>=60?-1:result;
}
int decodeCells(const Cells& cells,int digits,int slot,int threshold,bool invert){
    if(threshold<1||threshold>255)return -1;
    bool reliable=false;
    int projected=decodeProjection(cells,digits,slot,threshold,invert,reliable);
    if(reliable)return projected;
    int result=0;
    for(int d=0;d<digits;++d){
        int digit=digitFromMask(cells[d],threshold,invert);
        if(digit==-2&&result==0&&d<digits-1&&slot!=2)digit=0;
        if(digit<0)return -1;
        result=result*10+digit;
    }
    return slot==2&&result%100>=60?-1:result;
}
int stableDecode(const Cells& cells,int digits,int slot,int threshold,bool invert,bool fullClock,int& thresholdUsed,int step=8){
    int candidate=-1,votes=0;thresholdUsed=threshold;
    if(threshold<1||threshold>254)return -1;
    for(int delta:{0,-step,step,-2*step,2*step}){
        int t=threshold+delta;if(t<1||t>254)continue;
        int value=-1;
        if(fullClock){bool reliable=false;value=decodeProjection(cells,digits,slot,t,invert,reliable,true);}
        else value=decodeCells(cells,digits,slot,t,invert);
        if(value<0)continue;
        if(candidate<0){candidate=value;thresholdUsed=t;}
        else if(candidate!=value)return -1; // do not choose between disagreeing reads
        ++votes;
    }
    return votes>=2?candidate:-1;
}
// A dim but visible inactive LED can make every bar appear lit at a
// permissive threshold (13 -> 88). Split the foreground only when it has
// two well-separated intensity populations; do not ban genuine 7 or 8.
// Inspect every decimal position, including the tens of a score.
bool containsSuspect(int value){for(;value>0;value/=10)if(value%10==8||value%10==7)return true;return false;}
bool explainsDigit(int weak,int strong){return weak==strong||weak==8||(weak==7&&strong==1);}
bool changesOnlySuspects(int weak,int strong){
    if(weak<0||strong<0)return false;
    do{if(!explainsDigit(weak%10,strong%10))return false;weak/=10;strong/=10;}while(weak||strong);
    return true;
}
// Only these visually plausible upward confusions are subject to an extra
// confirmation. Real corrections/jumps remain possible on sustained reads.
bool suspectedJump(int before,int after){
    if(before<0||after<=before)return false;
    bool changed=false;
    do{
        int a=before%10,b=after%10;
        if(a!=b){
            if(!((a==1&&b==7)||(a==2&&b==8)))return false;
            changed=true;
        }
        before/=10;after/=10;
    }while(before||after);
    return changed;
}
int selectiveThreshold(const Cells& cells,int digits,int threshold,bool invert){
    const int cutoff=invert?256-threshold:threshold;
    std::array<int,256> histogram{};int count=0,sum=0;
    for(int d=0;d<digits;++d)for(int v:cells[d]){
        if(invert)v=255-v;
        if(v>=cutoff){++histogram[v];++count;sum+=v;}
    }
    const int minCount=std::max(digits*GS/100,count/12);
    if(count<2*minCount)return -1;
    int lowCount=0,lowSum=0,best=-1;double bestScore=0;
    for(int t=cutoff;t<255;++t){
        lowCount+=histogram[t];lowSum+=t*histogram[t];
        int highCount=count-lowCount;
        if(lowCount<minCount||highCount<minCount)continue;
        double low=double(lowSum)/lowCount,high=double(sum-lowSum)/highCount;
        if(high-low<28)continue;
        int split=int((low+high)*.5+.5);
        if(split<cutoff+12||split>247)continue;
        // A valley is necessary: a continuous illumination gradient or
        // anti-aliased edge is not evidence that entire segments are off.
        int valley=0;for(int v=split-6;v<=split+6;++v)valley+=histogram[v];
        if(valley>count/16)continue;
        double score=double(lowCount)*highCount*(high-low)*(high-low);
        if(score>bestScore){bestScore=score;best=split;}
    }
    return best<0?-1:invert?256-best:best;
}
int refineSegmentDigits(const Cells& cells,int digits,int slot,int value,bool invert,bool fullClock,int& usedThreshold){
    if(slot==2||!containsSuspect(value))return value;
    int selective=selectiveThreshold(cells,digits,usedThreshold,invert);
    if(selective<0)return value;
    int actual=selective;
    int strong=stableDecode(cells,digits,slot,selective,invert,fullClock,actual,4);
    // Replace a ghosted 8 or 7 only with a stronger, independently stable digit.
    // If the evidence is contradictory retain the last confirmed reading.
    if(strong<0||!changesOnlySuspects(value,strong))return -1;
    usedThreshold=actual;return strong;
}
// A single global cutoff can mistake a dim 2 for 8 or a 1 for 7,
// especially beside a brighter digit. Validate
// each fixed physical digit independently instead of guessing a number.
int localSegmentScore(const Cells& cells,int digits,int weak,bool invert){
    if(digits<2||digits>3||weak<0)return -1;
    int result=0;
    for(int d=0;d<digits;++d){
        Cells single{};single[0]=cells[d];
        const int cutoff=automaticThreshold(single,1,35);
        if(cutoff<=0)return -1;
        int actual=cutoff;
        int value=stableDecode(single,1,0,cutoff,invert,false,actual);
        if(value<0){
            // The threshold votes may straddle the dim/bright split.
            // Only retry if the nominal mask is a valid 7 or 8.
            int suspect=decodeCells(single,1,0,cutoff,invert);
            if(!containsSuspect(suspect))return -1;
            actual=cutoff;
            value=refineSegmentDigits(single,1,0,suspect,invert,false,actual);
            if(value==suspect)return -1;
        }else value=refineSegmentDigits(single,1,0,value,invert,false,actual);
        if(value<0)return -1;
        // A physically blank or split cell never implies a digit.
        if(d==0&&value==0&&!(digits==2&&weak==7))return -1;
        result=result*10+value;
    }
    if(result==weak)return -1;
    // The local reading must explain every already identified digit.
    // A missing leading digit, ghosted 8 or ghosted 7 may change, nothing else.
    int a=weak,b=result;
    while(a>0){
        if(!explainsDigit(a%10,b%10))return -1;
        a/=10;b/=10;
    }
    if(weak==0)return -1;
    return result;
}
// Graphic scoreboards use regular font glyphs, not necessarily seven
// segments. This independent fallback segments connected silhouettes and
// compares them against fixed, freely rendered numeral bitmaps. No model,
// training, dictionary, or guesses from previous scores are involved.
constexpr int TW=4*GW, TH=GH, TS=TW*TH;
struct TextComponent {int x0=TW,y0=TH,x1=-1,y1=-1,area=0,label=0;
    int width()const{return x1-x0+1;} int height()const{return y1-y0+1;}
};
using TextMask=std::array<uint16_t,TS>;
int bits(uint32_t x){return __builtin_popcount(x);}
uint32_t spread(uint32_t row){return (row|(row<<1)|(row>>1))&((1u<<score_digits::W)-1);}
int glyphHoles(const score_digits::Glyph& glyph,bool score=false,bool* validEight=nullptr){
    using namespace score_digits;
    std::array<uint8_t,W*H> seen{};
    std::array<int,W*H> queue{};
    int holes=0;
    double upper=100,lower=-1;bool tiny=false;
    for(int pt=0;pt<W*H;++pt){
        if(seen[pt]||(glyph[pt/W]&(1u<<(pt%W))))continue;
        int head=0,tail=0,sumY=0;bool edge=false;
        queue[tail++]=pt;seen[pt]=1;
        while(head<tail){
            int pos=queue[head++],x=pos%W,y=pos/W;sumY+=y;
            edge|=x==0||x==W-1||y==0||y==H-1;
            for(int q=0;q<4;++q){
                int nx=x+(q==0?1:q==1?-1:0),ny=y+(q==2?1:q==3?-1:0);
                if(nx<0||nx>=W||ny<0||ny>=H)continue;
                int next=ny*W+nx;if(seen[next]||(glyph[ny]&(1u<<nx)))continue;
                seen[next]=1;queue[tail++]=next;
            }
        }
        if(!edge&&tail>=4){
            ++holes;double cy=double(sumY)/tail/H;
            upper=std::min(upper,cy);lower=std::max(lower,cy);
            tiny|=tail<7;
        }
    }
    if(validEight)*validEight=!score||(holes==2&&!tiny&&upper<.49&&lower>.51&&lower-upper>=.22);
    return holes;
}
int classifyText(const TextMask& labels,const TextComponent& c,bool score){
    using namespace score_digits;
    Glyph glyph{},dilated{};
    for(int y=0;y<H;++y)for(int x=0;x<W;++x){
        int n=0;
        for(double oy:{.25,.75})for(double ox:{.25,.75}){
            int sx=c.x0+std::min(c.width()-1,int((x+ox)*c.width()/W));
            int sy=c.y0+std::min(c.height()-1,int((y+oy)*c.height()/H));
            n+=labels[sy*TW+sx]==c.label;
        }
        if(n>=2)glyph[y]|=1u<<x;
    }
    int area=0;
    for(int y=0;y<H;++y){
        area+=bits(glyph[y]);
        dilated[y]=spread(glyph[y])|(y?glyph[y-1]:0)|(y+1<H?glyph[y+1]:0);
    }
    if(area<H*W/12||area>H*W*.92)return -1;
    bool validEight=false;int holes=glyphHoles(glyph,score,&validEight);
    // A thick 5 can overlap a 6 very closely; enclosed counters are
    // topological features and must agree irrespective of stroke weight.
    std::array<double,10> distances;distances.fill(1);
    for(const auto& family:templates)for(int d=0;d<10;++d){
        if((d==0||d==6||d==9)?holes!=1:d==8?(holes!=2||!validEight):d==4?holes>1:holes!=0)continue;
        const auto& ref=family[d];int total=area,overlap=0,far=0;
        for(int y=0;y<H;++y){
            uint32_t r=ref[y];
            uint32_t rDilated=spread(r)|(y?ref[y-1]:0)|(y+1<H?ref[y+1]:0);
            total+=bits(r);overlap+=bits(r&glyph[y]);
            far+=bits(glyph[y]&~rDilated)+bits(r&~dilated[y]);
        }
        double cost=(.72*(total-2*overlap)+.28*far)/total;
        distances[d]=std::min(distances[d],cost);
    }
    int best=0;for(int d=1;d<10;++d)if(distances[d]<distances[best])best=d;
    double second=1;for(int d=0;d<10;++d)if(d!=best)second=std::min(second,distances[d]);
    // Reject unfamiliar or ambiguous silhouettes rather than forcing a match.
    return distances[best]<=.23&&second-distances[best]>=.026?best:-1;
}

int textAtThreshold(const Cells& cells,int maxDigits,int slot,int threshold,bool invert,double aspectScale,int& countSeen,bool& merged){
    TextMask labels{};
    int active=0;
    constexpr uint16_t unseen=65535;
    for(int y=0;y<TH;++y)for(int x=0;x<TW;++x){
        int v=cells[x/GW][y*GW+x%GW];
        if(invert?v<threshold:v>=threshold){labels[y*TW+x]=unseen;++active;}
    }
    // Wrong polarity fills the background; a genuinely blank zone contains
    // no useful connected glyphs.
    if(active<TS/100||active>TS*.65)return -1;
    std::array<int,TS> queue{};
    std::array<TextComponent,4> glyphs{};
    std::array<TextComponent,12> marks{};
    int count=0,markCount=0,garbage=0,label=0,totalGlyphArea=0;
    for(int idx=0;idx<TS;++idx){
        if(labels[idx]!=unseen)continue;
        TextComponent c;c.label=++label;
        int head=0,tail=0;queue[tail++]=idx;labels[idx]=uint16_t(label);
        while(head<tail){
            int pt=queue[head++],x=pt%TW,y=pt/TW;
            ++c.area;c.x0=std::min(c.x0,x);c.x1=std::max(c.x1,x);
            c.y0=std::min(c.y0,y);c.y1=std::max(c.y1,y);
            for(int dy=-1;dy<=1;++dy)for(int dx=-1;dx<=1;++dx){
                int nx=x+dx,ny=y+dy;if(nx<0||nx>=TW||ny<0||ny>=TH)continue;
                int next=ny*TW+nx;if(labels[next]==unseen){labels[next]=uint16_t(label);queue[tail++]=next;}
            }
        }
        if(c.height()>=TH*.45&&c.width()>=3&&c.area>=c.height()*2){
            int sides=(c.x0==0)+(c.x1==TW-1)+(c.y0==0)+(c.y1==TH-1);
            if(sides>=3)return -1;
            // Do not stretch two joined glyphs into one normalized numeral.
            // A broad blob in an ordinary score may otherwise look like 8.
            // Physical aspect, not the fixed 160 x 64 sampling aspect.
            if(slot<2&&sides<=2&&c.width()*aspectScale>c.height()*.98){merged=true;return -1;}
            if(count>=maxDigits||count>=4){countSeen=count+1;return -1;}
            glyphs[count++]=c;totalGlyphArea+=c.area;
        }else if(c.area>=4&&markCount<int(marks.size())){
            marks[markCount++]=c;
        }else garbage+=c.area;
    }
    countSeen=count;
    if(!count||(slot==2&&count<3))return -1;
    for(int i=1;i<count;++i)for(int j=i;j>0&&glyphs[j].x0<glyphs[j-1].x0;--j)std::swap(glyphs[j],glyphs[j-1]);
    int maxHeight=0;for(int d=0;d<count;++d)maxHeight=std::max(maxHeight,glyphs[d].height());
    for(int d=0;d<count;++d){
        const auto& g=glyphs[d];
        if(g.height()<maxHeight*.70||std::abs(g.y0+g.y1-glyphs[0].y0-glyphs[0].y1)>TH*.33||
           (d&&g.x0<=glyphs[d-1].x1))return -1;
    }
    // A real clock needs punctuation between minutes and the last two
    // glyphs. Accept separate dots and a compact mark where they touch.
    int dots=0,top=TH,bottom=-1;
    for(int m=0;m<markCount;++m){
        const auto& c=marks[m];
        if(slot==2&&c.x0>glyphs[count-3].x1&&c.x1<glyphs[count-2].x0&&
           c.height()<=maxHeight*.50&&c.width()<=TW*.12&&c.area>=4){
            ++dots;top=std::min(top,c.y0);bottom=std::max(bottom,c.y1);
        }else garbage+=c.area;
    }
    if(slot==2&&(dots<1||dots>2||bottom-top<maxHeight*.11||bottom-top>maxHeight*.78))return -1;
    if(garbage>std::max(18,totalGlyphArea/9))return -1;
    int value=0;
    for(int d=0;d<count;++d){
        if(slot<2){
            // Reject severe defocus: a closed counter may become an
            // indistinguishable solid stroke. Measure contrast at the
            // component boundary, before resizing it into a template.
            const auto& g=glyphs[d];int total=0,edges=0;
            auto intensity=[&](int x,int y){return int(cells[x/GW][y*GW+x%GW]);};
            for(int y=g.y0;y<=g.y1;++y)for(int x=g.x0;x<=g.x1;++x){
                if(labels[y*TW+x]!=g.label)continue;
                for(int q=0;q<4;++q){
                    int nx=x+(q==0?1:q==1?-1:0),ny=y+(q==2?1:q==3?-1:0);
                    if(nx<0||nx>=TW||ny<0||ny>=TH||labels[ny*TW+nx]==g.label)continue;
                    total+=std::abs(intensity(x,y)-intensity(nx,ny));++edges;
                }
            }
            if(edges&&total<edges*8)return -1;
        }
        int digit=classifyText(labels,glyphs[d],slot<2);if(digit<0)return -1;
        value=value*10+digit;
    }
    return slot==2&&value%100>=60?-1:value;
}
// A bright narrow 1 can dominate global thresholding while the trailing
// zero is dimmer. Re-check the rejected intensity population only when a
// single 1 was confirmed and the zone can contain more than one digit.
// Never append a guessed zero: it must decode as a complete glyph repeatedly.
int recoverTrailingZero(const Cells& raw,int maxDigits,int slot,int threshold,bool invert,double aspectScale,int& usedThreshold){
    const int lower=selectiveThreshold(raw,4,threshold,!invert);
    if(lower<1||lower>254||(!invert&&lower>=threshold)||(invert&&lower<=threshold))return -1;
    int bgCount=0,bgSum=0,dimCount=0,dimSum=0;
    const int brightCut=invert?256-threshold:threshold;
    const int dimCut=invert?256-lower:lower;
    for(const auto& cell:raw)for(int v:cell){
        if(invert)v=255-v;
        if(v<dimCut){++bgCount;bgSum+=v;}
        else if(v<brightCut){++dimCount;dimSum+=v;}
    }
    if(!bgCount||!dimCount)return -1;
    const bool enoughContrast=double(dimSum)/dimCount-double(bgSum)/bgCount>=45;
    int votes=0;
    for(int delta:{0,-4,4,-8,8}){
        int t=lower+delta;if(t<1||t>254)continue;
        int count=0;bool merged=false;
        int value=textAtThreshold(raw,maxDigits,slot,t,invert,aspectScale,count,merged);
        if(value==10&&count==2){if(!votes)usedThreshold=t;++votes;}
        else if(value>=0&&value!=1)return -1;
    }
    return votes>=3?(enoughContrast?10:-2):-1;
}
int recognizeText(const Frame& f,const Zone& z,int slot,int& usedThreshold,int& mode,bool interpolate=false,bool penalty=false){
    // Use the entire zone with equal physical sampling even when the score
    // has fewer digits than the configured maximum.
    Cells raw{};
    double x=z.x*f.ow()/1000.0,y=z.y*f.oh()/1000.0,w=z.w*f.ow()/1000.0,h=z.h*f.oh()/1000.0;
    for(int j=0;j<TH;++j)for(int k=0;k<TW;++k)
        raw[k/GW][j*GW+k%GW]=interpolate?f.linearSample(x+(k+.5)*w/TW,y+(j+.5)*h/TH,z.channel):f.sample(int(x+(k+.5)*w/TW),int(y+(j+.5)*h/TH),z.channel);
    int threshold=automaticThreshold(raw,4,slot<2?45:25,200);if(threshold<=0)return -1;
    int candidate=-1,votes=0,chosenMode=0,chosenThreshold=threshold,candidateDigits=0,selectiveVotes=0;
    int widestCount[2]={},mergedCount[2]={};
    double aspectScale=(w/TW)/(h/TH);
    for(bool invert:{z.invert!=0,z.invert==0}){
        for(int delta:{0,-8,8,-16,16}){
            int t=threshold+delta;if(t<1||t>254)continue;
            int countSeen=0;bool merged=false;
            int value=textAtThreshold(raw,z.digits,slot,t,invert,aspectScale,countSeen,merged);
            widestCount[invert]=std::max(widestCount[invert],countSeen);
            mergedCount[invert]+=merged;
            if(value<0)continue;
            if(candidate<0){candidate=value;chosenMode=invert?5:4;chosenThreshold=t;candidateDigits=countSeen;}
            else if(candidate!=value||(slot<2&&candidateDigits!=countSeen)){
                // A plausible but contradictory graphic read must not be
                // passed to the seven-segment classifier as an unrelated digit.
                usedThreshold=chosenThreshold;mode=chosenMode;return -2;
            }
            ++votes;
            // A score must also survive at least one more selective cutoff:
            // a low cutoff alone can fill a counter and disguise a 6 or 8.
            if(invert?delta<=-8:delta>=8)++selectiveVotes;
        }
    }
    if(slot<2){
        // A successful reading of fewer digits than another plausible
        // partition is unsafe. Three threshold votes are required for scores.
        int required=candidateDigits>1?3:2;
        if((votes>0&&selectiveVotes==0)||
           (votes>0&&widestCount[chosenMode==5]>candidateDigits)||
           (votes>0&&mergedCount[chosenMode==5]>0&&votes<required)||
           (votes<required&&(mergedCount[0]>=2||mergedCount[1]>=2||votes>=2))){
            usedThreshold=threshold;mode=chosenMode?chosenMode:(mergedCount[1]>mergedCount[0]?5:4);
            return -2;
        }
        if(votes<required)return -1;
    }else if(votes<2)return -1;
    if(slot<2&&candidate==1&&candidateDigits==1&&z.digits>=2){
        int recoveredThreshold=chosenThreshold;
        int restored=recoverTrailingZero(raw,z.digits,slot,chosenThreshold,chosenMode==5,aspectScale,recoveredThreshold);
        if(restored==-2){usedThreshold=recoveredThreshold;mode=chosenMode;return -2;}
        if(restored==10){candidate=restored;chosenThreshold=recoveredThreshold;}
    }
    if(slot!=2&&containsSuspect(candidate)){
        bool invert=chosenMode==5;
        int selective=selectiveThreshold(raw,4,chosenThreshold,invert);
        if(selective>=0){
            int strong=-1,strongVotes=0;
            for(int delta:{0,-4,4,-8,8}){
                const int t=selective+delta;if(t<1||t>254)continue;
                int count=0;bool merged=false;
                int v=textAtThreshold(raw,z.digits,slot,t,invert,aspectScale,count,merged);
                if(v<0)continue;
                if(count!=candidateDigits||!changesOnlySuspects(candidate,v)||(strong>=0&&strong!=v)){
                    usedThreshold=selective;mode=chosenMode;return -2;
                }
                strong=v;++strongVotes;
            }
            if(strongVotes>=3){candidate=strong;chosenThreshold=selective;}
            // Real graphic text has smooth antialiasing and may not survive
            // a more selective cutoff. Keep the existing stringent votes if
            // the stronger mask provides no competing valid reading.
        }
    }
    // A weak horizontal reflection over a narrow 1 can mimic a 7. A
    // stronger, independently repeatable complete glyph is required before
    // changing it; conflicting readings are left to the playing-time clock.
    if(penalty&&candidate%10==7){
        const bool invert=chosenMode==5;
        int selective=selectiveThreshold(raw,4,chosenThreshold,invert);
        if(selective<0){Cells last{};last[0]=raw[3];selective=selectiveThreshold(last,1,chosenThreshold,invert);}
        if(selective>=0){
            int oneVotes=0,sevenVotes=0;
            for(int delta:{0,-4,4,-8,8}){
                const int t=selective+delta;if(t<1||t>254)continue;
                int count=0;bool merged=false;
                int v=textAtThreshold(raw,z.digits,slot,t,invert,aspectScale,count,merged);
                if(v<0)continue;
                if(count!=candidateDigits||v/10!=candidate/10){usedThreshold=t;mode=chosenMode;return -2;}
                if(v%10==1)++oneVotes;
                else if(v%10==7)++sevenVotes;
                else if(v%10==2){usedThreshold=t;mode=chosenMode;return -2;}
            }
            if(oneVotes>=3&&!sevenVotes){candidate=candidate/10*10+1;chosenThreshold=selective;}
            else if(oneVotes&&sevenVotes){usedThreshold=selective;mode=chosenMode;return -2;}
        }
    }
    usedThreshold=chosenThreshold;mode=chosenMode;
    return candidate;
}
int readZoneSingle(const Frame& f,const Zone& z,int slot,int& usedThreshold,int& mode,bool graphicLocked,bool* exclusiveGraphic,bool adaptive,bool* ambiguous=nullptr,bool penalty=false){
    usedThreshold=0;mode=0;
    if(!z.digits)return -1;
    double x=z.x*f.ow()/1000.0,y=z.y*f.oh()/1000.0,w=z.w*f.ow()/1000.0,h=z.h*f.oh()/1000.0;
    double nominal=w/(z.digits+(slot==2?.5:0));
    // Do not pretend to recover information that is absent from the source.
    // The full clock projection includes the real separator, so it can also
    // use a wider range of distant, tightly framed 3/4 digit displays.
    const bool distantClock=slot==2&&(nominal<12||h<28);
    if(slot==2?(nominal<6||h<14):(nominal<8||h<16)){mode=-1;return -1;}
    if(exclusiveGraphic)*exclusiveGraphic=false;
    if(ambiguous)*ambiguous=false;
    int text=z.engine==1?-1:recognizeText(f,z,slot,usedThreshold,mode,false,penalty);
    if(distantClock&&text==-1&&z.engine!=1)
        text=recognizeText(f,z,slot,usedThreshold,mode,true,penalty);
    const int textThreshold=usedThreshold,textMode=mode;
    if(text==-2&&ambiguous)*ambiguous=true;
    // Explicit mode and the confirmed automatic graphic mode cannot fall
    // through to a different classifier when the image becomes unreadable.
    if(z.engine==2||(z.engine==0&&graphicLocked)){
        if(mode==0)mode=z.invert?5:4;
        return text>=0?text:-1;
    }
    if(text==-2)return -1;
    if(text>=0&&slot==2)return text;
    auto samples=[&](bool fullClock,bool coarse,bool interpolate,Cells& raw,Cells& chroma){
        double cell=fullClock?w/z.digits:nominal;
        for(int d=0;d<z.digits;++d){
            double left=x+(d+(!fullClock&&slot==2&&d>=z.digits-2?.5:0))*cell;
            for(int j=0;j<GH;++j)for(int k=0;k<GW;++k){
                double fx=left+(k+.5)*cell/GW,fy=y+(j+.5)*h/GH;
                if(coarse){
                    // Same full-zone grid as the PTZ diagnostic. A coarser
                    // view may suppress narrow gaps/noise in the LED strokes.
                    int sx=std::clamp(int((fx-x)*SL_SCORE_PREVIEW_W/w),0,SL_SCORE_PREVIEW_W-1);
                    int sy=std::clamp(int((fy-y)*SL_SCORE_PREVIEW_H/h),0,SL_SCORE_PREVIEW_H-1);
                    fx=x+(sx+.5)*w/SL_SCORE_PREVIEW_W;
                    fy=y+(sy+.5)*h/SL_SCORE_PREVIEW_H;
                }
                int px=int(fx),py=int(fy);
                raw[d][j*GW+k]=interpolate?f.linearSample(fx,fy,z.channel):f.sample(px,py,z.channel);
                if(!adaptive&&z.channel>0&&!z.invert)chroma[d][j*GW+k]=interpolate?f.linearSample(fx,fy,z.channel+3):f.sample(px,py,z.channel+3);
            }
        }
    };
    bool correctedSegments=false;
    auto recognize=[&](bool fullClock,bool coarse,bool interpolate=false)->int{
        Cells raw{},chroma{};samples(fullClock,coarse,interpolate,raw,chroma);
        auto decodeAt=[&](const Cells& cells,int t,bool invert,int method){
            usedThreshold=t;mode=method;correctedSegments=false;
            int value=stableDecode(cells,z.digits,slot,t,invert,fullClock,usedThreshold);
            if(value<0&&slot!=2&&!fullClock){
                // Wide threshold voting can straddle the dim/bright split
                // and discard both candidates. Independently validate a
                // stronger reading if the nominal mask contains a suspected 7 or 8.
                usedThreshold=t;
                const int weak=decodeCells(cells,z.digits,slot,t,invert);
                if(containsSuspect(weak)){
                    const int strong=refineSegmentDigits(cells,z.digits,slot,weak,invert,false,usedThreshold);
                    if(strong>=0&&strong!=weak){correctedSegments=true;return strong;}
                }
                return -1;
            }
            int strong=refineSegmentDigits(cells,z.digits,slot,value,invert,fullClock,usedThreshold);
            if(penalty&&strong>=0&&strong%10==7){
                // Validate the suspected 7 on the original intensity samples,
                // rather than changing every trailing seven by fiat. A dim
                // ghost top bar over a 1 disappears at the selective cutoff.
                int selective=selectiveThreshold(cells,z.digits,usedThreshold,invert);
                if(selective<0){Cells last{};last[0]=cells[z.digits-1];selective=selectiveThreshold(last,1,usedThreshold,invert);}
                if(selective>=0){
                    int actual=selective;
                    int alternate=stableDecode(cells,z.digits,slot,selective,invert,fullClock,actual,4);
                    if(alternate>=0&&alternate/10==strong/10&&alternate%10==1){
                        strong=alternate;usedThreshold=actual;
                    }else if(alternate>=0&&alternate!=strong)return -1;
                }
                // Dim lower/middle strokes can hide a 2. A competing full
                // decode at the independently calculated cutoff is ambiguous,
                // not evidence to report a definite 7.
                int adaptiveCutoff=automaticThreshold(cells,z.digits,25);
                if(strong%10==7&&adaptiveCutoff>0&&std::abs(adaptiveCutoff-usedThreshold)>=12){
                    int actual=adaptiveCutoff;
                    int alternate=stableDecode(cells,z.digits,slot,adaptiveCutoff,invert,fullClock,actual,4);
                    if(alternate>=0&&alternate/10==strong/10&&alternate%10==2)return -1;
                }
            }
            correctedSegments=strong>=0&&value>=0&&strong!=value;
            return strong;
        };
        if(!adaptive&&z.channel>0&&!z.invert){
            int t=automaticThreshold(chroma,z.digits,25);
            if(t>0){int value=decodeAt(chroma,t,false,2);if(value>=0)return value;}
        }
        if(!adaptive){
            int value=decodeAt(raw,z.threshold,z.invert,1);
            if(value>=0)return value;
        }
        int t=automaticThreshold(raw,z.digits,25);
        if(t>0)return decodeAt(raw,t,z.invert,3);
        return -1;
    };
    if(slot==2){
        int value=recognize(true,false); // full image, including a real detected colon
        if(value>=0)return value;
        value=recognize(true,true);
        if(value>=0)return value;
        if(distantClock){
            value=recognize(true,false,true);
            if(value>=0)return value;
        }
    }
    // Backward-compatible layout for scoreboards with fixed-width positions
    // and clocks whose colon is blank or whose dots cannot be isolated.
    int value=recognize(false,false);
    if(value<0)value=recognize(false,true);
    if(value<0&&distantClock)value=recognize(false,false,true);
    if(slot<2&&z.engine!=2&&!graphicLocked){
        // Independently validate a fixed-width display only if the global
        // read contains a suspected 7/8 or has lost a leading digit. Keep real 71/81.
        const int weak=text>=0?text:value;
        int limit=1;for(int d=1;d<z.digits;++d)limit*=10;
        if(weak>=0&&(containsSuspect(weak)||weak<limit)){
            Cells raw{},chroma{};samples(false,false,false,raw,chroma);
            int local=localSegmentScore(raw,z.digits,weak,z.invert);
            if(local>=0){
                // If a second global decoder saw a different intact digit,
                // require the local reading to agree with it as well.
                if(value<0||value==local||value==weak||changesOnlySuspects(value,local)){
                    usedThreshold=0;mode=6;return local;
                }
            }
        }
    }
    if(text>=0){
        // A confirmed dim-segment correction overrides an equivalent weak
        // text mask, but not an unrelated or already latched classic font.
        if(correctedSegments&&value>=0&&value!=text&&containsSuspect(text)&&changesOnlySuspects(text,value))return value;
        if(slot<2&&text==1&&value==10)return value; // full independently stable segment read
        // In auto mode, only latch the graphic family after confirmation
        // when there was evidence that the traditional decoder disagrees.
        if(exclusiveGraphic)*exclusiveGraphic=value!=text;
        usedThreshold=textThreshold;mode=textMode;
        return text;
    }
    return value;
}
// Auto channel is a new opt-in config value (4); existing settings 0..3
// retain their manual channel and polarity. Estimate the cleanest channel
// and background polarity on a small grid, before running OCR.
struct ChannelChoice {int channel,contrast,low,high,invert;};
ChannelChoice chooseChannel(const Frame& f,const Zone& z,int channel){
    constexpr int N=24;
    std::array<int,256> hist{},border{};int edges=0;
    for(int j=0;j<N;++j)for(int i=0;i<N;++i){
        int v=f.sample(int((z.x+(i+.5)*z.w/N)*f.ow()/1000.),int((z.y+(j+.5)*z.h/N)*f.oh()/1000.),channel);
        ++hist[v];if(i<2||j<2||i>=N-2||j>=N-2){++border[v];++edges;}
    }
    int low=0,high=255,n=0;
    for(;low<255&&n+hist[low]<N*N/50;++low)n+=hist[low];
    n=0;for(;high>0&&n+hist[high]<N*N/50;--high)n+=hist[high];
    int bright=0;for(int v=(low+high)/2+1;v<256;++v)bright+=border[v];
    return {channel,high-low,low,high,bright>edges/2?1:0};
}
int readZone(const Frame& f,const Zone& z,int slot,int& usedThreshold,int& mode,bool graphicLocked=false,bool* exclusiveGraphic=nullptr,int* actualChannel=nullptr,int* actualInvert=nullptr){
    const bool penalty=slot>=4;
    if(penalty)slot=2;
    if(actualChannel)*actualChannel=z.channel==4?0:z.channel;
    if(actualInvert)*actualInvert=z.invert;
    if(z.channel!=4||!z.digits){
        // No auto-selection for a previously manually configured zone.
        Zone selected=z;if(selected.channel==4)selected.channel=0;
        int value=readZoneSingle(f,selected,slot,usedThreshold,mode,graphicLocked,exclusiveGraphic,false,nullptr,penalty);
        if(actualChannel)*actualChannel=selected.channel+(mode==2?3:0);
        if(actualInvert)*actualInvert=mode==4?0:mode==5?1:selected.invert;
        return value;
    }
    std::array<ChannelChoice,4> choices{};
    for(int i=0;i<4;++i)choices[i]=chooseChannel(f,z,i);
    // Prefer luminance when it has nearly the same contrast as RGB.
    std::stable_sort(choices.begin(),choices.end(),[](const auto& a,const auto& b){
        return a.contrast+(a.channel==0?8:0)>b.contrast+(b.channel==0?8:0);
    });
    usedThreshold=0;mode=0;if(exclusiveGraphic)*exclusiveGraphic=false;
    int tested=0;
    for(const auto& choice:choices){
        if(choice.contrast<25)continue;
        // Similar monochrome channels do not warrant repeating OCR work.
        if(tested&&std::abs(choice.low-choices[0].low)<5&&std::abs(choice.high-choices[0].high)<5&&choice.invert==choices[0].invert)continue;
        if(tested>=2)break;
        ++tested;
        for(int polarity:{choice.invert,1-choice.invert}){
            Zone selected=z;selected.channel=choice.channel;selected.invert=polarity;
            bool exclusive=false,ambiguous=false;int t=0,m=0;
            int value=readZoneSingle(f,selected,slot,t,m,graphicLocked,&exclusive,true,&ambiguous,penalty);
            if(tested==1&&polarity==choice.invert){
                usedThreshold=t;mode=m;
                if(actualChannel)*actualChannel=choice.channel;
                if(actualInvert)*actualInvert=m==4?0:m==5?1:polarity;
            }
            if(value>=0){
                usedThreshold=t;mode=m;if(exclusiveGraphic)*exclusiveGraphic=exclusive;
                if(actualChannel)*actualChannel=choice.channel;
                if(actualInvert)*actualInvert=m==4?0:m==5?1:polarity;
                return value;
            }
            if(ambiguous)return -1;
            // Explicit/latched graphic OCR already checked both polarities.
            if(z.engine==2||graphicLocked)break;
        }
    }
    return -1;
}
void updatePreview(const Frame& f,const Zone& z,int slot){
    auto& out=previews[slot];
    if(!z.digits){out.fill(0);return;}
    int channel=previewChannels[slot];
    for(int j=0;j<SL_SCORE_PREVIEW_H;++j)for(int k=0;k<SL_SCORE_PREVIEW_W;++k){
        int x=int((z.x+(k+.5)*z.w/SL_SCORE_PREVIEW_W)*f.ow()/1000.0);
        int y=int((z.y+(j+.5)*z.h/SL_SCORE_PREVIEW_H)*f.oh()/1000.0);
        out[j*SL_SCORE_PREVIEW_W+k]=uint8_t(f.sample(x,y,channel));
    }
}
void updateDetail(const Frame& f,const Zone& z,int slot){
    auto& detail=detailPreviews[slot];
    if(!z.digits){detail.w=detail.h=0;return;}
    const int channel=previewChannels[slot];
    const double w=z.w*f.ow()/1000.0,h=z.h*f.oh()/1000.0;
    const double scale=std::min({1.0,SL_SCORE_DETAIL_MAX_W/w,SL_SCORE_DETAIL_MAX_H/h});
    detail.w=std::clamp(int(std::round(w*scale)),1,int(SL_SCORE_DETAIL_MAX_W));
    detail.h=std::clamp(int(std::round(h*scale)),1,int(SL_SCORE_DETAIL_MAX_H));
    for(int j=0;j<detail.h;++j)for(int k=0;k<detail.w;++k){
        int x=int((z.x+(k+.5)*z.w/detail.w)*f.ow()/1000.0);
        int y=int((z.y+(j+.5)*z.h/detail.h)*f.oh()/1000.0);
        detail.pixels[j*detail.w+k]=uint8_t(f.sample(x,y,channel));
    }
}
std::array<int32_t,SL_SCORE_PREVIEW_INFO> previewInfo(int slot,Clock::time_point now){
    auto age=diagnostics[0]?std::chrono::duration_cast<std::chrono::milliseconds>(now-lastFrame).count():-1;
    const auto& z=zones[slot];
    return {config[1],diagnostics[0],int32_t(std::clamp<int64_t>(age,-1,2147483647)),diagnostics[1],diagnostics[2],diagnostics[3],diagnostics[4],config[2],z.digits,diagnostics[diagIndex(0,slot)],diagnostics[diagIndex(1,slot)],diagnostics[diagIndex(2,slot)],confirmedValue(slot,now),previewChannels[slot],previewInverts[slot]};
}

}
extern "C" int sl_score_configure(const uint8_t* p,int n){
    std::array<Zone,SL_SCORE_COUNT> next{};std::array<Perspective,11> nextGeometry{};if(!decode(p,n,next,nextGeometry))return 0;
    std::lock_guard<std::mutex> g(mutex);
    ++generation;
    enabledFast.store(false,std::memory_order_release);
    config.fill(0);std::copy(p,p+n,config.begin());configSize=n;zones=next;geometry=nextGeometry;readings={};lastFrame={};resetDiagnostics();resetCadence();
    enabledFast.store(config[1]!=0,std::memory_order_release);return 1;
}
extern "C" int sl_score_config(uint8_t* p,int n){
    if(!p)return 0;
    std::lock_guard<std::mutex> g(mutex);if(n<configSize)return 0;std::copy_n(config.begin(),configSize,p);return configSize;
}
extern "C" int sl_score_enabled(){return enabledFast.load(std::memory_order_acquire);}
extern "C" int sl_score_activity(){
    if(!sl_score_enabled())return SL_SCORE_DISABLED;
    if(monotonicMs(Clock::now())-lastScanMs.load()>=3000)return SL_SCORE_MISSING;
    return ocrActivity.load();
}
extern "C" int sl_score_interval_ms(){return sl_score_enabled()?ocrInterval.load():0;}
extern "C" void sl_score_clear(){std::lock_guard<std::mutex> g(mutex);++generation;readings={};lastFrame={};resetDiagnostics();resetCadence();}
extern "C" void sl_score_diagnostics(int32_t* v,int n){
    if(!v||n<17)return;
    std::lock_guard<std::mutex> g(mutex);std::copy_n(diagnostics.begin(),std::min(n,int(SL_SCORE_DIAGNOSTIC_SIZE)),v);
}
extern "C" int sl_score_preview(int slot,int32_t* info,int n,uint8_t* pixels,int count){
    if(slot<0||slot>=SL_SCORE_COUNT||!info||n<SL_SCORE_PREVIEW_INFO||!pixels||count<SL_SCORE_PREVIEW_SIZE)return 0;
    std::lock_guard<std::mutex> g(mutex);
    if(slot>=zoneCount(configSize))return 0;
    const auto snapshot=previewInfo(slot,Clock::now());
    std::copy(snapshot.begin(),snapshot.end(),info);
    std::copy(previews[slot].begin(),previews[slot].end(),pixels);
    return 1;
}
extern "C" int sl_score_preview_detail(int slot,int32_t* info,int n){
    if(slot<0||slot>=SL_SCORE_COUNT||!info||n<SL_SCORE_DETAIL_INFO)return 0;
    std::unique_lock<std::mutex> g(mutex);
    if(slot>=zoneCount(configSize)||!config[1]||!zones[slot].digits)return 0;
    const auto epoch=generation.load();
    const auto& detail=detailPreviews[slot];
    // Generate the high-resolution preview only when PTZ requests it.
    // Wait without holding the OCR mutex; the video sender never waits here.
    detailRequested[slot]=true;detailBoost.store(true);
    detailReady.wait_for(g,std::chrono::milliseconds(850),[&]{return !detailRequested[slot]||generation.load()!=epoch;});
    if(generation.load()!=epoch)return 0;
    detailRequested[slot]=false;
    detailBoost.store(std::any_of(detailRequested.begin(),detailRequested.end(),[](bool requested){return requested;}));
    if(!detail.w||!detail.h)return 0;
    const auto now=Clock::now();
    std::copy(detail.info.begin(),detail.info.end(),info);
    info[2]=int32_t(std::clamp<int64_t>(std::chrono::duration_cast<std::chrono::milliseconds>(now-detail.captured).count(),0,2147483647));
    detailTransfer=detail;
    nextDetailToken=nextDetailToken==2147483647?1:nextDetailToken+1;
    detailToken=nextDetailToken;detailExpires=now+std::chrono::seconds(15);
    info[15]=detail.w;info[16]=detail.h;info[17]=detailToken;
    return 1;
}
extern "C" int sl_score_preview_detail_page(int32_t token,int offset,uint8_t* pixels,int count){
    if(!pixels||count<1||count>SL_SCORE_DETAIL_PAGE||offset<0||token<=0)return 0;
    std::lock_guard<std::mutex> g(mutex);
    const int size=detailTransfer.w*detailTransfer.h;
    if(token!=detailToken||Clock::now()>=detailExpires||offset>=size)return 0;
    const int length=std::min(count,size-offset);
    std::copy_n(detailTransfer.pixels.data()+offset,length,pixels);
    return length;
}
extern "C" void sl_score_values(int32_t* v,int n){
    if(!v||n<4)return;
    std::lock_guard<std::mutex> g(mutex);const auto now=Clock::now();
    for(int i=0;i<std::min(n,int(SL_SCORE_COUNT));++i)v[i]=confirmedValue(i,now);
}
namespace {
bool validFrame(const uint8_t* p,int w,int h,int row,int pixel,int fmt,int rot){
    return p&&w>=2&&h>=2&&w<=8192&&h<=8192&&fmt>=0&&fmt<=3&&
       (rot==0||rot==90||rot==180||rot==270)&&pixel>=1&&pixel<=16&&
       !(fmt<2&&(pixel<4||row<(w-1)*pixel+4))&&
       !(fmt==2&&((w&1)||row<w*2))&&!(fmt==3&&row<(w-1)*pixel+1);
}
void processFrame(const uint8_t* p,const uint8_t* u,const uint8_t* v,int w,int h,int row,int pixel,int ur,int up,int vr,int vp,int fmt,int rot,uint64_t epoch){
    if(!validFrame(p,w,h,row,pixel,fmt,rot))return;
    std::lock_guard<std::mutex> g(mutex);
    if(!config[1]||generation.load()!=epoch)return;
    auto now=Clock::now();if(now-lastFrame<std::chrono::milliseconds(90))return;lastFrame=now;
    Frame f{p,u,v,w,h,row,pixel,ur,up,vr,vp,fmt,rot};
    if(diagnostics[0]<2147483647)++diagnostics[0];
    diagnostics[1]=f.ow();diagnostics[2]=f.oh();diagnostics[3]=rot;diagnostics[4]=1;
    if(config[2]&&config[2]!=(f.oh()>f.ow()?1:2)){readings={};diagnostics[4]=2;previews={};clearDetail();for(int i=0;i<SL_SCORE_COUNT;++i)diagnostics[diagIndex(0,i)]=-1;
        lastScanMs.store(monotonicMs(now));lastConfirmed={};recoveryUntil={};nextRecovery={};searchStarted=now-std::chrono::seconds(3);
        ocrActivity.store(SL_SCORE_MISSING);ocrInterval.store(500);return;}
    Frame board=boardFrame(f);
    const bool hasMainZone=std::any_of(zones.begin(),zones.begin()+4,[](const Zone& z){return z.digits!=0;});
    bool candidate=false,confirmed=false;
    for(int i=0;i<SL_SCORE_COUNT;++i){
        auto& r=readings[i];int threshold=0,mode=0;bool exclusiveGraphic=false;
        Zone z=zones[i];Frame view=zoneFrame(board,i,z);
        int value=readZone(view,z,i,threshold,mode,r.graphicLocked,&exclusiveGraphic,&previewChannels[i],&previewInverts[i]);
        if(i>=4&&value>200)value=-1;
        diagnostics[diagIndex(0,i)]=value;diagnostics[diagIndex(1,i)]=threshold;diagnostics[diagIndex(2,i)]=mode;updatePreview(view,z,i);
        // A sanction is a countdown throughout its duration. Keep the
        // raw OCR diagnostic honest, reject false increases (21 -> 27 etc.),
        // and allow a fresh two-minute sanction to restart a nearly ended slot.
        if(i>=4&&r.value>0&&value>r.value&&!(r.value<=10&&value>=145))value=-1;
        if(i>=4){
            // Many boards blank an expired counter without ever showing 0.
            // Only synthesize zero on a genuinely uniform area near the end,
            // after a recent real decrease and while other board digits are
            // still readable. An illegible but nonblank area remains unknown.
            const bool otherReadable=diagnostics[diagIndex(0,0)]>=0||
                diagnostics[diagIndex(0,1)]>=0||diagnostics[diagIndex(0,2)]>=0;
            const bool nearEnd=r.value>=0&&r.value<=5;
            bool blank=false;
            if(z.digits&&value<0&&nearEnd&&otherReadable){
                blank=true;
                for(int channel=0;channel<4&&blank;++channel)
                    blank=chooseChannel(view,z,channel).contrast<20;
            }
            if(blank){
                if(r.blankSince==Clock::time_point{}&&
                   (r.value==0||(r.lastDecrease!=Clock::time_point{}&&now-r.lastDecrease<std::chrono::seconds(5))))
                    r.blankSince=now;
                if(r.blankSince!=Clock::time_point{}&&now-r.blankSince>=std::chrono::milliseconds(1600)){
                    r.value=0;r.last=now;r.candidate=0;r.consecutive=3;continue;
                }
            }else r.blankSince={};
        }
        if(value<0){
            if(now-r.candidateSeen>std::chrono::milliseconds(500)){r.candidate=-1;r.consecutive=0;}
            continue;
        }
        const bool relevant=z.digits&&(!hasMainZone||i<4);
        candidate|=relevant;
        // Score changes in graphic mode need one additional confirming frame.
        // Clocks/periods and initial observations retain their former cadence.
        int required=i<2&&r.value>=0&&value!=r.value&&(zones[i].engine==2||r.graphicLocked)?4:3;
        // A brief reflection should not jump 01 -> 07, 12 -> 72, or
        // period 2 -> 8. Keep the confirmed reading for an extra frame,
        // never infer the score/period from match rules.
        if((i<2||i==3)&&suspectedJump(r.value,value)&&now-r.last<std::chrono::milliseconds(1500))
            required=4;
        // A running clock advances or recedes by seconds. A large apparent
        // jump (e.g. 19:46 -> 79:46) is more likely a transient LED read.
        // Confirm it with extra observations without assuming a direction
        // or synthesizing a clock. A real reset is still accepted.
        if((i==2||i>=4)&&r.value>=0&&value!=r.value&&now-r.last<std::chrono::milliseconds(1500)){
            const auto seconds=[](int v){return (v/100)*60+v%100;};
            const double elapsed=std::chrono::duration<double>(now-r.last).count();
            if(std::abs(seconds(value)-seconds(r.value))>std::max(2,int(std::ceil(elapsed))+1))
                required=4;
        }
        if(value!=r.candidate||now-r.candidateSeen>std::chrono::milliseconds(500)||
           (r.consecutive<required&&now-r.candidateStart>std::chrono::milliseconds(900))){
            r.candidate=value;r.consecutive=1;r.candidateStart=now;
        }else if(r.consecutive<required)++r.consecutive;
        r.candidateSeen=now;
        if(r.consecutive>=required){
            confirmed|=relevant;
            if(i>=4&&r.value>0&&value<r.value)r.lastDecrease=now;
            r.value=value;r.last=now;
            if(i<2&&zones[i].engine==0&&exclusiveGraphic&&(mode==4||mode==5))r.graphicLocked=true;
        }
    }
    observeCadence(now,candidate,confirmed);
    bool publishedDetail=false;
    for(int i=0;i<SL_SCORE_COUNT;++i){
        if(!detailRequested[i])continue;
        Zone z=zones[i];Frame view=zoneFrame(board,i,z);updateDetail(view,z,i);
        auto& detail=detailPreviews[i];
        detail.captured=lastFrame;
        detail.info=previewInfo(i,Clock::now());
        detailRequested[i]=false;publishedDetail=true;
    }
    if(publishedDetail){detailBoost.store(false);detailReady.notify_all();}
}

// Only one accepted frame may be copied or processed at a time. This avoids
// holding CameraX/AVFoundation buffers, queuing stale frames, or blocking NDI.
class OcrWorker {
    std::mutex lock;
    std::condition_variable wake;
    bool busy=false,stopping=false;
    Clock::time_point lastSubmit{};
    std::vector<uint8_t> primary,cb,cr;
    int w=0,h=0,row=0,pixel=0,ur=0,up=0,vr=0,vp=0,fmt=0,rot=0;
    uint64_t epoch=0;
    std::thread thread;
    static size_t planeSize(int rows,int stride,int lastRow){
        if(rows<1||stride<lastRow||lastRow<1)return 0;
        const uint64_t size=uint64_t(rows-1)*uint64_t(stride)+uint64_t(lastRow);
        return size<=128u*1024u*1024u?size_t(size):0;
    }
    void run(){
#if defined(__ANDROID__)
        // Linux nice applies to the calling thread, not the NDI sender.
        (void)setpriority(PRIO_PROCESS,0,5);
#elif defined(__APPLE__)
        (void)pthread_set_qos_class_self_np(QOS_CLASS_UTILITY,0);
#endif
        std::unique_lock<std::mutex> g(lock);
        for(;;){
            wake.wait(g,[&]{return busy||stopping;});
            if(stopping)return;
            g.unlock();
            try{
                processFrame(primary.data(),cb.empty()?nullptr:cb.data(),cr.empty()?nullptr:cr.data(),w,h,row,pixel,ur,up,vr,vp,fmt,rot,epoch);
            }catch(...){ /* Drop this OCR frame; never terminate video. */ }
            g.lock();busy=false;
        }
    }
public:
    OcrWorker():thread([this]{run();}){}
    ~OcrWorker(){
        {std::lock_guard<std::mutex> g(lock);stopping=true;}
        wake.notify_one();thread.join();
    }
    bool submit(const uint8_t* p,const uint8_t* u,const uint8_t* v,int width,int height,int stride,int step,int us,int ust,int vs,int vst,int format,int rotation,uint64_t revision){
        std::unique_lock<std::mutex> g(lock,std::try_to_lock);
        const auto now=Clock::now();
        if(!g||busy||stopping||!enabledFast.load(std::memory_order_acquire)||generation.load()!=revision||(epoch==revision&&now-lastSubmit<std::chrono::milliseconds(detailBoost.load()?90:ocrInterval.load())))return false;
        int line=format==2?width*2:(width-1)*step+(format<2?4:1);
        const auto a=planeSize(height,stride,line);
        if(!a)return false;
        size_t b=0,c=0;
        if(format==3){
            int cw=(width+1)/2,ch=(height+1)/2;
            if(!u||!v||ust<1||ust>16||vst<1||vst>16)return false;
            b=planeSize(ch,us,(cw-1)*ust+1);c=planeSize(ch,vs,(cw-1)*vst+1);
            if(!b||!c)return false;
        }
        try{
            primary.resize(a);std::memcpy(primary.data(),p,a);
            cb.resize(b);cr.resize(c);
            if(b)std::memcpy(cb.data(),u,b);
            if(c)std::memcpy(cr.data(),v,c);
        }catch(...){return false;}
        w=width;h=height;row=stride;pixel=step;ur=us;up=ust;vr=vs;vp=vst;fmt=format;rot=rotation;epoch=revision;
        lastSubmit=now;busy=true;g.unlock();wake.notify_one();return true;
    }
};
}
extern "C" void sl_score_frame(const uint8_t* p,const uint8_t* u,const uint8_t* v,int w,int h,int row,int pixel,int ur,int up,int vr,int vp,int fmt,int rot){
    if(!enabledFast.load(std::memory_order_acquire))return;
    processFrame(p,u,v,w,h,row,pixel,ur,up,vr,vp,fmt,rot,generation.load());
}
extern "C" int sl_score_enqueue_frame(const uint8_t* p,const uint8_t* u,const uint8_t* v,int w,int h,int row,int pixel,int ur,int up,int vr,int vp,int fmt,int rot){
    if(!enabledFast.load(std::memory_order_acquire)||!validFrame(p,w,h,row,pixel,fmt,rot))return 0;
    const auto epoch=generation.load();
    try{
        static OcrWorker worker;
        return worker.submit(p,u,v,w,h,row,pixel,ur,up,vr,vp,fmt,rot,epoch)?1:0;
    }catch(...){return 0;}
}
