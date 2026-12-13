import Foundation

/// The box's cover-change segmenter (src/crategoblin/video/segment.py), run live.
///
/// Each analysis frame (about 10 a second) gets a coarse colour signature of the band
/// where the front cover sits. Runs of frames whose signature barely moves are one cover;
/// the bursts between them are a record being flipped. A run that looks like the one
/// before it (the hand passing through, a wobble) joins it. A cover is final once the
/// next run does not join it, so each one is reported about a run after it ends.
///
/// The settings come from the box (/api/live/hello), so config.toml stays the one place
/// they are set.
struct SegmenterSettings {
    var fps: Double = 10
    var stillThreshold: Double = 12
    var mergeThreshold: Double = 14
    var minSeconds: Double = 0.3
    var bestFrameTrim: Double = 0.2
}

struct AnalysedFrame {
    let index: Int
    let t: Double
    let signature: [Float]
    let sharpness: Double
}

struct CoverSegment: Equatable {
    let tStart: Double
    let tEnd: Double
    let tBest: Double
    let bestIndex: Int
    let firstIndex: Int
    let lastIndex: Int
    let sharpness: Double
}

final class CoverSegmenter {
    var settings: SegmenterSettings
    private var previous: AnalysedFrame?
    private var run: [AnalysedFrame] = []        // the run under way
    private var group: [[AnalysedFrame]] = []    // runs of the cover not yet reported

    init(settings: SegmenterSettings = SegmenterSettings()) {
        self.settings = settings
    }

    static func meanAbs(_ a: [Float], _ b: [Float]) -> Double {
        guard a.count == b.count, !a.isEmpty else { return .infinity }
        var s: Float = 0
        for i in 0..<a.count { s += abs(a[i] - b[i]) }
        return Double(s) / Double(a.count)
    }

    static func mean(_ frames: [AnalysedFrame]) -> [Float] {
        guard let n = frames.first?.signature.count else { return [] }
        var out = [Float](repeating: 0, count: n)
        for f in frames { for i in 0..<n { out[i] += f.signature[i] } }
        let k = Float(frames.count)
        return out.map { $0 / k }
    }

    /// Feed one frame; returns a cover that has just become final, if any.
    func add(_ f: AnalysedFrame) -> CoverSegment? {
        defer { previous = f }
        guard let prev = previous else { run = [f]; return nil }
        if Self.meanAbs(prev.signature, f.signature) <= settings.stillThreshold {
            run.append(f)
            return nil
        }
        let ended = run
        run = [f]
        return close(ended)
    }

    /// The crate is over: report whatever is left.
    func finish() -> [CoverSegment] {
        var out: [CoverSegment] = []
        if let s = close(run) { out.append(s) }
        run = []
        if let s = emit(group) { out.append(s) }
        group = []
        return out
    }

    /// A run has ended: join it to the cover before it or report that cover.
    private func close(_ ended: [AnalysedFrame]) -> CoverSegment? {
        guard ended.count >= 2 else { return nil }  // a single frame is a record mid-flip
        if !group.isEmpty {
            let gap = Self.meanAbs(Self.mean(group.flatMap { $0 }), Self.mean(ended))
            if gap <= settings.mergeThreshold {
                group.append(ended)
                return nil
            }
        }
        let done = emit(group)
        group = [ended]
        return done
    }

    private func emit(_ runs: [[AnalysedFrame]]) -> CoverSegment? {
        let frames = runs.flatMap { $0 }
        guard let first = frames.first, let last = frames.last else { return nil }
        let step = 1.0 / settings.fps
        if Double(frames.count) * step < settings.minSeconds { return nil }
        let k = Int(Double(frames.count) * settings.bestFrameTrim)
        let middle = frames.count - 2 * k > 0 ? Array(frames[k..<(frames.count - k)]) : frames
        let best = middle.max { $0.sharpness < $1.sharpness }!
        return CoverSegment(tStart: first.t, tEnd: last.t + step, tBest: best.t,
                            bestIndex: best.index, firstIndex: first.index,
                            lastIndex: last.index, sharpness: best.sharpness)
    }

    /// Frames of the cover not yet reported, and of the run under way: the caller keeps
    /// the sharpest pictures of each until their cover is reported.
    var groupIndexes: Set<Int> { Set(group.flatMap { $0 }.map(\.index)) }
    var runIndexes: Set<Int> { Set(run.map(\.index)) }
}
