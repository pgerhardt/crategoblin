import Foundation
import Network
import UIKit

/// Sends each crate's stills, its end, and later its full video to the box.
///
/// While the app is open, stills go straight out (a few at a time) so a record is on the
/// box within a second of being seen. Whatever is still waiting when the app goes to the
/// background is handed to a background URLSession, which iOS keeps sending with the
/// phone locked. The box takes each still once per seq, so sending twice is harmless.
/// The full video goes only on Wi-Fi (unless allowed on cellular), in small pieces, one
/// video at a time, and only once every still and end of every crate is on the box, so a
/// weak store signal is never shared between the video and the stills.
@MainActor
final class Uploader: NSObject, ObservableObject {
    static let shared = Uploader()
    static let backgroundID = "com.crategoblin.upload"

    @Published var online = true
    @Published var onWiFi = false
    @Published var lastError: String?
    /// Bytes of the piece being sent now, per crate (the stored count moves per piece).
    @Published var pieceBytes: [UUID: Int] = [:]
    @Published private(set) var lastMoved = Date()
    private var samples: [(Date, Int)] = []      // (when, video bytes sent) for the speed

    let store = CrateStore.shared
    private let monitor = NWPathMonitor()
    private var inFlight: Set<String> = []        // "crate/seq" or "crate/video"
    private var timer: Timer?
    private var active = true
    private var videoFailed: Set<UUID> = []      // could not start a piece: others go first
    private var pieces: [String: URL] = [:]      // "crate/video" -> temporary piece file
    private var wholePieces: Set<Int> = []       // tasks carrying the whole rest of a video
    var backgroundDone: (() -> Void)?

    private lazy var background: URLSession = {
        let c = URLSessionConfiguration.background(withIdentifier: Self.backgroundID)
        c.isDiscretionary = false
        c.sessionSendsLaunchEvents = true
        c.allowsCellularAccess = true
        return URLSession(configuration: c, delegate: self, delegateQueue: .main)
    }()

    private let foreground: URLSession = {
        let c = URLSessionConfiguration.default
        c.timeoutIntervalForRequest = 45     // weak store signal: let a slow still finish
        return URLSession(configuration: c)
    }()

    func start() {
        monitor.pathUpdateHandler = { [weak self] path in
            Task { @MainActor in
                self?.online = path.status == .satisfied
                // Ask for the Wi-Fi interface itself: through Tailscale (a VPN) a
                // cellular path can look like a cheap one.
                self?.onWiFi = path.status == .satisfied && !path.isExpensive
                    && !path.isConstrained && path.usesInterfaceType(.wifi)
                    && !path.usesInterfaceType(.cellular)
                self?.pump()
            }
        }
        monitor.start(queue: .global(qos: .utility))
        Self.removeOldPieces()
        background.getAllTasks { tasks in
            let names = tasks.compactMap(\.taskDescription)
            Task { @MainActor in
                self.inFlight.formUnion(names)
                self.pump()
            }
        }
        timer = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { _ in
            Task { @MainActor in self.pump() }
        }
    }

    /// The app is open (true) or going to the background (false).
    func setActive(_ on: Bool) {
        active = on
        keepAwake()
        guard !on else { return pump() }
        // Leaving the screen: swap a small video piece still going for the whole rest of the
        // video, so iOS can finish it without waking the app. The box keeps what arrived.
        let ticket = UIApplication.shared.beginBackgroundTask(withName: "hand over video")
        background.getAllTasks { tasks in
            Task { @MainActor in
                for t in tasks where t.taskDescription?.hasSuffix("/video") == true
                    && !self.wholePieces.contains(t.taskIdentifier) {
                    t.cancel()
                }
                self.pump()
                // the cancelled piece's end comes back and pump starts the whole rest
                try? await Task.sleep(nanoseconds: 8_000_000_000)
                if ticket != .invalid { UIApplication.shared.endBackgroundTask(ticket) }
            }
        }
    }

    // MARK: what the upload status shows

    enum VideoState: Equatable {
        case none, sending, off, noConnection, waitingWiFi, coversFirst, stalled
    }

    /// Full videos still to send, oldest first, with bytes sent and file size.
    var videoRows: [(crate: Crate, sent: Int, size: Int)] {
        store.crates.reversed().filter { $0.videoFile != nil && !$0.videoDone }.map { c in
            let size = c.videoSize > 0 ? c.videoSize : Self.fileSize(c)
            return (c, min(size, c.videoSent + (pieceBytes[c.id] ?? 0)), size)
        }
    }

    var videoTotals: (sent: Int, size: Int) {
        videoRows.reduce((0, 0)) { ($0.0 + $1.sent, $0.1 + $1.size) }
    }

