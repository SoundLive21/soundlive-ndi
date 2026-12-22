import Foundation

// Same sensor-clock cadence as Android. No frame duplication or catch-up burst.
struct FrameCadence {
    private var anchor: Int64 = -1
    private var last: Int64 = -1
    private var slot: Int64 = -1
    private var rate: Int = 0

    mutating func reset() { anchor = -1; last = -1; slot = -1; rate = 0 }

    mutating func accept(timestampNs: Int64, fps: Int) -> Bool {
        guard timestampNs >= 0, fps > 0 else { return false }
        if rate != fps || anchor < 0 || timestampNs < last {
            rate = fps; anchor = timestampNs; last = timestampNs; slot = 0
            return true
        }
        guard timestampNs != last else { return false }
        last = timestampNs
        let period = 1_000_000_000 / Int64(fps)
        let next = (timestampNs - anchor + period / 5) / period
        guard next > slot else { return false }
        slot = next
        return true
    }
}
