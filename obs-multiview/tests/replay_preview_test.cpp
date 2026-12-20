#include "replay_preview_policy.hpp"
int main() {
    int a=1,b=2,r=3,c=4;
    using sl::replayPreviewReplacement;
    if (replayPreviewReplacement(&a,&r,&r,&b,true)!=&b) return 1;
    if (replayPreviewReplacement(&a,&r,&r,&b,false)!=&a) return 2;
    if (replayPreviewReplacement(&a,&c,&r,&b,true)!=nullptr) return 3;
    if (replayPreviewReplacement(&r,&r,&r,&b,true)!=nullptr) return 4;
    if (replayPreviewReplacement(&a,&r,&r,&r,true)!=&a) return 5;
    return 0;
}
