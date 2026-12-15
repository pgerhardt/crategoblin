import Foundation
import Security

/// What the app needs to reach the box. Kept in UserDefaults, apart from the Cloudflare
/// Access service token secret, which goes in the Keychain.
final class Settings: ObservableObject {
    static let shared = Settings()

    /// Default: the box's Tailscale listener (no Access there; private addresses only).
    static let defaultBox = "http://100.126.74.24:8797"

    @Published var boxURL: String { didSet { save("boxURL", boxURL) } }
    @Published var accessClientID: String { didSet { save("accessClientID", accessClientID) } }
    @Published var accessClientSecret: String {
        didSet { Keychain.set("accessClientSecret", accessClientSecret) }
    }
    /// "4k60", "4k30" or "1080p60" (HD). HD by default: the box names a record from a
    /// 1024 px still, which HD fills as well as 4K, and the file is a quarter the size.
    @Published var quality: String { didSet { save("quality", quality) } }
    /// "0.5" (ultra wide, sees the whole crate, focuses close) or "1"
    @Published var lens: String { didSet { save("lens", lens) } }
    @Published var videoOnCellular: Bool { didSet { save("videoOnCellular", videoOnCellular) } }
    @Published var sendVideo: Bool { didSet { save("sendVideo", sendVideo) } }
    @Published var readText: Bool { didSet { save("readText", readText) } }

    private init() {
        let d = UserDefaults.standard
        boxURL = d.string(forKey: "boxURL") ?? Settings.defaultBox
        accessClientID = d.string(forKey: "accessClientID") ?? ""
        accessClientSecret = Keychain.get("accessClientSecret") ?? ""
        quality = d.string(forKey: "quality") ?? "1080p60"
        lens = d.string(forKey: "lens") ?? "0.5"
        videoOnCellular = d.object(forKey: "videoOnCellular") as? Bool ?? false
        sendVideo = d.object(forKey: "sendVideo") as? Bool ?? true
        readText = d.object(forKey: "readText") as? Bool ?? true
    }

    private func save(_ key: String, _ value: Any) {
        UserDefaults.standard.set(value, forKey: key)
    }

    var base: URL? {
        URL(string: boxURL.trimmingCharacters(in: .whitespacesAndNewlines)
            .trimmingCharacters(in: CharacterSet(charactersIn: "/")))
    }

    /// Headers every request carries (the Access service token, when one is set).
    var authHeaders: [String: String] {
        guard !accessClientID.isEmpty, !accessClientSecret.isEmpty else { return [:] }
        return ["CF-Access-Client-Id": accessClientID,
                "CF-Access-Client-Secret": accessClientSecret]
    }
}

enum Keychain {
    static func set(_ key: String, _ value: String) {
        let base: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                   kSecAttrAccount as String: key,
                                   kSecAttrService as String: "crategoblin"]
        SecItemDelete(base as CFDictionary)
        guard !value.isEmpty else { return }
        var add = base
        add[kSecValueData as String] = Data(value.utf8)
        add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        SecItemAdd(add as CFDictionary, nil)
    }

    static func get(_ key: String) -> String? {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                kSecAttrAccount as String: key,
                                kSecAttrService as String: "crategoblin",
                                kSecReturnData as String: true,
                                kSecMatchLimit as String: kSecMatchLimitOne]
        var out: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess,
              let data = out as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }
}
