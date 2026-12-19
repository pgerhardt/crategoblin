import AVFoundation
import CoreLocation
import SwiftUI
import UIKit
import UserNotifications

/// The store visit and the crate being filmed: ties the camera, the box and the uploads
/// together for the screens.
@MainActor
final class LiveSession: NSObject, ObservableObject, CLLocationManagerDelegate {
    static let shared = LiveSession()

    @Published var hello: Hello?
    @Published var visit: VisitInfo?
    @Published var status = "Connecting to the box…"
    @Published var kind = "lp"
    @Published var current: UUID?            // the crate being filmed
    @Published var watching: UUID?           // the crate whose records are shown
    @Published var records: [CrateRecord] = []
    @Published var finds: [CrateRecord] = []  // newest first, this visit
    @Published var banner: CrateRecord?
    @Published var started: Date?

    let camera = CameraController()
    let store = CrateStore.shared
    let uploader = Uploader.shared
    private let location = CLLocationManager()
    private var lastLocation: CLLocation?
    private var poller: Task<Void, Never>?
    private var seenFinds: Set<String> = []
    private var handed = Int.max             // covers the camera handed (known at stop)
    private var kept = 0                     // ... and how many are saved as stills
    private var stopWaiting: (() -> Void)?
    private var filling: UUID?               // the crate the camera's covers go into
    private let ocrQueue = DispatchQueue(label: "cg.ocr", qos: .utility)

    override init() {
        super.init()
        location.delegate = self
        location.desiredAccuracy = kCLLocationAccuracyHundredMeters
        camera.onCover = { [weak self] cover in
            self?.ocrQueue.async {
                let text = Settings.shared.readText ? TextReader.lines(in: cover.jpeg) : []
                Task { @MainActor in self?.keep(cover, text: text) }
            }
        }
    }

    // MARK: box

    func connect() async {
        do {
            let h = try await API.shared.hello()
            hello = h
            visit = h.visit
            camera.segmenterSettings = SegmenterSettings(
                fps: h.segment.analysis_fps, stillThreshold: h.segment.still_threshold,
                mergeThreshold: h.segment.merge_threshold,
                minSeconds: h.segment.min_segment_seconds,
                bestFrameTrim: h.segment.best_frame_trim)
            camera.analyzer.analysisWidth = h.segment.analysis_width
            camera.analyzer.stillLongSide = h.still.long_side
            camera.analyzer.stillQuality = h.still.quality
            if let k = h.spares { camera.spareCount = max(0, min(k, 8)) }
            status = "Box ready"
        } catch {
            status = "Box not reached: \(error.localizedDescription)"
        }
    }

    func startVisit(name: String) async {
        location.requestWhenInUseAuthorization()
        location.requestLocation()
        try? await Task.sleep(nanoseconds: 1_500_000_000)  // a moment for a location fix
        do {
            visit = try await API.shared.startVisit(
                name: name, lat: lastLocation?.coordinate.latitude,
                lon: lastLocation?.coordinate.longitude)
            finds = []
            seenFinds = []
            // the store's name comes from the box a few seconds later
            try? await Task.sleep(nanoseconds: 6_000_000_000)
            await connect()
        } catch {
            status = "Visit not started: \(error.localizedDescription)"
        }
    }

    func endVisit() async {
        guard let v = visit else { return }
        try? await API.shared.endVisit(v.id)
        visit = nil
    }

    // MARK: filming

    func toggleRecording() {
        if camera.recording { stopCrate() } else { startCrate() }
    }

    private func startCrate() {
        var crate = Crate(id: UUID(), kind: kind, visitId: visit?.id, started: Date())
        crate.visitChecked = false
        store.add(crate)
        current = crate.id
        filling = crate.id
        watching = crate.id
        records = []
        handed = .max
        kept = 0
        let name = "\(crate.id.uuidString).mov"
        location.requestLocation()
        camera.startRecording(to: CrateStore.videosDir.appendingPathComponent(name),
                              location: lastLocation)
        store.update(crate.id) { $0.videoFile = name }
        started = Date()
        UIApplication.shared.isIdleTimerDisabled = true
        poll()
        // Filming starts at once; meanwhile ask the box which visit is open, in case it was
        // ended on the web. The crate goes to the box only after that answer (or a failure).
        Task {
            let before = visit?.id
            await connect()
            let ended = visit?.id != before
            store.update(crate.id) { c in
                if ended && c.serverId == nil { c.visitId = self.visit?.id }
                c.visitChecked = true
            }
            uploader.pump()
        }
    }

