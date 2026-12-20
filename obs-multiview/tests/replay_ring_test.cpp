#include "replay_ring.hpp"
#include <iostream>
#include <cstdlib>
using namespace sl;
using namespace std::chrono_literals;
void require(bool ok) { if (!ok) std::abort(); }
int main() {
    ReplayRing<int> ring(12);
    auto t = Clock::now();
    auto add = [&](int n, int value, unsigned bytes) {
        return ring.push({t + n * 1s, std::make_shared<int>(value), bytes}, 5s);
    };
    require(add(0, 1, 4));
    require(add(1, 2, 4));
    auto saved = ring.capture(t, t+1s);
    require(saved.size() == 2);
    require(add(2, 3, 4));
    require(add(3, 4, 4));
    require(ring.bytes() == 12);
    require(ring.capture(t,t+3s).size() == 3);
    require(*saved.front().payload == 1);
    require(!add(2, 99, 4));
    require(!add(4, 99, 13));
    require(ReplayRing<int>::at(saved, t-1s) == nullptr);
    require(*ReplayRing<int>::at(saved, t+500ms)->payload == 1);
    require(*ReplayRing<int>::at(saved, t+2s)->payload == 2);
    ring.trim(t+10s, 5s);
    require(ring.bytes() == 0);
    require(saved.size() == 2);
    std::cout << "Replay ring OK\n";
}
