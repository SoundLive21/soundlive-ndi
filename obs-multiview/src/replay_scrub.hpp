#pragma once
namespace sl {
// Preserve the pre-drag playback state across the many intermediate scrub
// requests, so releasing a live drag resumes only if it was playing before.
class ReplayScrub {
public:
    bool begin(bool air,bool playing,bool remote) {
        if(active_)return false;
        active_=true;resume_=air&&playing;remote_=remote;
        return true;
    }
    bool active()const{return active_;}
    bool remote()const{return active_&&remote_;}
    bool end(){const bool resume=active_&&resume_;cancel();return resume;}
    void cancel(){active_=resume_=remote_=false;}
private:
    bool active_=false,resume_=false,remote_=false;
};
}
