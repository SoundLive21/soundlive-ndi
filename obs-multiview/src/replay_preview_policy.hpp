#pragma once
namespace sl {
// A null result means that the director's Preview must not be changed.
template<class Scene>
Scene *replayPreviewReplacement(Scene *program, Scene *preview, Scene *replay,
                               Scene *saved, bool savedValid) {
    if (!program || !replay || program==replay || preview!=replay) return nullptr;
    return savedValid && saved && saved!=replay ? saved : program;
}
}
