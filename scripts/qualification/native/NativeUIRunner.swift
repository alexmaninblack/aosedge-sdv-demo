// SPDX-FileCopyrightText: 2026 maninblack
// SPDX-License-Identifier: MIT
// Test-only GUI-session client. No Cloud, vehicle RPC, shell or network listener.
import AppKit
import ApplicationServices
import CryptoKit
import Darwin

let nativeActions: Set<String> = ["driving.safe-stop", "driving.autopilot", "driving.brake-maneuver", "driving.tire-maneuver", "driving.return-to-road"]
let fixtureBundle = "org.aosedge.sdv.qualification.control-fixture"
let clientBundle = "org.aosedge.sdv.qualification.native-ui-runner"
let controlStages = ["native-controls-autopilot": "driving.autopilot", "native-controls-safe-stop": "driving.safe-stop",
    "native-controls-brake": "driving.brake-maneuver", "native-controls-tire": "driving.tire-maneuver",
    "native-controls-brake-return": "driving.return-to-road", "native-controls-tire-return": "driving.return-to-road"]
let campaignStages = ["vdp-v1-safe":"driving.safe-stop", "vdp-v2-safe":"driving.safe-stop", "vdp-v3-safe":"driving.safe-stop",
    "brake-v1-maneuver":"driving.brake-maneuver", "brake-v2-maneuver":"driving.brake-maneuver", "brake-v3-maneuver":"driving.brake-maneuver",
    "tire-v1-maneuver":"driving.tire-maneuver", "return-to-road":"driving.return-to-road",
    "moving-sota-autopilot":"driving.autopilot", "moving-sota-safe-stop":"driving.safe-stop",
    "campaign-brake-moving-maneuver":"driving.brake-maneuver", "campaign-brake-moving-return":"driving.return-to-road",
    "campaign-tire-moving-maneuver":"driving.tire-maneuver", "campaign-tire-moving-return":"driving.return-to-road"]
let promoStages = ["promo-s1-drive":"driving.autopilot", "promo-s2-drive":"driving.autopilot",
    "promo-s2b-drive":"driving.autopilot", "promo-s2c-drive":"driving.autopilot", "promo-s3a-drive":"driving.autopilot",
    "promo-s3b-drive":"driving.autopilot", "promo-s4-drive":"driving.autopilot", "promo-s5-drive":"driving.autopilot",
    "promo-s6-drive":"driving.autopilot", "promo-s7-drive":"driving.autopilot",
    "promo-s1-safe":"driving.safe-stop", "promo-s2b-safe":"driving.safe-stop", "promo-s3b-safe":"driving.safe-stop",
    "promo-s4-return":"driving.return-to-road", "promo-s5-return":"driving.return-to-road",
    "promo-s6-return":"driving.return-to-road", "promo-s7-return":"driving.return-to-road",
    "promo-s4-brake":"driving.brake-maneuver", "promo-s5-tire":"driving.tire-maneuver", "promo-s6-brake":"driving.brake-maneuver",
    "promo-s6-off":"driving.external-network", "promo-s6-on":"driving.external-network"]
let liveStages = controlStages.merging(campaignStages) { first, _ in first }.merging(promoStages) { first, _ in first }
func scenarioStages(_ name: String?) -> [String: String]? {
    switch name {
    case nil, "native-controls": return controlStages
    case "continuous-campaign": return campaignStages
    case "promo-capture": return promoStages
    case "moving-sota": return ["moving-sota-autopilot":"driving.autopilot", "moving-sota-safe-stop":"driving.safe-stop"]
    default: return nil
    }
}
func validScenario(_ value: Any?) -> Bool {
    guard let value = value else { return true }
    guard let name = value as? String else { return false }
    return scenarioStages(name) != nil
}
func networkCanvasPoint(_ frame: CGRect, safe: CGRect, brake: CGRect) throws -> CGPoint {
    let sx = frame.width / 520, sy = frame.height / 600
    try requirePilot(sx.isFinite && sy.isFinite && sx > 0.3 && sy > 0.3
        && abs(safe.midX - (frame.minX+427*sx)) < 3 && abs(safe.midY - (frame.maxY-46*sy)) < 3
        && abs(brake.midX - (frame.minX+260*sx)) < 3 && abs(brake.midY - (frame.maxY-156*sy)) < 3,
        "NETWORK_CANVAS_GEOMETRY_CHANGED")
    return CGPoint(x: frame.minX+260*sx, y: frame.maxY-104*sy)
}
func exactProcess<T>(_ pid: pid_t, direct: T?, listed: () -> [T], identifier: (T) -> pid_t) -> T? {
    if let direct = direct { return identifier(direct) == pid ? direct : nil }
    return listed().first { identifier($0) == pid }
}

