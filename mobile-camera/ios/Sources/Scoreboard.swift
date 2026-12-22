import Foundation
import CoreVideo

/// Device-local recognition, configured by the existing authorized VISCA peer.
enum Scoreboard {
    static let legacySize = 71
    static let v2Size = 196
    static let size = 448
    static let preference = "scoreboardV1"
    private static let configLock = NSLock()
    static func restore() {
        configLock.lock(); defer { configLock.unlock() }
        let defaults = UserDefaults.standard
        // Reactivate a saved calibration once, not after every deliberate stop.
        let reactivate = !defaults.bool(forKey: "scoreboardReenabledV1")
        if let data = defaults.data(forKey: preference), (data.count == legacySize || data.count == v2Size || data.count == size) {
            var cfg = Array(data)
            if cfg.count != size { cfg += [UInt8](repeating: 0, count: size-cfg.count); cfg[0] = 3 }
            let restored = cfg.withUnsafeBufferPointer { sl_score_configure($0.baseAddress, Int32(cfg.count)) }
            if restored != 0 && reactivate && !enabled {
                var cfg = config()
                cfg[1] = 1
                // Native validation rejects an empty or invalid calibration.
                _ = setLocked(cfg)
            }
        }
        if reactivate { defaults.set(true, forKey: "scoreboardReenabledV1") }
    }
    static func config() -> [UInt8] {
        var data = [UInt8](repeating: 0, count: size)
        let count = data.withUnsafeMutableBufferPointer { sl_score_config($0.baseAddress, Int32(size)) }
        return Array(data.prefix(Int(count)))
    }
    static func set(_ config: [UInt8]) -> Bool {
        configLock.lock(); defer { configLock.unlock() }
        return setLocked(config)
    }
    /// Change only the enable flag, retaining the PTZ calibration.
    static func setEnabled(_ on: Bool) -> Bool {
        configLock.lock(); defer { configLock.unlock() }
        var cfg = config()
        let wanted: UInt8 = on ? 1 : 0
        guard cfg.count >= legacySize else { return false }
        if cfg[1] == wanted { return true }
        cfg[1] = wanted
        return setLocked(cfg)
    }
    private static func setLocked(_ config: [UInt8]) -> Bool {
        guard (config.count == legacySize || config.count == v2Size || config.count == size), config.withUnsafeBufferPointer({ sl_score_configure($0.baseAddress, Int32(config.count)) }) != 0 else { return false }
        UserDefaults.standard.set(Data(config), forKey: preference)
        return true
    }
    static var enabled: Bool { sl_score_enabled() != 0 }
    static var activity: Int { Int(sl_score_activity()) }
    static func values() -> [Int32] {
        var data = [Int32](repeating: -1, count: 10)
        data.withUnsafeMutableBufferPointer { sl_score_values($0.baseAddress, 10) }
        return data
    }
    static func report() -> [String: Any] {
        var report: [String: Any] = ["enabled": enabled]
        let snapshot = values()
        for (index, key) in ["home", "away", "clock", "period", "penalty_home_1", "penalty_home_2", "penalty_home_3", "penalty_away_1", "penalty_away_2", "penalty_away_3"].enumerated() {
            let value = snapshot[index]
            report[key] = value < 0 ? NSNull() as Any : Int(value) as Any
        }
        return report
    }
    static func diagnosticText() -> String {
        var d = [Int32](repeating: 0, count: 17)
        d.withUnsafeMutableBufferPointer { sl_score_diagnostics($0.baseAddress, Int32($0.count)) }
        return "OCR : activité \(activity) · intervalle \(sl_score_interval_ms()) ms · images \(d[0]) · \(d[1])×\(d[2]) · rotation \(d[3]) · état \(d[4]) · candidats \(Array(d[5..<9])) · seuils \(Array(d[9..<13])) · modes \(Array(d[13..<17])) · valeurs \(values())"
    }
    static func command(_ type: UInt16, _ p: [UInt8]) -> [UInt8] {
        let error: [UInt8] = [0x90,0x61,0x41,0xff]
        guard p.count >= 5, p.first == 0x81, p.last == 0xff, p[2] == 0x7e else { return error }
        if p[3] == 0x63, type == 0x0110, p[1] == 9, p.count == 5 { return [0x90,0x50,UInt8(activity),0xff] }
        if p[3] == 0x5d {
            if type == 0x0110, p[1] == 9, p.count == 5 { return [0x90,0x50] + config() + [0xff] }
            if type == 0x0100, p[1] == 1, (p.count == legacySize + 5 || p.count == v2Size + 5 || p.count == size + 5), set(Array(p[4..<p.count-1])) { return [0x90,0x51,0xff] }
        }
        if p[3] == 0x5e, type == 0x0110, p[1] == 9, p.count == 5 {
            var out: [UInt8] = [0x90,0x50,1]
            for value in values() {
                let n = value < 0 ? 65535 : Int(value)
                for shift in [12,8,4,0] { out.append(UInt8((n >> shift) & 15)) }
            }
            return out + [0xff]
        }
        if p[3] == 0x5f, type == 0x0110, p[1] == 9, p.count == 6, p[4] < 10 {
            var info = [Int32](repeating: 0, count: 15)
            var pixels = [UInt8](repeating: 0, count: 768)
            let slot = p[4]
            let ok = info.withUnsafeMutableBufferPointer { i in
                pixels.withUnsafeMutableBufferPointer { px in
                    sl_score_preview(Int32(slot),i.baseAddress,Int32(i.count),px.baseAddress,Int32(px.count))
                }
            }
            guard ok != 0 else { return error }
            var out: [UInt8] = [0x90,0x50,1,slot]
            for value in info {
                let n = UInt32(bitPattern:value)
                for shift in stride(from:28,through:0,by:-4) { out.append(UInt8((n >> shift) & 15)) }
            }
            out.append(contentsOf:pixels.map { $0 >> 4 })
            return out + [0xff]
        }
        if p[3] == 0x60, type == 0x0110, p[1] == 9, p.count == 6, p[4] < 10 {
            var info = [Int32](repeating: 0, count: 18)
            let slot = p[4]
            let ok = info.withUnsafeMutableBufferPointer { sl_score_preview_detail(Int32(slot),$0.baseAddress,Int32($0.count)) }
            guard ok != 0 else { return error }
            var out: [UInt8] = [0x90,0x50,2,slot]
            for value in info {
                let n = UInt32(bitPattern:value)
                for shift in stride(from:28,through:0,by:-4) { out.append(UInt8((n >> shift) & 15)) }
            }
            return out + [0xff]
        }
        if p[3] == 0x61, type == 0x0110, p[1] == 9, p.count == 21 {
            func read(_ start: Int) -> Int32? {
                var n: UInt32 = 0
                for v in p[start..<start+8] {
                    guard v <= 15 else { return nil }
                    n = (n << 4) | UInt32(v)
                }
                return Int32(bitPattern:n)
            }
            guard let token = read(4), let offset = read(12), token > 0, offset >= 0 else { return error }
            var pixels = [UInt8](repeating: 0, count: 1024)
            let length = pixels.withUnsafeMutableBufferPointer { sl_score_preview_detail_page(token,offset,$0.baseAddress,Int32($0.count)) }
            guard length > 0, length <= 1024 else { return error }
            return [0x90,0x50,2] + Array(p[4..<20]) + Array(pixels.prefix(Int(length))) + [0xff]
        }
        return error
    }
}