    private func stopCrate() {
        guard let id = current else { return }
        camera.stopRecording { [weak self] url, seconds, covers in
            guard let self else { return }
            self.handed = covers
            self.store.update(id) { c in
                c.seconds = seconds
                if url == nil { c.videoFile = nil }
            }
            // the last cover's still may still be read: end the crate once it is kept
            self.whenAllKept { [weak self] in
                self?.store.update(id) { $0.ended = true }
                self?.uploader.pump()
            }
            self.current = nil
            self.started = nil
            UIApplication.shared.isIdleTimerDisabled = false
            if let v = self.visit {
                self.visit = VisitInfo(id: v.id, name: v.name, named: v.named,
                                       started: v.started, crates: v.crates + 1, finds: v.finds)
            }
        }
    }

    private func whenAllKept(_ then: @escaping () -> Void) {
        if kept >= handed { then() } else { stopWaiting = then }
    }

    private func keep(_ cover: SeenCover, text: [String]) {
        guard let id = filling else { return }
        let file = CrateStore.stillFile(id, cover.seq)
        do {
            try cover.jpeg.write(to: file, options: .atomic)
            var spares = 0
            for (k, data) in cover.spares.enumerated() {  // alt 1, 2, ... in sending order
                guard (try? data.write(to: CrateStore.spareFile(id, cover.seq, alt: k + 1),
                                       options: .atomic)) != nil else { break }
                spares = k + 1
            }
            store.update(id) {
                var item = StillItem(seq: cover.seq, t: cover.t,
                                     sharpness: cover.sharpness, text: text)
                item.spareCount = spares
                $0.stills.append(item)
            }
        } catch {
            status = "Could not keep a picture: \(error.localizedDescription)"
        }
        kept += 1
        if kept >= handed, let then = stopWaiting { stopWaiting = nil; then() }
        uploader.pump()
    }

    // MARK: what the box has named

    func poll() {
        poller?.cancel()
        poller = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refresh()
                try? await Task.sleep(nanoseconds: 3_000_000_000)
            }
        }
    }

    func refresh() async {
        guard let id = watching, let crate = store.crate(id), let sid = crate.serverId else {
            return
        }
        guard let state = try? await API.shared.crate(sid) else { return }
        records = state.records
        // records the box wants a second picture of: send the spare if there is one
        let wanted = Set((state.want ?? []).map(\.seq))
        if !wanted.isEmpty {
            store.update(id) { c in
                // each time the box names a seq again: the next view not yet sent, if any
                for i in c.stills.indices where wanted.contains(c.stills[i].seq)
                    && c.stills[i].spareWanted != true
                    && c.stills[i].sparesDone < c.stills[i].sparesKept {
                    c.stills[i].spareWanted = true
                }
            }
            uploader.pump()
        }
        // a possible find still being checked is shown quietly; only a confirmed one buzzes
        for r in state.records where r.find && r.checking != true && !seenFinds.contains(r.url) {
            seenFinds.insert(r.url)
            finds.insert(r, at: 0)
            announce(r)
        }
        if state.status != "live" && current != id { poller?.cancel() }
    }

    private func announce(_ r: CrateRecord) {
        banner = r
        UINotificationFeedbackGenerator().notificationOccurred(.success)
        Task {
            try? await Task.sleep(nanoseconds: 6_000_000_000)
            if banner == r { banner = nil }
        }
        // in the background: a local notification, unless the box's alerts already bring it
        if UIApplication.shared.applicationState != .active, Alerts.shared.boxHasAlerts != true {
            let content = UNMutableNotificationContent()
            content.title = "\(r.badge.isEmpty ? (r.tier ?? "find").capitalized : r.badge) · \(r.money)"
            content.body = "\(r.title ?? "?"), \(r.artist ?? "?")"
            content.sound = .default
            UNUserNotificationCenter.current().add(
                UNNotificationRequest(identifier: r.url, content: content, trigger: nil))
        }
    }

    // MARK: location

    nonisolated func locationManager(_ m: CLLocationManager, didUpdateLocations l: [CLLocation]) {
        Task { @MainActor in self.lastLocation = l.last }
    }

    nonisolated func locationManager(_ m: CLLocationManager, didFailWithError error: Error) {}
}