struct PilotFailure: Error { let code: String }
func requirePilot(_ condition: Bool, _ code: String) throws {
    if !condition { throw PilotFailure(code: code) }
}
func jsonData(_ value: [String: Any]) throws -> Data {
    try JSONSerialization.data(withJSONObject: value, options: [.sortedKeys])
}
func exclusive(_ path: URL, _ value: [String: Any]) throws {
    let fd = Darwin.open(path.path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600)
    try requirePilot(fd >= 0, "REQUEST_ALREADY_CLAIMED")
    let stream = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
    try stream.write(contentsOf: jsonData(value)); try stream.synchronize(); try stream.close()
}
func privateEntry(_ path: URL, directory: Bool) throws {
    let properties = try FileManager.default.attributesOfItem(atPath: path.path)
    try requirePilot(properties[.type] as? FileAttributeType == (directory ? .typeDirectory : .typeRegular), "PRIVATE_ENTRY_INVALID")
    try requirePilot(properties[.ownerAccountID] as? Int == Int(getuid()), "PRIVATE_ENTRY_OWNER_INVALID")
    try requirePilot(properties[.posixPermissions] as? Int == (directory ? 0o700 : 0o600), "PRIVATE_ENTRY_MODE_INVALID")
}

struct PilotRequest {
    let id: String
    let operation: String
    let pid: pid_t
    let digest: String
    let action: String?
    let frame: [CGFloat]?
    let binding: [String: String]?

    init(_ value: [String: Any], filename: String) throws {
        let common: Set<String> = ["schemaVersion", "requestId", "operation", "pid", "executableSha256"]
        let operation = value["operation"] as? String ?? ""
        var extra: Set<String> = operation == "click" ? ["action"] : operation == "place" ? ["frame"] : []
        if value["binding"] != nil { extra.insert("binding") }
        let schema = value["schemaVersion"] as? NSNumber
        try requirePilot(Set(value.keys) == common.union(extra) && schema?.intValue == 1
            && schema.map { CFGetTypeID($0) != CFBooleanGetTypeID() } == true, "REQUEST_SCHEMA_INVALID")
        let id = value["requestId"] as? String ?? ""
        try requirePilot(UUID(uuidString: id)?.uuidString.lowercased() == id && filename == id + ".json", "REQUEST_ID_INVALID")
        try requirePilot(["inspect", "click", "place", "quit"].contains(operation), "REQUEST_OPERATION_INVALID")
        let pidNumber = value["pid"] as? NSNumber
        try requirePilot(pidNumber.map { CFGetTypeID($0) != CFBooleanGetTypeID() } == true, "REQUEST_PID_INVALID")
        let pid = value["pid"] as? Int ?? 0
        try requirePilot(pid > 1 && pid <= Int(Int32.max), "REQUEST_PID_INVALID")
        let digest = value["executableSha256"] as? String ?? ""
        try requirePilot(digest.range(of: "^[a-f0-9]{64}$", options: .regularExpression) != nil, "REQUEST_DIGEST_INVALID")
        var frame: [CGFloat]?
        if operation == "place" {
            let numbers = value["frame"] as? [Double] ?? []
            try requirePilot(numbers.count == 4 && numbers.allSatisfy { $0.isFinite && abs($0) < 16000 }
                && numbers[2] >= 360 && numbers[3] >= 390, "REQUEST_FRAME_INVALID")
            frame = numbers.map { CGFloat($0) }
        }
        let action = value["action"] as? String
        if operation == "click" { try requirePilot(nativeActions.contains(action ?? "") || action == "driving.external-network", "REQUEST_ACTION_INVALID") }
        var binding: [String: String]?
        if value["binding"] != nil {
            guard let b = value["binding"] as? [String: String] else { throw PilotFailure(code: "LIVE_BINDING_INVALID") }
            try requirePilot(Set(b.keys) == ["candidate", "test", "sessionId", "stage"]
                && b["candidate"]?.range(of: "^[a-f0-9]{64}$", options: .regularExpression) != nil
                && ["test", "sessionId"].allSatisfy { key in UUID(uuidString: b[key] ?? "")?.uuidString.lowercased() == b[key] }
                && (operation == "quit" && b["stage"] == "native-controls-close"
                    || operation == "click" && liveStages[b["stage"] ?? ""] == action), "LIVE_BINDING_INVALID")
            binding = b
        }
        if action == "driving.external-network" {
            try requirePilot(["promo-s6-off", "promo-s6-on"].contains(binding?["stage"] ?? ""), "NETWORK_COORDINATE_SCOPE_REFUSED")
        }
        self.id = id; self.operation = operation; self.pid = pid_t(pid)
        self.digest = digest; self.action = action; self.frame = frame; self.binding = binding
    }
}
// End pure request validation.

