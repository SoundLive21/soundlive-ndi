#include "../ptz-controller/app/src/main/cpp/multiview.cpp"
#include <cassert>
#include <iostream>
using namespace std::chrono_literals;
template<class F> void until(F f,int timeoutMs=2000){
 const auto end=Clock::now()+std::chrono::milliseconds(timeoutMs);
 while(!f()){assert(Clock::now()<end);std::this_thread::sleep_for(5ms);}
}
int main(){
 JNIEnv env;ANativeWindow a,b,main,ocr;
 auto pinA=Java_fr_soundlive_ptz_NdiReceiver_pin(&env,nullptr,"10.10.2.42","Camera",false);
 auto pinB=Java_fr_soundlive_ptz_NdiReceiver_pin(&env,nullptr,"10.10.2.51","Camera2",false);
 assert(pinA&&pinB);
 auto thumbA=Java_fr_soundlive_ptz_NdiReceiver_open(&env,nullptr,&a,"10.10.2.42","Camera",false,false);
 auto thumbB=Java_fr_soundlive_ptz_NdiReceiver_open(&env,nullptr,&b,"10.10.2.51","Camera2",false,false);
 auto big=Java_fr_soundlive_ptz_NdiReceiver_open(&env,nullptr,&main,"10.10.2.42","Camera",true,false);
 assert(thumbA&&thumbB&&big);
 until([&]{return activeReceivers==2&&a.lastPixel==42&&b.lastPixel==51&&main.lastPixel==42;});
 for(int i=0;i<20;i++){
  const bool toB=i%2==0;
  assert(Java_fr_soundlive_ptz_NdiReceiver_rebind(&env,nullptr,big,toB?"10.10.2.51":"10.10.2.42",toB?"Camera2":"Camera",false));
  until([&]{return main.lastPixel==(toB?51:42)&&Java_fr_soundlive_ptz_NdiReceiver_renderStatus(&env,nullptr,big)==1;});
  assert(created==2&&activeReceivers==2&&peakReceivers==2&&main.refs==1&&lastBandwidth==NDIlib_recv_bandwidth_lowest);
 }
 // Opening OCR and recreating thumbnail surfaces do not reconnect either source.
 auto cal=Java_fr_soundlive_ptz_NdiReceiver_open(&env,nullptr,&ocr,"10.10.2.42","Camera",true,false);
 until([&]{return ocr.lastPixel==42;});assert(created==2);
 Java_fr_soundlive_ptz_NdiReceiver_close(&env,nullptr,thumbB);
 until([&]{return b.refs==0;});assert(activeReceivers==2);
 thumbB=Java_fr_soundlive_ptz_NdiReceiver_open(&env,nullptr,&b,"10.10.2.51","Camera2",false,false);
 until([&]{return b.refs==1&&b.lastPixel==51;});assert(created==2);
 // A blocked Android surface must not interrupt either decoder or the others.
 main.blocked=true;until([&]{return main.insideLock>0;});
 int before=a.draws,other=b.draws;
 std::this_thread::sleep_for(1650ms);
 assert(a.draws>before&&b.draws>other&&created==2&&Java_fr_soundlive_ptz_NdiReceiver_renderStatus(&env,nullptr,big)==-2);
 assert(Java_fr_soundlive_ptz_NdiReceiver_rebind(&env,nullptr,big,"10.10.2.51","Camera2",false));
 main.blocked=false;until([&]{return main.lastPixel==51&&Java_fr_soundlive_ptz_NdiReceiver_renderStatus(&env,nullptr,big)==1;});
 assert(created==2);
 for(auto h:{big,cal,thumbA,thumbB,pinA,pinB})Java_fr_soundlive_ptz_NdiReceiver_close(&env,nullptr,h);
 until([&]{return activeReceivers==0&&main.refs==0&&ocr.refs==0&&a.refs==0&&b.refs==0;});
 // LOW unavailable: allow one HD fallback, but no reconnect on selection.
 noLow=true;auto fallback=Java_fr_soundlive_ptz_NdiReceiver_pin(&env,nullptr,"10.10.2.42","Camera",false);
 auto preview=Java_fr_soundlive_ptz_NdiReceiver_open(&env,nullptr,&a,"10.10.2.42","Camera",true,false);
 until([&]{return Java_fr_soundlive_ptz_NdiReceiver_quality(&env,nullptr,preview)==1&&Java_fr_soundlive_ptz_NdiReceiver_renderStatus(&env,nullptr,preview)==1;},7000);
 assert(created==4&&activeReceivers==1);
 Java_fr_soundlive_ptz_NdiReceiver_close(&env,nullptr,preview);Java_fr_soundlive_ptz_NdiReceiver_close(&env,nullptr,fallback);
 until([&]{return activeReceivers==0&&a.refs==0;});
 // HD big view must coexist with LOW previews; only same-quality sessions are shared.
 noLow=false;
 auto lowA=Java_fr_soundlive_ptz_NdiReceiver_pin(&env,nullptr,"10.10.2.42","Camera",false);
 auto lowB=Java_fr_soundlive_ptz_NdiReceiver_pin(&env,nullptr,"10.10.2.51","Camera2",false);
 auto small=Java_fr_soundlive_ptz_NdiReceiver_open(&env,nullptr,&a,"10.10.2.42","Camera",false,false);
 auto hd=Java_fr_soundlive_ptz_NdiReceiver_open(&env,nullptr,&main,"10.10.2.42","Camera",true,true);
 auto id=[](jlong h){return Java_fr_soundlive_ptz_NdiReceiver_sessionId(nullptr,nullptr,h);};
 until([&]{return activeReceivers==3&&Java_fr_soundlive_ptz_NdiReceiver_renderStatus(&env,nullptr,hd)==1&&Java_fr_soundlive_ptz_NdiReceiver_renderStatus(&env,nullptr,small)==1;});
 assert(id(lowA)==id(small)&&id(lowA)!=id(hd));
 assert(Java_fr_soundlive_ptz_NdiReceiver_quality(&env,nullptr,small)==0&&Java_fr_soundlive_ptz_NdiReceiver_quality(&env,nullptr,hd)==1);
 assert(Java_fr_soundlive_ptz_NdiReceiver_rebind(&env,nullptr,hd,"10.10.2.51","Camera2",true));
 until([&]{return activeReceivers==3&&main.lastPixel==51&&Java_fr_soundlive_ptz_NdiReceiver_renderStatus(&env,nullptr,hd)==1;});
 assert(id(hd)!=id(lowB)&&id(small)==id(lowA));
 assert(Java_fr_soundlive_ptz_NdiReceiver_rebind(&env,nullptr,hd,"10.10.2.51","Camera2",false));
 until([&]{return activeReceivers==2&&id(hd)==id(lowB)&&Java_fr_soundlive_ptz_NdiReceiver_renderStatus(&env,nullptr,hd)==1;});
 assert(Java_fr_soundlive_ptz_NdiReceiver_quality(&env,nullptr,hd)==0);
 for(auto h:{hd,small,lowA,lowB})Java_fr_soundlive_ptz_NdiReceiver_close(&env,nullptr,h);
 until([&]{return activeReceivers==0&&main.refs==0&&a.refs==0;});
 std::cout<<"PTZ: shared LOW, independent HD, camera switching and LOW fallback OK\n";
}
