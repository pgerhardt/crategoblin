import Foundation
import Vision

/// Apple's on-device text reading on a still: the lines go to the box with the picture
/// (kept beside it for later; the box still reads the cover with its own OCR).
enum TextReader {
    static func lines(in jpeg: Data, limit: Int = 30) -> [String] {
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = false
        let handler = VNImageRequestHandler(data: jpeg, options: [:])
        do {
            try handler.perform([request])
        } catch {
            return []
        }
        let obs = request.results ?? []
        // tallest lines first: artist and title are usually the biggest words
        return obs.sorted { $0.boundingBox.height > $1.boundingBox.height }
            .compactMap { $0.topCandidates(1).first?.string }
            .prefix(limit).map { String($0.prefix(200)) }
    }
}
