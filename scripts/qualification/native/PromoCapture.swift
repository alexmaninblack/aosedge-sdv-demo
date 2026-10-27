// SPDX-FileCopyrightText: 2026 maninblack
// SPDX-License-Identifier: MIT
import AppKit
import AVFoundation
import ScreenCaptureKit
import CoreMedia
import CryptoKit
import ApplicationServices
import Vision
import CoreImage
import Darwin

// This background-only app has no window, activation, input or Cloud API.
struct CaptureFailure: Error { let code: String }
func requireCapture(_ condition: Bool, _ code: String) throws {
    if !condition { throw CaptureFailure(code: code) }
}
func hostSeconds() -> Double { CMClockGetTime(CMClockGetHostTimeClock()).seconds }
func jsonFile(_ value: [String: Any], _ url: URL) throws {
    let data = try JSONSerialization.data(withJSONObject: value, options: [.prettyPrinted, .sortedKeys])
    try data.write(to: url, options: .atomic)
    try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
}
func desktopUnlocked() -> Bool {
    guard let s = CGSessionCopyCurrentDictionary() as? [String: Any] else { return false }
    return s[kCGSessionOnConsoleKey as String] as? Bool == true
        && s[kCGSessionLoginDoneKey as String] as? Bool == true
        && s["CGSSessionScreenIsLocked"] as? Bool != true
}
func captureAttribute(_ element: AXUIElement, _ name: String) -> CFTypeRef? {
    var value: CFTypeRef?
    return AXUIElementCopyAttributeValue(element, name as CFString, &value) == .success ? value : nil
}
func consentPhrase(_ raw: String) -> Bool {
    let text = raw.lowercased().split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    return ["private window picker", "requesting to bypass", "would like to record", "would like to access",
            "requires your permission", "screen & system audio recording"].contains(where: text.contains)
}
func dialogSurface(role: String, subrole: String, title: String, modal: Bool) -> Bool {
    modal || [kAXDialogSubrole, kAXSystemDialogSubrole].contains(subrole)
        || role == kAXSheetRole || role == "AXAlert" || consentPhrase(title)
}
func menuBarAgentExempt(owner: String, bundle: String, role: String, subrole: String,
                        title: String, modal: Bool?, bounds: CGRect?, menuBar: CGRect?) -> Bool {
    guard owner == "MenuBarAgent", bundle == "com.apple.MenuBarAgent",
          role == kAXWindowRole, subrole == kAXDialogSubrole, title.isEmpty, modal == false,
          let bounds = bounds, let menuBar = menuBar, menuBar.width > 0, menuBar.height > 0 else { return false }
    return bounds == menuBar
}
func captureBounds(_ element: AXUIElement) -> CGRect? {
    guard let p = captureAttribute(element, kAXPositionAttribute),
          let s = captureAttribute(element, kAXSizeAttribute),
          CFGetTypeID(p) == AXValueGetTypeID(), CFGetTypeID(s) == AXValueGetTypeID() else { return nil }
    var point = CGPoint.zero, size = CGSize.zero
    guard AXValueGetValue(p as! AXValue, .cgPoint, &point),
          AXValueGetValue(s as! AXValue, .cgSize, &size) else { return nil }
    return CGRect(origin: point, size: size)
}
func mainMenuBarStrip() -> CGRect? {
    let id = CGMainDisplayID(), display = CGDisplayBounds(CGMainDisplayID())
    guard let screen = NSScreen.screens.first(where: {
        ($0.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value == id
    }) else { return nil }
    let height = screen.frame.maxY - screen.visibleFrame.maxY
    guard height > 0, height < display.height, screen.frame.width == display.width else { return nil }
    return CGRect(x: display.minX, y: display.minY, width: display.width, height: height)
}
// Pure guard regression: no display, Accessibility, application or input access.
func guardSelfTest() throws {
    let strip = CGRect(x: 0, y: 0, width: 1800, height: 39)
    func exempt(owner: String = "MenuBarAgent", bundle: String = "com.apple.MenuBarAgent",
                role: String = kAXWindowRole, subrole: String = kAXDialogSubrole, title: String = "",
                modal: Bool? = false, bounds: CGRect? = CGRect(x: 0, y: 0, width: 1800, height: 39),
                menuBar: CGRect? = CGRect(x: 0, y: 0, width: 1800, height: 39)) -> Bool {
        menuBarAgentExempt(owner: owner, bundle: bundle, role: role, subrole: subrole,
                          title: title, modal: modal, bounds: bounds, menuBar: menuBar)
    }
    try requireCapture(exempt(), "UNIT_MENU_BAR_EXEMPTION_FAILED")
    let rejected = [exempt(owner: "OtherApp"), exempt(bundle: "other.MenuBarAgent"),
        exempt(role: kAXSheetRole), exempt(subrole: kAXSystemDialogSubrole), exempt(title: "Allow"),
        exempt(modal: true), exempt(modal: nil), exempt(bounds: nil), exempt(menuBar: nil),
        exempt(bounds: strip.offsetBy(dx: 1, dy: 0)), exempt(bounds: strip.offsetBy(dx: 0, dy: 1)),
        exempt(bounds: CGRect(x: 0, y: 0, width: 1799, height: 39)),
        exempt(bounds: CGRect(x: 0, y: 0, width: 1800, height: 40)), exempt(menuBar: .zero)]
    try requireCapture(!rejected.contains(true), "UNIT_MENU_BAR_EXEMPTION_TOO_BROAD")
    try requireCapture(dialogSurface(role: kAXWindowRole, subrole: kAXDialogSubrole, title: "", modal: false)
        && dialogSurface(role: kAXSheetRole, subrole: "", title: "", modal: false)
        && dialogSurface(role: "AXAlert", subrole: "", title: "", modal: false)
        && dialogSurface(role: kAXWindowRole, subrole: "", title: "", modal: true)
        && consentPhrase("AosEdge Promo Capture is requesting to bypass the system private window picker"),
        "UNIT_DIALOG_CLASSIFICATION_FAILED")
    let warningFixtures: [[String: Any]] = [
        ["accessibilityTrusted": false], ["axErrors": [["axError": -25211], ["axError": -25204]]],
        ["observations": [["onScreen": true, "role": "AXWindow", "subrole": "AXDialog"]]],
        ["observations": [["onScreen": true, "role": "AXSheet"]]],
        ["observations": [["onScreen": true, "role": "AXAlert", "modal": true]]]
    ]
    for observation in warningFixtures {
        let disposition = warningDisposition(observation)
        try requireCapture(disposition["blocking"] as? Bool == false && disposition["mode"] as? String == "WARN_ONLY",
                           "UNIT_GUARD_OBSERVATION_BLOCKED_CAPTURE")
        try requireCapture(observation.keys.allSatisfy { disposition[$0] != nil }, "UNIT_GUARD_FACT_LOST")
    }
}
func warningDisposition(_ observation: [String: Any]) -> [String: Any] {
    var value = observation
    value["mode"] = "WARN_ONLY"; value["blocking"] = false
    return value
}
// Read-only, on-screen owners only. Target AX errors and our own AX trust are facts, never gates.
func dialogObservation() -> [String: Any] {
    let trusted = AXIsProcessTrusted(), menuBar = mainMenuBarStrip()
    let windows = (CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
        as? [[String: Any]] ?? []).filter {
            ($0[kCGWindowLayer as String] as? Int ?? -1) >= 0
                && ($0[kCGWindowAlpha as String] as? Double ?? 1) > 0
        }
    var observations: [[String: Any]] = [], errors: [[String: Any]] = []
    for row in windows {
        observations.append(["source": "CGWindowList", "owner": row[kCGWindowOwnerName as String] ?? "",
            "pid": row[kCGWindowOwnerPID as String] ?? 0, "windowId": row[kCGWindowNumber as String] ?? 0,
            "layer": row[kCGWindowLayer as String] ?? 0, "role": "CGWindow", "title": row[kCGWindowName as String] ?? "",
            "bounds": row[kCGWindowBounds as String] ?? [:], "onScreen": true,
            "consentTitle": consentPhrase(row[kCGWindowName as String] as? String ?? "")])
    }
    let owners = Set(windows.compactMap { $0[kCGWindowOwnerPID as String] as? pid_t })
    for pid in owners.sorted() where trusted && pid != getpid() {
        let app = NSRunningApplication(processIdentifier: pid)
        let owner = app?.localizedName ?? windows.first { $0[kCGWindowOwnerPID as String] as? pid_t == pid }?[kCGWindowOwnerName as String] as? String ?? ""
        let root = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(root, 0.15)
        var axWindows: CFTypeRef?
        let status = AXUIElementCopyAttributeValue(root, kAXWindowsAttribute as CFString, &axWindows)
        if status != .success { errors.append(["owner": owner, "pid": pid, "attribute": "AXWindows", "axError": status.rawValue]); continue }
        var pending = (axWindows as? [AXUIElement] ?? []).map { ($0, 0) }
        var visited = 0
        while let (element, depth) = pending.popLast() {
            visited += 1
            if visited > 256 { errors.append(["owner": owner, "pid": pid, "code": "DIALOG_GUARD_TREE_LIMIT"]); break }
            func attr(_ name: String) -> CFTypeRef? {
                var value: CFTypeRef?
                let code = AXUIElementCopyAttributeValue(element, name as CFString, &value)
                if code != .success { errors.append(["owner": owner, "pid": pid, "attribute": name, "axError": code.rawValue]) }
                return code == .success ? value : nil
            }
            let role = attr(kAXRoleAttribute) as? String ?? "", subrole = attr(kAXSubroleAttribute) as? String ?? ""
            let title = attr(kAXTitleAttribute) as? String ?? "", modal = attr(kAXModalAttribute) as? Bool
            let bounds = captureBounds(element)
            let cgMatches = windows.filter { row in
                guard row[kCGWindowOwnerPID as String] as? pid_t == pid, let bounds = bounds,
                    let raw = row[kCGWindowBounds as String] as? NSDictionary,
                    let cg = CGRect(dictionaryRepresentation: raw as CFDictionary) else { return false }
                return abs(cg.minX-bounds.minX) <= 2 && abs(cg.minY-bounds.minY) <= 2
                    && abs(cg.width-bounds.width) <= 2 && abs(cg.height-bounds.height) <= 2
                    || depth > 0 && cg.contains(bounds)
            }
            let exempt = menuBarAgentExempt(owner: owner, bundle: app?.bundleIdentifier ?? "", role: role,
                subrole: subrole, title: title, modal: modal, bounds: bounds, menuBar: menuBar)
            observations.append(["source": "Accessibility", "owner": owner, "pid": pid, "role": role,
                "subrole": subrole, "title": title, "modal": modal as Any? ?? NSNull(),
                "bounds": bounds.map { $0.dictionaryRepresentation as NSDictionary } as Any? ?? NSNull(),
                "onScreen": !cgMatches.isEmpty, "layers": cgMatches.compactMap { $0[kCGWindowLayer as String] },
                "menuBarExempt": exempt,
                "dialogIdentified": !cgMatches.isEmpty && !exempt && dialogSurface(role: role, subrole: subrole, title: title, modal: modal == true)])
            if depth < 2 {
                let sheets = attr("AXSheets") as? [AXUIElement] ?? []
                pending += sheets.map { ($0, depth + 1) }
            }
        }
    }
    return warningDisposition(["hostSeconds": hostSeconds(), "wall": ISO8601DateFormatter().string(from: Date()),
        "accessibilityTrusted": trusted, "observations": observations, "axErrors": errors])
}
final class GuardEvidence {
    let lock = NSLock()
    var file: FileHandle?
    var writeErrors = 0
    init(_ root: URL) {
        let fd = Darwin.open(root.appendingPathComponent("guard-observations.jsonl").path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600)
        if fd >= 0 { file = FileHandle(fileDescriptor: fd, closeOnDealloc: true) } else { writeErrors += 1 }
    }
    func append(_ observation: [String: Any], first: Double? = nil) {
        lock.lock(); defer { lock.unlock() }
        var row = warningDisposition(observation)
        row["hostSeconds"] = row["hostSeconds"] ?? hostSeconds()
        row["wall"] = row["wall"] ?? ISO8601DateFormatter().string(from: Date())
        row["videoTimeSeconds"] = first.map { (row["hostSeconds"] as! Double) - $0 } as Any? ?? NSNull()
        do {
            guard let file = file else { return }
            var data = try JSONSerialization.data(withJSONObject: row, options: [.sortedKeys]); data.append(10)
            try file.write(contentsOf: data)
        } catch { writeErrors += 1 }
    }
}
func visualFacts(_ image: CVPixelBuffer) throws -> (consent: Bool, advice: Bool) {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .fast; request.usesLanguageCorrection = false
    request.recognitionLanguages = ["en-US"]
    let scaled = CIImage(cvPixelBuffer: image).transformed(by: CGAffineTransform(scaleX: 0.5, y: 0.5))
    try VNImageRequestHandler(ciImage: scaled).perform([request])
    let text = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator: " ").lowercased()
    let consent = consentPhrase(text)
    // Only an on-screen recommendation qualifies, never a backend advisory receipt.
    let windows = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
    let display = CGDisplayBounds(CGMainDisplayID())
    // Only the telemetry half of the actual combined Driving Control window.
    // Backend cards containing the same words cannot stand in for local advice.
    let advice = (request.results ?? []).contains { observation in
        let phrase = observation.topCandidates(1).first?.string.lowercased() ?? ""
        guard ["inspection recommended", "replacement recommended"].contains(where: phrase.contains) else { return false }
        let point = CGPoint(x: display.minX + observation.boundingBox.midX * display.width,
                            y: display.minY + (1-observation.boundingBox.midY) * display.height)
        for row in windows where row[kCGWindowLayer as String] as? Int == 0 {
            guard let raw = row[kCGWindowBounds as String] as? NSDictionary,
                  let bounds = CGRect(dictionaryRepresentation: raw as CFDictionary), bounds.contains(point) else { continue }
            return (row[kCGWindowName as String] as? String) == "CARLA — Driving Control & Telemetry"
                && point.x > bounds.midX
        }
        return false
    }
    return (consent, advice)
}
func heldSample(_ sample: CMSampleBuffer, at pts: CMTime) throws -> CMSampleBuffer {
    var timing = CMSampleTimingInfo(duration: CMTime(value: 1, timescale: 30), presentationTimeStamp: pts, decodeTimeStamp: .invalid)
    var held: CMSampleBuffer?
    try requireCapture(CMSampleBufferCreateCopyWithNewTiming(allocator: kCFAllocatorDefault, sampleBuffer: sample,
        sampleTimingEntryCount: 1, sampleTimingArray: &timing, sampleBufferOut: &held) == noErr && held != nil,
        "MASTER_TERMINAL_HOLD_FAILED")
    return held!
}
struct CFRVerifier {
    var frames = 0
    var markers = 0
    mutating func accept(_ sample: CMSampleBuffer) throws {
        let count = CMSampleBufferGetNumSamples(sample)
        if count == 0 { markers += 1; return }
        try requireCapture(CMSampleBufferIsValid(sample) && CMSampleBufferDataIsReady(sample), "MEDIA_SAMPLE_INVALID")
        for index in 0..<count {
            var timing = CMSampleTimingInfo(duration: .invalid, presentationTimeStamp: .invalid, decodeTimeStamp: .invalid)
            try requireCapture(CMSampleBufferGetSampleTimingInfo(sample, at: index, timingInfoOut: &timing) == noErr
                && timing.presentationTimeStamp.isNumeric
                && abs(timing.presentationTimeStamp.seconds - Double(frames) / 30) < 0.0001,
                "MEDIA_CFR_VERIFY_FAILED")
            frames += 1
        }
    }
}
func verifyMasterDuration(_ url: URL, seconds: Double) async throws {
    let asset = AVURLAsset(url: url)
    guard let track = try await asset.loadTracks(withMediaType: .video).first else { throw CaptureFailure(code: "MASTER_VIDEO_MISSING") }
    let range = try await track.load(.timeRange)
    try requireCapture(abs(range.duration.seconds - seconds) < 0.0001, "MASTER_DURATION_VERIFY_FAILED")
}
func displayFacts() throws -> [String: Any] {
    let id = CGMainDisplayID()
    guard let mode = CGDisplayCopyDisplayMode(id) else { throw CaptureFailure(code: "DISPLAY_MODE_UNAVAILABLE") }
    let windows = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
        as? [[String: Any]] ?? []
    let geometry = windows.filter { ($0[kCGWindowLayer as String] as? Int) == 0 }.map { row -> [String: Any] in
        ["pid": row[kCGWindowOwnerPID as String] ?? 0, "id": row[kCGWindowNumber as String] ?? 0,
         "bounds": row[kCGWindowBounds as String] ?? [:]]
    }
    let geometryData = try JSONSerialization.data(withJSONObject: geometry, options: .sortedKeys)
    let unsafeSurface = windows.contains {
        let name = ($0[kCGWindowOwnerName as String] as? String ?? "").lowercased()
        return ["terminal", "iterm", "warp", "securityagent", "pinentry"].contains { name.contains($0) }
    }
    let dialog = dialogObservation()
    return ["displayId": id, "width": mode.pixelWidth, "height": mode.pixelHeight,
            "logicalWidth": mode.width, "logicalHeight": mode.height, "unlocked": desktopUnlocked(),
            "screenRecordingPermitted": CGPreflightScreenCaptureAccess(), "hostSeconds": hostSeconds(),
            "frontmostPID": NSWorkspace.shared.frontmostApplication?.processIdentifier ?? 0,
            "windowGeometrySha256": SHA256.hash(data: geometryData).map { String(format: "%02x", $0) }.joined(),
            "unsafeSurfaceVisible": unsafeSurface, "dialogGuardReady": true,
            "dialogGuardCode": "WARN_ONLY", "guardObservation": dialog]
}
struct Job {
    let root: URL
    let duration: Double
    let displayID: CGDirectDisplayID
    let width: Int
    let height: Int
    init(_ path: String) throws {
        let file = URL(fileURLWithPath: path)
        root = file.deletingLastPathComponent()
        try requireCapture(file.lastPathComponent == "job.json"
            && root.path.hasPrefix(NSHomeDirectory() + "/SDV-Qualification/promo-capture/")
            && root.standardizedFileURL == root.resolvingSymlinksInPath(), "CAPTURE_ROOT_INVALID")
        let attrs = try FileManager.default.attributesOfItem(atPath: root.path)
        try requireCapture((attrs[.ownerAccountID] as? NSNumber)?.uint32Value == getuid()
            && (attrs[.posixPermissions] as? NSNumber)?.intValue == 0o700, "CAPTURE_ROOT_NOT_PRIVATE")
        let data = try Data(contentsOf: file)
        try requireCapture(data.count < 4096, "CAPTURE_JOB_TOO_LARGE")
        guard let value = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              Set(value.keys) == ["duration", "displayId", "width", "height"],
              let seconds = value["duration"] as? Double,
              let id = value["displayId"] as? UInt32,
              let w = value["width"] as? Int, let h = value["height"] as? Int else {
            throw CaptureFailure(code: "CAPTURE_JOB_INVALID")
        }
        try requireCapture(seconds >= 1 && seconds <= 3600 && w > 1920 && h > 1080
            && w % 2 == 0 && h % 2 == 0, "CAPTURE_DIMENSIONS_OR_DURATION_INVALID")
        duration = seconds; displayID = id; width = w; height = h
        for name in ["master.mov", "recording.json", "complete.json", "failed.json", "stop.json"] {
            // attributesOfItem also sees dangling symlinks; no output may replace an old entry.
            try requireCapture((try? FileManager.default.attributesOfItem(atPath: root.appendingPathComponent(name).path)) == nil,
                               "CAPTURE_REPLAY_FORBIDDEN")
        }
    }
}

