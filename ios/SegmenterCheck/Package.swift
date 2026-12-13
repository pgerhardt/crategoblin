// swift-tools-version:5.9
// Checks the app's cover segmenter (CrateGoblin/Capture/CoverSegmenter.swift, linked in
// here) against the box's Python one on the same made-up flip:
//   cd ios/SegmenterCheck && swift test
import PackageDescription

let package = Package(
    name: "SegmenterCheck",
    targets: [
        .target(name: "Segmenter"),
        .testTarget(name: "SegmenterTests", dependencies: ["Segmenter"]),
    ]
)
