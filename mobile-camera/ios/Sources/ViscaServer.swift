import Foundation
import Darwin

// IPv4 UDP, one explicitly allowed private controller. All commands are serialized.
final class IOSViscaServer {
    private let fd: Int32
    private let source: DispatchSourceRead
    private var cache: [UInt32: [UInt8]] = [:]
    private var order: [UInt32] = []
    private let allowed: in_addr_t
    private let execute: (UInt16, [UInt8]) -> [UInt8]
    static func privateIP(_ text: String) -> in_addr_t? {
        var address = in_addr()
        guard text.withCString({ inet_pton(AF_INET, $0, &address) }) == 1 else { return nil }
        let n = UInt32(bigEndian: address.s_addr)
        guard n >> 24 == 10 || n >> 20 == 0xac1 || n >> 16 == 0xc0a8 else { return nil }
        return address.s_addr
    }
    init(controller: String, execute: @escaping (UInt16, [UInt8]) -> [UInt8]) throws {
        guard let ip = Self.privateIP(controller) else { throw NSError(domain: "VISCA : IPv4 privée requise", code: 1) }
        self.allowed = ip; self.execute = execute
        let sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP)
        guard sock >= 0 else { throw NSError(domain: NSPOSIXErrorDomain, code: Int(errno)) }
        var local = sockaddr_in()
        local.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        local.sin_family = sa_family_t(AF_INET); local.sin_port = UInt16(52381).bigEndian
        local.sin_addr.s_addr = INADDR_ANY
        let result = withUnsafePointer(to: &local) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { Darwin.bind(sock, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) } }
        guard result == 0 else { let code = errno; Darwin.close(sock); throw NSError(domain: NSPOSIXErrorDomain, code: Int(code)) }
        _ = fcntl(sock, F_SETFL, O_NONBLOCK)
        fd = sock
        source = DispatchSource.makeReadSource(fileDescriptor: sock, queue: DispatchQueue(label: "soundlive.visca.udp"))
        source.setCancelHandler { Darwin.close(sock) }
        source.setEventHandler { [weak self] in self?.receive() }
        source.resume()
    }
    deinit { source.cancel() }
    private func receive() {
        var peer = sockaddr_in(), length = socklen_t(MemoryLayout<sockaddr_in>.size)
        var buffer = [UInt8](repeating: 0, count: 512)
        let count = buffer.withUnsafeMutableBytes { bytes in
            withUnsafeMutablePointer(to: &peer) { ptr in ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { recvfrom(fd, bytes.baseAddress, bytes.count, 0, $0, &length) } }
        }
        guard count >= 9, peer.sin_addr.s_addr == allowed else { return }
        let raw = Array(buffer.prefix(count))
        let type = UInt16(raw[0]) << 8 | UInt16(raw[1])
        let size = Int(raw[2]) << 8 | Int(raw[3])
        guard size == count - 8 else { return }
        // Only the authorized scoreboard V2 set can exceed the old limit.
        guard size <= 115 || (type == 0x0100 && (size == 201 || size == 453) && raw[8] == 0x81 && raw[9] == 1 && raw[10] == 0x7e && raw[11] == 0x5d) else { return }
        let payload = Array(raw.dropFirst(8))
        let seq = raw[4..<8].reduce(UInt32(0)) { ($0 << 8) | UInt32($1) }
        func reply(_ kind: UInt16, _ p: [UInt8]) {
            let frame = [UInt8(kind >> 8), UInt8(kind & 255), UInt8(p.count >> 8), UInt8(p.count & 255)] + Array(raw[4..<8]) + p
            frame.withUnsafeBytes { bytes in
                withUnsafePointer(to: &peer) { ptr in ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { _ = sendto(fd, bytes.baseAddress, bytes.count, 0, $0, length) } }
            }
        }
        if type == 0x0200 && payload == [1] { cache.removeAll(); order.removeAll(); reply(0x0201,[1]); return }
        guard type == 0x0100 || type == 0x0110 else { return }
        let answer: [UInt8]
        if let old = cache[seq] { answer = old } else {
            answer = execute(type,payload); cache[seq] = answer; order.append(seq)
            if order.count > 64 { cache.removeValue(forKey: order.removeFirst()) }
        }
        if answer.count > 1 && answer[1] == 0x51 { reply(0x0111,[0x90,0x41,0xff]) }
        reply(0x0111,answer)
    }
}
