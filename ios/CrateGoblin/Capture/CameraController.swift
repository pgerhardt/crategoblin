import AVFoundation
import CoreImage
import CoreLocation
import UIKit

/// One record the phone saw: its sharpest frame as a JPEG and when it was in view.
struct SeenCover {
    let seq: Int
    let t: Double
    let sharpness: Double
    let jpeg: Data
    /// more views of the same cover, spread over the time it was in view, in sending order,
    /// kept in case the box asks (the first may have the cover or title cut off)
    var spares: [Data] = []
}

/// A frame kept while its cover is in view.
private struct Candidate {
    let sharp: Double
    let jpeg: Data
    let signature: [Float]
    let t: Double
}

/// Films the crate to a file (HEVC, SDR) and, at the same time, spots each new cover
/// from about 10 frames a second and hands over its sharpest frame.
///
/// One AVCaptureVideoDataOutput feeds both an AVAssetWriter (every frame) and the
/// analysis (every Nth frame, on its own queue, skipped while the last one is still
/// being worked on so the recording never waits).
final class CameraController: NSObject, ObservableObject {
    let session = AVCaptureSession()
    @Published var running = false
    @Published var recording = false
    @Published var covers = 0
    @Published var error: String?
    @Published var formatLabel = ""
    @Published var torchOn = false
    @Published var hasUltraWide = false

    var onCover: ((SeenCover) -> Void)?
    var segmenterSettings = SegmenterSettings()
    let analyzer = FrameAnalyzer()

    private let captureQueue = DispatchQueue(label: "cg.capture", qos: .userInitiated)
    private let analysisQueue = DispatchQueue(label: "cg.analysis", qos: .userInitiated)
    private let output = AVCaptureVideoDataOutput()
    private var device: AVCaptureDevice?
    private var fps: Double = 60
    private var lens = "0.5"

    // recording state (captureQueue)
    private var writer: AVAssetWriter?
    private var writerInput: AVAssetWriterInput?
    private var startPTS: CMTime?
    private var frameCount = 0
    private var analyseEvery = 6
    private var analysing = false
    private var stopping: ((URL?, Double) -> Void)?
    private var fileURL: URL?
    private var lastT: Double = 0

    // analysis state (analysisQueue)
    private var segmenter = CoverSegmenter()
    private var index = 0
    private var seq = 0
    /// frame index -> the sharpest frames of the cover still open
    private var candidates: [Int: Candidate] = [:]
    /// frames kept per open cover: the sharpest in each `slot` seconds, at most this many
    private let keep = 12
    private let slot = 0.3
    /// extra views handed over per cover (the box's hello can change it)
    var spareCount = 4

    // MARK: setup

    /// The back camera as one device that covers 0.5x and 1x (it switches lenses by zoom,
    /// and to the ultra wide for close focus), else the plain wide camera.
    private static func backCamera() -> AVCaptureDevice? {
        for type in [AVCaptureDevice.DeviceType.builtInTripleCamera, .builtInDualWideCamera,
                     .builtInWideAngleCamera] {
            if let d = AVCaptureDevice.default(type, for: .video, position: .back) { return d }
        }
        return nil
    }

