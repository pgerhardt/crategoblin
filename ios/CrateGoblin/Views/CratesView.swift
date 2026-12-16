import SwiftUI

/// Crates filmed on this phone: what has reached the box, and the full video's progress.
struct CratesView: View {
    @EnvironmentObject var store: CrateStore
    @EnvironmentObject var live: LiveSession
    @EnvironmentObject var uploader: Uploader
    @Environment(\.dismiss) private var dismiss
    var inSheet = true

    var body: some View {
        NavigationStack {
            List {
                Section {
                    NavigationLink {
                        WebTab(path: "/mine")  // the page has its own heading
                            .navigationBarTitleDisplayMode(.inline)
                    } label: {
                        Label("My records", systemImage: "opticaldisc")
                    }
                }
                if !live.finds.isEmpty {
                    Section("Finds this visit") {
                        ForEach(live.finds) { r in
                            Link(destination: API.shared.pageURL(r.url) ?? URL(string: "about:blank")!) {
                                HStack {
                                    VStack(alignment: .leading) {
                                        Text(r.title ?? "?").lineLimit(1)
                                        Text(r.artist ?? "").font(.caption).foregroundStyle(.secondary)
                                    }
                                    Spacer()
                                    if !r.badge.isEmpty { Text(r.badge).font(.caption.bold()) }
                                    Text(r.money).bold()
                                }
                            }
                        }
                    }
                }
                if !live.records.isEmpty {
                    Section("Named so far in the crate on screen") {
                        ForEach(live.records) { r in
                            Link(destination: API.shared.pageURL(r.url) ?? URL(string: "about:blank")!) {
                                HStack {
                                    VStack(alignment: .leading) {
                                        Text(r.title ?? "?").lineLimit(1)
                                        Text(r.check ? "check this one" : (r.artist ?? ""))
                                            .font(.caption).foregroundStyle(.secondary)
                                        if let own = r.own, !own.isEmpty {
                                            Text(own).font(.caption.bold()).foregroundStyle(.green)
                                        }
                                    }
                                    Spacer()
                                    if !r.badge.isEmpty { Text(r.badge).font(.caption.bold()) }
                                    Text(r.money).foregroundStyle(r.find ? .primary : .secondary)
                                }
                            }
                        }
                    }
                }
                Section("Crates on this phone") {
                    ForEach(store.crates) { c in row(c) }
                }
                if let all = API.shared.pageURL("/visits") {
                    Section {
                        Link("All visits and results (web app)", destination: all)
                    }
                }
                if let v = live.visit, let url = API.shared.pageURL("/visits/\(v.id)") {
                    Section {
                        Link("Open this visit in the web app", destination: url)
                        Button("End this visit", role: .destructive) {
                            Task { await live.endVisit(); dismiss() }
                        }
                    }
                }
            }
            .navigationTitle("Crates")
            .toolbar { if inSheet { Button("Done") { dismiss() } } }
        }
    }

    @ViewBuilder
    private func row(_ c: Crate) -> some View {
        let open = c.serverId.flatMap { API.shared.pageURL("/jobs/\($0)/results") }
        HStack(alignment: .top, spacing: 10) {
        if let sid = c.serverId { FirstStill(crate: sid) }
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(c.label + (c.kind == "45" ? " · 45s" : "")).font(.headline)
                Spacer()
                Text(c.started, style: .time).font(.caption).foregroundStyle(.secondary)
            }
            Text(stillLine(c)).font(.caption)
            if c.videoFile != nil || c.videoDone {
                Text(videoLine(c)).font(.caption).foregroundStyle(.secondary)
            }
            if let e = c.lastError { Text(e).font(.caption).foregroundStyle(.orange) }
            if let open { Link("Open results", destination: open).font(.caption) }
        }
        }
        .contentShape(Rectangle())
        .onTapGesture {
            live.watching = c.id
            live.records = []
            live.poll()
            dismiss()
        }
    }

    private func stillLine(_ c: Crate) -> String {
        let sent = c.stills.count - c.pending
        var s = "\(c.stills.count) covers · \(sent) on the box"
        if c.serverId == nil { s += " · waiting for the box" }
        if c.ended && c.endSent { s += " · ended" } else if !c.ended { s += " · filming" }
        return s
    }

    private func videoLine(_ c: Crate) -> String {
        if c.videoDone { return "Full video sent" }
        let pct = c.videoSize > 0 ? 100 * c.videoSent / c.videoSize : 0
        if !uploader.onWiFi && !Settings.shared.videoOnCellular {
            return "Full video waits for Wi-Fi" + (pct > 0 ? " (\(pct)% sent)" : "")
        }
        if uploader.videoWaitsForStills {
            return "Full video waits until the covers are sent" + (pct > 0 ? " (\(pct)% sent)" : "")
        }
        return "Full video: \(pct)%"
    }
}