final class Recorder: NSObject, SCStreamOutput, SCStreamDelegate {
    let job: Job
    let queue = DispatchQueue(label: "org.aosedge.promo.capture.frames")
    let writer: AVAssetWriter
    let input: AVAssetWriterInput
    let guardEvidence: GuardEvidence
    var firstPTS: CMTime?
    var lastPTS: CMTime?
    var frameCount = 0
    var backpressureCount = 0
    var maxGap = 0.0
    var failure: String?
    var firstCallbackHost = 0.0
    var lastSample: CMSampleBuffer?
    var terminalHoldFrames = 0
    var adviceVisible = false
    var visualHost = 0.0
    var visionPending = false
    var lastVisionAt = 0.0
    let visionQueue = DispatchQueue(label: "org.aosedge.promo.capture.guard")
    init(_ job: Job) throws {
        self.job = job
        guardEvidence = GuardEvidence(job.root)
        writer = try AVAssetWriter(outputURL: job.root.appendingPathComponent("master.mov"), fileType: .mov)
        input = AVAssetWriterInput(mediaType: .video, outputSettings: [
            AVVideoCodecKey: AVVideoCodecType.hevc, AVVideoWidthKey: job.width, AVVideoHeightKey: job.height,
            AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 60_000_000,
                AVVideoExpectedSourceFrameRateKey: 30, AVVideoMaxKeyFrameIntervalKey: 60]])
        input.expectsMediaDataInRealTime = true
        input.mediaTimeScale = 60000
        super.init()
        try requireCapture(writer.canAdd(input), "MASTER_ENCODER_UNAVAILABLE")
        writer.add(input)
    }
    func stream(_ stream: SCStream, didStopWithError error: Error) {
        queue.async { self.failure = "CAPTURE_STREAM_STOPPED" }
    }
    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard failure == nil, type == .screen, sample.isValid,
              let attachments = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false)
                as? [[SCStreamFrameInfo: Any]],
              let status = attachments.first?[.status] as? Int,
              status == SCFrameStatus.complete.rawValue, sample.imageBuffer != nil else { return }
        let pts = sample.presentationTimeStamp
        if firstPTS == nil { firstCallbackHost = hostSeconds() }
        // OCR observations never reject a frame. Periodic OCR runs off the encoder queue.
        if firstPTS == nil {
            do {
                let facts = try visualFacts(sample.imageBuffer!)
                guardEvidence.append(["source": "OCR", "consentVisible": facts.consent, "adviceVisible": facts.advice], first: pts.seconds)
                adviceVisible = facts.advice; visualHost = hostSeconds(); lastVisionAt = visualHost
            } catch { guardEvidence.append(["source": "OCR", "code": "DIALOG_FRAME_CHECK_UNAVAILABLE"], first: pts.seconds) }
        } else if !visionPending && hostSeconds() - lastVisionAt >= 0.5 {
            visionPending = true; lastVisionAt = hostSeconds()
            let pixels = sample.imageBuffer!
            visionQueue.async {
                do {
                    let facts = try visualFacts(pixels)
                    self.queue.async {
                        self.guardEvidence.append(["source": "OCR", "consentVisible": facts.consent, "adviceVisible": facts.advice], first: self.firstPTS?.seconds)
                        self.adviceVisible = facts.advice; self.visualHost = hostSeconds(); self.visionPending = false
                    }
                } catch { self.queue.async {
                    self.guardEvidence.append(["source": "OCR", "code": "DIALOG_FRAME_CHECK_UNAVAILABLE"], first: self.firstPTS?.seconds)
                    self.visionPending = false
                } }
            }
        }
        if firstPTS == nil {
            // SCStream PTS is in the host clock domain. Refuse an unclosed clock mapping.
            guard abs(pts.seconds - firstCallbackHost) < 2 else { failure = "CAPTURE_CLOCK_DOMAIN_MISMATCH"; return }
            guard writer.startWriting() else { failure = "MASTER_START_FAILED"; return }
            writer.startSession(atSourceTime: pts)
            guard input.isReadyForMoreMediaData else { failure = "MASTER_FIRST_FRAME_BACKPRESSURE"; return }
            firstPTS = pts
            do {
                try jsonFile(["pid": getpid(), "firstFramePTS": ["value": pts.value, "timescale": pts.timescale],
                    "firstFrameHostSeconds": pts.seconds, "firstCallbackHostSeconds": firstCallbackHost,
                    "wall": ISO8601DateFormatter().string(from: Date()), "width": job.width, "height": job.height,
                    "targetFPS": 30, "clock": "CMClockGetHostTimeClock/mach_absolute_time"],
                    job.root.appendingPathComponent("recording.json"))
            } catch { failure = "RECORDING_RECEIPT_FAILED"; return }
        }
        guard input.isReadyForMoreMediaData else { backpressureCount += 1; return }
        if let first = firstPTS, (pts - first).seconds > job.duration - 1.0 / 30 { return }
        if let last = lastPTS { maxGap = max(maxGap, (pts - last).seconds) }
        guard input.append(sample) else { failure = "MASTER_APPEND_FAILED"; return }
        lastPTS = pts; lastSample = sample; frameCount += 1
    }
    func record() async throws {
        try requireCapture(CGPreflightScreenCaptureAccess(), "SCREEN_RECORDING_PERMISSION_REQUIRED")
        let facts = try displayFacts()
        guardEvidence.append(["source": "preflight", "facts": facts])
        try requireCapture(facts["width"] as? Int == job.width && facts["height"] as? Int == job.height
            && CGMainDisplayID() == job.displayID, "DISPLAY_CHANGED")
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        guard let display = content.displays.first(where: { $0.displayID == job.displayID }) else {
            throw CaptureFailure(code: "CAPTURE_DISPLAY_UNAVAILABLE")
        }
        let filter = SCContentFilter(display: display, excludingApplications: [], exceptingWindows: [])
        let config = SCStreamConfiguration()
        config.width = job.width; config.height = job.height
        config.minimumFrameInterval = CMTime(value: 1, timescale: 30)
        config.queueDepth = 5; config.showsCursor = true; config.showMouseClicks = false
        config.capturesAudio = false; config.captureMicrophone = false
        config.captureResolution = .best
        let stream = SCStream(filter: filter, configuration: config, delegate: self)
        try stream.addStreamOutput(self, type: .screen, sampleHandlerQueue: queue)
        try await stream.startCapture()
        let deadline = hostSeconds() + job.duration + 10
        while hostSeconds() < deadline {
            try await Task.sleep(nanoseconds: 250_000_000)
            if FileManager.default.fileExists(atPath: job.root.appendingPathComponent("stop.json").path) { break }
            let state = queue.sync { (firstPTS, failure) }
            if state.1 != nil { break }
            let observation = dialogObservation()
            guardEvidence.append(observation, first: state.0?.seconds)
            let visual = queue.sync { (adviceVisible, visualHost) }
            try? jsonFile(["hostSeconds": hostSeconds(), "code": "WARN_ONLY", "pid": getpid(), "blocking": false,
                          "observation": observation, "adviceVisible": visual.0, "visualHostSeconds": visual.1],
                         job.root.appendingPathComponent("guard-state.json"))
            if let first = state.0, hostSeconds() - first.seconds >= job.duration { break }
            if CGMainDisplayID() != job.displayID { queue.sync { failure = "DISPLAY_SESSION_CHANGED" }; break }
        }
        let end = hostSeconds()
        try await stream.stopCapture()
        let guardDeadline = hostSeconds()+5
        while queue.sync(execute: { visionPending }) && hostSeconds()<guardDeadline { try await Task.sleep(nanoseconds: 10_000_000) }
        if queue.sync(execute: { visionPending }) { guardEvidence.append(["source": "OCR", "code": "DIALOG_FRAME_CHECK_UNAVAILABLE"], first: firstPTS?.seconds) }
        var mediaDuration = 0.0
        // A real terminal sample is required: endSession alone leaves mdhd short
        // when ScreenCaptureKit emits no further frames on a static desktop.
        if let first = firstPTS, let last = lastPTS, let sample = lastSample, failure == nil {
            let seconds = min(job.duration, max(end - first.seconds, (last - first).seconds + 1.0 / 30))
            let ticks = Int64(ceil(seconds * 30 - 0.000001))
            mediaDuration = Double(ticks) / 30
            let terminal = first + CMTime(value: ticks - 1, timescale: 30)
            if terminal > last {
                let deadline = hostSeconds() + 5
                while !input.isReadyForMoreMediaData && hostSeconds() < deadline { try await Task.sleep(nanoseconds: 5_000_000) }
                try requireCapture(input.isReadyForMoreMediaData && input.append(heldSample(sample, at: terminal)), "MASTER_TERMINAL_HOLD_FAILED")
                terminalHoldFrames = 1
            }
        }
        queue.sync {
            if let first = firstPTS {
                writer.endSession(atSourceTime: first + CMTime(seconds: mediaDuration > 0 ? mediaDuration : min(end-first.seconds, job.duration), preferredTimescale: 60000))
                input.markAsFinished()
            }
        }
        if firstPTS != nil { await writer.finishWriting() } else { writer.cancelWriting() }
        try requireCapture(firstPTS != nil && frameCount > 0, "CAPTURE_NO_FRAMES")
        if let failure {
            try? jsonFile(["outcome": "PAUSED", "code": failure, "videoUsable": false,
                          "hostSeconds": end, "automaticResume": false], job.root.appendingPathComponent("pause.json"))
            throw CaptureFailure(code: failure)
        }
        try requireCapture(writer.status == .completed, "MASTER_FINALIZE_FAILED")
        try await verifyMasterDuration(job.root.appendingPathComponent("master.mov"), seconds: mediaDuration)
        try jsonFile(["outcome": "PASS", "pid": getpid(), "frames": frameCount,
            "encoderBackpressureFrames": backpressureCount, "maximumSourceGapSeconds": maxGap,
            "durationSeconds": mediaDuration, "mediaDurationVerified": true,
            "dialogPolicy": "WARN_ONLY", "guardEvidenceWriteErrors": guardEvidence.writeErrors,
            "endHostSeconds": end, "terminalHoldFrames": terminalHoldFrames,
            "sourceCadence": "ScreenCaptureKit change-driven, maximum 30 fps; conform edits to CFR",
            "windowsCreated": 0, "activationRequests": 0, "inputEventsInjected": 0],
            job.root.appendingPathComponent("complete.json"))
    }
}

