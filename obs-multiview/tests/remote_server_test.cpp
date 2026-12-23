#include "remote_server.hpp"
#include "camera_source_policy.hpp"
#include <QCoreApplication>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QEventLoop>
#include <QUrl>
#include <cstdlib>
#include <iostream>

struct Reply { int code=0; QByteArray body,id; };
void require(bool ok,const char *label) {
    if(!ok){std::cerr<<"FAILED: "<<label<<"\n";std::abort();}
}
int main(int argc,char **argv){
    QCoreApplication app(argc,argv);
    using sl::resolveCameraName;
    require(resolveCameraName("PC (CAM4)",{"PC (CAM4)","PC2 (CAM4)"})=="PC (CAM4)","exact NDI camera");
    require(resolveCameraName("CAM4",{"PC (CAM4)","PC (CAM3)"})=="PC (CAM4)","unique short camera");
    require(resolveCameraName("CAM4",{"PC (CAM4)","PC2 (CAM4)"})=="CAM4","ambiguous name untouched");
    require(resolveCameraName("CAM4",{"PC (CAM3)"},"PC (CAM4)")=="PC (CAM4)","discovery loss retains identity");
    require(resolveCameraName("pc (cam4)",{"PC (CAM4)"})=="PC (CAM4)","case mismatch");
    int actionValue=0;
    sl::RemoteServer server(nullptr,[&]{return QJsonObject{{"value",actionValue}};},
        [&](QString key,int value){if(key=="capture")actionValue=value;},
        [](QSize size){QImage image(size,QImage::Format_RGB32);image.fill(Qt::red);return image;});
    require(server.start(QHostAddress::LocalHost,10,QSize(320,180)),"listen");
    const auto url=QUrl(server.url());
    const QByteArray auth="Bearer "+url.fragment().toLatin1();
    QNetworkAccessManager client;
    auto request=[&](const QString &path,bool authorized,const QByteArray &body={},const QByteArray &id={}){
        QNetworkRequest req(QUrl(QString("http://127.0.0.1:8775")+path));
        if(authorized)req.setRawHeader("Authorization",auth);
        if(!id.isEmpty())req.setRawHeader("X-Frame-Id",id);
        if(!body.isEmpty())req.setHeader(QNetworkRequest::ContentTypeHeader,"application/json");
        QNetworkReply *r=body.isEmpty()?client.get(req):client.post(req,body);
        QEventLoop loop;
        QObject::connect(r,&QNetworkReply::finished,&loop,&QEventLoop::quit);
        QTimer::singleShot(3000,&loop,&QEventLoop::quit);
        if(!r->isFinished())loop.exec();
        Reply result{r->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt(),r->readAll(),r->rawHeader("X-Frame-Id")};
        if(!r->isFinished())r->abort();
        r->deleteLater();return result;
    };
    require(request("/",false).code==200,"controller HTML");
    require(request("/api/state",false).code==401,"state protected");
    require(request("/mosaic.jpg",false).code==401,"video protected");
    require(request("/api/action",false,R"({"action":"capture","value":10})").code==401,"commands protected");
    require(actionValue==0,"unauthorized command ignored");
    require(request("/api/action",true,R"({"action":"capture","value":10})").code==200,"authorized command");
    require(actionValue==10,"command executed");
    require(request("/api/state",true).body.contains("\"value\":10"),"state response");
    Reply jpeg;
    for(int i=0;i<20;i++){
        jpeg=request("/mosaic.jpg",true);
        if(jpeg.code==200)break;
        QEventLoop pause;QTimer::singleShot(100,&pause,&QEventLoop::quit);pause.exec();
    }
    require(jpeg.code==200&&!jpeg.id.isEmpty(),"mosaic available");
    require(!QImage::fromData(jpeg.body,"JPEG").isNull(),"valid JPEG");
    // Encoder can legitimately advance while checking, so either 204 or a
    // different frame is valid. Receiving the same frame bytes is not.
    const auto next=request("/mosaic.jpg",true,{},jpeg.id);
    require(next.code==204||(next.code==200&&next.id!=jpeg.id),"skip duplicate frame");
    server.stop();
    require(!server.running(),"server shutdown");
    std::cout<<"Remote replay HTTP tests OK\n";
}