func attribute(_ element: AXUIElement, _ name: String) -> CFTypeRef? {
    var value: CFTypeRef?
    return AXUIElementCopyAttributeValue(element, name as CFString, &value) == .success ? value : nil
}
func stringAttribute(_ element: AXUIElement, _ name: String) -> String? { attribute(element, name) as? String }
func boolAttribute(_ element: AXUIElement, _ name: String) -> Bool? { attribute(element, name) as? Bool }
func matches(_ root: AXUIElement, identifier: String) throws -> [AXUIElement] {
    var stack: [(AXUIElement, Int)] = [(root, 0)], answer: [AXUIElement] = [], visited = 0
    while let (element, depth) = stack.popLast() {
        visited += 1
        try requirePilot(visited <= 2048 && depth <= 32, "UI_TREE_LIMIT")
        if stringAttribute(element, kAXIdentifierAttribute) == identifier { answer.append(element) }
        let children = attribute(element, kAXChildrenAttribute) as? [AXUIElement] ?? []
        stack += children.map { ($0, depth + 1) }
    }
    return answer
}
func unique(_ root: AXUIElement, _ identifier: String) throws -> AXUIElement {
    let found = try matches(root, identifier: identifier)
    try requirePilot(!found.isEmpty, "UI_ELEMENT_MISSING")
    try requirePilot(found.count == 1, "UI_ELEMENT_AMBIGUOUS")
    return found[0]
}
func pointAndSize(_ element: AXUIElement) throws -> CGRect {
    guard let p = attribute(element, kAXPositionAttribute), let s = attribute(element, kAXSizeAttribute),
          CFGetTypeID(p) == AXValueGetTypeID(), CFGetTypeID(s) == AXValueGetTypeID() else {
        throw PilotFailure(code: "UI_GEOMETRY_UNAVAILABLE")
    }
    var point = CGPoint.zero, size = CGSize.zero
    try requirePilot(AXValueGetValue(p as! AXValue, .cgPoint, &point)
        && AXValueGetValue(s as! AXValue, .cgSize, &size), "UI_GEOMETRY_UNAVAILABLE")
    let rect = CGRect(origin: point, size: size)
    try requirePilot([rect.minX, rect.minY, rect.width, rect.height].allSatisfy { $0.isFinite }
        && rect.width > 1 && rect.height > 1, "UI_GEOMETRY_INVALID")
    return rect
}

final class NativeClient: NSObject, NSApplicationDelegate {
    let root: URL
    let requests: URL
    var timer: Timer?
    var lastTrust: Bool?
    let live: [String: Any]?
    var targetLookup: [String: Any] = [:]

