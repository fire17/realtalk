// aecmic.swift — macOS system AEC microphone tap for talking over the computer.
//
// Captures the microphone through AVAudioEngine with Apple's Voice Processing I/O
// unit (AUVoiceIO) enabled, which applies acoustic echo cancellation, noise
// suppression and (optionally) automatic gain control. The cleaned signal is
// converted to mono signed 16-bit little-endian PCM at the requested sample rate
// and written to stdout, so it is a drop-in replacement for:
//
//     ffmpeg -f avfoundation -i :default -ac 1 -ar 24000 -f s16le -
//
// All diagnostics go to stderr; stdout carries nothing but raw PCM.
//
// Usage: aecmic [--rate 24000] [--seconds N] [--agc] [--no-ducking] [--bypass] [--duplex]
//
// pipeA copy: --minimal (input-side VP only) is the DEFAULT here, because it is the only
// configuration observed to start on this machine. --duplex restores the old behaviour.

import Foundation
import AVFoundation

// MARK: - Arguments

var targetRate: Double = 24000
var seconds: Double = 0          // 0 == run until killed
var enableAGC = false            // AGC off by default: it fights the local VAD gate
var disableDucking = true        // do not let the VP unit duck other apps' audio
var bypassVP = false             // capture with VP installed but bypassed (A/B reference)
var minimal = true               // DEFAULT (arch A finding): input-side voice processing only.
                                 // Enabling VP on the output node too, or wiring any render graph,
                                 // made engine.start() fail with -10875 (kAUInitialize on the output
                                 // node) on this rig every single time it was tried — see
                                 // research/archA/run{1,2,4}.stderr.log. --duplex re-enables it.
var probe = false                // log per-channel peaks of the raw tap buffer
var probeCount = 0
var noVP = false                 // skip setVoiceProcessingEnabled entirely (plain AUHAL capture)

var args = Array(CommandLine.arguments.dropFirst())
var i = 0
while i < args.count {
    switch args[i] {
    case "--rate":     if i + 1 < args.count { targetRate = Double(args[i + 1]) ?? targetRate; i += 1 }
    case "--seconds":  if i + 1 < args.count { seconds = Double(args[i + 1]) ?? seconds; i += 1 }
    case "--agc":      enableAGC = true
    case "--ducking":  disableDucking = false
    case "--no-ducking": disableDucking = true
    case "--bypass":   bypassVP = true
    case "--minimal":  minimal = true
    case "--duplex":   minimal = false
    case "--probe":    probe = true
    case "--no-vp":    noVP = true
    case "-h", "--help":
        FileHandle.standardError.write("usage: aecmic [--rate 24000] [--seconds N] [--agc] [--ducking] [--bypass] [--duplex] [--probe]\n".data(using: .utf8)!)
        exit(0)
    default:
        FileHandle.standardError.write("aecmic: unknown argument \(args[i])\n".data(using: .utf8)!)
        exit(2)
    }
    i += 1
}

func log(_ s: String) {
    FileHandle.standardError.write(("aecmic: " + s + "\n").data(using: .utf8)!)
}

// MARK: - Engine

log("microphone TCC status: \(AVCaptureDevice.authorizationStatus(for: .audio).rawValue) (0=notDetermined 1=restricted 2=denied 3=authorized)")

let engine = AVAudioEngine()
let input = engine.inputNode

if noVP {
    log("voice processing NOT requested (plain AUHAL capture)")
} else {
    do {
        try input.setVoiceProcessingEnabled(true)
        log("voice processing (AUVoiceIO) ENABLED on input node")
    } catch {
        log("FATAL setVoiceProcessingEnabled failed: \(error)")
        exit(3)
    }
}

// The VP unit is duplex: enabling it on the output node as well keeps the
// render/capture pair on the same unit, which is what supplies the AEC its
// reference signal.
if minimal {
    log("minimal mode: output-node voice processing NOT enabled")
} else {
    do {
        try engine.outputNode.setVoiceProcessingEnabled(true)
        log("voice processing ENABLED on output node")
    } catch {
        log("WARN output-node voice processing failed (input-side only): \(error)")
    }
}

