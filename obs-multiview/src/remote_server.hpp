#pragma once
#include <QBuffer>
#include <QVariant>
#include <algorithm>
#include <memory>
#include <utility>
#include <QElapsedTimer>
#include <QHostAddress>
#include <QJsonDocument>
#include <QJsonObject>
#include <QRandomGenerator>
#include <QTcpServer>
#include <QTcpSocket>
#include <QTimer>
#include <QImage>
#include <functional>
#include <condition_variable>
#include <mutex>
#include <thread>
#include <chrono>
#include "remote_ui.hpp"

namespace sl {
// A single bounded worker compresses the shared mosaic. No NDI receiver here.
class RemoteJpeg {
public:
    RemoteJpeg():worker_([this]{run();}) {}
    ~RemoteJpeg(){
        { std::lock_guard<std::mutex> l(m_); stop_=true; }
        cv_.notify_one(); worker_.join();
    }
    void submit(QImage img){
        std::lock_guard<std::mutex> l(m_);
        if (!pending_.isNull() || busy_) return; // never queue stale frames
        pending_=std::move(img); cv_.notify_one();
    }
    bool readyForFrame(){
        std::lock_guard<std::mutex> l(m_);return !busy_&&pending_.isNull();
    }
    std::pair<QByteArray,quint64> latest(){
        std::lock_guard<std::mutex> l(m_);
        return {std::chrono::steady_clock::now()-encodedAt_>std::chrono::seconds(2)?QByteArray{}:jpeg_,serial_};
    }
private:
    void run(){
        for(;;){
            QImage img;
            {std::unique_lock<std::mutex> l(m_); cv_.wait(l,[this]{return stop_||!pending_.isNull();});
             if(stop_) return; img=std::move(pending_); pending_=QImage{}; busy_=true;}
            QByteArray jpeg; QBuffer buffer(&jpeg); buffer.open(QIODevice::WriteOnly);
            const bool ok=img.save(&buffer,"JPEG",62);
            {std::lock_guard<std::mutex> l(m_); if(ok){jpeg_=std::move(jpeg);++serial_;encodedAt_=std::chrono::steady_clock::now();}busy_=false;}
        }
    }
    std::mutex m_; std::condition_variable cv_; QImage pending_; QByteArray jpeg_;
    bool stop_=false,busy_=false; quint64 serial_=0;
    std::chrono::steady_clock::time_point encodedAt_{};
    std::thread worker_;
};

class RemoteServer final : public QObject {
public:
    using State = std::function<QJsonObject()>;
    using Action = std::function<void(QString,int)>;
    using Mosaic = std::function<QImage(QSize)>;
    RemoteServer(QObject *parent, State state, Action action, Mosaic mosaic)
        :QObject(parent),state_(std::move(state)),action_(std::move(action)),mosaic_(std::move(mosaic)){
        connect(&server_,&QTcpServer::newConnection,this,[this]{accept();});
        connect(&timer_,&QTimer::timeout,this,[this]{
            if(jpeg_ && demand_.isValid() && demand_.elapsed()<2000 && jpeg_->readyForFrame())
                jpeg_->submit(mosaic_(size_));
        });
    }
    bool start(const QHostAddress &address, int fps, QSize size){
        stop();
        if(address.isNull() || address.protocol()!=QAbstractSocket::IPv4Protocol || address==QHostAddress::AnyIPv4)return false;
        token_.clear();
        for(int i=0;i<4;i++)token_+=QByteArray::number(QRandomGenerator::system()->generate(),16).rightJustified(8,'0');
        if(!server_.listen(address,8775))return false;
        size_=size; jpeg_=std::make_unique<RemoteJpeg>(); demand_.invalidate();
        timer_.start(1000/std::clamp(fps,5,25));return true;
    }
    bool running()const{return server_.isListening();}
    QString url() const{
        return QString("http://%1:%2/#%3").arg(server_.serverAddress().toString()).arg(server_.serverPort()).arg(QString::fromLatin1(token_));
    }
    QString error()const{return server_.errorString();}
    void stop(){
        timer_.stop();server_.close();
        const auto sockets=findChildren<QTcpSocket*>(QString(),Qt::FindDirectChildrenOnly);
        for(auto *s:sockets){s->abort();s->deleteLater();}
        jpeg_.reset();token_.clear();
    }
    ~RemoteServer() override{stop();}
private:
    static void send(QTcpSocket *s,int code,const QByteArray &type,const QByteArray &body,const QByteArray &extra={}){
        const QByteArray reason=code==200?"OK":code==204?"No Content":code==401?"Unauthorized":code==503?"Service Unavailable":"Bad Request";
        s->write("HTTP/1.1 "+QByteArray::number(code)+" "+reason+"\r\nContent-Type: "+type+
                 "\r\nContent-Length: "+QByteArray::number(body.size())+
                 "\r\n"+extra+"Connection: close\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nReferrer-Policy: no-referrer\r\nContent-Security-Policy: default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' blob:; frame-ancestors 'none'\r\n\r\n"+body);
        s->disconnectFromHost();
    }
    void accept(){
        while(server_.hasPendingConnections()){
            auto *s=server_.nextPendingConnection();if(!s)continue;
            s->setParent(this);
            if(findChildren<QTcpSocket*>(QString(),Qt::FindDirectChildrenOnly).size()>16){s->abort();s->deleteLater();continue;}
            s->setReadBufferSize(8192);
            connect(s,&QTcpSocket::disconnected,s,&QObject::deleteLater);
            QTimer::singleShot(4000,s,[s]{s->abort();s->deleteLater();});
            auto data=std::make_shared<QByteArray>();
            connect(s,&QTcpSocket::readyRead,s,[this,s,data]{
                if(s->property("answered").toBool()){s->readAll();return;}
                *data+=s->readAll();
                const auto end=data->indexOf("\r\n\r\n");
                if(data->size()>8192){s->setProperty("answered",true);send(s,400,"text/plain","Request too large");return;}
                if(end<0)return;
                const auto lines=data->left(end).split('\n');
                const auto parts=lines.value(0).trimmed().split(' ');
                QByteArray auth,frameId; int len=0; bool invalid=false;
                for(auto line:lines){
                    const auto colon=line.indexOf(':');if(colon<0)continue;
                    const auto key=line.left(colon).trimmed().toLower(),value=line.mid(colon+1).trimmed();
                    if(key=="authorization")auth=value;
                    if(key=="x-frame-id")frameId=value;
                    if(key=="content-length"){bool ok=false;len=value.toInt(&ok);if(!ok||len<0||len>2048)invalid=true;}
                    if(key=="transfer-encoding")invalid=true;
                }
                if(invalid||parts.size()!=3){s->setProperty("answered",true);send(s,400,"text/plain","Invalid request");return;}
                if(data->size()<end+4+len)return;
                s->setProperty("answered",true);
                handle(s,parts[0],parts[1],auth,frameId,data->mid(end+4,len));
            });
        }
    }
    void handle(QTcpSocket *s,const QByteArray &method,const QByteArray &path,const QByteArray &auth,const QByteArray &frameId,const QByteArray &body){
        if(method=="GET"&&(path=="/"||path=="/monitor")){send(s,200,"text/html; charset=utf-8",RemoteHtml);return;}
        if(token_.isEmpty()||auth!="Bearer "+token_){send(s,401,"text/plain","Unauthorized");return;}
        if(method=="GET"&&path=="/api/state"){send(s,200,"application/json",QJsonDocument(state_()).toJson(QJsonDocument::Compact));return;}
        if(method=="GET"&&path=="/mosaic.jpg"){
            demand_.start();
            if(!jpeg_){send(s,503,"text/plain","Mosaic warming up");return;}
            // Long-poll a new frame rather than returning 204 repeatedly at
            // 30 HTTP connections/s for a 5–15 fps mosaic. Each socket still
            // has the existing 4-second lifetime and 16-client limit.
            auto replyIfNew=[this,s,frameId](){
                if(!jpeg_||s->state()!=QAbstractSocket::ConnectedState)return true;
                const auto frame=jpeg_->latest();
                const auto id=QByteArray::number(frame.second);
                if(frame.first.isEmpty()||frameId==id)return false;
                send(s,200,"image/jpeg",frame.first,"X-Frame-Id: "+id+"\r\n");
                return true;
            };
            if(replyIfNew())return;
            auto *waiter=new QTimer(s);waiter->setInterval(15);
            auto elapsed=std::make_shared<QElapsedTimer>();elapsed->start();
            connect(waiter,&QTimer::timeout,s,[this,s,waiter,elapsed,replyIfNew]{
                if(replyIfNew()){waiter->stop();return;}
                if(elapsed->elapsed()>=700){
                    waiter->stop();
                    if(jpeg_&& !jpeg_->latest().first.isEmpty())send(s,204,"text/plain",{});
                    else send(s,503,"text/plain","Mosaic warming up");
                }
            });
            waiter->start();
            return;
        }
        if(method=="POST"&&path=="/api/action"){
            const auto doc=QJsonDocument::fromJson(body);
            if(!doc.isObject()||!doc.object().value("action").isString()){send(s,400,"text/plain","Invalid action");return;}
            const auto obj=doc.object();action_(obj.value("action").toString(),obj.value("value").toInt());
            send(s,200,"application/json",QJsonDocument(state_()).toJson(QJsonDocument::Compact));return;
        }
        send(s,400,"text/plain","Unknown endpoint");
    }
    QTcpServer server_;QTimer timer_;QByteArray token_;QSize size_;QElapsedTimer demand_;
    std::unique_ptr<RemoteJpeg> jpeg_;State state_;Action action_;Mosaic mosaic_;
};
}
