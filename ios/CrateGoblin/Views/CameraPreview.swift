import AVFoundation
import SwiftUI

/// The camera picture, whole frame (letterboxed), with the cover band the box reads
/// outlined so the record can be held where it counts.
struct CameraPreview: UIViewRepresentable {
    let session: AVCaptureSession

    final class PreviewView: UIView {
        override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }
        var preview: AVCaptureVideoPreviewLayer { layer as! AVCaptureVideoPreviewLayer }
        let band = CAShapeLayer()

        override func layoutSubviews() {
            super.layoutSubviews()
            // the frame as shown, then the band inside it (FrameAnalyzer.band)
            let shown = preview.layerRectConverted(fromMetadataOutputRect:
                CGRect(x: 0, y: 0, width: 1, height: 1))
            let b = FrameAnalyzer.band
            let r = CGRect(x: shown.minX + shown.width * b.left,
                           y: shown.minY + shown.height * b.top,
                           width: shown.width * (b.right - b.left),
                           height: shown.height * (b.bottom - b.top))
            band.path = UIBezierPath(roundedRect: r, cornerRadius: 10).cgPath
            band.frame = bounds
        }
    }

    func makeUIView(context: Context) -> PreviewView {
        let v = PreviewView()
        v.preview.session = session
        v.preview.videoGravity = .resizeAspect
        if let c = v.preview.connection, c.isVideoRotationAngleSupported(90) {
            c.videoRotationAngle = 90
        }
        v.band.strokeColor = UIColor.white.withAlphaComponent(0.55).cgColor
        v.band.fillColor = UIColor.clear.cgColor
        v.band.lineWidth = 2
        v.band.lineDashPattern = [8, 6]
        v.layer.addSublayer(v.band)
        v.backgroundColor = .black
        return v
    }

    func updateUIView(_ v: PreviewView, context: Context) {
        if let c = v.preview.connection, c.isVideoRotationAngleSupported(90) {
            c.videoRotationAngle = 90
        }
        v.setNeedsLayout()
    }
}
