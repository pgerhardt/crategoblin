import SwiftUI

/// A slim bar over every tab while full videos or covers are still going to the box:
/// what is happening, GB sent of the total and a time left. Tap it for each crate.
struct UploadStatusBar: View {
    @EnvironmentObject var uploader: Uploader
    @EnvironmentObject var store: CrateStore
    @State private var showList = false

    var body: some View {
        TimelineView(.periodic(from: .now, by: 2)) { _ in
            let state = uploader.videoState
            let covers = uploader.coversWaiting
            if state != .none || covers > 0 {
                Button { showList = true } label: { bar(state, covers: covers) }
                    .buttonStyle(.plain)
            }
        }
        .sheet(isPresented: $showList) { UploadListView() }
    }

    private func bar(_ state: Uploader.VideoState, covers: Int) -> some View {
        let (sent, size) = uploader.videoTotals
        return VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 6) {
                Image(systemName: UploadText.icon(state))
                Text(UploadText.headline(state, covers: covers)).bold().lineLimit(1)
                Spacer()
                if size > 0 {
                    Text("\(UploadText.gb(sent)) of \(UploadText.gb(size))")
                        .monospacedDigit()
                }
                Image(systemName: "chevron.right").font(.caption2)
            }
            .font(.footnote)
            if size > 0 {
                ProgressView(value: Double(sent), total: Double(max(size, 1)))
                    .tint(state == .sending ? .yellow : .orange)
            }
            if let more = UploadText.detail(state, left: size - sent, speed: uploader.speed) {
                Text(more).font(.caption2).foregroundStyle(.secondary).lineLimit(2)
            }
        }
        .padding(.horizontal, 12).padding(.vertical, 6)
        .background(.bar)
    }
}

/// Each crate: covers on the box and the full video's progress.
struct UploadListView: View {
    @EnvironmentObject var uploader: Uploader
    @EnvironmentObject var store: CrateStore
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            TimelineView(.periodic(from: .now, by: 2)) { _ in
                List {
                    let state = uploader.videoState
                    Section {
                        Text(UploadText.headline(state, covers: uploader.coversWaiting)).bold()
                        let (sent, size) = uploader.videoTotals
                        if let more = UploadText.detail(state, left: size - sent,
                                                        speed: uploader.speed) {
                            Text(more).font(.callout).foregroundStyle(.secondary)
                        }
                    }
                    let waitingCovers = store.crates.filter { $0.pending > 0 }
                    if !waitingCovers.isEmpty {
                        Section("Covers going to the box") {
                            ForEach(waitingCovers) { c in
                                HStack {
                                    Text(c.label)
                                    Spacer()
                                    Text("\(c.stills.count - c.pending) of \(c.stills.count)")
                                        .monospacedDigit()
                                }
                            }
                        }
                    }
                    let rows = uploader.videoRows
                    if !rows.isEmpty {
                        Section("Full videos, oldest first") {
                            ForEach(rows, id: \.crate.id) { row in
                                VStack(alignment: .leading, spacing: 4) {
                                    HStack {
                                        Text(row.crate.label + (row.crate.kind == "45" ? " · 45s" : ""))
                                        Spacer()
                                        Text(UploadText.percent(row.sent, row.size)).monospacedDigit()
                                    }
                                    ProgressView(value: Double(row.sent),
                                                 total: Double(max(row.size, 1)))
                                    Text("\(UploadText.mb(row.sent)) of \(UploadText.mb(row.size))"
                                         + " · filmed \(row.crate.started.formatted(date: .omitted, time: .shortened))")
                                        .font(.caption).foregroundStyle(.secondary)
                                    if let e = row.crate.lastError {
                                        Text(e).font(.caption).foregroundStyle(.orange)
                                    }
                                }
                            }
                        }
                    }
                }
            }
            .navigationTitle("Uploads")
            .toolbar { Button("Done") { dismiss() } }
        }
    }
}

enum UploadText {
    static func icon(_ s: Uploader.VideoState) -> String {
        switch s {
        case .sending, .none: "arrow.up.circle"
        case .off: "pause.circle"
        case .noConnection: "wifi.slash"
        case .waitingWiFi: "wifi"
        case .coversFirst: "rectangle.stack"
        case .stalled: "exclamationmark.circle"
        }
    }

    static func headline(_ s: Uploader.VideoState, covers: Int) -> String {
        switch s {
        case .none: "Sending \(covers) cover\(covers == 1 ? "" : "s")"
        case .sending: "Sending full videos"
        case .off: "Full videos paused: turned off in Settings"
        case .noConnection: "Paused: no connection"
        case .waitingWiFi: "Paused: waiting for Wi-Fi"
        case .coversFirst: "Covers first (\(covers) left), then full videos"
        case .stalled: "Paused: keep the app open"
        }
    }

    static func detail(_ s: Uploader.VideoState, left: Int, speed: Double?) -> String? {
        switch s {
        case .sending:
            guard let speed, speed > 0 else { return "Working out the time left…" }
            let mins = Int((Double(left) / speed / 60).rounded(.up))
            let pace = String(format: "%.1f MB/s", speed / 1_000_000)
            let time = mins >= 90 ? String(format: "%.1f h", Double(mins) / 60) : "\(mins) min"
            return "About \(time) left at \(pace). Keep the app open on Wi-Fi; the screen stays on."
        case .stalled:
            return "Nothing has moved for a while. iOS slows uploads when the app is closed or "
                + "the phone is locked. Open the app on Wi-Fi and it carries on where it stopped."
        case .waitingWiFi:
            return "Full videos go on Wi-Fi only. You can allow cellular in Settings."
        default:
            return nil
        }
    }

    static func gb(_ b: Int) -> String { String(format: "%.1f GB", Double(b) / 1e9) }
    static func mb(_ b: Int) -> String { "\(b / 1_000_000) MB" }
    static func percent(_ a: Int, _ b: Int) -> String { b > 0 ? "\(100 * a / b)%" : "0%" }
}
