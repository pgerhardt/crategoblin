import AVFoundation
import Combine
import SwiftUI

/// The one screen: the visit at the top, the camera, the record button, live finds.
struct CaptureView: View {
    @EnvironmentObject var live: LiveSession
    @EnvironmentObject var store: CrateStore
    @EnvironmentObject var uploader: Uploader
    @EnvironmentObject var settings: Settings
    @ObservedObject private var camera = LiveSession.shared.camera
    @State private var showCrates = false
    @State private var showSettings = false
    @State private var askName = false
    @State private var storeName = ""
    @State private var now = Date()
    private let tick = Timer.publish(every: 1, on: .main, in: .common).autoconnect()

    var body: some View {
        ZStack {
            CameraPreview(session: live.camera.session).ignoresSafeArea()
            VStack(spacing: 0) {
                topBar
                Spacer()
                if let b = live.banner { findBanner(b) }
                liveStrip
                bottomBar
            }
        }
        .environment(\.colorScheme, .dark)  // this tab only, not the whole window
        .toolbarBackground(.black, for: .tabBar)  // and a dark tab bar while it shows
        .toolbarBackground(.visible, for: .tabBar)
        .toolbarColorScheme(.dark, for: .tabBar)
        .task {
            _ = await AVCaptureDevice.requestAccess(for: .video)
            live.camera.configure(quality: settings.quality, lens: settings.lens)
            live.camera.start()
            await live.connect()
        }
        .onReceive(tick) { now = $0 }
        .onChange(of: settings.quality) { _, q in
            if !camera.recording { live.camera.configure(quality: q, lens: settings.lens) }
        }
        .onChange(of: settings.lens) { _, l in live.camera.setLens(l) }
        .sheet(isPresented: $showCrates) { CratesView() }
        .sheet(isPresented: $showSettings, onDismiss: { Task { await live.connect() } }) {
            SettingsView()
        }
        .alert("Start a visit", isPresented: $askName) {
            TextField("Store (blank: found from where you are)", text: $storeName)
            Button("Start") { Task { await live.startVisit(name: storeName) } }
            Button("Cancel", role: .cancel) {}
        }
    }

