import SwiftUI
import CoreMIDI
import AVFoundation
import UIKit
import AVKit
import CoreHaptics
import Darwin

final class CameraAppDelegate: NSObject, UIApplicationDelegate {
    static var mask: UIInterfaceOrientationMask = .all
    func application(_ application: UIApplication, supportedInterfaceOrientationsFor window: UIWindow?) -> UIInterfaceOrientationMask { Self.mask }
}
@main struct CameraApp: App {
    @UIApplicationDelegateAdaptor(CameraAppDelegate.self) private var appDelegate
    var body: some Scene { WindowGroup { CameraScreen() } }
}
enum CameraOrientation: Int, CaseIterable {
    case auto, portrait, landscape
    var title: String { switch self { case .auto: return "Auto"; case .portrait: return "Portrait"; case .landscape: return "Paysage" } }
    func capture(_ orientation: UIInterfaceOrientation) -> AVCaptureVideoOrientation {
        if self == .portrait { return .portrait }
        if self == .landscape { return orientation == .landscapeLeft ? .landscapeLeft : .landscapeRight }
        switch orientation { case .landscapeLeft: return .landscapeLeft; case .landscapeRight: return .landscapeRight; case .portraitUpsideDown: return .portraitUpsideDown; default: return .portrait }
    }
    func request() {
        let mask: UIInterfaceOrientationMask = self == .auto ? .all : self == .portrait ? .portrait : .landscape
        CameraAppDelegate.mask = mask
        for scene in UIApplication.shared.connectedScenes.compactMap({ $0 as? UIWindowScene }) where scene.activationState == .foregroundActive {
            scene.windows.first(where: { $0.isKeyWindow })?.rootViewController?.setNeedsUpdateOfSupportedInterfaceOrientations()
            if self != .auto { scene.requestGeometryUpdate(.iOS(interfaceOrientations: mask)) { error in print(error) } }
        }
    }
}
struct ImageCorrection: Equatable {
    var brightness: Double = 0, contrast: Double = 1, saturation: Double = 1, gamma: Double = 1
    var histogram = false
    mutating func preset(_ name: String) {
        switch name {
        case "Concert": brightness = -0.02; contrast = 1.07; saturation = 0.90; gamma = 1.05
        case "Mariage": brightness = 0; contrast = 0.95; saturation = 0.95; gamma = 1.05
        case "Extérieur": brightness = -0.03; contrast = 1.02; saturation = 1.05; gamma = 1
        case "Faible luminosité": brightness = 0.04; contrast = 0.93; saturation = 0.95; gamma = 1.2
        default: brightness = 0; contrast = 1; saturation = 1; gamma = 1
        }
    }
}
struct ImageHistogramView: View {
    let bins: [UInt32]
    var body: some View {
        GeometryReader { geo in
            Path { p in
                let maxBin = CGFloat(max(1, bins.max() ?? 1))
                let bar = geo.size.width / CGFloat(max(1,bins.count))
                for (i,n) in bins.enumerated() {
                    let h = geo.size.height * CGFloat(n) / maxBin
                    p.addRect(CGRect(x: CGFloat(i)*bar, y: geo.size.height-h, width: max(0,bar-0.3), height: h))
                }
            }.fill(.white.opacity(0.9))
        }.padding(6).background(.black.opacity(0.75), in: RoundedRectangle(cornerRadius: 8)).frame(width: 145,height: 72).allowsHitTesting(false)
    }
}
struct ProCapabilities {
    var focus = false, focusLock = false, exposure = false, exposureLock = false, wb = false, wbLock = false
    var minISO = 25.0, maxISO = 1600.0, minDuration = 0.0001, maxDuration = 0.04
    var minEV = 0.0, maxEV = 0.0, stabilization = false
}
struct ProSettings {
    var manualFocus = false, afLock = false, manualExposure = false, aeLock = false, manualWB = false, awbLock = false
    var focus = 0.5, iso = 100.0, shutter = 0.02, kelvin = 5600.0, ev = 0.0
    var stabilize = false
}
enum CameraTally: Int {
    case off, available, preview, program
    var text: String { switch self { case .off: return "ARRÊT"; case .available: return "DISPONIBLE"; case .preview: return "PRÉVISUALISATION"; case .program: return "À L’ANTENNE" } }
    var color: Color { switch self { case .off: return Color(white: 0.30); case .available: return Color(white: 0.65); case .preview: return .green; case .program: return .red } }
}