if !noVP {
    input.isVoiceProcessingAGCEnabled = enableAGC
    input.isVoiceProcessingBypassed = bypassVP
}
log("AGC=\(input.isVoiceProcessingAGCEnabled) bypassed=\(input.isVoiceProcessingBypassed) inputMuted=\(input.isVoiceProcessingInputMuted)")

if #available(macOS 14.0, *) {
    if disableDucking {
        let cfg = AVAudioVoiceProcessingOtherAudioDuckingConfiguration(
            enableAdvancedDucking: false,
            duckingLevel: .min)
        input.voiceProcessingOtherAudioDuckingConfiguration = cfg
        log("other-audio ducking: advanced=false level=min")
    } else {
        log("other-audio ducking: left at system default")
    }
} else {
    log("other-audio ducking configuration unavailable (needs macOS 14)")
}

// The built-in mic array renegotiates its stream format whenever another process
// opens or closes the device (observed live: the same node reported 9ch, then
// 44100/1ch, then 48000/3ch within a minute). Reading the format before start and
// pinning the tap to it produces a silent tap. So: log the pre-start format for
// diagnostics only, start the engine first, then install the tap with format nil
// (the bus's own live format) and build the converter lazily from the first buffer.
let preFormat = input.outputFormat(forBus: 0)
log("pre-start input format (diagnostic only): \(preFormat.sampleRate) Hz, \(preFormat.channelCount) ch, interleaved=\(preFormat.isInterleaved)")

// Target: mono s16le at the caller's rate — exactly what talk.ts feeds the realtime API.
guard let outFormat = AVAudioFormat(commonFormat: .pcmFormatInt16,
                                    sampleRate: targetRate,
                                    channels: 1,
                                    interleaved: true) else {
    log("FATAL cannot build output format")
    exit(5)
}

if minimal {
    log("minimal mode: render graph left untouched")
} else {
    // The VP unit is duplex; AUVoiceIO can refuse to initialize unless the render side
    // of the graph is wired. A silent player node gives the output node something to
    // pull, while outputVolume 0 keeps the room silent.
    let silence = AVAudioPlayerNode()
    engine.attach(silence)
    let devFormat = engine.outputNode.outputFormat(forBus: 0)
    log("output device format: \(devFormat.sampleRate) Hz, \(devFormat.channelCount) ch")
    let mixFormat = devFormat.sampleRate > 0 ? devFormat : engine.mainMixerNode.outputFormat(forBus: 0)
    engine.connect(silence, to: engine.mainMixerNode, format: mixFormat)
    engine.mainMixerNode.outputVolume = 0
    log("render path: playerNode -> mainMixer(\(mixFormat.sampleRate)Hz/\(mixFormat.channelCount)ch) -> output, volume 0")
    engine.prepare()
}

// kAUStartIO intermittently fails with OSStatus 35 while another process is opening
// or reconfiguring the same input device (observed live against another running
// ffmpeg capture). It clears on retry.
var started = false
for attempt in 1...8 {
    do {
        try engine.start()
        started = true
        if attempt > 1 { log("engine.start succeeded on attempt \(attempt)") }
        break
    } catch {
        log("engine.start attempt \(attempt) failed: \(error)")
        Thread.sleep(forTimeInterval: 0.4)
    }
}
if !started {
    log("FATAL engine.start failed after 8 attempts")
    exit(7)
}

let liveFormat = input.outputFormat(forBus: 0)
log("post-start input format: \(liveFormat.sampleRate) Hz, \(liveFormat.channelCount) ch")

var bytesOut: UInt64 = 0
var converter: AVAudioConverter?
var converterSource: AVAudioFormat?
var monoFormat: AVAudioFormat?
let stdoutHandle = FileHandle.standardOutput