    init(root: URL, live: [String: Any]? = nil) {
        self.root = root; self.requests = root.appendingPathComponent("requests"); self.live = live
    }
    func checkBinding(_ request: PilotRequest) throws {
        guard let live = live else {
            try requirePilot(request.binding == nil, "LIVE_PROFILE_REQUIRED"); return
        }
        guard let binding = request.binding else { throw PilotFailure(code: "LIVE_BINDING_REQUIRED") }
        try requirePilot(["candidate", "test", "sessionId"].allSatisfy { binding[$0] == live[$0] as? String }
            && request.pid == pid_t(live["pid"] as? Int ?? 0)
            && request.digest == live["executableSha256"] as? String, "LIVE_PROFILE_MISMATCH")
        guard let stages = scenarioStages(live["scenario"] as? String) else { throw PilotFailure(code: "LIVE_PROFILE_INVALID") }
        try requirePilot(request.operation == "quit" || stages[binding["stage"] ?? ""] == request.action,
            "LIVE_SCENARIO_STAGE_INVALID")
    }
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        timer = Timer.scheduledTimer(withTimeInterval: 0.05, repeats: true) { [weak self] _ in self?.poll() }
        poll()
    }
    func publishStatus(_ trusted: Bool) {
        guard lastTrust != trusted else { return }
        lastTrust = trusted
        let value: [String: Any] = ["schemaVersion": 1, "pid": getpid(), "bundleId": clientBundle,
            "status": trusted ? "READY" : "ACCESSIBILITY_PERMISSION_REQUIRED"]
        try? jsonData(value).write(to: root.appendingPathComponent("runner-status.json"), options: .atomic)
    }
    func target(_ request: PilotRequest) throws -> (NSRunningApplication, AXUIElement, AXUIElement) {
        let expected = live.map { URL(fileURLWithPath: $0["executable"] as! String) }
            ?? root.appendingPathComponent("DrivingControlPilot.app/Contents/MacOS/ControlFixture")
        let bundle = live == nil ? fixtureBundle : "org.carla-ego-runtime.keyboard-control"
        let direct = NSRunningApplication(processIdentifier: request.pid)
        var listed: [NSRunningApplication]? = nil
        let resolved = exactProcess(request.pid, direct: direct, listed: {
            let apps = NSWorkspace.shared.runningApplications; listed = apps; return apps
        }, identifier: { $0.processIdentifier })
        targetLookup = ["initializerResolved": direct != nil, "workspaceLookupAttempted": listed != nil,
            "exactWorkspaceResolved": listed?.contains { $0.processIdentifier == request.pid } ?? false,
            "kernelProcessPresent": Darwin.kill(request.pid, 0) == 0]
        guard let app = resolved else { throw PilotFailure(code: "TARGET_PROCESS_MISSING") }
        try requirePilot(!app.isTerminated && app.bundleIdentifier == bundle
            && app.executableURL?.standardizedFileURL == expected.standardizedFileURL, "TARGET_PROCESS_MISMATCH")
        let digest = SHA256.hash(data: try Data(contentsOf: expected)).map { String(format: "%02x", $0) }.joined()
        try requirePilot(digest == request.digest, "TARGET_DIGEST_MISMATCH")
        let ax = AXUIElementCreateApplication(request.pid)
        AXUIElementSetMessagingTimeout(ax, 2)
        let window = try unique(ax, "driving.window")
        try requirePilot(boolAttribute(window, kAXMinimizedAttribute) == false, "TARGET_WINDOW_MINIMIZED")
        return (app, ax, window)
    }
    func poll() {
        let trusted = AXIsProcessTrustedWithOptions(nil)
        publishStatus(trusted)
        guard let entries = try? FileManager.default.contentsOfDirectory(at: requests, includingPropertiesForKeys: nil) else { return }
        for path in entries.sorted(by: { $0.lastPathComponent < $1.lastPathComponent }) where path.pathExtension == "json" {
            let receipt = path.deletingPathExtension().appendingPathExtension("receipt")
            let intent = path.deletingPathExtension().appendingPathExtension("intent")
            if FileManager.default.fileExists(atPath: receipt.path) || FileManager.default.fileExists(atPath: intent.path) { continue }
            let began = ProcessInfo.processInfo.systemUptime
            var sent = false, layoutAttempted = false, id = path.deletingPathExtension().lastPathComponent
            var output: [String: Any] = [:]
            targetLookup = [:]
            do {
                try privateEntry(path, directory: false)
                let data = try Data(contentsOf: path)
                try requirePilot(data.count <= 4096, "REQUEST_TOO_LARGE")
                guard let value = try JSONSerialization.jsonObject(with: data) as? [String: Any] else { throw PilotFailure(code: "REQUEST_SCHEMA_INVALID") }
                let request = try PilotRequest(value, filename: path.lastPathComponent); id = request.id
                try checkBinding(request)
                try requirePilot(trusted || request.operation == "quit", "ACCESSIBILITY_PERMISSION_REQUIRED")
                if request.operation == "quit" {
                    try exclusive(receipt, ["requestId": id, "outcome": "PASS", "code": "RUNNER_CLOSED", "inputDispatched": false])
                    timer?.invalidate(); NSApp.terminate(nil); return
                }
                let (app, _, window) = try target(request)
                let resolved = ProcessInfo.processInfo.systemUptime
                if request.operation == "inspect" {
                    var buttons: [[String: Any]] = []
                    for action in nativeActions.sorted() {
                        let element = try unique(window, action), rect = try pointAndSize(element)
                        try requirePilot(stringAttribute(element, kAXRoleAttribute) == kAXButtonRole, "UI_ROLE_MISMATCH")
                        buttons.append(["id": action, "enabled": boolAttribute(element, kAXEnabledAttribute) ?? false,
                            "frame": [rect.minX, rect.minY, rect.width, rect.height]])
                    }
                    output = ["outcome": "PASS", "code": "UI_CONTRACT_OBSERVED", "buttons": buttons]
                } else if request.operation == "place", let frame = request.frame {
                    var point = CGPoint(x: frame[0], y: frame[1]), size = CGSize(width: frame[2], height: frame[3])
                    guard let p = AXValueCreate(.cgPoint, &point), let s = AXValueCreate(.cgSize, &size) else { throw PilotFailure(code: "LAYOUT_VALUE_INVALID") }
                    try exclusive(intent, ["requestId": id, "state": "LAYOUT_INTENT", "pid": request.pid])
                    layoutAttempted = true
                    try requirePilot(AXUIElementSetAttributeValue(window, kAXPositionAttribute as CFString, p) == .success
                        && AXUIElementSetAttributeValue(window, kAXSizeAttribute as CFString, s) == .success, "LAYOUT_CHANGE_UNCONFIRMED")
                    output = ["outcome": "PASS", "code": "LAYOUT_REQUESTED"]
                } else if request.operation == "click", let action = request.action {
                    try requirePilot(app.activate(options: []), "TARGET_ACTIVATION_REFUSED")
                    let deadline = ProcessInfo.processInfo.systemUptime + 1
                    while !app.isActive && ProcessInfo.processInfo.systemUptime < deadline { RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.02)) }
                    try requirePilot(app.isActive, "TARGET_NOT_FOREGROUND")
                    let coordinate = action == "driving.external-network"
                    let element = try unique(window, coordinate ? "driving.controls" : action)
                    try requirePilot(stringAttribute(element, kAXRoleAttribute) == (coordinate ? kAXGroupRole : kAXButtonRole), "UI_ROLE_MISMATCH")
                    if !coordinate { try requirePilot(boolAttribute(element, kAXEnabledAttribute) == true, "UI_ELEMENT_DISABLED") }
                    let frame = try pointAndSize(element)
                    var location = CGPoint(x: frame.midX, y: frame.midY)
                    if coordinate {
                        // Exact pinned ControlView canvas (520×600), scene controls
                        // present. No caller-supplied point and no general fallback.
                        try requirePilot(live?["scenario"] as? String == "promo-capture", "NETWORK_COORDINATE_SCOPE_REFUSED")
                        let safe = try pointAndSize(unique(window, "driving.safe-stop"))
                        let brake = try pointAndSize(unique(window, "driving.brake-maneuver"))
                        location = try networkCanvasPoint(frame, safe: safe, brake: brake)
                    }
                    var hit: AXUIElement?
                    try requirePilot(AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(location.x), Float(location.y), &hit) == .success,
                                     "UI_HIT_TEST_UNAVAILABLE")
                    try requirePilot(hit.map { CFEqual($0, element) } == true, "UI_ELEMENT_OBSTRUCTED")
                    let (_, _, freshWindow) = try target(request), fresh = try unique(freshWindow, coordinate ? "driving.controls" : action)
                    let freshFrame = try pointAndSize(fresh)
                    try requirePilot(CFEqual(fresh, element) && freshFrame == frame
                        && (coordinate || boolAttribute(fresh, kAXEnabledAttribute) == true) && app.isActive, "UI_TARGET_CHANGED")
                    guard let down = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: location, mouseButton: .left),
                          let up = CGEvent(mouseEventSource: nil, mouseType: .leftMouseUp, mouseCursorPosition: location, mouseButton: .left) else {
                        throw PilotFailure(code: "UI_INPUT_UNAVAILABLE")
                    }
                    try exclusive(intent, ["requestId": id, "state": "MOUSE_INPUT_INTENT", "pid": request.pid, "action": action])
                    if let binding = request.binding {
                        try exclusive(root.appendingPathComponent(binding["stage"]! + ".intent"),
                            ["requestId": id, "binding": binding, "state": "LIVE_MOUSE_INPUT_INTENT"])
                    }
                    sent = true
                    down.post(tap: .cghidEventTap); up.post(tap: .cghidEventTap)
                    output = ["outcome": "INPUT_DISPATCHED", "code": "MOUSE_DOWN_UP_POSTED", "action": action,
                        "resolvedFrame": [frame.minX, frame.minY, frame.width, frame.height]]
                    if let binding = request.binding { output["binding"] = binding }
                }
                output["resolveSeconds"] = resolved - began
            } catch let error as PilotFailure {
                output = ["outcome": sent || layoutAttempted ? "UNCERTAIN" : "BLOCKED", "code": error.code]
            } catch {
                output = ["outcome": sent || layoutAttempted ? "UNCERTAIN" : "BLOCKED", "code": "PILOT_REQUEST_UNAVAILABLE"]
            }
            output["requestId"] = id; output["inputDispatched"] = sent
            if !targetLookup.isEmpty { output["targetLookup"] = targetLookup }
            output["runnerSeconds"] = ProcessInfo.processInfo.systemUptime - began
            try? exclusive(receipt, output)
        }
    }
}

