import Foundation

@main struct FrameCadenceTests {
    static func main() {
        var cadence = FrameCadence()
        let start: Int64 = 5_000_000_000
        var n = 0
        for i in 0..<250 {
            if cadence.accept(timestampNs: start + Int64(i)*40_000_000 - (i%2 == 1 ? 1_000_000 : 0), fps: 25) { n += 1 }
        }
        precondition(n == 250, "Native 25 FPS")
        cadence.reset()
        n = 0
        for i in 0..<300 {
            if cadence.accept(timestampNs: start + Int64(i)*1_000_000_000/30, fps: 25) { n += 1 }
        }
        precondition(n >= 249 && n <= 250, "30 to 25 FPS")
        precondition(!cadence.accept(timestampNs: start + 299*1_000_000_000/30, fps: 25))
        precondition(cadence.accept(timestampNs: start + 20_000_000_000, fps: 25))
        precondition(!cadence.accept(timestampNs: start + 20_001_000_000, fps: 25))
        precondition(cadence.accept(timestampNs: start, fps: 25))
        print("iOS sensor cadence: native 25, 30 to 25, restart and duplicate rejection OK")
    }
}
