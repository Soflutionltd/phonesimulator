// SPDX-License-Identifier: Apache-2.0
import Foundation

/// A macOS permission the helper needs to drive a macOS app, named as PhoneSimulator names it.
public enum MacPermission: String, CaseIterable, Equatable, Sendable {
    case screenRecording = "screen_recording"
    case accessibility

    /// What System Settings > Privacy & Security calls it.
    public var pane: String {
        switch self {
        case .screenRecording: return "Screen Recording"
        case .accessibility: return "Accessibility"
        }
    }

    /// The permissions a window helper needs: Screen Recording always, Accessibility when it reads or drives the app.
    public static func needed(accessibility: Bool) -> [MacPermission] {
        accessibility ? [.screenRecording, .accessibility] : [.screenRecording]
    }
}

/// The error a helper answers when macOS withholds a permission it needs, said so a program can act on it.
///
/// The text starts with a stable code and a JSON object naming the missing permissions and the program to allow,
/// then the sentence a person reads:
///
///     macos_permission_missing: {"permissions":["screen_recording"],"program":"PhoneSimulator Helper"} PhoneSimulator ...
public enum MacPermissionMissing {
    public static let code = "macos_permission_missing"
    /// The name macOS shows for the helper, in System Settings and in its own prompts.
    public static let program = "PhoneSimulator Helper"

    public static func message(_ missing: [MacPermission]) -> String {
        let ordered = MacPermission.allCases.filter(missing.contains)
        let names = ordered.map { "\"\($0.rawValue)\"" }.joined(separator: ",")
        let panes = ordered.map(\.pane).joined(separator: " and ")
        return "\(code): {\"permissions\":[\(names)],\"program\":\"\(program)\"} macOS has not allowed \(program) "
            + "\(panes): allow it in System Settings > Privacy & Security > \(panes), or run "
            + "`phonesimulator helper request`"
    }

    public static func failure(_ missing: [MacPermission]) -> HelperFailure {
        HelperFailure(message(missing), status: 403)
    }
}

/// Asking macOS for the permissions a helper lacks: each at most once in a process, and only those it lacks.
///
/// macOS shows its own prompt for a permission only the first time a program asks; after that, a program that asks
/// again is answered silently. Whether this program asked before is remembered (`asked`), so a person can be sent to
/// System Settings instead of waiting for a prompt that will not come.
public final class PermissionRequests: @unchecked Sendable {
    /// What one request did for one permission.
    public struct Part: Equatable, Sendable, Encodable {
        public let name: String
        /// Whether macOS had allowed it already.
        public let ok: Bool
        /// Whether macOS was asked for it now.
        public let requested: Bool
        /// Whether this program had asked for it before: macOS shows no prompt for it again.
        public let askedBefore: Bool

        public init(name: String, ok: Bool, requested: Bool, askedBefore: Bool) {
            self.name = name
            self.ok = ok
            self.requested = requested
            self.askedBefore = askedBefore
        }

        enum CodingKeys: String, CodingKey { case name, ok, requested, askedBefore = "asked_before" }
    }

    /// What `phonesimulator-helper request` prints.
    public struct Report: Equatable, Sendable, Encodable {
        public let parts: [Part]
        public var ok: Bool { parts.allSatisfy(\.ok) }

        public init(parts: [Part]) {
            self.parts = parts
        }

        enum CodingKeys: String, CodingKey { case ok, parts }

        public func encode(to encoder: Encoder) throws {
            var container = encoder.container(keyedBy: CodingKeys.self)
            try container.encode(ok, forKey: .ok)
            try container.encode(parts, forKey: .parts)
        }
    }

    private let granted: (MacPermission) -> Bool
    private let ask: (MacPermission) -> Void
    private let asked: (MacPermission) -> Bool
    private let remember: (MacPermission) -> Void
    private let lock = NSLock()
    private var done: Set<MacPermission> = []

    /// `granted` says whether macOS allows a permission now, `ask` asks macOS for it (showing its prompt when it
    /// will), and `asked` and `remember` read and keep whether this program asked for it before.
    public init(
        granted: @escaping (MacPermission) -> Bool, ask: @escaping (MacPermission) -> Void,
        asked: @escaping (MacPermission) -> Bool, remember: @escaping (MacPermission) -> Void
    ) {
        self.granted = granted
        self.ask = ask
        self.asked = asked
        self.remember = remember
    }

    /// Ask macOS for each of `needed` it does not allow, unless this process asked for it already, and say what was
    /// done for each.
    public func request(_ needed: [MacPermission]) -> Report {
        Report(parts: needed.map { permission in
            if granted(permission) {
                return Part(name: permission.rawValue, ok: true, requested: false, askedBefore: asked(permission))
            }
            let before = asked(permission)
            let first = lock.withLock { done.insert(permission).inserted }
            if first {
                ask(permission)
                remember(permission)
            }
            return Part(name: permission.rawValue, ok: false, requested: first, askedBefore: before)
        })
    }

    /// Which of `needed` macOS does not allow now.
    public func missing(_ needed: [MacPermission]) -> [MacPermission] {
        needed.filter { !granted($0) }
    }
}