    private var topBar: some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                if let v = live.visit {
                    Text(v.name).font(.headline).lineLimit(1)
                    Text("\(v.crates) crate\(v.crates == 1 ? "" : "s") · \(max(v.finds ?? 0, live.finds.count)) finds")
                        .font(.caption).foregroundStyle(.white.opacity(0.7))
                } else {
                    Button { storeName = ""; askName = true } label: {
                        Label("Start visit", systemImage: "storefront")
                    }
                    .buttonStyle(.borderedProminent).tint(.yellow).foregroundStyle(.black)
                    .font(.headline)
                    Text(live.status).font(.caption).foregroundStyle(.white.opacity(0.7)).lineLimit(1)
                }
            }
            Spacer()
            if !uploader.online {
                Image(systemName: "wifi.slash").foregroundStyle(.orange)
            }
            Button { showCrates = true } label: {
                Label("Crates", systemImage: "square.stack.3d.up").labelStyle(.titleAndIcon)
            }
            .buttonStyle(.borderedProminent).tint(.yellow).foregroundStyle(.black)
            Button { showSettings = true } label: { Image(systemName: "gearshape.fill") }
                .buttonStyle(.bordered).tint(.white)
        }
        .font(.headline)
        .foregroundStyle(.white)
        .padding(.horizontal).padding(.vertical, 10)
        .background(Color.black.opacity(0.85))
    }

    private func findBanner(_ r: CrateRecord) -> some View {
        Link(destination: API.shared.pageURL(r.url) ?? URL(string: "about:blank")!) {
            HStack {
                Text(r.badge.isEmpty ? (r.tier ?? "").capitalized : r.badge)
                    .font(.caption.bold()).padding(.horizontal, 6).padding(.vertical, 3)
                    .background(.yellow).foregroundStyle(.black).clipShape(Capsule())
                VStack(alignment: .leading) {
                    Text(r.title ?? "?").font(.headline).lineLimit(1)
                    Text(r.artist ?? "").font(.caption).lineLimit(1)
                }
                Spacer()
                Text(r.money).font(.title3.bold())
            }
            .padding(12)
            .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 14))
            .padding(.horizontal)
        }
        .foregroundStyle(.primary)
        .transition(.move(edge: .bottom).combined(with: .opacity))
    }

    private var currentCrate: Crate? { live.watching.flatMap { store.crate($0) } }

    private var liveStrip: some View {
        HStack(spacing: 14) {
            if let c = currentCrate {
                Label("\(c.stills.count)", systemImage: "rectangle.stack")
                Label("\(c.pending)", systemImage: "arrow.up.circle")
                Label("\(live.records.filter { !$0.check }.count)", systemImage: "checkmark.circle")
                if let top = live.records.first(where: { $0.find }) {
                    Text("\(top.money) \(top.title ?? "")").lineLimit(1)
                }
            } else {
                Text(camera.formatLabel.isEmpty ? " " : camera.formatLabel)
            }
        }
        .font(.footnote.monospacedDigit())
        .padding(.vertical, 6).padding(.horizontal, 12)
        .background(.black.opacity(0.45), in: Capsule())
        .padding(.bottom, 8)
    }

    /// Everything a thumb needs while flipping sits here, at the bottom: lens, HD/4K and
    /// light on one row, LPs/45s, the record button and the timer below it.
    private var bottomBar: some View {
        VStack(spacing: 12) {
            if camera.torchOn {
                Text("Light is on. It can glare on plastic sleeves: tilt the crate or turn it off.")
                    .font(.caption).foregroundStyle(.yellow).multilineTextAlignment(.center)
            }
            HStack(spacing: 10) {
                if camera.hasUltraWide {
                    chips([("0.5", "0.5x"), ("1", "1x")], selected: settings.lens) {
                        settings.lens = $0
                    }
                }
                chips([("hd", "HD"), ("4k", "4K")],
                      selected: settings.quality.hasPrefix("4k") ? "4k" : "hd",
                      disabled: camera.recording) {
                    settings.quality = $0 == "4k" ? "4k60" : "1080p60"
                }
                Spacer()
                Button { live.camera.setTorch(!camera.torchOn) } label: {
                    Image(systemName: camera.torchOn ? "flashlight.on.fill" : "flashlight.off.fill")
                        .font(.title2)
                        .frame(width: 52, height: 48)
                        .foregroundStyle(camera.torchOn ? .black : .white)
                        .background(camera.torchOn ? Color.yellow : Color.white.opacity(0.15),
                                    in: Capsule())
                }
                .accessibilityLabel(camera.torchOn ? "Light off" : "Light on")
            }
            HStack {
                chips([("lp", "LPs"), ("45", "45s")], selected: live.kind,
                      disabled: camera.recording) { live.kind = $0 }
                    .frame(width: 120, alignment: .leading)
                Spacer()
                Button { live.toggleRecording() } label: {
                    ZStack {
                        Circle().stroke(.white, lineWidth: 5).frame(width: 84, height: 84)
                        if camera.recording {
                            RoundedRectangle(cornerRadius: 8).fill(.red).frame(width: 34, height: 34)
                        } else {
                            Circle().fill(.red).frame(width: 70, height: 70)
                        }
                    }
                    .contentShape(Circle())
                }
                .accessibilityLabel(camera.recording ? "Stop crate" : "Start crate")
                .disabled(!camera.running && !camera.recording)
                Spacer()
                VStack(alignment: .trailing) {
                    if let s = live.started {
                        Text(elapsed(since: s)).font(.title2.monospacedDigit().bold())
                        Text("\(camera.covers) covers").font(.subheadline)
                    } else {
                        Text(nextCrateLabel).font(.headline)
                        Text(camera.formatLabel).font(.caption).foregroundStyle(.white.opacity(0.7))
                    }
                }
                .frame(width: 120, alignment: .trailing)
            }
        }
        .foregroundStyle(.white)
        .padding(.horizontal).padding(.top, 12).padding(.bottom, 14)
        .background(Color.black.opacity(0.85))
    }

    /// A row of big pill buttons, one of them picked (yellow).
    private func chips(_ options: [(String, String)], selected: String, disabled: Bool = false,
                       pick: @escaping (String) -> Void) -> some View {
        HStack(spacing: 0) {
            ForEach(options, id: \.0) { option in
                let on = option.0 == selected
                Button { pick(option.0) } label: {
                    Text(option.1).font(.headline)
                        .frame(minWidth: 54, minHeight: 48)
                        .foregroundStyle(on ? .black : .white)
                        .background(on ? Color.yellow : Color.clear, in: Capsule())
                }
            }
        }
        .padding(2)
        .background(Color.white.opacity(0.15), in: Capsule())
        .opacity(disabled ? 0.4 : 1)
        .disabled(disabled)
    }

    private var nextCrateLabel: String {
        "Crate \((live.visit?.crates ?? 0) + 1)"
    }

    private func elapsed(since s: Date) -> String {
        let t = Int(now.timeIntervalSince(s))
        return String(format: "%d:%02d", t / 60, t % 60)
    }
}