    var coversWaiting: Int { store.crates.reduce(0) { $0 + $1.pending } }

    var videoState: VideoState {
        if videoRows.isEmpty { return .none }
        if !Settings.shared.sendVideo { return .off }
        if !online { return .noConnection }
        if !(onWiFi || Settings.shared.videoOnCellular) { return .waitingWiFi }
        if videoWaitsForStills { return .coversFirst }
        if Date().timeIntervalSince(lastMoved) > 90 { return .stalled }
        return .sending
    }

    /// Bytes a second over the last two minutes, if known.
    var speed: Double? {
        guard let first = samples.first, let last = samples.last,
              last.0.timeIntervalSince(first.0) > 10, last.1 > first.1 else { return nil }
        return Double(last.1 - first.1) / last.0.timeIntervalSince(first.0)
    }

    private func noteProgress() {
        let sent = videoTotals.sent
        let now = Date()
        if let last = samples.last, sent > last.1 { lastMoved = now }
        if samples.last?.1 != sent || samples.isEmpty { samples.append((now, sent)) }
        samples.removeAll { now.timeIntervalSince($0.0) > 120 }
        if samples.isEmpty { samples = [(now, sent)] }
        keepAwake()
    }

    /// Keep the screen on while a video is going out with the app open: iOS sends much
    /// more slowly once the phone locks.
    private func keepAwake() {
        UIApplication.shared.isIdleTimerDisabled = active && videoState == .sending
    }

    static func fileSize(_ c: Crate) -> Int {
        guard let name = c.videoFile else { return 0 }
        let url = CrateStore.videosDir.appendingPathComponent(name)
        return (try? FileManager.default.attributesOfItem(atPath: url.path))?[.size] as? Int ?? 0
    }

    // MARK: the work

    func pump() {
        noteProgress()
        guard online else { return }
        for c in store.crates {
            if c.serverId == nil {
                if c.visitChecked != false { createOnBox(c) }
                continue
            }
            sendStills(c)
            if c.ended, !c.endSent { sendEnd(c) }  // the box waits for every still it was told of
        }
        // Stills come first: no video while any crate is filming or has a still or end to send.
        guard !videoWaitsForStills, Settings.shared.sendVideo,
              onWiFi || Settings.shared.videoOnCellular else { return }
        // One video at a time, oldest crate first (the store lists the newest first). Only an
        // ended crate's: a file cut off by the app being stopped mid-film may not play.
        let videos = store.crates.filter { $0.endSent && $0.videoFile != nil && !$0.videoDone }
        if videos.allSatisfy({ videoFailed.contains($0.id) }) { videoFailed = [] }
        if let c = videos.last(where: { !videoFailed.contains($0.id) }) {
            sendVideoPiece(c)
        }
    }

    /// True while a crate's full video waits for the stills of the crates to go first.
    /// A crate left unended when the app was stopped does not hold the video back.
    var videoWaitsForStills: Bool {
        let filming = LiveSession.shared.current
        return store.crates.contains {
            $0.id == filming || $0.serverId == nil || $0.pending > 0 || ($0.ended && !$0.endSent)
        }
    }

    private func createOnBox(_ c: Crate) {
        let key = "\(c.id)/create"
        guard !inFlight.contains(key) else { return }
        inFlight.insert(key)
        Task {
            defer { inFlight.remove(key) }
            do {
                let made = try await API.shared.newCrate(visit: c.visitId, kind: c.kind)
                store.update(c.id) { $0.serverId = made.id; $0.n = made.n; $0.lastError = nil }
                pump()
            } catch {
                store.update(c.id) { $0.lastError = error.localizedDescription }
            }
        }
    }

    private func stillRequest(_ c: Crate, _ s: StillItem, alt: Bool = false) throws -> URLRequest {
        var r = try API.shared.request(
            "/api/live/crates/\(c.serverId!)/stills?seq=\(s.seq)&t=\(s.t)&sharp=\(s.sharpness)"
                + (alt ? "&alt=\(s.sparesDone + 1)" : ""),
            method: "POST")
        r.setValue("image/jpeg", forHTTPHeaderField: "Content-Type")
        if !s.text.isEmpty, let data = try? JSONSerialization.data(withJSONObject: s.text) {
            r.setValue(data.base64EncodedString().replacingOccurrences(of: "+", with: "-")
                .replacingOccurrences(of: "/", with: "_"), forHTTPHeaderField: "X-CG-Text")
        }
        return r
    }

