#include <windows.h>
#include <shellapi.h>
#include <d3d11.h>
#include <dxgi1_2.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <mmreg.h>
#include <ksmedia.h>
#include <wrl/client.h>
#include <Processing.NDI.Lib.h>
#include <atomic>
#include <thread>
#include <vector>
#include <string>
#include <chrono>
#include <stdexcept>
#include <cstring>
#include <algorithm>
#include <functional>
#include <cwchar>
using Microsoft::WRL::ComPtr;
using namespace std::chrono;
static HWND window, nameBox, screenBox, fpsBox, audioBox, statusBox, startBox, stopBox, resolutionBox, startupBox;
static std::atomic<bool> running{false}, audioFailed{false};
static std::wstring configPath;
static HWND statsBox, headingBox, subtitleBox, logoBox;
static HBITMAP cardImages[2]{};
static HWND cards[2]{},pageLabel,prevPage,nextPage;
static int cardPage=0;
static constexpr int CARD_ID=100;
static HFONT uiFont, headingFont, boldFont;
static HBRUSH pageBrush, fieldBrush;
static std::atomic<unsigned long long> sentFrames{0};
static std::atomic<int> receivers{0};
static steady_clock::time_point startedAt;
static unsigned long long lastFrames=0;
static steady_clock::time_point lastSample;
static double measuredFps=0;
static std::wstring telemetryPath;
static std::atomic<unsigned> streamWidth{0},streamHeight{0};
static std::wstring streamName;
static bool streamAudio=false;
static constexpr COLORREF pageColor=RGB(24,28,36), fieldColor=RGB(39,46,57), textColor=RGB(236,240,246), mutedColor=RGB(165,178,195);
static void refreshStats(){
 auto now=steady_clock::now();auto frames=sentFrames.load();
 double elapsed=duration<double>(now-lastSample).count();
 if(elapsed>=0.5){measuredFps=frames>=lastFrames?(frames-lastFrames)/elapsed:0;lastFrames=frames;lastSample=now;}
 const bool active=running.load();
 const long long seconds=active?static_cast<long long>(duration_cast<std::chrono::seconds>(now-startedAt).count()):0LL;
 wchar_t buf[256];swprintf_s(buf,ARRAYSIZE(buf),L"%.1f FPS réels    |    %d récepteur(s)    |    %02lld:%02lld:%02lld",active?measuredFps:0.0,active?receivers.load():0,seconds/3600,(seconds/60)%60,seconds%60);
 SetWindowTextW(statsBox,buf);
 if(!telemetryPath.empty()){
  auto put=[&](const wchar_t* key,const std::wstring& value){WritePrivateProfileStringW(L"Capture",key,value.c_str(),telemetryPath.c_str());};
  put(L"Active",active?L"1":L"0");put(L"Name",streamName);
  put(L"FPS",std::to_wstring(active?measuredFps:0.0));put(L"Receivers",std::to_wstring(active?receivers.load():0));
  put(L"Width",std::to_wstring(active?streamWidth.load():0));put(L"Height",std::to_wstring(active?streamHeight.load():0));
  put(L"Audio",active&&streamAudio?L"1":L"0");put(L"Duration",std::to_wstring(seconds));
  put(L"Heartbeat",std::to_wstring(duration_cast<std::chrono::seconds>(system_clock::now().time_since_epoch()).count()));
 }
}
static void drawAction(const DRAWITEMSTRUCT* d){
 bool disabled=(d->itemState&ODS_DISABLED)!=0;bool pressed=(d->itemState&ODS_SELECTED)!=0;
 COLORREF bg=disabled?RGB(48,54,65):(d->CtlID==1?RGB(183,40,52):RGB(58,68,83));
 if(pressed&&!disabled)bg=RGB(115,38,47);
 HBRUSH b=CreateSolidBrush(bg);FillRect(d->hDC,&d->rcItem,pageBrush);auto oldBrush=SelectObject(d->hDC,b);auto oldPen=SelectObject(d->hDC,GetStockObject(NULL_PEN));RoundRect(d->hDC,d->rcItem.left,d->rcItem.top,d->rcItem.right,d->rcItem.bottom,12,12);SelectObject(d->hDC,oldPen);SelectObject(d->hDC,oldBrush);DeleteObject(b);
 wchar_t label[128];GetWindowTextW(d->hwndItem,label,128);
 SetBkMode(d->hDC,TRANSPARENT);SetTextColor(d->hDC,disabled?mutedColor:textColor);
 auto old=SelectObject(d->hDC,boldFont);RECT rect=d->rcItem;DrawTextW(d->hDC,label,-1,&rect,DT_CENTER|DT_VCENTER|DT_SINGLELINE);SelectObject(d->hDC,old);
 if(d->itemState&ODS_FOCUS){InflateRect(&rect,-4,-4);DrawFocusRect(d->hDC,&rect);}
}
static bool hiddenLaunch=false;
static NOTIFYICONDATAW tray{};
static std::thread worker;
static constexpr UINT STATUS=WM_APP+1, TRAY=WM_APP+2, FINISHED=WM_APP+3;
struct Screen { UINT adapter, output; std::wstring name; RECT bounds; bool primary; };
static std::vector<Screen> screens;
static void check(HRESULT hr,const char* message){if(FAILED(hr))throw std::runtime_error(message);}
static void status(const wchar_t* s){auto p=new std::wstring(s);if(!PostMessageW(window,STATUS,0,reinterpret_cast<LPARAM>(p)))delete p;}
static std::string utf8(const std::wstring& s){int n=WideCharToMultiByte(CP_UTF8,0,s.data(),(int)s.size(),nullptr,0,nullptr,nullptr);std::string out(n,'\0');if(n)WideCharToMultiByte(CP_UTF8,0,s.data(),(int)s.size(),out.data(),n,nullptr,nullptr);return out;}
static std::wstring read(HWND h){int n=GetWindowTextLengthW(h);std::wstring s(n+1,L'\0');GetWindowTextW(h,s.data(),n+1);s.resize(n);return s;}
static void enumerate(){screens.clear();SendMessageW(screenBox,CB_RESETCONTENT,0,0);ComPtr<IDXGIFactory1> factory;check(CreateDXGIFactory1(IID_PPV_ARGS(&factory)),"DXGI unavailable");for(UINT i=0;;i++){ComPtr<IDXGIAdapter1> adapter;auto hr=factory->EnumAdapters1(i,&adapter);if(hr==DXGI_ERROR_NOT_FOUND)break;check(hr,"Adapter enumeration");for(UINT j=0;;j++){ComPtr<IDXGIOutput> out;hr=adapter->EnumOutputs(j,&out);if(hr==DXGI_ERROR_NOT_FOUND)break;check(hr,"Output enumeration");DXGI_OUTPUT_DESC d{};if(FAILED(out->GetDesc(&d))||!d.AttachedToDesktop)continue;std::wstring label=std::wstring(d.DeviceName)+L" — "+std::to_wstring(d.DesktopCoordinates.right-d.DesktopCoordinates.left)+L"x"+std::to_wstring(d.DesktopCoordinates.bottom-d.DesktopCoordinates.top);MONITORINFO mi{};mi.cbSize=sizeof(mi);screens.push_back({i,j,label,d.DesktopCoordinates,GetMonitorInfoW(d.Monitor,&mi)!=FALSE&&(mi.dwFlags&MONITORINFOF_PRIMARY)!=0});SendMessageW(screenBox,CB_ADDSTRING,0,reinterpret_cast<LPARAM>(label.c_str()));}}if(!screens.empty())SendMessageW(screenBox,CB_SETCURSEL,0,0);}
// Preview is a local snapshot, deliberately not a second NDI sender.
static void clearPreview(){
 for(int n=0;n<2;n++){if(cardImages[n])DeleteObject(cardImages[n]);cardImages[n]=nullptr;if(cards[n])InvalidateRect(cards[n],nullptr,FALSE);}
}
static void syncCards(){
 clearPreview();int pages=std::max(1,(static_cast<int>(screens.size())+1)/2);cardPage=std::clamp(cardPage,0,pages-1);
 for(int n=0;n<2;n++){int i=cardPage*2+n;bool exists=i<static_cast<int>(screens.size());ShowWindow(cards[n],exists?SW_SHOW:SW_HIDE);EnableWindow(cards[n],exists&&!running);if(exists){auto title=L"Écran "+std::to_wstring(i+1)+(screens[i].primary?L" • Principal":L"");SetWindowTextW(cards[n],title.c_str());}}
 EnableWindow(prevPage,!running&&cardPage>0);EnableWindow(nextPage,!running&&cardPage+1<pages);
 auto title=screens.empty()?std::wstring(L"Aucun écran détecté"):std::to_wstring(screens.size())+L" écran(s)   |   "+std::to_wstring(cardPage+1)+L"/"+std::to_wstring(pages);SetWindowTextW(pageLabel,title.c_str());
}
static HBITMAP snapshot(const RECT& source){
 constexpr int cw=222,ch=126;int sw=source.right-source.left,sh=source.bottom-source.top;if(sw<=0||sh<=0)return nullptr;
 double scale=std::min(double(cw)/sw,double(ch)/sh);int dw=std::max(1,int(sw*scale)),dh=std::max(1,int(sh*scale));
 HDC desktop=GetDC(nullptr);if(!desktop)return nullptr;HDC mem=CreateCompatibleDC(desktop);HBITMAP bmp=mem?CreateCompatibleBitmap(desktop,cw,ch):nullptr;
 if(!bmp){if(mem)DeleteDC(mem);ReleaseDC(nullptr,desktop);return nullptr;}
 auto old=SelectObject(mem,bmp);RECT fill{0,0,cw,ch};FillRect(mem,&fill,static_cast<HBRUSH>(GetStockObject(BLACK_BRUSH)));SetStretchBltMode(mem,HALFTONE);SetBrushOrgEx(mem,0,0,nullptr);
 BOOL ok=StretchBlt(mem,(cw-dw)/2,(ch-dh)/2,dw,dh,desktop,source.left,source.top,sw,sh,SRCCOPY);SelectObject(mem,old);DeleteDC(mem);ReleaseDC(nullptr,desktop);if(!ok){DeleteObject(bmp);return nullptr;}return bmp;
}
static void refreshPreview(){
 if(running||!IsWindowVisible(window)||IsIconic(window))return;
 for(int n=0;n<2;n++){int i=cardPage*2+n;if(i>=static_cast<int>(screens.size()))continue;auto bmp=snapshot(screens[i].bounds);if(cardImages[n])DeleteObject(cardImages[n]);cardImages[n]=bmp;InvalidateRect(cards[n],nullptr,FALSE);}
}
static void drawCard(const DRAWITEMSTRUCT* d){
 int n=static_cast<int>(d->CtlID)-CARD_ID,i=cardPage*2+n;if(n<0||n>=2||i>=static_cast<int>(screens.size()))return;
 HDC dc=d->hDC;RECT r=d->rcItem;bool selected=i==SendMessageW(screenBox,CB_GETCURSEL,0,0);
 auto border=CreateSolidBrush(selected?RGB(235,65,79):RGB(82,96,115));FillRect(dc,&r,pageBrush);
 auto pen=SelectObject(dc,GetStockObject(NULL_PEN));auto brush=SelectObject(dc,border);RoundRect(dc,r.left,r.top,r.right,r.bottom,14,14);InflateRect(&r,-2,-2);SelectObject(dc,fieldBrush);RoundRect(dc,r.left,r.top,r.right,r.bottom,12,12);SelectObject(dc,brush);SelectObject(dc,pen);DeleteObject(border);
 SetBkMode(dc,TRANSPARENT);SetTextColor(dc,textColor);auto font=SelectObject(dc,boldFont);
 RECT title{r.left+8,r.top+6,r.right-8,r.top+30};auto label=L"Écran "+std::to_wstring(i+1)+(screens[i].primary?L" • Principal":L"");DrawTextW(dc,label.c_str(),-1,&title,DT_LEFT|DT_SINGLELINE|DT_END_ELLIPSIS);
 RECT pic{r.left+8,r.top+36,r.left+230,r.top+162};FillRect(dc,&pic,static_cast<HBRUSH>(GetStockObject(BLACK_BRUSH)));
 if(cardImages[n]){HDC mem=CreateCompatibleDC(dc);if(mem){auto old=SelectObject(mem,cardImages[n]);BitBlt(dc,pic.left,pic.top,222,126,mem,0,0,SRCCOPY);SelectObject(mem,old);DeleteDC(mem);}}
 else{SetTextColor(dc,mutedColor);DrawTextW(dc,running?L"Diffusion en cours":L"Aperçu indisponible",-1,&pic,DT_CENTER|DT_VCENTER|DT_SINGLELINE);}
 auto bounds=screens[i].bounds;auto resolution=std::to_wstring(bounds.right-bounds.left)+L" × "+std::to_wstring(bounds.bottom-bounds.top);
 SelectObject(dc,uiFont);SetTextColor(dc,mutedColor);RECT meta{r.left+8,r.top+170,r.right-8,r.top+194};DrawTextW(dc,resolution.c_str(),-1,&meta,DT_LEFT|DT_SINGLELINE);
 SelectObject(dc,boldFont);SetTextColor(dc,selected?RGB(245,110,120):mutedColor);RECT state{r.left+8,r.top+196,r.right-8,r.bottom-6};DrawTextW(dc,selected?L"✓ Sélectionné":L"Sélectionner",-1,&state,DT_LEFT|DT_SINGLELINE);SelectObject(dc,font);
 if(d->itemState&ODS_FOCUS){RECT focus=d->rcItem;InflateRect(&focus,-5,-5);DrawFocusRect(dc,&focus);}
}
struct ComApartment{HRESULT hr=CoInitializeEx(nullptr,COINIT_MULTITHREADED);~ComApartment(){if(SUCCEEDED(hr))CoUninitialize();}};
struct MixFormat{WAVEFORMATEX* p=nullptr;~MixFormat(){CoTaskMemFree(p);}};
static void audioLoop(NDIlib_send_instance_t sender){
 try{ComApartment com;check(com.hr,"COM audio");ComPtr<IMMDeviceEnumerator> en;check(CoCreateInstance(__uuidof(MMDeviceEnumerator),nullptr,CLSCTX_ALL,IID_PPV_ARGS(&en)),"Audio enumerator");ComPtr<IMMDevice> dev;check(en->GetDefaultAudioEndpoint(eRender,eMultimedia,&dev),"No audio output");ComPtr<IAudioClient> client;check(dev->Activate(__uuidof(IAudioClient),CLSCTX_ALL,nullptr,reinterpret_cast<void**>(client.GetAddressOf())),"Audio activation");MixFormat format;check(client->GetMixFormat(&format.p),"Audio format");auto f=format.p;bool floating=f->wFormatTag==WAVE_FORMAT_IEEE_FLOAT;bool pcm=f->wFormatTag==WAVE_FORMAT_PCM;if(f->wFormatTag==WAVE_FORMAT_EXTENSIBLE&&f->cbSize>=22){auto sub=reinterpret_cast<WAVEFORMATEXTENSIBLE*>(f)->SubFormat;floating=IsEqualGUID(sub,KSDATAFORMAT_SUBTYPE_IEEE_FLOAT);pcm=IsEqualGUID(sub,KSDATAFORMAT_SUBTYPE_PCM);}if(!(floating&&f->wBitsPerSample==32)&&!(pcm&&f->wBitsPerSample==16))throw std::runtime_error("Unsupported audio mix format");check(client->Initialize(AUDCLNT_SHAREMODE_SHARED,AUDCLNT_STREAMFLAGS_LOOPBACK,1000000,0,f,nullptr),"Audio loopback");ComPtr<IAudioCaptureClient> cap;check(client->GetService(IID_PPV_ARGS(&cap)),"Audio capture");check(client->Start(),"Audio start");std::vector<float> samples;while(running){UINT32 packets=0;check(cap->GetNextPacketSize(&packets),"Audio packet");while(packets&&running){BYTE* data=nullptr;UINT32 frames=0;DWORD flags=0;check(cap->GetBuffer(&data,&frames,&flags,nullptr,nullptr),"Audio buffer");try{samples.resize(size_t(frames)*f->nChannels);for(unsigned c=0;c<f->nChannels;c++)for(unsigned i=0;i<frames;i++){float v=0;if(!(flags&AUDCLNT_BUFFERFLAGS_SILENT)){const size_t index=size_t(i)*f->nBlockAlign+c*(f->wBitsPerSample/8);if(floating)std::memcpy(&v,data+index,4);else{short p;std::memcpy(&p,data+index,2);v=p/32768.f;}}samples[size_t(c)*frames+i]=v;}}catch(...){cap->ReleaseBuffer(frames);throw;}check(cap->ReleaseBuffer(frames),"Audio release");if(frames){NDIlib_audio_frame_v2_t af{};af.sample_rate=f->nSamplesPerSec;af.no_channels=f->nChannels;af.no_samples=frames;af.timecode=NDIlib_send_timecode_synthesize;af.p_data=samples.data();af.channel_stride_in_bytes=frames*sizeof(float);NDIlib_send_send_audio_v2(sender,&af);}check(cap->GetNextPacketSize(&packets),"Audio packet");}std::this_thread::sleep_for(milliseconds(5));}client->Stop();}catch(...){audioFailed=true;running=false;}
}
static void capture(Screen screen,std::string name,int fps,bool audio,int targetHeight){
 NDIlib_send_instance_t sender=nullptr;std::thread sound;bool initialized=false,failed=false;
 try{ComApartment com;check(com.hr,"COM video");if(!NDIlib_initialize())throw std::runtime_error("NDI runtime unavailable");initialized=true;NDIlib_send_create_t cfg{};cfg.p_ndi_name=name.c_str();cfg.clock_video=false;cfg.clock_audio=false;sender=NDIlib_send_create(&cfg);if(!sender)throw std::runtime_error("NDI sender failed");
 ComPtr<IDXGIFactory1> factory;check(CreateDXGIFactory1(IID_PPV_ARGS(&factory)),"DXGI factory");ComPtr<IDXGIAdapter1> adapter;check(factory->EnumAdapters1(screen.adapter,&adapter),"Screen adapter");ComPtr<IDXGIOutput> output;check(adapter->EnumOutputs(screen.output,&output),"Screen output");ComPtr<IDXGIOutput1> output1;check(output.As(&output1),"DXGI output");ComPtr<ID3D11Device> device;ComPtr<ID3D11DeviceContext> context;check(D3D11CreateDevice(adapter.Get(),D3D_DRIVER_TYPE_UNKNOWN,nullptr,D3D11_CREATE_DEVICE_BGRA_SUPPORT,nullptr,0,D3D11_SDK_VERSION,&device,nullptr,&context),"D3D11 device");ComPtr<IDXGIOutputDuplication> dup;check(output1->DuplicateOutput(device.Get(),&dup),"Desktop duplication");DXGI_OUTDUPL_DESC desc{};dup->GetDesc(&desc);if(desc.Rotation!=DXGI_MODE_ROTATION_IDENTITY&&desc.Rotation!=DXGI_MODE_ROTATION_UNSPECIFIED)throw std::runtime_error("Rotated screens not supported yet");D3D11_TEXTURE2D_DESC td{};td.Width=desc.ModeDesc.Width;td.Height=desc.ModeDesc.Height;td.MipLevels=1;td.ArraySize=1;td.Format=DXGI_FORMAT_B8G8R8A8_UNORM;td.SampleDesc.Count=1;td.Usage=D3D11_USAGE_STAGING;td.CPUAccessFlags=D3D11_CPU_ACCESS_READ;ComPtr<ID3D11Texture2D> staging;check(device->CreateTexture2D(&td,nullptr,&staging),"Staging texture");std::vector<unsigned char> pixels(size_t(td.Width)*td.Height*4);UINT outW=td.Width,outH=td.Height;if(targetHeight>0){outH=UINT(targetHeight);outW=std::max(2u,UINT(double(td.Width)*outH/td.Height)/2*2);}streamWidth=outW;streamHeight=outH;std::vector<unsigned char> scaled(size_t(outW)*outH*4);bool hasFrame=false;if(audio)sound=std::thread(audioLoop,sender);status(L"Diffusion NDI active");
 auto period=microseconds(1000000/fps);auto deadline=steady_clock::now();while(running){DXGI_OUTDUPL_FRAME_INFO info{};ComPtr<IDXGIResource> resource;HRESULT hr=dup->AcquireNextFrame(5,&info,&resource);if(SUCCEEDED(hr)){ComPtr<ID3D11Texture2D> frame;HRESULT result=resource.As(&frame);if(SUCCEEDED(result))context->CopyResource(staging.Get(),frame.Get());dup->ReleaseFrame();check(result,"Desktop texture");D3D11_MAPPED_SUBRESOURCE map{};check(context->Map(staging.Get(),0,D3D11_MAP_READ,0,&map),"Desktop mapping");for(UINT y=0;y<td.Height;y++)std::memcpy(pixels.data()+size_t(y)*td.Width*4,static_cast<BYTE*>(map.pData)+size_t(y)*map.RowPitch,size_t(td.Width)*4);context->Unmap(staging.Get(),0);hasFrame=true;}else if(hr!=DXGI_ERROR_WAIT_TIMEOUT)check(hr,"Capture lost; restart after display change");if(hasFrame){if(outW!=td.Width||outH!=td.Height){for(UINT y=0;y<outH;y++)for(UINT x=0;x<outW;x++)std::memcpy(scaled.data()+(size_t(y)*outW+x)*4,pixels.data()+(size_t(y)*td.Height/outH*td.Width+size_t(x)*td.Width/outW)*4,4);}NDIlib_video_frame_v2_t vf{};vf.xres=outW;vf.yres=outH;vf.FourCC=NDIlib_FourCC_video_type_BGRX;vf.frame_rate_N=fps;vf.frame_rate_D=1;vf.picture_aspect_ratio=float(td.Width)/td.Height;vf.frame_format_type=NDIlib_frame_format_type_progressive;vf.timecode=NDIlib_send_timecode_synthesize;vf.p_data=(outW==td.Width&&outH==td.Height)?pixels.data():scaled.data();vf.line_stride_in_bytes=outW*4;NDIlib_send_send_video_v2(sender,&vf);++sentFrames;if(sentFrames.load()%fps==0)receivers=NDIlib_send_get_no_connections(sender,0);}deadline+=period;auto now=steady_clock::now();if(deadline<now)deadline=now;std::this_thread::sleep_until(deadline);}
 }catch(const std::exception& e){failed=true;std::string msg=e.what();std::wstring wide(msg.begin(),msg.end());status((L"Erreur : "+wide).c_str());}
 running=false;if(sound.joinable())sound.join();if(sender)NDIlib_send_destroy(sender);if(initialized)NDIlib_destroy();if(audioFailed)status(L"Erreur audio : vérifier la sortie Windows.");else if(!failed)status(L"Diffusion arrêtée");PostMessageW(window,FINISHED,0,0);
}
static void controls(bool active){for(auto h:{nameBox,screenBox,fpsBox,audioBox,resolutionBox,startBox,GetDlgItem(window,3)})EnableWindow(h,!active);EnableWindow(stopBox,active);for(int n=0;n<2;n++)EnableWindow(cards[n],!active&&cardPage*2+n<static_cast<int>(screens.size()));EnableWindow(prevPage,!active&&cardPage>0);EnableWindow(nextPage,!active&&(cardPage+1)*2<static_cast<int>(screens.size()));}
static void stop(){running=false;if(worker.joinable())worker.join();controls(false);}
static void saveSettings(){if(configPath.empty())return;WritePrivateProfileStringW(L"Capture",L"Name",read(nameBox).c_str(),configPath.c_str());for(auto item:{std::pair<const wchar_t*,HWND>{L"Screen",screenBox},{L"FPS",fpsBox},{L"Resolution",resolutionBox}}){auto v=std::to_wstring(SendMessageW(item.second,CB_GETCURSEL,0,0));WritePrivateProfileStringW(L"Capture",item.first,v.c_str(),configPath.c_str());}WritePrivateProfileStringW(L"Capture",L"Audio",SendMessageW(audioBox,BM_GETCHECK,0,0)==BST_CHECKED?L"1":L"0",configPath.c_str());}
static void startupSetting(){HKEY key=nullptr;if(RegCreateKeyExW(HKEY_CURRENT_USER,L"Software\\Microsoft\\Windows\\CurrentVersion\\Run",0,nullptr,0,KEY_SET_VALUE,nullptr,&key,nullptr)!=ERROR_SUCCESS){SetWindowTextW(statusBox,L"Impossible de modifier le démarrage Windows.");return;}if(SendMessageW(startupBox,BM_GETCHECK,0,0)==BST_CHECKED){wchar_t path[32768];GetModuleFileNameW(nullptr,path,32768);std::wstring cmd=L"\""+std::wstring(path)+L"\" --tray";RegSetValueExW(key,L"SoundLiveCapture",0,REG_SZ,reinterpret_cast<const BYTE*>(cmd.c_str()),DWORD((cmd.size()+1)*sizeof(wchar_t)));}else RegDeleteValueW(key,L"SoundLiveCapture");RegCloseKey(key);}
static void start(){if(running)return;if(worker.joinable())worker.join();int i=(int)SendMessageW(screenBox,CB_GETCURSEL,0,0);auto name=utf8(read(nameBox));if(i<0||size_t(i)>=screens.size()||name.empty()){SetWindowTextW(statusBox,L"Choisir un écran et un nom.");return;}int fpsValues[]={25,30,50,60};int f=(int)SendMessageW(fpsBox,CB_GETCURSEL,0,0);if(f<0||f>3)f=0;int heights[]={0,720,1080,1440,2160};int ri=(int)SendMessageW(resolutionBox,CB_GETCURSEL,0,0);if(ri<0||ri>4)ri=0;saveSettings();streamName=read(nameBox);streamAudio=SendMessageW(audioBox,BM_GETCHECK,0,0)==BST_CHECKED;streamWidth=0;streamHeight=0;audioFailed=false;sentFrames=0;receivers=0;lastFrames=0;measuredFps=0;startedAt=lastSample=steady_clock::now();running=true;controls(true);clearPreview();SetWindowTextW(statusBox,L"Connexion NDI…");try{worker=std::thread(capture,screens[i],name,fpsValues[f],SendMessageW(audioBox,BM_GETCHECK,0,0)==BST_CHECKED,heights[ri]);}catch(...){running=false;controls(false);SetWindowTextW(statusBox,L"Impossible de démarrer la capture.");}}
static HWND control(const wchar_t* cls,const wchar_t* title,DWORD style,int x,int y,int w,int h,int id=0){HWND c=CreateWindowExW(0,cls,title,WS_CHILD|WS_VISIBLE|style,x,y,w,h,window,reinterpret_cast<HMENU>(INT_PTR(id)),GetModuleHandleW(nullptr),nullptr);SendMessageW(c,WM_SETFONT,reinterpret_cast<WPARAM>(uiFont),TRUE);return c;}
static LRESULT CALLBACK proc(HWND h,UINT msg,WPARAM wp,LPARAM lp){switch(msg){
case WM_CTLCOLORSTATIC:case WM_CTLCOLOREDIT:case WM_CTLCOLORLISTBOX:case WM_CTLCOLORBTN:{
 auto dc=reinterpret_cast<HDC>(wp);auto child=reinterpret_cast<HWND>(lp);
 bool field=msg==WM_CTLCOLOREDIT||msg==WM_CTLCOLORLISTBOX;
 SetTextColor(dc,child==subtitleBox?mutedColor:textColor);SetBkColor(dc,field?fieldColor:pageColor);return reinterpret_cast<LRESULT>(field?fieldBrush:pageBrush);}
case WM_DRAWITEM:{auto d=reinterpret_cast<DRAWITEMSTRUCT*>(lp);if(d->CtlType==ODT_BUTTON){if(d->CtlID>=CARD_ID&&d->CtlID<CARD_ID+2)drawCard(d);else drawAction(d);return TRUE;}break;}
case WM_TIMER:if(wp==1)refreshStats();else if(wp==2)refreshPreview();return 0;
case WM_COMMAND:switch(LOWORD(wp)){case 1:start();break;case 2:stop();break;case 3:if(!running)try{enumerate();cardPage=0;syncCards();refreshPreview();}catch(...){SetWindowTextW(statusBox,L"Erreur détection écrans");}break;case 4:ShowWindow(h,SW_SHOW);SetForegroundWindow(h);break;case 5:DestroyWindow(h);break;case 6:startupSetting();break;case 100:case 101:if(!running){int i=cardPage*2+LOWORD(wp)-CARD_ID;if(i<static_cast<int>(screens.size())){SendMessageW(screenBox,CB_SETCURSEL,i,0);saveSettings();for(auto card:cards)InvalidateRect(card,nullptr,FALSE);}}break;case 102:case 103:if(!running){cardPage+=LOWORD(wp)==102?-1:1;syncCards();refreshPreview();}break;}return 0;case STATUS:{auto p=reinterpret_cast<std::wstring*>(lp);SetWindowTextW(statusBox,p->c_str());lstrcpynW(tray.szTip,p->c_str(),ARRAYSIZE(tray.szTip));tray.uFlags=NIF_TIP;Shell_NotifyIconW(NIM_MODIFY,&tray);delete p;return 0;}case FINISHED:if(!running)controls(false);return 0;case TRAY:if(lp==WM_LBUTTONDBLCLK){ShowWindow(h,SW_SHOW);SetForegroundWindow(h);}else if(lp==WM_RBUTTONUP){POINT p;GetCursorPos(&p);HMENU menu=CreatePopupMenu();AppendMenuW(menu,MF_STRING,4,L"Ouvrir");AppendMenuW(menu,MF_STRING|(running?MF_GRAYED:0),1,L"Démarrer");AppendMenuW(menu,MF_STRING|(!running?MF_GRAYED:0),2,L"Arrêter");AppendMenuW(menu,MF_STRING,5,L"Quitter");SetForegroundWindow(h);TrackPopupMenu(menu,TPM_RIGHTBUTTON,p.x,p.y,0,h,nullptr);DestroyMenu(menu);}return 0;case WM_CLOSE:saveSettings();ShowWindow(h,SW_HIDE);return 0;case WM_DESTROY:KillTimer(h,1);KillTimer(h,2);clearPreview();saveSettings();stop();if(!telemetryPath.empty())DeleteFileW(telemetryPath.c_str());Shell_NotifyIconW(NIM_DELETE,&tray);PostQuitMessage(0);return 0;}return DefWindowProcW(h,msg,wp,lp);}
int WINAPI wWinMain(HINSTANCE instance,HINSTANCE,LPWSTR,int show){HANDLE mutex=CreateMutexW(nullptr,TRUE,L"Local\\SoundLiveCapture");if(!mutex||GetLastError()==ERROR_ALREADY_EXISTS){if(mutex)CloseHandle(mutex);return 0;}SetProcessDPIAware();pageBrush=CreateSolidBrush(pageColor);fieldBrush=CreateSolidBrush(fieldColor);uiFont=CreateFontW(-17,0,0,0,FW_NORMAL,FALSE,FALSE,FALSE,DEFAULT_CHARSET,0,0,CLEARTYPE_QUALITY,0,L"Segoe UI");headingFont=CreateFontW(-30,0,0,0,FW_BOLD,FALSE,FALSE,FALSE,DEFAULT_CHARSET,0,0,CLEARTYPE_QUALITY,0,L"Segoe UI");boldFont=CreateFontW(-17,0,0,0,FW_BOLD,FALSE,FALSE,FALSE,DEFAULT_CHARSET,0,0,CLEARTYPE_QUALITY,0,L"Segoe UI");WNDCLASSW wc{};wc.lpfnWndProc=proc;wc.hInstance=instance;wc.lpszClassName=L"SoundLiveCapture";wc.hCursor=LoadCursor(nullptr,IDC_ARROW);wc.hbrBackground=pageBrush;wc.hIcon=LoadIconW(instance,MAKEINTRESOURCEW(101));RegisterClassW(&wc);window=CreateWindowW(wc.lpszClassName,L"SoundLive Capture",WS_OVERLAPPED|WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX,CW_USEDEFAULT,CW_USEDEFAULT,570,820,nullptr,nullptr,instance,nullptr);if(!window){CloseHandle(mutex);return 1;}
 logoBox=control(L"STATIC",L"",SS_ICON,24,20,40,40);
 SendMessageW(logoBox,STM_SETICON,reinterpret_cast<WPARAM>(LoadIconW(instance,MAKEINTRESOURCEW(101))),0);
 headingBox=control(L"STATIC",L"SoundLive  |  CAPTURE",0,76,16,450,42);
 SendMessageW(headingBox,WM_SETFONT,reinterpret_cast<WPARAM>(headingFont),TRUE);
 subtitleBox=control(L"STATIC",L"DIFFUSION NDI  •  Configuration du poste",0,26,62,510,24);
 control(L"STATIC",L"Nom de la source NDI",0,26,104,500,24);
 nameBox=control(L"EDIT",L"SoundLive Capture",WS_BORDER|ES_AUTOHSCROLL|WS_TABSTOP,26,130,500,31);
 control(L"STATIC",L"01  •  ÉCRAN À DIFFUSER",0,26,176,340,25);
 screenBox=control(L"COMBOBOX",L"",CBS_DROPDOWNLIST,0,0,1,1);ShowWindow(screenBox,SW_HIDE);
 control(L"BUTTON",L"Actualiser",BS_OWNERDRAW|WS_TABSTOP,402,172,124,32,3);
 cards[0]=control(L"BUTTON",L"Écran 1",BS_OWNERDRAW|WS_TABSTOP,26,212,246,228,100);
 cards[1]=control(L"BUTTON",L"Écran 2",BS_OWNERDRAW|WS_TABSTOP,280,212,246,228,101);
 pageLabel=control(L"STATIC",L"",0,26,454,320,26);
 prevPage=control(L"BUTTON",L"‹",BS_OWNERDRAW|WS_TABSTOP,414,448,50,32,102);
 nextPage=control(L"BUTTON",L"›",BS_OWNERDRAW|WS_TABSTOP,476,448,50,32,103);
 control(L"STATIC",L"02  •  PARAMÈTRES DE DIFFUSION",0,26,492,500,24);
 control(L"STATIC",L"Résolution",0,26,524,230,24);
 control(L"STATIC",L"Images par seconde",0,290,524,236,24);
 resolutionBox=control(L"COMBOBOX",L"",CBS_DROPDOWNLIST|WS_TABSTOP,26,550,236,160);
 for(auto value:{L"Native",L"720p",L"1080p",L"1440p",L"2160p"})SendMessageW(resolutionBox,CB_ADDSTRING,0,reinterpret_cast<LPARAM>(value));
 SendMessageW(resolutionBox,CB_SETCURSEL,0,0);
 fpsBox=control(L"COMBOBOX",L"",CBS_DROPDOWNLIST|WS_TABSTOP,290,550,236,140);
 for(auto value:{L"25",L"30",L"50",L"60"})SendMessageW(fpsBox,CB_ADDSTRING,0,reinterpret_cast<LPARAM>(value));
 SendMessageW(fpsBox,CB_SETCURSEL,0,0);
 audioBox=control(L"BUTTON",L"Diffuser le son système",BS_AUTOCHECKBOX|WS_TABSTOP,26,590,500,28);SendMessageW(audioBox,BM_SETCHECK,BST_CHECKED,0);
 startupBox=control(L"BUTTON",L"Ouvrir au démarrage de Windows",BS_AUTOCHECKBOX|WS_TABSTOP,26,620,500,28,6);
 startBox=control(L"BUTTON",L"DÉMARRER LA DIFFUSION",BS_OWNERDRAW|WS_TABSTOP,26,660,290,42,1);
 stopBox=control(L"BUTTON",L"ARRÊTER",BS_OWNERDRAW|WS_TABSTOP,328,660,198,42,2);EnableWindow(stopBox,FALSE);
 statusBox=control(L"STATIC",L"Prêt à diffuser",0,26,714,500,25);SendMessageW(statusBox,WM_SETFONT,reinterpret_cast<WPARAM>(boldFont),TRUE);
 statsBox=control(L"STATIC",L"0 FPS réels    |    0 récepteur(s)    |    00:00:00",0,26,742,500,25);
 lastSample=steady_clock::now();SetTimer(window,1,1000,nullptr);SetTimer(window,2,2000,nullptr);
 try{enumerate();}catch(...){SetWindowTextW(statusBox,L"Erreur détection écrans");}wchar_t local[32768];DWORD len=GetEnvironmentVariableW(L"LOCALAPPDATA",local,32768);if(len&&len<32768){std::wstring dir=std::wstring(local)+L"\\SoundLiveCapture";CreateDirectoryW(dir.c_str(),nullptr);configPath=dir+L"\\settings.ini";telemetryPath=dir+L"\\capture-status.ini";wchar_t saved[256];GetPrivateProfileStringW(L"Capture",L"Name",L"SoundLive Capture",saved,256,configPath.c_str());SetWindowTextW(nameBox,saved);for(auto item:{std::pair<const wchar_t*,HWND>{L"Screen",screenBox},{L"FPS",fpsBox},{L"Resolution",resolutionBox}}){auto index=GetPrivateProfileIntW(L"Capture",item.first,0,configPath.c_str());if(index<SendMessageW(item.second,CB_GETCOUNT,0,0))SendMessageW(item.second,CB_SETCURSEL,index,0);}SendMessageW(audioBox,BM_SETCHECK,GetPrivateProfileIntW(L"Capture",L"Audio",1,configPath.c_str())?BST_CHECKED:BST_UNCHECKED,0);}HKEY runKey=nullptr;if(RegOpenKeyExW(HKEY_CURRENT_USER,L"Software\\Microsoft\\Windows\\CurrentVersion\\Run",0,KEY_QUERY_VALUE,&runKey)==ERROR_SUCCESS){if(RegQueryValueExW(runKey,L"SoundLiveCapture",nullptr,nullptr,nullptr,nullptr)==ERROR_SUCCESS)SendMessageW(startupBox,BM_SETCHECK,BST_CHECKED,0);RegCloseKey(runKey);}tray.cbSize=sizeof(tray);tray.hWnd=window;tray.uID=1;tray.uFlags=NIF_MESSAGE|NIF_ICON|NIF_TIP;tray.uCallbackMessage=TRAY;tray.hIcon=LoadIconW(instance,MAKEINTRESOURCEW(101));lstrcpynW(tray.szTip,L"SoundLive Capture",ARRAYSIZE(tray.szTip));Shell_NotifyIconW(NIM_ADD,&tray);cardPage=std::max(0,static_cast<int>(SendMessageW(screenBox,CB_GETCURSEL,0,0)))/2;syncCards();if(!wcsstr(GetCommandLineW(),L"--tray")){ShowWindow(window,show);refreshPreview();}MSG msg;while(GetMessageW(&msg,nullptr,0,0)>0){TranslateMessage(&msg);DispatchMessageW(&msg);}CloseHandle(mutex);return 0;}
