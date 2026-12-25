#pragma once
#include "replay_track.hpp"
#include "replay_output.hpp"
#include "replay_preview_policy.hpp"
#include "replay_scrub.hpp"
#include "replay_capture_policy.hpp"
#include "replay_memory_policy.hpp"
#include <obs-module.h>
#include <obs-frontend-api.h>
#include <QWidget>
#include <QMetaObject>
#include <QApplication>
#include <QKeyEvent>
#include <QJsonObject>
#include <QJsonArray>
#include <QBoxLayout>
#include <QCheckBox>
#include <QComboBox>
#include <QElapsedTimer>
#include <QLabel>
#include <QPushButton>
#include <QSet>
#include <QSignalBlocker>
#include <QSlider>
#include <QTimer>
#include <QPixmap>
#include <QBuffer>
#include <QFileInfo>
#include <QImageReader>
#include <QSettings>
#include <QInputDialog>
#include <QStringList>
#include <functional>
#include <map>
#include <vector>
#include <algorithm>
#include <cmath>

namespace sl {
// UI thread only. Track workers retain compressed frames independently.
class ReplayPanel final : public QWidget {
public:
    explicit ReplayPanel(QWidget *parent, std::function<void()> changed, QSettings &settings)
        : QWidget(parent), changed_(std::move(changed)), settings_(settings) {
        auto *root = new QHBoxLayout(this);
        root->setContentsMargins(2,0,2,0);
        preview_ = new QLabel("Aperçu replay", this);
        preview_->setFixedSize(240,135);
        preview_->setAlignment(Qt::AlignCenter);
        preview_->setStyleSheet("background:#101216;");
        root->addWidget(preview_);
        auto *right = new QVBoxLayout;
        root->addLayout(right,1);
        auto *setup = new QHBoxLayout;
        right->addLayout(setup);
        enabled_ = new QCheckBox("REPLAY", this);
        buffer_ = new QComboBox(this);
        for (int n : {15,30,60,90,120}) buffer_->addItem(QString("Buffer %1 s").arg(n),n);
        buffer_->setCurrentIndex(2);
        budget_=new QComboBox(this);
        for(int n:{512,1024,2048,4096})budget_->addItem(QString("RAM buffer %1 Mio max").arg(n),n);
        budget_->setCurrentIndex(1);
        fps_ = new QComboBox(this);
        fps_->addItem("25 i/s",25);
        fps_->addItem("50 i/s",50);
        fps_->addItem("60 i/s",60);
        duration_ = new QComboBox(this);
        for (int n : {5,10,15,20,30,45,60}) duration_->addItem(QString("%1 s").arg(n),n);
        duration_->setCurrentIndex(1);
        capture_ = new QPushButton("CAPTURER", this);
        syncButton_ = new QPushButton("SYNCHRO REPLAY", this);
        syncButton_->setToolTip("Compensation temporelle par caméra, uniquement pour le Replay");
        setup->addWidget(enabled_); setup->addWidget(buffer_); setup->addWidget(budget_); setup->addWidget(fps_);
        setup->addWidget(duration_); setup->addWidget(capture_); setup->addWidget(syncButton_); setup->addStretch();
        auto *quick = new QHBoxLayout;
        right->addLayout(quick);
        for (int n : {5,10,15,30}) {
            auto *b = new QPushButton(QString("CAPTURE %1 s").arg(n), this);
            b->setMinimumHeight(36);
            if(n==5||n==10||n==15)b->setToolTip(QString("Capture %1 s · %2").arg(n).arg(n==5?"X":n==10?"C":"V"));
            b->setStyleSheet("background:#1b5794;");
            quick->addWidget(b);
            quickButtons_.push_back(b);
            connect(b,&QPushButton::clicked,this,[this,n]{
                if (!capture_->isEnabled()) return;
                duration_->setCurrentIndex(duration_->findData(n)); capture();
            });
        }
        auto *play = new QHBoxLayout;
        right->addLayout(play);
        angle_ = new QComboBox(this);
        angle_->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        angle_->setMinimumContentsLength(12);
        speed_ = new QComboBox(this);
        for (int n : {25,50,75,100}) speed_->addItem(QString("%1 %").arg(n),n);
        speed_->setCurrentIndex(1);
        previewButton_ = new QPushButton("APERÇU",this);
        previewButton_->setStyleSheet("background:#1b5794;");
        airButton_ = new QPushButton("DIFFUSION REPLAY",this);
        liveButton_ = new QPushButton("REVENIR DIRECT",this);
        restartButton_ = new QPushButton("RELANCER REPLAY",this);
        restartButton_->setStyleSheet("background:#1b5794;");
        restartButton_->setToolTip("R : relancer la même action depuis le début");
        liveButton_->setStyleSheet("background:#18633e;");
        airButton_->setToolTip("Entrée : diffuser le replay préparé");
        liveButton_->setToolTip("Entrée : retour au direct");
        play->addWidget(angle_,1); play->addWidget(speed_);
        auto *onAir = new QHBoxLayout;
        onAir->addWidget(previewButton_,1); onAir->addWidget(airButton_,1); onAir->addWidget(restartButton_,1); onAir->addWidget(liveButton_,1);
        right->addLayout(onAir);
        airButton_->setStyleSheet("background:#a44d09;");
        seek_ = new QSlider(Qt::Horizontal,this);
        seek_->setRange(0,1000);
        seek_->setTracking(true);
        seek_->setToolTip("↑ : image suivante · ↓ : image précédente");
        for (auto *b : {previewButton_,airButton_,restartButton_,liveButton_}) b->setMinimumHeight(52);
        seek_->setMinimumHeight(98);
        seek_->setStyleSheet("QSlider::groove:horizontal{height:22px;background:#344155;border-radius:11px;}"
                             "QSlider::handle:horizontal{width:86px;margin:-32px 0;background:#ffca68;border-radius:43px;}");
        right->addWidget(seek_);
        state_ = new QLabel("Replay désactivé",this);
        info_ = new QLabel(this);
        state_->setWordWrap(true);
        info_->setWordWrap(true);
        right->addWidget(state_); right->addWidget(info_);
        connect(enabled_, &QCheckBox::toggled, this, [this](bool on) {
            if (!on) reset(); else state_->setText("Remplissage du buffer…");
            changed_(); updateButtons();
        });
        connect(buffer_, &QComboBox::currentIndexChanged, this, [this](int) { configure(); });
        connect(fps_, &QComboBox::currentIndexChanged, this, [this](int) { configure(); });
        connect(budget_, &QComboBox::currentIndexChanged, this, [this](int) { configure(); });
        connect(capture_, &QPushButton::clicked, this, [this] { capture(); });
        connect(syncButton_, &QPushButton::clicked, this, [this] {
            if(!canSync())return;
            QStringList names;
            for(const auto &[name,track]:tracks_)names<<name;
            bool ok=false;
            const auto name=QInputDialog::getItem(this,"Synchronisation Replay","Caméra à corriger :",names,
                std::max(0,static_cast<int>(names.indexOf(selectedAngle()))),false,&ok);
            if(!ok||!tracks_.count(name)||!canSync())return;
            const int ms=QInputDialog::getInt(this,"Synchronisation Replay",
                "Décalage (ms) · positif = avancer une caméra en retard.\nNégatif = retarder une caméra en avance.",
                syncOffset(name),-kReplayMaxSyncMs,kReplayMaxSyncMs,10,&ok);
            if(ok)setSyncOffset(name,ms);
        });
        connect(previewButton_, &QPushButton::clicked, this, [this] {
            scrub_.cancel();
            if (playing_) { playing_ = false; if(air_)state_->setText("REPLAY À L’ANTENNE · pause"); updateButtons(); return; }
            startPlayback();
        });
        connect(airButton_, &QPushButton::clicked, this, [this] { goAir(); });
        connect(restartButton_, &QPushButton::clicked, this, [this] { restartReplay(true); });
        connect(liveButton_, &QPushButton::clicked, this, [this] { finish("Retour direct"); });
        connect(angle_, &QComboBox::currentIndexChanged, this, [this](int) {
            if (clips_.empty()) return;
            if (!air_) { viewingClip_=true;render();updateButtons();return; }
            // Validate the new angle at the current playhead before replacing
            // the frame on air. A missing/corrupt frame must not end the replay.
            if (pendingReturn_ || !render(true)) {
                const QSignalBlocker block(angle_);
                angle_->setCurrentIndex(angle_->findText(lastRenderedAngle_));
                if (!pendingReturn_) state_->setText("Angle indisponible · angle diffusé conservé");
                return;
            }
            state_->setText("REPLAY À L'ANTENNE · "+selectedAngle());
        });
        connect(seek_, &QSlider::sliderPressed, this, [this] { beginScrub(false); });
        connect(seek_, &QSlider::sliderReleased, this, [this] { endScrub(); });
        connect(seek_, &QSlider::valueChanged, this, [this](int v) {
            if (!seek_->isEnabled()) return;
            if(!air_)playing_=false;
            seekTo(span()*v/1000.0);
            updateButtons();
        });
        previewRestoreTimer_.setSingleShot(true);
        connect(&previewRestoreTimer_, &QTimer::timeout, this, [this] {
            if (transitionActive()) previewRestoreTimer_.start(100);
            else restorePreviewAfterReplay();
        });
        obs_frontend_add_event_callback(frontendEvent, this);
        // OBS WebSocket can trigger this director-only command. The replay
        // HTTP token still cannot approve a pending proposal.
        approveHotkey_ = obs_hotkey_register_frontend("SoundLiveReplay.Approve",
            "SoundLive : valider le replay proposé",
            [](void *data, obs_hotkey_id, obs_hotkey_t *, bool pressed) {
                if (!pressed) return;
                auto *panel = static_cast<ReplayPanel *>(data);
                QMetaObject::invokeMethod(panel, [panel] {
                    if (panel->ready_ && !panel->air_ && !panel->pendingReturn_ &&
                        !panel->sevenScene_ && panel->airButton_->isEnabled())
                        panel->goAir();
                }, Qt::QueuedConnection);
            }, this);
        timer_.setInterval(15);
        connect(&timer_, &QTimer::timeout, this, [this] { tick(); });
        timer_.start();
        statsTimer_.setInterval(1000);
        connect(&statsTimer_, &QTimer::timeout, this, [this] { updateStats(); });
        statsTimer_.start();
        if(qApp)qApp->installEventFilter(this);
        updateButtons();
    }
    ~ReplayPanel() override {
        if(qApp)qApp->removeEventFilter(this);
        if (approveHotkey_ != OBS_INVALID_HOTKEY_ID) obs_hotkey_unregister(approveHotkey_);
        obs_frontend_remove_event_callback(frontendEvent, this);
        clearPreviewRestore();
        releaseScenes();
        releaseSeven();
    }
    bool onAirOrProposed() const {return air_||ready_||pendingReturn_||sevenScene_!=nullptr;}
    bool armed() const { return enabled_->isChecked(); }
    void setLocalCapture(bool local){localCapture_=local;}
    int syncOffset(const QString &name) const {
        return replaySyncMs(settings_.value(syncKey(name),0).toInt());
    }
    bool canSync() const {
        return armed()&&!tracks_.empty()&&!onAirOrProposed()&&!playing_&&!scrub_.active();
    }
    void disarm() {
        if (armed()) enabled_->setChecked(false);
        else reset();
    }
    // Explicitly restrict to eight existing camera receivers. Never create an NDI receiver.
    void sync(const QStringList &names) {
        if (!armed()) return;
        QSet<QString> selected;
        for (const auto &name : names.mid(0,8)) selected.insert(name);
        for (auto it = tracks_.begin(); it != tracks_.end();) {
            if (!selected.contains(it->first)) it = tracks_.erase(it); else ++it;
        }
        const auto limit=replayTrackBudget(buffer_->currentData().toInt(),selected.size(),budget_->currentData().toInt());
        for (const auto &name : selected)
            if (!tracks_.count(name))
                tracks_.emplace(name,std::make_shared<ReplayTrack>(buffer_->currentData().toInt(),fps_->currentData().toInt(),limit));
        configure();
        updateButtons();
    }
    std::shared_ptr<ReplayTrack> track(const QString &name) const {
        auto it = tracks_.find(name);
        return it == tracks_.end() ? nullptr : it->second;
    }
    QImage previewImage() const { return clips_.empty() ? QImage{} : lastImage_; }
    bool hasAngle(const QString &name) const { return clips_.count(name)!=0; }
    bool hasClip() const { return !clips_.empty(); }
    bool angleAvailable(const QString &name) const {
        const auto it=clips_.find(name);
        return it!=clips_.end()&&replayFrameAt(it->second,playhead())!=nullptr;
    }
    QString angleStatus(const QString &name) const {
        const auto it=clips_.find(name);
        if(it==clips_.end()){
            const auto reason=captureIssues_.find(name);
            return reason==captureIssues_.end()?QString("Non enregistré pour cette action"):reason->second;
        }
        const auto *entry=replayFrameAt(it->second,playhead());
        if(!entry) {
            if(playhead()<it->second.front().time)return "Avant le début de cet angle";
            if(playhead()>it->second.back().time)return "Après la fin de cet angle";
            return "Coupure dans les images enregistrées";
        }
        if(playhead()-entry->time>kReplayFrameWarning)return "Image figée";
        return partialAngles_.contains(name)?QString("Angle partiel"):QString{};
    }
    bool viewingClip() const { return hasClip() && viewingClip_; }
    QString selectedAngle() const { return angle_->currentText(); }
    QStringList clipAngles() const {
        QStringList names; for (const auto &[name,clip] : clips_) names << name;
        return names;
    }
    // Read every angle at the same playhead. Only decode thumbnails on demand
    // when the remote mosaic is being generated. Cached JPEGs avoid redecoding
    // duplicate frames at slow speed or while paused.
    QImage angleImage(const QString &name, const QSize &limit) const {
        if (name==selectedAngle()) return previewImage();
        const auto it=clips_.find(name);
        if(it==clips_.end()) return {};
        const auto *entry=replayFrameAt(it->second,playhead());
        if(!entry) return {};
        auto &cache=thumbnailCache_[name];
        if(cache.payload!=entry->payload || cache.limit!=limit){
            QByteArray jpeg=*entry->payload;
            QBuffer buffer(&jpeg); buffer.open(QIODevice::ReadOnly);
            QImageReader reader(&buffer,"JPEG");
            const auto original=reader.size();
            if(original.isValid() && limit.isValid()) reader.setScaledSize(original.scaled(limit,Qt::KeepAspectRatio));
            cache.image=reader.read();cache.payload=entry->payload;cache.limit=limit;
        }
        return cache.image;
    }
    QJsonObject remoteState(bool automatic) const {
        QJsonArray angles,available,statuses,syncCameras;
        for(const auto &[name,track]:tracks_)syncCameras.append(QJsonObject{{"name",name},{"ms",syncOffset(name)}});
        for (int i=0;i<angle_->count();++i) {
            const auto name=angle_->itemText(i);
            angles.append(name);available.append(angleAvailable(name));statuses.append(angleStatus(name));
        }
        return {{"armed",armed()},{"air",air_},{"playing",playing_},{"ready",ready_},
                {"syncCameras",syncCameras},{"canSync",canSync()},{"syncLimit",kReplayMaxSyncMs},
                {"auto",automatic},{"hasClip",!clips_.empty()},{"canCapture",capture_->isEnabled()},
                {"angles",angles},{"angleAvailable",available},{"angleStatus",statuses},{"angle",angle_->currentIndex()},{"canSelectAngle",angle_->isEnabled()},
                {"canSeek",seek_->isEnabled()},{"canRestart",restartButton_->isEnabled()},
                {"canPlayback",previewButton_->isEnabled()},{"canAir",airButton_->isEnabled()},
                {"returning",pendingReturn_},{"scrubbing",scrub_.active()},
                {"seek",seek_->value()},{"positionMs",static_cast<int>(position_*1000)},
                {"bufferSeconds",buffer_->currentData().toInt()},
                {"durationMs",clips_.empty()?0:static_cast<int>(span()*1000)},
                {"speed",speed_->currentData().toInt()},{"message",state_->text()},{"info",info_->text()},
                {"sevenAir",sevenScene_!=nullptr},{"sevenCameras",sevenCameras()},{"sevenMessage",sevenMessage_},{"sevenBusy",transitionActive()||(sevenScene_&&sevenAge_.elapsed()<1250)},{"sevenBlocked",air_||ready_}};
    }
    void remoteAction(const QString &action,int value,bool automatic) {
        if(action.startsWith("sync_set:")||action.startsWith("sync_step:")){
            if(!canSync())return;
            const auto name=action.mid(action.indexOf(':')+1);
            if(!tracks_.count(name))return;
            if(action.startsWith("sync_set:")){
                if(value>=-kReplayMaxSyncMs&&value<=kReplayMaxSyncMs)setSyncOffset(name,value);
            }else if(value==-100||value==-40||value==-10||value==10||value==40||value==100)
                setSyncOffset(name,replaySyncMs(syncOffset(name)+value));
            return;
        }
        if (action=="seven_start") { startSeven(value); return; }
        if (action=="seven_direct") { returnSeven(); return; }
        if (action=="seven_angle") { changeSeven(value); return; }
        if (action=="direct") { finish("Retour direct prioritaire"); return; }
        if (action=="air" && sevenScene_) {state_->setText("Jet de 7 mètres à l’antenne");return;}
        if (ready_ || pendingReturn_) return; // protect a proposal or return transition
        if (action=="arm" && !air_) { enabled_->setChecked(value==1); return; }
        if (action=="capture" && capture_->isEnabled()) {
            const int i=duration_->findData(value);
            if(i>=0){duration_->setCurrentIndex(i);capture();}
        } else if (action=="angle" && angle_->isEnabled() && value>=0 && value<angle_->count()) {
            angle_->setCurrentIndex(value);
        } else if (action=="speed" && !clips_.empty()) {
            const int i=speed_->findData(value);if(i>=0)speed_->setCurrentIndex(i);
        } else if (action=="restart" && restartButton_->isEnabled()) {
            restartReplay(automatic);
        } else if (action=="seek_begin" && seek_->isEnabled()) {
            beginScrub(true);
        } else if (action=="seek" && seek_->isEnabled()) {
            if(scrub_.active())scrubAge_.restart();
            if(!air_)playing_=false;
            seekTo(span()*std::clamp(value,0,1000)/1000.0);updateButtons();
        } else if (action=="seek_end" && seek_->isEnabled() && scrub_.active()) {
            seekTo(span()*std::clamp(value,0,1000)/1000.0);endScrub();
        } else if (action=="offset" && seek_->isEnabled() && (value==-5||value==-1||value==1||value==5)) {
            pauseNavigation();seekTo(position_+value);updateButtons();
        } else if (action=="step" && seek_->isEnabled() && (value==-1||value==1)) {
            pauseNavigation();
            const auto it=clips_.find(angle_->currentText());
            if(it!=clips_.end()){
                const auto t=begin_+std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(position_));
                const auto &clip=it->second;
                auto next=std::upper_bound(clip.begin(),clip.end(),t+std::chrono::nanoseconds(1),[](auto x,const auto &e){return x<e.time;});
                if(value<0){if(next!=clip.begin())--next;if(next!=clip.begin())--next;}
                if(next!=clip.end()){
                    seekTo(std::chrono::duration<double>(next->time-begin_+std::chrono::nanoseconds(1)).count());
                }
            }
            updateButtons();
        } else if (action=="preview" && previewButton_->isEnabled()) {
            previewButton_->click();
        } else if (action=="air" && airButton_->isEnabled()) {
            requestAir(automatic);
        }
    }
    void cancelProposal() { if(ready_)finish("Proposition annulée"); }
    // Do not call OBS scene switching during application shutdown.
    void shutdown() {
        playing_ = false; air_ = false; ready_=false; scrub_.cancel();
        timer_.stop(); statsTimer_.stop();
        clearPreviewRestore();
        releaseScenes();
        releaseSeven();
        clips_.clear(); thumbnailCache_.clear(); tracks_.clear();
    }
protected:
    bool eventFilter(QObject *watched,QEvent *event) override {
        if(event->type()!=QEvent::KeyPress&&event->type()!=QEvent::ShortcutOverride)
            return QWidget::eventFilter(watched,event);
        const auto *widget=qobject_cast<QWidget*>(watched);
        if(!isVisible()||!widget||(widget!=this&&!isAncestorOf(widget)))
            return QWidget::eventFilter(watched,event);
        auto *key=static_cast<QKeyEvent*>(event);
        if((key->modifiers()&~Qt::KeyboardModifiers(Qt::KeypadModifier))!=Qt::NoModifier)
            return QWidget::eventFilter(watched,event);
        const int code=key->key();
        const bool step=code==Qt::Key_Up||code==Qt::Key_Down;
        const bool toggle=code==Qt::Key_Return||code==Qt::Key_Enter;
        const int duration=code==Qt::Key_X?5:code==Qt::Key_C?10:code==Qt::Key_V?15:0;
        const bool restart=code==Qt::Key_R;
        if(!step&&!toggle&&!duration&&!restart)return QWidget::eventFilter(watched,event);
        key->accept();
        if(event->type()==QEvent::ShortcutOverride||(!step&&key->isAutoRepeat()))return true;
        if(step)remoteAction("step",code==Qt::Key_Up?1:-1,true);
        else if(toggle){
            if(air_)finish("Retour direct");
            else if(airButton_->isEnabled())goAir();
        } else if(restart)remoteAction("restart",0,true);
        else if(duration<=buffer_->currentData().toInt())remoteAction("capture",duration,true);
        return true;
    }
private:
    using Clip = ReplayTrack::Clip;
    QString syncKey(const QString &name) const {
        return QStringLiteral("replaySync/%1/%2").arg(localCapture_?QStringLiteral("OBS"):QStringLiteral("NDI"),QString::fromLatin1(name.toUtf8().toHex()));
    }
    void setSyncOffset(const QString &name,int ms) {
        if(!canSync()||!tracks_.count(name))return;
        ms=replaySyncMs(ms);
        const auto key=syncKey(name);
        const int old=syncOffset(name);
        if(ms==old)return;
        if(ms)settings_.setValue(key,ms);else settings_.remove(key);
        settings_.sync();
        // Keep every other angle and the master timeline exactly unchanged.
        // Shift only the saved copies for the affected angle.
        const auto it=clips_.find(name);
        if(it!=clips_.end()){
            shiftReplayTimes(it->second,ms-old);
            if(replayClipPartial(it->second,begin_,end_))partialAngles_.insert(name);
            else partialAngles_.remove(name);
            thumbnailCache_.erase(name);
            if(selectedAngle()==name){lastPayload_.reset();render();}
        }
        state_->setText(QString("Synchro replay · %1 : %2 ms · correction %3")
            .arg(name).arg(ms).arg(settings_.status()==QSettings::NoError?"enregistrée":"active mais sauvegarde non confirmée"));
        updateButtons();
    }
    void configure() {
        for (auto &[name, track] : tracks_)
            track->configure(buffer_->currentData().toInt(),fps_->currentData().toInt(),replayTrackBudget(buffer_->currentData().toInt(),tracks_.size(),budget_->currentData().toInt()));
    }
    void reset() {
        finish("Replay désactivé");
        clearClip(); tracks_.clear();
        { const QSignalBlocker block(angle_); angle_->clear(); }
        preview_->clear(); preview_->setText("Aperçu replay");
        info_->clear(); updateButtons();
    }
    double span() const { return std::chrono::duration<double>(end_ - begin_).count(); }
    Clock::time_point playhead() const {
        return begin_+std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(position_));
    }
    void clearClip() {
        scrub_.cancel();viewingClip_=false;
        clips_.clear();captureIssues_.clear();partialAngles_.clear();thumbnailCache_.clear();lastPayload_.reset();lastImage_=QImage{};
        position_=0; begin_=Clock::time_point{}; end_=Clock::time_point{};
        {const QSignalBlocker block(angle_);angle_->clear();}
        {const QSignalBlocker block(seek_);seek_->setValue(0);}
        preview_->clear();preview_->setText("Aperçu replay");
    }
    void capture() {
        if (!armed() || air_ || ready_) return;
        playing_ = false;scrub_.cancel();
        const auto receivedNow = Clock::now();
        const auto requested = std::chrono::seconds(std::min(duration_->currentData().toInt(),buffer_->currentData().toInt()));
        std::vector<std::pair<QString,Clip>> candidates;
        std::vector<ReplayCoverage> coverage;
        std::map<QString,QString> issues;
        // Preserve up to four seconds of padding already in the rolling
        // buffer. This permits fine tuning a frozen action at its playhead.
        const auto padding=std::chrono::milliseconds(2*kReplayMaxSyncMs);
        int maxLag=0;
        std::vector<std::pair<QString,Clip>> raw;
        for(auto &[name,track]:tracks_){
            auto clip=track->capture(receivedNow-requested-padding,receivedNow);
            if(clip.size()<2){issues[name]="Moins de 2 images dans le buffer";continue;}
            if(receivedNow-clip.back().time<=kReplayFresh)maxLag=std::max(maxLag,syncOffset(name));
            raw.emplace_back(name,std::move(clip));
        }
        const auto now=replaySyncEnd(receivedNow,maxLag);
        for(auto &[name,clip]:raw){
            shiftReplayTimes(clip,syncOffset(name));
            ReplayCoverage range;
            if(!replayCoverageWithin(clip,now-requested,now,range)){
                issues[name]="Pas assez d’images après compensation";continue;
            }
            coverage.push_back(range);
            candidates.emplace_back(name,std::move(clip));
        }
        const auto selection=selectReplayWindow(coverage,now,requested);
        if(selection.indices.empty()){
            state_->setText("Pas encore de séquence utilisable · vérifiez les buffers caméra.");updateButtons();return;
        }
        std::map<QString,Clip> captured;
        const auto preferred=selectedAngle();
        const auto anchor=candidates[selection.indices.front()].first;
        partialAngles_.clear();
        for(const auto i:selection.indices){
            const auto &name=candidates[i].first;
            auto &clip=candidates[i].second;
            if(replayClipPartial(clip,selection.begin,selection.end))partialAngles_.insert(name);
            captured.emplace(name,std::move(clip));
        }
        clips_=std::move(captured);viewingClip_=true;
        captureIssues_=std::move(issues);
        for(const auto &[name,track]:tracks_)
            if(!hasAngle(name)&&!captureIssues_.count(name))captureIssues_[name]="Moins de 0,5 s en commun avec l’action";
        begin_=selection.begin;end_=selection.end;position_=0;
        lastPayload_.reset();thumbnailCache_.clear();
        {
            const QSignalBlocker block(angle_);
            angle_->clear();
            for (const auto &[name, clip] : clips_) angle_->addItem(name);
            QString initial=angleAvailable(preferred)?preferred:anchor;
            if(!angleAvailable(initial))
                for(const auto &[name,clip]:clips_)if(angleAvailable(name)){initial=name;break;}
            angle_->setCurrentIndex(angle_->findText(initial));
            const QSignalBlocker seekBlock(seek_);
            seek_->setValue(0);
        }
        QStringList missing;
        for(const auto &[name,reason]:captureIssues_)missing<<name;
        state_->setText(QString("Action : %1 s · %2/%3 angles enregistrés · %4 partiels")
            .arg(span(),0,'f',1).arg(static_cast<int>(clips_.size())).arg(static_cast<int>(tracks_.size()))
            .arg(static_cast<int>(partialAngles_.size()))+
            (missing.isEmpty()?QString{}:QString(" · Non capturés : ")+missing.join(", ")));
        render(); updateButtons();
    }
    bool render(bool preserveOnFailure = false) {
        if (clips_.empty()) return false;
        auto it = clips_.find(angle_->currentText());
        if (it == clips_.end()) return false;
        const auto time=playhead();
        const auto *entry=replayFrameAt(it->second,time);
        if (!entry) {
            if (preserveOnFailure) return false;
            lastPayload_.reset();lastImage_=QImage{};
            preview_->clear();preview_->setText(angleStatus(selectedAngle()));
            return false;
        }
        if (entry->payload != lastPayload_) {
            auto image = QImage::fromData(*entry->payload,"JPEG");
            if (image.isNull()) {if (preserveOnFailure) return false;lastPayload_.reset();lastImage_=QImage{};preview_->clear();preview_->setText("Image indisponible");return false;}
            lastPayload_ = entry->payload;
            lastImage_ = std::move(image);
            preview_->setPixmap(QPixmap::fromImage(lastImage_).scaled(preview_->size(),Qt::KeepAspectRatio,Qt::SmoothTransformation));
            if (air_) publishReplayImage(lastImage_);
        }
        lastRenderedAngle_=selectedAngle();
        return true;
    }
    void syncSeek() {
        const QSignalBlocker block(seek_);
        seek_->setValue(span()>0?static_cast<int>(std::lround(position_/span()*1000)):0);
    }
    bool seekTo(double position) {
        if(clips_.empty()||pendingReturn_||ready_)return false;
        const double previous=position_;
        position_=std::clamp(position,0.0,span());
        viewingClip_=true;
        // A missing frame while scrubbing must not blank the program or
        // trigger a scene change. Keep the last valid image and playhead.
        const bool ok=render(air_);
        if(!ok&&air_){position_=previous;state_->setText("Image indisponible · position conservée");}
        syncSeek();
        if(playing_)elapsed_.restart();
        return ok;
    }
    void beginScrub(bool remote) {
        if(!seek_->isEnabled())return;
        if(scrub_.begin(air_,playing_,remote)){playing_=false;if(air_)state_->setText("REPLAY À L’ANTENNE · navigation");}
        scrubAge_.restart();updateButtons();
    }
    void endScrub() {
        if(!scrub_.active())return;
        const bool resume=scrub_.end();
        if(resume&&air_&&!pendingReturn_){elapsed_.restart();playing_=true;state_->setText("REPLAY À L’ANTENNE · lecture");}
        else if(air_&&!pendingReturn_)state_->setText("REPLAY À L’ANTENNE · pause");
        updateButtons();
    }
    void pauseNavigation() {
        scrub_.cancel();playing_=false;
        if(air_)state_->setText("REPLAY À L’ANTENNE · pause");
    }
    void startPlayback() {
        if (clips_.empty()||pendingReturn_||ready_) return;
        scrub_.cancel();
        if(!seekTo(position_>=span()?0:position_)){updateButtons();return;}
        elapsed_.restart(); playing_ = true;
        state_->setText(air_?"REPLAY À L’ANTENNE · lecture":"Aperçu replay · lecture");
        updateButtons();
    }
    void requestAir(bool automatic) {
        if(automatic)goAir();
        else if(angleAvailable(selectedAngle())){scrub_.cancel();playing_=false;ready_=true;state_->setText("REPLAY PRÊT · valider DIFFUSER ou annuler DIRECT");updateButtons();}
    }
    void restartReplay(bool automatic) {
        if(!restartButton_->isEnabled())return;
        scrub_.cancel();playing_=false;
        if(!seekTo(0)){updateButtons();return;}
        if(air_){elapsed_.restart();playing_=true;state_->setText("REPLAY À L’ANTENNE · relancé");updateButtons();}
        else requestAir(automatic);
    }
    static bool hasReplay(obs_scene_t *scene) {
        if (!scene) return false;
        bool found = false;
        obs_scene_enum_items(scene, [](obs_scene_t *,obs_sceneitem_t *item,void *data) {
            auto *found = static_cast<bool *>(data);
            auto *source = obs_sceneitem_get_source(item);
            const auto *id = obs_source_get_unversioned_id(source);
            if (obs_sceneitem_visible(item) && id && QByteArray(id) == ReplaySourceId) *found = true;
            return !*found;
        },&found);
        return found;
    }
    // OBS's per-scene transition override is read synchronously during
    // set_current_scene (OBS 32/33). Restore private settings immediately:
    // the director's normal transition and existing scene overrides stay intact.
    static bool transitionActive() {
        auto *source=obs_get_output_source(0);
        const float time=source?obs_transition_get_time(source):1.0f;
        const bool active=time>0.0f && time<1.0f;
        if(source)obs_source_release(source);
        return active;
    }
    static bool stingerConfigured(const char *name,const char *filename) {
        obs_frontend_source_list list{};
        obs_frontend_get_transitions(&list);
        bool found=false;
        for(size_t i=0;i<list.sources.num;++i){
            auto *tr=list.sources.array[i];
            if(QByteArray(obs_source_get_name(tr))!=name ||
               QByteArray(obs_source_get_unversioned_id(tr))!="obs_stinger_transition")continue;
            auto *settings=obs_source_get_settings(tr);
            if(settings){
                const QFileInfo file(QString::fromUtf8(obs_data_get_string(settings,"path")));
                found=file.isFile() && file.fileName()==QString::fromUtf8(filename) &&
                      obs_data_get_int(settings,"tp_type")==0 &&
                      obs_data_get_int(settings,"transition_point")==600;
                obs_data_release(settings);
            }
            break;
        }
        obs_frontend_source_list_free(&list);
        return found;
    }
    static bool switchScene(obs_source_t *scene,const char *name="GO REPLAY",const char *filename="GO-Replay-1080p60.webm") {
        if(!stingerConfigured(name,filename)){obs_frontend_set_current_scene(scene);return false;}
        auto *settings=obs_source_get_private_settings(scene);
        if(!settings){obs_frontend_set_current_scene(scene);return false;}
        const bool hadTransition=obs_data_has_user_value(settings,"transition");
        const bool hadDuration=obs_data_has_user_value(settings,"transition_duration");
        const QByteArray oldTransition=obs_data_get_string(settings,"transition");
        const auto oldDuration=obs_data_get_int(settings,"transition_duration");
        obs_data_set_string(settings,"transition",name);
        obs_data_set_int(settings,"transition_duration",1200);
        obs_frontend_set_current_scene(scene);
        if(hadTransition)obs_data_set_string(settings,"transition",oldTransition.constData());
        else obs_data_unset_user_value(settings,"transition");
        if(hadDuration)obs_data_set_int(settings,"transition_duration",oldDuration);
        else obs_data_unset_user_value(settings,"transition_duration");
        obs_data_release(settings);
        return true;
    }
    // Studio mode may swap the outgoing Program scene into Preview when a
    // transition stops. Never leave the now-empty replay there. Preserve any
    // non-replay Preview still selected by the director.
    static void frontendEvent(enum obs_frontend_event event, void *data) {
        auto *self=static_cast<ReplayPanel *>(data);
        if (event==OBS_FRONTEND_EVENT_TRANSITION_STOPPED && self->restoreReplay_)
            self->restorePreviewAfterReplay();
    }
    void clearPreviewRestore() {
        previewRestoreTimer_.stop();
        if (savedPreview_) obs_source_release(savedPreview_);
        if (restoreReplay_) obs_source_release(restoreReplay_);
        savedPreview_=restoreReplay_=nullptr;
    }
    void rememberPreview(obs_source_t *replay, obs_source_t *direct, bool duringReplay) {
        if (!obs_frontend_preview_program_mode_active()) return;
        auto *preview=obs_frontend_get_current_preview_scene();
        if (preview && preview!=replay && (!duringReplay || preview!=direct) &&
            !obs_source_removed(preview)) {
            if (savedPreview_) obs_source_release(savedPreview_);
            savedPreview_=preview;
        } else if (preview) obs_source_release(preview);
    }
    void restorePreviewAfterReplay() {
        if (!restoreReplay_) return;
        if (!obs_frontend_preview_program_mode_active()) { clearPreviewRestore(); return; }
        auto *program=obs_frontend_get_current_scene();
        auto *preview=obs_frontend_get_current_preview_scene();
        auto *safe=replayPreviewReplacement(program,preview,restoreReplay_,savedPreview_,
                                              savedPreview_ && !obs_source_removed(savedPreview_));
        if (safe) obs_frontend_set_current_preview_scene(safe);
        if (preview) obs_source_release(preview);
        if (program) obs_source_release(program);
        clearPreviewRestore();
        updateButtons();
    }
    // Seven-metre shots are live, not a second capture or NDI receiver.
    static bool sevenVideo(obs_sceneitem_t *item) {
        const auto *id=obs_source_get_unversioned_id(obs_sceneitem_get_source(item));
        return id && QByteArray(id)=="ndi_source";
    }
    static QJsonArray sevenCameras() {
        QJsonArray result;
        auto *source=obs_get_source_by_name("SoundLive 7 mètres");
        if (!source) return result;
        auto *scene=obs_scene_from_source(source);
        if(scene)obs_scene_enum_items(scene,[](obs_scene_t *,obs_sceneitem_t *item,void *data){
            if(sevenVideo(item)){
                auto *out=static_cast<QJsonArray *>(data);
                out->append(QJsonObject{{"id",static_cast<int>(obs_sceneitem_get_id(item))},
                    {"label",QString::fromUtf8(obs_source_get_name(obs_sceneitem_get_source(item)))},
                    {"selected",obs_sceneitem_visible(item)}});
            }
            return true;
        },&result);
        obs_source_release(source);return result;
    }
    static bool selectSevenCamera(obs_source_t *source,int id) {
        auto *scene=obs_scene_from_source(source);if(!scene)return false;
        auto *selected=obs_scene_find_sceneitem_by_id(scene,id);
        if(!selected||!sevenVideo(selected))return false;
        obs_scene_enum_items(scene,[](obs_scene_t *,obs_sceneitem_t *item,void *data){
            if(sevenVideo(item))obs_sceneitem_set_visible(item,item==data);
            return true;
        },selected);
        return true;
    }
    void releaseSeven() {
        if(sevenScene_)obs_source_release(sevenScene_);
        if(sevenPrevious_)obs_source_release(sevenPrevious_);
        sevenScene_=sevenPrevious_=nullptr;
    }
    void startSeven(int camera) {
        if(sevenScene_||air_||ready_||transitionActive()||restoreReplay_){
            sevenMessage_="OBS occupé · termine le replay ou la transition";return;
        }
        auto *target=obs_get_source_by_name("SoundLive 7 mètres");
        auto *current=obs_frontend_get_current_scene();
        if(!target||!current||target==current||QByteArray(obs_source_get_name(current))=="SoundLive Replay"||
           !selectSevenCamera(target,camera)){
            if(target)obs_source_release(target);if(current)obs_source_release(current);
            sevenMessage_="Scène 7 mètres ou caméra indisponible · reviens sur une scène de direct";return;
        }
        clearPreviewRestore();rememberPreview(target,current,false);
        sevenScene_=target;sevenPrevious_=current;
        sevenAge_.start();
        switchScene(target,"JET DE 7 MÈTRES","JET-7M-1080p60.webm");
        sevenMessage_="JET DE 7 MÈTRES · À L’ANTENNE";updateButtons();
    }
    void changeSeven(int camera) {
        if(!sevenScene_||transitionActive()){sevenMessage_="Attends la fin de la transition";return;}
        if(!selectSevenCamera(sevenScene_,camera)){sevenMessage_="Caméra indisponible";return;}
        sevenMessage_="Angle 7 mètres modifié";
    }
    void returnSeven() {
        if(!sevenScene_){sevenMessage_="Déjà en direct";return;}
        if(transitionActive()||sevenAge_.elapsed()<1250){sevenMessage_="Attends la fin de la transition";return;}
        auto *current=obs_frontend_get_current_scene();
        if(current==sevenScene_&&sevenPrevious_&&!obs_source_removed(sevenPrevious_)){
            rememberPreview(sevenScene_,sevenPrevious_,true);
            restoreReplay_=obs_source_get_ref(sevenScene_);
            previewRestoreTimer_.start(1500);
            switchScene(sevenPrevious_,"JET DE 7 MÈTRES","JET-7M-1080p60.webm");
        }else if(current!=sevenScene_){
            restoreReplay_=obs_source_get_ref(sevenScene_);
            if(transitionActive())previewRestoreTimer_.start(1500);else restorePreviewAfterReplay();
        }else{
            if(current)obs_source_release(current);
            sevenMessage_="Scène précédente indisponible · sélectionne le direct dans OBS";return;
        }
        if(current)obs_source_release(current);
        releaseSeven();sevenMessage_="Retour direct";updateButtons();
    }
    void tickSeven() {
        if(!sevenScene_||sevenAge_.elapsed()<1500||transitionActive())return;
        auto *current=obs_frontend_get_current_scene();
        const bool changed=current!=sevenScene_;
        if(current)obs_source_release(current);
        if(changed)returnSeven();
    }
    void goAir() {
        if (sevenScene_) {state_->setText("Jet de 7 mètres à l’antenne");return;}
        if (air_ || clips_.empty()) return;
        if(transitionActive()){state_->setText("Transition OBS en cours · réessayez dans un instant");return;}
        ready_=false;
        playing_ = false;scrub_.cancel();
        auto *target = obs_get_source_by_name("SoundLive Replay");
        auto *previous = obs_frontend_get_current_scene();
        if (!target || !previous || previous == target || QByteArray(obs_source_get_name(previous))=="SoundLive 7 mètres" || !hasReplay(obs_scene_from_source(target))) {
            if (target) obs_source_release(target);
            if (previous) obs_source_release(previous);
            state_->setText("Créez la scène « SoundLive Replay » avec la source vidéo SoundLive Replay visible, puis revenez sur une scène de direct.");
            updateButtons(); return;
        }
        if (position_ >= span()) position_ = 0;
        viewingClip_=true;syncSeek();
        if (!render()) {
            obs_source_release(target); obs_source_release(previous);
            finish("Image indisponible"); return;
        }
        clearPreviewRestore();
        rememberPreview(target,previous,false);
        previousScene_ = previous; replayScene_ = target;
        publishReplayImage(lastImage_);
        air_ = true; playing_ = true;
        elapsed_.restart(); switchAge_.restart();
        entryStinger_=switchScene(replayScene_);
        switchAge_.restart();
        state_->setText(entryStinger_?"GO REPLAY · lancement":"REPLAY À L'ANTENNE · retour automatique");
        updateButtons();
    }
    void releaseScenes() {
        if (previousScene_) obs_source_release(previousScene_);
        if (replayScene_) obs_source_release(replayScene_);
        previousScene_ = replayScene_ = nullptr;
    }
    void finish(const QString &message) {
        playing_ = false; ready_=false;scrub_.cancel();
        if (air_) {
            auto *current = obs_frontend_get_current_scene();
            // The operator may have taken another scene manually. Never override it.
            if (current && current == replayScene_ && previousScene_ && !obs_source_removed(previousScene_)) {
                if((entryStinger_ && switchAge_.elapsed()<1250) || transitionActive()){
                    pendingReturn_=true;
                    pendingMessage_=message;
                    if(current)obs_source_release(current);
                    state_->setText("Retour direct demandé · fin de la transition");
                    updateButtons();
                    return;
                }
                // Save anything the director selected while the replay was
                // running. The return transition can overwrite Preview.
                rememberPreview(replayScene_,previousScene_,true);
                restoreReplay_=obs_source_get_ref(replayScene_);
                previewRestoreTimer_.start(1500);
                switchScene(previousScene_);
            } else if (current && current!=replayScene_ && replayScene_) {
                // A manual scene change also swaps the outgoing Replay into Preview.
                restoreReplay_=obs_source_get_ref(replayScene_);
                if (transitionActive()) previewRestoreTimer_.start(1500);
                else restorePreviewAfterReplay();
            } else {
                clearPreviewRestore();
            }
            if (current) obs_source_release(current);
        }
        air_ = false; pendingReturn_=false; entryStinger_=false; releaseScenes();
        // Keep exactly one captured action until another capture or disarm.
        // OBS is back in direct; do not publish anything to the replay source.
        if(armed()&&!clips_.empty()){position_=0;syncSeek();render();viewingClip_=false;state_->setText(message+" · action conservée");}
        else {clearClip();state_->setText(message);}
        updateButtons();
    }
    void tick() {
        tickSeven();
        if(pendingReturn_){
            if((!entryStinger_ || switchAge_.elapsed()>=1250) && !transitionActive())finish(pendingMessage_);
            return;
        }
        // Even a frozen replay must notice the director's manual scene cut.
        if (air_ && switchAge_.elapsed() > (entryStinger_?1450:750)) {
            auto *current = obs_frontend_get_current_scene();
            const bool stillAir = current && current == replayScene_;
            if (current) obs_source_release(current);
            if (!stillAir) { finish("Diffusion interrompue (changement de scène OBS)"); return; }
        }
        if(scrub_.remote()&&scrubAge_.elapsed()>3000)endScrub(); // client disconnected mid-drag
        if (!playing_) return;
        if(air_ && entryStinger_ && switchAge_.elapsed()<600){
            elapsed_.restart();return; // preserve the first replay frame until the masked cut
        }
        if(air_ && entryStinger_ && switchAge_.elapsed()<650)
            state_->setText("REPLAY À L'ANTENNE · retour automatique");
        position_ += elapsed_.restart() / 1000.0 * speed_->currentData().toInt() / 100.0;
        position_ = std::min(position_,span());
        { const QSignalBlocker block(seek_); seek_->setValue(static_cast<int>(position_/span()*1000)); }
        const bool rendered=render();
        if (!rendered && air_) { finish("Rupture d'images : retour direct"); return; }
        if(!air_)airButton_->setEnabled(rendered&&!sevenScene_&&!pendingReturn_);
        if (position_ >= span()) {
            if(air_) finish("Replay terminé · retour direct");
            else {playing_=false;state_->setText("Aperçu terminé · action conservée");updateButtons();}
        }
    }
    void updateStats() {
        if (!armed()) return;
        std::size_t bytes = 0;
        std::uint64_t drops = 0;
        double minSeconds = tracks_.empty() ? 0 : 120;
        QStringList buffers;
        for (auto &[name, track] : tracks_) {
            auto s = track->stats();
            bytes += s.bytes; drops += s.dropped; minSeconds = std::min(minSeconds,s.seconds);
            buffers<<QString("%1 : %2 s · %3 i/s · %4 perdues · %5 · %6/%7 Mio").arg(name)
                .arg(s.seconds,0,'f',1).arg(s.recordedFps,0,'f',1).arg(static_cast<qulonglong>(s.dropped))
                .arg(s.lastAgeMs<0?QString("aucune image enregistrée"):
                    s.fresh?QString("buffer actif"):QString("dernière image il y a %1 s").arg(s.lastAgeMs/1000.0,0,'f',1))
                .arg(static_cast<qulonglong>(s.bytes/MiB)).arg(static_cast<qulonglong>(s.limit/MiB))
                + (syncOffset(name)?QString(" · synchro %1 ms").arg(syncOffset(name)):QString{});
        }
        std::size_t clipBytes = 0;
        for (const auto &[name, clip] : clips_) for (const auto &e : clip) clipBytes += e.bytes;
        info_->setText(QString("%1/8 caméras · buffer min. %2 s · %3 Mio + action ≤ %4 Mio · %5 images abandonnées par le compresseur")
            .arg(static_cast<int>(tracks_.size())).arg(minSeconds,0,'f',1)
            .arg(static_cast<qulonglong>(bytes/1048576)).arg(static_cast<qulonglong>(clipBytes/1048576))
            .arg(static_cast<qulonglong>(drops)) + (stingerConfigured("GO REPLAY","GO-Replay-1080p60.webm")?" · GO REPLAY prête":" · GO REPLAY non configurée (transition OBS habituelle)")+
            (buffers.isEmpty()?QString{}:QString("\n")+buffers.join(" · ")));
    }
    void updateButtons() {
        capture_->setEnabled(armed() && !tracks_.empty() && !air_ && !ready_);
        syncButton_->setEnabled(canSync());
        for(auto *b:quickButtons_)b->setEnabled(capture_->isEnabled());
        enabled_->setEnabled(!air_);
        angle_->setEnabled(!clips_.empty() && !ready_ && !pendingReturn_);
        speed_->setEnabled(!ready_&&!pendingReturn_);
        const bool navigable=!clips_.empty()&&!ready_&&!pendingReturn_;
        previewButton_->setEnabled(navigable);
        previewButton_->setText(playing_?"PAUSE":air_?"REPRENDRE":"APERÇU");
        airButton_->setEnabled(!clips_.empty() && !air_ && !sevenScene_ && !pendingReturn_ && angleAvailable(selectedAngle()));
        airButton_->setText(ready_?"DIFFUSION REPLAY · PRÊT":"DIFFUSION REPLAY");
        restartButton_->setEnabled(navigable&&!sevenScene_);
        seek_->setEnabled(navigable);
        liveButton_->setEnabled(air_ || ready_ || playing_ || viewingClip_);
    }
    obs_hotkey_id approveHotkey_ = OBS_INVALID_HOTKEY_ID;
    std::function<void()> changed_;
    QSettings &settings_;
    bool localCapture_=false;
    QCheckBox *enabled_;
    QComboBox *buffer_, *budget_, *fps_, *duration_, *angle_, *speed_;
    QPushButton *capture_, *syncButton_, *previewButton_, *airButton_, *liveButton_, *restartButton_;
    QLabel *preview_, *state_, *info_;
    QSlider *seek_;
    QTimer timer_, statsTimer_, previewRestoreTimer_;
    QElapsedTimer elapsed_, switchAge_,scrubAge_;
    ReplayScrub scrub_;
    std::map<QString,std::shared_ptr<ReplayTrack>> tracks_;
    std::map<QString,Clip> clips_;
    std::map<QString,QString> captureIssues_;
    QSet<QString> partialAngles_;
    struct Thumbnail { std::shared_ptr<const QByteArray> payload; QSize limit; QImage image; };
    mutable std::map<QString,Thumbnail> thumbnailCache_;
    Clock::time_point begin_{},end_{};
    double position_ = 0;
    bool playing_ = false, air_ = false, ready_=false,viewingClip_=false;
    bool entryStinger_=false,pendingReturn_=false;
    QString pendingMessage_;
    std::vector<QPushButton*> quickButtons_;
    std::shared_ptr<const QByteArray> lastPayload_;
    QImage lastImage_;
    QString lastRenderedAngle_;
    obs_source_t *previousScene_ = nullptr, *replayScene_ = nullptr;
    obs_source_t *savedPreview_ = nullptr, *restoreReplay_ = nullptr;
    obs_source_t *sevenScene_=nullptr,*sevenPrevious_=nullptr;
    QElapsedTimer sevenAge_;
    QString sevenMessage_="Prêt · jet de 7 mètres";
};
}
