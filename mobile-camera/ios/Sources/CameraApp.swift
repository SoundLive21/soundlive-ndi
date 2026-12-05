import SwiftUI
import AVFoundation
import UIKit

@main struct CameraApp: App {
    var body: some Scene { WindowGroup { CameraScreen() } }
}

final class CameraEngine: NSObject, ObservableObject, AVCaptureVideoDataOutputSampleBufferDelegate, AVCaptureAudioDataOutputSampleBufferDelegate {
    let session = AVCaptureSession()
    private let queue = DispatchQueue(label: "soundlive.capture")
    private var sender: OpaquePointer?
    private var videoOutput = AVCaptureVideoDataOutput()
    private var audioOutput = AVCaptureAudioDataOutput()
    private var micInput: AVCaptureDeviceInput?
    private var microphone = false
    private var fps = 25
    private var ready = false
    private var lastTime: CMTime = .invalid
    @Published var live = false
    @Published var status = "Hors diffusion"
    private func report(_ s: String) { DispatchQueue.main.async { self.status = s } }
    func configure(front: Bool, portrait: Bool, high: Bool, rate: Int) {
        AVCaptureDevice.requestAccess(for: .video) { granted in
            guard granted else { self.report("Autorisation caméra refusée"); return }
            self.queue.async {
                self.ready = false
                self.session.beginConfiguration()
                for input in self.session.inputs where input !== self.micInput { self.session.removeInput(input) }
                if self.session.outputs.contains(self.videoOutput) { self.session.removeOutput(self.videoOutput) }
                let preset: AVCaptureSession.Preset = high ? .hd1920x1080 : .hd1280x720
                if self.session.canSetSessionPreset(preset) { self.session.sessionPreset = preset }
                guard let device = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: front ? .front : .back),
                      let input = try? AVCaptureDeviceInput(device: device),
                      self.session.canAddInput(input) else {
                    self.session.commitConfiguration(); self.report("Caméra indisponible"); return
                }
                self.session.addInput(input)
                self.videoOutput.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
                self.videoOutput.alwaysDiscardsLateVideoFrames = true
                self.videoOutput.setSampleBufferDelegate(self, queue: self.queue)
                guard self.session.canAddOutput(self.videoOutput) else {
                    self.session.commitConfiguration(); self.report("Sortie vidéo indisponible"); return
                }
                self.session.addOutput(self.videoOutput)
                if let c = self.videoOutput.connection(with: .video), c.isVideoOrientationSupported {
                    c.videoOrientation = portrait ? .portrait : .landscapeRight
                    if c.isVideoMirroringSupported { c.automaticallyAdjustsVideoMirroring = false; c.isVideoMirrored = false }
                }
                self.fps = rate
                self.lastTime = .invalid
                self.session.commitConfiguration()
                do {
                    try device.lockForConfiguration()
                    if device.activeFormat.videoSupportedFrameRateRanges.contains(where: { $0.minFrameRate <= Double(rate) && $0.maxFrameRate >= Double(rate) }) {
                        device.activeVideoMinFrameDuration = CMTime(value: 1, timescale: Int32(rate))
                        device.activeVideoMaxFrameDuration = CMTime(value: 1, timescale: Int32(rate))
                    }
                    device.unlockForConfiguration()
                } catch { self.report("Cadence caméra non garantie") }
                if !self.session.isRunning { self.session.startRunning() }
                self.ready = true
            }
        }
    }
    func start(name: String, audio: Bool) {
        let clean = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else { report("Nom requis"); return }
        queue.async {
            guard self.sender == nil, self.ready else { self.report("Caméra non prête"); return }
            self.sender = clean.withCString { sl_open($0) }
            guard self.sender != nil else { self.report("Initialisation NDI impossible"); return }
            DispatchQueue.main.async { self.live = true; self.status = "EN DIRECT" }
            self.setMicrophone(audio)
        }
    }
    func stop() {
        queue.async {
            self.removeMic()
            if let s = self.sender { sl_close(s) }
            self.sender = nil
            DispatchQueue.main.async { self.live = false; self.status = "Hors diffusion" }
        }
    }
    func suspend() {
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
                    defer { self.session.commitConfiguration() }
                    guard self.session.canAddInput(input), self.session.canAddOutput(self.audioOutput) else { self.report("Micro indisponible"); return }
                    self.session.addInput(input); self.micInput = input
                    self.audioOutput.setSampleBufferDelegate(self, queue: self.queue)
                    self.session.addOutput(self.audioOutput)
                    self.microphone = true
                    sl_mute(self.sender, 0)
                } catch { self.report("Micro : " + error.localizedDescription) }
            }
        }
    }
    private func removeMic() {
        microphone = false
        if let s = sender { sl_mute(s, 1) }
        session.beginConfiguration()
        if let i = micInput { session.removeInput(i); micInput = nil }
        if session.outputs.contains(audioOutput) { session.removeOutput(audioOutput) }
        session.commitConfiguration()
        try? AVAudioSession.sharedInstance().setActive(false)
    }
    func poll() {
        queue.async { if let s = self.sender { self.report("EN DIRECT • \(sl_connections(s)) récepteur(s)") } }
    }
    func captureOutput(_ output: AVCaptureOutput, didOutput sample: CMSampleBuffer, from connection: AVCaptureConnection) {
        guard let s = sender else { return }
        if output === videoOutput {
            let time = CMSampleBufferGetPresentationTimeStamp(sample)
            if lastTime.isValid && CMTimeGetSeconds(time - lastTime) < 0.9 / Double(fps) { return }
            lastTime = time
            guard let image = CMSampleBufferGetImageBuffer(sample) else { return }
            CVPixelBufferLockBaseAddress(image, .readOnly)
            defer { CVPixelBufferUnlockBaseAddress(image, .readOnly) }
            guard let p = CVPixelBufferGetBaseAddress(image) else { return }
            _ = sl_video(s, p.assumingMemoryBound(to: UInt8.self), Int32(CVPixelBufferGetWidth(image)), Int32(CVPixelBufferGetHeight(image)), Int32(CVPixelBufferGetBytesPerRow(image)), Int32(fps))
        } else if output === audioOutput && microphone {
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
            data.withUnsafeBufferPointer { _ = sl_audio(s, $0.baseAddress, Int32(frames), Int32(channels), Int32(format.sampleRate)) }
        }
    }
}