umask(0o077)
if CommandLine.arguments.contains("--self-test") {
    let id = "01234567-89ab-cdef-0123-456789abcdef"
    let valid: [String: Any] = ["schemaVersion": 1, "requestId": id, "operation": "click", "pid": 12345,
        "executableSha256": String(repeating: "a", count: 64), "action": "driving.safe-stop"]
    do {
        try requirePilot(scenarioStages("moving-sota") == ["moving-sota-autopilot":"driving.autopilot", "moving-sota-safe-stop":"driving.safe-stop"], "MOVING_SCOPE_INVALID")
        try requirePilot(scenarioStages("moving-sota")?["brake-v1-maneuver"] == nil && scenarioStages("unknown") == nil, "MOVING_SCOPE_INVALID")
        try requirePilot(validScenario(nil) && validScenario("moving-sota")
            && !validScenario(1) && !validScenario(false) && !validScenario("unknown"), "SCENARIO_TYPE_INVALID")
        var listedCalls = 0
        let listing = { () -> [Int32] in listedCalls += 1; return [99, 42] }
        try requirePilot(exactProcess(42, direct: nil, listed: listing, identifier: { $0 }) == 42
            && listedCalls == 1, "EXACT_PROCESS_LOOKUP_INVALID")
        try requirePilot(exactProcess(42, direct: Int32(42), listed: listing, identifier: { $0 }) == 42
            && listedCalls == 1, "EXACT_PROCESS_LOOKUP_INVALID")
        try requirePilot(exactProcess(42, direct: Int32(99), listed: listing, identifier: { $0 }) == nil
            && listedCalls == 1 && exactProcess(43, direct: nil, listed: listing, identifier: { $0 }) == nil,
            "EXACT_PROCESS_LOOKUP_INVALID")
        _ = try PilotRequest(valid, filename: id + ".json")
        for change in [["action": "driving.delete-test"], ["operation": "shell"], ["requestId": "bad"], ["pid": 1], ["pid": true], ["schemaVersion": true], ["unexpected": true]] as [[String: Any]] {
            var broken = valid; for (key, value) in change { broken[key] = value }
            if (try? PilotRequest(broken, filename: id + ".json")) != nil { exit(2) }
        }
        var liveValid = valid
        liveValid["binding"] = ["candidate": String(repeating: "b", count: 64), "test": id,
            "sessionId": id, "stage": "native-controls-safe-stop"]
        _ = try PilotRequest(liveValid, filename: id + ".json")
        for change in [["stage": "native-controls-autopilot"], ["test": "bad"], ["candidate": "latest"], ["extra": "bad"]] {
            var broken = liveValid, binding = liveValid["binding"] as! [String: String]
            for (key, value) in change { binding[key] = value }; broken["binding"] = binding
            if (try? PilotRequest(broken, filename: id + ".json")) != nil { exit(2) }
        }
        var network = liveValid; network["action"] = "driving.external-network"
        for stage in ["promo-s6-off", "promo-s6-on"] {
            var binding = network["binding"] as! [String: String]; binding["stage"] = stage; network["binding"] = binding
            _ = try PilotRequest(network, filename: id + ".json")
        }
        network.removeValue(forKey: "binding")
        try requirePilot((try? PilotRequest(network, filename: id + ".json")) == nil, "UNBOUND_COORDINATE_ACCEPTED")
        try requirePilot(scenarioStages("moving-sota")?["promo-s6-off"] == nil
            && scenarioStages("promo-capture")?["promo-s6-off"] == "driving.external-network", "NETWORK_SCENARIO_SCOPE_INVALID")
        for scale in [CGFloat(1), CGFloat(0.6), CGFloat(2)] {
            let frame = CGRect(x: 100, y: 200, width: 520*scale, height: 600*scale)
            let safe = CGRect(x: 100+352*scale, y: 200+530*scale, width: 150*scale, height: 48*scale)
            let brake = CGRect(x: 100+182*scale, y: 200+426*scale, width: 156*scale, height: 36*scale)
            let point = try networkCanvasPoint(frame, safe: safe, brake: brake)
            try requirePilot(abs(point.x-(100+260*scale)) < 0.00001
                && abs(point.y-(200+496*scale)) < 0.00001, "NETWORK_COORDINATE_UNIT_FAILED")
            try requirePilot((try? networkCanvasPoint(frame, safe: safe.offsetBy(dx: 10, dy: 0), brake: brake)) == nil,
                "NETWORK_GEOMETRY_CHANGE_ACCEPTED")
        }
        print("PASS native UI request guards, including exact two-control coordinate scope"); exit(0)
    } catch { exit(2) }
}
guard CommandLine.arguments.count == 2 else { exit(2) }
let root = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true).standardizedFileURL
let parent = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("SDV-Qualification", isDirectory: true)
guard root.deletingLastPathComponent() == parent,
      root.lastPathComponent.range(of: "^native-ui-(pilot|live)-[0-9]{8}(-[a-z0-9]+)?$", options: .regularExpression) != nil else { exit(2) }
