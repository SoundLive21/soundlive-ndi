import Foundation
import Combine
import CryptoKit
import Security
import UIKit
import Darwin

private struct AgentFailure: LocalizedError {
    let code: Int
    let detail: String
    var errorDescription: String? { detail }
}
private final class AgentTLSDelegate: NSObject, URLSessionDelegate, URLSessionTaskDelegate {
    let ca: SecCertificate?
    init(_ ca: SecCertificate?) { self.ca = ca }
    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge, completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust, let cert = ca, let trust = challenge.protectionSpace.serverTrust else { completionHandler(.performDefaultHandling, nil); return }
        let policy = SecPolicyCreateSSL(true, challenge.protectionSpace.host as CFString)
        guard SecTrustSetPolicies(trust, policy) == errSecSuccess, SecTrustSetAnchorCertificates(trust, [cert] as CFArray) == errSecSuccess, SecTrustSetAnchorCertificatesOnly(trust, true) == errSecSuccess, SecTrustEvaluateWithError(trust, nil) else { completionHandler(.cancelAuthenticationChallenge, nil); return }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
}

@MainActor final class MobileAgent: ObservableObject {
    @Published private(set) var status = "Agent inactif"
    @Published private(set) var journal: [String] = []
    private var debug = false
    private var task: Task<Void, Never>?
    private var generation = 0
    private var latency: Double?
    private var previousCPU: Double?
    private var previousCPUAt: Double?
    private var previousCores = 0
    private struct InterfaceSample { let rx: UInt32; let tx: UInt32; let time: Double }
    private var networkSamples: [String:InterfaceSample] = [:]
    private var profileKey = ""
    private var profile: [String: String]?
    private var profileUntil = Date.distantPast
    func setDebug(_ enabled: Bool) { debug = enabled; if enabled { event("Mode débogage activé") } }
    func clearJournal() { journal.removeAll() }
    func event(_ message: String) {
        guard debug else { return }
        let safe = message.replacingOccurrences(of: "(?i)[0-9a-f]{64,}", with: "[masqué]", options: .regularExpression)
        let formatter = DateFormatter(); formatter.dateFormat = "HH'h'mm's'ss.SSS"
        journal.append(formatter.string(from: Date()) + "  " + safe)
        if journal.count > 160 { journal.removeFirst(journal.count - 160) }
    }
    private func state(_ message: String) { status = message; event(message) }
    private static func privateIPv4(_ host: String) -> Bool {
        let parts = host.split(separator: ".", omittingEmptySubsequences: false)
        guard parts.count == 4, parts.allSatisfy({ !$0.isEmpty && $0.allSatisfy { $0.isASCII && $0.isNumber } && $0.count <= 3 }) else { return false }
        let n = parts.compactMap { Int($0) }
        guard n.count == 4, n.allSatisfy({ 0...255 ~= $0 }) else { return false }
        return n[0] == 10 || (n[0] == 172 && 16...31 ~= n[1]) || (n[0] == 192 && n[1] == 168) || (n[0] == 169 && n[1] == 254)
    }
    nonisolated static func hostOf(_ source: String, fallback: String) -> String {
        if let range = source.range(of: " ("), range.lowerBound != source.startIndex { return String(source[..<range.lowerBound]).trimmingCharacters(in: .whitespacesAndNewlines) }
        return fallback.trimmingCharacters(in: .whitespacesAndNewlines)
    }
    static func validServer(_ text: String) -> Bool {
        guard let u = URLComponents(string: text), let host = u.host, !host.isEmpty,
              u.user == nil, u.password == nil, u.query == nil, u.fragment == nil,
              u.port.map({ 1...65535 ~= $0 }) ?? true, u.path.isEmpty || u.path == "/" else { return false }
        return u.scheme?.lowercased() == "https" || (u.scheme?.lowercased() == "http" && privateIPv4(host) && (u.port == nil || u.port == 8765))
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
    func stop() { generation += 1; task?.cancel(); task = nil; latency = nil; state("Agent inactif") }
    private static func quote(_ value: String) -> String {
        var out = "\""
        for c in value.utf16 {
            switch c {
            case 34: out += "\\\""
            case 92: out += "\\\\"
            case 8: out += "\\b"
            case 12: out += "\\f"
            case 10: out += "\\n"
            case 13: out += "\\r"
            case 9: out += "\\t"
            case 0..<32, 127...65535: out += String(format: "\\u%04x", Int(c))
            default: if let scalar = UnicodeScalar(c) { out += String(scalar) }
            }
        }
        return out + "\""
    }
    private static func sign(_ body: Data, key: Data) -> String {
        HMAC<SHA256>.authenticationCode(for: body, using: SymmetricKey(data: key)).map { String(format: "%02x", $0) }.joined()
    }
    private static func proof(_ token: String, purpose: String, fields: [String:String]) -> String {
        let canonical = "{" + fields.keys.sorted().map { quote($0) + ":" + quote(fields[$0]!) }.joined(separator: ",") + "}"
        return sign(Data(("[" + quote(purpose) + "," + canonical + "]").utf8), key: Data(token.utf8))
    }
    private static func same(_ a: String, _ b: String) -> Bool {
        let x = Array(a.utf8), y = Array(b.utf8)
        guard x.count == y.count else { return false }
        return zip(x,y).reduce(UInt8(0)) { $0 | ($1.0 ^ $1.1) } == 0
    }
    private static func certificate(_ text: String) throws -> SecCertificate? {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return nil }
        let b64 = t.replacingOccurrences(of: "-----BEGIN CERTIFICATE-----", with: "").replacingOccurrences(of: "-----END CERTIFICATE-----", with: "").filter { !$0.isWhitespace }
        guard let d = Data(base64Encoded: b64), let c = SecCertificateCreateWithData(nil, d as CFData) else { throw AgentFailure(code: 0, detail: "Certificat CA invalide") }
        return c
    }
    private func request(_ endpoint: String, ca: String, body: Data, signature: String? = nil) async throws -> Data {
        guard let url = URL(string: endpoint), let host = url.host,
              url.scheme == "https" || (signature == nil && url.scheme == "http" && Self.privateIPv4(host) && url.port == 8765 && url.path == "/api/transport") else { throw AgentFailure(code: 0, detail: "Transport non autorisé") }
        var request = URLRequest(url: url, timeoutInterval: 4); request.httpMethod = "POST"; request.httpBody = body
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let signature = signature { request.setValue(signature, forHTTPHeaderField: "X-SoundLive-Agent") }
        let config = URLSessionConfiguration.ephemeral; config.timeoutIntervalForResource = 6; config.httpCookieStorage = nil
        let client = URLSession(configuration: config, delegate: AgentTLSDelegate(try Self.certificate(ca)), delegateQueue: nil)
        defer { client.finishTasksAndInvalidate() }
        let (data,response) = try await client.data(for: request)
        try Task.checkCancellation()
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        event(url.path + " → HTTP \(code)")
        guard code == 200 else {
            let reason = code == 403 ? "nom/jeton refusé ou IP bloquée" : code == 400 ? "requête ou horodatage invalide" : code == 426 ? "HTTPS obligatoire" : "réponse régie inattendue"
            throw AgentFailure(code: code, detail: "HTTP \(code) — \(reason) (\(url.path))")
        }
        guard data.count <= 32768 else { throw AgentFailure(code: 0, detail: "Réponse trop longue") }
        return data
    }
    private static func message(_ error: Error) -> String {
        if let e = error as? AgentFailure { return e.detail }
        if let e = error as? URLError {
            switch e.code {
            case .serverCertificateUntrusted, .serverCertificateHasBadDate, .serverCertificateHasUnknownRoot, .serverCertificateNotYetValid, .secureConnectionFailed: return "Certificat HTTPS invalide ou non reconnu (\(e.errorCode))"
            case .cannotFindHost, .dnsLookupFailed: return "Nom DNS introuvable"
            case .cannotConnectToHost, .notConnectedToInternet: return "Connexion refusée ou réseau inaccessible"
            case .timedOut: return "Délai de connexion dépassé"
            case .appTransportSecurityRequiresSecureConnection: return "Découverte HTTP locale refusée par iOS (ATS)"
            default: return "Erreur réseau iOS \(e.errorCode)"
            }
        }
        return "Erreur \(type(of: error))"
    }
    private func discover(server: String, token: String, ca: String, host: String, force: Bool) async throws -> [String:String] {
        let key = server + "\n" + host + "\n" + token + "\n" + ca
        if key != profileKey { profileKey = key; profile = nil; profileUntil = .distantPast }
        if !force, let p = profile, Date() < profileUntil { return p }
        var bytes = [UInt8](repeating: 0, count: 32)
        guard SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess else { throw AgentFailure(code: 0, detail: "Génération du défi impossible") }
        let nonce = bytes.map { String(format: "%02x", $0) }.joined()
        var challenge = ["kind":"agent","identity":host,"nonce":nonce]
        challenge["proof"] = Self.proof(token,purpose:"transport-request",fields:challenge)
        let body = try JSONSerialization.data(withJSONObject: challenge)
        guard let u = URLComponents(string: server), let address = u.host else { throw AgentFailure(code: 0, detail: "Adresse invalide") }
        let origin = server.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        var candidates: [(String,String)] = []
        if Self.privateIPv4(address) { candidates.append(("http://"+address+":8765","")) }
        if let p = profile, let local = p["private"], let cert = p["ca"] { candidates.append((local,cert)) }
        if u.scheme?.lowercased() == "https" { candidates.append((origin,ca)) }
        var last: Error?
        for (endpoint, cert) in candidates {
            do {
                try Task.checkCancellation()
                event("Découverte : " + endpoint + " · " + host)
                let data = try await request(endpoint+"/api/transport",ca:cert,body:body)
                guard var p = try JSONSerialization.jsonObject(with: data) as? [String:String], let signed = p.removeValue(forKey:"proof"), p["nonce"] == nonce,
                      Self.same(signed,Self.proof(token,purpose:"transport-response",fields:p)) else { throw AgentFailure(code: -1, detail: "Profil HTTPS non authentifié") }
                let local = p["private"] ?? "", pub = p["public"] ?? ""
                if !local.isEmpty && (!Self.validServer(local) || !local.hasPrefix("https://") || (p["ca"] ?? "").isEmpty) { throw AgentFailure(code: -1,detail:"Profil privé invalide") }
                if !pub.isEmpty && (!Self.validServer(pub) || !pub.hasPrefix("https://")) { throw AgentFailure(code: -1,detail:"Profil public invalide") }
                guard !local.isEmpty || !pub.isEmpty else { throw AgentFailure(code: 0,detail:"HTTPS indisponible sur la régie") }
                event("Profil authentifié · privé=" + (local.isEmpty ? "—" : local) + " · public=" + (pub.isEmpty ? "—" : pub))
                profile = p; profileUntil = Date().addingTimeInterval(60); return p
            } catch {
                try Task.checkCancellation()
                event("Découverte : " + Self.message(error))
                if let failure = error as? AgentFailure, failure.code == 403 || failure.code == -1 { throw error }
                last = error
            }
        }
        if !force, let p = profile { profileUntil = Date().addingTimeInterval(15); return p }
        if !force && u.scheme?.lowercased() == "https" {
            event("Essai direct HTTPS configuré")
            return [ca.isEmpty ? "public" : "private":origin, "ca":ca]
        }
        throw AgentFailure(code: 0, detail: "Découverte régie impossible" + (last.map { " : "+Self.message($0) } ?? ""))
    }
    func test(server: String, token: String, certificate: String, host: String) {
        submit(server:server,token:token,certificate:certificate,host:host,source:"",width:0,height:0,fps:0,tally:0,receivers:0,mic:false,format:"",test:true)
    }
    func poll(server: String, token: String, certificate: String, source: String, fallback: String, width: Int, height: Int, fps: Double, tally: Int, receivers: Int, mic: Bool, format: String) {
        submit(server:server,token:token,certificate:certificate,host:Self.hostOf(source,fallback:fallback),source:source,width:width,height:height,fps:fps,tally:tally,receivers:receivers,mic:mic,format:format,test:false)
    }
    // Active + wired + compressed pages: approximate occupied physical memory,
    // excluding inactive/free cache. Do not equate this with the app footprint.
    nonisolated static func memoryUsed() -> UInt64? {
        let host = mach_host_self()
        defer { mach_port_deallocate(mach_task_self_,host) }
        var stats = vm_statistics64_data_t()
        var count = mach_msg_type_number_t(MemoryLayout<vm_statistics64_data_t>.size / MemoryLayout<integer_t>.size)
        let result = withUnsafeMutablePointer(to:&stats) { ptr in
            ptr.withMemoryRebound(to:integer_t.self,capacity:Int(count)) { host_statistics64(host,HOST_VM_INFO64,$0,&count) }
        }
        guard result == KERN_SUCCESS else { return nil }
        var pageSize: vm_size_t = 0
        guard host_page_size(host,&pageSize) == KERN_SUCCESS, pageSize > 0 else { return nil }
        let pages = UInt64(stats.active_count) + UInt64(stats.wire_count) + UInt64(stats.compressor_page_count)
        return min(ProcessInfo.processInfo.physicalMemory,pages*UInt64(pageSize))
    }
    // Darwin interface byte counters measure all traffic on that interface, not
    // exclusively NDI. Use AF_LINK once per active en* interface; avoid duplicates
    // from IPv4/IPv6 address records and exclude loopback/VPN/cellular interfaces.
    private func networkMetrics() -> [[String:Any]] {
        var list: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&list) == 0, let first = list else { return [] }
        defer { freeifaddrs(first) }
        let now = ProcessInfo.processInfo.systemUptime
        var next: [String:InterfaceSample] = [:]
        var links: [[String:Any]] = []
        var cursor: UnsafeMutablePointer<ifaddrs>? = first
        while let ptr = cursor {
            let item = ptr.pointee; cursor = item.ifa_next
            guard let addr = item.ifa_addr, Int32(addr.pointee.sa_family) == AF_LINK,
                  item.ifa_flags & UInt32(IFF_UP) != 0, item.ifa_flags & UInt32(IFF_RUNNING) != 0,
                  let namePtr = item.ifa_name, let data = item.ifa_data else { continue }
            let name = String(cString:namePtr)
            guard name.hasPrefix("en"), next[name] == nil else { continue }
            let stats = data.assumingMemoryBound(to:if_data.self).pointee
            let sample = InterfaceSample(rx:UInt32(stats.ifi_ibytes),tx:UInt32(stats.ifi_obytes),time:now)
            next[name] = sample
            var link: [String:Any] = ["name":name,"kind":name=="en0" ? "wifi" : "ethernet","connected":true,"to_regie":false]
            if let old = networkSamples[name], now > old.time, now-old.time < 30 {
                // if_data exposes 32-bit counters; modulo delta handles a wrap.
                let elapsed = now-old.time
                let rx = Double(sample.rx &- old.rx)*8/elapsed/1_000_000
                let tx = Double(sample.tx &- old.tx)*8/elapsed/1_000_000
                // Reject implausible counter reset/rollover artefacts.
                if rx <= 10_000 && tx <= 10_000 {
                    link["rx_mbps"] = rx; link["tx_mbps"] = tx
                    event(String(format:"Réseau %@ : émission %.2f / réception %.2f Mbit/s",name,tx,rx))
                }
            }
            links.append(link)
        }
        networkSamples = next
        // Wi-Fi is normally en0 on iPad/iPhone. If multiple interfaces are up,
        // select the one with the largest measured traffic, not a claimed route.
        links.sort {
            let a = ($0["tx_mbps"] as? Double ?? 0) + ($0["rx_mbps"] as? Double ?? 0)
            let b = ($1["tx_mbps"] as? Double ?? 0) + ($1["rx_mbps"] as? Double ?? 0)
            if a != b { return a > b }
            return ($0["name"] as? String ?? "") < ($1["name"] as? String ?? "")
        }
        return links
    }
    private func submit(server: String, token: String, certificate: String, host: String, source: String, width: Int, height: Int, fps: Double, tally: Int, receivers: Int, mic: Bool, format: String, test: Bool) {
        guard task == nil else { if test { event("Test ignoré : requête en cours") }; return }
        guard Self.validServer(server) else { state("Agent hors ligne : adresse invalide"); return }
        guard token.range(of: "^[0-9a-f]{64}$",options:.regularExpression) != nil else { state("Agent hors ligne : jeton invalide"); return }
        guard !host.isEmpty else { state("Agent hors ligne : nom NDI non identifié"); return }
        var key = Data(); var i = token.startIndex
        while i < token.endIndex { let j = token.index(i, offsetBy: 2); guard let b = UInt8(token[i..<j], radix: 16) else { return }; key.append(b); i = j }
        let info = ProcessInfo.processInfo
        var d: [String: Any] = ["os": UIDevice.current.systemName + " " + UIDevice.current.systemVersion + " · " + UIDevice.current.model, "architecture": "arm64", "ram_total": info.physicalMemory,
            "camera_source": source, "camera_width": width, "camera_height": height, "camera_fps": fps, "camera_tally": tally, "camera_receivers": receivers, "camera_audio": mic, "camera_format": format, "thermal": info.thermalState.rawValue, "thermal_platform": "ios",
            "charging": UIDevice.current.batteryState == .charging || UIDevice.current.batteryState == .full]
        // getrusage accounts for user and system CPU time of the whole app process,
        // including native NDI threads. Normalize against available logical CPUs.
        let cores = max(1,info.activeProcessorCount)
        d["cpu_scope"] = "process"; d["cpu_cores"] = cores
        var usage = rusage()
        if getrusage(RUSAGE_SELF,&usage) == 0 {
            let cpu = Double(usage.ru_utime.tv_sec) + Double(usage.ru_utime.tv_usec)/1_000_000 + Double(usage.ru_stime.tv_sec) + Double(usage.ru_stime.tv_usec)/1_000_000
            let now = info.systemUptime
            if let last = previousCPU, let at = previousCPUAt, cpu >= last, now > at, cores == previousCores {
                let pct = min(100,max(0,100*(cpu-last)/(now-at)/Double(cores)))
                d["cpu_pct"] = pct
                event(String(format:"CPU application : %.1f %% (%d CPU logiques)",pct,cores))
            }
            previousCPU = cpu; previousCPUAt = now; previousCores = cores
        }
        if let used = Self.memoryUsed() { d["ram_used"] = used; d["ram_scope"] = "system_estimate"; event("RAM système estimée : \(used / 1_048_576) Mio") }
        d["traffic_scope"] = "interface"; d["interfaces"] = networkMetrics()
        if UIDevice.current.batteryLevel >= 0 { d["battery_pct"] = Double(UIDevice.current.batteryLevel) * 100 }
        if let values = try? FileManager.default.attributesOfFileSystem(forPath: NSHomeDirectory()), let total = values[.systemSize] as? NSNumber, let free = values[.systemFreeSize] as? NSNumber {
            d["disk_total"] = total; d["disk_free"] = free; d["disk_used"] = max(0, total.int64Value - free.int64Value)
        }
        let epoch = generation
        task = Task {
            defer { if epoch == generation { task = nil } }
            do {
                event((test ? "Test" : "Diagnostic") + " · émetteur=" + host + (test ? "" : " · source=\(source) · \(width)×\(height) \(String(format:"%.1f",fps)) FPS · \(format) · tally=\(tally)"))
                let endpoints = try await discover(server:server,token:token,ca:certificate,host:host,force:test)
                try Task.checkCancellation()
                guard epoch == generation else { return }
                if test { state("Test OK : nom/jeton validés, profil HTTPS authentifié"); return }
                var diagnostic = d
                diagnostic["scoreboard"] = Scoreboard.report()
                var payload: [String: Any] = ["host":host,"version":"mobile-0.3.6","timestamp":Int(Date().timeIntervalSince1970),"diagnostic":diagnostic]
                if let latency = latency { payload["latency_ms"] = latency }
                let body = try JSONSerialization.data(withJSONObject:payload)
                let signature = Self.sign(body,key:key)
                var last: Error?
                for kind in ["private","public"] {
                    guard let endpoint = endpoints[kind], !endpoint.isEmpty else { continue }
                    do {
                        try Task.checkCancellation()
                        event("Envoi HTTPS "+kind+" : "+endpoint)
                        let started = ProcessInfo.processInfo.systemUptime
                        _ = try await request(endpoint+"/api/emetteur/poll",ca:kind=="private" ? endpoints["ca"] ?? "" : "",body:body,signature:signature)
                        guard epoch == generation else { return }
                        latency = (ProcessInfo.processInfo.systemUptime-started)*1000
                        state("Agent connecté · HTTPS "+(kind=="private" ? "privé" : "public")+" · \(Int(latency ?? 0)) ms")
                        return
                    } catch {
                        try Task.checkCancellation()
                        if let failure = error as? AgentFailure, failure.code > 0 { throw error }
                        event("Échec HTTPS "+kind+" : "+Self.message(error)); last = error
                    }
                }
                throw last ?? AgentFailure(code:0,detail:"Aucune adresse HTTPS disponible")
            } catch { if epoch == generation && !Task.isCancelled { latency = nil; state("Agent hors ligne : "+Self.message(error)) } }
        }
    }
}