struct CameraPreview: UIViewRepresentable {
    let session: AVCaptureSession
    let portrait: Bool
    final class Surface: UIView {
        override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }
        var preview: AVCaptureVideoPreviewLayer { layer as! AVCaptureVideoPreviewLayer }
    }
    func makeUIView(context: Context) -> Surface {
        let v = Surface(); v.preview.session = session; v.preview.videoGravity = .resizeAspect; return v
    }
    func updateUIView(_ v: Surface, context: Context) {
        if let c = v.preview.connection, c.isVideoOrientationSupported { c.videoOrientation = portrait ? .portrait : .landscapeRight }
    }
}
struct CameraScreen: View {
    @StateObject private var engine = CameraEngine()
    @Environment(\.scenePhase) private var phase
    @State private var name = "SoundLive iPhone"
    @State private var portrait = true
    @State private var front = false
    @State private var mic = false
    @State private var high = false
    @State private var rate = 25
    private let timer = Timer.publish(every: 1, on: .main, in: .common).autoconnect()
    private func refresh() { engine.configure(front: front, portrait: portrait, high: high, rate: rate) }
    var body: some View {
        VStack(spacing: 10) {
            Text("SOUNDLIVE / CAMERA").font(.title2.bold())
            TextField("Nom de la source", text: $name).textFieldStyle(.roundedBorder).disabled(engine.live)
            CameraPreview(session: engine.session, portrait: portrait).frame(maxWidth: .infinity, maxHeight: .infinity).background(.black)
            HStack { Toggle("Portrait", isOn: $portrait); Toggle("Avant", isOn: $front); Toggle("Micro", isOn: $mic) }.font(.caption)
            HStack {
                Picker("Résolution", selection: $high) { Text("720p").tag(false); Text("1080p").tag(true) }.pickerStyle(.segmented)
                Picker("FPS", selection: $rate) { Text("25").tag(25); Text("30").tag(30) }.pickerStyle(.segmented)
            }
            Text(engine.status).foregroundStyle(engine.live ? .green : .secondary)
            Button(engine.live ? "Arrêter la diffusion" : "Démarrer la diffusion") {
                if engine.live { engine.stop() } else { engine.start(name: name, audio: mic) }
            }.buttonStyle(.borderedProminent).tint(.red)
            Link("NDI® is a registered trademark of Vizrt NDI AB.", destination: URL(string: "https://ndi.video/")!).font(.caption2)
        }.padding().preferredColorScheme(.dark)
            .onAppear { refresh(); UIApplication.shared.isIdleTimerDisabled = true }
            .onDisappear { engine.suspend(); UIApplication.shared.isIdleTimerDisabled = false }
            .onChange(of: portrait) { _ in refresh() }
            .onChange(of: front) { _ in refresh() }
            .onChange(of: high) { _ in refresh() }
            .onChange(of: rate) { _ in refresh() }
            .onChange(of: mic) { engine.setMicrophone($0) }
            .onChange(of: phase) { p in if p == .background { engine.suspend() } else if p == .active { refresh() } }
            .onReceive(timer) { _ in engine.poll() }
    }
}
