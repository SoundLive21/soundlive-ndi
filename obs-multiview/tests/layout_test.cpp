#include "layout.hpp"
#include <iostream>

using namespace sl;
int main()
{
    int failures = 0;
    auto require = [&](bool ok, const char *description) {
        if (!ok) { std::cerr << "FAIL: " << description << '\n'; ++failures; }
    };
    require(gridFor(0).columns == 0 && gridFor(0).rows == 0, "empty grid");
    require(gridFor(1).columns == 1 && gridFor(1).rows == 1, "one tile");
    require(gridFor(2).columns == 2 && gridFor(2).rows == 1, "two tiles");
    require(gridFor(4).columns == 2 && gridFor(4).rows == 2, "four tiles");
    require(gridFor(6).columns == 3 && gridFor(6).rows == 2, "six tiles");
    require(gridFor(9).columns == 3 && gridFor(9).rows == 3, "nine tiles");
    require(gridFor(12).columns == 4 && gridFor(12).rows == 3, "twelve tiles");
    require(gridFor(16).columns == 4 && gridFor(16).rows == 4, "sixteen tiles");
    for (int n = 1; n <= 32; ++n) {
        const auto grid = gridFor(n);
        require(grid.columns > 0 && grid.rows > 0 && grid.columns * grid.rows >= n,
                "every source has a unique grid cell");
    }
    require(regieGridFor(0).columns == 0 && regieGridFor(0).rows == 0, "empty regie grid");
    require(regieGridFor(4).columns == 4 && regieGridFor(4).rows == 1, "four cameras below the program");
    for (int n = 1; n <= 32; ++n) {
        const auto grid = regieGridFor(n);
        require(grid.columns > 0 && grid.rows > 0 && grid.columns * grid.rows >= n,
                "regie layout gives every camera a unique tile");
    }
    require(regieTopHeight(1080) > 540 && regieTopHeight(1080) < 720, "regie large panes use slightly more than half the canvas");
    for (auto global : {Quality::Low, Quality::High, Quality::Auto}) {
        for (bool focused : {false, true}) {
            require(!highBandwidth(global, Override::Low, focused), "explicit LOW wins");
            require(highBandwidth(global, Override::High, focused), "explicit HIGH wins");
            require(highBandwidth(global, Override::Global, focused)
                    == (global == Quality::High || (global == Quality::Auto && focused)),
                    "global policy including AUTO");
        }
    }
    std::cout << (failures ? "Some checks failed" : "Multiview grid and NDI bandwidth checks passed") << '\n';
    return failures ? 1 : 0;
}
