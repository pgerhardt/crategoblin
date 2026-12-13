import Foundation
import XCTest
@testable import Segmenter

final class ParityTests: XCTestCase {
    struct Frame: Decodable { let t: Double; let sig: [Float]; let sharp: Double }
    struct Seg: Decodable, Equatable { let t_start: Double; let t_end: Double; let t_best: Double }
    struct Fixture: Decodable {
        let fps: Double
        let still_threshold: Double
        let merge_threshold: Double
        let min_seconds: Double
        let best_frame_trim: Double
        let frames: [Frame]
        let segments: [Seg]
    }

    func testSameSegmentsAsThePythonSegmenter() throws {
        let url = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("tests/fixtures/segmenter_parity.json")
        let fx = try JSONDecoder().decode(Fixture.self, from: Data(contentsOf: url))
        let seg = CoverSegmenter(settings: SegmenterSettings(
            fps: fx.fps, stillThreshold: fx.still_threshold, mergeThreshold: fx.merge_threshold,
            minSeconds: fx.min_seconds, bestFrameTrim: fx.best_frame_trim))
        var got: [CoverSegment] = []
        for (i, f) in fx.frames.enumerated() {
            if let s = seg.add(AnalysedFrame(index: i, t: f.t, signature: f.sig, sharpness: f.sharp)) {
                got.append(s)
            }
        }
        got += seg.finish()
        func r(_ x: Double) -> Double { (x * 1000).rounded() / 1000 }
        let mine = got.map { Seg(t_start: r($0.tStart), t_end: r($0.tEnd), t_best: r($0.tBest)) }
        XCTAssertEqual(mine.count, fx.segments.count)
        XCTAssertEqual(mine, fx.segments)
    }
}