final class CameraEngine: NSObject, ObservableObject, AVCaptureVideoDataOutputSampleBufferDelegate, AVCaptureAudioDataOutputSampleBufferDelegate {
    override init() { super.init(); Scoreboard.restore() }
    let session = AVCaptureSession()
    private let queue = DispatchQueue(label: "soundlive.capture")
    private var sender: OpaquePointer?
    private var remoteStreamName = "SoundLive Camera"
    private var remoteMachineName = ""
    private var remoteStreamAudio = false
    private var videoOutput = AVCaptureVideoDataOutput()
    private var audioOutput = AVCaptureAudioDataOutput()
    private var micInput: AVCaptureDeviceInput?
    private var microphone = false
    private var fps = 25
    private var sensorFPS = 25
    private var sensorCadence = "Capteur automatique"
    private var cadence = FrameCadence()
    private var captureCount = 0, dropCount = 0, pacedCount = 0
    private var ocrMax = 0.0
    private var lastVideoUyvy = false
    @Published private(set) var performance = "Mesure en cours…"
    @Published private(set) var resourceText = "CPU app — · RAM système —"
    private var resourceAt: Double?
    private var resourceCPU: Double?
    private var resourceCores = 0
    // Independent of the NDI/OCR/agent lifecycle, sampled at most every 3 seconds.
    @MainActor func sampleResources() {
        let info = ProcessInfo.processInfo
        let now = info.systemUptime
        if let at = resourceAt, now - at < 3 { return }
        let cores = max(1,info.activeProcessorCount)
        var cpuText = "—", ramText = "—"
        var usage = rusage()
        if getrusage(RUSAGE_SELF,&usage) == 0 {
            let cpu = Double(usage.ru_utime.tv_sec) + Double(usage.ru_utime.tv_usec)/1_000_000 + Double(usage.ru_stime.tv_sec) + Double(usage.ru_stime.tv_usec)/1_000_000
            if let last = resourceCPU, let at = resourceAt, now > at, cpu >= last, cores == resourceCores {
                cpuText = String(format: "%.1f %%", locale: Locale(identifier: "fr_FR"), min(100,max(0,100*(cpu-last)/(now-at)/Double(cores))))
            }
            resourceCPU = cpu
        } else { resourceCPU = nil }
        resourceAt = now; resourceCores = cores
        if info.physicalMemory > 0, let used = MobileAgent.memoryUsed() {
            ramText = String(format: "%.1f %%", locale: Locale(identifier: "fr_FR"), 100*Double(used)/Double(info.physicalMemory))
        }
        resourceText = "CPU app "+cpuText+" · RAM système ≈ "+ramText
    }
    private func resetPerformance() {
        captureCount = 0; dropCount = 0; pacedCount = 0; ocrMax = 0
        statsStart = ProcessInfo.processInfo.systemUptime
    }
    private func publishPerformance() {
        let t = ProcessInfo.processInfo.systemUptime, elapsed = t - statsStart
        guard elapsed >= 1, let s = sender else { return }
        var values = [Int64](repeating: 0, count: 8)
        guard values.withUnsafeMutableBufferPointer({ sl_queued_stats(s, $0.baseAddress, 8) }) != 0 else { return }
        let measured = Double(values[0]) / elapsed
        let average = values[1] > 0 ? Double(values[2]) / 1e6 / Double(values[1]) : 0
        let waiting = values[7] >= 200 ? " · SDK en attente \(values[7]) ms" : ""
        let text = String(format: "Capture %.1f · NDI %.1f FPS\nPerdues %.1f · Limite %.1f FPS · Envoi %.1f / %.1f ms · OCR max %.1f ms",
                          Double(captureCount)/elapsed, measured, Double(dropCount)/elapsed, Double(pacedCount)/elapsed,
                          average, Double(values[3])/1e6, ocrMax*1000)
            + "\nImages remplacées : \(values[4])" + waiting + "\n" + sensorCadence + " → NDI \(fps) FPS"
        let width = Int(values[5]), height = Int(values[6]), uyvy = lastVideoUyvy
        resetPerformance()
        DispatchQueue.main.async {
            guard self.live else { return }
            if width > 0 && height > 0 {
                self.actualWidth = width; self.actualHeight = height; self.actualFormat = uyvy ? "UYVY" : "BGRA"
            }
            self.actualFPS = measured; self.performance = text
        }
    }
    private var statsStart = ProcessInfo.processInfo.systemUptime
    @Published private(set) var actualWidth = 0
    @Published private(set) var actualHeight = 0
    @Published private(set) var actualFPS = 0.0
    @Published private(set) var actualFormat = "—"
    @Published private(set) var supportedRates: [Int] = [25,30]
    @Published private(set) var lenses: [String] = ["wide"]
    @Published private(set) var supports4K = false
    private var device: AVCaptureDevice?
    private var captureOrientation: AVCaptureVideoOrientation = .portrait
    private var activePro = ProSettings()
    private var imageCorrection = ImageCorrection(histogram: UserDefaults.standard.bool(forKey: "imageHistogram"))
    @Published private(set) var gridEnabled = UserDefaults.standard.bool(forKey: "gridEnabled")
    @Published private(set) var histogramEnabled = UserDefaults.standard.bool(forKey: "imageHistogram")
    @Published private(set) var histBins: [UInt32] = []
    private var previewHistogramAt: TimeInterval = 0
    // Main-thread state shared by SwiftUI controls and VISCA. Only the image-processing
    // copy is touched on the capture queue; no stored SwiftUI view snapshot is needed.
    func setGridEnabled(_ enabled: Bool) {
        gridEnabled = enabled
        UserDefaults.standard.set(enabled, forKey: "gridEnabled")
    }
    func setHistogramEnabled(_ enabled: Bool) {
        guard histogramEnabled != enabled else { return }
        histogramEnabled = enabled
        UserDefaults.standard.set(enabled, forKey: "imageHistogram")
        histBins = []
        queue.async {
            self.imageCorrection.histogram = enabled
            self.previewHistogramAt = 0
            self.applyImageOnQueue()
        }
    }
    private var overlayFlags: UInt8 {
        (gridEnabled ? UInt8(1) : 0) | (histogramEnabled ? UInt8(2) : 0)
    }
    @Published private(set) var capabilities = ProCapabilities()
    @Published private(set) var zoom: CGFloat = 1
    @Published private(set) var tally: CameraTally = .off
    @Published private(set) var videoAspect: CGFloat = 9.0 / 16.0
    private var ready = false
    @Published var live = false
    @Published private(set) var sourceName = ""
    @Published private(set) var receivers = 0
    @Published private(set) var audioActive = false
    @Published private(set) var audioPeaks: [Float] = [0,0]
    private var peakWindow: [Float] = [0,0]
    private var peakAt: TimeInterval = 0
    @Published var status = "Hors diffusion"
    private var visca: IOSViscaServer?
    private var focusToken = 0
    private var zoomToken = 0
    @Published private(set) var viscaActive = false
    @Published private(set) var remotePro = ProSettings()
    // These callbacks are installed and accessed only on the main thread.
    var readCameraOptions: (() -> [UInt8])?
    var readScreenState: (() -> UInt8)?
    var setScreenBlanked: ((Bool) -> Bool)?
    private func screenCommand(_ type: UInt16, _ p: [UInt8]) -> [UInt8] {
        let error: [UInt8] = [0x90,0x61,0x41,0xff]
        guard p.count >= 5, p.first == 0x81, p.last == 0xff else { return error }
        return DispatchQueue.main.sync {
            guard self.viscaActive else { return error }
            if type == 0x0110 && p[1] == 9 && p.count == 5, let state = self.readScreenState?() { return [0x90,0x50,state,0xff] }
            if type == 0x0100 && p[1] == 1 && p.count == 6 && p[4] <= 1, self.setScreenBlanked?(p[4] == 1) == true { return [0x90,0x51,0xff] }
            return error
        }
    }
    var readAgentState: (() -> UInt8)?
    private var liveStarted: TimeInterval = 0
    var applyCameraOption: ((Int, Int, Int) -> Bool)?
    private func cameraOptionsCommand(_ type: UInt16, _ p: [UInt8]) -> [UInt8] {
        let error: [UInt8] = [0x90,0x61,0x41,0xff]
        guard p.count >= 5, p.first == 0x81, p.last == 0xff else { return error }
        return DispatchQueue.main.sync {
            guard self.viscaActive else { return error }
            if type == 0x0110 && p[1] == 9 && p.count == 6 && p[4] == 7 { return [0x90,0x50,self.overlayFlags,0xff] }
            if type == 0x0110 && p[1] == 9 && p.count == 5,
               let values = self.readCameraOptions?(), values.count == 11 {
                return [0x90,0x50,1] + values + [0xff]
            }
            if type == 0x0100 && p[1] == 1 && (p.count == 7 || p.count == 8) {
                let id = Int(p[4])
                guard (1...7).contains(id), (id == 3) == (p.count == 8) else { return error }
                if self.applyCameraOption?(id, Int(p[5]), p.count == 8 ? Int(p[6]) : -1) == true {
                    return [0x90,0x51,0xff]
                }
            }
            return error
        }
    }
    func startVisca(_ controller: String) {
        queue.async {
            guard self.visca == nil else { return }
            do {
                self.visca = try IOSViscaServer(controller: controller) { [weak self] type, p in
                    guard let self = self else { return [0x90,0x61,0x41,0xff] }
                    if type == 0x0110 && p == [0x81,0x09,0x7e,0x62,0xff] {
                        return DispatchQueue.main.sync {
                            guard self.viscaActive else { return [0x90,0x61,0x41,0xff] }
                            let battery = UIDevice.current.batteryLevel
                            let state = ProcessInfo.processInfo.thermalState
                            let values: [Int32] = [Int32(clamping: self.receivers), battery < 0 ? -1 : Int32((battery*100).rounded()), 2, Int32(state.rawValue), self.live ? Int32(clamping: Int(max(0, ProcessInfo.processInfo.systemUptime-self.liveStarted))) : 0]
                            var out: [UInt8] = [0x90,0x50,1]
                            for value in values { let n = UInt32(bitPattern:value); for shift in stride(from:28,through:0,by:-4) { out.append(UInt8((n >> shift) & 15)) } }
                            return out + [0xff]
                        }
                    }
                    if type == 0x0110 && p == [0x81,0x09,0x7e,0x5c,0xff] {
                        return DispatchQueue.main.sync {
                            guard self.viscaActive, let state = self.readAgentState?() else { return [0x90,0x61,0x41,0xff] }
                            return [0x90,0x50,state,0xff]
                        }
                    }
                    if p.count >= 5 && p[2] == 0x7e && (p[3] == 0x5d || p[3] == 0x5e || p[3] == 0x5f || p[3] == 0x60 || p[3] == 0x61 || p[3] == 0x63) { return Scoreboard.command(type,p) }
                    if p.count >= 5 && p[2] == 0x7e && p[3] == 0x64 { return self.screenCommand(type,p) }
                    if p.count >= 5 && p[2] == 0x7e && p[3] == 0x59 { return self.cameraOptionsCommand(type,p) }
                    return self.queue.sync { self.viscaCommand(type,p) }
                }
                DispatchQueue.main.async { self.viscaActive = true }
                self.report("VISCA actif · UDP 52381")
            } catch { self.report("VISCA : " + error.localizedDescription) }
        }
    }
    func stopVisca() {
        queue.async {
            self.visca = nil; self.zoomToken += 1; self.focusToken += 1
            if let d = self.device, (try? d.lockForConfiguration()) != nil { d.cancelVideoZoomRamp(); d.unlockForConfiguration() }
            DispatchQueue.main.async { self.viscaActive = false }
        }
    }
    private func viscaZoom(_ d: AVCaptureDevice, _ value: CGFloat) -> Bool {
        do {
            try d.lockForConfiguration(); defer { d.unlockForConfiguration() }
            d.cancelVideoZoomRamp()
            let z = min(d.maxAvailableVideoZoomFactor,max(d.minAvailableVideoZoomFactor,value))
            d.videoZoomFactor = z
            DispatchQueue.main.async { self.zoom = z }
            return true
        } catch { return false }
    }
    private func zoomRamp(_ d: AVCaptureDevice, _ v: Int) -> Bool {
        zoomToken += 1; let token = zoomToken
        do {
            try d.lockForConfiguration(); defer { d.unlockForConfiguration() }
            d.cancelVideoZoomRamp()
            if v == 0 { let z = d.videoZoomFactor; DispatchQueue.main.async { self.zoom = z }; return true }
            let inward = v == 2 || (0x20...0x27).contains(v)
            // Match Android's exponential zoom progression (one step every 80 ms).
            // AVCaptureDevice ramp rate is expressed in zoom doublings per second.
            let level = v < 16 ? 3 : (v & 7)
            let speed = Float((0.005 + 0.009 * Double(level)) / (0.080 * log(2.0)))
            d.ramp(toVideoZoomFactor: inward ? d.maxAvailableVideoZoomFactor : d.minAvailableVideoZoomFactor, withRate: speed)
            queue.asyncAfter(deadline: .now()+1.5) { [weak self, weak d] in
                guard let self = self, let d = d, self.zoomToken == token, self.device === d else { return }
                if (try? d.lockForConfiguration()) != nil { d.cancelVideoZoomRamp(); d.unlockForConfiguration() }
                let z = d.videoZoomFactor; DispatchQueue.main.async { self.zoom = z }
            }
            return true
        } catch { return false }
    }
    private func focusState(_ d: AVCaptureDevice) -> UInt8 {
        if d.isAdjustingFocus && activePro.afLock { return 4 }
        if activePro.manualFocus && d.focusMode == .locked { return 3 }
        if activePro.afLock && d.focusMode == .locked { return 1 }
        if d.focusMode == .continuousAutoFocus { return 2 }
        return 0
    }
    private func publishRemotePro() {
        let p = activePro
        DispatchQueue.main.async { self.remotePro = p }
    }
    private func remoteFocus(_ d: AVCaptureDevice, _ mode: Int) -> Bool {
        focusToken += 1; let token = focusToken
        do {
            try d.lockForConfiguration(); defer { d.unlockForConfiguration() }
            if mode == 2 {
                guard d.isFocusModeSupported(.continuousAutoFocus) else { return false }
                activePro.manualFocus = false; activePro.afLock = false; d.focusMode = .continuousAutoFocus
            } else if mode == 1 {
                guard d.isFocusModeSupported(.autoFocus), d.isFocusModeSupported(.locked) else { return false }
                activePro.manualFocus = false; activePro.afLock = true
                if d.isFocusPointOfInterestSupported { d.focusPointOfInterest = CGPoint(x:0.5,y:0.5) }
                d.focusMode = .autoFocus
                // Wait for the one-shot autofocus to settle, then lock the lens.
                finishFocus(d,token,0)
            } else {
                guard d.isLockingFocusWithCustomLensPositionSupported, d.isFocusModeSupported(.locked) else { return false }
                let delta: Float = mode == 4 ? -0.025 : mode == 5 ? 0.025 : 0
                let pos = min(1,max(0,d.lensPosition+delta))
                d.setFocusModeLocked(lensPosition: pos,completionHandler:nil)
                activePro.manualFocus = true; activePro.afLock = false; activePro.focus = Double(pos)
            }
            publishRemotePro(); return true
        } catch { return false }
    }
    private func finishFocus(_ d: AVCaptureDevice,_ token: Int,_ attempt: Int) {
        queue.asyncAfter(deadline:.now()+0.15) { [weak self, weak d] in
            guard let self = self, let d = d, self.device === d, self.focusToken == token else { return }
            if d.isAdjustingFocus || attempt < 2 {
                if attempt < 20 { self.finishFocus(d,token,attempt+1) }
                else { self.activePro.afLock = false; self.publishRemotePro() }
                return
            }
            do { try d.lockForConfiguration(); d.focusMode = .locked; d.unlockForConfiguration(); self.publishRemotePro() }
            catch { self.activePro.afLock = false; self.publishRemotePro() }
        }
    }
    private func imageRows(_ d: AVCaptureDevice,_ group: Int) -> [[Int]]? {
        func range(_ id:Int,_ lo:Int,_ hi:Int,_ v:Int)->[Int] { [id,lo,hi,min(hi,max(lo,v)),-1] }
        func choice(_ id:Int,_ mask:Int,_ v:Int)->[Int] { [id,0,30,v,mask] }
        switch group {
        case 1:
            var rows:[[Int]] = []
            if d.isExposureModeSupported(.custom) && d.isExposureModeSupported(.continuousAutoExposure) {
                let lo = Int(ceil(CMTimeGetSeconds(d.activeFormat.minExposureDuration)*1e9))
                let hi = Int(floor(min(1/Double(max(1,sensorFPS)),CMTimeGetSeconds(d.activeFormat.maxExposureDuration))*1e9))
                let isoLo = Int(ceil(d.activeFormat.minISO)), isoHi = Int(floor(d.activeFormat.maxISO))
                if hi >= lo && lo > 0 && isoHi >= isoLo {
                    rows += [choice(1,3,activePro.manualExposure ? 1:0),range(2,isoLo,isoHi,Int(d.iso.rounded())),range(3,lo,hi,Int((CMTimeGetSeconds(d.exposureDuration)*1e9).rounded()))]
                }
            }
            if d.isExposureModeSupported(.locked) && d.isExposureModeSupported(.continuousAutoExposure) { rows.append(choice(4,3,activePro.aeLock ? 1:0)) }
            let low = Int(ceil(d.minExposureTargetBias*10)), high = Int(floor(d.maxExposureTargetBias*10))
            if high > low { rows += [range(5,low,high,Int((d.exposureTargetBias*10).rounded())),range(12,0,10000,100)] }
            return rows
        case 2:
            var rows:[[Int]] = []
            if d.isWhiteBalanceModeSupported(.continuousAutoWhiteBalance) {
                var mask = 2
                if d.isLockingWhiteBalanceWithCustomDeviceGainsSupported && d.isWhiteBalanceModeSupported(.locked) { mask = 0x1fe }
                let temperatures: [Int: Double] = [2:2800,3:4000,4:3200,5:5600,6:6500,7:3500,8:7500]
                let nearest: Int = temperatures.min(by: { abs($0.value - activePro.kelvin) < abs($1.value - activePro.kelvin) })?.key ?? 5
                let current: Int = activePro.manualWB ? nearest : 1
                rows.append(choice(6,mask,(mask & (1<<current)) != 0 ? current:1))
            }
            if d.isWhiteBalanceModeSupported(.locked) && d.isWhiteBalanceModeSupported(.continuousAutoWhiteBalance) { rows.append(choice(7,3,activePro.awbLock ? 1:0)) }
            return rows
        case 3:
            return videoOutput.connection(with:.video)?.isVideoStabilizationSupported == true ? [choice(11,3,activePro.stabilize ? 1:0)]:[]
        default: return nil
        }
    }
    private func setImageRows(_ d:AVCaptureDevice,_ group:Int,_ pairs:[[Int]]) -> Bool {
        guard let rows=imageRows(d,group) else {return false}
        var next=activePro, seen=Set<Int>()
        for pair in pairs {
            let id=pair[0],v=pair[1]
            guard id != 12,seen.insert(id).inserted,let row=rows.first(where:{$0[0]==id}),v>=row[1],v<=row[2],row[4] == -1 || (v<=30 && row[4] & (1<<v) != 0) else{return false}
            switch id {
            case 1: next.manualExposure=v==1
            case 2: next.iso=Double(v)
            case 3: next.shutter=Double(v)/1e9
            case 4: next.aeLock=v==1
            case 5: next.ev=Double(v)/10
            case 6: next.manualWB=v != 1; if let k=[2:2800.0,3:4000,4:3200,5:5600,6:6500,7:3500,8:7500][v] {next.kelvin=k}
            case 7: next.awbLock=v==1
            case 11: next.stabilize=v==1
            default:return false
            }
        }
        if next.manualExposure {next.aeLock=false}
        if next.manualWB {next.awbLock=false}
        // Apply only the selected group; do not restart autofocus when adjusting exposure.
        do {
            try d.lockForConfiguration(); defer {d.unlockForConfiguration()}
            if group==1 {
                if next.manualExposure {
                    let lo=CMTimeGetSeconds(d.activeFormat.minExposureDuration),hi=max(lo,min(1/Double(max(1,sensorFPS)),CMTimeGetSeconds(d.activeFormat.maxExposureDuration)))
                    d.setExposureModeCustom(duration:CMTime(seconds:min(hi,max(lo,next.shutter)),preferredTimescale:1000000000),iso:min(d.activeFormat.maxISO,max(d.activeFormat.minISO,Float(next.iso))),completionHandler:nil)
                } else if next.aeLock {d.exposureMode = .locked}
                else if d.isExposureModeSupported(.continuousAutoExposure) {d.exposureMode = .continuousAutoExposure;d.setExposureTargetBias(min(d.maxExposureTargetBias,max(d.minExposureTargetBias,Float(next.ev))),completionHandler:nil)}
            } else if group==2 {
                if next.manualWB {
                    let raw=d.deviceWhiteBalanceGains(for:AVCaptureDevice.WhiteBalanceTemperatureAndTintValues(temperature:Float(next.kelvin),tint:0)),limit=d.maxWhiteBalanceGain
                    d.setWhiteBalanceModeLocked(with:AVCaptureDevice.WhiteBalanceGains(redGain:min(limit,max(1,raw.redGain)),greenGain:min(limit,max(1,raw.greenGain)),blueGain:min(limit,max(1,raw.blueGain))),completionHandler:nil)
                } else if next.awbLock {d.whiteBalanceMode = .locked}
                else if d.isWhiteBalanceModeSupported(.continuousAutoWhiteBalance) {d.whiteBalanceMode = .continuousAutoWhiteBalance}
            } else if group==3,let c=videoOutput.connection(with:.video),c.isVideoStabilizationSupported {c.preferredVideoStabilizationMode=next.stabilize ? .standard:.off}
            activePro=next;publishRemotePro();return true
        } catch {return false}
    }
    private func viscaCommand(_ type: UInt16,_ p: [UInt8]) -> [UInt8] {
        let error: [UInt8] = [0x90,0x61,0x41,0xff], ok: [UInt8] = [0x90,0x51,0xff]
        guard p.count >= 5,p.first == 0x81,p.last == 0xff else { return error }
        let a = p[2], b = p[3]
        if type == 0x0110 && p[1] == 9 && a == 0x7e && b == 0x56 && p.count == 5 {
            return [0x90,0x50,sender == nil ? 0 : 1,0xff]
        }
        if type == 0x0110 && p[1] == 9 && a == 0x7e && b == 0x58 && p.count == 5 {
            let actual = sender.flatMap { sl_queued_name($0) }.map { String(cString: $0) } ?? remoteStreamName
            let name = actual.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !name.isEmpty && name.utf8.count <= 112 else { return error }
            return [0x90,0x50] + Array(name.utf8) + [0xff]
        }
        if type == 0x0100 && p[1] == 1 && a == 0x7e && b == 0x56 && p.count == 6 {
            guard p[4] <= 1 else { return error }
            let success: Bool
            if p[4] == 1 {
                success = startOnQueue(name: remoteStreamName, machineName: remoteMachineName, audio: remoteStreamAudio)
            } else {
                stopOnQueue()
                success = true
            }
            return success ? ok : error
        }
        if type == 0x0100 && p[1] == 1 && a == 0x7e && b == 0x57 && p.count >= 6 && p.count <= 69 {
            guard sender == nil, let raw = String(bytes: p[4..<(p.count-1)], encoding: .utf8) else { return error }
            let clean = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !clean.isEmpty && clean.utf8.count <= 64 else { return error }
            remoteStreamName = clean
            UserDefaults.standard.set(clean, forKey: "ndiCameraName")
            return ok
        }
        guard ready, let d = device else { return error }
        func nibbles(_ v: Int,_ count: Int) -> [UInt8] { (0..<count).map { UInt8((v >> (4*(count-1-$0))) & 15) } }
        let prefs = UserDefaults.standard
        func key(_ slot: Int) -> String { "visca.zoom.\(slot)" }
        let presetCaps: UInt8 = d.isLockingFocusWithCustomLensPositionSupported && d.isFocusModeSupported(.locked) ? 6 : 2
        if a == 0x7e && b == 0x65 {
            if type == 0x0110 && p[1] == 9 && p.count == 6 && p[4] < 12 {
                let k = key(Int(p[4]))
                let mask = (prefs.dictionary(forKey:k)?["mask"] as? NSNumber)?.uint8Value ?? (prefs.object(forKey:k) == nil ? 0 : 2)
                let version: UInt8 = prefs.dictionary(forKey:k) != nil ? 3 : (prefs.object(forKey:k) == nil ? 0 : 1)
                return [0x90,0x50,presetCaps,mask,0,version,0xff]
            }
            if type == 0x0100 && p[1] == 1 && p.count == 8 && p[4] < 12 && p[6] == 0 {
                let mask = p[5]
                guard mask != 0, (mask & ~presetCaps) == 0 else { return error }
                let data: [String: Any] = ["mask":Int(mask),"zoom":Double(d.videoZoomFactor),"focus":Double(d.lensPosition)]
                prefs.set(data,forKey:key(Int(p[4]))); return ok
            }
            return error
        }
        if type == 0x0110 && p[1] == 9 {
            if a == 0x7e && b == 0x5b && p.count == 5 {
                let mode = activePro.manualFocus && d.focusMode == .locked ? "MANUAL" : activePro.afLock && d.focusMode == .locked ? "AF_LOCK" : d.focusMode == .continuousAutoFocus ? "AF_CONTINUOUS" : d.focusMode == .autoFocus ? "AF_AUTO" : "LOCKED"
                let values = String(format: "OPTICS zoom=%.3f target=NA min=%.3f max=%.3f focus=%.4f focus_target=NA unit=normalized mode=%@ af=%@", locale: Locale(identifier: "en_US_POSIX"), Double(d.videoZoomFactor), Double(d.minAvailableVideoZoomFactor), Double(d.maxAvailableVideoZoomFactor), Double(d.lensPosition), mode, d.isAdjustingFocus ? "ADJUSTING" : "NOT_ADJUSTING")
                return [0x90,0x50] + Array(values.utf8) + [0xff]
            }
            if a == 4 && b == 0x47 && p.count == 5 {
                let range = d.maxAvailableVideoZoomFactor-d.minAvailableVideoZoomFactor
                let z = range > 0 ? Int(((d.videoZoomFactor-d.minAvailableVideoZoomFactor)/range*16384).rounded()) : 0
                return [0x90,0x50]+nibbles(max(0,min(16384,z)),4)+[0xff]
            }
            if a == 0x7e && b == 0x51 {
                // Older PTZ clients still receive the original 8-bit response.
                let count = p.count == 5 ? 8 : (p.count == 6 && p[4] == 12 ? 12 : 0)
                guard count > 0 else { return error }
                let mask = (0..<count).reduce(0) { $0 | (prefs.object(forKey:key($1)) == nil ? 0 : (1 << $1)) }
                return [0x90,0x50]+nibbles(mask,count/4)+[0xff]
            }
            if a == 0x7e && b == 0x54 && p.count == 5 {
                guard let sender = sender else { return [0x90,0x50,0,0xff] }
                let bits = sl_queued_tally(sender)
                let state: UInt8 = (bits & 2) != 0 ? 3 : (bits & 1) != 0 ? 2 : 1
                return [0x90,0x50,state,0xff]
            }
            if a == 0x7e && b == 0x52 && p.count == 5 { return [0x90,0x50,focusState(d),0xff] }
            if a == 0x7e && b == 0x53 && p.count == 6 {
                let rows = imageRows(d,Int(p[4])); guard let rows = rows else { return error }
                var answer: [UInt8] = [0x90,0x50,1,UInt8(rows.count)]
                for row in rows { answer.append(UInt8(row[0])); for v in row.dropFirst() { answer += nibbles(v,8) } }
                return answer+[0xff]
            }
            return error
        }
        guard type == 0x0100 && p[1] == 1 else { return error }
        if a == 4 && b == 7 && p.count == 6 {
            let v = Int(p[4]); guard v == 0 || v == 2 || v == 3 || (0x20...0x27).contains(v) || (0x30...0x37).contains(v) else { return error }
            return zoomRamp(d,v) ? ok : error
        }
        if a == 4 && b == 0x47 && p.count == 9 && p[4..<8].allSatisfy({$0<16}) {
            let z = p[4..<8].reduce(0){($0<<4)|Int($1)}; guard z<=16384 else { return error }
            zoomToken += 1
            return viscaZoom(d,d.minAvailableVideoZoomFactor+(d.maxAvailableVideoZoomFactor-d.minAvailableVideoZoomFactor)*CGFloat(z)/16384) ? ok : error
        }
        if a == 4 && b == 0x3f && p.count == 7 && p[5] < 128 {
            let k = key(Int(p[5]))
            switch p[4] {
            case 0: prefs.removeObject(forKey:k); return ok
            case 1: prefs.set(Double(d.videoZoomFactor),forKey:k); return ok
            case 2:
                if let data = prefs.dictionary(forKey:k), let mask = (data["mask"] as? NSNumber)?.uint8Value {
                    guard mask != 0, (mask & ~presetCaps) == 0 else { return error }
                    if (mask & 2) != 0 {
                        guard let z = data["zoom"] as? NSNumber, z.doubleValue.isFinite else { return error }
                        zoomToken += 1; if !viscaZoom(d,CGFloat(z.doubleValue)) { return error }
                    }
                    if (mask & 4) != 0 {
                        guard let value = data["focus"] as? NSNumber, value.floatValue.isFinite else { return error }
                        do {
                            try d.lockForConfiguration(); defer { d.unlockForConfiguration() }
                            focusToken += 1
                            let pos = min(1,max(0,value.floatValue))
                            d.setFocusModeLocked(lensPosition:pos,completionHandler:nil)
                            activePro.manualFocus = true; activePro.afLock = false; activePro.focus = Double(pos)
                            publishRemotePro()
                        } catch { return [0x90,0x61,0x41,0xff] }
                    }
                    return ok
                }
                guard let z = prefs.object(forKey:k) as? NSNumber else { return error }
                zoomToken += 1; return viscaZoom(d,CGFloat(z.doubleValue)) ? ok : error
            default: return error
            }
        }
        if a == 4 && b == 0x38 && p.count == 6 && (p[4] == 2 || p[4] == 3) { return remoteFocus(d,Int(p[4])) ? ok : error }
        if a == 4 && b == 0x18 && p.count == 6 && p[4] == 1 { return remoteFocus(d,1) ? ok : error }
        if a == 4 && b == 8 && p.count == 6 && (p[4] == 2 || p[4] == 3) { return remoteFocus(d,p[4] == 3 ? 4 : 5) ? ok : error }
        // Fixed camera: accept only the pan/tilt STOP command, never claim motor movement.
        if a == 6 && b == 1 && p.count == 9 && p[6] == 3 && p[7] == 3 { return ok }
        if a == 0x7e && b == 0x53 && p.count >= 7 {
            let count = Int(p[5]); guard count > 0,count <= 12,p.count == 7+count*9 else { return error }
            var pairs: [[Int]] = []
            for i in 0..<count {
                let at = 6+i*9, digits = p[(at+1)..<(at+9)]
                guard digits.allSatisfy({$0<16}) else { return error }
                let value = Int(Int32(bitPattern:digits.reduce(UInt32(0)){($0<<4)|UInt32($1)}))
                pairs.append([Int(p[at]),value])
            }
            return setImageRows(d,Int(p[4]),pairs) ? ok : error
        }
        return error
    }
    private func report(_ s: String) { DispatchQueue.main.async { self.status = s } }
    // Call while the device is locked, and only for a supported duration.
    private func setFixedSensorRate(_ d: AVCaptureDevice, _ rate: Int) {
        let duration = CMTime(value: 1, timescale: Int32(rate))
        // Set the upper duration first when slowing the sensor down.
        if d.activeVideoMaxFrameDuration.isValid && CMTimeCompare(duration, d.activeVideoMaxFrameDuration) > 0 {
            d.activeVideoMaxFrameDuration = duration
            d.activeVideoMinFrameDuration = duration
        } else {
            d.activeVideoMinFrameDuration = duration
            d.activeVideoMaxFrameDuration = duration
        }
    }
    private func restoreSensorRate() {
        guard ready, let d = device,
              d.activeFormat.videoSupportedFrameRateRanges.contains(where: {
                  $0.minFrameRate <= Double(sensorFPS) && $0.maxFrameRate >= Double(sensorFPS)
              }) else { return }
        let duration = CMTime(value: 1, timescale: Int32(sensorFPS))
        guard CMTimeCompare(d.activeVideoMinFrameDuration,duration) != 0 ||
              CMTimeCompare(d.activeVideoMaxFrameDuration,duration) != 0 else { return }
        do {
            try d.lockForConfiguration()
            defer { d.unlockForConfiguration() }
            setFixedSensorRate(d,sensorFPS)
        } catch { sensorCadence = "Capteur automatique" }
    }
    func configure(front: Bool, resolution: Int, rate: Int, fastYuv: Bool, lens: String) {
        AVCaptureDevice.requestAccess(for: .video) { granted in
            guard granted else { self.report("Autorisation caméra refusée"); return }
            self.queue.async {
                self.ready = false
                self.session.beginConfiguration()
                for input in self.session.inputs where input !== self.micInput { self.session.removeInput(input) }
                if self.session.outputs.contains(self.videoOutput) { self.session.removeOutput(self.videoOutput) }
                let position: AVCaptureDevice.Position = front ? .front : .back
                let available = AVCaptureDevice.DiscoverySession(deviceTypes: [.builtInWideAngleCamera, .builtInUltraWideCamera, .builtInTelephotoCamera], mediaType: .video, position: position).devices
                let kind: AVCaptureDevice.DeviceType = lens == "ultra" ? .builtInUltraWideCamera : lens == "tele" ? .builtInTelephotoCamera : .builtInWideAngleCamera
                guard let device = available.first(where: { $0.deviceType == kind }) ?? AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: position),
                      let input = try? AVCaptureDeviceInput(device: device),
                      self.session.canAddInput(input) else {
                    self.session.commitConfiguration(); self.report("Caméra indisponible"); return
                }
                self.session.addInput(input)
                let preset: AVCaptureSession.Preset = resolution == 2160 ? .hd4K3840x2160 : resolution == 1080 ? .hd1920x1080 : .hd1280x720
                let can4K = self.session.canSetSessionPreset(.hd4K3840x2160)
                if self.session.canSetSessionPreset(preset) { self.session.sessionPreset = preset }
                else if self.session.canSetSessionPreset(.hd1920x1080) { self.session.sessionPreset = .hd1920x1080 }
                else if self.session.canSetSessionPreset(.hd1280x720) { self.session.sessionPreset = .hd1280x720 }
                DispatchQueue.main.async {
                    self.supports4K = can4K
                    self.lenses = available.map { $0.deviceType == .builtInUltraWideCamera ? "ultra" : $0.deviceType == .builtInTelephotoCamera ? "tele" : "wide" }
                }
                self.videoOutput.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
                self.videoOutput.alwaysDiscardsLateVideoFrames = true
                self.videoOutput.setSampleBufferDelegate(self, queue: self.queue)
                guard self.session.canAddOutput(self.videoOutput) else {
                    self.session.commitConfiguration(); self.report("Sortie vidéo indisponible"); return
                }
                self.session.addOutput(self.videoOutput)
                if fastYuv && self.videoOutput.availableVideoPixelFormatTypes.contains(kCVPixelFormatType_422YpCbCr8) { self.videoOutput.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_422YpCbCr8] }
                if let c = self.videoOutput.connection(with: .video), c.isVideoOrientationSupported {
                    c.videoOrientation = self.captureOrientation
                    if c.isVideoMirroringSupported { c.automaticallyAdjustsVideoMirroring = false; c.isVideoMirrored = false }
                }
                self.focusToken += 1; self.zoomToken += 1
                self.device = device
                self.fps = rate
                self.sensorFPS = rate
                self.sensorCadence = "Capteur automatique"
                self.cadence.reset()
                self.session.commitConfiguration()
                do {
                    try device.lockForConfiguration()
                    defer { device.unlockForConfiguration() }
                    let rates = [25,30,50,60].filter { r in device.activeFormat.videoSupportedFrameRateRanges.contains { $0.minFrameRate <= Double(r) && $0.maxFrameRate >= Double(r) } }
                    // If the lens does not offer a fixed 25 FPS, retain a supported
                    // faster sensor mode but keep the requested NDI rate at 25.
                    let actual = rates.contains(rate) ? rate :
                        (rate == 25 ? (rates.first(where: { $0 >= 25 }) ?? rates.last ?? rate) :
                            (rates.filter { $0 <= rate }.max() ?? rates.first ?? rate))
                    if !rates.isEmpty {
                        self.setFixedSensorRate(device,actual)
                        self.sensorCadence = "Capteur demandé \(actual) FPS"
                    }
                    self.sensorFPS = actual
                    self.fps = rate == 25 && actual >= 25 ? 25 : actual
                    // The picker advertises output rates: 25 is also valid when
                    // the sensor is faster, and FrameCadence selects images.
                    let outputRates = Array(Set(rates + (rates.contains(where: { $0 >= 25 }) ? [25] : []))).sorted()
                    DispatchQueue.main.async { self.supportedRates = outputRates.isEmpty ? [rate] : outputRates }
                } catch { self.report("Cadence caméra non garantie") }
                if !self.session.isRunning { self.session.startRunning() }
                self.ready = true
                self.restoreSensorRate()
                self.publishCapabilities(device)
                self.applyProOnQueue(self.activePro)
                self.publishAspect()
            }
        }
    }
    func updateRemoteIdentity(name: String, machineName: String, audio: Bool) {
        queue.async {
            self.remoteStreamName = name.trimmingCharacters(in: .whitespacesAndNewlines)
            self.remoteMachineName = machineName
            self.remoteStreamAudio = audio
            UserDefaults.standard.set(self.remoteStreamName, forKey: "ndiCameraName")
        }
    }
    private func startOnQueue(name: String, machineName: String, audio: Bool) -> Bool {
        let clean = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else { report("Nom requis"); return false }
        if sender != nil { return true }
        guard ready else { report("Caméra non prête"); return false }
        let configDir: URL
        do {
            configDir = try FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true).appendingPathComponent("NDI", isDirectory: true)
            try FileManager.default.createDirectory(at: configDir, withIntermediateDirectories: true)
            let config = try JSONSerialization.data(withJSONObject: ["ndi": ["machinename": machineName]])
            try config.write(to: configDir.appendingPathComponent("ndi-config.v1.json"), options: .atomic)
        } catch { report("Configuration NDI : " + error.localizedDescription); return false }
        sender = clean.withCString { n in configDir.path.withCString { d in sl_queued_open(n, d) } }
        guard sender != nil else { report("Initialisation NDI impossible"); return false }
        applyImageOnQueue()
        resetPerformance(); cadence.reset(); lastVideoUyvy = false
        DispatchQueue.main.async { self.performance = "Mesure en cours…"; self.actualWidth = 0; self.actualHeight = 0; self.actualFPS = 0; self.actualFormat = "—" }
        let actual = sender.flatMap { sl_queued_name($0) }.map { String(cString: $0) } ?? ""
        DispatchQueue.main.async { self.sourceName = actual; self.liveStarted = ProcessInfo.processInfo.systemUptime; self.live = true; self.tally = .available; self.status = "Source NDI active" }
        setMicrophone(audio)
        return true
    }
    private func stopOnQueue() {
        removeMic()
        if let s = sender { sl_queued_close(s) }
        sender = nil
        DispatchQueue.main.async { self.live = false; self.liveStarted = 0; self.sourceName = ""; self.receivers = 0; self.histBins = []; self.tally = .off; self.status = "Hors diffusion" }
    }
    func start(name: String, machineName: String, audio: Bool) {
        queue.async { _ = self.startOnQueue(name: name, machineName: machineName, audio: audio) }
    }
    func stop() { queue.async { self.stopOnQueue() } }
    func suspend() {
        stopVisca()
        stop()
        queue.async { self.session.stopRunning(); self.ready = false }
    }
    func setMicrophone(_ enabled: Bool) {
        if !enabled { queue.async { self.removeMic() }; return }
        AVCaptureDevice.requestAccess(for: .audio) { granted in
            self.queue.async {
                guard granted, self.sender != nil else { if !granted { self.report("Microphone refusé") }; return }
                if self.microphone { return }
                do {
                    let audioSession = AVAudioSession.sharedInstance()
                    try audioSession.setCategory(.playAndRecord, mode: .videoRecording)
                    try audioSession.setActive(true)
                    guard let device = AVCaptureDevice.default(for: .audio) else { throw NSError(domain: "SoundLive", code: 1) }
                    let input = try AVCaptureDeviceInput(device: device)
                    self.session.beginConfiguration()
                    defer { self.session.commitConfiguration(); self.restoreSensorRate() }
                    guard self.session.canAddInput(input), self.session.canAddOutput(self.audioOutput) else { self.report("Micro indisponible"); return }
                    self.session.addInput(input); self.micInput = input
                    self.audioOutput.setSampleBufferDelegate(self, queue: self.queue)
                    self.session.addOutput(self.audioOutput)
                    self.microphone = true
                    DispatchQueue.main.async { self.audioActive = true }
                    sl_queued_mute(self.sender, 0)
                } catch { self.report("Micro : " + error.localizedDescription) }
            }
        }
    }
    private func removeMic() {
        microphone = false
        peakWindow = [0,0]; peakAt = 0
        DispatchQueue.main.async { self.audioActive = false; self.audioPeaks = [0,0] }
        if let s = sender { sl_queued_mute(s, 1) }
        session.beginConfiguration()
        if let i = micInput { session.removeInput(i); micInput = nil }
        if session.outputs.contains(audioOutput) { session.removeOutput(audioOutput) }
        session.commitConfiguration()
        restoreSensorRate()
        try? AVAudioSession.sharedInstance().setActive(false)
    }
    func applyImage(_ settings: ImageCorrection) {
        queue.async {
            var next = settings
            // The independently controlled histogram flag must not be overwritten by a
            // delayed image-settings update.
            next.histogram = self.imageCorrection.histogram
            self.imageCorrection = next
            self.applyImageOnQueue()
        }
    }
    private func applyImageOnQueue() {
        let p = imageCorrection
        if let s = sender { sl_queued_image_controls(s, Float(p.brightness), Float(p.contrast), Float(p.saturation), Float(p.gamma), p.histogram ? 1 : 0) }
        if !p.histogram { DispatchQueue.main.async { self.histBins = [] } }
    }
    func poll() {
        queue.async {
            guard let sender = self.sender else { return }
            self.publishPerformance()
            let count = sl_queued_connections(sender), bits = sl_queued_tally(sender)
            var bins = [UInt32](repeating: 0,count: 64)
            let valid = self.imageCorrection.histogram && bins.withUnsafeMutableBufferPointer { sl_queued_histogram(sender, $0.baseAddress, 64) != 0 }
            let next: CameraTally = (bits & 2) != 0 ? .program : (bits & 1) != 0 ? .preview : .available
            DispatchQueue.main.async {
                guard self.live else { return }
                self.tally = next; self.receivers = Int(count); self.histBins = self.histogramEnabled && valid ? bins : []
                self.status = "Source NDI active • \(count) récepteur(s)"
            }
        }
    }
    private func publishAspect() {
        let landscape = captureOrientation == .landscapeLeft || captureOrientation == .landscapeRight
        DispatchQueue.main.async { self.videoAspect = landscape ? 16.0 / 9.0 : 9.0 / 16.0 }
    }
    func orient(_ orientation: AVCaptureVideoOrientation) {
        queue.async {
            guard self.captureOrientation != orientation else { return }
            self.captureOrientation = orientation
            if let c = self.videoOutput.connection(with: .video), c.isVideoOrientationSupported { c.videoOrientation = orientation }
            self.publishAspect()
        }
    }
    private func publishCapabilities(_ d: AVCaptureDevice) {
        var c = ProCapabilities()
        c.focus = d.isLockingFocusWithCustomLensPositionSupported && d.isFocusModeSupported(.locked)
        c.focusLock = d.isFocusModeSupported(.locked)
        c.exposure = d.isExposureModeSupported(.custom)
        c.exposureLock = d.isExposureModeSupported(.locked)
        c.wb = d.isLockingWhiteBalanceWithCustomDeviceGainsSupported && d.isWhiteBalanceModeSupported(.locked)
        c.wbLock = d.isWhiteBalanceModeSupported(.locked)
        c.minISO = Double(d.activeFormat.minISO); c.maxISO = Double(d.activeFormat.maxISO)
        c.minDuration = max(0.000001, CMTimeGetSeconds(d.activeFormat.minExposureDuration))
        c.maxDuration = max(c.minDuration, min(1.0 / Double(sensorFPS), CMTimeGetSeconds(d.activeFormat.maxExposureDuration)))
        c.minEV = Double(d.minExposureTargetBias); c.maxEV = Double(d.maxExposureTargetBias)
        c.stabilization = self.videoOutput.connection(with: .video)?.isVideoStabilizationSupported == true
        let current = d.videoZoomFactor
        DispatchQueue.main.async { self.capabilities = c; self.zoom = current }
    }
    func setZoom(_ ratio: CGFloat) {
        guard ratio.isFinite else { return }
        queue.async {
            guard let d = self.device else { return }
            do {
                try d.lockForConfiguration()
                let value = min(d.maxAvailableVideoZoomFactor, max(d.minAvailableVideoZoomFactor, ratio))
                d.videoZoomFactor = value
                d.unlockForConfiguration()
                DispatchQueue.main.async { self.zoom = value }
            } catch { self.report("Zoom indisponible") }
        }
    }
    func focusAt(_ point: CGPoint) {
        queue.async {
            guard let d = self.device, !self.activePro.manualFocus, !self.activePro.afLock else { return }
            do {
                try d.lockForConfiguration()
                defer { d.unlockForConfiguration() }
                if d.isFocusPointOfInterestSupported && d.isFocusModeSupported(.autoFocus) {
                    d.focusPointOfInterest = point; d.focusMode = .autoFocus
                }
                if !self.activePro.manualExposure && !self.activePro.aeLock && d.isExposurePointOfInterestSupported && d.isExposureModeSupported(.continuousAutoExposure) {
                    d.exposurePointOfInterest = point; d.exposureMode = .continuousAutoExposure
                }
            } catch { self.report("Autofocus indisponible") }
        }
    }
    func applyPro(_ settings: ProSettings) { queue.async { self.focusToken += 1; self.activePro = settings; self.applyProOnQueue(settings) } }
    private func applyProOnQueue(_ p: ProSettings) {
        guard let d = device else { return }
        do {
            try d.lockForConfiguration()
            defer { d.unlockForConfiguration() }
            if p.manualFocus && d.isLockingFocusWithCustomLensPositionSupported && d.isFocusModeSupported(.locked) {
                d.setFocusModeLocked(lensPosition: Float(min(1, max(0, p.focus))), completionHandler: nil)
            } else if p.afLock && d.isFocusModeSupported(.locked) { d.focusMode = .locked }
            else if d.isFocusModeSupported(.continuousAutoFocus) { d.focusMode = .continuousAutoFocus }
            if p.manualExposure && d.isExposureModeSupported(.custom) {
                let lo = CMTimeGetSeconds(d.activeFormat.minExposureDuration)
                let hi = max(lo, min(CMTimeGetSeconds(d.activeFormat.maxExposureDuration), 1.0 / Double(sensorFPS)))
                let duration = CMTime(seconds: min(hi, max(lo, p.shutter)), preferredTimescale: 1000000000)
                let iso = min(d.activeFormat.maxISO, max(d.activeFormat.minISO, Float(p.iso)))
                d.setExposureModeCustom(duration: duration, iso: iso, completionHandler: nil)
            } else if p.aeLock && d.isExposureModeSupported(.locked) { d.exposureMode = .locked }
            else if d.isExposureModeSupported(.continuousAutoExposure) { d.exposureMode = .continuousAutoExposure }
            if !p.manualExposure && !p.aeLock { d.setExposureTargetBias(Float(min(Double(d.maxExposureTargetBias), max(Double(d.minExposureTargetBias), p.ev))), completionHandler: nil) }
            if let c = self.videoOutput.connection(with: .video), c.isVideoStabilizationSupported { c.preferredVideoStabilizationMode = p.stabilize ? .standard : .off }
            if p.manualWB && d.isLockingWhiteBalanceWithCustomDeviceGainsSupported && d.isWhiteBalanceModeSupported(.locked) {
                let raw = d.deviceWhiteBalanceGains(for: AVCaptureDevice.WhiteBalanceTemperatureAndTintValues(temperature: Float(p.kelvin), tint: 0))
                let limit = d.maxWhiteBalanceGain
                let gains = AVCaptureDevice.WhiteBalanceGains(redGain: min(limit, max(1, raw.redGain)), greenGain: min(limit, max(1, raw.greenGain)), blueGain: min(limit, max(1, raw.blueGain)))
                d.setWhiteBalanceModeLocked(with: gains, completionHandler: nil)
            } else if p.awbLock && d.isWhiteBalanceModeSupported(.locked) { d.whiteBalanceMode = .locked }
            else if d.isWhiteBalanceModeSupported(.continuousAutoWhiteBalance) { d.whiteBalanceMode = .continuousAutoWhiteBalance }
        } catch { report("Réglage PRO indisponible") }
    }
    func captureOutput(_ output: AVCaptureOutput, didDrop sample: CMSampleBuffer, from connection: AVCaptureConnection) {
        if output === videoOutput && sender != nil { dropCount += 1 }
    }
    func captureOutput(_ output: AVCaptureOutput, didOutput sample: CMSampleBuffer, from connection: AVCaptureConnection) {
        guard sender != nil || Scoreboard.enabled || (output === videoOutput && imageCorrection.histogram) else { return }
        if output === videoOutput {
            let tracking = sender != nil
            if tracking { captureCount += 1 }
            let seconds = CMTimeGetSeconds(CMSampleBufferGetPresentationTimeStamp(sample))
            let timestamp = seconds.isFinite && seconds >= 0 && seconds < 9_000_000_000 ? Int64((seconds*1e9).rounded()) : -1
            let sendFrame = tracking && cadence.accept(timestampNs: timestamp, fps: fps)
            if tracking && !sendFrame { pacedCount += 1 }
            let now = ProcessInfo.processInfo.systemUptime
            let samplePreview = !tracking && imageCorrection.histogram && now - previewHistogramAt >= 0.25
            guard sendFrame || Scoreboard.enabled || samplePreview else { return }
            guard let image = CMSampleBufferGetImageBuffer(sample),
                  CVPixelBufferLockBaseAddress(image, .readOnly) == kCVReturnSuccess else { return }
            defer { CVPixelBufferUnlockBaseAddress(image, .readOnly) }
            guard let p = CVPixelBufferGetBaseAddress(image) else { return }
            let w = Int32(CVPixelBufferGetWidth(image)), h = Int32(CVPixelBufferGetHeight(image)), stride = Int32(CVPixelBufferGetBytesPerRow(image))
            let uyvy = CVPixelBufferGetPixelFormatType(image) == kCVPixelFormatType_422YpCbCr8
            let bytes = p.assumingMemoryBound(to: UInt8.self)
            if samplePreview && (uyvy || CVPixelBufferGetPixelFormatType(image) == kCVPixelFormatType_32BGRA) {
                previewHistogramAt = now
                let bins = PreviewHistogram.sample(bytes, width: Int(w), height: Int(h), stride: Int(stride), uyvy: uyvy)
                DispatchQueue.main.async {
                    if self.histogramEnabled && !self.live { self.histBins = bins }
                }
            }
            defer {
                if Scoreboard.enabled {
                    let started = ProcessInfo.processInfo.systemUptime
                    _ = sl_score_enqueue_frame(bytes,nil,nil,w,h,stride,uyvy ? 2 : 4,0,0,0,0,uyvy ? 2 : 1,0)
                    ocrMax = max(ocrMax,ProcessInfo.processInfo.systemUptime-started)
                }
            }
            guard sendFrame, let s = sender else { return }
            if sl_queued_video(s, bytes, w, h, stride, Int32(fps), uyvy ? 1 : 0) != 0 {
                lastVideoUyvy = uyvy
            }
        } else if output === audioOutput && microphone, let s = sender {
            guard let description = CMSampleBufferGetFormatDescription(sample),
                  let format = AVAudioFormat(cmAudioFormatDescription: description) as AVAudioFormat?,
                  let pcm = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(CMSampleBufferGetNumSamples(sample))) else { return }
            pcm.frameLength = pcm.frameCapacity
            guard CMSampleBufferCopyPCMDataIntoAudioBufferList(sample, at: 0, frameCount: Int32(pcm.frameLength), into: pcm.mutableAudioBufferList) == noErr else { return }
            let channels = Int(format.channelCount), frames = Int(pcm.frameLength)
            guard channels > 0, channels <= 2, frames > 0 else { return }
            var data = [Float](repeating: 0, count: channels * frames)
            for i in 0..<frames { for c in 0..<channels {
                let plane = format.isInterleaved ? 0 : c
                let index = format.isInterleaved ? i * channels + c : i
                if let p = pcm.floatChannelData { data[i*channels+c] = p[plane][index] }
                else if let p = pcm.int16ChannelData { data[i*channels+c] = Float(p[plane][index]) / 32768 }
                else if let p = pcm.int32ChannelData { data[i*channels+c] = Float(p[plane][index]) / 2147483648 }
                else { return }
            }}
            for i in 0..<frames { for c in 0..<2 {
                let v = abs(data[i*channels+min(c,channels-1)])
                if v.isFinite { peakWindow[c] = max(peakWindow[c],min(1,v)) }
            }}
            let now = ProcessInfo.processInfo.systemUptime
            if now - peakAt >= 0.15 {
                let peaks = peakWindow; peakWindow = [0,0]; peakAt = now
                DispatchQueue.main.async { if self.audioActive { self.audioPeaks = peaks } }
            }
            data.withUnsafeBufferPointer { sl_queued_audio(s, $0.baseAddress, Int32(frames), Int32(channels), Int32(format.sampleRate)) }
        }
    }
}

