#include <algorithm>
#include "../native/scoreboard.h"
#include "../native/scoreboard_digits.h"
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
// Four reduced (32 x 24) luminance fixtures, extracted from diagnostic
// previews of the actual display. Only the anonymized digit raster remains;
// no photographs, screen UI or camera metadata are included.
struct DisplayFixture {int slot,digits,value;const char* raster;};
static constexpr DisplayFixture displayFixtures[]={
 {0,3,108,
  "10001110000111111111111111111111"
  "11111111111111111111111100000000"
  "11111111111122221111111133330000"
  "1112d111112deeeee2111119eeeeea11"
  "1112f311118eeeeeea11116eeeeeee11"
  "1113e31112ed5868fa1112de6668ee11"
  "1113e31113ec1113f91112ee1112ee11"
  "1118e11113ea1113f91112ed1112ed11"
  "1119e11113e91115e51113ed1112ed11"
  "111be11113e71115f31113ec1112fc11"
  "111ce11114e51227e31113ec1113fb11"
  "111de11116e31228e11113feddddf911"
  "111ee11128e1122be11113feeeeef811"
  "112ed1112ae1222be12125eccccdf611"
  "112fd1112ce1223de12127e82338f111"
  "112ec1112dd1223dd12129f31229f111"
  "112ea1112dd1223ed1212ae1112bf111"
  "112e91112ed1123ed1212be1112ce111"
  "112e71113ed1113ec1113ce1112de111"
  "112e21113ed5668ea1113de7577ee111"
  "111e11112eeeeeee71112beeeeeec111"
  "1113111116eeeeec111113eeeeee3111"
  "11111111111133311111111233311111"
  "22222332222222222222222222122212"
 },
 {1,3,139,
  "00010000001221110000000122211122"
  "00181000015cccbb5000002accccb001"
  "004e500003deeeeec111118eefeee601"
  "004e800013deeddec11115eeeeeef701"
  "004e71111113447ec11127ea455af701"
  "016e71111111125ec11128e81129f701"
  "116e51111111114ec1113ae51118f611"
  "01ae21111111124eb1113be31119f301"
  "01be11111111124ec1113ce3113af111"
  "11ce11111133337ea1113de5335cf111"
  "11de111113ddddeea1113dfdccdef111"
  "12ee111115eeeeee81123cfeeeeee111"
  "12ee111113bbbbce6112249aaabfe111"
  "12ed1111113334ae31112233336ee111"
  "12fd1111111113ad31111111114fe111"
  "12fd1111111113ad11111111114fd111"
  "13fb1111111113bd11111111114fc111"
  "13fa1111111113cd11111111114fc111"
  "11f91111133336dd11111133357fa111"
  "11f511114ddddded11112bdddddf8011"
  "11c111114eeeeed511113cfeeefd1111"
  "111111112aaaaa91111115aabba41011"
  "11111111111122111111112122111011"
  "11111111111111111111111111111111"
 },
 {2,4,1946,
  "23333333344333131310030333333300"
  "23343336799433303330010333777730"
  "236a233bedec21013530180034feef10"
  "23ae234eddde33034e334f133aeeee10"
  "23bd236e458e20034f334f104f755630"
  "23bc236e259e33144e336f104f533330"
  "24cb237e259e33336f336f104f533330"
  "24da237e239d34317f336f136f333400"
  "36d9239e45ac33446e338e336f633300"
  "34e923ad9acb33446e779e336f766300"
  "36e623ceeeda33346eeeee336eeee630"
  "36e5339eeeea26334eeeee336feeef11"
  "36e5333657d93ed34466be336f587f13"
  "34e5333336e63ee34443ad346f336f13"
  "36e5333336e53ab34444bd336f346f13"
  "26e2333336e34d830144ec338e338f13"
  "26e3333636e34fc33444ea339e339e14"
  "26e3335778e34ea34444e9339e55ae33"
  "26f334eeeee334304044e533ceddde34"
  "26a333beeed334444444d3436feee534"
  "3333333888634441414444434cccd344"
  "33333363333344401414441433333441"
  "33333333333444404444444444444441"
  "23333333333334434444333144444444"
 },
 {3,1,0,
  "00010000111111111111121122222222"
  "00000000000111111111111000000011"
  "00000000000111111111111111000011"
  "00000000013444444431111111111111"
  "0000015beeeeeeeeeeddddb931111111"
  "000015beeda9bbbbbbcdffeb41111111"
  "000015bec72233333347dffb21111111"
  "000128dea41111111126ffd811111111"
  "000128dea41111111128ffd811111111"
  "00014bdd711111111129ffb511111111"
  "00014bed71111111112bff8211111111"
  "00015dfd71111111125dfd5222211111"
  "00018eec41111111128ffd5222221111"
  "0002beea1111111112bffb5222221111"
  "0002beea1111111113dffb3222221111"
  "0004dfe71111111115eff92221111111"
  "0004dfe73111111128fff81111111111"
  "0004dffeededdddddeffd51111111111"
  "000128dddfffdddedebc621111111121"
  "10111112222323333333211111111122"
  "11111100111111111111111111111122"
  "11001001111111111111111111111122"
  "11110000111111111111111111111122"
  "32222222222222111112111111111122"
 },
};
void verifyDisplayFixtures(){
 for(const auto& fixture:displayFixtures){
  Config c{};c[0]=1;c[1]=1;c[2]=2;zone(c,fixture.slot,0,0,1000,1000,fixture.digits);
  assert(sl_score_configure(c.data(),c.size()));
  Image image;
  for(int y=0;y<H;++y)for(int x=0;x<W;++x){
   char c=fixture.raster[(y*24/H)*32+x*32/W];
   int level=17*(c>='a'?c-'a'+10:c-'0');
   int k=(y*W+x)*4;image.data[k]=image.data[k+1]=image.data[k+2]=level;image.data[k+3]=255;
  }
  image.process();int32_t values[4];sl_score_values(values,4);
  if(values[fixture.slot]!=fixture.value)std::cerr<<"Display fixture "<<fixture.value<<" read "<<values[fixture.slot]<<"\n";
  assert(values[fixture.slot]==fixture.value);
 }
}
// The same captured clock, but now 32 x 24 *real source pixels* in a
// wide camera shot, not a crop first enlarged to fill the whole frame.
void verifyDistantClock(){
 Config c{};c[0]=1;c[1]=1;c[2]=2;zone(c,2,100,100,50,67,4);
 assert(sl_score_configure(c.data(),c.size()));
 Image image;
 const char* raster=displayFixtures[2].raster;
 for(int y=0;y<24;++y)for(int x=0;x<32;++x){
  char v=raster[y*32+x];int level=17*(v>='a'?v-'a'+10:v-'0');
  image.rect(64+x,36+y,1,1,level,level,level);
 }
 image.process();int32_t values[4];sl_score_values(values,4);
 if(values[2]!=1946)std::cerr<<"Distant 32x24 clock 19:46 read "<<values[2]<<"\n";
 assert(values[2]==1946);
 // A uniform region or too few source pixels must not invent a time.
 sl_score_clear();Image blank;blank.rect(64,36,32,24,80,80,80);
 blank.process();sl_score_values(values,4);assert(values[2]==-1);
 zone(c,2,100,100,25,30,4);assert(sl_score_configure(c.data(),c.size()));
 image.process();sl_score_values(values,4);assert(values[2]==-1);
}
// Cropped, quantized glyph rasters of the graphical score display; no
// full screenshot, scoreboard artwork or camera metadata is included.
struct GraphicFixture {int slot,digits,value;const char* raster;};
static constexpr GraphicFixture graphicFixtures[]={
 {0,3,5,
  "5666666666666666666666666666666666666666666666666666666666666666"
  "5666666666666666666666666666666666666666666666666666666666666666"
  "5666666666666666666666666666666666666666666666666666666666666666"
  "5666666666666666666666666666666666666666666666666666666666666666"
  "5666666666666666666666666666666666666666666666666666666666666666"
  "5666666666666666666666666677766666666666666666666666666666666666"
  "5666666666666666666666666777766666666666666666666666666666666666"
  "5666666666666665544444444444445666666666666666666666666666666666"
  "5666666666666679a999aaa99998876666666666666666666666666666666666"
  "56666666666657bddccccccccccccb9656666666666666666666666666666666"
  "56666666666648ddcccccccccccccdc756666666666666666666666666666666"
  "56666666666658ddcccccccccccccdc756666666666666666666666666666666"
  "56666666666659dccccccccccccccdc646666666666666666666666666666666"
  "56666666667659dccccccccccdddddb646666666666666666666666666666666"
  "56666666667659dccccccccbbbccba8556666666666666666666666666666666"
  "56666666777659dccccccb855655565666666666666666666666666666666666"
  "5666666677765adcccccc9556666666666666666666666666666666666666666"
  "5666666677755adcccccc9566666667776666666666666666666666666666666"
  "5666666677746adccccccbabccb9755666666666666666666666666666666667"
  "5666666677746bdcccccccccccccb85466666666666666666666666666666666"
  "5666666677646bdcccccccccccccdc8456666666666666666666666666666676"
  "5666666667636cdccccccccccccccdc646666666666666666666666666666666"
  "5666666667647cdccccccccccccccdd845666666666666666666666666666666"
  "5666666667647cdcccccccccccccccda45666666666666666666666666666666"
  "5666666667657bddddddcaacccccccdb65666666666666666666666666666777"
  "566666666766689aabba746bccccccdc75666666666666666666666666667777"
  "56666666666666555565556bccccccdc75676666666666666666666666677777"
  "56666666666778999998646bccccccdc75677666666666666666666666677777"
  "566666666656acdddddc945accccccdc75666666666666666666666666667777"
  "566666666646bddccccdc76accccccdc75676666666666666666666666667777"
  "666666666645bddcccccc97bccccccdb65776666666666666666666666667777"
  "6666666666549ddccccccb9cccccccda55777766666666666666666666667777"
  "6666666666647cdccccccccccccccdc846777766666666666666666666667777"
  "6666666666655addcccccccccccccdb556777666666666666666666666777776"
  "56666666666657cddcccccccccccdc8457776666666666666666666667777776"
  "566666666666558bdddcccccccddc75567777666666666666666666677777776"
  "5666666666666557acddddddddda655677777777776667777777777777777776"
  "56666666666666655579bbbba875467777777777777777777777777777777777"
  "5666666666666666665544444445667777777777777777777777777777777777"
  "5666666666666666666665555666666666776677777777776777777777777777"
 },
 {1,2,5,
  "6666666666666666666666666666666677777766666666666666666666666666"
  "6666666666666666666666666666666555555566665555666666666666666666"
  "6666666666666666666666666666677777777777787776556666666666666666"
  "66666666666666666666666676668bccdddcccccccdcca755666666666666666"
  "6666666666666666666666667756acdddcccccccccccdca54566666666666666"
  "6666666666666666666666667746bddcccccccccccccdda54566666666666666"
  "6666666666666666666666677746bdccccccccccccccdda54666666666666666"
  "6666666666666666666666677746cdccccccccccccccdda55666666666666666"
  "6666666666666666666666677746cdccccccccccdddddc945666666666666666"
  "6666666666666666666666677847cdcccccccbbbccccca755666666666666666"
  "6666666666666666666666778847cdccccccb866666555566666666666666666"
  "6666666666666666666666778857cdcccccca656665555566666666666666666"
  "6666666666666666666677778857ddcccccc9666666656666666666666666666"
  "6666666666666666677777778848ddcccccca889a98655666666666666666666"
  "6666666666666666777777777748ddccccccbbccddca75566666666666666667"
  "6666666666666666777777777749ddcccccccccccccda8556666666666666666"
  "6666666666666677777777777749ddcccccccccccccccb746766666666666666"
  "777777666666777777777777775addccccccccccccccdc855666666666666666"
  "777777766666777777777777775aedcccccccccccccccca64676666666666766"
  "777777777777777777777777774aedcccccccccccccccdc84676666666667676"
  "777777777777777777777777874aedddccccbabccccccdc94576666666777776"
  "7777777777777777777777778758cccdccca76adccccccd94576666666777776"
  "76677777777777777777777777678988887655adccccccd94576666677777776"
  "76677777777777777777777777677666545664adccccccd94566666666776676"
  "66677777777777777777777777789aaaa98654bdccccccda3566666666776666"
  "667777777777777777777787768cddddddc965bdccccccda3566666777777776"
  "777777777777777777777787559dddccccdb75adcccccdd93577666777777777"
  "777777777777777777777777659dddcccccc75accccccdd93577777777777776"
  "777777777777777777777777768cdccccccca8bccccccdc83677777777777776"
  "777777777777777777777777766bedcccccccbcccccccdb63677777776677776"
  "777777777777777777777777864bedccccccccccccccdc844677766776777776"
  "777777777777777777777778864adddccccccccccccdda645776666777777776"
  "7777777777777777777777787757adddccccccccccddb8556676666777777776"
  "777777777777777777777777777679cddddcccccdddb85566766666777777776"
  "7777777777777777777777777777679bddddddddddb845777666666777777776"
  "777777777777777777777777777776678abbccbb986556777777766777776676"
  "7777777777777777777777777777765445666665555567777777777777776676"
  "7777777777777777777777777777777777654456666777777777777777777776"
  "7777777777777777777777777777777777777777777777777777777777777776"
  "7777777777777777777777777777777777777777777777777777777777777777"
 },
 {2,4,1233,
  "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccd"
  "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccd"
  "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccd"
  "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccd"
  "cccccccdccccccccccccddcccccccccccccccccccccccccccccccccccccccccd"
  "cccccdccdccccccccdccccccccccccccccccccddddddcccccccdddddcccccccd"
  "cccccca9aaccccccccbaabbdcccccccccccccccccccdccccccddcddddccccccc"
  "ccccca7668ccccccc977779cccccccccccccdc98889bdcccccbaa9abddcccccc"
  "cccdb87646cccccc9767767accccccccccccd9677778cdccdb876667bddccccc"
  "cccda88757cccccb768ab978bccccccccccdb778a976accccb8789867cdccccc"
  "ccdc889957cccccb67bddc869ccccccccccda79ccc967cccca89cdb76adccccc"
  "ccc978bc57dccccb89cddd967cccccccccccb9cdddc76bdcca9cddda66cccccc"
  "ccc77add67dcccccbccccdb67cccccccccccccdcccda4adccbbcccdc76bccccc"
  "ccb67cdd67dcccccddcccdb67ccccc99ccccddccccda49dcccccccdd85bccccc"
  "ccc6addc57dccccccccccdb67cccca66bcccccccccd95adcccccccdc75bccccc"
  "cccacccc57dccccccccccdb67cccda66bcccccccddc77cccccccdddb68cccccc"
  "ccccccdc57dccccccccccda68cccda77bcccccccdc96addcccccddc96bdccccc"
  "ccccccdc58dccccccccccc76accccb88cccccccba977cddcccccba978cdccccc"
  "ccccccdc58dccccccccccb67ccccccbbccccccc97668cddccccc96769ddccccc"
  "ccccccdc67dcccccccccc969dcccccddccccccc97778cddcccdc87769ddccccc"
  "ccccccdc57dccccccccdb67cdccccccccccccccbbb87bddcccccaba68cdccccc"
  "cccccccc57dccccccccc96addccccccccccccccddda78cdccccccdd98cdccccc"
  "cccccccc67dcccccccdb68cdccccccccccccccccddc86bdcccccdddb79cdcccc"
  "cccccccc67dccccccdc86bdcccccccccccccccccccdb59dcccccccdd85adcccc"
  "ccccccdc67ddcccccda69ddcccccccccccccccccccdc47ddcccccccd959dcccc"
  "ccccccdc67ddccccdc77cdccccccccccccccdddcccdc47dccccccccda59dcccc"
  "ccccccdc68dcccccd95adcccccccccccccccccddccdb58dccccddccd959dcccc"
  "dccccddc68ddddcdc57ddccccccccb88cccca7bdddd85adcc99ddddc86adcccc"
  "ccccddca67bcccdc858cddccccccca76bccc869cddb77cdcc77bddda67bdcccc"
  "dccb9888668a9bca567abbaaabccda86bdcc878acb869ddcc779ccb769dccccc"
  "dccb766767777bc9766787777accda77bdcca8778767bdccca8788768cdccccc"
  "cccb8899a9888bcca98777777acccb89ccccda97778adcccdca86678bdcccccc"
  "dcccbccdddcbbccccccbbbbbabccccbcdcccdccbbbcdccccddcbaaacddcccccc"
  "cccccdddcdddddccdddddddddccccccccccccdddddddcccccddddddddccccccc"
  "cccccccccccccccccccccccccccccccccccccccccccccccccccddddccccccccc"
  "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  "dcccccccccccccccccccccccccccccccccccccccdccccccccccccccccccccccd"
  "ddddddcddddcdddddddcccddcccccddddddddddddddddddddddddcccccdddddd"
 },
};
void verifyGraphicFixtures(){
 for(const auto& fixture:graphicFixtures){
  Image image;
  for(int y=0;y<H;++y)for(int x=0;x<W;++x){
   char c=fixture.raster[(y*40/H)*64+x*64/W];
   int level=17*(c>='a'?c-'a'+10:c-'0');
   int k=(y*W+x)*4;image.data[k]=image.data[k+1]=image.data[k+2]=level;image.data[k+3]=255;
  }
  for(int digits=fixture.slot==2?4:1;digits<=fixture.digits;++digits){
   Config c{};c[0]=1;c[1]=1;c[2]=2;zone(c,fixture.slot,0,0,1000,1000,digits);
   assert(sl_score_configure(c.data(),c.size()));
   image.process();int32_t values[4];sl_score_values(values,4);
   if(values[fixture.slot]!=fixture.value)std::cerr<<"Graphic fixture "<<fixture.value<<" read "<<values[fixture.slot]<<"\n";
   assert(values[fixture.slot]==fixture.value);
   int32_t diag[SL_SCORE_DIAGNOSTIC_SIZE]{};sl_score_diagnostics(diag,SL_SCORE_DIAGNOSTIC_SIZE);
   assert(diag[13+fixture.slot]==(fixture.slot==2?5:4));
  }
 }
}
// Fixed synthetic Barlow Condensed score rasters: clean 28 and 26, and
// two deliberately defocused/low-resolution variants that previously yielded
// unrelated digits when the automatic mode switched classifiers.
static constexpr const char* ambiguityRasters[]={
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "444444444444444444444458bccb85444457accb854444444444444444444444"
 "4444444444444444444445bdeeeeda5445adeeeedb6444444444444444444444"
 "444444444444444444444adeeddeed9448deeddeeda444444444444444444444"
 "444444444444444444446deed99deec54beeda9deed644444444444444444444"
 "444444444444444444458ded955beed65deec559ded754444444444444444444"
 "444444444444444444458ded844beed65deeb448ded854444444444444444444"
 "444444444444444444446aa9644ceed65ceeb448ded754444444444444444444"
 "444444444444444444444444446deec54aeed65beec544444444444444444444"
 "44444444444444444444444445adeda447ceeccded9444444444444444444444"
 "44444444444444444444444447deec64449deeeeeb5444444444444444444444"
 "4444444444444444444444445beed94445ceeddeed7444444444444444444444"
 "4444444444444444444444459deeb54449ded87ceeb544444444444444444444"
 "444444444444444444444448deec64444ceec559ded644444444444444444444"
 "44444444444444444444446ceed844445deeb448ded754444444444444444444"
 "4444444444444444444445beed9544445deeb448ded854444444444444444444"
 "444444444444444444445adeeb5455445ceec559ded754444444444444444444"
 "444444444444444444457deeeb9999864aeeda9deec544444444444444444444"
 "444444444444444444458deeeeddddd847deeddeed9444444444444444444444"
 "444444444444444444457deeeeeeeed9449deeeeda5444444444444444444444"
 "444444444444444444446abbbbbbbba74447accb854444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 ,
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "444444444444444444444458bccb85444457accb854444444444444444444444"
 "4444444444444444444445bdeeeeda5445adeeeedb6444444444444444444444"
 "444444444444444444444adeeddeed9448deeddeeda444444444444444444444"
 "444444444444444444446deed99deec54ceeda9deed644444444444444444444"
 "444444444444444444458ded955beed65deec55aded754444444444444444444"
 "444444444444444444458ded844beed65deeb448cdc754444444444444444444"
 "444444444444444444446aa9644ceed65deeb445665444444444444444444444"
 "444444444444444444444444446deec55deec688754444444444444444444444"
 "44444444444444444444444445adeda45deedddddb6444444444444444444444"
 "44444444444444444444444447deec645deeeddeedb544444444444444444444"
 "4444444444444444444444445beed9445deeda9ceed644444444444444444444"
 "4444444444444444444444459deeb5445deec559ded854444444444444444444"
 "444444444444444444444448deec64445deec447ded944444444444444444444"
 "44444444444444444444446ceed844445deeb447deda44444444444444444444"
 "4444444444444444444445beed9544445deec447ded944444444444444444444"
 "444444444444444444445adeeb5455444ceec558ded944444444444444444444"
 "444444444444444444457deeeb9999864aeeda8ceed854444444444444444444"
 "444444444444444444458deeeeddddd857deeddeeec544444444444444444444"
 "444444444444444444457deeeeeeeed9449deeeedc7444444444444444444444"
 "444444444444444444446abbbbbbbba74457accc964444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 ,
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444555555554444555555554444444444444444444444"
 "4444444444444444444445577887665445567887755444444444444444444444"
 "4444444444444444444455689aa9875445689aa9865544444444444444444444"
 "44444444444444444444679abbbba866568abbbba97644444444444444444444"
 "444444444444444444457abcccbccb8778accbcccba754444444444444444444"
 "444444444444444444458bcdcbacdc9889bdcabcdcb854444444444444444444"
 "444444444444444444458cdca88bdca99acdb88acdc854444444444444444444"
 "444444444444444444458ccb976adcaa9acda679bdd854444444444444444444"
 "444444444444444444457998766adca999cda78accc854444444444444444444"
 "444444444444444444445655567adc9889bdb89bccb854444444444444444444"
 "444444444444444444444555579bdb8778bdcabccba754444444444444444444"
 "44444444444444444444444469bcda7556adddddca8654444444444444444444"
 "4444444444444444444444557accc96557addcddca8654444444444444444444"
 "4444444444444444444444679bdb975568bdb9abcba754444444444444444444"
 "444444444444444444444569bcda765679cda67accc854444444444444444444"
 "44444444444444444444568bccb865568acda67abdc854444444444444444444"
 "44444444444444444445679cdb9755468acda679bdd854444444444444444444"
 "4444444444444444444579bddba8766789cdb88accc854444444444444444444"
 "444444444444444444458bdedcba998878bdcabcdcb854444444444444444444"
 "444444444444444444458cdddcbbba9877accbcccb9754444444444444444444"
 "444444444444444444447bbcbbaaaa98668aabbba87654444444444444444444"
 "4444444444444444444479aaaaaaa98755689aa9865544444444444444444444"
 "4444444444444444444467777777777654567887755444444444444444444444"
 "4444444444444444444455555555555544555555554444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 ,
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444455555544444455555544444444444444444444444"
 "4444444444444444444455555555555555555555555544444444444444444444"
 "4444444444444444444555555555555555555555555554444444444444444444"
 "4444444444444444445555556665555555555666555555444444444444444444"
 "4444444444444444455555666666665555666666665555444444444444444444"
 "4444444444444444555556677777766666677777766555544444444444444444"
 "4444444444444444555566788888877777788888876655544444444444444444"
 "4444444444444444555667888999888888889999887665554444444444444444"
 "4444444444444445555678899999998889999999988765555444444444444444"
 "44444444444444455556788999aaa999999aaaa9988765555444444444444444"
 "44444444444444455556788999aaaaa9aaaaaaaa998765554444444444444444"
 "44444444444444455556778899aaaaaaaaaaaaaa998766554444444444444444"
 "444444444444444455566778899aaaaaaaaaaaaa988765554444444444444444"
 "4444444444444444455566788999aaaaaaabaaaa988765554444444444444444"
 "4444444444444444455566778999aaaaaaabaaaa998766555444444444444444"
 "44444444444444444555567789999999aaabaaaa998766555444444444444444"
 "444444444444444445555677899999999aaaaaaaa98776555444444444444444"
 "4444444444444444455566788999998999aaaaaaa99876555444444444444444"
 "4444444444444444455567789999988899aaaaaaaa9876555444444444444444"
 "4444444444444444555667899999988899aaaaaaaa9876555444444444444444"
 "444444444444444455567889aaa9888899aaaaaaaa9876555444444444444444"
 "44444444444444445556789aaaa99888899aaaaaa99876555444444444444444"
 "44444444444444455566789aaaa998888999aaaaa99876555444444444444444"
 "444444444444444555667899aa99988888999aa9998766555444444444444444"
 "4444444444444444555678899999887778889999887765555444444444444444"
 "4444444444444444555667888888877777788888877665554444444444444444"
 "4444444444444444555567777777776666777777776655554444444444444444"
 "4444444444444444455556667766666666666666665555544444444444444444"
 "4444444444444444455555666666655555556666555555444444444444444444"
 "4444444444444444445555555555555555555555555554444444444444444444"
 "4444444444444444444555555555555555555555555544444444444444444444"
 "4444444444444444444445555555555555555555544444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 "4444444444444444444444444444444444444444444444444444444444444444"
 ,
};
void processAmbiguity(int fixture,int frames){
 constexpr int width=320,height=200;
 std::vector<uint8_t> pixels(width*height*4);
 for(int y=0;y<height;++y)for(int x=0;x<width;++x){
  char c=ambiguityRasters[fixture][(y*40/height)*64+x*64/width];
  int level=17*(c>='a'?c-'a'+10:c-'0');
  auto k=(y*width+x)*4;pixels[k]=pixels[k+1]=pixels[k+2]=level;pixels[k+3]=255;
 }
 for(int n=0;n<frames;++n){
  sl_score_frame(pixels.data(),nullptr,nullptr,width,height,width*4,4,0,0,0,0,0,0);
  std::this_thread::sleep_for(100ms);
 }
}
void verifyScoreAmbiguity(){
 Config config{};config[0]=1;config[1]=1;config[2]=2;zone(config,0,0,0,1000,1000,3);
 int32_t values[4],diag[SL_SCORE_DIAGNOSTIC_SIZE];
 for(int engine:{0,2}){
  config[3+16]=uint8_t(engine<<1);
  assert(sl_score_configure(config.data(),config.size()));
  Config roundtrip{};assert(sl_score_config(roundtrip.data(),roundtrip.size())==int(config.size())&&roundtrip==config);
  processAmbiguity(0,3);sl_score_values(values,4);assert(values[0]==28);
  processAmbiguity(2,4);sl_score_values(values,4);assert(values[0]==28);
  sl_score_diagnostics(diag,SL_SCORE_DIAGNOSTIC_SIZE);assert(diag[5]==-1);
  processAmbiguity(3,4);sl_score_values(values,4);assert(values[0]==28);
  processAmbiguity(1,4);sl_score_values(values,4);assert(values[0]==26);
 }
 config[3+16]=2;assert(sl_score_configure(config.data(),config.size())); // segments only
 processAmbiguity(0,3);sl_score_diagnostics(diag,SL_SCORE_DIAGNOSTIC_SIZE);
 assert(diag[13]!=4&&diag[13]!=5);
 config[3+16]=6;assert(!sl_score_configure(config.data(),config.size())); // reserved
}
void verifyGhostSegments(){
 Config config{};config[0]=1;config[1]=1;config[2]=2;
 zone(config,0,100,100,400,500,2);
 for(int channel:{0,1,4})for(int value:{13,14,88,28,21,81}){
  config[3+15]=channel;assert(sl_score_configure(config.data(),config.size()));
  Image image;image.rect(0,0,W,H,30,30,30);
  double left=64,top=36,cell=128,height=180;
  // Every unlit segment has a strong ghost (150); active segments (255)
  // must be separated. In a genuine 88 both complete digits remain bright.
  image.number(100,100,400,500,2,88,false,channel==1);
  for(size_t i=0;i<image.data.size();i+=4)if(image.data[i]==255){
   image.data[i]=150;if(channel!=1)image.data[i+1]=image.data[i+2]=150;
  }
  image.digit(left,top,cell,height,value/10,channel==1);
  image.digit(left+cell,top,cell,height,value%10,channel==1);
  image.process();int32_t values[4];sl_score_values(values,4);
  if(values[0]!=value)std::cerr<<"Ghost channel "<<channel<<" expected "<<value<<" read "<<values[0]<<"\n";
  assert(values[0]==value);
 }
}
void verifyUneven21(){
 Config config{};config[0]=1;config[1]=1;config[2]=2;
 zone(config,0,100,100,400,500,2);
 for(int engine:{0,1})for(int value:{21,81}){
  config[3+16]=engine<<1;
  assert(sl_score_configure(config.data(),config.size()));
  Image image;image.rect(0,0,W,H,30,30,30);
  double left=64,top=36,cell=128,height=180;
  image.digit(left,top,cell,height,8);
  for(size_t i=0;i<image.data.size();i+=4)if(image.data[i]==255)
      image.data[i]=image.data[i+1]=image.data[i+2]=110;
  image.digit(left,top,cell,height,value/10);
  // First digit is dimmer than the adjacent 1; inactive bars ghost into 8.
  for(size_t i=0;i<image.data.size();i+=4)if(image.data[i]==255)
      image.data[i]=image.data[i+1]=image.data[i+2]=180;
  image.digit(left+cell,top,cell,height,1);
  image.process();int32_t values[4];sl_score_values(values,4);
  if(values[0]!=value)std::cerr<<"Uneven LED "<<value<<" read "<<values[0]<<" engine "<<engine<<"\n";
  assert(values[0]==value);
 }
}
void verifyAutomaticColours(){
 using RGB=std::array<int,3>;
 const std::array<std::pair<RGB,RGB>,5> colours={{
  {{0,0,0},{235,15,20}},{{0,0,0},{245,245,245}},
  {{245,245,245},{15,45,220}},{{245,245,245},{235,15,20}},
  {{245,245,245},{0,0,0}}
 }};
 for(const auto& [fg,bg]:colours){
  Config c{};c[0]=1;c[1]=1;c[2]=2;
  zone(c,0,20,20,260,300,2);zone(c,2,350,20,600,300,4);
  for(int slot:{0,2}){c[3+slot*17+15]=4;c[3+slot*17+16]=2;} // 7 segments, auto colour
  assert(sl_score_configure(c.data(),c.size()));
  Image image;image.number(20,20,260,300,2,14);image.number(350,20,600,300,4,2845,true);
  for(size_t i=0;i<image.data.size();i+=4){bool ink=image.data[i]==255;for(int k=0;k<3;++k)image.data[i+k]=uint8_t((ink?fg:bg)[k]);}
  image.process();int32_t values[4];sl_score_values(values,4);
  if(values[0]!=14||values[2]!=2845)std::cerr<<"Auto colours fg "<<fg[0]<<","<<fg[1]<<","<<fg[2]<<" bg "<<bg[0]<<","<<bg[1]<<","<<bg[2]<<" -> "<<values[0]<<"/"<<values[2]<<"\n";
  assert(values[0]==14&&values[2]==2845);
  int32_t info[SL_SCORE_PREVIEW_INFO]{};uint8_t crop[SL_SCORE_PREVIEW_SIZE]{};
  assert(sl_score_preview(0,info,SL_SCORE_PREVIEW_INFO,crop,SL_SCORE_PREVIEW_SIZE));
  assert(info[13]>=0&&info[13]<=3&&info[14]==(fg[0]<bg[0]?1:0));
  // Recolour a known graphic font fixture (score 28) without changing its
  // antialiased glyph geometry. Verify explicit graphic mode, too.
  Image graphic;
  for(int y=0;y<H;++y)for(int x=0;x<W;++x){
   char ch=ambiguityRasters[0][(y*40/H)*64+x*64/W];
   int level=17*(ch>='a'?ch-'a'+10:ch-'0');
   int k=(y*W+x)*4;for(int i=0;i<3;i++)graphic.data[k+i]=uint8_t(bg[i]+(fg[i]-bg[i])*level/255);
   graphic.data[k+3]=255;
  }
  c={};c[0]=1;c[1]=1;c[2]=2;zone(c,0,0,0,1000,1000,3);c[3+15]=4;c[3+16]=4;
  assert(sl_score_configure(c.data(),c.size()));graphic.process();sl_score_values(values,4);
  if(values[0]!=28)std::cerr<<"Graphic auto colour expected 28 got "<<values[0]<<"\n";
  assert(values[0]==28);
  const auto& clock=graphicFixtures[2];
  Image graphicClock;
  for(int y=0;y<H;++y)for(int x=0;x<W;++x){
   char ch=clock.raster[(y*40/H)*64+x*64/W];
   int level=255-17*(ch>='a'?ch-'a'+10:ch-'0');
   int k=(y*W+x)*4;for(int i=0;i<3;i++)graphicClock.data[k+i]=uint8_t(bg[i]+(fg[i]-bg[i])*level/255);
   graphicClock.data[k+3]=255;
  }
  c={};c[0]=1;c[1]=1;c[2]=2;zone(c,2,0,0,1000,1000,4);c[3+2*17+15]=4;c[3+2*17+16]=4;
  assert(sl_score_configure(c.data(),c.size()));graphicClock.process();sl_score_values(values,4);
  if(values[2]!=clock.value)std::cerr<<"Graphic auto clock expected "<<clock.value<<" got "<<values[2]<<"\n";
  assert(values[2]==clock.value);
 }
}
using Quad=std::array<int,8>;
void setQuad(std::vector<uint8_t>& cfg,int block,const Quad& q){
 int k=SL_SCORE_CONFIG_SIZE+25*block;cfg[k]=1;
 for(int i=0;i<8;i++){int v=q[i];cfg[k+1+i*3]=(v>>8)&15;cfg[k+2+i*3]=(v>>4)&15;cfg[k+3+i*3]=v&15;}
}
// Independent inverse projection, solved by Gaussian elimination from
// four raw image points to the unit square. Used only to synthesize input.
Image warpImage(const Image& logical,const Quad& q){
 double m[8][9]{};
 const double uv[4][2]={{0,0},{1,0},{1,1},{0,1}};
 for(int i=0;i<4;i++){
  double x=q[2*i]/1000.,y=q[2*i+1]/1000.,u=uv[i][0],v=uv[i][1];
  m[2*i][0]=x;m[2*i][1]=y;m[2*i][2]=1;m[2*i][6]=-u*x;m[2*i][7]=-u*y;m[2*i][8]=u;
  m[2*i+1][3]=x;m[2*i+1][4]=y;m[2*i+1][5]=1;m[2*i+1][6]=-v*x;m[2*i+1][7]=-v*y;m[2*i+1][8]=v;
 }
 for(int i=0;i<8;i++){
  int pivot=i;for(int j=i+1;j<8;j++)if(std::abs(m[j][i])>std::abs(m[pivot][i]))pivot=j;
  for(int j=0;j<9;j++)std::swap(m[i][j],m[pivot][j]);
  double div=m[i][i];assert(std::abs(div)>1e-10);for(int j=i;j<9;j++)m[i][j]/=div;
  for(int k=0;k<8;k++)if(k!=i){double a=m[k][i];for(int j=i;j<9;j++)m[k][j]-=a*m[i][j];}
 }
 Image result;result.rect(0,0,W,H,30,30,30);
 for(int j=0;j<H;j++)for(int i=0;i<W;i++){
  double x=(i+.5)/W,y=(j+.5)/H,denom=m[6][8]*x+m[7][8]*y+1;
  double u=(m[0][8]*x+m[1][8]*y+m[2][8])/denom,v=(m[3][8]*x+m[4][8]*y+m[5][8])/denom;
  if(u>=0&&u<1&&v>=0&&v<1){int from=(int(v*H)*W+int(u*W))*4,to=(j*W+i)*4;std::copy_n(logical.data.begin()+from,4,result.data.begin()+to);}
 }
 return result;
}
void verifyPerspective(){
 Quad board={150,110,880,210,760,880,240,760};
 Config legacy{};legacy[0]=1;legacy[1]=1;legacy[2]=2;
 zone(legacy,0,100,100,300,400,2);zone(legacy,1,600,100,300,400,2);zone(legacy,2,280,600,440,300,4);
 for(int slot:{0,1,2})legacy[3+17*slot+16]=2;
 std::vector<uint8_t> v2(legacy.begin(),legacy.end());v2.resize(SL_SCORE_CONFIG_V2_SIZE);v2[0]=2;setQuad(v2,0,board);
 assert(sl_score_configure(v2.data(),v2.size()));std::vector<uint8_t> copy(v2.size());assert(sl_score_config(copy.data(),copy.size())==int(v2.size())&&copy==v2);
 assert(sl_score_config(copy.data(),71)==0);
 Image logical;logical.number(100,100,300,400,2,13);logical.number(600,100,300,400,2,14);logical.number(280,600,440,300,4,1945,true);
 auto raw=warpImage(logical,board);raw.digit(0,0,50,80,8);raw.digit(590,280,50,80,8);raw.process();
 int32_t values[4];sl_score_values(values,4);if(values[0]!=13||values[1]!=14||values[2]!=1945)std::cerr<<"Board projective OCR "<<values[0]<<","<<values[1]<<","<<values[2]<<"\n";
 assert(values[0]==13&&values[1]==14&&values[2]==1945);
 // Compose one independent skewed zone inside a board plane.
 Quad local={100,100,530,155,475,560,135,515};
 legacy={};legacy[0]=1;legacy[1]=1;legacy[2]=2;zone(legacy,0,100,100,430,460,2);legacy[3+16]=2;
 v2.assign(legacy.begin(),legacy.end());v2.resize(SL_SCORE_CONFIG_V2_SIZE);v2[0]=2;setQuad(v2,0,board);setQuad(v2,1,local);
 assert(sl_score_configure(v2.data(),v2.size()));
 Image digits;digits.number(0,0,1000,1000,2,26);
 auto composed=warpImage(warpImage(digits,local),board);composed.process();sl_score_values(values,4);
 if(values[0]!=26)std::cerr<<"Composed quadrilateral OCR "<<values[0]<<"\n";
 assert(values[0]==26);
 // The same local-only quadrilateral on the raw preview needs no board.
 v2[71]=0;assert(sl_score_configure(v2.data(),v2.size()));auto only=warpImage(digits,local);only.process();sl_score_values(values,4);assert(values[0]==26);
 auto invalid=v2;setQuad(invalid,1,{100,100,530,560,475,155,135,515});assert(!sl_score_configure(invalid.data(),invalid.size()));
 assert(sl_score_config(copy.data(),copy.size())==int(v2.size())&&copy==v2);
 assert(sl_score_configure(legacy.data(),legacy.size()));assert(sl_score_config(copy.data(),copy.size())==int(legacy.size()));assert(std::equal(legacy.begin(),legacy.end(),copy.begin()));
}
void verifyDimTrailingZero(){
 Config c{};c[0]=1;c[1]=1;c[2]=2;zone(c,0,200,200,600,600,2);
 for(int engine:{0,2})for(bool invert:{false,true}){
  c[3+16]=uint8_t((engine<<1)|(invert?1:0));
  for(int zero:{240,110,90,75,60,30}){
   assert(sl_score_configure(c.data(),c.size()));
   Image im;int bg=invert?225:30;im.rect(0,0,W,H,bg,bg,bg);
   // Use actual freely-rendered digit silhouettes, not an inferred score.
   for(int d=0;d<2;++d)for(int y=0;y<180;++y)for(int x=0;x<115;++x){
    auto row=score_digits::templates[0][d?0:1][y*32/180];
    if(!(row&(1u<<(x*24/115))))continue;
    int p=((90+y)*W+(190+d*142+x))*4,v=d?zero:240;if(invert)v=255-v;
    im.data[p]=im.data[p+1]=im.data[p+2]=uint8_t(v);
   }
   im.process();int32_t values[4];sl_score_values(values,4);
   int expected=zero>=75?10:zero==60?-1:1;
   if(values[0]!=expected)std::cerr<<"Trailing zero engine "<<engine<<" invert "<<invert<<" contrast "<<zero<<" got "<<values[0]<<" expected "<<expected<<"\\n";
   assert(values[0]==expected);
  }
 }
}
// A ghost top bar over a 1 must not turn a score of 01/12/17 into
// 07/72/77; the period uses exactly the same intensity validation.
void verifyPeriodAndScoreConfusions(){
 Config c{};c[0]=1;c[1]=1;c[2]=2;
 zone(c,0,100,100,400,500,2);zone(c,1,550,100,400,500,2);
 zone(c,3,420,650,160,300,1);
 for(int engine:{0,1})for(bool invert:{false,true}){
  c[3+16]=c[3+17+16]=c[3+3*17+16]=uint8_t((engine<<1)|invert);
  // A true 7/8 must remain unchanged, including a real score of 07.
  for(int value:{1,7,10,12,17,21,71,77,78}){
   assert(sl_score_configure(c.data(),c.size()));
   Image im;im.rect(0,0,W,H,30,30,30);
   // Both score zones have the same number, with weaker top bars over 1s.
   for(int scoreX:{100,550}){
    for(int d=0;d<2;++d){
     const int digit=d?value%10:value/10;
     const double x=scoreX*W/1000.+d*128;
     if(digit==1)im.rect(x+.31*128,36+.03*180,.38*128,.12*180,150,150,150);
     im.digit(x,36,128,180,digit);
    }
   }
   const int period=value==78?8:2; // real 8 is not coerced to 2
   double px=.42*W,py=.65*H,pw=.16*W,ph=.30*H;
   Image ghost;ghost.digit(px,py,pw,ph,8);
   for(size_t i=0;i<im.data.size();i+=4)if(ghost.data[i]==255)
      im.data[i]=im.data[i+1]=im.data[i+2]=150;
   im.digit(px,py,pw,ph,period);
   if(invert)for(size_t i=0;i<im.data.size();i+=4)for(int k=0;k<3;++k)im.data[i+k]=255-im.data[i+k];
   im.process(4);int32_t values[4];sl_score_values(values,4);
   if(values[0]!=value||values[1]!=value||values[3]!=period)
    std::cerr<<"Confusions engine "<<engine<<" inverted "<<invert<<" score "<<value<<" period "<<period<<" -> "<<values[0]<<"/"<<values[1]<<"/"<<values[3]<<"\n";
   assert(values[0]==value&&values[1]==value&&values[3]==period);
  }
 }
 // The active strokes of one digit may be dimmer than the adjacent
 // digit. A whole-zone cutoff can erase that digit; validate locally.
 for(int engine:{0,1}){
  c[3+16]=c[3+17+16]=c[3+3*17+16]=uint8_t(engine<<1);
  assert(sl_score_configure(c.data(),c.size()));
  Image im;im.rect(0,0,W,H,30,30,30);
  for(int x:{100,550}){
   double left=x*W/1000.;
   Image one;one.digit(left,36,128,180,1);
   for(size_t i=0;i<im.data.size();i+=4)if(one.data[i]==255)
      im.data[i]=im.data[i+1]=im.data[i+2]=180;
   im.rect(left+.31*128,36+.03*180,.38*128,.12*180,110,110,110);
   im.digit(left+128,36,128,180,2);
  }
  im.process(4);int32_t values[4];sl_score_values(values,4);
  if(values[0]!=12||values[1]!=12)std::cerr<<"Uneven 12 engine "<<engine<<" -> "<<values[0]<<"/"<<values[1]<<"\n";
  assert(values[0]==12&&values[1]==12);
 }
 // A transient, fully bright wrong glyph may have no optical evidence of
 // the confusion. Require the extra frame without forbidding real jumps.
 c[3+16]=c[3+17+16]=c[3+3*17+16]=2;
 assert(sl_score_configure(c.data(),c.size()));
 Image before,after;
 for(int x:{100,550}){
  before.number(x,100,400,500,2,12);
  after.number(x,100,400,500,2,72);
 }
 before.number(420,650,160,300,1,2);
 after.number(420,650,160,300,1,8);
 before.process();after.process(3);
 int32_t values[4];sl_score_values(values,4);
 assert(values[0]==12&&values[1]==12&&values[3]==2);
 after.process(1);sl_score_values(values,4);
 assert(values[0]==72&&values[1]==72&&values[3]==8);
}
void verifyAdaptiveOcr(){
 Config c{};c[0]=1;c[1]=1;c[2]=2;zone(c,0,10,10,200,220,2,1);
 assert(sl_score_configure(c.data(),c.size()));
 assert(sl_score_activity()==SL_SCORE_SEARCHING&&sl_score_interval_ms()==90);
 Image board;board.number(10,10,200,220,2,23,false,1);
 board.process();assert(sl_score_activity()==SL_SCORE_ACTIVE&&sl_score_interval_ms()==90);
 Image blank;blank.process(8);
 assert(sl_score_activity()==SL_SCORE_SEARCHING&&sl_score_interval_ms()==200);
 std::this_thread::sleep_for(2400ms);blank.process(1);
 assert(sl_score_activity()==SL_SCORE_MISSING&&sl_score_interval_ms()==500);
 auto enqueue=[&](Image& im){return sl_score_enqueue_frame(im.data.data(),nullptr,nullptr,W,H,W*4,4,0,0,0,0,0,0);};
 assert(enqueue(blank)==1);std::this_thread::sleep_for(200ms);assert(enqueue(blank)==0);
 // A candidate in a slow scan restores the fast confirmation cadence.
 board.process(1);assert(sl_score_interval_ms()==90);
 board.process(3);assert(sl_score_activity()==SL_SCORE_ACTIVE&&sl_score_interval_ms()==90);
 int32_t values[4];sl_score_values(values,4);assert(values[0]==23);
 // No new frames cannot produce stale acknowledged values.
 std::this_thread::sleep_for(3100ms);assert(sl_score_activity()==SL_SCORE_MISSING);
 sl_score_values(values,4);assert(values[0]==-1);
 sl_score_clear();assert(sl_score_activity()==SL_SCORE_SEARCHING);
 c[1]=0;assert(sl_score_configure(c.data(),c.size()));
 assert(sl_score_activity()==SL_SCORE_DISABLED&&sl_score_interval_ms()==0&&enqueue(board)==0);
 std::cout<<"OCR adaptive cadence, recovery, stale values, reset and disable OK\n";
}
int main(int argc,char** argv){
 if(argc>1&&std::string(argv[1])=="--adaptive-only"){verifyAdaptiveOcr();return 0;}
 verifyAdaptiveOcr();
 verifyPeriodAndScoreConfusions();
 if(argc>1&&std::string(argv[1])=="--confusions-only")return 0;
 verifyUneven21();
 verifyDistantClock();
 verifyDimTrailingZero();
 verifyPerspective();
 verifyGhostSegments();
 verifyAutomaticColours();
 verifyScoreAmbiguity();
 verifyDisplayFixtures();
 verifyGraphicFixtures();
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
 int32_t detail[SL_SCORE_DETAIL_INFO]{};
 int detailOK=0;
 std::thread requestDetail([&]{detailOK=sl_score_preview_detail(0,detail,SL_SCORE_DETAIL_INFO);});
 board.process(3);requestDetail.join();
 assert(detailOK);
 assert(detail[15]==256&&detail[16]==96&&detail[17]>0&&detail[9]==108&&detail[11]==2);
 const int token=detail[17],size=detail[15]*detail[16];
 std::vector<uint8_t> full(size),again(size);
 auto readDetail=[&](std::vector<uint8_t>& image){
  uint8_t page[SL_SCORE_DETAIL_PAGE]{};
  for(int offset=0;offset<size;offset+=SL_SCORE_DETAIL_PAGE){
   int len=sl_score_preview_detail_page(token,offset,page,SL_SCORE_DETAIL_PAGE);
   assert(len==std::min(int(SL_SCORE_DETAIL_PAGE),size-offset));
   std::copy_n(page,len,image.begin()+offset);
  }
  assert(!sl_score_preview_detail_page(token,size,page,SL_SCORE_DETAIL_PAGE));
 };
 readDetail(full);
 assert(*std::max_element(full.begin(),full.end())-*std::min_element(full.begin(),full.end())>100);
 Image nextFrame;nextFrame.rect(0,0,W,H,0,0,0);nextFrame.process(1);
 readDetail(again);assert(again==full);
 sl_score_clear();assert(!sl_score_preview_detail_page(token,0,again.data(),SL_SCORE_DETAIL_PAGE));
 assert(!sl_score_preview_detail(0,detail,SL_SCORE_DETAIL_INFO));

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
 // Live capture goes through a bounded worker, and must own the copied pixels.
 sl_score_clear();
 for(int i=0;i<3;i++){
  auto copy=board.data;
  const auto deadline=std::chrono::steady_clock::now()+2s;
  while(!sl_score_enqueue_frame(copy.data(),nullptr,nullptr,W,H,W*4,4,0,0,0,0,0,0)){
   assert(std::chrono::steady_clock::now()<deadline);std::this_thread::sleep_for(5ms);
  }
  assert(!sl_score_enqueue_frame(copy.data(),nullptr,nullptr,W,H,W*4,4,0,0,0,0,0,0));
  std::fill(copy.begin(),copy.end(),0);
  for(;;){
   sl_score_diagnostics(diag,SL_SCORE_DIAGNOSTIC_SIZE);
   if(diag[0]>=i+1)break;
   assert(std::chrono::steady_clock::now()<deadline);std::this_thread::sleep_for(10ms);
  }
  std::this_thread::sleep_for(100ms);
 }
 sl_score_values(result,4);assert(result[0]==8);
 assert(sl_score_configure(c.data(),c.size()));
 // Reject malformed settings without altering the installed configuration.
 Config malformed=c;malformed[3]=16;assert(!sl_score_configure(malformed.data(),malformed.size()));sl_score_config(copy.data(),copy.size());assert(copy==c);
 const auto enabledConfig=c;
 c[1]=0;assert(sl_score_configure(c.data(),c.size())&&!sl_score_enabled());
 assert(sl_score_config(copy.data(),copy.size())==int(c.size())&&copy==c);
 assert(!sl_score_enqueue_frame(image.data.data(),nullptr,nullptr,W,H,W*4,4,0,0,0,0,0,0));image.process();sl_score_values(result,4);assert(result[0]==-1);
 copy[1]=1;assert(sl_score_configure(copy.data(),copy.size())&&sl_score_enabled());
 assert(sl_score_config(copy.data(),copy.size())==int(c.size())&&copy==enabledConfig);
 Config noZones{};noZones[0]=1;noZones[1]=1;assert(!sl_score_configure(noZones.data(),noZones.size()));
 assert(sl_score_config(copy.data(),copy.size())==int(c.size())&&copy==enabledConfig);
 // V3: six independent exclusion clocks, same decoder as the match clock.
 std::vector<uint8_t> v3(SL_SCORE_CONFIG_V3_SIZE);v3[0]=3;v3[1]=1;v3[2]=2;
 Config exclusion{};zone(exclusion,2,100,100,600,300,3);
 for(int i=0;i<6;i++)std::copy_n(exclusion.data()+3+17*2,17,v3.data()+196+17*i);
 assert(sl_score_configure(v3.data(),v3.size()));
 std::vector<uint8_t> readV3(v3.size());assert(sl_score_config(readV3.data(),readV3.size())==int(v3.size())&&readV3==v3);
 Image exclusionTime;exclusionTime.number(100,100,600,300,3,158,true);
 exclusionTime.process();int32_t all[10]{};sl_score_values(all,10);
 for(int i=4;i<10;i++)assert(all[i]==158);
 Image invalidTime;invalidTime.number(100,100,600,300,3,347,true);
 invalidTime.process(1);sl_score_values(all,10);for(int i=4;i<10;i++)assert(all[i]==158);
 Image expiredTime;expiredTime.number(100,100,600,300,3,0,true);
 expiredTime.process(4);sl_score_values(all,10);for(int i=4;i<10;i++)assert(all[i]==0);
 Image endOne;endOne.number(100,100,600,300,3,1,true);
 endOne.process(4);sl_score_values(all,10);for(int i=4;i<10;i++)assert(all[i]==1);
 Image wrongSeven;wrongSeven.number(100,100,600,300,3,7,true);
 wrongSeven.process(4);sl_score_values(all,10);for(int i=4;i<10;i++)assert(all[i]==1||all[i]==-1);
 expiredTime.process(4);sl_score_values(all,10);for(int i=4;i<10;i++)assert(all[i]==0);
 // One penalty zone plus a separate, readable score. Test clean 1, 2
 // and genuine 7 glyphs as well as a dim top-bar reflection over a 1.
 auto single=v3;
 std::fill(single.begin()+196+17,single.begin()+196+17*6,0);
 zone(exclusion,0,100,650,300,250,2);
 std::copy_n(exclusion.data()+3,17,single.data()+3);
 auto penaltyImage=[](int value){Image im;im.number(100,650,300,250,2,21);im.number(100,100,600,300,3,value,true);return im;};
 for(int val:{21,42,11,12,1,27,47,17}){
  assert(sl_score_configure(single.data(),single.size()));
  auto clean=penaltyImage(val);clean.process(4);sl_score_values(all,10);assert(all[4]==val);
 }
 assert(sl_score_configure(single.data(),single.size()));
 auto ghost=penaltyImage(21);
 double pCell=600*W/1000./3.5,pLeft=100*W/1000.+2.5*pCell,pTop=100*H/1000.,pHeight=300*H/1000.;
 ghost.rect(pLeft+.31*pCell,pTop+.03*pHeight,.38*pCell,.12*pHeight,150,150,150);
 ghost.process(4);sl_score_values(all,10);assert(all[4]==21||all[4]==-1);
 assert(sl_score_configure(single.data(),single.size()));
 auto twentyTwo=penaltyImage(22);twentyTwo.process(4);
 auto bad27=penaltyImage(27);bad27.process(4);sl_score_values(all,10);assert(all[4]==22||all[4]==-1);
 // A blank final counter is confirmed only when the rest of the board is
 // readable and the last two seconds were actually reached.
 assert(sl_score_configure(single.data(),single.size()));
 auto three=penaltyImage(3);three.process(4);
 auto two=penaltyImage(2);two.process(4);sl_score_values(all,10);assert(all[4]==2);
 Image boardBlank;boardBlank.number(100,650,300,250,2,21);
 boardBlank.process(20);sl_score_values(all,10);assert(all[4]==0);
 auto malformedV3=v3;malformedV3[196+12]=2;assert(!sl_score_configure(malformedV3.data(),malformedV3.size()));
 std::cout<<"Scoreboard: validation, digits, clock, stale, orientation, disable and exclusions OK\n";
}
