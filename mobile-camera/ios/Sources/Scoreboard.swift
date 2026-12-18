import Foundation
import CoreVideo

/// Device-local recognition, configured by the existing authorized VISCA peer.
enum Scoreboard {
    static let size = 71
    static let preference = "scoreboardV1"
    static func restore() {
        if let data = UserDefaults.standard.data(forKey: preference), data.count == size {
            _ = data.withUnsafeBytes { sl_score_configure($0.bindMemory(to: UInt8.self).baseAddress, Int32(size)) }
        }
    }
    static func config() -> [UInt8] {
        var data = [UInt8](repeating: 0, count: size)
        _ = data.withUnsafeMutableBufferPointer { sl_score_config($0.baseAddress, Int32(size)) }
        return data
    }
    static func set(_ config: [UInt8]) -> Bool {
        guard config.count == size, config.withUnsafeBufferPointer({ sl_score_configure($0.baseAddress, Int32(size)) }) != 0 else { return false }
        UserDefaults.standard.set(Data(config), forKey: preference)
        return true
    }
    static var enabled: Bool { sl_score_enabled() != 0 }
    static func values() -> [Int32] {
        var data = [Int32](repeating: -1, count: 4)
        data.withUnsafeMutableBufferPointer { sl_score_values($0.baseAddress, 4) }
        return data
    }
    static func report() -> [String: Any] {
        var report: [String: Any] = ["enabled": enabled]
        let snapshot = values()
        for (index, key) in ["home", "away", "clock", "period"].enumerated() {
            let value = snapshot[index]
            report[key] = value < 0 ? NSNull() as Any : Int(value) as Any
        }
        return report
    }
    static func command(_ type: UInt16, _ p: [UInt8]) -> [UInt8] {
        let error: [UInt8] = [0x90,0x61,0x41,0xff]
        guard p.count >= 5, p.first == 0x81, p.last == 0xff, p[2] == 0x7e else { return error }
        if p[3] == 0x5d {
            if type == 0x0110, p[1] == 9, p.count == 5 { return [0x90,0x50] + config() + [0xff] }
            if type == 0x0100, p[1] == 1, p.count == size + 5, set(Array(p[4..<p.count-1])) { return [0x90,0x51,0xff] }
        }
        if p[3] == 0x5e, type == 0x0110, p[1] == 9, p.count == 5 {
            var out: [UInt8] = [0x90,0x50,1]
            for value in values() {
                let n = value < 0 ? 65535 : Int(value)
                for shift in [12,8,4,0] { out.append(UInt8((n >> shift) & 15)) }
            }
            return out + [0xff]
        }
        return error
    }
}