struct CameraAudioMeter: View {
    let peaks: [Float]
    var body: some View {
        HStack(spacing: 3) {
            ForEach(0..<2) { ch in
                let peak = ch < peaks.count ? peaks[ch] : 0
                let db = peak > 0 ? 20 * log10(Double(peak)) : -60
                let level = max(0,min(1,(db+60)/60))
                VStack(spacing: 2) {
                    ForEach((0..<18).reversed(), id: \.self) { k in
                        RoundedRectangle(cornerRadius: 1).fill(level > Double(k)/18 ? (k >= 16 ? Color.red : k >= 13 ? Color.yellow : Color.green) : Color.gray.opacity(0.25)).frame(width: 6,height: 4)
                    }
                }
            }
        }.padding(5).background(.black.opacity(0.7),in: RoundedRectangle(cornerRadius: 6))
    }
}

struct CameraPreview: UIViewRepresentable {
    let engine: CameraEngine
    let orientation: CameraOrientation
    let toggleFullscreen: () -> Void
    let showZoom: () -> Void
    final class Surface: UIView {
        override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }
        var preview: AVCaptureVideoPreviewLayer { layer as! AVCaptureVideoPreviewLayer }
        var mode: CameraOrientation = .auto
        var changed: ((AVCaptureVideoOrientation) -> Void)?
        private var last: AVCaptureVideoOrientation?
        override func layoutSubviews() { super.layoutSubviews(); synchronize() }
        override func didMoveToWindow() { super.didMoveToWindow(); synchronize() }
        func synchronize() {
            guard let scene = window?.windowScene else { return }
            let o = mode.capture(scene.interfaceOrientation)
            if let c = preview.connection, c.isVideoOrientationSupported {
                c.videoOrientation = o
                if c.isVideoMirroringSupported { c.automaticallyAdjustsVideoMirroring = false; c.isVideoMirrored = false }
            }
            if last != o { last = o; changed?(o) }
        }
    }
    final class Coordinator: NSObject {
        var parent: CameraPreview
        private var startZoom: CGFloat = 1
        private var lastUpdate = 0.0
        init(_ p: CameraPreview) { parent = p }
        @objc func tap(_ g: UITapGestureRecognizer) {
            guard let v = g.view as? Surface else { return }
            let location = g.location(in: v)
            let point = v.preview.captureDevicePointConverted(fromLayerPoint: location)
            guard (0...1).contains(point.x), (0...1).contains(point.y) else { return }
            parent.engine.focusAt(point)
            let marker = UIView(frame: CGRect(x: location.x - 26, y: location.y - 26, width: 52, height: 52))
            marker.layer.borderColor = UIColor.systemYellow.cgColor; marker.layer.borderWidth = 2; marker.layer.cornerRadius = 7; marker.isUserInteractionEnabled = false
            v.addSubview(marker)
            UIView.animate(withDuration: 0.3, delay: 0.8, options: [], animations: { marker.alpha = 0 }, completion: { _ in marker.removeFromSuperview() })
        }
        @objc func doubleTap(_ g: UITapGestureRecognizer) { parent.toggleFullscreen() }
        @objc func pinch(_ g: UIPinchGestureRecognizer) {
            if g.state == .began { startZoom = parent.engine.zoom; lastUpdate = 0 }
            if g.state == .changed || g.state == .ended {
                let now = ProcessInfo.processInfo.systemUptime
                if g.state == .changed && now - lastUpdate < 0.04 { return }
                lastUpdate = now
                parent.engine.setZoom(startZoom / max(g.scale, 0.01)); parent.showZoom()
            }
        }
        func step(_ multiplier: CGFloat) { parent.engine.setZoom(parent.engine.zoom * multiplier); parent.showZoom() }
    }
    func makeCoordinator() -> Coordinator { Coordinator(self) }
    func makeUIView(context: Context) -> Surface {
        let v = Surface(); v.preview.session = engine.session; v.preview.videoGravity = .resizeAspect; v.backgroundColor = .black
        let single = UITapGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.tap(_:)))
        let double = UITapGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.doubleTap(_:))); double.numberOfTapsRequired = 2
        let pinch = UIPinchGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.pinch(_:)))
        single.require(toFail: double); single.require(toFail: pinch); double.require(toFail: pinch)
        [single, double, pinch].forEach { v.addGestureRecognizer($0) }
        if #available(iOS 17.2, *) {
            let coordinator = context.coordinator
            let interaction = AVCaptureEventInteraction(primary: { event in if event.phase == .ended { coordinator.step(1 / 1.12) } }, secondary: { event in if event.phase == .ended { coordinator.step(1.12) } })
            v.addInteraction(interaction)
        }
        return v
    }
    func updateUIView(_ v: Surface, context: Context) {
        context.coordinator.parent = self; v.mode = orientation; v.changed = { engine.orient($0) }; v.synchronize()
    }
}
struct CameraGrid: View {
    let aspect: CGFloat
    var body: some View {
        GeometryReader { geo in
            let width = min(geo.size.width, geo.size.height * aspect)
            let height = width / aspect
            let lines = Path { p in
                let x = (geo.size.width - width) / 2, y = (geo.size.height - height) / 2
                for i in 1...2 {
                    let dx = width * CGFloat(i) / 3, dy = height * CGFloat(i) / 3
                    p.move(to: CGPoint(x: x + dx, y: y)); p.addLine(to: CGPoint(x: x + dx, y: y + height))
                    p.move(to: CGPoint(x: x, y: y + dy)); p.addLine(to: CGPoint(x: x + width, y: y + dy))
                }
            }
            ZStack {
                lines.stroke(Color.black.opacity(0.65), lineWidth: 3)
                lines.stroke(Color.white.opacity(0.95), lineWidth: 1.2)
            }
        }.allowsHitTesting(false)
    }
}
struct ProPanel: View {
    @Environment(\.dismiss) private var dismiss
    @State var settings: ProSettings
    let cap: ProCapabilities
    let apply: (ProSettings) -> Void
    var body: some View {
        NavigationStack {
            Form {
                Section("Mise au point") {
                    Toggle("Mise au point manuelle", isOn: $settings.manualFocus).disabled(!cap.focus)
                    if settings.manualFocus { Slider(value: $settings.focus, in: 0...1); Text(String(format: "Position de lentille : %.0f %%", settings.focus * 100)) }
                    Toggle("Verrouillage AF-L", isOn: $settings.afLock).disabled(!cap.focusLock || settings.manualFocus)
                }
                Section("Exposition") {
                    Toggle("Exposition manuelle", isOn: $settings.manualExposure).disabled(!cap.exposure)
                    if settings.manualExposure {
                        Text("ISO : \(Int(settings.iso))")
                        Slider(value: $settings.iso, in: cap.minISO...max(cap.minISO + 1, cap.maxISO))
                        Text(String(format: "Obturation : 1/%.0f s", 1 / max(settings.shutter, 0.000001)))
                        Slider(value: Binding(get: { log(max(cap.minDuration, settings.shutter)) }, set: { settings.shutter = exp($0) }), in: log(cap.minDuration)...log(max(cap.minDuration * 1.01, cap.maxDuration)))
                        HStack {
                            Button("50 Hz · 1/50 s") { settings.shutter = min(cap.maxDuration, max(cap.minDuration, 1.0 / 50)) }.buttonStyle(.bordered)
                            Button("60 Hz · 1/60 s") { settings.shutter = min(cap.maxDuration, max(cap.minDuration, 1.0 / 60)) }.buttonStyle(.bordered)
                        }
                    }
                    Toggle("Verrouillage AE-L", isOn: $settings.aeLock).disabled(!cap.exposureLock || settings.manualExposure)
                    if cap.maxEV > cap.minEV && !settings.manualExposure && !settings.aeLock {
                        Text(String(format: "Compensation : %+.1f EV", settings.ev))
                        Slider(value: $settings.ev, in: cap.minEV...cap.maxEV, step: 0.1)
                    }
                }
                Section("Balance des blancs") {
                    Toggle("Température manuelle", isOn: $settings.manualWB).disabled(!cap.wb)
                    if settings.manualWB {
                        Text("\(Int(settings.kelvin)) K")
                        Slider(value: $settings.kelvin, in: 2500...9000, step: 100)
                        HStack { Button("3200 K") { settings.kelvin = 3200 }.buttonStyle(.bordered); Button("5600 K") { settings.kelvin = 5600 }.buttonStyle(.bordered) }
                    }
                    Toggle("Verrouillage AWB-L", isOn: $settings.awbLock).disabled(!cap.wbLock || settings.manualWB)
                }
                Section("Stabilisation") { Toggle("Stabilisation vidéo", isOn: $settings.stabilize).disabled(!cap.stabilization) }
                Button("Tout en auto") { settings = ProSettings(); apply(settings); dismiss() }
            }.navigationTitle("Réglages PRO")
             .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Annuler") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("Appliquer") { apply(settings); dismiss() } }
             }
        }
    }
}
// A separate window avoids CameraScreen.onDisappear and leaves capture running.
private final class CameraBlackoutController: UIViewController {
    var wake: (() -> Void)?
    override var prefersStatusBarHidden: Bool { true }
    override var prefersHomeIndicatorAutoHidden: Bool { true }
    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .black
        let tap = UITapGestureRecognizer(target: self, action: #selector(wakeScreen))
        tap.numberOfTapsRequired = 2
        view.addGestureRecognizer(tap)
        view.isAccessibilityElement = true
        view.accessibilityLabel = "Écran éteint. Double appui pour rallumer."
    }
    @objc private func wakeScreen() { wake?() }
    override func accessibilityActivate() -> Bool { wake?(); return true }
}
private final class CameraBlackout: ObservableObject {
    @Published private(set) var blanked = false
    private var window: UIWindow?
    private weak var originalWindow: UIWindow?
    private weak var screen: UIScreen?
    private var priorBrightness: CGFloat?
    @discardableResult func set(_ blank: Bool) -> Bool {
        guard blank != blanked else { return true }
        if blank {
            guard let scene = UIApplication.shared.connectedScenes.compactMap({ $0 as? UIWindowScene }).first(where: { $0.activationState == .foregroundActive && $0.windows.contains(where: { $0.isKeyWindow }) }),
                  let previous = scene.windows.first(where: { $0.isKeyWindow }) else { return false }
            let controller = CameraBlackoutController()
            controller.wake = { [weak self] in _ = self?.set(false) }
            let w = UIWindow(windowScene: scene)
            w.windowLevel = UIWindow.Level(rawValue: UIWindow.Level.alert.rawValue + 1)
            w.backgroundColor = .black
            w.rootViewController = controller
            originalWindow = previous
            screen = scene.screen
            priorBrightness = scene.screen.brightness
            window = w
            blanked = true
            w.makeKeyAndVisible()
            scene.screen.brightness = 0.01
        } else {
            if let value = priorBrightness { screen?.brightness = value }
            window?.isHidden = true
            window = nil
            originalWindow?.makeKey()
            originalWindow = nil
            screen = nil
            priorBrightness = nil
            blanked = false
        }
        return true
    }
}
struct CameraScreen: View {
    @StateObject private var screenBlackout = CameraBlackout()
    @StateObject private var engine = CameraEngine()
    @StateObject private var agent = MobileAgent()
    @AppStorage("agentEnabled") private var agentEnabled = false
    @AppStorage("agentDebug") private var debugEnabled = false
    @State private var showDebug = false
    @State private var lastDebug = Date.distantPast
    @AppStorage("agentServer") private var agentServer = ""
    @AppStorage("agentCA") private var agentCA = ""
    @State private var agentToken = MobileAgent.token()
    @State private var showAgent = false
    @State private var lastAgent = Date.distantPast
    @Environment(\.scenePhase) private var phase
    @AppStorage("orientationMode") private var orientationRaw = 0
    @AppStorage("tallyEnabled") private var tallyEnabled = true
    @AppStorage("tallyText") private var tallyText = true
    @AppStorage("tallyVibrate") private var tallyVibrate = false
    @AppStorage("tallyWidth") private var tallyWidth = 4
    @AppStorage("fastYuv") private var fastYuv = true
    @AppStorage("imageBrightness") private var brightness = 0.0
    @AppStorage("imageContrast") private var contrast = 1.0
    @AppStorage("imageSaturation") private var saturation = 1.0
    @AppStorage("imageGamma") private var gamma = 1.0
    private var correction: ImageCorrection { ImageCorrection(brightness: brightness,contrast: contrast,saturation: saturation,gamma: gamma) }
    @State private var showImage = false
    @AppStorage("ndiCameraName") private var name = "SoundLive " + UIDevice.current.model
    @AppStorage("ndiMachineName") private var machineName = ""
    @State private var showIdentity = false
    @State private var machineDraft = ""
    private var validMachineName: Bool {
        let v = machineDraft.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        return v != "LOCALHOST" && v.range(of: "^[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?$", options: .regularExpression) != nil
    }
    @State private var front = false
    @State private var mic = false
    @State private var resolution = 720
    @State private var lens = "wide"
    @State private var rate = 25
    @State private var fullscreen = false
    @State private var showPro = false
    @State private var showVisca = false
    @State private var ocrEnabled = false
    @State private var ocrActivity = 0
    @State private var showOcrSetup = false
    @AppStorage("viscaController") private var viscaController = ""
    // Existing saved controller addresses migrate in the same way as Android.
    @AppStorage("viscaAutoStart") private var viscaAutoStart = true
    private func restoreVisca() {
        let controller = viscaController.trimmingCharacters(in: .whitespacesAndNewlines)
        guard viscaAutoStart, phase != .background, IOSViscaServer.privateIPs(controller) != nil else { return }
        engine.startVisca(controller)
    }
    @State private var showTally = false
    @State private var pro = ProSettings()
    @State private var zoomUntil = Date.distantPast
    @State private var now = Date()
    @State private var battery: Float = -1
    @State private var charging = false
    @State private var thermalState = ProcessInfo.processInfo.thermalState
    private let timer = Timer.publish(every: 0.25, on: .main, in: .common).autoconnect()
    private var orientation: CameraOrientation { CameraOrientation(rawValue: orientationRaw) ?? .auto }
    private func refresh() { engine.updateRemoteIdentity(name: name, machineName: machineName, audio: mic); engine.configure(front: front, resolution: resolution, rate: rate, fastYuv: fastYuv, lens: lens) }
    private func cameraOptions() -> [UInt8] {
        let heights = [720,1080,1440,2160], rates = [25,30,50,60]
        let h = heights.firstIndex(of: resolution) ?? 0, f = rates.firstIndex(of: rate) ?? 0
        var mask = 0
        for ri in (engine.supports4K ? [0,1,3] : [0,1]) {
            for (fi, fps) in rates.enumerated() where engine.supportedRates.contains(fps) {
                mask |= 1 << (ri * 4 + fi)
            }
        }
        mask |= 1 << (h * 4 + f)
        let orientationValue = CameraOrientation(rawValue: orientationRaw)?.rawValue ?? 0
        let microphoneValue: UInt8 = (engine.live ? engine.audioActive : mic) ? 1 : 0
        let values: [UInt8] = [microphoneValue, engine.gridEnabled ? 1 : 0, UInt8(h), UInt8(f), UInt8(orientationValue), front ? 1 : 0, agentEnabled ? 1 : 0]
        return values + [UInt8((mask >> 12) & 15), UInt8((mask >> 8) & 15), UInt8((mask >> 4) & 15), UInt8(mask & 15)]
    }
    private func setCameraOption(_ id: Int, _ value: Int, _ extra: Int) -> Bool {
        // The callback may have been installed during an earlier SwiftUI scene phase.
        guard UIApplication.shared.applicationState == .active else { return false }
        switch id {
        case 1:
            guard (0...1).contains(value) else { return false }
            if value == 1 && AVCaptureDevice.authorizationStatus(for: .audio) != .authorized { return false }
            mic = value == 1
            engine.updateRemoteIdentity(name: name, machineName: machineName, audio: mic)
            if engine.live { engine.setMicrophone(mic) }
        case 2:
            guard (0...1).contains(value) else { return false }
            engine.setGridEnabled(value == 1)
        case 7:
            guard (0...1).contains(value) else { return false }
            engine.setHistogramEnabled(value == 1)
        case 3:
            guard engine.tally != .program, (0...3).contains(value), (0...3).contains(extra) else { return false }
            let heights = [720,1080,1440,2160], rates = [25,30,50,60]
            guard value != 2, value != 3 || engine.supports4K, engine.supportedRates.contains(rates[extra]) else { return false }
            resolution = heights[value]; rate = rates[extra]
        case 4:
            guard engine.tally != .program, (0...2).contains(value) else { return false }
            orientationRaw = value
        case 5:
            guard engine.tally != .program, (0...1).contains(value) else { return false }
            front = value == 1
        case 6:
            guard (0...1).contains(value) else { return false }
            if value == 1 {
                guard MobileAgent.validServer(agentServer), agentToken.trimmingCharacters(in: .whitespacesAndNewlines).lowercased().range(of: "^[0-9a-f]{64}$", options: .regularExpression) != nil else { return false }
            }
            agentEnabled = value == 1
            if !agentEnabled { agent.stop() }; lastAgent = .distantPast
        default: return false
        }
        return true
    }
    private func revealZoom() { zoomUntil = Date().addingTimeInterval(1.5); now = Date() }
    private func compactToggle(_ title: String, _ value: Binding<Bool>) -> some View {
        HStack(spacing: 5) { Text(title); Toggle(title, isOn: value).labelsHidden().fixedSize() }.font(.caption)
    }
    private var batteryView: some View {
        HStack(spacing: 4) {
            Image(systemName: charging ? "bolt.fill" : battery >= 0 && battery <= 0.2 ? "battery.25" : "battery.100")
            Text(battery < 0 ? "—" : "\(Int((battery * 100).rounded())) %").monospacedDigit()
        }.font(.caption.bold()).foregroundStyle(battery >= 0 && battery <= 0.2 && !charging ? Color.red : Color.white)
         .padding(8).background(.black.opacity(0.75), in: Capsule())
    }
    private var thermalLabel: String {
        switch thermalState {
        case .nominal: return "Normal"
        case .fair: return "Modéré"
        case .serious: return "Élevé"
        case .critical: return "Critique"
        @unknown default: return "—"
        }
    }
    private var thermalColor: Color {
        switch thermalState {
        case .nominal: return Color(red:0.55,green:0.88,blue:0.68)
        case .fair: return .yellow
        case .serious: return .orange
        case .critical: return .red
        @unknown default: return .white
        }
    }
    private var thermalView: some View {
        HStack(spacing:3) {
            Image(systemName:"thermometer")
            Text(thermalLabel).fixedSize()
        }.font(.caption.bold()).foregroundStyle(thermalColor)
         .padding(6).background(.black.opacity(0.75),in:Capsule())
         .accessibilityLabel("État thermique du système")
         .accessibilityValue(thermalLabel)
    }
    @ViewBuilder private var tallyIndicator: some View {
        if tallyEnabled && tallyText {
            Text(engine.tally.text).font(.caption.bold()).padding(8)
                .background(engine.tally.color.opacity(0.9),in:RoundedRectangle(cornerRadius:8)).fixedSize()
        }
    }
    private var topStatus: some View {
        HStack(spacing:4) {
            HStack(spacing:4) {
                Circle().fill(!agentEnabled ? Color.gray : !(engine.live || Scoreboard.enabled) ? Color.orange : agent.status.hasPrefix("Agent connecté") ? Color.green : agent.status.hasPrefix("Agent hors ligne") ? Color.red : Color.orange).frame(width:8,height:8)
                Text(Scoreboard.enabled ? "Agent / OCR" : "Agent").font(.caption.bold()).fixedSize()
            }.padding(6).background(.black.opacity(0.75),in:Capsule())
            .accessibilityLabel("Agent de monitoring").accessibilityValue(!agentEnabled ? "Désactivé" : !(engine.live || Scoreboard.enabled) ? "En attente de diffusion" : agent.status)
            HStack(spacing:3) {
                Circle().fill(engine.viscaActive ? Color.green : Color.gray).frame(width:8,height:8)
                Text("VISCA").font(.caption2.bold()).fixedSize()
            }.padding(6).background(.black.opacity(0.75),in:Capsule())
            .accessibilityLabel("VISCA").accessibilityValue(engine.viscaActive ? "Actif" : "Arrêté")
            batteryView.fixedSize()
            thermalView.fixedSize()
            Button { screenBlackout.set(true) } label: { Image(systemName: "power").padding(4) }.buttonStyle(.bordered).tint(.blue).accessibilityLabel("Éteindre l’écran")
            if !fullscreen {
                Button { fullscreen = true } label: { Image(systemName:"arrow.up.left.and.arrow.down.right").padding(4) }.buttonStyle(.bordered)
            }
        }.fixedSize(horizontal:true,vertical:false)
    }
    private var debugSnapshot: String {
        "SoundLive Camera "+(Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "—")+" · "+UIDevice.current.model+" · "+UIDevice.current.systemVersion+"\nNom configuré : "+machineName+"\nSource NDI réelle : "+(engine.sourceName.isEmpty ? "—" : engine.sourceName)+"\nDiffusion : "+(engine.live ? "active" : "arrêtée")+" · \(engine.actualWidth)×\(engine.actualHeight) · "+String(format:"%.1f",engine.actualFPS)+" FPS · "+engine.actualFormat+"\n"+engine.performance+"\n"+engine.resourceText+"\nAgent : "+agent.status+"\n"+Scoreboard.diagnosticText()+"\n\n"+agent.journal.joined(separator:"\n")
    }
    private func refreshOcrState() {
        let active = Scoreboard.enabled
        let activity = Scoreboard.activity
        if ocrActivity != activity { ocrActivity = activity }
        if active != ocrEnabled {
            ocrEnabled = active
            lastAgent = .distantPast
            if !active && !engine.live { agent.stop() }
        }
    }
    private func toggleOcr() {
        if Scoreboard.setEnabled(!Scoreboard.enabled) { refreshOcrState() }
        else { showOcrSetup = true }
    }
    private var controls: some View {
        VStack(spacing: 6) {
            Text("SOUNDLIVE / CAMERA · " + (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "—")).font(.caption.bold())
            HStack(spacing: 6) {
                TextField("Nom de la caméra", text: $name).textFieldStyle(.roundedBorder).disabled(engine.live)
                Button { machineDraft = machineName; showIdentity = true } label: {
                    Text("NDI : " + machineName).font(.caption2.bold()).lineLimit(1).frame(maxWidth: 140)
                }.buttonStyle(.bordered).disabled(engine.live)
            }
            HStack(spacing: 12) {
                compactToggle("Micro", $mic)
                compactToggle("Avant", $front)
                Menu {
                    ForEach(CameraOrientation.allCases, id: \.rawValue) { item in Button(item.title) { orientationRaw = item.rawValue } }
                } label: { Label(orientation.title, systemImage: "chevron.down").font(.caption) }
            }
            HStack {
                Picker("Résolution", selection: $resolution) { Text("720p").tag(720); Text("1080p").tag(1080); if engine.supports4K || resolution == 2160 { Text("4K").tag(2160) } }.pickerStyle(.segmented)
                Picker("FPS", selection: $rate) { ForEach(Array(Set(engine.supportedRates + [rate])).sorted(), id: \.self) { Text(String($0)).tag($0) } }.pickerStyle(.segmented)
            }
            HStack {
                Button("−") { engine.setZoom(engine.zoom / 1.12); revealZoom() }
                Button("1×") { engine.setZoom(1); revealZoom() }
                Button("+") { engine.setZoom(engine.zoom * 1.12); revealZoom() }
                Button("Grille") { engine.setGridEnabled(!engine.gridEnabled) }.tint(engine.gridEnabled ? .green : .white)
            }.buttonStyle(.bordered).font(.caption.bold())
            HStack {
                Button("Tally") { showTally = true }
                Button("PRO") { showPro = true }
                Button("Image") { showImage = true }
                Button("Agent") { showAgent = true }
            }.buttonStyle(.bordered).font(.caption.bold())
            Button { showVisca = true } label: {
                Label(engine.viscaActive ? "PTZ / VISCA ACTIF" : "CONFIGURER PTZ / VISCA", systemImage: "dot.radiowaves.left.and.right")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .tint(engine.viscaActive ? .green : .blue)
            Text(engine.status).font(.caption)
            if engine.live {
                Text("\(engine.actualWidth)×\(engine.actualHeight) · \(String(format: "%.1f", engine.actualFPS)) FPS · \(engine.actualFormat)").font(.caption2.monospacedDigit())
                Text(engine.performance).font(.caption2.monospacedDigit()).multilineTextAlignment(.center)
            }
            Text(engine.resourceText).font(.caption2.monospacedDigit()).multilineTextAlignment(.center)
            HStack(spacing: 6) {
                Button { if engine.live { engine.stop() } else { engine.start(name: name, machineName: machineName, audio: mic) } } label: {
                    Label(engine.live ? "Arrêter NDI" : "Démarrer NDI", systemImage: engine.live ? "stop.fill" : "play.fill").frame(maxWidth: .infinity)
                }.tint(engine.live ? .red : .green)
                Button(action: toggleOcr) {
                    Label(ocrActivity == 1 ? "OCR actif" : ocrActivity == 2 ? "OCR · Recherche" : ocrActivity == 3 ? "OCR · Non détecté" : "Démarrer OCR", systemImage: ocrEnabled ? "stop.fill" : "play.fill").frame(maxWidth: .infinity)
                }.tint(ocrActivity == 1 ? .green : ocrActivity == 2 ? .orange : ocrActivity == 3 ? .red : .gray)
                    .accessibilityValue(ocrActivity == 1 ? "Reconnaissance active" : ocrActivity == 2 ? "Recherche du tableau" : ocrActivity == 3 ? "Tableau non détecté" : "Reconnaissance arrêtée")
            }.buttonStyle(.borderedProminent).font(.subheadline.bold())
            Link("NDI® is a registered trademark of Vizrt NDI AB.", destination: URL(string: "https://ndi.video/")!).font(.caption2)
        }.padding(9).background(Color(red: 0.10, green: 0.13, blue: 0.18).opacity(0.94), in: RoundedRectangle(cornerRadius: 16))
    }
    var body: some View {
        GeometryReader { geo in
            ZStack {
                CameraPreview(engine: engine, orientation: orientation, toggleFullscreen: { fullscreen.toggle() }, showZoom: revealZoom)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .overlay { if engine.gridEnabled { CameraGrid(aspect: engine.videoAspect) } }
                if engine.live && engine.audioActive { HStack { Spacer(); CameraAudioMeter(peaks: engine.audioPeaks) }.padding(.trailing,10).allowsHitTesting(false) }
                if tallyEnabled { Rectangle().strokeBorder(engine.tally.color, lineWidth: CGFloat(tallyWidth)).allowsHitTesting(false) }
                VStack {
                    ViewThatFits(in:.horizontal) {
                        HStack(spacing:4) { tallyIndicator; Spacer(minLength:4); topStatus }
                        VStack(spacing:4) {
                            HStack { Spacer(minLength:0); topStatus }
                            HStack { tallyIndicator; Spacer(minLength:0) }
                        }
                    }.padding(8)
                    if engine.histogramEnabled {
                        HStack {
                            ImageHistogramView(bins: engine.histBins)
                                .overlay { if engine.histBins.isEmpty { Text("Histogramme · attente").font(.caption2).foregroundStyle(.white) } }
                                .accessibilityLabel(engine.live ? "Histogramme du flux transmis" : "Histogramme de l’aperçu caméra")
                                .fixedSize()
                            Spacer()
                        }.padding(.horizontal,10).layoutPriority(1).allowsHitTesting(false)
                    }
                    if now < zoomUntil { Text(String(format: "%.1f×", Double(engine.zoom))).font(.headline).padding(10).background(.black.opacity(0.7), in: Capsule()).allowsHitTesting(false) }
                    Spacer()
                    if fullscreen {
                        Text(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "Caméra sans nom" : name)
                            .font(.subheadline.bold()).lineLimit(1).truncationMode(.tail)
                            .padding(.horizontal, 14).padding(.vertical, 8)
                            .background(.black.opacity(0.75), in: Capsule())
                            .padding(.horizontal, 12).padding(.bottom, 16).allowsHitTesting(false)
                    }
                    if !fullscreen {
                        ScrollView { controls }.fixedSize(horizontal: false, vertical: false).frame(maxWidth: 600, maxHeight: min(370, geo.size.height * 0.68)).padding(8)
                    }
                }
            }.background(.black)
        }.preferredColorScheme(.dark).statusBarHidden(fullscreen).persistentSystemOverlays(fullscreen ? .hidden : .automatic)
        .onAppear { refreshOcrState(); engine.readAgentState = { !agentEnabled ? 0 : !(engine.live || Scoreboard.enabled) ? 3 : agent.status.hasPrefix("Agent connecté") ? 1 : agent.status.hasPrefix("Agent hors ligne") ? 2 : 3 }; engine.readCameraOptions = { cameraOptions() }; engine.readScreenState = { screenBlackout.blanked ? 1 : 0 }; engine.setScreenBlanked = { screenBlackout.set($0) }; engine.applyCameraOption = { id, value, extra in setCameraOption(id,value,extra) }; agent.setDebug(debugEnabled); if machineName.isEmpty { machineName = "CAM-" + String(UUID().uuidString.prefix(8)).uppercased() }; UIDevice.current.isBatteryMonitoringEnabled = true; UIApplication.shared.isIdleTimerDisabled = true; orientation.request(); engine.applyImage(correction); refresh(); restoreVisca() }
        .onDisappear { screenBlackout.set(false); engine.readScreenState = nil; engine.setScreenBlanked = nil; engine.readAgentState = nil; engine.readCameraOptions = nil; engine.applyCameraOption = nil; engine.suspend(); UIApplication.shared.isIdleTimerDisabled = false; UIDevice.current.isBatteryMonitoringEnabled = false }
        .onChange(of: orientationRaw) { _ in orientation.request() }
        .onChange(of: front) { _ in lens = "wide"; pro = ProSettings(); engine.applyPro(pro); refresh() }
        .onChange(of: resolution) { _ in refresh() }
        .onChange(of: lens) { _ in pro = ProSettings(); engine.applyPro(pro); refresh() }
        .onChange(of: engine.supportedRates) { values in if !values.contains(rate), let fallback = values.filter({ $0 <= rate }).max() ?? values.first { rate = fallback } }
        .onChange(of: engine.supports4K) { value in if !value && resolution == 2160 { resolution = 1080 } }
        .onChange(of: fastYuv) { _ in refresh() }
        .onChange(of: correction) { value in engine.applyImage(value) }
        .onChange(of: rate) { _ in refresh() }
        .onChange(of: name) { _ in engine.updateRemoteIdentity(name: name, machineName: machineName, audio: mic) }
        .onChange(of: machineName) { _ in engine.updateRemoteIdentity(name: name, machineName: machineName, audio: mic) }
        .onChange(of: mic) { engine.setMicrophone($0); engine.updateRemoteIdentity(name: name, machineName: machineName, audio: $0) }
        .onChange(of: phase) { p in if p == .background { screenBlackout.set(false); sl_score_clear(); engine.suspend() } else if p == .active { orientation.request(); refresh(); restoreVisca() } }
        .onChange(of: engine.tally) { state in if state == .program && tallyEnabled && tallyVibrate { UIImpactFeedbackGenerator(style: .medium).impactOccurred() } }
        .onChange(of: debugEnabled) { value in agent.setDebug(value) }
        .onChange(of: engine.live) { live in if !live { agent.event("Arrêt diffusion NDI"); agent.stop() } else { agent.event("Démarrage NDI · nom configuré="+machineName+" · source réelle="+engine.sourceName) }; lastAgent = .distantPast; lastDebug = .distantPast }
        .alert("Reconnaissance OCR", isPresented: $showOcrSetup) {
            Button("OK", role: .cancel) {}
        } message: {
            Text("Définis et enregistre au moins une zone OCR dans PTZ.")
        }
        .onReceive(timer) { date in
            engine.sampleResources()
            refreshOcrState()
            now = date; battery = UIDevice.current.batteryLevel
            thermalState = ProcessInfo.processInfo.thermalState
            charging = UIDevice.current.batteryState == .charging || UIDevice.current.batteryState == .full
            if engine.live {
                engine.poll()
                if debugEnabled && date.timeIntervalSince(lastDebug) >= 3 { lastDebug = date; agent.event("NDI · "+engine.sourceName+" · \(engine.actualWidth)×\(engine.actualHeight) · "+String(format:"%.1f",engine.actualFPS)+" FPS · "+engine.actualFormat+" · Tally \(engine.tally.rawValue)") }
            }
            if (engine.live || Scoreboard.enabled) && agentEnabled && date.timeIntervalSince(lastAgent) >= (Scoreboard.enabled ? 0.5 : 3) {
                lastAgent = date
                agent.poll(server: agentServer, token: agentToken, certificate: agentCA, source: engine.live ? engine.sourceName : "", fallback: machineName, width: engine.actualWidth, height: engine.actualHeight, fps: engine.actualFPS, tally: engine.tally.rawValue, receivers: engine.live ? engine.receivers : 0, mic: engine.audioActive, format: engine.actualFormat)
            }
        }
        .sheet(isPresented: $showIdentity) {
            NavigationStack {
                Form {
                    Section("Nom de l’appareil NDI") {
                        TextField("CAM-01", text: $machineDraft).textInputAutocapitalization(.characters).autocorrectionDisabled()
                        Text("Utilise un nom unique par appareil : lettres, chiffres et tirets. Si nécessaire, ferme puis relance l’application après modification.").font(.caption)
                        Text(machineDraft.trimmingCharacters(in: .whitespacesAndNewlines).uppercased() + " (" + name + ")").font(.caption.monospaced())
                    }
                }.navigationTitle("Identité NDI")
                    .toolbar {
                        ToolbarItem(placement: .cancellationAction) { Button("Annuler") { showIdentity = false } }
                        ToolbarItem(placement: .confirmationAction) { Button("Enregistrer") { machineName = machineDraft.trimmingCharacters(in: .whitespacesAndNewlines).uppercased(); showIdentity = false }.disabled(!validMachineName) }
                    }
            }
        }
        .sheet(isPresented: $showAgent) {
            NavigationStack {
                Form {
                    Text("SoundLive Camera " + (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "—")).font(.caption)
                    Toggle("Agent pendant la diffusion ou la reconnaissance", isOn: $agentEnabled)
                    Text(agent.status).font(.caption)
                    Text("Nom à associer dans Monitoring NDI : " + (engine.sourceName.components(separatedBy: " (").first.flatMap { $0.isEmpty ? nil : $0 } ?? machineName)).font(.caption)
                    TextField("http://IP-régie:8765 ou HTTPS", text: $agentServer).keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                    SecureField("Jeton agent", text: $agentToken).textInputAutocapitalization(.never).autocorrectionDisabled()
                    TextField("CA privée PEM/base64 (facultatif)", text: $agentCA, axis: .vertical).lineLimit(2...4).textInputAutocapitalization(.never).autocorrectionDisabled()
                    Text("Découverte HTTPS automatique par l’IP locale de la régie (port 8765). Les diagnostics sont toujours envoyés en HTTPS. Certificat CA manuel facultatif.").font(.caption)
                    Section("Diagnostic") {
                        Toggle("Mode débogage",isOn:$debugEnabled)
                        Button("Tester la connexion") { agent.test(server:agentServer.trimmingCharacters(in:.whitespacesAndNewlines),token:agentToken.trimmingCharacters(in:.whitespacesAndNewlines).lowercased(),certificate:agentCA,host:MobileAgent.hostOf(engine.sourceName,fallback:machineName)) }
                        Button("Journal de débogage") { showDebug = true }
                    }
                }.navigationTitle("Monitoring NDI")
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Enregistrer") {
                    agentServer = agentServer.trimmingCharacters(in: .whitespacesAndNewlines)
                    agentToken = agentToken.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
                    MobileAgent.saveToken(agentToken); agent.stop(); lastAgent = .distantPast; showAgent = false
                }.disabled(agentEnabled && (!MobileAgent.validServer(agentServer) || agentToken.trimmingCharacters(in: .whitespacesAndNewlines).lowercased().range(of: "^[0-9a-f]{64}$", options: .regularExpression) == nil)) } }
                .sheet(isPresented:$showDebug) {
                    NavigationStack {
                        ScrollView {
                            Text(debugSnapshot).font(.system(.caption,design:.monospaced)).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading).padding()
                        }.navigationTitle("Débogage SoundLive")
                        .toolbar {
                            ToolbarItem(placement:.cancellationAction) { Button("Fermer") { showDebug = false } }
                            ToolbarItem(placement:.primaryAction) { Button("Copier") { UIPasteboard.general.string = debugSnapshot } }
                            ToolbarItem(placement:.bottomBar) { Button("Effacer") { agent.clearJournal() } }
                        }
                    }
                }
            }.interactiveDismissDisabled()
        }
        .sheet(isPresented: $showImage) {
            NavigationStack {
                Form {
                    Toggle("Transmission YUV optimisée", isOn: $fastYuv)
                    Picker("Objectif", selection: $lens) { ForEach(engine.lenses, id: \.self) { Text($0 == "ultra" ? "Ultra grand-angle" : $0 == "tele" ? "Téléobjectif" : "Grand-angle").tag($0) } }
                    Text("UYVY 4:2:2 si disponible, sinon BGRA. Désactive pour comparer le rendu et la latence.").font(.caption)
                    Section("Correction du flux NDI") {
                        Menu("Profils image") {
                            ForEach(["Standard","Concert","Mariage","Extérieur","Faible luminosité"], id: \.self) { name in
                                Button(name) { var p = correction; p.preset(name); brightness = p.brightness; contrast = p.contrast; saturation = p.saturation; gamma = p.gamma }
                            }
                        }
                        Text(String(format: "Luminosité : %+.0f %%", brightness*100))
                        Slider(value: $brightness,in: -0.25...0.25,step: 0.01)
                        Text(String(format: "Contraste : %.2f×", contrast)); Slider(value: $contrast,in: 0.5...1.5,step: 0.01)
                        Text(String(format: "Saturation : %.2f×", saturation)); Slider(value: $saturation,in: 0...2,step: 0.01)
                        Text(String(format: "Gamma : %.2f", gamma)); Slider(value: $gamma,in: 0.5...2,step: 0.01)
                        Toggle("Histogramme",isOn: Binding(get: { engine.histogramEnabled }, set: { engine.setHistogramEnabled($0) }))
                        Text("Les corrections modifient le flux NDI, pas l’aperçu caméra natif. L’histogramme mesure le flux corrigé en diffusion et l’aperçu caméra hors diffusion.").font(.caption)
                    }
                }.navigationTitle("Qualité d’image")
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Fermer") { showImage = false } } }
            }
        }
        .onReceive(engine.$remotePro) { value in pro = value }
        .sheet(isPresented: $showVisca) {
            NavigationStack {
                Form {
                    TextField("IPv4 tablette, IPv4 régie",text:$viscaController).keyboardType(.numbersAndPunctuation).autocorrectionDisabled().textInputAutocapitalization(.never).disabled(engine.viscaActive)
                    Text(engine.viscaActive ? "VISCA actif · UDP 52381" : "VISCA arrêté")
                    Text("Sépare les IP autorisées par une virgule. VISCA fonctionne sans ESP32 : zoom, mise au point et commandes caméra. Le dock est facultatif pour PAN/TILT.").font(.footnote).foregroundStyle(.secondary)
                    NavigationLink {
                        ESP32ManagementView()
                    } label: {
                        HStack {
                            Text("Gestion ESP32").fontWeight(.semibold)
                            Spacer()
                            Text("Non connecté").font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    if engine.viscaActive { Button("Arrêter VISCA",role:.destructive) {viscaAutoStart = false; engine.stopVisca()} }
                    else { Button("Activer VISCA") {viscaAutoStart = true; restoreVisca(); showVisca=false}.disabled(IOSViscaServer.privateIPs(viscaController.trimmingCharacters(in:.whitespacesAndNewlines)) == nil) }
                }.navigationTitle("PTZ / VISCA").toolbar {ToolbarItem(placement:.confirmationAction){Button("Fermer"){showVisca=false}}}
            }
        }
        .sheet(isPresented: $showPro) { ProPanel(settings: pro, cap: engine.capabilities) { settings in pro = settings; engine.applyPro(settings) } }
        .sheet(isPresented: $showTally) {
            NavigationStack {
                Form {
                    Toggle("Afficher le Tally", isOn: $tallyEnabled)
                    Toggle("Afficher le statut", isOn: $tallyText)
                    Toggle(CHHapticEngine.capabilitiesForHardware().supportsHaptics ? "Vibration à l’antenne" : "Vibration indisponible", isOn: $tallyVibrate).disabled(!CHHapticEngine.capabilitiesForHardware().supportsHaptics)
                    Picker("Épaisseur", selection: $tallyWidth) { ForEach([2,4,6,10], id: \.self) { Text("\($0) pt").tag($0) } }
                }.navigationTitle("Tally NDI").toolbar { ToolbarItem(placement: .confirmationAction) { Button("Fermer") { showTally = false } } }
            }
        }
    }
}

 

