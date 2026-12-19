#pragma once
#include <algorithm>
#include <cmath>

namespace sl {
enum class Quality { Low = 0, High = 1, Auto = 2 };
enum class Override { Global = 0, Low = 1, High = 2 };

constexpr bool highBandwidth(Quality global, Override local, bool focused)
{
    if (local == Override::Low) return false;
    if (local == Override::High) return true;
    return global == Quality::High || (global == Quality::Auto && focused);
}

struct Grid { int columns, rows; };
inline Grid gridFor(int count)
{
    if (count <= 0) return {0, 0};
    const int columns = static_cast<int>(std::ceil(std::sqrt(static_cast<double>(count))));
    return {columns, (count + columns - 1) / columns};
}

// A wider grid fits the lower portion of the two-pane control-room layout.
inline Grid regieGridFor(int count)
{
    if (count <= 0) return {0, 0};
    if (count <= 4) return {count, 1};
    const int columns = std::min(count, static_cast<int>(std::ceil(std::sqrt(2.0 * count))));
    return {columns, (count + columns - 1) / columns};
}
constexpr int regieTopHeight(int height) { return std::max(0, height) * 54 / 100; }

}
