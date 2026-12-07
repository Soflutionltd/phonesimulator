// SPDX-License-Identifier: Apache-2.0
import Foundation
import Testing

@testable import HelperCore

@Suite struct PermissionsTests {
    /// A Mac's grants and what was asked of it, kept in memory.
    final class FakeMac: @unchecked Sendable {
        var allowed: Set<MacPermission>
        var askedBefore: Set<MacPermission>
        var asks: [MacPermission] = []

        init(allowed: Set<MacPermission> = [], askedBefore: Set<MacPermission> = []) {
            self.allowed = allowed
            self.askedBefore = askedBefore
        }

        func requests() -> PermissionRequests {
            PermissionRequests(
                granted: { self.allowed.contains($0) }, ask: { self.asks.append($0) },
                asked: { self.askedBefore.contains($0) }, remember: { self.askedBefore.insert($0) }
            )
        }
    }

    @Test func aWindowNeedsAccessibilityOnlyWhenItReadsTheApp() {
        #expect(MacPermission.needed(accessibility: true) == [.screenRecording, .accessibility])
        #expect(MacPermission.needed(accessibility: false) == [.screenRecording])
        #expect(MacPermission.screenRecording.pane == "Screen Recording")
        #expect(MacPermission.accessibility.pane == "Accessibility")
    }

    @Test func theMissingPermissionErrorStartsWithItsCodeAndJSON() throws {
        let message = MacPermissionMissing.message([.accessibility, .screenRecording])
        let prefix = "macos_permission_missing: "
        #expect(message.hasPrefix(prefix))
        let rest = message.dropFirst(prefix.count)
        let end = try #require(rest.firstIndex(of: "}"))
        let object = try JSONSerialization.jsonObject(with: Data(rest[...end].utf8)) as? [String: Any]
        #expect(object?["permissions"] as? [String] == ["screen_recording", "accessibility"])
        #expect(object?["program"] as? String == "PhoneSimulator Helper")
        #expect(rest[rest.index(after: end)...].hasPrefix(" macOS has not allowed PhoneSimulator Helper Screen Recording and Accessibility"))
        let one = MacPermissionMissing.failure([.screenRecording])
        #expect(one.status == 403)
        #expect(one.message.hasPrefix(#"macos_permission_missing: {"permissions":["screen_recording"],"program":"PhoneSimulator Helper"} "#))
    }

    @Test func onlyWhatIsMissingIsAskedForAndOnlyOnceInAProcess() {
        let mac = FakeMac(allowed: [.accessibility])
        let requests = mac.requests()
        let first = requests.request([.screenRecording, .accessibility])
        #expect(mac.asks == [.screenRecording])
        #expect(first.parts == [
            .init(name: "screen_recording", ok: false, requested: true, askedBefore: false),
            .init(name: "accessibility", ok: true, requested: false, askedBefore: false),
        ])
        #expect(!first.ok)
        let again = requests.request([.screenRecording])
        #expect(mac.asks == [.screenRecording])
        #expect(again.parts == [.init(name: "screen_recording", ok: false, requested: false, askedBefore: true)])
        #expect(requests.missing([.screenRecording, .accessibility]) == [.screenRecording])
    }

    @Test func aPermissionAskedForBeforeIsSaidSo() throws {
        let mac = FakeMac(allowed: [.screenRecording], askedBefore: [.accessibility, .screenRecording])
        let report = mac.requests().request([.screenRecording, .accessibility])
        #expect(mac.asks == [.accessibility])
        #expect(report.parts.map(\.askedBefore) == [true, true])
        let printed = String(decoding: JSON.encode(report), as: UTF8.self)
        #expect(printed.contains(#""asked_before":true"#))
        #expect(printed.contains(#""ok":false"#))
        #expect(mac.requests().request([.screenRecording]).ok)
    }
}
