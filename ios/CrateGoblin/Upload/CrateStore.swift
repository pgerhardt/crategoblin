import Foundation

/// A still waiting to go to the box, or already there.
struct StillItem: Codable, Equatable {
    let seq: Int
    let t: Double
    let sharpness: Double
    var text: [String]
    var sent = false
    // Extra views of the cover, kept on disk and sent one at a time (alt 1, 2, ...) each
    // time the box asks. hasSpare/spareSent: builds that kept one spare.
    var hasSpare: Bool?
    var spareWanted: Bool?
    var spareSent: Bool?
    var spareCount: Int?
    var sparesSent: Int?

    var sparesKept: Int { spareCount ?? (hasSpare == true ? 1 : 0) }
    var sparesDone: Int { sparesSent ?? (spareSent == true ? 1 : 0) }
}

/// One crate filmed on this phone. Kept on disk (Application Support/crates.json) so a
/// crate survives the app being closed: its stills and video are sent when it can.
struct Crate: Codable, Identifiable, Equatable {
    let id: UUID
    var serverId: String?
    var n: Int?
    let kind: String           // "lp" or "45"
    var visitId: String?
    let started: Date
    var ended = false
    var seconds: Double = 0
    var endSent = false
    var stills: [StillItem] = []
    var videoFile: String?     // file name under Application Support/videos
    var videoSize: Int = 0
    var videoSent: Int = 0
    var videoDone = false
    var lastError: String?
    /// false until the box was asked which visit is open (nil: older crates, done)
    var visitChecked: Bool?

    var pending: Int { stills.filter { !$0.sent }.count }
    var label: String { n.map { "Crate \($0)" } ?? "Crate" }
}

@MainActor
final class CrateStore: ObservableObject {
    static let shared = CrateStore()
    @Published private(set) var crates: [Crate] = []

    static var root: URL {
        let u = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("crategoblin", isDirectory: true)
        try? FileManager.default.createDirectory(at: u, withIntermediateDirectories: true)
        return u
    }

    static func stillsDir(_ crate: UUID) -> URL {
        let u = root.appendingPathComponent("stills/\(crate.uuidString)", isDirectory: true)
        try? FileManager.default.createDirectory(at: u, withIntermediateDirectories: true)
        return u
    }

    static func stillFile(_ crate: UUID, _ seq: Int) -> URL {
        stillsDir(crate).appendingPathComponent(String(format: "%05d.jpg", seq))
    }

    static func spareFile(_ crate: UUID, _ seq: Int, alt: Int) -> URL {
        stillsDir(crate).appendingPathComponent(String(format: "%05d-alt%d.jpg", seq, alt))
    }

    static var videosDir: URL {
        let u = root.appendingPathComponent("videos", isDirectory: true)
        try? FileManager.default.createDirectory(at: u, withIntermediateDirectories: true)
        return u
    }

    private var file: URL { Self.root.appendingPathComponent("crates.json") }

    init() {
        if let data = try? Data(contentsOf: file),
           let got = try? JSONDecoder().decode([Crate].self, from: data) {
            crates = got
            // the app was closed while it asked which visit is open: that answer never comes,
            // and the crate must still go to the box
            for i in crates.indices where crates[i].visitChecked == false {
                crates[i].visitChecked = true
            }
        }
    }

    private func save() {
        if let data = try? JSONEncoder().encode(crates) {
            try? data.write(to: file, options: .atomic)
        }
    }

    func add(_ c: Crate) {
        crates.insert(c, at: 0)
        save()
    }

    func update(_ id: UUID, _ change: (inout Crate) -> Void) {
        guard let i = crates.firstIndex(where: { $0.id == id }) else { return }
        change(&crates[i])
        save()
    }

    func crate(_ id: UUID) -> Crate? { crates.first { $0.id == id } }

    /// Forget crates that are fully sent and older than `days` (their files go too).
    func tidy(days: Double = 3) {
        let old = crates.filter {
            $0.endSent && $0.pending == 0 && ($0.videoDone || $0.videoFile == nil)
                && Date().timeIntervalSince($0.started) > days * 86400
        }
        for c in old {
            try? FileManager.default.removeItem(at: Self.stillsDir(c.id))
        }
        crates.removeAll { c in old.contains { $0.id == c.id } }
        save()
    }
}
