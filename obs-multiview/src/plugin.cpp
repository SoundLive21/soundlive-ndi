#include "layout.hpp"
#include "receiver.hpp"

#include <obs-module.h>
#include <obs-frontend-api.h>
#include <util/bmem.h>

#include <QAction>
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
};

class Window;

class Canvas final : public QWidget {
public:
    explicit Canvas(Window *owner);
protected:
    void paintEvent(QPaintEvent *) override;
    void mouseDoubleClickEvent(QMouseEvent *e) override;
    void contextMenuEvent(QContextMenuEvent *e) override;
private:
    Window *owner_;
    std::map<QString, QRect> cells_;
};

class Window final : public QWidget {
public:
    explicit Window(QWidget *parent)
        : QWidget(parent, Qt::Window), config_(configPath(), QSettings::IniFormat)
    {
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
        auto *controls = new QHBoxLayout(controls_);
        controls->setContentsMargins(2, 0, 2, 0);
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
        controls->addWidget(quality_);
        controls->addWidget(onlyObs_);
        controls->addWidget(stats_);
        controls->addWidget(autoStart_);
        controls->addStretch();
        controls->addWidget(screens_);
        controls->addWidget(fullscreen_);
        controls->addWidget(refresh);
        root->addWidget(controls_);
        canvas_ = new Canvas(this);
        root->addWidget(canvas_, 1);
        status_ = new QLabel(this);
        status_->setTextInteractionFlags(Qt::TextSelectableByMouse);
        root->addWidget(status_);

        refreshScreens();
        connect(quality_, &QComboBox::currentIndexChanged, this, [this](int) {
            save(); applyQuality();
        });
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

    void openManually()
    {
        waitingForScreen_ = false;
        if (isVisible()) {
            raise();
            activateWindow();
            return;
        }
        // Open on requested monitor when present; otherwise in a normal window.
        if (!showOnSelectedScreen()) {
            showNormal();
            fullscreen_->setChecked(false);
        }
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
    QString emptyText() const
    {
        if (!runtime_.api()) return runtime_.error().isEmpty() ? "Initialisation NDI…" : runtime_.error();
        return onlyObs_->isChecked() ? "Aucune source NDI configurée dans OBS" : "Recherche de sources NDI sur le réseau…";
    }

    void focus(const QString &name)
    {
        if (!tiles_.count(name)) return;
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
            if (!isVisible()) stopMonitoring();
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
        } else {
            QWidget::keyPressEvent(e);
            return;
        }
        e->accept();
    }

private:
    void save()
    {
        config_.setValue("quality", quality_->currentIndex());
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

    void applyQuality()
    {
        const auto global = static_cast<Quality>(quality_->currentIndex());
        for (auto &[name, tile] : tiles_) {
            if (tile->receiver)
                tile->receiver->configure(highBandwidth(global, tile->mode, name == focused_), name == focused_);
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
        const auto configured = configuredSources();
        const auto discovered = runtime_.discover();
        QSet<QString> wanted = configured;
        if (!onlyObs_->isChecked())
            for (const auto &name : discovered) wanted.insert(name);

        // A registered OBS source is retained even when temporarily offline.
        // Network-only sources get a short grace period to avoid a jumping grid.
        for (auto &[name, tile] : tiles_) {
            if (wanted.contains(name)) tile->lastSeen = now;
            if (!onlyObs_->isChecked() && now - tile->lastSeen < kDiscoveryGrace)
                wanted.insert(name);
        }

        QStringList names = wanted.values();
        names.sort(Qt::CaseInsensitive);
        const auto total = names.size();
        if (names.size() > kMaxSources) names = names.mid(0, kMaxSources);
        QSet<QString> selected;
        for (const auto &name : names) selected.insert(name);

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
            if (tiles_.count(name)) continue;
            auto tile = std::make_unique<Tile>();
            tile->name = name;
            tile->mode = savedOverride(name);
            tile->lastSeen = now;
            tile->receiver = std::make_unique<Receiver>(
                runtime_.api(), name, highBandwidth(global, tile->mode, false));
            tiles_.emplace(name, std::move(tile));
        }

        applyQuality();
        const auto connected = std::count_if(tiles_.begin(), tiles_.end(), [now](const auto &entry) {
            const auto frame = entry.second->receiver->snapshot();
            return !frame.image.isNull() && now - frame.received < kLostDelay;
        });
        status_->setText(QString("%1 / %2 sources avec image · %3")
            .arg(static_cast<qlonglong>(connected)).arg(static_cast<qlonglong>(tiles_.size()))
            .arg(total > kMaxSources
                ? QString("Limite de %1 sur %2 sources").arg(kMaxSources).arg(total)
                : QString("Double-clic : agrandir · Clic droit : qualité · F11 : plein écran · M : commandes")));
        canvas_->update();
    }

    void updateTally()
    {
        program_ = visibleSources(obs_frontend_get_current_scene());
        preview_.clear();
        if (obs_frontend_preview_program_mode_active())
            preview_ = visibleSources(obs_frontend_get_current_preview_scene());
        canvas_->update();
    }

    void stopMonitoring()
    {
        discoverTimer_.stop();
        paintTimer_.stop();
        tallyTimer_.stop();
        for (auto &[name, tile] : tiles_)
            if (tile->receiver) tile->receiver->stop();
        tiles_.clear();
        focused_.clear();
    }

    QSettings config_;
    // Runtime must outlive all receiver threads.
    Runtime runtime_;
    std::map<QString, std::unique_ptr<Tile>> tiles_;
    QSet<QString> program_, preview_;
    QString focused_;
    int screenIndex_ = 2;
    QString screenId_;
    bool waitingForScreen_ = false;
    QWidget *controls_ = nullptr;
    Canvas *canvas_ = nullptr;
    QLabel *status_ = nullptr;
    QComboBox *quality_ = nullptr, *screens_ = nullptr;
    QCheckBox *onlyObs_ = nullptr, *autoStart_ = nullptr, *stats_ = nullptr;
    QPushButton *fullscreen_ = nullptr;
    QTimer discoverTimer_, paintTimer_, tallyTimer_;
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
    std::vector<const Tile *> visible;
    for (const auto &[name, tile] : tiles) {
        if (owner_->focused().isEmpty() || owner_->focused() == name)
            visible.push_back(tile.get());
    }
    if (visible.empty()) {
        p.setPen(QColor("#9da8b7"));
        p.drawText(rect().adjusted(20, 20, -20, -20), Qt::AlignCenter | Qt::TextWordWrap, owner_->emptyText());
        return;
    }
    const auto grid = gridFor(static_cast<int>(visible.size()));
    const int gap = 6;
    const auto now = Clock::now();
    for (int i = 0; i < static_cast<int>(visible.size()); ++i) {
        const auto *tile = visible[i];
        const int col = i % grid.columns, row = i / grid.columns;
        const int x0 = col * width() / grid.columns;
        const int x1 = (col + 1) * width() / grid.columns;
        const int y0 = row * height() / grid.rows;
        const int y1 = (row + 1) * height() / grid.rows;
        const QRect cell(x0 + gap / 2, y0 + gap / 2, x1 - x0 - gap, y1 - y0 - gap);
        if (cell.width() <= 4 || cell.height() <= 4) continue;
        cells_[tile->name] = cell;
        const auto frame = tile->receiver->snapshot();
        const bool online = !frame.image.isNull() && now - frame.received < kLostDelay;
        const bool live = owner_->program().contains(tile->name);
        const bool preview = owner_->preview().contains(tile->name);
        const QColor edge = live ? QColor("#ef3d47") : preview ? QColor("#35d27d")
                                      : online ? QColor("#505b6a") : QColor("#bd7728");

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
            const QString message = frame.receiverError ? "Erreur de réception"
                : frame.received == Clock::time_point{} ? "Connexion NDI…" : "Signal perdu";
            p.drawText(videoRect, Qt::AlignCenter, message);
        }

        if (live || preview) {
            const auto flag = live ? QString("DIRECT") : QString("APERÇU");
            const int w = std::min(videoRect.width() - 8, p.fontMetrics().horizontalAdvance(flag) + 18);
            if (w > 0) {
                QRect tag(videoRect.x() + 4, videoRect.y() + 4, w, 22);
                p.fillRect(tag, edge);
                p.setPen(live ? Qt::white : Qt::black);
                p.drawText(tag, Qt::AlignCenter, flag);
            }
        }

        p.fillRect(bar, QColor("#20252e"));
        QFont labelFont = font();
        labelFont.setBold(true);
        p.setFont(labelFont);
        p.setPen(QColor("#edf0f5"));
        const auto quality = frame.high ? QString("HIGH") : QString("LOW");
        const int qualityWidth = p.fontMetrics().horizontalAdvance(quality) + 14;
        const QRect nameRect = QRect(bar.x() + 6, bar.y(), std::max(0, bar.width() - qualityWidth - 10),
                                    owner_->showStats() ? barHeight / 2 + 2 : barHeight);
        const auto shown = p.fontMetrics().elidedText(tile->name, Qt::ElideMiddle, nameRect.width());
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
        auto *focus = menu->addAction(owner_->focused() == camera ? "Retour à la mosaïque" : "Agrandir");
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
        auto *parent = static_cast<QWidget *>(obs_frontend_get_main_window());
        if (!parent) return nullptr;
        window = new Window(parent);
    }
    return window.data();
}

void frontendEvent(enum obs_frontend_event event, void *)
{
    if (event == OBS_FRONTEND_EVENT_FINISHED_LOADING) {
        if (auto *w = getWindow()) w->startup();
    } else if (event == OBS_FRONTEND_EVENT_EXIT) {
        delete window.data();
        window.clear();
    }
}
} // namespace
} // namespace sl

bool obs_module_load(void)
{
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
    delete sl::window.data();
    sl::window.clear();
    delete sl::action.data();
    sl::action.clear();
}
