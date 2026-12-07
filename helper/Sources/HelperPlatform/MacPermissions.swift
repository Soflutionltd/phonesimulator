// SPDX-License-Identifier: Apache-2.0
import ApplicationServices
import CoreGraphics
import Foundation
import HelperCore
import ScreenCaptureKit

/// This process's macOS grants: checked without asking (`check`), or asked for where they are missing (`requests`).
/// Window enumeration is attempted only after Screen Recording is already allowed. The report contains counts, never
/// window titles.
public enum MacPermissions {
    public static func check() async -> SelfCheckReport {
        let trusted = AXIsProcessTrusted()
        let allow = "allow \(MacPermissionMissing.program) in System Settings > Privacy & Security > "
        var parts: [SelfCheckReport.Part] = [
            .init(name: "accessibility", ok: trusted, detail: trusted ? "the helper is trusted" : allow + "Accessibility")
        ]
        guard CGPreflightScreenCaptureAccess() else {
            parts.append(.init(name: "screen_recording", ok: false, detail: allow + "Screen Recording"))
            return SelfCheckReport(parts: parts)
        }
        do {
            let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: false)
            parts.append(.init(name: "screen_recording", ok: true, detail: "ScreenCaptureKit listed \(content.windows.count) windows"))
        } catch {
            parts.append(.init(name: "screen_recording", ok: false, detail: HelperFailure.from(error).message))
        }
        return SelfCheckReport(parts: parts)
    }

    /// Whether macOS allows a permission now, without asking for it.
    public static func granted(_ permission: MacPermission) -> Bool {
        switch permission {
        case .screenRecording: return CGPreflightScreenCaptureAccess()
        case .accessibility: return AXIsProcessTrusted()
        }
    }

    /// Ask macOS for a permission: it shows its own prompt the first time this program asks.
    static func ask(_ permission: MacPermission) {
        switch permission {
        case .screenRecording:
            _ = CGRequestScreenCaptureAccess()
        case .accessibility:
            let options = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
            _ = AXIsProcessTrustedWithOptions(options)
        }
    }

    /// Where whether this program asked before is kept: its own defaults, whichever way it was started.
    private static let defaults = UserDefaults.standard

    private static func key(_ permission: MacPermission) -> String { "requested.\(permission.rawValue)" }

    /// This process's requests: each missing permission is asked for at most once while it runs.
    public static let requests = PermissionRequests(
        granted: granted, ask: ask,
        asked: { defaults.bool(forKey: key($0)) }, remember: { defaults.set(true, forKey: key($0)) }
    )
}