// Media work runs on M1 internal storage, with two decoded frames in memory.
// Repeated pixels fill idle display intervals; elapsed time is never compressed.
func renderMedia(_ path: String, fixture: Bool = false) async throws {
    let request = URL(fileURLWithPath: path)
    let root = request.deletingLastPathComponent()
    try requireCapture((fixture || root.path.hasPrefix(NSHomeDirectory() + "/SDV-Qualification/promo-capture/"))
        && root.standardizedFileURL == root.resolvingSymlinksInPath(), "MEDIA_ROOT_INVALID")
    let attributes = try FileManager.default.attributesOfItem(atPath: root.path)
    try requireCapture((attributes[.ownerAccountID] as? NSNumber)?.uint32Value == getuid()
        && (attributes[.posixPermissions] as? NSNumber)?.intValue == 0o700, "MEDIA_ROOT_NOT_PRIVATE")
    guard let value = try JSONSerialization.jsonObject(with: Data(contentsOf: request)) as? [String: Any],
          Set(value.keys) == ["name", "start", "end", "stills"],
          let name = value["name"] as? String, let start = value["start"] as? Double,
          let end = value["end"] as? Double, let stills = value["stills"] as? [[String: Any]] else {
        throw CaptureFailure(code: "MEDIA_REQUEST_INVALID")
    }
    try requireCapture(name.range(of: "^[A-Za-z0-9_-]{1,80}$", options: .regularExpression) != nil
        && start.isFinite && end.isFinite && start >= 0 && end > start && stills.count <= 256, "MEDIA_RANGE_INVALID")
    let asset = AVURLAsset(url: root.appendingPathComponent("master.mov"))
    guard let track = try await asset.loadTracks(withMediaType: .video).first else { throw CaptureFailure(code: "MASTER_VIDEO_MISSING") }
    let size = try await track.load(.naturalSize)
    let duration = try await asset.load(.duration).seconds
    try requireCapture(end <= duration + 0.034, "MEDIA_RANGE_OUTSIDE_MASTER")
    let output = root.appendingPathComponent(name + ".mp4")
    try requireCapture((try? FileManager.default.attributesOfItem(atPath: output.path)) == nil, "MEDIA_EXPORT_ALREADY_ATTEMPTED")
    let reader = try AVAssetReader(asset: asset)
    let frames = AVAssetReaderTrackOutput(track: track, outputSettings: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA])
    frames.alwaysCopiesSampleData = false
    reader.add(frames)
    let writer = try AVAssetWriter(outputURL: output, fileType: .mp4)
    // Host partitions on 30-fps boundaries. Keep motion quality instead of
    // reducing bitrate as a segment grows. Verify the actual bytes below.
    let bitrate = 24_000_000
    try requireCapture(end - start <= 90.00001, "MEDIA_PART_EXCEEDS_90_SECONDS")
    let input = AVAssetWriterInput(mediaType: .video, outputSettings: [
        AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: Int(size.width), AVVideoHeightKey: Int(size.height),
        AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: bitrate,
            AVVideoExpectedSourceFrameRateKey: 30, AVVideoMaxKeyFrameIntervalKey: 60,
            AVVideoAllowFrameReorderingKey: false, AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel]])
    input.expectsMediaDataInRealTime = false
    let adapter = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: input, sourcePixelBufferAttributes: nil)
    writer.add(input)
    try requireCapture(reader.startReading() && writer.startWriting(), "MEDIA_ENCODER_START_FAILED")
    writer.startSession(atSourceTime: .zero)
    let count = Int(ceil((end - start) * 30))
    var current: CMSampleBuffer?
    var next = frames.copyNextSampleBuffer()
    var written = 0
    do {
        for index in 0..<count {
            try requireCapture(!FileManager.default.fileExists(atPath: root.appendingPathComponent("cancel-render.json").path),
                               "MEDIA_EXPORT_CANCELLED")
            let target = start + Double(index) / 30
            while let frame = next, frame.presentationTimeStamp.seconds <= target + 0.000001 {
                current = frame; next = frames.copyNextSampleBuffer()
            }
            if current == nil { current = next }
            guard let pixels = current?.imageBuffer else { throw CaptureFailure(code: "MEDIA_SOURCE_FRAME_MISSING") }
            let deadline = hostSeconds() + 30
            while !input.isReadyForMoreMediaData && hostSeconds() < deadline && writer.status == .writing {
                try await Task.sleep(nanoseconds: 5_000_000)
            }
            try requireCapture(input.isReadyForMoreMediaData
                && adapter.append(pixels, withPresentationTime: CMTime(value: Int64(index), timescale: 30)), "MEDIA_APPEND_FAILED")
            written += 1
        }
        writer.endSession(atSourceTime: CMTime(value: Int64(count), timescale: 30))
        input.markAsFinished(); await writer.finishWriting(); reader.cancelReading()
        try requireCapture(writer.status == .completed, "MEDIA_FINALIZE_FAILED")
    } catch { reader.cancelReading(); writer.cancelWriting(); throw error }
    let bytes = try FileManager.default.attributesOfItem(atPath: output.path)[.size] as? NSNumber
    try requireCapture(bytes != nil && bytes!.int64Value < 400_000_000, "MEDIA_EXPORT_EXCEEDS_400MB")
    // Independently decode the exported timeline rather than trusting writer settings.
    let exported = AVURLAsset(url: output)
    let exportedTrack = try await exported.loadTracks(withMediaType: .video)[0]
    let verify = try AVAssetReader(asset: exported)
    let samples = AVAssetReaderTrackOutput(track: exportedTrack, outputSettings: nil)
    verify.add(samples)
    try requireCapture(verify.startReading(), "MEDIA_VERIFY_START_FAILED")
    var verifier = CFRVerifier()
    while let sample = samples.copyNextSampleBuffer() {
        try verifier.accept(sample)
    }
    let verified = verifier.frames
    let exportedSize = try await exportedTrack.load(.naturalSize)
    let exportedRange = try await exportedTrack.load(.timeRange)
    let declaredFPS = try await exportedTrack.load(.nominalFrameRate)
    let formats = try await exportedTrack.load(.formatDescriptions)
    try requireCapture(verify.status == .completed && verified == written && exportedSize == size
        && abs(exportedRange.duration.seconds - Double(written)/30) < 0.0001 && abs(declaredFPS-30) < 0.001
        && formats.first.map { CMFormatDescriptionGetMediaSubType($0) } == kCMVideoCodecType_H264,
        "MEDIA_NATIVE_H264_VERIFY_FAILED")
    let generator = AVAssetImageGenerator(asset: exported)
    generator.requestedTimeToleranceBefore = .zero; generator.requestedTimeToleranceAfter = .zero
    for still in stills {
        guard Set(still.keys) == ["name", "t"], let stillName = still["name"] as? String,
              let t = still["t"] as? Double else { throw CaptureFailure(code: "STILL_REQUEST_INVALID") }
        try requireCapture(stillName.range(of: "^[A-Za-z0-9_-]{1,80}$", options: .regularExpression) != nil
            && t.isFinite && t >= 0 && t < Double(count) / 30, "STILL_RANGE_INVALID")
        let destination = root.appendingPathComponent(stillName + ".png")
        try requireCapture((try? FileManager.default.attributesOfItem(atPath: destination.path)) == nil, "STILL_ALREADY_EXISTS")
        let image = try await generator.image(at: CMTime(seconds: t, preferredTimescale: 30)).image
        guard let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]) else {
            throw CaptureFailure(code: "STILL_ENCODE_FAILED")
        }
        try png.write(to: destination, options: .withoutOverwriting)
    }
    try jsonFile(["outcome": "PASS", "codec": "H.264", "fps": 30, "cfrVerified": true,
        "frames": verified, "zeroSampleMarkersSkipped": verifier.markers,
        "width": Int(size.width), "height": Int(size.height), "bytes": bytes!,
        "durationSeconds": Double(count) / 30, "trimStart": start, "trimEnd": end, "bitrate": bitrate],
        root.appendingPathComponent(name + "-media.json"))
}