do { try privateEntry(root, directory: true); try privateEntry(root.appendingPathComponent("requests"), directory: true) } catch { exit(2) }
var live: [String: Any]?
if root.lastPathComponent.hasPrefix("native-ui-live-") {
    do {
        let path = root.appendingPathComponent("live-profile.json")
        try privateEntry(path, directory: false)
        let data = try Data(contentsOf: path)
        try requirePilot(data.count < 4096, "LIVE_PROFILE_INVALID")
        guard let value = try JSONSerialization.jsonObject(with: data) as? [String: Any] else { exit(2) }
        let fields: Set<String> = ["candidate", "test", "sessionId", "pid", "executableSha256", "executable"]
        try requirePilot(Set(value.keys) == fields || Set(value.keys) == fields.union(["scenario"]), "LIVE_PROFILE_INVALID")
        try requirePilot(validScenario(value["scenario"]), "LIVE_PROFILE_INVALID")
        let candidate = value["candidate"] as? String ?? ""
        let expected = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(
            "AosEdge SDV Packages/versions/" + candidate + "/demo-artifacts/aosedge-sdv-demo/host-runtime/ui/native/Driving Control.app/Contents/MacOS/KeyboardControl")
        try requirePilot(value["executable"] as? String == expected.path, "LIVE_PROFILE_PATH_INVALID")
        _ = try PilotRequest(["schemaVersion": 1, "requestId": "01234567-89ab-cdef-0123-456789abcdef",
            "operation": "click", "pid": value["pid"]!, "executableSha256": value["executableSha256"]!,
            "action": "driving.autopilot", "binding": ["candidate": candidate, "test": value["test"]!,
            "sessionId": value["sessionId"]!, "stage": "native-controls-autopilot"]],
            filename: "01234567-89ab-cdef-0123-456789abcdef.json")
        live = value
    } catch { exit(2) }
}
let application = NSApplication.shared
let client = NativeClient(root: root, live: live)
application.delegate = client
application.run()
