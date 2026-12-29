import Foundation

// Sample only a sparse subset of the native preview, before NDI has started.
// UYVY uses limited-range luma; BGRA matches the NDI sender's luminance bins.
enum PreviewHistogram {
    static func sample(_ bytes: UnsafePointer<UInt8>, width: Int, height: Int, stride: Int, uyvy: Bool) -> [UInt32] {
        let pixelBytes = uyvy ? 2 : 4
        guard width > 0, height > 0, width <= 8192, height <= 8192,
              stride >= width * pixelBytes else { return [] }
        let step = max(1, max(width, height) / 160)
        var bins = [UInt32](repeating: 0, count: 64)
        for y in Swift.stride(from: 0, to: height, by: step) {
            let row = bytes.advanced(by: y * stride)
            for x in Swift.stride(from: 0, to: width, by: step) {
                let p = row.advanced(by: x * pixelBytes)
                let luma: Int
                if uyvy {
                    luma = min(255, max(0, (Int(p[1]) - 16) * 255 / 219))
                } else {
                    luma = (19 * Int(p[0]) + 183 * Int(p[1]) + 54 * Int(p[2])) / 256
                }
                bins[luma / 4] += 1
            }
        }
        return bins
    }
}