// Offline unit fixture only: synthetic pixels, no AppKit application, display,
// Accessibility, ScreenCaptureKit, GUI session, product process or network read.
func mediaSelfTest(_ path: String) async throws {
    try guardSelfTest()
    let root = URL(fileURLWithPath: path)
    try requireCapture(root.path.contains("/.tmp/") && !FileManager.default.fileExists(atPath: root.path), "UNIT_SCRATCH_REQUIRED")
    try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
    var pixels: CVPixelBuffer?
    try requireCapture(CVPixelBufferCreate(kCFAllocatorDefault, 64, 64, kCVPixelFormatType_32BGRA,
        nil, &pixels) == kCVReturnSuccess, "UNIT_PIXELS_FAILED")
    CVPixelBufferLockBaseAddress(pixels!, [])
    memset(CVPixelBufferGetBaseAddress(pixels!), 80, CVPixelBufferGetDataSize(pixels!))
    CVPixelBufferUnlockBaseAddress(pixels!, [])
    var format: CMVideoFormatDescription?
    try requireCapture(CMVideoFormatDescriptionCreateForImageBuffer(allocator: kCFAllocatorDefault,
        imageBuffer: pixels!, formatDescriptionOut: &format) == noErr, "UNIT_FORMAT_FAILED")
    var timing = CMSampleTimingInfo(duration: CMTime(value: 1, timescale: 30), presentationTimeStamp: .zero, decodeTimeStamp: .invalid)
    var real: CMSampleBuffer?, marker: CMSampleBuffer?
    try requireCapture(CMSampleBufferCreateReadyWithImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: pixels!,
        formatDescription: format!, sampleTiming: &timing, sampleBufferOut: &real) == noErr, "UNIT_SAMPLE_FAILED")
    try requireCapture(CMSampleBufferCreateReady(allocator: kCFAllocatorDefault, dataBuffer: nil,
        formatDescription: nil, sampleCount: 0, sampleTimingEntryCount: 0, sampleTimingArray: nil,
        sampleSizeEntryCount: 0, sampleSizeArray: nil, sampleBufferOut: &marker) == noErr, "UNIT_MARKER_FAILED")
    var verify = CFRVerifier();try verify.accept(marker!);try verify.accept(real!);try verify.accept(marker!)
    try verify.accept(heldSample(real!, at: CMTime(value: 1, timescale: 30)))
    try requireCapture(verify.frames == 2 && verify.markers == 2, "UNIT_MARKER_COUNT_FAILED")
    do { try verify.accept(real!);throw CaptureFailure(code: "UNIT_BAD_PTS_ACCEPTED") }
    catch let error as CaptureFailure { try requireCapture(error.code == "MEDIA_CFR_VERIFY_FAILED", "UNIT_BAD_PTS_ACCEPTED") }
    try requireCapture(consentPhrase("AosEdge Promo Capture is requesting to bypass the system private\nwindow picker")
        && dialogSurface(role: "AXWindow", subrole: kAXSystemDialogSubrole, title: "", modal: false)
        && dialogSurface(role: kAXSheetRole, subrole: "", title: "", modal: false)
        && !dialogSurface(role: "AXWindow", subrole: "AXStandardWindow", title: "CARLA", modal: false), "UNIT_DIALOG_GUARD_FAILED")
    let writer = try AVAssetWriter(outputURL: root.appendingPathComponent("master.mov"), fileType: .mov)
    let input = AVAssetWriterInput(mediaType: .video, outputSettings: [AVVideoCodecKey: AVVideoCodecType.hevc, AVVideoWidthKey: 64, AVVideoHeightKey: 64])
    input.mediaTimeScale = 60000;writer.add(input)
    try requireCapture(writer.startWriting(), "UNIT_MASTER_START_FAILED");writer.startSession(atSourceTime: .zero)
    for sample in [real!, try heldSample(real!, at: CMTime(value: 449, timescale: 30))] {
        let deadline = hostSeconds()+10
        while !input.isReadyForMoreMediaData && hostSeconds()<deadline { try await Task.sleep(nanoseconds: 5_000_000) }
        try requireCapture(input.isReadyForMoreMediaData && input.append(sample), "UNIT_MASTER_APPEND_FAILED")
    }
    writer.endSession(atSourceTime: CMTime(value: 15, timescale: 1));input.markAsFinished();await writer.finishWriting()
    try await verifyMasterDuration(root.appendingPathComponent("master.mov"), seconds: 15)
    let request = root.appendingPathComponent("fixture-render.json")
    try jsonFile(["name": "fixture", "start": 0.0, "end": 15.0, "stills": [["name": "fixture", "t": 14.9]]], request)
    try await renderMedia(request.path, fixture: true)
    print("PROMO_MEDIA_UNIT_PASS: markers, bad-PTS refusal, sparse master terminal hold, 450-frame CFR export and PNG")
}

