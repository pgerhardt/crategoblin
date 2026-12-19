import Foundation

/// The box's /api/live endpoints (src/crategoblin/web/live_api.py).
struct Hello: Decodable {
    struct Segment: Decodable {
        let analysis_fps: Double
        let analysis_width: Int
        let still_threshold: Double
        let merge_threshold: Double
        let min_segment_seconds: Double
        let best_frame_trim: Double
    }
    struct Still: Decodable {
        let long_side: Int
        let quality: Double
    }
    let user: String
    let version: String
    let visit: VisitInfo?
    let segment: Segment
    let still: Still
    let video_chunk_mb: Int
    let video_piece_max_mb: Int?   // newer boxes: the largest piece taken (written as it comes)
    let spares: Int?               // extra views kept per cover (newer boxes; else 4)
    let alert_tier: String
}

struct VisitInfo: Decodable, Equatable {
    let id: String
    let name: String
    let named: Bool
    let started: Double
    let crates: Int
    let finds: Int?   // the visit's finds as the Visits page counts them (newer boxes)
}

struct CrateCreated: Decodable {
    let id: String
    let kind: String
    let n: Int?
    let visit: String?
}

struct CrateRecord: Decodable, Identifiable, Equatable {
    var id: String { "\(t ?? 0)-\(title ?? "")" }
    let t: Double?
    let artist: String?
    let title: String?
    let value: Double?
    let money: String
    let tier: String?
    let badge: String
    let check: Bool
    let find: Bool
    let thin: Bool
    let thumb: String
    let url: String
    let own: String?   // "You own this" / "You own this album" / "" (newer boxes)
    let seq: Int?        // the still it was named from (newer boxes)
    let checking: Bool?  // a possible find still being checked (newer boxes)
}

struct CrateState: Decodable {
    struct Video: Decodable { let received: Int; let size: Int }
    let id: String
    let status: String
    let received: Int
    let waiting: Int
    let ended: Bool
    let records: [CrateRecord]
    let video: Video
    let url: String
    let first_still: String?      // the crate's first still, small (server path; "" until one)
    let first_still_big: String?  // the same, large
    struct Want: Decodable { let seq: Int; let why: String? }
    let want: [Want]?             // records the box wants a second picture of
}

struct VideoOffset: Decodable {
    let offset: Int
    let size: Int
    let complete: Bool
}

enum APIError: LocalizedError {
    case noBox
    case status(Int, String)

    var errorDescription: String? {
        switch self {
        case .noBox: return "Set the box address in Settings"
        case let .status(code, body): return "Box answered \(code): \(body.prefix(120))"
        }
    }
}

final class API {
    static let shared = API()
    private let session: URLSession = {
        let c = URLSessionConfiguration.default
        c.timeoutIntervalForRequest = 15
        c.waitsForConnectivity = false
        return URLSession(configuration: c)
    }()

    func request(_ path: String, method: String = "GET", json: [String: Any]? = nil) throws
        -> URLRequest
    {
        guard let base = Settings.shared.base, let url = URL(string: base.absoluteString + path)
        else { throw APIError.noBox }
        var r = URLRequest(url: url)
        r.httpMethod = method
        for (k, v) in Settings.shared.authHeaders { r.setValue(v, forHTTPHeaderField: k) }
        if let json {
            r.httpBody = try JSONSerialization.data(withJSONObject: json)
            r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        return r
    }

    func call<T: Decodable>(_ path: String, method: String = "GET", json: [String: Any]? = nil)
        async throws -> T
    {
        let (data, resp) = try await session.data(for: try request(path, method: method, json: json))
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code) else {
            throw APIError.status(code, String(decoding: data, as: UTF8.self))
        }
        return try JSONDecoder().decode(T.self, from: data)
    }

    func hello() async throws -> Hello { try await call("/api/live/hello") }

    func startVisit(name: String, lat: Double?, lon: Double?) async throws -> VisitInfo {
        var body: [String: Any] = ["name": name]
        if let lat, let lon { body["lat"] = lat; body["lon"] = lon }
        return try await call("/api/live/visits", method: "POST", json: body)
    }

    func endVisit(_ id: String) async throws {
        struct OK: Decodable { let ok: Bool }
        let _: OK = try await call("/api/live/visits/\(id)/end", method: "POST")
    }

    func newCrate(visit: String?, kind: String) async throws -> CrateCreated {
        try await call("/api/live/crates", method: "POST",
                       json: ["visit": visit ?? "", "kind": kind])
    }

    func endCrate(_ id: String, seconds: Double, stills: Int) async throws {
        struct OK: Decodable { let ok: Bool }
        let _: OK = try await call("/api/live/crates/\(id)/end?seconds=\(seconds)&stills=\(stills)",
                                   method: "POST")
    }

    func crate(_ id: String) async throws -> CrateState { try await call("/api/live/crates/\(id)") }

    func videoOffset(_ id: String) async throws -> VideoOffset {
        try await call("/api/live/crates/\(id)/video")
    }

    /// Review cards waiting (the web Review tab's red number); nil if the box can't say.
    func reviewWaiting() async -> Int? {
        struct W: Decodable { let waiting: Int }
        let w: W? = try? await call("/api/review/waiting")
        return w?.waiting
    }

    /// A page of the web app (results, visit), for opening in Safari.
    func pageURL(_ path: String) -> URL? {
        guard let base = Settings.shared.base else { return nil }
        return URL(string: base.absoluteString + path)
    }
}