private final class DockMIDI: ObservableObject {
    private struct Pair: Equatable {
        let source: MIDIEndpointRef
        let destination: MIDIEndpointRef
        let name: String
        let isDock: Bool
    }

    @Published var status = "Non connecté"
    @Published var firmware = "—"
    @Published var soft = "—"
    @Published var response = ""
    @Published private(set) var inventory = ""
    @Published private(set) var connected = false
    private var client: MIDIClientRef = 0
    private var input: MIDIPortRef = 0
    private var output: MIDIPortRef = 0
    private var destination: MIDIEndpointRef = 0
    private var source: MIDIEndpointRef = 0
    private var buffer: [UInt8] = []
    private var lastPairs: [Pair]?
    private var candidates: [Pair] = []
    private var scanID = 0

    init() {
        MIDIClientCreateWithBlock("SoundLive Dock" as CFString, &client) { [weak self] _ in
            DispatchQueue.main.async { self?.refresh(force: false) }
        }
        MIDIOutputPortCreate(client,"Dock output" as CFString,&output)
        MIDIInputPortCreateWithBlock(client,"Dock input" as CFString,&input) { [weak self] list, context in
            var data: [UInt8] = []
            do {
                guard let offset = MemoryLayout<MIDIPacketList>.offset(of: \.packet) else { return }
                var packet = UnsafeRawPointer(list).advanced(by:offset).assumingMemoryBound(to:MIDIPacket.self)
                for _ in 0..<list.pointee.numPackets {
                    let count=Int(packet.pointee.length)
                    withUnsafeBytes(of:packet.pointee.data) { data.append(contentsOf:$0.prefix(count)) }
                    packet=UnsafePointer(MIDIPacketNext(packet))
                }
            }
            let endpoint = context.map { MIDIEndpointRef(truncatingIfNeeded: UInt(bitPattern: $0)) } ?? 0
            DispatchQueue.main.async {
                guard let self, self.source == endpoint else { return }
                self.receive(data)
            }
        }
    }
    deinit { if input != 0 { MIDIPortDispose(input) }; if output != 0 { MIDIPortDispose(output) }; if client != 0 { MIDIClientDispose(client) } }
    private func property(_ object: MIDIObjectRef, _ key: CFString) -> String {
        var value: Unmanaged<CFString>?
        MIDIObjectGetStringProperty(object,key,&value)
        return value?.takeRetainedValue() as String? ?? ""
    }
    private func devicePairs() -> [Pair] {
        var pairs: [Pair] = []
        for index in 0..<MIDIGetNumberOfDevices() {
            let device = MIDIGetDevice(index)
            guard device != 0 else { continue }
            var offline: Int32 = 0
            MIDIObjectGetIntegerProperty(device, kMIDIPropertyOffline, &offline)
            guard offline == 0 else { continue }
            let identity = [kMIDIPropertyDisplayName, kMIDIPropertyName, kMIDIPropertyModel, kMIDIPropertyManufacturer]
                .map { property(device, $0) }
            for index in 0..<MIDIDeviceGetNumberOfEntities(device) {
                let entity = MIDIDeviceGetEntity(device, index)
                guard MIDIEntityGetNumberOfSources(entity) > 0, MIDIEntityGetNumberOfDestinations(entity) > 0 else { continue }
                let incoming = MIDIEntityGetSource(entity, 0)
                let outgoing = MIDIEntityGetDestination(entity, 0)
                guard incoming != 0, outgoing != 0 else { continue }
                let names = identity + [entity, incoming, outgoing].flatMap {
                    [property($0, kMIDIPropertyDisplayName), property($0, kMIDIPropertyName)]
                }
                let isDock = names.contains { value in
                    ["SoundLive", "Espressif", "ESP32", "TinyUSB"].contains {
                        value.localizedCaseInsensitiveContains($0)
                    }
                }
                pairs.append(Pair(source: incoming, destination: outgoing,
                                  name: names.first { !$0.isEmpty } ?? "Périphérique MIDI", isDock: isDock))
            }
        }
        return pairs
    }
    func scan() { refresh(force: true) }

