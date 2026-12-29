import Foundation

@main struct PreviewHistogramTest {
    static func main() {
        let bgra: [UInt8] = [0,0,0,255,255,255,255,255,77,77,77,77]
        let rgb = bgra.withUnsafeBufferPointer {
            PreviewHistogram.sample($0.baseAddress!, width: 2, height: 1, stride: 12, uyvy: false)
        }
        precondition(rgb.count == 64 && rgb[0] == 1 && rgb[63] == 1 && rgb.reduce(0,+) == 2)
        let uyvy: [UInt8] = [128,16,128,235,0,0]
        let yuv = uyvy.withUnsafeBufferPointer {
            PreviewHistogram.sample($0.baseAddress!, width: 2, height: 1, stride: 6, uyvy: true)
        }
        precondition(yuv.count == 64 && yuv[0] == 1 && yuv[63] == 1 && yuv.reduce(0,+) == 2)
        let invalid = bgra.withUnsafeBufferPointer {
            PreviewHistogram.sample($0.baseAddress!, width: 2, height: 1, stride: 4, uyvy: false)
        }
        precondition(invalid.isEmpty)
        print("iOS preview histogram: BGRA, UYVY, padded strides OK")
    }
}
