#include "layout.hpp"
#include "receiver.hpp"
#include "local_program.hpp"
#include "local_camera.hpp"
#include "camera_source_policy.hpp"
#include "replay_panel.hpp"
#include "remote_server.hpp"
#include <QClipboard>
#include <QInputDialog>
#include <QMessageBox>
#include <QNetworkInterface>

#include <obs-module.h>
#include <obs-frontend-api.h>
#include <util/bmem.h>

#include <QAction>
#include <QAbstractItemView>
#include <QApplication>
#include <QByteArray>
#include <QCheckBox>
#include <QCloseEvent>
#include <QComboBox>
#include <QContextMenuEvent>
#include <QDir>
#include <QFileInfo>
#include <QGuiApplication>
#include <QHBoxLayout>
#include <QHideEvent>
#include <QKeyEvent>
#include <QLabel>
#include <QMenu>
#include <QMouseEvent>
#include <QPainter>
#include <QPointer>
#include <QPushButton>
#include <QScreen>
#include <QSet>
#include <QSettings>
#include <QShowEvent>
#include <QSignalBlocker>
#include <QTimer>
#include <QSysInfo>
#include <QVBoxLayout>
#include <QWidget>
#include <QWindow>

#include <algorithm>
#include <map>
#include <memory>
#include <vector>

OBS_DECLARE_MODULE()
OBS_MODULE_AUTHOR("SoundLive")
MODULE_EXPORT const char *obs_module_description(void)
{
    return "SoundLive NDI Multiview - independent NDI monitor";
}