    private func sendStills(_ c: Crate) {
        // covers first, then the second views the box asked for ("a" keys)
        let firsts = c.stills.filter { !$0.sent }.map { ($0, false) }
        let spares = c.stills.filter { $0.spareWanted == true && $0.sparesDone < $0.sparesKept }
            .map { ($0, true) }
        let waiting = (firsts + spares).filter {
            !inFlight.contains("\(c.id)/\($0.1 ? "a" : "")\($0.0.seq)")
        }
        let busy = inFlight.filter { $0.hasPrefix("\(c.id)/") }.count
        for (s, alt) in waiting.prefix(active ? max(0, 3 - busy) : waiting.count) {
            let key = "\(c.id)/\(alt ? "a" : "")\(s.seq)"
            guard let req = try? stillRequest(c, s, alt: alt) else { return }
            let file = alt ? CrateStore.spareFile(c.id, s.seq, alt: s.sparesDone + 1)
                : CrateStore.stillFile(c.id, s.seq)
            inFlight.insert(key)
            if active {
                Task {
                    defer { inFlight.remove(key) }
                    do {
                        let (_, resp) = try await foreground.upload(for: req, fromFile: file)
                        stillAnswered(c.id, s.seq, (resp as? HTTPURLResponse)?.statusCode ?? 0,
                                      alt: alt)
                    } catch {
                        lastError = error.localizedDescription
                    }
                }
            } else {
                let task = background.uploadTask(with: req, fromFile: file)
                task.taskDescription = key
                task.resume()
            }
        }
    }

    private func stillAnswered(_ crate: UUID, _ seq: Int, _ code: Int, alt: Bool = false) {
        // 2xx: here; 409: that crate is closed on the box (nothing more to do).
        // A spare refused for any other reason is not tried again (it is only extra help).
        if alt {
            if code != 0 {
                store.update(crate) { c in
                    if let i = c.stills.firstIndex(where: { $0.seq == seq }) {
                        // this view is done; the next goes only when the box names the seq again
                        c.stills[i].sparesSent = c.stills[i].sparesDone + 1
                        c.stills[i].spareWanted = false
                    }
                }
            }
            return
        }
        if (200..<300).contains(code) || code == 409 {
            store.update(crate) { c in
                if let i = c.stills.firstIndex(where: { $0.seq == seq }) { c.stills[i].sent = true }
                c.lastError = nil
            }
            pump()
        } else if code != 0 {
            store.update(crate) { $0.lastError = "Still \(seq): box answered \(code)" }
        }
    }

    private func sendEnd(_ c: Crate) {
        let key = "\(c.id)/end"
        guard !inFlight.contains(key), let id = c.serverId else { return }
        inFlight.insert(key)
        Task {
            defer { inFlight.remove(key) }
            do {
                try await API.shared.endCrate(id, seconds: c.seconds, stills: c.stills.count)
                store.update(c.id) { $0.endSent = true }
                pump()
            } catch {
                store.update(c.id) { $0.lastError = error.localizedDescription }
            }
        }
    }

    // MARK: the full video, piece by piece (always through the background session)

    private func sendVideoPiece(_ c: Crate) {
        let key = "\(c.id)/video"
        guard !inFlight.contains(key), let name = c.videoFile, let id = c.serverId else { return }
        let src = CrateStore.videosDir.appendingPathComponent(name)
        guard let size = (try? FileManager.default.attributesOfItem(atPath: src.path))?[.size]
                as? Int, size > 0 else {
            store.update(c.id) { $0.videoDone = true; $0.lastError = "Video file missing" }
            return
        }
        inFlight.insert(key)
        // A little time from iOS to ask the box and hand the piece over, when woken in the
        // background by the last piece finishing.
        let ticket = UIApplication.shared.beginBackgroundTask(withName: "video piece")
        Task {
            defer { if ticket != .invalid { UIApplication.shared.endBackgroundTask(ticket) } }
            do {
                let at = try await API.shared.videoOffset(id)
                if at.complete || at.offset >= size {
                    store.update(c.id) { $0.videoDone = true; $0.videoSent = size }
                    try? FileManager.default.removeItem(at: src)
                    inFlight.remove(key)
                    return
                }
                var hello = LiveSession.shared.hello
                if hello == nil { hello = try? await API.shared.hello() }
                let chunk = max(1, hello?.video_chunk_mb ?? 4) * 1024 * 1024
                let biggest = (hello?.video_piece_max_mb ?? 0) * 1024 * 1024
                let left = size - at.offset
                // Open on screen: small pieces, quick to retry. In the background: the whole
                // rest as one upload, so iOS sends it locked without waking the app for each
                // piece (it spaces those wake-ups further and further apart). The box keeps
                // what arrived if it is cut off.
                let whole = !active && biggest >= left
                    && (at.offset == 0 || Self.freeBytes() > left + (1 << 30))  // room to copy
                let count = whole ? left : min(chunk, left)
                let piece = at.offset == 0 && count == size
                    ? src : try Self.cut(src, from: at.offset, count: count)
                var req = try API.shared.request(
                    "/api/live/crates/\(id)/video?offset=\(at.offset)&size=\(size)&name=\(name)",
                    method: "PUT")
                req.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
                store.update(c.id) { $0.videoSize = size; $0.videoSent = at.offset }
                if piece != src { pieces[key] = piece }
                let task = background.uploadTask(with: req, fromFile: piece)
                task.taskDescription = key
                if whole { wholePieces.insert(task.taskIdentifier) }
                task.resume()
            } catch {
                store.update(c.id) { $0.lastError = error.localizedDescription }
                videoFailed.insert(c.id)
                inFlight.remove(key)
            }
        }
    }