@main struct PromoCapture {
    static func main() async {
        umask(0o077)
        let args = Array(CommandLine.arguments.dropFirst())
        guard args.count == 2 else { exit(2) }
        let response = URL(fileURLWithPath: args[1])
        do {
            switch args[0] {
            case "--guard-self-test":
                try guardSelfTest(); print("PROMO_GUARD_UNIT_PASS: guard facts retained; dialogs, missing AX and target errors never block")
            case "--self-test": try await mediaSelfTest(args[1])
            case "probe":
                var facts = try displayFacts(); facts["pid"] = getpid()
                try jsonFile(facts, response)
            case "record":
                let job = try Job(args[1]); try await Recorder(job).record()
            case "render":
                try await renderMedia(args[1])
            default: throw CaptureFailure(code: "CAPTURE_COMMAND_INVALID")
            }
        } catch {
            let code = (error as? CaptureFailure)?.code ?? "CAPTURE_OPERATION_FAILED"
            if ["--self-test", "--guard-self-test"].contains(args[0]) { print(code); exit(2) }
            let target = ["record", "render"].contains(args[0]) ? response.deletingLastPathComponent().appendingPathComponent("failed.json") : response
            try? jsonFile(["outcome": "BLOCKED", "code": code, "pid": getpid()], target)
            exit(2)
        }
    }
}
