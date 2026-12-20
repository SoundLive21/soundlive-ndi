#pragma once
#include <QImage>
namespace sl {
void registerReplaySource();
void publishReplayImage(const QImage &image);
constexpr const char *ReplaySourceId = "soundlive_replay_video";
}