    static func freeBytes() -> Int {
        let v = try? FileManager.default.temporaryDirectory
            .resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey])
        return Int(v?.volumeAvailableCapacityForImportantUsage ?? 0)
    }

    /// Pieces left behind when the app was stopped mid-send.
    static func removeOldPieces() {
        let tmp = FileManager.default.temporaryDirectory
        let names = (try? FileManager.default.contentsOfDirectory(atPath: tmp.path)) ?? []
        let dayAgo = Date().addingTimeInterval(-86_400)  // a background send may still use newer ones
        for n in names where n.hasPrefix("piece-") {
            let f = tmp.appendingPathComponent(n)
            let made = (try? f.resourceValues(forKeys: [.contentModificationDateKey]))?
                .contentModificationDate ?? .distantPast
            if made < dayAgo { try? FileManager.default.removeItem(at: f) }
        }
    }

    /// Copy `count` bytes from `offset` of a file into a temporary piece file.
    static func cut(_ src: URL, from offset: Int, count: Int) throws -> URL {
        let out = FileManager.default.temporaryDirectory
            .appendingPathComponent("piece-\(UUID().uuidString).bin")
        let h = try FileHandle(forReadingFrom: src)
        defer { try? h.close() }
        try h.seek(toOffset: UInt64(offset))
        FileManager.default.createFile(atPath: out.path, contents: nil)
        let w = try FileHandle(forWritingTo: out)
        defer { try? w.close() }
        var left = count
        while left > 0 {  // 8 MB at a time: the rest of a 4K video can be gigabytes
            let data = try h.read(upToCount: min(left, 8 << 20)) ?? Data()
            if data.isEmpty { break }
            try w.write(contentsOf: data)
            left -= data.count
        }
        return out
    }
}

extension Uploader: URLSessionTaskDelegate, URLSessionDataDelegate {
    nonisolated func urlSession(_ session: URLSession, task: URLSessionTask,
                                didCompleteWithError error: Error?) {
        let key = task.taskDescription ?? ""
        let code = (task.response as? HTTPURLResponse)?.statusCode ?? 0
        Task { @MainActor in
            self.inFlight.remove(key)
            if let piece = self.pieces.removeValue(forKey: key) {
                try? FileManager.default.removeItem(at: piece)
            }
            let parts = key.split(separator: "/")
            guard parts.count == 2, let crate = UUID(uuidString: String(parts[0])) else { return }
            if parts[1] == "video" {
                self.pieceBytes[crate] = nil
                self.wholePieces.remove(task.taskIdentifier)
                if error == nil, (200..<300).contains(code) {
                    self.store.update(crate) { c in
                        c.videoSent = min(c.videoSize, c.videoSent
                                          + Int(task.countOfBytesSent))
                    }
                }
                // a 409 (offset moved) or an error: the next pump asks the box where it is
            } else if parts[1].hasPrefix("a"), let seq = Int(parts[1].dropFirst()) {
                if error == nil { self.stillAnswered(crate, seq, code, alt: true) }
            } else if let seq = Int(parts[1]) {
                if error == nil { self.stillAnswered(crate, seq, code) }
            }
            self.pump()
            // woken by an upload: a moment to fetch any new find alerts too
            if UIApplication.shared.applicationState != .active {
                await Alerts.shared.poll(every: 60)
            }
        }
    }

    nonisolated func urlSession(_ session: URLSession, task: URLSessionTask,
                                didSendBodyData bytesSent: Int64, totalBytesSent: Int64,
                                totalBytesExpectedToSend: Int64) {
        let key = task.taskDescription ?? ""
        Task { @MainActor in
            let parts = key.split(separator: "/")
            guard parts.count == 2, parts[1] == "video",
                  let crate = UUID(uuidString: String(parts[0])) else { return }
            self.pieceBytes[crate] = Int(totalBytesSent)
            self.noteProgress()
        }
    }

    nonisolated func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
        Task { @MainActor in
            self.backgroundDone?()
            self.backgroundDone = nil
        }
    }
}
