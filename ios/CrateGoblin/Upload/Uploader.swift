import Foundation
import Network
import UIKit

/// Sends each crate's stills, its end, and later its full video to the box.
///
/// While the app is open, stills go straight out (a few at a time) so a record is on the
/// box within a second of being seen. Whatever is still waiting when the app goes to the
/// background is handed to a background URLSession, which iOS keeps sending with the
/// phone locked. The box takes each still once per seq, so sending twice is harmless.
/// The full video goes only on Wi-Fi (unless allowed on cellular), in pieces.
@MainActor
final class Uploader: NSObject, ObservableObject {
    static let shared = Uploader()
    static let backgroundID = "com.crategoblin.upload"

    @Published var online = true
    @Published var onWiFi = false
    @Published var lastError: String?

    let store = CrateStore.shared
    private let monitor = NWPathMonitor()
    private var inFlight: Set<String> = []        // "crate/seq" or "crate/video"
    private var timer: Timer?
    private var active = true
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
        c.timeoutIntervalForRequest = 20
        return URLSession(configuration: c)
    }()

    func start() {
        monitor.pathUpdateHandler = { [weak self] path in
            Task { @MainActor in
                self?.online = path.status == .satisfied
                self?.onWiFi = path.status == .satisfied && !path.isExpensive
                    && !path.isConstrained
                self?.pump()
            }
        }
        monitor.start(queue: .global(qos: .utility))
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
        pump()
    }

    // MARK: the work

    func pump() {
        guard online else { return }
        // names come from the stills: no video piece starts while any still is waiting
        let stillsWaiting = store.crates.contains { $0.pending > 0 }
        for c in store.crates {
            if c.serverId == nil {
                createOnBox(c)
                continue
            }
            sendStills(c)
            if c.ended, !c.endSent { sendEnd(c) }  // the box waits for every still it was told of
            if !stillsWaiting, c.endSent, c.videoFile != nil, !c.videoDone, Settings.shared.sendVideo,
               onWiFi || Settings.shared.videoOnCellular {
                sendVideoPiece(c)
            }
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

    private func stillRequest(_ c: Crate, _ s: StillItem) throws -> URLRequest {
        var r = try API.shared.request(
            "/api/live/crates/\(c.serverId!)/stills?seq=\(s.seq)&t=\(s.t)&sharp=\(s.sharpness)",
            method: "POST")
        r.setValue("image/jpeg", forHTTPHeaderField: "Content-Type")
        if !s.text.isEmpty, let data = try? JSONSerialization.data(withJSONObject: s.text) {
            r.setValue(data.base64EncodedString().replacingOccurrences(of: "+", with: "-")
                .replacingOccurrences(of: "/", with: "_"), forHTTPHeaderField: "X-CG-Text")
        }
        return r
    }

    private func sendStills(_ c: Crate) {
        let waiting = c.stills.filter { !$0.sent && !inFlight.contains("\(c.id)/\($0.seq)") }
        let busy = inFlight.filter { $0.hasPrefix("\(c.id)/") }.count
        for s in waiting.prefix(active ? max(0, 3 - busy) : waiting.count) {
            let key = "\(c.id)/\(s.seq)"
            guard let req = try? stillRequest(c, s) else { return }
            let file = CrateStore.stillFile(c.id, s.seq)
            inFlight.insert(key)
            if active {
                Task {
                    defer { inFlight.remove(key) }
                    do {
                        let (_, resp) = try await foreground.upload(for: req, fromFile: file)
                        stillAnswered(c.id, s.seq, (resp as? HTTPURLResponse)?.statusCode ?? 0)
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

    private func stillAnswered(_ crate: UUID, _ seq: Int, _ code: Int) {
        // 2xx: here; 409: that crate is closed on the box (nothing more to do)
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
        Task {
            do {
                let at = try await API.shared.videoOffset(id)
                if at.complete || at.offset >= size {
                    store.update(c.id) { $0.videoDone = true; $0.videoSent = size }
                    try? FileManager.default.removeItem(at: src)
                    inFlight.remove(key)
                    return
                }
                let hello = try? await API.shared.hello()
                let chunk = max(1, hello?.video_chunk_mb ?? 16) * 1024 * 1024
                let piece = try Self.cut(src, from: at.offset, count: min(chunk, size - at.offset))
                var req = try API.shared.request(
                    "/api/live/crates/\(id)/video?offset=\(at.offset)&size=\(size)&name=\(name)",
                    method: "PUT")
                req.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
                store.update(c.id) { $0.videoSize = size; $0.videoSent = at.offset }
                let task = background.uploadTask(with: req, fromFile: piece)
                task.taskDescription = key
                task.resume()
            } catch {
                store.update(c.id) { $0.lastError = error.localizedDescription }
                inFlight.remove(key)
            }
        }
    }

    /// Copy `count` bytes from `offset` of a file into a temporary piece file.
    static func cut(_ src: URL, from offset: Int, count: Int) throws -> URL {
        let out = FileManager.default.temporaryDirectory
            .appendingPathComponent("piece-\(UUID().uuidString).bin")
        let h = try FileHandle(forReadingFrom: src)
        defer { try? h.close() }
        try h.seek(toOffset: UInt64(offset))
        let data = try h.read(upToCount: count) ?? Data()
        try data.write(to: out)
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
            let parts = key.split(separator: "/")
            guard parts.count == 2, let crate = UUID(uuidString: String(parts[0])) else { return }
            if parts[1] == "video" {
                if error == nil, (200..<300).contains(code) {
                    self.store.update(crate) { c in
                        c.videoSent = min(c.videoSize, c.videoSent
                                          + Int(task.countOfBytesSent))
                    }
                }
                // a 409 (offset moved) or an error: the next pump asks the box where it is
            } else if let seq = Int(parts[1]) {
                if error == nil { self.stillAnswered(crate, seq, code) }
            }
            self.pump()
        }
    }

    nonisolated func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
        Task { @MainActor in
            self.backgroundDone?()
            self.backgroundDone = nil
        }
    }
}