namespace sl {
namespace {
constexpr int kMaxSources = 32;
const QString kLocalProgram=QStringLiteral("@soundlive-obs-program");
const QString kDistroAuto=QStringLiteral("@soundlive-distroav-auto");
constexpr auto kLostDelay = std::chrono::seconds(3);
constexpr auto kDiscoveryGrace = std::chrono::seconds(5);

QString ndiName(obs_source_t *source)
{
    if (!source) return {};
    const char *id = obs_source_get_unversioned_id(source);
    if (!id || QByteArray(id) != "ndi_source") return {};
    auto *settings = obs_source_get_settings(source);
    if (!settings) return {};
    auto name = QString::fromUtf8(obs_data_get_string(settings, "ndi_source_name"));
    obs_data_release(settings);
    return name;
}

// Read the actual main output settings, without starting or changing it.
QString distroavMainName()
{
    auto *output = obs_get_output_by_name("NDI Main Output");
    if (!output) return {};
    QString name;
    const char *id = obs_output_get_id(output);
    if (id && QByteArray(id) == "ndi_output") {
        auto *settings = obs_output_get_settings(output);
        if (settings) {
            name = QString::fromUtf8(obs_data_get_string(settings, "ndi_name")).trimmed();
            obs_data_release(settings);
        }
    }
    obs_output_release(output);
    return name;
}

QString localNdiMatch(const QStringList &names, const QString &outputName)
{
    if (outputName.isEmpty()) return {};
    const auto host = QSysInfo::machineHostName().section('.', 0, 0);
    const auto suffix = " (" + outputName + ")";
    for (const auto &name : names) {
        if (name.compare(outputName, Qt::CaseSensitive) == 0) return name;
        if (!host.isEmpty() && name.endsWith(suffix, Qt::CaseSensitive) &&
            name.left(name.size() - suffix.size()).section('.', 0, 0).compare(host, Qt::CaseInsensitive) == 0)
            return name;
    }
    return {}; // Never choose another computer's identically named program.
}

QSet<QString> configuredSources()
{
    QSet<QString> result;
    obs_enum_sources([](void *data, obs_source_t *source) {
        const auto name = ndiName(source);
        if (!name.isEmpty()) static_cast<QSet<QString> *>(data)->insert(name);
        return true;
    }, &result);
    return result;
}

// Traverse visible scene items, including nested scenes and groups, without
// touching activation counts or sending any NDI tally from these receivers.
struct SceneWalk {
    QSet<QString> names;
    QSet<obs_source_t *> visited;
};

void walkScene(obs_source_t *source, SceneWalk &state);

bool enumerateItem(obs_scene_t *, obs_sceneitem_t *item, void *data)
{
    if (obs_sceneitem_visible(item))
        walkScene(obs_sceneitem_get_source(item), *static_cast<SceneWalk *>(data));
    return true;
}

void walkScene(obs_source_t *source, SceneWalk &state)
{
    if (!source || state.visited.contains(source)) return;
    state.visited.insert(source);
    const auto name = ndiName(source);
    if (!name.isEmpty()) state.names.insert(name);
    auto *scene = obs_scene_from_source(source);
    if (!scene) scene = obs_group_from_source(source);
    if (scene) obs_scene_enum_items(scene, enumerateItem, &state);
}

QSet<QString> visibleSources(obs_source_t *scene)
{
    SceneWalk state;
    if (scene) {
        walkScene(scene, state);
        obs_source_release(scene);
    }
    return state.names;
}

QString configPath()
{
    char *raw = obs_module_config_path("multiview.ini");
    if (!raw) return {};
    const auto path = QString::fromUtf8(raw);
    bfree(raw);
    QDir().mkpath(QFileInfo(path).absolutePath());
    return path;
}

QString screenKey(QScreen *screen)
{
    if (!screen) return {};
    return screen->name() + "|" + screen->manufacturer() + "|" + screen->model() + "|" + screen->serialNumber();
}

struct Tile {
    QString name;
    Override mode = Override::Global;
    Clock::time_point lastSeen = Clock::now();
    std::unique_ptr<Receiver> receiver;
    std::unique_ptr<LocalCamera> local;
    Frame snapshot() const {return local?local->snapshot():receiver?receiver->snapshot():Frame{};}
};

class Window;

class Canvas final : public QWidget {
public:
    explicit Canvas(Window *owner);
protected:
    void paintEvent(QPaintEvent *) override;
    void mousePressEvent(QMouseEvent *e) override;
    void mouseDoubleClickEvent(QMouseEvent *e) override;
    void contextMenuEvent(QContextMenuEvent *e) override;
private:
    void drawTile(QPainter &p, const QRect &cell, const Frame &frame,
                  const QString &name, const QString &heading, bool live, bool preview,
                  bool selected, const QString &emptyMessage = {});
    Window *owner_;
    std::map<QString, QRect> cells_;
};

class Window final : public QWidget {
public:
    explicit Window()
        : QWidget(nullptr, Qt::Window), config_(configPath(), QSettings::IniFormat)
    {
        // Do not make this an owned window of OBS: on Windows raising the
        // OBS main window would also raise its owned Replay window.
        setAttribute(Qt::WA_ShowWithoutActivating);
        setAttribute(Qt::WA_QuitOnClose, false);
        setWindowTitle("SoundLive NDI Multiview");
        setMinimumSize(420, 260);
        resize(1100, 680);
        setStyleSheet(R"(
            QWidget { background:#15171c; color:#e7eaf0; font-size:12px; }
            QComboBox,QPushButton { background:#292d35; border:1px solid #444a55;
                border-radius:4px; padding:6px; font-weight:bold; }
            QPushButton:hover,QComboBox:hover { background:#3a414c; }
            QPushButton:checked { background:#8d242c; border-color:#df4f58; }
            QLabel { color:#b9c3cf; font-weight:bold; }
            QCheckBox { spacing:5px; font-weight:bold; }
        )");

        auto *root = new QVBoxLayout(this);
        root->setContentsMargins(6, 6, 6, 6);
        root->setSpacing(6);
        controls_ = new QWidget(this);
        auto *controlRows = new QVBoxLayout(controls_);
        controlRows->setContentsMargins(2, 0, 2, 0);
        controlRows->setSpacing(4);
        auto *controls = new QHBoxLayout();
        controlRows->addLayout(controls);
        quality_ = new QComboBox(controls_);
        quality_->addItems({"LOW", "HIGH", "AUTO"});
        quality_->setToolTip("Bande passante NDI : basse, haute ou automatique en agrandissement");
        quality_->setCurrentIndex(std::clamp(config_.value("quality", 0).toInt(), 0, 2));
        onlyObs_ = new QCheckBox("Sources OBS uniquement", controls_);
        onlyObs_->setChecked(config_.value("onlyObs", false).toBool());
        autoStart_ = new QCheckBox("Démarrage auto", controls_);
        autoStart_->setChecked(config_.value("autoStart", true).toBool());
        stats_ = new QCheckBox("Infos vidéo", controls_);
        stats_->setChecked(config_.value("stats", true).toBool());
        screens_ = new QComboBox(controls_);
        screens_->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        screens_->setMinimumContentsLength(11);
        screenIndex_ = std::max(0, config_.value("screenIndex", 2).toInt());
        screenId_ = config_.value("screenId").toString();
        fullscreen_ = new QPushButton("Plein écran", controls_);
        fullscreen_->setCheckable(true);
        auto *refresh = new QPushButton("Actualiser", controls_);
        localMode_=new QCheckBox("Caméras OBS locales (bêta)",controls_);
        localMode_->setChecked(config_.value("localCameras",false).toBool());
        localMode_->setToolTip("Capture les sources DistroAV déjà décodées, sans récepteur NDI supplémentaire.");
        relayMode_=new QCheckBox("Relais NDI vers PTZ",controls_);
        relayMode_->setChecked(config_.value("cameraRelay",false).toBool());
        relayMode_->setEnabled(localMode_->isChecked());
        auto *prepare=new QPushButton("PRÉPARER CAMÉRAS OBS",controls_);
        controls->addWidget(quality_);
        controls->addWidget(onlyObs_);
        controls->addWidget(stats_);
        controls->addWidget(autoStart_);
        controls->addStretch();
        controls->addWidget(screens_);
        controls->addWidget(fullscreen_);
        controls->addWidget(refresh);
        auto *modeRow = new QHBoxLayout();
        layoutMode_ = new QComboBox(controls_);
        layoutMode_->addItems({"Mosaïque", "Régie"});
        layoutMode_->setCurrentIndex(config_.value("regie", false).toBool() ? 1 : 0);
        layoutMode_->setToolTip("Régie : caméra sélectionnée et retour programme OBS en grand");
        outputLabel_ = new QLabel("Sortie programme", controls_);
        output_ = new QComboBox(controls_);
        output_->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        output_->setMinimumContentsLength(25);
        output_->setToolTip("Programme OBS local (sans réception NDI), ou retour NDI au choix");
        outputChoice_ = config_.value("programNdiName").toString();
        if(outputChoice_.isEmpty())outputChoice_=kLocalProgram;
        selectedCamera_ = config_.value("selectedCamera").toString();
        modeRow->addWidget(layoutMode_);
        modeRow->addWidget(outputLabel_);
        modeRow->addWidget(output_, 1);
        modeRow->addStretch();
        controlRows->addLayout(modeRow);
        auto *sourceRow=new QHBoxLayout;
        sourceRow->addWidget(localMode_);sourceRow->addWidget(relayMode_);sourceRow->addWidget(prepare);sourceRow->addStretch();
        controlRows->addLayout(sourceRow);
        outputLabel_->setVisible(regie());
        output_->setVisible(regie());
        root->addWidget(controls_);
        canvas_ = new Canvas(this);
        root->addWidget(canvas_, 1);
        replay_ = new ReplayPanel(this, [this] {
            if (!stoppingMonitoring_ && regie() && runtime_.api() && (isVisible() || (remote_ && remote_->running())))
                refreshSources();
            else applyQuality();
        }, config_);
        replay_->setLocalCapture(localMode_->isChecked());
        root->addWidget(replay_);
        replay_->setVisible(regie());
        auto *remoteRow = new QHBoxLayout;
        remoteButton_ = new QPushButton("CONTRÔLE REPLAY DISTANT", controls_);
        remoteAutomatic_ = new QCheckBox("Diffusion distante automatique", controls_);
        remoteResolution_ = new QComboBox(controls_);
        remoteResolution_->addItems({"720p","1080p"});
        remoteFps_ = new QComboBox(controls_);
        for(int n:{5,10,15,25})remoteFps_->addItem(QString("%1 i/s").arg(n),n);
        remoteFps_->setCurrentIndex(1);
        remoteRow->addWidget(remoteButton_);remoteRow->addWidget(remoteResolution_);
        remoteRow->addWidget(remoteFps_);remoteRow->addWidget(remoteAutomatic_);
        remoteRow->addStretch();controlRows->addLayout(remoteRow);
        remote_ = new RemoteServer(this,
            [this]{return remoteReplayState();},
            [this](const QString &action,int value){if(regie())replay_->remoteAction(action,value,remoteAutomatic_->isChecked());},
            [this](QSize size){return remoteMosaic(size);});
        connect(remoteButton_,&QPushButton::clicked,this,[this]{toggleRemote();});
        remoteButton_->setEnabled(regie());
        connect(remoteAutomatic_,&QCheckBox::toggled,this,[this](bool){replay_->cancelProposal();});
        status_ = new QLabel(this);
        status_->setTextInteractionFlags(Qt::TextSelectableByMouse);
        root->addWidget(status_);

        refreshScreens();
        connect(layoutMode_, &QComboBox::currentIndexChanged, this, [this](int) {
            focused_.clear();
            if (!regie()) { stopRemote(); replay_->disarm(); }
            remoteButton_->setEnabled(regie());
            replay_->setVisible(regie());
            outputLabel_->setVisible(regie());
            output_->setVisible(regie());
            save();
            if (isVisible()) refreshSources(true);
            else applyQuality();
            canvas_->update();
        });
        connect(output_, &QComboBox::activated, this, [this](int index) {
            outputChoice_ = output_->itemData(index).toString();
            save();
            if (isVisible()) refreshSources(true);
        });
        connect(quality_, &QComboBox::currentIndexChanged, this, [this](int) {
            save(); applyQuality();
        });
        connect(localMode_,&QCheckBox::toggled,this,[this](bool on){
            if(replay_->onAirOrProposed()){
                const QSignalBlocker block(localMode_);localMode_->setChecked(!on);return;
            }
            if(replay_->armed()){
                if(QMessageBox::question(this,"Capture caméra","Changer de mode efface le buffer et l’action mémorisée. Continuer ?")!=QMessageBox::Yes){
                    const QSignalBlocker block(localMode_);localMode_->setChecked(!on);return;
                }
                // Avoid a nested refresh creating receivers during the switch.
                stoppingMonitoring_=true;replay_->disarm();stoppingMonitoring_=false;
            }
            for(auto &[name,tile]:tiles_)if(tile->receiver)tile->receiver->stop();
            tiles_.clear();sourceAliases_.clear();
            relayMode_->setEnabled(on);save();refreshSources(true);
            if(on)QMessageBox::information(this,"Caméras OBS locales","Utilisez une seule source DistroAV par caméra, en HIGH, et le comportement « Toujours active ». Le bouton PRÉPARER CAMÉRAS OBS peut régler ce comportement hors production. Le replay reste désarmé après un changement de mode.");
        });
        connect(relayMode_,&QCheckBox::toggled,this,[this](bool){save();applyQuality();});
        connect(prepare,&QPushButton::clicked,this,[this]{prepareLocalSources();});
        connect(onlyObs_, &QCheckBox::toggled, this, [this](bool) {
            save(); if (isVisible()) refreshSources();
        });
        connect(stats_, &QCheckBox::toggled, this, [this](bool) {
            save(); canvas_->update();
        });
        connect(autoStart_, &QCheckBox::toggled, this, [this](bool enabled) {
            if (!enabled) waitingForScreen_ = false;
            save();
        });
        connect(screens_, &QComboBox::currentIndexChanged, this, [this](int index) {
            if (index < 0) return;
            const auto list = QGuiApplication::screens();
            if (index >= list.size()) return;
            screenIndex_ = index;
            screenId_ = screenKey(list[index]);
            save();
            if (isFullScreen()) showOnSelectedScreen();
        });
        connect(fullscreen_, &QPushButton::clicked, this, [this] {
            if (isFullScreen()) leaveFullscreen();
            else if (!showOnSelectedScreen()) {
                fullscreen_->setChecked(false);
                status_->setText("Écran sélectionné indisponible. Choisissez un écran connecté.");
            }
        });
        connect(refresh, &QPushButton::clicked, this, [this] {
            if (isVisible()) refreshSources(true);
        });
        connect(qApp, &QGuiApplication::screenAdded, this, [this](QScreen *) {
            QTimer::singleShot(0, this, [this] { topologyChanged(); });
        });
        connect(qApp, &QGuiApplication::screenRemoved, this, [this](QScreen *) {
            QTimer::singleShot(0, this, [this] { topologyChanged(); });
        });

        discoverTimer_.setInterval(1000);
        connect(&discoverTimer_, &QTimer::timeout, this, [this] { refreshSources(); });
        paintTimer_.setInterval(33);
        connect(&paintTimer_, &QTimer::timeout, canvas_, qOverload<>(&QWidget::update));
        tallyTimer_.setInterval(250);
        connect(&tallyTimer_, &QTimer::timeout, this, [this] { updateTally(); });
    }

    ~Window() override { stopMonitoring(); }
    void shutdownReplay() { stopRemote(); replay_->shutdown(); localProgram_.stop(); }

    void openManually()
    {
        waitingForScreen_ = false;
        if (!isVisible()) {
            // Open on requested monitor when present; otherwise in a normal window.
            if (!showOnSelectedScreen()) {
                showNormal();
                fullscreen_->setChecked(false);
            }
        }
        // Only a deliberate Tools menu action may bring Replay to the front.
        raise();
        activateWindow();
    }

    void startup()
    {
        if (!autoStart_->isChecked()) return;
        waitingForScreen_ = !showOnSelectedScreen();
    }

    const std::map<QString, std::unique_ptr<Tile>> &tiles() const { return tiles_; }
    const QSet<QString> &program() const { return program_; }
    const QSet<QString> &preview() const { return preview_; }
    const QString &focused() const { return focused_; }
    bool showStats() const { return stats_->isChecked(); }
    bool regie() const { return layoutMode_->currentIndex() == 1; }
    const QString &selectedCamera() const { return selectedCamera_; }
    const QString &outputName() const { return outputName_; }
    bool localProgram() const { return outputChoice_==kLocalProgram; }
    Frame outputFrame() const { return localProgram()?localProgram_.snapshot():programReceiver_ ? programReceiver_->snapshot() : Frame{}; }
    QString programHeading() const {return localProgram()?QString("PROGRAMME · OBS LOCAL"):QString("PROGRAMME · RETOUR NDI");}
    void suspendLocalProgram(){programSuspended_=true;localProgram_.stop();}
    void resumeLocalProgram(){programSuspended_=false;}
    QString outputMessage() const {
        if (localProgram()) return "Attente du programme OBS local…";
        if (!runtime_.api()) return emptyText();
        if (outputChoice_!=kDistroAuto) return "Connexion au retour NDI…";
        return autoOutputName_.isEmpty() ? "Activez la sortie principale DistroAV ou choisissez un flux NDI"
            : "Recherche de la sortie locale : " + autoOutputName_;
    }

    void selectCamera(const QString &name)
    {
        if (!tiles_.count(name)) return;
        selectedCamera_ = name;
        save(); applyQuality(); canvas_->update();
    }
    QString emptyText() const
    {
        if (!runtime_.api()) return runtime_.error().isEmpty() ? "Initialisation NDI…" : runtime_.error();
        return onlyObs_->isChecked() ? "Aucune source NDI configurée dans OBS" : "Recherche de sources NDI sur le réseau…";
    }

    void focus(const QString &name)
    {
        if (!tiles_.count(name)) return;
        if (regie()) { selectCamera(name); return; }
        focused_ = focused_ == name ? QString{} : name;
        applyQuality();
        canvas_->update();
    }

    void setQuality(const QString &name, Override mode)
    {
        auto it = tiles_.find(name);
        if (it == tiles_.end()) return;
        it->second->mode = mode;
        config_.beginGroup("perSource");
        // Use a percent-encoded key, so slashes and special names are safe.
        const auto key = QString::fromLatin1(name.toUtf8().toHex());
        if (mode == Override::Global) config_.remove(key);
        else config_.setValue(key, static_cast<int>(mode));
        config_.endGroup();
        config_.sync();
        applyQuality();
    }

protected:
    void showEvent(QShowEvent *e) override
    {
        QWidget::showEvent(e);
        refreshSources(true);
        updateTally();
        discoverTimer_.start();
        paintTimer_.start();
        tallyTimer_.start();
    }
    void hideEvent(QHideEvent *e) override
    {
        QWidget::hideEvent(e);
        // Qt can emit hide/show when changing fullscreen state; only release
        // sessions if the widget actually stays hidden.
        QTimer::singleShot(0, this, [this] {
            if (!isVisible() && !remote_->running()) stopMonitoring();
        });
    }
    void closeEvent(QCloseEvent *e) override
    {
        waitingForScreen_ = false;
        save();
        stopMonitoring();
        QWidget::closeEvent(e);
    }
    void keyPressEvent(QKeyEvent *e) override
    {
        if (e->key() == Qt::Key_Escape && !focused_.isEmpty()) {
            focused_.clear();
            applyQuality();
            canvas_->update();
        } else if (e->key() == Qt::Key_Escape && isFullScreen()) {
            leaveFullscreen();
        } else if (e->key() == Qt::Key_F11) {
            if (isFullScreen()) leaveFullscreen();
            else showOnSelectedScreen();
        } else if (e->key() == Qt::Key_M) {
            controls_->setVisible(!controls_->isVisible());
            status_->setVisible(controls_->isVisible());
            replay_->setVisible(regie() && controls_->isVisible());
        } else {
            QWidget::keyPressEvent(e);
            return;
        }
        e->accept();
    }

private:
    void save()
    {
        config_.setValue("regie", regie());
        config_.setValue("programNdiName", outputChoice_);
        config_.setValue("selectedCamera", selectedCamera_);
        config_.setValue("quality", quality_->currentIndex());
        config_.setValue("localCameras",localMode_->isChecked());
        config_.setValue("cameraRelay",relayMode_->isChecked());
        config_.setValue("onlyObs", onlyObs_->isChecked());
        config_.setValue("autoStart", autoStart_->isChecked());
        config_.setValue("stats", stats_->isChecked());
        config_.setValue("screenIndex", screenIndex_);
        config_.setValue("screenId", screenId_);
        config_.sync();
    }

    QScreen *selectedScreen() const
    {
        const auto list = QGuiApplication::screens();
        if (!screenId_.isEmpty()) {
            for (auto *screen : list)
                if (screenKey(screen) == screenId_) return screen;
            return nullptr; // never silently switch a saved monitor onto the OBS control monitor
        }
        return screenIndex_ < list.size() ? list[screenIndex_] : nullptr;
    }

    void refreshScreens()
    {
        const QSignalBlocker block(screens_);
        screens_->clear();
        const auto list = QGuiApplication::screens();
        for (int i = 0; i < list.size(); ++i) {
            const auto *screen = list[i];
            screens_->addItem(QString("Écran %1 · %2 · %3×%4")
                .arg(i + 1).arg(screen->name()).arg(screen->size().width()).arg(screen->size().height()));
        }
        screens_->setCurrentIndex(list.indexOf(selectedScreen()));
        if (screens_->currentIndex() < 0)
            screens_->setPlaceholderText(QString("Écran %1 absent").arg(screenIndex_ + 1));
    }

    bool showOnSelectedScreen()
    {
        auto *screen = selectedScreen();
        if (!screen) return false;
        // Do not re-show an existing fullscreen window on an unrelated
        // display topology notification, which could change its stacking.
        if (isVisible() && isFullScreen() && windowHandle() &&
            windowHandle()->screen() == screen) {
            fullscreen_->setChecked(true);
            return true;
        }
        // Set the target before showing; Qt handles different monitor DPI.
        if (isFullScreen() && windowHandle() && windowHandle()->screen() != screen)
            showNormal();
        if (screenId_.isEmpty()) {
            // Once the default third monitor is found, remember its identity.
            screenId_ = screenKey(screen);
            screenIndex_ = QGuiApplication::screens().indexOf(screen);
            save();
        }
        (void)winId();
        if (windowHandle()) windowHandle()->setScreen(screen);
        setGeometry(screen->geometry());
        showFullScreen();
        fullscreen_->setChecked(true);
        return true;
    }

    void leaveFullscreen()
    {
        showNormal();
        fullscreen_->setChecked(false);
    }

    void topologyChanged()
    {
        refreshScreens();
        if (waitingForScreen_ && autoStart_->isChecked())
            waitingForScreen_ = !showOnSelectedScreen();
        else if (isVisible() && fullscreen_->isChecked()) {
            if (!selectedScreen()) {
                // A disconnected screen must not steal the main OBS screen.
                waitingForScreen_ = autoStart_->isChecked();
                fullscreen_->setChecked(false);
                hide();
            } else {
                showOnSelectedScreen();
            }
        }
    }

    Override savedOverride(const QString &name)
    {
        const auto key = QString::fromLatin1(name.toUtf8().toHex());
        return static_cast<Override>(std::clamp(config_.value("perSource/" + key, 0).toInt(), 0, 2));
    }

    bool localCameras() const {return localMode_->isChecked();}
    void prepareLocalSources(){
        if(replay_->onAirOrProposed()||obs_frontend_streaming_active()||obs_frontend_recording_active()){
            QMessageBox::warning(this,"Préparation caméras","Arrêtez l’enregistrement, le stream et le replay avant d’ajuster les sources DistroAV.");return;
        }
        if(QMessageBox::question(this,"Préparation DistroAV","Régler les sources NDI configurées dans OBS sur HIGH et « Toujours active » ? Cela peut reconnecter brièvement les caméras.")!=QMessageBox::Yes)return;
        obs_enum_sources([](void*,obs_source_t *src){
            if(ndiName(src).isEmpty()||relayName(ndiName(src)))return true;
            auto *settings=obs_source_get_settings(src);
            if(settings){
                bool changed=false;
                if(obs_data_get_int(settings,"ndi_behavior")!=0){obs_data_set_int(settings,"ndi_behavior",0);changed=true;}
                if(obs_data_get_int(settings,"ndi_bw_mode")!=0){obs_data_set_int(settings,"ndi_bw_mode",0);changed=true;}
                if(changed)obs_source_update(src,settings);
                obs_data_release(settings);
            }
            return true;
        },nullptr);
        refreshSources(true);
    }
    void applyQuality()
    {
        replay_->setLocalCapture(localCameras());
        const auto global = static_cast<Quality>(quality_->currentIndex());
        const auto &large = regie() ? selectedCamera_ : focused_;
        // The replay engine shares exactly these existing NDI receivers.
        if (replay_->armed() && regie()) {
            QStringList candidates;
            for (const auto &[name, tile] : tiles_)
                if (name != outputName_) candidates << name;
            replay_->sync(candidates);
        }
        for (auto &[name, tile] : tiles_) {
            auto track = replay_->track(name);
            if(tile->local){
                tile->local->attach(track);
                tile->local->relay(runtime_.api(),name,localCameras()&&relayMode_->isChecked());
            }
            if (tile->receiver) {
                tile->receiver->attachReplay(track);
                tile->receiver->configure(static_cast<bool>(track) ||
                    highBandwidth(global, tile->mode, name == large), name == large);
            }
        }
        if (programReceiver_)
            programReceiver_->configure(highBandwidth(global, Override::Global, true), true);
    }

    void refreshProgram(const QStringList &discovered)
    {
        if (!regie()) {
            localProgram_.stop();
            programReceiver_.reset();
            outputName_.clear();
            return;
        }
        autoOutputName_ = distroavMainName();
        QString target = localProgram()?QString{}:outputChoice_;
        if (outputChoice_==kDistroAuto) {
            target = localNdiMatch(discovered, autoOutputName_);
            // Retain a once-discovered return through temporary signal loss,
            // but discard it if DistroAV changes or disables its output.
            if (target.isEmpty() && !autoOutputName_.isEmpty() &&
                autoOutputName_ == previousAutoOutput_ && outputWasAuto_)
                target = outputName_;
        }
        previousAutoOutput_ = autoOutputName_;
        outputWasAuto_ = outputChoice_==kDistroAuto;
        // Preserve the dropdown while the operator is choosing a program source.
        if (!output_->view()->isVisible()) {
            const auto autoLabel = autoOutputName_.isEmpty() ? QString("Automatique (DistroAV)")
                : QString("Automatique · %1").arg(autoOutputName_);
            auto choices = discovered;
            if (!localProgram() && outputChoice_!=kDistroAuto && !choices.contains(outputChoice_)) choices << outputChoice_;
            choices.removeDuplicates();
            choices.sort(Qt::CaseInsensitive);
            if (choices != lastOutputChoices_ || autoLabel != lastAutoLabel_) {
                const QSignalBlocker blocker(output_);
                output_->clear();
                output_->addItem("Programme OBS local (recommandé)", kLocalProgram);
                output_->addItem(autoLabel, kDistroAuto);
                for (const auto &name : choices) output_->addItem(name, name);
                output_->setCurrentIndex(std::max(0, output_->findData(outputChoice_)));
                lastOutputChoices_ = choices;
                lastAutoLabel_ = autoLabel;
            }
        }
        if(localProgram()){
            programReceiver_.reset();
            outputName_="OBS local";
            if(!programSuspended_)localProgram_.start();
            return;
        }
        localProgram_.stop();
        if (target != outputName_) {
            programReceiver_.reset();
            outputName_ = target;
        }
        if (!outputName_.isEmpty() && !programReceiver_) {
            const auto global = static_cast<Quality>(quality_->currentIndex());
            programReceiver_ = std::make_unique<Receiver>(runtime_.api(), outputName_,
                highBandwidth(global, Override::Global, true));
            programReceiver_->configure(highBandwidth(global, Override::Global, true), true);
        }
    }

    void refreshSources(bool force = false)
    {
        if (!runtime_.api()) {
            if (!force || !runtime_.open()) {
                status_->setText(runtime_.error());
                canvas_->update();
                return;
            }
        }

        const auto now = Clock::now();
        auto obsNames = configuredSources();
        if(localCameras())for(auto it=obsNames.begin();it!=obsNames.end();)
            if(relayName(*it))it=obsNames.erase(it);else ++it;
        const auto discovered = runtime_.discover();
        refreshProgram(discovered);
        // Match the exact discovered name to the identity stored in OBS.
        // Retain a once-resolved short name through temporary discovery loss.
        QSet<QString> configured;
        std::map<QString,QString> aliases;
        for(const auto &name:obsNames){
            const auto old=sourceAliases_.find(name);
            const auto resolved=resolveCameraName(name,discovered,old==sourceAliases_.end()?QString{}:old->second);
            aliases.emplace(name,resolved);configured.insert(resolved);
        }
        sourceAliases_=std::move(aliases);
        QSet<QString> wanted = configured;
        // While recording, prefer cameras actually configured in this OBS
        // collection. Do not start HIGH receivers for unrelated NDI outputs,
        // OCR cameras, or network-only previews.
        const bool recording=regie()&&replay_->armed();
        const bool allowDiscovery=!localCameras()&&!onlyObs_->isChecked()&&(!recording||configured.isEmpty());
        if (allowDiscovery)
            for (const auto &name : discovered) if(!relayName(name))wanted.insert(name);

        // A registered OBS source is retained even when temporarily offline.
        // Network-only sources get a short grace period to avoid a jumping grid.
        for (auto &[name, tile] : tiles_) {
            if (wanted.contains(name)) tile->lastSeen = now;
            if (allowDiscovery && now - tile->lastSeen < kDiscoveryGrace)
                wanted.insert(name);
        }

        // The program return already has its own large pane and receiver.
        if (regie()){
            if(!outputName_.isEmpty())wanted.remove(outputName_);
            // The local DistroAV programme must never become a camera/angle.
            const auto localReturn=localNdiMatch(discovered,autoOutputName_);
            if(!localReturn.isEmpty())wanted.remove(localReturn);
            if(!autoOutputName_.isEmpty())wanted.remove(autoOutputName_);
        }
        QStringList names = wanted.values();
        names.sort(Qt::CaseInsensitive);
        const auto total = names.size();
        const int maxSources=(recording||localCameras())?8:kMaxSources;
        if (names.size() > maxSources) names = names.mid(0, maxSources);
        QSet<QString> selected;
        for (const auto &name : names) selected.insert(name);

        // Resolve OBS sources by the same configured identity as the tally.
        // OBS references protect sources through collection changes; choose
        // a single existing input even when a duplicate source was created.
        struct SourceRefs {
            std::map<QString,obs_source_t*> byName;
            std::map<QString,int> count;
            const std::map<QString,QString> *aliases=nullptr;
            ~SourceRefs(){for(auto &[n,s]:byName)obs_source_release(s);}
        } refs;
        refs.aliases=&sourceAliases_;
        if(localCameras())obs_enum_sources([](void *data,obs_source_t *src){
            auto &r=*static_cast<SourceRefs*>(data);
            const auto alias=r.aliases->find(ndiName(src));
            if(alias==r.aliases->end())return true;
            const auto &name=alias->second;
            ++r.count[name];
            if(!r.byName.count(name))if(auto *ref=obs_source_get_ref(src))r.byName.emplace(name,ref);
            return true;
        },&refs);
        // Stop workers in parallel before joining them individually.
        for (auto &[name, tile] : tiles_)
            if (!selected.contains(name) && tile->receiver) tile->receiver->stop();

        for (auto it = tiles_.begin(); it != tiles_.end();) {
            if (!selected.contains(it->first)) it = tiles_.erase(it);
            else ++it;
        }
        if (!focused_.isEmpty() && !tiles_.count(focused_)) focused_.clear();

        const auto global = static_cast<Quality>(quality_->currentIndex());
        for (const auto &name : names) {
            auto existing=tiles_.find(name);
            const auto source=refs.byName.find(name);
            if(existing!=tiles_.end()){
                if(!localCameras()||(existing->second->local&&source!=refs.byName.end()&&existing->second->local->matches(source->second)))continue;
                tiles_.erase(existing);
            }
            auto tile = std::make_unique<Tile>();
            tile->name = name;
            tile->mode = savedOverride(name);
            tile->lastSeen = now;
            if(localCameras()){
                if(source==refs.byName.end())continue; // never silently open NDI
                tile->local=std::make_unique<LocalCamera>(source->second);
            }else tile->receiver = std::make_unique<Receiver>(
                runtime_.api(), name, recording || highBandwidth(global, tile->mode, false));
            tiles_.emplace(name, std::move(tile));
        }

        if (regie() && !names.isEmpty() && !tiles_.count(selectedCamera_)) {
            selectedCamera_ = names.first();
            save();
        }
        applyQuality();
        const auto connected = std::count_if(tiles_.begin(), tiles_.end(), [now](const auto &entry) {
            const auto frame = entry.second->snapshot();
            return !frame.image.isNull() && now - frame.received < kLostDelay;
        });
        status_->setText(QString("%1 / %2 sources avec image · %3")
            .arg(static_cast<qlonglong>(connected)).arg(static_cast<qlonglong>(tiles_.size()))
            .arg(total > maxSources
                ? QString("Limite de %1 sur %2 sources").arg(maxSources).arg(total)
                : regie() ? QString("Clic : sélection caméra · Clic droit : qualité · F11 : plein écran · M : commandes")
                          : QString("Double-clic : agrandir · Clic droit : qualité · F11 : plein écran · M : commandes")));
        if(localCameras()){
            QStringList duplicates;
            for(const auto &[name,count]:refs.count)if(count>1)duplicates<<name;
            status_->setText(status_->text()+" · OBS LOCAL (aucune réception ajoutée)"+
                (duplicates.isEmpty()?QString{}:QString(" · Sources OBS dupliquées : ")+duplicates.join(", ")));
        }
        canvas_->update();
    }

    void updateTally()
    {
        auto mapped=[this](const QSet<QString> &names){
            QSet<QString> result;
            for(const auto &name:names){
                const auto it=sourceAliases_.find(name);
                result.insert(it==sourceAliases_.end()?name:it->second);
            }
            return result;
        };
        program_ = mapped(visibleSources(obs_frontend_get_current_scene()));
        preview_.clear();
        if (obs_frontend_preview_program_mode_active())
            preview_ = mapped(visibleSources(obs_frontend_get_current_preview_scene()));
        canvas_->update();
    }

    void stopRemote(){
        if(remote_ && remote_->running())remote_->stop();
        if(replay_)replay_->cancelProposal();
        if(remoteButton_)remoteButton_->setText("CONTRÔLE REPLAY DISTANT");
        if(remoteResolution_)remoteResolution_->setEnabled(true);
        if(remoteFps_)remoteFps_->setEnabled(true);
    }
    void toggleRemote(){
        if(remote_->running()){
            QMessageBox box(this);
            box.setWindowTitle("SoundLive Replay distant");
            box.setText("Contrôleur actif sur le réseau local. Le lien contient un code d'accès privé.");
            box.setInformativeText(remote_->url());
            auto *copy=box.addButton("Copier le lien",QMessageBox::AcceptRole);
            auto *stop=box.addButton("Arrêter",QMessageBox::DestructiveRole);
            box.addButton("Fermer",QMessageBox::RejectRole);box.exec();
            if(box.clickedButton()==copy)QApplication::clipboard()->setText(remote_->url());
            if(box.clickedButton()==stop)stopRemote();
            return;
        }
        QStringList addresses;
        for(const auto &address:QNetworkInterface::allAddresses()){
            if(address.protocol()!=QAbstractSocket::IPv4Protocol||address.isNull())continue;
            const auto ip=address.toIPv4Address();
            // Only private RFC1918 addresses or loopback, not a public interface.
            if((ip>>24)==10||(ip>>20)==0xac1||(ip>>16)==0xc0a8||(ip>>24)==127)
                addresses<<address.toString();
        }
        addresses.removeDuplicates();
        if(addresses.isEmpty()) {QMessageBox::warning(this,"Replay distant","Aucune interface IPv4 privée disponible.");return;}
        bool ok=false;
        const auto address=QInputDialog::getItem(this,"Replay distant","Adresse IPv4 du réseau régie (privé uniquement)",addresses,0,false,&ok);
        if(!ok)return;
        const auto size=remoteResolution_->currentIndex()==0?QSize(1280,720):QSize(1920,1080);
        if(!remote_->start(QHostAddress(address),remoteFps_->currentData().toInt(),size)){
            QMessageBox::warning(this,"Replay distant",remote_->error());return;
        }
        remoteAutomatic_->setChecked(false);
        remoteResolution_->setEnabled(false);remoteFps_->setEnabled(false);
        remoteButton_->setText("REPLAY DISTANT ACTIF · LIEN");
        if(!replay_->armed())replay_->remoteAction("arm",1,false);
        QApplication::clipboard()->setText(remote_->url());
        QMessageBox::information(this,"Replay distant","Lien copié. Ouvrez-le sur le PC tactile. Le transport HTTP est réservé à votre réseau privé.\n\n"+remote_->url());
    }
    QJsonObject remoteReplayState() const {
        auto state=replay_->remoteState(remoteAutomatic_->isChecked());
        QStringList ndiStatuses;
        const auto now=Clock::now();
        for(const auto &[name,tile]:tiles_){
            if(!replay_->track(name)&&!tile->local)continue;
            const auto frame=tile->snapshot();
            const auto age=frame.received==Clock::time_point{}?-1.0:std::max(0.0,std::chrono::duration<double>(now-frame.received).count());
            QString status=age<0?QString("NDI en attente"):
                now-frame.received>=kLostDelay?QString("NDI SIGNAL PERDU (%1 s)").arg(age,0,'f',1):
                QString("NDI %1 actif").arg(frame.high?"HIGH":"LOW");
            if(tile->local){
                const auto st=tile->local->stats();
                status=QString("OBS LOCAL · %1 i/s entrée · %2 abandons capture · %3 clients relais")
                    .arg(st.fps,0,'f',1).arg(static_cast<qulonglong>(st.dropped)).arg(tile->local->relayClients());
                if(!tile->local->attached())status+=" · FILTRE INDISPONIBLE";
                else if(st.age<0||st.age>=3000)status+=" · SIGNAL OBS ABSENT (vérifier Toujours active)";
            }
            ndiStatuses<<name+" : "+status;
        }
        if(!ndiStatuses.isEmpty())state.insert("info",state.value("info").toString()+"\n"+ndiStatuses.join(" · "));
        return state;
    }
    QImage remoteMosaic(QSize size) const {
        QImage canvas(size,QImage::Format_RGB32);canvas.fill(QColor("#0c1018"));
        QPainter p(&canvas);p.setRenderHint(QPainter::TextAntialiasing);
        const int W=size.width(),H=size.height(),gap=6,top=H*53/100;
        auto draw=[&](QRect rect,const QImage &img,const QString &label,QColor accent,const QString &missing){
            rect.adjust(gap,gap,-gap,-gap);
            p.fillRect(rect,accent);
            const QRect in=rect.adjusted(2,2,-2,-2);
            p.fillRect(in,QColor("#171f2d"));
            const int bar=std::max(19,H/40);
            const QRect picture(in.x(),in.y(),in.width(),in.height()-bar);
            if(!img.isNull()){
                const QSize fitted=img.size().scaled(picture.size(),Qt::KeepAspectRatio);
                p.drawImage(QRect(QPoint(picture.x()+(picture.width()-fitted.width())/2,picture.y()+(picture.height()-fitted.height())/2),fitted),img);
            } else {p.setPen(QColor("#9aa9bb"));p.drawText(picture.adjusted(6,4,-6,-4),Qt::AlignCenter|Qt::TextWordWrap,missing);}
            const QRect textRect(in.x()+5,picture.bottom()+1,in.width()-10,bar);
            QFont f=p.font();f.setPixelSize(std::max(13,H/50));f.setBold(true);p.setFont(f);
            p.setPen(Qt::white);p.drawText(textRect,Qt::AlignVCenter|Qt::AlignLeft,p.fontMetrics().elidedText(label,Qt::ElideMiddle,textRect.width()));
        };
        auto valid=[](const Frame &f){return !f.image.isNull()&&Clock::now()-f.received<kLostDelay?f.image:QImage{};};
        const auto state=replay_->remoteState(remoteAutomatic_->isChecked());
        const bool replayMode=replay_->viewingClip();
        const int remaining=std::max(0,state.value("durationMs").toInt()-state.value("positionMs").toInt());
        const QString offset=QString("−%1 s").arg(remaining/1000.0,0,'f',1);
        const QString status=state.value("air").toBool()?"REPLAY ANTENNE":
            state.value("ready").toBool()?"REPLAY PRÊT":
            state.value("playing").toBool()?"REPLAY":"REPLAY PAUSE";
        // Keep captured cameras visible even if their live source disappears.
        QStringList names=replayMode?replay_->clipAngles():QStringList{};
        for(const auto &[name,tile]:tiles_){
            if(names.size()>=8)break;
            if(name==outputName_ || names.contains(name))continue;
            if(replay_->armed()&&!replay_->track(name))continue;
            names<<name;
        }
        auto liveFrame=[&](const QString &name){
            const auto it=tiles_.find(name);
            return it!=tiles_.end()?it->second->snapshot():Frame{};
        };
        auto liveImage=[&](const QString &name){return valid(liveFrame(name));};
        auto liveError=[&](const QString &name){
            const auto f=liveFrame(name);
            return f.received==Clock::time_point{}?QString("Attente du flux NDI…"):
                QString("Signal NDI perdu · %1 s%2").arg(std::chrono::duration<double>(Clock::now()-f.received).count(),0,'f',1)
                .arg(f.receiverError?QString(" · reconnexion"):QString{});
        };
        QString selected=replayMode?replay_->selectedAngle():selectedCamera_;
        if(!replayMode&&!names.contains(selected))selected=names.value(0);
        draw(QRect(0,0,W/2,top),replayMode?replay_->previewImage():liveImage(selected),
             replayMode?QString("%1 · %2 · %3 · %4 %").arg(state.value("air").toBool()?"ANGLE DIFFUSÉ":"APERÇU",selected,offset).arg(state.value("speed").toInt()):
                        QString("APERÇU DIRECT · %1").arg(selected),QColor("#26b972"),
             replayMode?replay_->angleStatus(selected):liveError(selected));
        draw(QRect(W/2,0,W-W/2,top),valid(outputFrame()),
             (state.value("air").toBool()?QString("PROGRAMME · REPLAY"):QString("PROGRAMME · DIRECT"))+
             (localProgram()?QString(" · OBS LOCAL"):QString(" · NDI")),QColor("#ef4655"),outputMessage());
        const int count=static_cast<int>(names.size());
        const int columns=std::max(1,std::min(4,count));
        const int rows=std::max(1,(count+columns-1)/columns);
        for(int i=0;i<count;++i){
            const auto &name=names.at(i);
            const int col=i%columns,row=i/columns;
            const int x=col*W/columns,y=top+row*(H-top)/rows;
            const QRect rect(x,y,(col+1)*W/columns-x,top+(row+1)*(H-top)/rows-y);
            const auto img=replayMode?replay_->angleImage(name,rect.size()):liveImage(name);
            const bool captured=!replayMode||replay_->hasAngle(name);
            const auto angleStatus=replayMode?replay_->angleStatus(name):QString{};
            const auto label=replayMode?(captured?QString("%1 · %2 · %3").arg(name,status,offset)+
                                                   (angleStatus.isEmpty()?QString{}:QString(" · ")+angleStatus.toUpper()):
                                               QString("%1 · NON CAPTURÉ").arg(name)):
                                        QString("%1 · DIRECT").arg(name);
            const QColor accent=!captured||(replayMode&&img.isNull())?QColor("#71464a"):
                name==selected?QColor(state.value("air").toBool()?"#ef4655":"#26b972"):replayMode?QColor("#dca13f"):
                program_.contains(name)?QColor("#ef4655"):QColor("#526376");
            draw(rect,img,label,accent,replayMode?(angleStatus.isEmpty()?QString("Image indisponible"):angleStatus):liveError(name));
        }
        p.end();
        return canvas;
    }
    void stopMonitoring()
    {
        stoppingMonitoring_=true;
        stopRemote();
        replay_->disarm();
        discoverTimer_.stop();
        paintTimer_.stop();
        tallyTimer_.stop();
        for (auto &[name, tile] : tiles_)
            if (tile->receiver) tile->receiver->stop();
        if (programReceiver_) programReceiver_->stop();
        tiles_.clear();
        programReceiver_.reset();
        localProgram_.stop();
        outputName_.clear();
        sourceAliases_.clear();
        focused_.clear();
        stoppingMonitoring_=false;
    }

    QSettings config_;
    // Runtime must outlive all receiver threads.
    Runtime runtime_;
    std::map<QString, std::unique_ptr<Tile>> tiles_;
    std::map<QString,QString> sourceAliases_;
    bool stoppingMonitoring_=false;
    QSet<QString> program_, preview_;
    QString focused_, selectedCamera_, outputChoice_, outputName_, autoOutputName_, previousAutoOutput_;
    QStringList lastOutputChoices_;
    QString lastAutoLabel_;
    bool outputWasAuto_ = true;
    std::unique_ptr<Receiver> programReceiver_;
    LocalProgram localProgram_;
    bool programSuspended_=false;
    int screenIndex_ = 2;
    QString screenId_;
    bool waitingForScreen_ = false;
    QWidget *controls_ = nullptr;
    Canvas *canvas_ = nullptr;
    ReplayPanel *replay_ = nullptr;
    QLabel *status_ = nullptr;
    QComboBox *quality_ = nullptr, *screens_ = nullptr, *layoutMode_ = nullptr, *output_ = nullptr;
    QLabel *outputLabel_ = nullptr;
    QCheckBox *onlyObs_ = nullptr, *autoStart_ = nullptr, *stats_ = nullptr,*localMode_=nullptr,*relayMode_=nullptr;
    QPushButton *fullscreen_ = nullptr;
    QTimer discoverTimer_, paintTimer_, tallyTimer_;
    RemoteServer *remote_=nullptr;
    QPushButton *remoteButton_=nullptr;
    QComboBox *remoteResolution_=nullptr,*remoteFps_=nullptr;
    QCheckBox *remoteAutomatic_=nullptr;
};

Canvas::Canvas(Window *owner) : QWidget(owner), owner_(owner)
{
    setAttribute(Qt::WA_OpaquePaintEvent);
    setFocusPolicy(Qt::NoFocus);
}

void Canvas::paintEvent(QPaintEvent *)
{
    QPainter p(this);
    p.fillRect(rect(), QColor("#101216"));
    cells_.clear();
    const auto &tiles = owner_->tiles();
    const bool regie = owner_->regie();
    std::vector<const Tile *> visible;
    for (const auto &[name, tile] : tiles) {
        if (regie || owner_->focused().isEmpty() || owner_->focused() == name)
            visible.push_back(tile.get());
    }
    const int gap = 6;
    auto cameraTile = [&](const Tile *tile, const QRect &cell, const QString &heading = {}) {
        if (cell.width() <= 4 || cell.height() <= 4) return;
        drawTile(p, cell, tile->snapshot(), tile->name, heading,
                 owner_->program().contains(tile->name), owner_->preview().contains(tile->name),
                 regie && owner_->selectedCamera() == tile->name);
    };
    QRect gridArea = rect();
    if (regie) {
        const auto topHeight = regieTopHeight(height());
        const QRect left(0, 0, width()/2, topHeight);
        const QRect right(width()/2, 0, width()-width()/2, topHeight);
        const auto selected = tiles.find(owner_->selectedCamera());
        if (selected == tiles.end())
            drawTile(p, left.adjusted(3,3,-3,-3), Frame{}, {}, "CAMÉRA SÉLECTIONNÉE", false, false, true,
                     "Sélectionnez une caméra dans la mosaïque");
        else cameraTile(selected->second.get(), left.adjusted(3,3,-3,-3), "CAMÉRA SÉLECTIONNÉE");
        const auto programFrame = owner_->outputFrame();
        const bool programOnline = !programFrame.image.isNull() && Clock::now() - programFrame.received < kLostDelay;
        drawTile(p, right.adjusted(3,3,-3,-3), programFrame, owner_->outputName(),
                 owner_->programHeading(), programOnline, false, false,
                 !programOnline ? owner_->outputMessage() : QString{});
        gridArea = QRect(0, topHeight, width(), height()-topHeight);
    }
    if (visible.empty()) {
        p.setPen(QColor("#9da8b7"));
        p.drawText(gridArea.adjusted(20,20,-20,-20), Qt::AlignCenter | Qt::TextWordWrap, owner_->emptyText());
        return;
    }
    const auto grid = regie ? regieGridFor(static_cast<int>(visible.size())) : gridFor(static_cast<int>(visible.size()));
    for (int i = 0; i < static_cast<int>(visible.size()); ++i) {
        const auto *tile = visible[i];
        const int col = i % grid.columns, row = i / grid.columns;
        const int x0 = gridArea.x() + col * gridArea.width() / grid.columns;
        const int x1 = gridArea.x() + (col+1) * gridArea.width() / grid.columns;
        const int y0 = gridArea.y() + row * gridArea.height() / grid.rows;
        const int y1 = gridArea.y() + (row+1) * gridArea.height() / grid.rows;
        const QRect cell(x0 + gap/2, y0 + gap/2, x1-x0-gap, y1-y0-gap);
        if (cell.width() <= 4 || cell.height() <= 4) continue;
        cells_[tile->name] = cell;
        cameraTile(tile, cell);
    }
}

void Canvas::drawTile(QPainter &p, const QRect &cell, const Frame &frame, const QString &name,
                      const QString &heading, bool live, bool preview, bool selected,
                      const QString &emptyMessage)
{
    if (cell.width() <= 6 || cell.height() <= 6) return;
    const bool online = !frame.image.isNull() && Clock::now() - frame.received < kLostDelay;
    const QColor edge = live ? QColor("#ef3d47") : preview ? QColor("#35d27d")
        : selected ? QColor("#3289e0") : online ? QColor("#505b6a") : QColor("#bd7728");
    p.fillRect(cell, edge);
    const QRect inside = cell.adjusted(3, 3, -3, -3);
    p.fillRect(inside, QColor("#1c222b"));
    const int barHeight = std::min(owner_->showStats() ? 32 : 22, std::max(0, inside.height() / 3));
    const QRect videoRect(inside.x(), inside.y(), inside.width(), inside.height() - barHeight);
    const QRect bar(inside.x(), videoRect.bottom() + 1, inside.width(), barHeight);

    if (online && !videoRect.isEmpty()) {
        const auto size = frame.image.size().scaled(videoRect.size(), Qt::KeepAspectRatio);
        const QRect dst(QPoint(videoRect.center().x() - size.width()/2,
                               videoRect.center().y() - size.height()/2), size);
        p.fillRect(videoRect, Qt::black);
        p.drawImage(dst, frame.image);
    } else {
        p.setPen(QColor("#f2ad62"));
        const QString message = !emptyMessage.isEmpty() ? emptyMessage : frame.receiverError ? "Erreur de réception"
            : frame.received == Clock::time_point{} ? "Connexion NDI…" : "Signal perdu";
        p.drawText(videoRect.adjusted(8, 4, -8, -4), Qt::AlignCenter | Qt::TextWordWrap, message);
    }

    if (!heading.isEmpty() || live || preview || selected) {
        auto flag = !heading.isEmpty() ? heading : live ? QString("DIRECT") : preview ? QString("APERÇU") : QString("SÉLECTION");
        if (heading.isEmpty() && selected && (live || preview)) flag += " · SÉLECTION";
        const int w = std::min(videoRect.width() - 8, p.fontMetrics().horizontalAdvance(flag) + 18);
        if (w > 0) {
            QRect tag(videoRect.x() + 4, videoRect.y() + 4, w, 22);
            p.fillRect(tag, edge);
            p.setPen(preview && !live ? Qt::black : Qt::white);
            p.drawText(tag, Qt::AlignCenter, flag);
        }
    }

    p.fillRect(bar, QColor("#20252e"));
    QFont labelFont = font();
    labelFont.setBold(true);
    p.setFont(labelFont);
    p.setPen(QColor("#edf0f5"));
    const auto quality = name.isEmpty() ? QString{} : owner_->tiles().count(name)&&owner_->tiles().at(name)->local?QString("OBS LOCAL"):frame.high ? QString("HIGH") : QString("LOW");
    const int qualityWidth = p.fontMetrics().horizontalAdvance(quality) + 14;
    const QRect nameRect = QRect(bar.x() + 6, bar.y(), std::max(0, bar.width() - qualityWidth - 10),
                                owner_->showStats() ? barHeight / 2 + 2 : barHeight);
    const auto shown = p.fontMetrics().elidedText(name, Qt::ElideMiddle, nameRect.width());
    p.drawText(nameRect, Qt::AlignLeft | Qt::AlignVCenter, shown);
    p.setPen(online ? QColor("#a4c8f6") : QColor("#d99550"));
    p.drawText(QRect(bar.right() - qualityWidth + 1, bar.y(), qualityWidth - 3, nameRect.height()),
               Qt::AlignRight | Qt::AlignVCenter, quality);
    if (owner_->showStats() && online && barHeight >= 25) {
        QFont statsFont = font();
        statsFont.setBold(false);
        p.setFont(statsFont);
        p.setPen(QColor("#b7c1d0"));
        p.drawText(QRect(bar.x() + 6, bar.y() + nameRect.height(), bar.width() - 12,
                         barHeight - nameRect.height()),
                   Qt::AlignLeft | Qt::AlignVCenter,
                   QString("%1×%2 · %3 i/s source").arg(frame.width).arg(frame.height).arg(frame.fps, 0, 'f', 1));
    }
}

void Canvas::mousePressEvent(QMouseEvent *e)
{
    if (e->button() != Qt::LeftButton || !owner_->regie()) return;
    for (const auto &[name, cell] : cells_) {
        if (cell.contains(e->position().toPoint())) {
            owner_->selectCamera(name);
            return;
        }
    }
}

void Canvas::mouseDoubleClickEvent(QMouseEvent *e)
{
    if (e->button() != Qt::LeftButton) return;
    for (const auto &[name, rect] : cells_) {
        if (rect.contains(e->position().toPoint())) {
            owner_->focus(name);
            return;
        }
    }
}

void Canvas::contextMenuEvent(QContextMenuEvent *e)
{
    for (const auto &[name, rect] : cells_) {
        if (!rect.contains(e->pos())) continue;
        const auto camera = name; // stable copy for asynchronous menu actions
        const auto it = owner_->tiles().find(camera);
        if (it == owner_->tiles().end()) return;
        const auto mode = it->second->mode;
        auto *menu = new QMenu(this);
        connect(menu, &QMenu::aboutToHide, menu, &QObject::deleteLater);
        auto *focus = menu->addAction(owner_->regie() ? "Sélectionner cette caméra" : owner_->focused() == camera ? "Retour à la mosaïque" : "Agrandir");
        menu->addSeparator();
        auto *global = menu->addAction("Suivre la qualité globale");
        auto *low = menu->addAction("LOW pour cette caméra");
        auto *high = menu->addAction("HIGH pour cette caméra");
        global->setCheckable(true); global->setChecked(mode == Override::Global);
        low->setCheckable(true); low->setChecked(mode == Override::Low);
        high->setCheckable(true); high->setChecked(mode == Override::High);
        connect(focus, &QAction::triggered, owner_, [owner=owner_, camera] { owner->focus(camera); });
        connect(global, &QAction::triggered, owner_, [owner=owner_, camera] { owner->setQuality(camera, Override::Global); });
        connect(low, &QAction::triggered, owner_, [owner=owner_, camera] { owner->setQuality(camera, Override::Low); });
        connect(high, &QAction::triggered, owner_, [owner=owner_, camera] { owner->setQuality(camera, Override::High); });
        menu->popup(e->globalPos());
        return;
    }
}

QPointer<Window> window;
QPointer<QAction> action;

Window *getWindow()
{
    if (!window) {
        if (!obs_frontend_get_main_window()) return nullptr;
        // The frontend EXIT callback and module unload own the lifetime.
        window = new Window();
    }
    return window.data();
}

void frontendEvent(enum obs_frontend_event event, void *)
{
    if (event == OBS_FRONTEND_EVENT_FINISHED_LOADING) {
        if (auto *w = getWindow()) w->startup();
    } else if (event == OBS_FRONTEND_EVENT_PROFILE_CHANGING) {
        if(window)window->suspendLocalProgram();
    } else if (event == OBS_FRONTEND_EVENT_PROFILE_CHANGED) {
        if(window)window->resumeLocalProgram();
    } else if (event == OBS_FRONTEND_EVENT_EXIT) {
        if (window) window->shutdownReplay();
        delete window.data();
        window.clear();
    }
}
} // namespace
} // namespace sl

bool obs_module_load(void)
{
    sl::registerReplaySource();
    sl::registerLocalCameraTap();
    auto *a = static_cast<QAction *>(obs_frontend_add_tools_menu_qaction("SoundLive NDI Multiview"));
    if (!a) return false;
    sl::action = a;
    QObject::connect(a, &QAction::triggered, a, [] {
        if (auto *w = sl::getWindow()) w->openManually();
    });
    obs_frontend_add_event_callback(sl::frontendEvent, nullptr);
    return true;
}

void obs_module_unload(void)
{
    obs_frontend_remove_event_callback(sl::frontendEvent, nullptr);
    if (sl::window) sl::window->shutdownReplay();
    delete sl::window.data();
    sl::window.clear();
    delete sl::action.data();
    sl::action.clear();
}

