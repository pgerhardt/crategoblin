import SwiftUI

/// A crate's first still, small, so crate 1 and crate 5 can be told apart at a glance.
/// Tap it for the large one (the tap stays on the picture, not the row).
struct FirstStill: View {
    let crate: String  // the box's id
    @State private var small: UIImage?
    @State private var bigPath = ""
    @State private var showBig = false

    /// what was already fetched, so scrolling does not ask again
    @MainActor static var cache: [String: (UIImage, String)] = [:]

    var body: some View {
        Group {
            if let small {
                Image(uiImage: small).resizable().scaledToFit()
            } else {
                RoundedRectangle(cornerRadius: 6).fill(.quaternary)
                    .overlay(Image(systemName: "photo").foregroundStyle(.secondary))
            }
        }
        .frame(width: 54, height: 72)
        .clipShape(RoundedRectangle(cornerRadius: 6))
        .contentShape(Rectangle())
        .onTapGesture { if !bigPath.isEmpty { showBig = true } }
        .task(id: crate) { await load() }
        .sheet(isPresented: $showBig) { BigStill(path: bigPath) }
        .accessibilityLabel("First cover of this crate")
    }

    private func load() async {
        if let hit = Self.cache[crate] { small = hit.0; bigPath = hit.1; return }
        guard let state = try? await API.shared.crate(crate),
              let path = state.first_still, !path.isEmpty,
              let img = await Self.image(path) else { return }
        small = img
        bigPath = state.first_still_big ?? path
        Self.cache[crate] = (img, bigPath)
    }

    static func image(_ path: String) async -> UIImage? {
        guard let req = try? API.shared.request(path),
              let (data, resp) = try? await URLSession.shared.data(for: req),
              (resp as? HTTPURLResponse)?.statusCode == 200 else { return nil }
        return UIImage(data: data)
    }
}

/// The first still, large, whole frame.
struct BigStill: View {
    let path: String
    @State private var image: UIImage?
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ZStack {
                Color.black.ignoresSafeArea()
                if let image {
                    Image(uiImage: image).resizable().scaledToFit()
                } else {
                    ProgressView().tint(.white)
                }
            }
            .toolbar { Button("Done") { dismiss() } }
        }
        .task { image = await FirstStill.image(path) }
    }
}