    private func refresh(force: Bool) {
        guard input != 0, output != 0 else {
            status = "Impossible d’ouvrir les ports Core MIDI"
            return
        }
        let pairs = devicePairs()
        let names = Array(Set(pairs.map(\.name))).sorted()
        inventory = names.isEmpty
            ? "Core MIDI : \(MIDIGetNumberOfSources()) entrée(s), \(MIDIGetNumberOfDestinations()) sortie(s)"
            : "Core MIDI : " + names.joined(separator: ", ")
        guard force || lastPairs != pairs else { return }
        lastPairs = pairs
        scanID += 1
        connected = false
        firmware = "—"; soft = "—"; response = ""
        disconnect()
        guard !pairs.isEmpty else {
            status = "Aucun périphérique MIDI bidirectionnel détecté par iOS"
            return
        }
        let known = pairs.filter(\.isDock)
        candidates = known.isEmpty && pairs.count == 1 ? pairs : known
        guard !candidates.isEmpty else {
            status = "Plusieurs interfaces MIDI détectées. Garde uniquement l’ESP32 sur le dock et relance la détection."
            return
        }
        probeNext(scan: scanID)
    }

    private func disconnect() {
        if source != 0 { MIDIPortDisconnectSource(input, source) }
        source = 0; destination = 0; buffer = []
    }

