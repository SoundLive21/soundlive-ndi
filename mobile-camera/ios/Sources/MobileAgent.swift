import Foundation
import Combine
import CryptoKit
import Security
import UIKit

final class MobileAgent: NSObject, ObservableObject, URLSessionDelegate, URLSessionTaskDelegate {
    @Published private(set) var status = "Agent inactif"
    private var busy = false
    private var generation = 0
    private var latency: Double?
    private var session: URLSession?
    private var ca: SecCertificate?
    static func validServer(_ text: String) -> Bool {
        guard let u = URLComponents(string: text), u.scheme?.lowercased() == "https", u.host != nil,
              u.user == nil, u.password == nil, u.query == nil, u.fragment == nil else { return false }
        return u.path.isEmpty || u.path == "/"
    }
    static func token() -> String {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "fr.soundlive.camera.agent", kSecAttrAccount as String: "token", kSecReturnData as String: true]
        var result: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &result) == errSecSuccess, let d = result as? Data else { return "" }
        return String(data: d, encoding: .utf8) ?? ""
    }
    static func saveToken(_ token: String) {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "fr.soundlive.camera.agent", kSecAttrAccount as String: "token"]
        SecItemDelete(q as CFDictionary)
        var a = q; a[kSecValueData as String] = Data(token.utf8); a[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        SecItemAdd(a as CFDictionary, nil)
    }
    func stop() { generation += 1; session?.invalidateAndCancel(); session = nil; busy = false; status = "Agent inactif"; latency = nil }
    func poll(server: String, token: String, certificate: String, source: String, width: Int, height: Int, fps: Double, tally: Int, receivers: Int, mic: Bool, format: String) {
        guard !busy, Self.validServer(server), token.range(of: "^[0-9a-f]{64}$", options: .regularExpression) != nil,
              let range = source.range(of: " ("), range.lowerBound != source.startIndex,
              let url = URL(string: server.trimmingCharacters(in: CharacterSet(charactersIn: "/")) + "/api/emetteur/poll") else { return }
        var key = Data(); var i = token.startIndex
        while i < token.endIndex { let j = token.index(i, offsetBy: 2); guard let b = UInt8(token[i..<j], radix: 16) else { return }; key.append(b); i = j }
        let certText = certificate.trimmingCharacters(in: .whitespacesAndNewlines)
        if !certText.isEmpty {
            let b64 = certText.replacingOccurrences(of: "-----BEGIN CERTIFICATE-----", with: "").replacingOccurrences(of: "-----END CERTIFICATE-----", with: "").filter { !$0.isWhitespace }
            guard let d = Data(base64Encoded: b64), let c = SecCertificateCreateWithData(nil, d as CFData) else { status = "Certificat CA invalide"; return }
            ca = c
        } else { ca = nil }
        let info = ProcessInfo.processInfo
        var d: [String: Any] = ["os": UIDevice.current.systemName + " " + UIDevice.current.systemVersion + " · " + UIDevice.current.model, "architecture": "arm64", "ram_total": info.physicalMemory,
            "camera_source": source, "camera_width": width, "camera_height": height, "camera_fps": fps, "camera_tally": tally, "camera_receivers": receivers, "camera_audio": mic, "camera_format": format, "thermal": info.thermalState.rawValue,
            "charging": UIDevice.current.batteryState == .charging || UIDevice.current.batteryState == .full]
        if UIDevice.current.batteryLevel >= 0 { d["battery_pct"] = Double(UIDevice.current.batteryLevel) * 100 }
        if let values = try? FileManager.default.attributesOfFileSystem(forPath: NSHomeDirectory()), let total = values[.systemSize] as? NSNumber, let free = values[.systemFreeSize] as? NSNumber {
            d["disk_total"] = total; d["disk_free"] = free; d["disk_used"] = max(0, total.int64Value - free.int64Value)
        }
        var payload: [String: Any] = ["host": String(source[..<range.lowerBound]), "version": "mobile-0.3", "timestamp": Int(Date().timeIntervalSince1970), "diagnostic": d]
        if let latency = latency { payload["latency_ms"] = latency }
        guard let body = try? JSONSerialization.data(withJSONObject: payload) else { return }
        let signature = HMAC<SHA256>.authenticationCode(for: body, using: SymmetricKey(data: key)).map { String(format: "%02x", $0) }.joined()
        var request = URLRequest(url: url, timeoutInterval: 5); request.httpMethod = "POST"; request.httpBody = body
        request.setValue("application/json", forHTTPHeaderField: "Content-Type"); request.setValue(signature, forHTTPHeaderField: "X-SoundLive-Agent")
        let config = URLSessionConfiguration.ephemeral; config.timeoutIntervalForResource = 6; config.httpCookieStorage = nil
        let client = URLSession(configuration: config, delegate: self, delegateQueue: nil); session = client
        let epoch = generation, started = ProcessInfo.processInfo.systemUptime; busy = true
        client.dataTask(with: request) { [weak self] _, response, error in
            client.finishTasksAndInvalidate()
            DispatchQueue.main.async {
                guard let self = self, epoch == self.generation else { return }
                self.busy = false; self.session = nil
                let code = (response as? HTTPURLResponse)?.statusCode
                if error == nil && code == 200 { self.status = "Agent connecté"; self.latency = (ProcessInfo.processInfo.systemUptime - started) * 1000 }
                else { self.latency = nil; self.status = code.map { "Agent hors ligne · HTTP \($0)" } ?? "Agent hors ligne · vérifier HTTPS" }
            }
        }.resume()
    }
    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge, completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust, let cert = ca, let trust = challenge.protectionSpace.serverTrust else { completionHandler(.performDefaultHandling, nil); return }
        let policy = SecPolicyCreateSSL(true, challenge.protectionSpace.host as CFString)
        guard SecTrustSetPolicies(trust, policy) == errSecSuccess, SecTrustSetAnchorCertificates(trust, [cert] as CFArray) == errSecSuccess, SecTrustSetAnchorCertificatesOnly(trust, true) == errSecSuccess, SecTrustEvaluateWithError(trust, nil) else { completionHandler(.cancelAuthenticationChallenge, nil); return }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
}