// format: nil == "whatever this bus is actually running", the only value that survives
// a mid-session format renegotiation.
input.installTap(onBus: 0, bufferSize: 1024, format: nil) { buffer, _ in
    let src = buffer.format
    if converterSource == nil || converterSource! != src {
        guard let m = AVAudioFormat(commonFormat: .pcmFormatFloat32,
                                    sampleRate: src.sampleRate,
                                    channels: 1,
                                    interleaved: false),
              let c = AVAudioConverter(from: m, to: outFormat) else {
            log("FATAL cannot build AVAudioConverter \(src.sampleRate)/\(src.channelCount)ch -> \(targetRate)/1ch")
            return
        }
        c.sampleRateConverterQuality = AVAudioQuality.high.rawValue
        converter = c
        converterSource = src
        monoFormat = m
        log("channel-0 fold \(src.channelCount)ch -> mono, converter \(src.sampleRate)Hz -> \(Int(targetRate))Hz s16le")
    }
    if probe {
        var parts: [String] = []
        if let f = buffer.floatChannelData {
            for c in 0..<Int(src.channelCount) {
                var pk: Float = 0
                for i in 0..<Int(buffer.frameLength) { pk = max(pk, abs(f[c][i])) }
                parts.append(String(format: "%d:%.5f", c, pk))
            }
        } else if let ii = buffer.int16ChannelData {
            for c in 0..<Int(src.channelCount) {
                var pk: Int16 = 0
                for i in 0..<Int(buffer.frameLength) { pk = max(pk, abs(ii[c][i])) }
                parts.append("\(c):\(pk)")
            }
        } else { parts.append("no channel data (commonFormat=\(src.commonFormat.rawValue))") }
        probeCount += 1
        if probeCount % 20 == 1 { log("probe frames=\(buffer.frameLength) layout=\(src.channelCount)ch peaks " + parts.joined(separator: " ")) }
    }
    guard let conv = converter, let mono = monoFormat else { return }

    // AVAudioConverter refuses to downmix a multi-channel stream that carries no
    // usable channel layout — it returns .haveData and writes pure zeros (observed
    // live: the built-in mic array presents 9 identical channels, and 9ch->1ch
    // conversion produced 191264 bytes of digital silence). So fold to channel 0 by
    // hand and let the converter do nothing but sample-rate conversion.
    let frames = buffer.frameLength
    guard let monoBuf = AVAudioPCMBuffer(pcmFormat: mono, frameCapacity: frames) else { return }
    monoBuf.frameLength = frames
    guard let dst = monoBuf.floatChannelData?[0] else { return }
    if let f = buffer.floatChannelData {
        if src.isInterleaved {
            let stride = Int(src.channelCount)
            let base = f[0]
            for i in 0..<Int(frames) { dst[i] = base[i * stride] }
        } else {
            dst.update(from: f[0], count: Int(frames))
        }
    } else if let ii = buffer.int16ChannelData {
        let stride = src.isInterleaved ? Int(src.channelCount) : 1
        let base = ii[0]
        for i in 0..<Int(frames) { dst[i] = Float(base[i * stride]) / 32768.0 }
    } else { return }

    let ratio = targetRate / src.sampleRate
    let capacity = AVAudioFrameCount(Double(frames) * ratio) + 64
    guard let out = AVAudioPCMBuffer(pcmFormat: outFormat, frameCapacity: capacity) else { return }

    var supplied = false
    var err: NSError?
    let status = conv.convert(to: out, error: &err) { _, outStatus in
        if supplied { outStatus.pointee = .noDataNow; return nil }
        supplied = true
        outStatus.pointee = .haveData
        return monoBuf
    }
    if status == .error {
        log("convert error: \(err?.localizedDescription ?? "unknown")")
        return
    }
    guard out.frameLength > 0, let ch = out.int16ChannelData else { return }
    let byteCount = Int(out.frameLength) * MemoryLayout<Int16>.size
    stdoutHandle.write(Data(bytes: ch[0], count: byteCount))
    bytesOut &+= UInt64(byteCount)
}
log("tap installed; streaming s16le mono @\(Int(targetRate)) Hz to stdout")

signal(SIGINT) { _ in exit(0) }
signal(SIGTERM) { _ in exit(0) }
signal(SIGPIPE, SIG_IGN)

// The microphone must never outlive the program that asked for it, however that program ended.
let parent = getppid()
Thread.detachNewThread {
    while getppid() == parent { Thread.sleep(forTimeInterval: 0.5) }
    exit(0)
}

if seconds > 0 {
    Thread.sleep(forTimeInterval: seconds)
    engine.stop()
    input.removeTap(onBus: 0)
    log("stopped after \(seconds)s; wrote \(bytesOut) bytes (\(String(format: "%.2f", Double(bytesOut) / (targetRate * 2)))s of audio)")
    exit(0)
} else {
    RunLoop.current.run()
}
