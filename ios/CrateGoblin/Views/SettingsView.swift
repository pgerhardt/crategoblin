import SwiftUI

struct SettingsView: View {
    @EnvironmentObject var settings: Settings
    @EnvironmentObject var live: LiveSession
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("http://100.126.74.24:8797", text: $settings.boxURL)
                        .keyboardType(.URL).textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    Text(live.status).font(.caption).foregroundStyle(.secondary)
                    if let h = live.hello {
                        Text("Signed in as \(h.user.isEmpty ? "the box's owner" : h.user) · box \(h.version)")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                } header: {
                    Text("Box")
                } footer: {
                    Text("At home or with Tailscale on: the box's Tailscale address. Online "
                         + "(https://app.crategoblin.com) also needs the Access service token below.")
                }
                Section("Cloudflare Access service token (online only)") {
                    TextField("Client ID", text: $settings.accessClientID)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                    SecureField("Client Secret", text: $settings.accessClientSecret)
                }
                Section("Filming") {
                    Picker("Quality", selection: $settings.quality) {
                        Text("4K 60 fps").tag("4k60")
                        Text("4K 30 fps").tag("4k30")
                        Text("HD 1080p 60 fps").tag("1080p60")
                    }
                    Picker("Lens", selection: $settings.lens) {
                        Text("0.5x").tag("0.5")
                        Text("1x").tag("1")
                    }
                    Toggle("Read cover text on the phone", isOn: $settings.readText)
                }
                Section {
                    Toggle("Send the full video", isOn: $settings.sendVideo)
                    Toggle("Also on cellular", isOn: $settings.videoOnCellular)
                } header: {
                    Text("Full video")
                } footer: {
                    Text("The full video lets the box re-run the crate with every check "
                         + "(and the Claude fallback). It waits for Wi-Fi unless allowed on cellular.")
                }
            }
            .navigationTitle("Settings")
            .toolbar {
                Button("Done") { dismiss() }
            }
            .task { await live.connect() }
        }
    }
}
