import CoreImage
import CoreVideo
import Foundation
import ImageIO

/// Turns a camera frame into what the segmenter needs, the same way the box does
/// (segment.py): the cover band of a 320 px wide upright frame, a 16 x 12 RGB signature
/// of it (area averaged, 0-255), and the variance of its Laplacian as sharpness.
/// Also makes the JPEG still the box names a record from.
final class FrameAnalyzer {
    /// top, bottom, left, right as fractions of the upright frame (segment.BAND)
    static let band: (top: Double, bottom: Double, left: Double, right: Double) =
        (0.30, 0.85, 0.08, 0.92)
    static let sigW = 16, sigH = 12

    let context = CIContext(options: [.cacheIntermediates: false])
    private let srgb = CGColorSpace(name: CGColorSpace.sRGB)!
    var analysisWidth = 320
    var stillLongSide = 1024
    var stillQuality = 0.85
    /// how the sensor's frames turn upright (the phone is held in portrait)
    var orientation: CGImagePropertyOrientation = .right

    func upright(_ buffer: CVPixelBuffer) -> CIImage {
        CIImage(cvPixelBuffer: buffer).oriented(orientation)
    }

    private func scaled(_ image: CIImage, to width: Int) -> CIImage {
        let s = Double(width) / image.extent.width
        let out = image.applyingFilter("CILanczosScaleTransform",
                                       parameters: [kCIInputScaleKey: s,
                                                    kCIInputAspectRatioKey: 1.0])
        return out.transformed(by: CGAffineTransform(translationX: -out.extent.origin.x,
                                                     y: -out.extent.origin.y))
    }

    /// (signature, sharpness) of one frame.
    func analyse(_ buffer: CVPixelBuffer) -> ([Float], Double) {
        let img = scaled(upright(buffer), to: analysisWidth)
        let w = Int(img.extent.width.rounded(.down)), h = Int(img.extent.height.rounded(.down))
        guard w > 0, h > 0 else { return ([], 0) }
        var px = [UInt8](repeating: 0, count: w * h * 4)
        // through a CGImage into a bitmap context: row 0 of `px` is the top of the frame
        guard let cg = context.createCGImage(img, from: CGRect(x: 0, y: 0, width: w, height: h))
        else { return ([], 0) }
        let ok = px.withUnsafeMutableBytes { raw -> Bool in
            guard let ctx = CGContext(data: raw.baseAddress, width: w, height: h,
                                      bitsPerComponent: 8, bytesPerRow: w * 4, space: srgb,
                                      bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
            else { return false }
            ctx.interpolationQuality = .none
            ctx.draw(cg, in: CGRect(x: 0, y: 0, width: w, height: h))
            return true
        }
        guard ok else { return ([], 0) }
        let b = Self.band
        let y0 = Int(b.top * Double(h)), y1 = Int(b.bottom * Double(h))
        let x0 = Int(b.left * Double(w)), x1 = Int(b.right * Double(w))
        return (Self.signature(px, w: w, x0: x0, x1: x1, y0: y0, y1: y1),
                Self.sharpness(px, w: w, x0: x0, x1: x1, y0: y0, y1: y1))
    }

    /// Area-averaged sigW x sigH RGB means of the band (like cv2.INTER_AREA).
    static func signature(_ px: [UInt8], w: Int, x0: Int, x1: Int, y0: Int, y1: Int) -> [Float] {
        let bw = Double(x1 - x0), bh = Double(y1 - y0)
        var out = [Float](repeating: 0, count: sigW * sigH * 3)
        for cy in 0..<sigH {
            let ya = y0 + Int(Double(cy) * bh / Double(sigH))
            let yb = max(ya + 1, y0 + Int(Double(cy + 1) * bh / Double(sigH)))
            for cx in 0..<sigW {
                let xa = x0 + Int(Double(cx) * bw / Double(sigW))
                let xb = max(xa + 1, x0 + Int(Double(cx + 1) * bw / Double(sigW)))
                var r = 0, g = 0, bl = 0, n = 0
                for y in ya..<yb {
                    var i = (y * w + xa) * 4
                    for _ in xa..<xb {
                        r += Int(px[i]); g += Int(px[i + 1]); bl += Int(px[i + 2])
                        i += 4; n += 1
                    }
                }
                let k = (cy * sigW + cx) * 3, d = Float(max(n, 1))
                out[k] = Float(r) / d; out[k + 1] = Float(g) / d; out[k + 2] = Float(bl) / d
            }
        }
        return out
    }

    /// Variance of the 4-neighbour Laplacian of the band in grey (cv2.Laplacian, ksize 1).
    static func sharpness(_ px: [UInt8], w: Int, x0: Int, x1: Int, y0: Int, y1: Int) -> Double {
        let bw = x1 - x0, bh = y1 - y0
        guard bw > 2, bh > 2 else { return 0 }
        var grey = [Double](repeating: 0, count: bw * bh)
        for y in 0..<bh {
            for x in 0..<bw {
                let i = ((y + y0) * w + (x + x0)) * 4
                grey[y * bw + x] = 0.299 * Double(px[i]) + 0.587 * Double(px[i + 1])
                    + 0.114 * Double(px[i + 2])
            }
        }
        var sum = 0.0, sq = 0.0, n = 0.0
        for y in 1..<(bh - 1) {
            for x in 1..<(bw - 1) {
                let c = y * bw + x
                let v = grey[c - 1] + grey[c + 1] + grey[c - bw] + grey[c + bw] - 4 * grey[c]
                sum += v; sq += v * v; n += 1
            }
        }
        let mean = sum / n
        return sq / n - mean * mean
    }

    /// The still sent to the box: the whole upright frame, long side `stillLongSide`.
    func jpeg(_ buffer: CVPixelBuffer) -> Data? {
        let img = upright(buffer)
        let long = max(img.extent.width, img.extent.height)
        let w = Int((img.extent.width * Double(stillLongSide) / long).rounded())
        let small = scaled(img, to: w)
        return context.jpegRepresentation(
            of: small, colorSpace: srgb,
            options: [CIImageRepresentationOption(
                rawValue: kCGImageDestinationLossyCompressionQuality as String): stillQuality])
    }
}