    func configure(quality: String, lens: String) {
        captureQueue.async { [self] in
            self.lens = lens
            session.beginConfiguration()
            defer { session.commitConfiguration() }
            session.inputs.forEach { session.removeInput($0) }
            guard let cam = Self.backCamera(),
                  let input = try? AVCaptureDeviceInput(device: cam),
                  session.canAddInput(input)
            else {
                DispatchQueue.main.async { self.error = "No camera" }
                return
            }
            session.addInput(input)
            device = cam
            let (w, h, rate): (Int32, Int32, Double) = switch quality {
            case "1080p60": (1920, 1080, 60)
            case "4k30": (3840, 2160, 30)
            default: (3840, 2160, 60)
            }
            pick(cam, width: w, height: h, fps: rate)
            applyLens(cam)
            DispatchQueue.main.async { self.torchOn = false }
            if session.outputs.isEmpty {
                output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String:
                                            kCVPixelFormatType_420YpCbCr8BiPlanarFullRange]
                output.alwaysDiscardsLateVideoFrames = false
                output.setSampleBufferDelegate(self, queue: captureQueue)
                if session.canAddOutput(output) { session.addOutput(output) }
            }
        }
    }

    /// The 8-bit (SDR) format of this size with the highest rate up to `fps`.
    private func pick(_ cam: AVCaptureDevice, width: Int32, height: Int32, fps want: Double) {
        let fits = cam.formats.filter { f in
            let d = CMVideoFormatDescriptionGetDimensions(f.formatDescription)
            let sub = CMFormatDescriptionGetMediaSubType(f.formatDescription)
            return d.width == width && d.height == height
                && (sub == kCVPixelFormatType_420YpCbCr8BiPlanarFullRange
                    || sub == kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)
        }
        func best(_ f: AVCaptureDevice.Format) -> Double {
            f.videoSupportedFrameRateRanges.map { min($0.maxFrameRate, want) }.max() ?? 0
        }
        guard let format = fits.max(by: { best($0) < best($1) }) else { return }
        let rate = best(format)
        do {
            try cam.lockForConfiguration()
            cam.activeFormat = format
            let dur = CMTime(value: 1, timescale: CMTimeScale(rate))
            cam.activeVideoMinFrameDuration = dur
            cam.activeVideoMaxFrameDuration = dur
            if cam.isFocusModeSupported(.continuousAutoFocus) { cam.focusMode = .continuousAutoFocus }
            if cam.isExposureModeSupported(.continuousAutoExposure) {
                cam.exposureMode = .continuousAutoExposure
            }
            if cam.isAutoFocusRangeRestrictionSupported { cam.autoFocusRangeRestriction = .near }
            cam.unlockForConfiguration()
            fps = rate
            DispatchQueue.main.async {
                self.formatLabel = "\(height == 2160 ? "4K" : "HD")\(Int(rate))"
            }
        } catch {
            DispatchQueue.main.async { self.error = "Camera: \(error.localizedDescription)" }
        }
    }

    /// Zoom factor of the device for a lens: on a multi-camera device 1.0 is the ultra wide
    /// and the first switch-over factor is the wide (1x) camera.
    private func zoom(_ cam: AVCaptureDevice, for lens: String) -> CGFloat {
        let wide = cam.virtualDeviceSwitchOverVideoZoomFactors.first.map { CGFloat($0.doubleValue) }
        guard let oneX = wide else { return 1 }  // no ultra wide: 1x only
        return lens == "0.5" ? 1 : oneX
    }

    private func applyLens(_ cam: AVCaptureDevice) {
        let hasWide = !cam.virtualDeviceSwitchOverVideoZoomFactors.isEmpty
        let z = min(max(zoom(cam, for: lens), cam.minAvailableVideoZoomFactor),
                    cam.activeFormat.videoMaxZoomFactor)
        if (try? cam.lockForConfiguration()) != nil {
            cam.videoZoomFactor = z
            cam.unlockForConfiguration()
        }
        DispatchQueue.main.async { self.hasUltraWide = hasWide }
    }

    /// Switch lens; works while filming too (the zoom moves smoothly).
    func setLens(_ lens: String) {
        captureQueue.async { [self] in
            self.lens = lens
            guard let cam = device else { return }
            let z = min(max(zoom(cam, for: lens), cam.minAvailableVideoZoomFactor),
                        cam.activeFormat.videoMaxZoomFactor)
            if (try? cam.lockForConfiguration()) != nil {
                cam.ramp(toVideoZoomFactor: z, withRate: 8)
                cam.unlockForConfiguration()
            }
        }
    }

    func setTorch(_ on: Bool) {
        captureQueue.async { [self] in
            guard let cam = device, cam.hasTorch, cam.isTorchAvailable else { return }
            if (try? cam.lockForConfiguration()) != nil {
                if on { try? cam.setTorchModeOn(level: 0.6) } else { cam.torchMode = .off }
                cam.unlockForConfiguration()
            }
            let now = cam.torchMode == .on
            DispatchQueue.main.async { self.torchOn = now }
        }
    }

    func start() {
        captureQueue.async { [self] in
            if !session.isRunning { session.startRunning() }
            DispatchQueue.main.async { self.running = self.session.isRunning }
        }
    }

    func stop() {
        captureQueue.async { [self] in
            if session.isRunning && writer == nil { session.stopRunning() }
            DispatchQueue.main.async { self.running = false; self.torchOn = false }
        }
    }

    // MARK: recording

    /// Start filming a crate into `url`.
    func startRecording(to url: URL, location: CLLocation?) {
        analysisQueue.sync {
            segmenter = CoverSegmenter(settings: segmenterSettings)
            index = 0; seq = 0; candidates = [:]
        }
        captureQueue.async { [self] in
            try? FileManager.default.removeItem(at: url)
            guard let w = try? AVAssetWriter(outputURL: url, fileType: .mov) else {
                DispatchQueue.main.async { self.error = "Cannot write the video file" }
                return
            }
            var settings = output.recommendedVideoSettings(forVideoCodecType: .hevc,
                                                            assetWriterOutputFileType: .mov)
                ?? output.recommendedVideoSettingsForAssetWriter(writingTo: .mov)
            settings?[AVVideoColorPropertiesKey] = nil
            let input = AVAssetWriterInput(mediaType: .video, outputSettings: settings)
            input.expectsMediaDataInRealTime = true
            input.transform = CGAffineTransform(rotationAngle: .pi / 2)  // stored like the Camera app
            guard w.canAdd(input) else { return }
            w.add(input)
            w.metadata = Self.metadata(location: location)
            writer = w; writerInput = input; startPTS = nil; frameCount = 0
            fileURL = url
            analyseEvery = max(1, Int((fps / segmenterSettings.fps).rounded()))
            DispatchQueue.main.async { self.recording = true; self.covers = 0 }
        }
    }

    /// Stop filming; `done(file, seconds, covers)` on the main queue once the file is
    /// finished and the last cover has been handed over (`covers`: how many in all).
    func stopRecording(done: @escaping @MainActor (URL?, Double, Int) -> Void) {
        captureQueue.async { [self] in
            guard let w = writer else {
                DispatchQueue.main.async { MainActor.assumeIsolated { done(nil, 0, 0) } }
                return
            }
            writer = nil
            let seconds = lastT
            writerInput?.markAsFinished()
            let url = fileURL
            w.finishWriting {
                self.analysisQueue.async {
                    for s in self.segmenter.finish() { self.hand(s) }
                    self.candidates = [:]
                    let total = self.seq
                    DispatchQueue.main.async {
                        self.recording = false
                        MainActor.assumeIsolated {
                            done(w.status == .completed ? url : nil, seconds, total)
                        }
                    }
                }
            }
        }
    }

    static func metadata(location: CLLocation?) -> [AVMetadataItem] {
        var items: [AVMetadataItem] = []
        let date = AVMutableMetadataItem()
        date.identifier = .quickTimeMetadataCreationDate
        let f = ISO8601DateFormatter()
        f.timeZone = .current
        f.formatOptions = [.withInternetDateTime]
        date.value = f.string(from: Date()) as NSString
        items.append(date)
        if let loc = location {
            let item = AVMutableMetadataItem()
            item.identifier = .quickTimeMetadataLocationISO6709
            item.value = String(format: "%+08.4f%+09.4f/", loc.coordinate.latitude,
                                loc.coordinate.longitude) as NSString
            items.append(item)
        }
        return items
    }

    // MARK: covers (analysisQueue)

    private func analyse(_ buffer: CVPixelBuffer, t: Double) {
        let (sig, sharp) = analyzer.analyse(buffer)
        guard !sig.isEmpty else { return }
        let i = index
        index += 1
        let done = segmenter.add(AnalysedFrame(index: i, t: t, signature: sig, sharpness: sharp))
        // Keep this frame's picture if it is the sharpest yet in its time slot of the run it
        // is in: frames spread over the time the cover is in view, not six neighbours.
        let run = segmenter.runIndexes
        let kept = candidates.filter { run.contains($0.key) }
        let mySlot = Int(t / slot)
        let rival = kept.first { Int($0.value.t / slot) == mySlot }
        let better = rival.map { sharp > $0.value.sharp } ?? true
        if better, kept.count < keep || rival != nil
            || sharp > (kept.values.map(\.sharp).min() ?? 0),
           let jpeg = analyzer.jpeg(buffer) {
            if let r = rival { candidates[r.key] = nil }
            candidates[i] = Candidate(sharp: sharp, jpeg: jpeg, signature: sig, t: t)
        }
        if let s = done { hand(s) }
        // forget pictures of covers reported; keep one per slot and at most `keep` per set
        for set in [segmenter.groupIndexes, segmenter.runIndexes] {
            var bySlot: [Int: (Int, Double)] = [:]
            for (k, c) in candidates where set.contains(k) {
                let s = Int(c.t / slot)
                if let have = bySlot[s], have.1 >= c.sharp { candidates[k] = nil; continue }
                if let have = bySlot[s] { candidates[have.0] = nil }
                bySlot[s] = (k, c.sharp)
            }
            let mine = candidates.filter { set.contains($0.key) }
                .sorted { $0.value.sharp > $1.value.sharp }
            for (k, _) in mine.dropFirst(keep) { candidates[k] = nil }
        }
        let open = segmenter.groupIndexes.union(segmenter.runIndexes)
        candidates = candidates.filter { open.contains($0.key) }
    }

    /// Up to `spareCount` other views: the cover's time in view split into that many
    /// slices, the sharpest frame of each (at least 0.3 s from the sent one and half as
    /// sharp). Sent in this order: the most differently framed first (a cover cut off in one
    /// frame is often whole in another), then the sharpest.
    private func spares(_ all: Dictionary<Int, Candidate>.Values, besides picked: Candidate)
        -> [Data] {
        let pool = all.filter { abs($0.t - picked.t) >= 0.3 && $0.sharp >= picked.sharp * 0.5 }
        guard spareCount > 0, let t0 = pool.map(\.t).min(), let t1 = pool.map(\.t).max() else {
            return []
        }
        let width = max((t1 - t0) / Double(spareCount), 0.001)
        var chosen: [Candidate] = []
        for k in 0..<spareCount {
            let lo = t0 + Double(k) * width
            let hi = k == spareCount - 1 ? t1 + 1 : lo + width
            if let best = pool.filter({ $0.t >= lo && $0.t < hi }).max(by: { $0.sharp < $1.sharp }) {
                chosen.append(best)
            }
        }
        guard let first = chosen.max(by: { Self.distance($0.signature, picked.signature)
                                           < Self.distance($1.signature, picked.signature) })
        else { return [] }
        let rest = chosen.filter { $0.t != first.t }.sorted { $0.sharp > $1.sharp }
        return ([first] + rest).map(\.jpeg)
    }

    private static func distance(_ a: [Float], _ b: [Float]) -> Float {
        zip(a, b).reduce(0) { $0 + abs($1.0 - $1.1) }
    }

    private func hand(_ s: CoverSegment) {
        // the best frame's picture, else the sharpest one kept from that cover
        let mine = candidates.filter { (s.firstIndex...s.lastIndex).contains($0.key) }
        let pick = candidates[s.bestIndex] ?? mine.max { $0.value.sharp < $1.value.sharp }?.value
        guard let picked = pick else { return }
        let cover = SeenCover(seq: seq, t: s.tBest, sharpness: picked.sharp, jpeg: picked.jpeg,
                              spares: spares(mine.values, besides: picked))
        seq += 1
        DispatchQueue.main.async { self.covers += 1 }
        onCover?(cover)
    }
}

extension CameraController: AVCaptureVideoDataOutputSampleBufferDelegate {
    func captureOutput(_ output: AVCaptureOutput, didOutput sample: CMSampleBuffer,
                       from connection: AVCaptureConnection) {
        guard let w = writer, let input = writerInput else { return }
        let pts = CMSampleBufferGetPresentationTimeStamp(sample)
        if startPTS == nil {
            guard w.startWriting() else {
                DispatchQueue.main.async { self.error = "Recording failed to start" }
                writer = nil
                return
            }
            w.startSession(atSourceTime: pts)
            startPTS = pts
        }
        if input.isReadyForMoreMediaData { input.append(sample) }
        let t = CMTimeGetSeconds(CMTimeSubtract(pts, startPTS!))
        lastT = t
        frameCount += 1
        guard frameCount % analyseEvery == 0, !analysing,
              let buffer = CMSampleBufferGetImageBuffer(sample) else { return }
        analysing = true
        analysisQueue.async { [self] in
            analyse(buffer, t: t)
            captureQueue.async { self.analysing = false }
        }
    }
}
