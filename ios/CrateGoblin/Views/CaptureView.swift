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
        .preferredColorScheme(.dark)
        .task {
            _ = await AVCaptureDevice.requestAccess(for: .video)
            live.camera.configure(quality: settings.quality)
            live.camera.start()
            await live.connect()
        }
        .onReceive(tick) { now = $0 }
        .onChange(of: settings.quality) { _, q in
            if !camera.recording { live.camera.configure(quality: q) }
        }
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
                    Text("\(v.crates) crate\(v.crates == 1 ? "" : "s") · \(live.finds.count) finds")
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
            .buttonStyle(.bordered).tint(.yellow)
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

    private var bottomBar: some View {
        HStack {
            Picker("Kind", selection: $live.kind) {
                Text("LPs").tag("lp")
                Text("45s").tag("45")
            }
            .pickerStyle(.segmented).frame(width: 110)
            .disabled(camera.recording)
            Spacer()
            Button { live.toggleRecording() } label: {
                ZStack {
                    Circle().stroke(.white, lineWidth: 4).frame(width: 74, height: 74)
                    if camera.recording {
                        RoundedRectangle(cornerRadius: 6).fill(.red).frame(width: 30, height: 30)
                    } else {
                        Circle().fill(.red).frame(width: 60, height: 60)
                    }
                }
            }
            .disabled(!camera.running && !camera.recording)
            Spacer()
            VStack(alignment: .trailing) {
                if let s = live.started {
                    Text(elapsed(since: s)).font(.title3.monospacedDigit())
                    Text("\(camera.covers) covers").font(.caption)
                } else {
                    Text(nextCrateLabel).font(.caption)
                }
            }
            .frame(width: 110, alignment: .trailing)
        }
        .padding(.horizontal).padding(.vertical, 14)
        .background(Color.black.opacity(0.85))
    }

    private var nextCrateLabel: String {
        "Crate \((live.visit?.crates ?? 0) + 1)"
    }

    private func elapsed(since s: Date) -> String {
        let t = Int(now.timeIntervalSince(s))
        return String(format: "%d:%02d", t / 60, t % 60)
    }
}