    private func probeNext(scan: Int) {
        disconnect()
        while !candidates.isEmpty {
            let pair = candidates.removeFirst()
            let context = UnsafeMutableRawPointer(bitPattern: Int(pair.source))
            guard MIDIPortConnectSource(input, pair.source, context) == noErr else { continue }
            source = pair.source; destination = pair.destination
            status = "Interface MIDI détectée · vérification du dock…"
            send("VERSION")
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { [weak self] in
                guard let self, self.scanID == scan, !self.connected else { return }
                self.probeNext(scan: scan)
            }
            return
        }
        status = "Interface MIDI détectée · aucune réponse VERSION de l’ESP32"
    }
    func send(_ command: String) {
        guard destination != 0 else { return }
        let bytes: [UInt8] = [0xf0,0x7d]+Array(command.utf8)+[0xf7]
        var list=MIDIPacketList()
        let result=withUnsafeMutablePointer(to:&list) { ptr -> OSStatus in
            let packet=MIDIPacketListInit(ptr)
            return bytes.withUnsafeBufferPointer { b in
                guard MIDIPacketListAdd(ptr,MemoryLayout<MIDIPacketList>.size,packet,0,b.count,b.baseAddress!) != nil else { return -1 }
                return MIDISend(output,destination,ptr)
            }
        }
        if result != 0 { status="Erreur MIDI \\(result)" }
    }
    private func receive(_ data: [UInt8]) {
        for byte in data {
            if byte==0xf0 { buffer=[byte] }
            else if !buffer.isEmpty {
                buffer.append(byte)
                if byte==0xf7 {
                    if buffer.count>3,buffer[1]==0x7d {
                        let line=String(decoding:buffer.dropFirst(2).dropLast(),as:UTF8.self)
                        response=line
                        let fields = line.split(separator: " ")
                        if fields.count == 3, fields[0] == "VERSION", fields[2] == "USB_OTA",
                           let version = Int(fields[1]), version > 0 {
                            firmware = "V\(version)"
                            connected = true
                            status = "ESP32 connecté par USB"
                            send("SOFT_VERSION")
                        }
                        if connected, fields.count == 3, fields[0] == "OK", fields[1] == "SOFT_VERSION",
                           let version = Int(fields[2]), version > 0 { soft = "V\(version)" }
                    }
                    buffer=[]
                } else if buffer.count>512 { buffer=[] }
            }
        }
    }
}
private struct ESP32ManagementView: View {
    @StateObject private var dock=DockMIDI()
    var body: some View {
        Form {
            Section("Connexion USB MIDI") {
                Text(dock.status)
                Text(dock.inventory).font(.caption)
                Button("Détecter ESP32") { dock.scan() }
                Button("Lire STATUS") { dock.send("STATUS") }.disabled(!dock.connected)
                Text(dock.response).font(.caption)
            }
            Section("FIRM — Firmware") { LabeledContent("Version actuelle",value:dock.firmware) }
            Section("SOFT — Logiciel embarqué") { LabeledContent("Version actuelle",value:dock.soft) }
            Section("Diagnostic") {
                Button("Désarmer") { dock.send("DISARM") }.disabled(!dock.connected)
                Text("Validation du transport USB avant activation des moteurs et mises à jour iOS.").font(.footnote)
            }
        }.navigationTitle("Gestion ESP32").onAppear { dock.scan() }
    }
}
