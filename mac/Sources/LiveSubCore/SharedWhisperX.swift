import AVFoundation
import CoreMedia
import Foundation

public enum ASRBackend: String, CaseIterable, Identifiable {
    case whisperx, apple
    public var id: String { rawValue }
    public var title: String { self == .whisperx ? "WhisperX dùng chung" : "Apple Speech" }
}

public enum SharedWhisperX {
    public static var port: Int {
        let p = Int(ProcessInfo.processInfo.environment["DAT_WHISPERX_PORT"] ?? "") ?? 18767
        return (1024...65535).contains(p) ? p : 18767
    }
    public static var base: String { "http://127.0.0.1:\(port)" }

    public static func healthy() async -> Bool {
        let req = URLRequest(url: URL(string: base + "/health")!, timeoutInterval: 3)
        guard let (data, response) = try? await URLSession.shared.data(for: req),
              (response as? HTTPURLResponse)?.statusCode == 200,
              let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return false }
        return obj["service"] as? String == "dat-whisperx" && obj["ready"] as? Bool == true &&
            obj["version"] as? String == "3.8.6"
    }
}

/// Audio capture -> 16 kHz mono PCM -> short utterances -> shared local WhisperX.
/// All mutable state is confined to queue; no model lives in this client.
final class SharedWhisperXTranscriber {
    var onSentence: ((String) -> Void)?
    var onError: ((String) -> Void)?
    private let queue = DispatchQueue(label: "datlivesub.whisperx", qos: .userInitiated)
    private let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 90
        config.timeoutIntervalForResource = 120
        config.waitsForConnectivity = false
        return URLSession(configuration: config)
    }()
    private let target = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 16000,
                                       channels: 1, interleaved: false)!
    private var converter: AVAudioConverter?
    private var running = false
    private var lease: Task<Void, Never>?
    private var generation = 0
    private var language = "en"
    private var frameRemainder: [Float] = []
    private var preRoll: [Int16] = []
    private var utterance: [Int16] = []
    private var voiced = 0
    private var quiet = 0
    private var active: URLSessionDataTask?
    private var pending: (Data, Date)?
    private let frameSize = 320 // 20 ms at 16 kHz
    private let maxSamples = 64_000 // ~4 s
    private let minVoiced = 1_920 // 120 ms
    private let pauseSamples = 7_200 // 450 ms
    private let preSamples = 3_200 // 200 ms

    func start(language: SourceLanguage) {
        queue.sync {
            reset()
            self.language = language.rawValue.hasPrefix("zh") ? "zh" : language.rawValue
            running = true
            let url = URL(string: SharedWhisperX.base + "/session/" + UUID().uuidString)!
            lease = Task {
                func send(_ method: String) async {
                    var request = URLRequest(url: url, timeoutInterval: 5)
                    request.httpMethod = method
                    _ = try? await URLSession.shared.data(for: request)
                }
                while !Task.isCancelled {
                    await send("POST")
                    do { try await Task.sleep(nanoseconds: 20_000_000_000) }
                    catch { break }
                }
                // The lease also expires if the app crashes or this request is lost.
                await Task.detached {
                    var request = URLRequest(url: url, timeoutInterval: 5)
                    request.httpMethod = "DELETE"
                    _ = try? await URLSession.shared.data(for: request)
                }.value
            }
        }
    }

    func stop() { queue.sync { reset() } }

    private func reset() {
        running = false
        lease?.cancel()
        lease = nil
        generation += 1
        active?.cancel(); active = nil
        pending = nil
        converter = nil
        frameRemainder.removeAll()
        clearUtterance()
    }

    private func clearUtterance() {
        preRoll.removeAll(keepingCapacity: true)
        utterance.removeAll(keepingCapacity: true)
        voiced = 0
        quiet = 0
    }

    /// Only for microphone/other sources that might pick up our own TTS.
    func interruptInput() {
        queue.sync {
            guard running else { return }
            if !utterance.isEmpty { flush() }
            preRoll.removeAll(keepingCapacity: true)
            frameRemainder.removeAll(keepingCapacity: true)
            converter = nil
        }
    }

    func append(_ sampleBuffer: CMSampleBuffer) {
        guard let input = SpeechTranscriber.pcmBuffer(from: sampleBuffer) else { return }
        queue.sync {
            guard running else { return }
            if converter == nil || converter?.inputFormat != input.format {
                converter = AVAudioConverter(from: input.format, to: target)
            }
            guard let converter else { return }
            let ratio = target.sampleRate / input.format.sampleRate
            let capacity = AVAudioFrameCount(ceil(Double(input.frameLength) * ratio)) + 256
            guard let output = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: capacity) else { return }
            var consumed = false
            var error: NSError?
            let status = converter.convert(to: output, error: &error) { _, inputStatus in
                if consumed { inputStatus.pointee = .noDataNow; return nil }
                consumed = true
                inputStatus.pointee = .haveData
                return input
            }
            guard status != .error, output.frameLength > 0, let channel = output.floatChannelData?[0] else { return }
            let processed = UnsafeBufferPointer(start: channel, count: Int(output.frameLength))
            frameRemainder.append(contentsOf: processed)
            var index = 0
            while index + frameSize <= frameRemainder.count {
                accept(frameRemainder[index..<(index + frameSize)])
                index += frameSize
            }
            if index > 0 { frameRemainder.removeFirst(index) }
        }
    }

    /// A cheap amplitude gate splits live input; WhisperX performs its own VAD server-side.
    private func accept(_ samples: ArraySlice<Float>) {
        var energy: Float = 0
        let ints = samples.map { v -> Int16 in
            let sample = v.isFinite ? min(1, max(-1, v)) : 0
            energy += sample * sample
            return Int16(sample * 32767)
        }
        let talking = sqrt(energy / Float(samples.count)) >= 0.007
        if utterance.isEmpty {
            if !talking {
                preRoll.append(contentsOf: ints)
                if preRoll.count > preSamples { preRoll.removeFirst(preRoll.count - preSamples) }
                return
            }
            utterance.append(contentsOf: preRoll)
            preRoll.removeAll(keepingCapacity: true)
        }
        utterance.append(contentsOf: ints)
        if talking {
            quiet = 0
            voiced += ints.count
        } else {
            quiet += ints.count
        }
        if quiet >= pauseSamples || utterance.count >= maxSamples { flush() }
    }

    private func flush() {
        defer { clearUtterance() }
        guard voiced >= minVoiced else { return }
        // Trim excess trailing quiet but preserve 120 ms for the last phoneme.
        let count = utterance.count - max(0, quiet - minVoiced)
        let le = utterance.prefix(count).map { $0.littleEndian }
        let bytes = le.withUnsafeBufferPointer { Data(buffer: $0) }
        if active != nil {
            pending = (bytes, Date()) // latest segment wins; never accumulate an endless queue
        } else {
            send(bytes)
        }
    }

    private func send(_ bytes: Data) {
        guard running, let url = URL(string: SharedWhisperX.base + "/v1/transcribe?language=" + language) else { return }
        var request = URLRequest(url: url, timeoutInterval: 90)
        request.httpMethod = "POST"
        request.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        request.httpBody = bytes
        let gen = generation
        let task = session.dataTask(with: request) { [weak self] data, response, error in
            guard let self else { return }
            self.queue.async {
                guard self.running, self.generation == gen else { return }
                self.active = nil
                if let status = (response as? HTTPURLResponse)?.statusCode, status == 200,
                   let data, let result = try? JSONDecoder().decode(Transcript.self, from: data) {
                    let text = result.text.trimmingCharacters(in: .whitespacesAndNewlines)
                    if !text.isEmpty { self.deliver(gen: gen) { $0.onSentence?(text) } }
                } else {
                    let status = (response as? HTTPURLResponse)?.statusCode
                    let message = status == 503 ? "WhisperX đang bận; bỏ đoạn cũ để giữ realtime."
                        : "WhisperX: \(error?.localizedDescription ?? "HTTP \(status ?? 0)")"
                    self.deliver(gen: gen) { $0.onError?(message) }
                }
                if let (next, date) = self.pending {
                    self.pending = nil
                    if Date().timeIntervalSince(date) < 4 { self.send(next) }
                }
            }
        }
        active = task
        task.resume()
    }

    private struct Transcript: Decodable { let text: String }

    /// Check after the main-queue hop to suppress callbacks from a stopped/restarted session.
    private func deliver(gen: Int, action: @escaping (SharedWhisperXTranscriber) -> Void) {
        DispatchQueue.main.async { [weak self] in
            guard let self, self.queue.sync(execute: { self.running && self.generation == gen }) else { return }
            action(self)
        }
    }
}
