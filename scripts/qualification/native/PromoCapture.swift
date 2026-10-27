// SPDX-FileCopyrightText: 2026 maninblack
// SPDX-License-Identifier: MIT
import AppKit
import AVFoundation
import ScreenCaptureKit
import CoreMedia
import CryptoKit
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
func displayFacts() throws -> [String: Any] {
    try requireCapture(desktopUnlocked(), "TARGET_DESKTOP_NOT_UNLOCKED")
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
    return ["displayId": id, "width": mode.pixelWidth, "height": mode.pixelHeight,
            "logicalWidth": mode.width, "logicalHeight": mode.height, "unlocked": true,
            "screenRecordingPermitted": CGPreflightScreenCaptureAccess(), "hostSeconds": hostSeconds(),
            "frontmostPID": NSWorkspace.shared.frontmostApplication?.processIdentifier ?? 0,
            "windowGeometrySha256": SHA256.hash(data: geometryData).map { String(format: "%02x", $0) }.joined(),
            "unsafeSurfaceVisible": unsafeSurface]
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
    var firstPTS: CMTime?
    var lastPTS: CMTime?
    var frameCount = 0
    var backpressureCount = 0
    var maxGap = 0.0
    var failure: String?
    var firstCallbackHost = 0.0
    init(_ job: Job) throws {
        self.job = job
        writer = try AVAssetWriter(outputURL: job.root.appendingPathComponent("master.mov"), fileType: .mov)
        input = AVAssetWriterInput(mediaType: .video, outputSettings: [
            AVVideoCodecKey: AVVideoCodecType.hevc, AVVideoWidthKey: job.width, AVVideoHeightKey: job.height,
            AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 60_000_000,
                AVVideoExpectedSourceFrameRateKey: 30, AVVideoMaxKeyFrameIntervalKey: 60]])
        input.expectsMediaDataInRealTime = true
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
        if firstPTS == nil {
            firstCallbackHost = hostSeconds()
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
        if let last = lastPTS { maxGap = max(maxGap, (pts - last).seconds) }
        guard input.append(sample) else { failure = "MASTER_APPEND_FAILED"; return }
        lastPTS = pts; frameCount += 1
    }
    func record() async throws {
        try requireCapture(CGPreflightScreenCaptureAccess(), "SCREEN_RECORDING_PERMISSION_REQUIRED")
        let facts = try displayFacts()
        try requireCapture(facts["unsafeSurfaceVisible"] as? Bool == false, "CAPTURE_TERMINAL_OR_SECRET_PROMPT_VISIBLE")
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
            try await Task.sleep(nanoseconds: 100_000_000)
            if FileManager.default.fileExists(atPath: job.root.appendingPathComponent("stop.json").path) { break }
            let state = queue.sync { (firstPTS, failure) }
            if state.1 != nil { break }
            if let first = state.0, hostSeconds() - first.seconds >= job.duration { break }
            if !desktopUnlocked() || CGMainDisplayID() != job.displayID { queue.sync { failure = "DISPLAY_SESSION_CHANGED" }; break }
        }
        try await stream.stopCapture()
        let end = hostSeconds()
        queue.sync {
            if let first = firstPTS {
                writer.endSession(atSourceTime: CMTime(seconds: min(end, first.seconds + job.duration), preferredTimescale: 60000))
                input.markAsFinished()
            }
        }
        if firstPTS != nil { await writer.finishWriting() } else { writer.cancelWriting() }
        try requireCapture(firstPTS != nil && frameCount > 0, "CAPTURE_NO_FRAMES")
        if let failure { throw CaptureFailure(code: failure) }
        try requireCapture(writer.status == .completed, "MASTER_FINALIZE_FAILED")
        try jsonFile(["outcome": "PASS", "pid": getpid(), "frames": frameCount,
            "encoderBackpressureFrames": backpressureCount, "maximumSourceGapSeconds": maxGap,
            "durationSeconds": min(end - firstPTS!.seconds, job.duration), "endHostSeconds": end,
            "sourceCadence": "ScreenCaptureKit change-driven, maximum 30 fps; conform edits to CFR",
            "windowsCreated": 0, "activationRequests": 0, "inputEventsInjected": 0],
            job.root.appendingPathComponent("complete.json"))
    }
}

// Media work runs on M1 internal storage, with two decoded frames in memory.
// Repeated pixels fill idle display intervals; elapsed time is never compressed.
func renderMedia(_ path: String) async throws {
    let request = URL(fileURLWithPath: path)
    let root = request.deletingLastPathComponent()
    try requireCapture(root.path.hasPrefix(NSHomeDirectory() + "/SDV-Qualification/promo-capture/")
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
    let bitrate = min(36_000_000, Int(390_000_000.0 * 8 * 0.94 / (end - start)))
    try requireCapture(bitrate >= 1_000_000, "SEGMENT_TOO_LONG_FOR_400MB_QUALITY_BUDGET")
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
    var verified = 0
    while let sample = samples.copyNextSampleBuffer() {
        try requireCapture(abs(sample.presentationTimeStamp.seconds - Double(verified) / 30) < 0.0001,
                           "MEDIA_CFR_VERIFY_FAILED")
        verified += 1
    }
    let exportedSize = try await exportedTrack.load(.naturalSize)
    let formats = try await exportedTrack.load(.formatDescriptions)
    try requireCapture(verify.status == .completed && verified == written && exportedSize == size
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
        "frames": verified, "width": Int(size.width), "height": Int(size.height), "bytes": bytes!,
        "durationSeconds": Double(count) / 30, "trimStart": start, "trimEnd": end, "bitrate": bitrate],
        root.appendingPathComponent(name + "-media.json"))
}

@main struct PromoCapture {
    static func main() async {
        umask(0o077)
        let args = Array(CommandLine.arguments.dropFirst())
        guard args.count == 2 else { exit(2) }
        let response = URL(fileURLWithPath: args[1])
        do {
            switch args[0] {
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
            let target = ["record", "render"].contains(args[0]) ? response.deletingLastPathComponent().appendingPathComponent("failed.json") : response
            try? jsonFile(["outcome": "BLOCKED", "code": code, "pid": getpid()], target)
            exit(2)
        }
    }
}
