// sf-speech: live words from Apple's on-device speech recognition (SpeechAnalyzer + SpeechTranscriber, macOS 26+).
//
//   sf-speech --file <pcm> --locale zh-TW            read a raw PCM file another process is still writing (the
//                                                     microphone's recorder, -flush_packets), until "stop" on stdin
//   sf-speech --stdin --locale zh-TW [--gap 0.8]      read raw PCM from stdin until it closes; with --gap, a pause of
//                                                     that many seconds after speech ends a sentence
//
// The PCM is 16 kHz, 16-bit, mono, little-endian. Nothing here opens the microphone, asks for a permission or
// downloads a language model: a locale whose model is not installed is an error, and the caller uses whisper.
// Output, one JSON object per line on stdout:
//   {"ready":true}                     the model is loaded
//   {"v":"..."}                        the words of the sentence being spoken (volatile: may still change)
//   {"f":"..."}                        a finished piece (final)
//   {"u":"..."}                        --gap: one whole sentence, after the pause
//   {"error":"os"|"no_model"|"format"|"failed","detail":"..."}   then the program ends
//   {"done":true}                      everything was read and finished
// `.fastResults` matters: without it the first words came after 11.6 s of speech (measured 12/17); with it, after 1 s.
//
// 中文摘要：用 Apple 裝置端辨識（macOS 26 以上）做即時字。讀錄音器正在寫的 PCM 檔，或從 stdin 讀；不開麥克風、
// 不要授權、不下載語言模型（沒有就回 no_model，呼叫端改用 whisper）。每有結果就印一行 JSON。--gap 時停頓就切一句。

import AVFoundation
import Foundation
import Speech

setvbuf(stdout, nil, _IOLBF, 0)
let outLock = NSLock()

func emit(_ obj: [String: Any]) {
    guard let data = try? JSONSerialization.data(withJSONObject: obj), let line = String(data: data, encoding: .utf8)
    else { return }
    outLock.lock()
    print(line)
    fflush(stdout)
    outLock.unlock()
}

struct Options {
    var file = ""
    var useStdin = false
    var locale = "zh-TW"
    var gap = 0.0
    var quietDB = -40.0
}

func parse() -> Options? {
    var o = Options()
    var args = Array(CommandLine.arguments.dropFirst())
    while !args.isEmpty {
        let a = args.removeFirst()
        switch a {
        case "--file": guard !args.isEmpty else { return nil }; o.file = args.removeFirst()
        case "--stdin": o.useStdin = true
        case "--locale": guard !args.isEmpty else { return nil }; o.locale = args.removeFirst()
        case "--gap": guard !args.isEmpty, let g = Double(args.removeFirst()) else { return nil }; o.gap = g
        case "--quiet-db": guard !args.isEmpty, let q = Double(args.removeFirst()) else { return nil }; o.quietDB = q
        default: return nil
        }
    }
    return (o.useStdin != !o.file.isEmpty) ? o : nil
}

/// Shared between the feeding loop and the results reader. A sentence (--gap) is cut when the speaker pauses: its
/// text is handed over as soon as Apple's final pieces reach the pause (that can take about a second), or, if they
/// never do, the last volatile words after 2.5 s.
final class State: @unchecked Sendable {
    private let lock = NSLock()
    private var finals = ""          // finished pieces of the current sentence
    private var finalEnd = 0.0       // where the last final piece ends, in seconds of audio
    private var volatile = ""        // the words still being decided
    private var cutThrough: Double? = nil
    private var cutId = 0
    private var stopAsked = false

    /// A final piece arrived. -> the sentence, when it completes a cut that was waiting.
    func addFinal(_ text: String, end: Double) -> String? {
        lock.lock(); defer { lock.unlock() }
        finals += text
        finalEnd = max(finalEnd, end)
        volatile = ""
        if let c = cutThrough, finalEnd >= c - 0.05 { return takeLocked() }
        return nil
    }
    func setVolatile(_ text: String) { lock.lock(); volatile = text; lock.unlock() }
    /// The speaker paused at `through`. -> the sentence now, or nil (it comes with a final piece, or at expiry).
    func requestCut(through: Double) -> (String?, Int) {
        lock.lock(); defer { lock.unlock() }
        cutId += 1
        if finalEnd >= through - 0.05, !finals.isEmpty { return (takeLocked(), cutId) }
        if finals.isEmpty && volatile.isEmpty { return (nil, cutId) }       // only noise: nothing to cut
        cutThrough = through
        return (nil, cutId)
    }
    /// The cut `id` is still waiting after 2.5 s: hand over what there is.
    func expireCut(_ id: Int) -> String? {
        lock.lock(); defer { lock.unlock() }
        guard cutThrough != nil, id == cutId else { return nil }
        let s = finals + volatile
        volatile = ""
        _ = takeLocked()
        return s
    }
    func flush() -> String { lock.lock(); defer { lock.unlock() }; let s = finals + volatile; volatile = ""; _ = takeLocked(); return s }
    private func takeLocked() -> String { let s = finals; finals = ""; cutThrough = nil; return s }
    func askStop() { lock.lock(); stopAsked = true; lock.unlock() }
    var stopping: Bool { lock.lock(); defer { lock.unlock() }; return stopAsked }
}

func sentence(_ s: String, end: Double) {
    let t = s.trimmingCharacters(in: .whitespacesAndNewlines)
    if !t.isEmpty { emit(["u": t, "end": end]) }
}

@available(macOS 26.0, *)
func run(_ o: Options) async -> Int32 {
    let wanted = Locale(identifier: o.locale).identifier(.bcp47)
    let installed = await SpeechTranscriber.installedLocales
    guard let locale = installed.first(where: { $0.identifier(.bcp47) == wanted }) else {
        emit(["error": "no_model", "detail": wanted])
        return 3
    }
    let transcriber = SpeechTranscriber(locale: locale, transcriptionOptions: [],
                                        reportingOptions: [.volatileResults, .fastResults],
                                        attributeOptions: [.audioTimeRange])
    let analyzer = SpeechAnalyzer(modules: [transcriber])
    guard let fmt = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber]),
          let src = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: true)
    else {
        emit(["error": "format"])
        return 4
    }
    let conv: AVAudioConverter? = (fmt == src) ? nil : AVAudioConverter(from: src, to: fmt)
    do { try await analyzer.prepareToAnalyze(in: fmt) } catch {
        emit(["error": "failed", "detail": "\(error)"])
        return 5
    }
    let state = State()
    let (stream, cont) = AsyncStream<AnalyzerInput>.makeStream()
    emit(["ready": true])

    let reader = Task {
        var lastFinal = ("", -1.0, -1.0)
        do {
            for try await r in transcriber.results {
                let text = String(r.text.characters)
                if r.isFinal {
                    // At the end Apple can give the closing mark twice, as two empty-length pieces at the same place
                    // ("。" "。", measured 12/17): a piece that repeats the previous one exactly is dropped.
                    let piece = (text, r.range.start.seconds, r.range.end.seconds)
                    if piece == lastFinal { continue }
                    lastFinal = piece
                    emit(["f": text, "s": piece.1, "e": piece.2])
                    if let s = state.addFinal(text, end: r.range.end.seconds) { sentence(s, end: r.range.end.seconds) }
                } else {
                    state.setVolatile(text)
                    emit(["v": text])
                }
            }
        } catch {
            emit(["error": "failed", "detail": "\(error)"])
        }
    }
    do { try await analyzer.start(inputSequence: stream) } catch {
        emit(["error": "failed", "detail": "\(error)"])
        return 5
    }

    // The audio arrives on a thread of its own (a blocking read must not hold one of Swift's concurrency threads):
    // stdin until it closes, or the file as it grows until "stop" (or EOF) on stdin and the file is read to its end.
    let (chunks, chunkCont) = AsyncStream<Data>.makeStream()
    if o.useStdin {
        Thread.detachNewThread {
            while true {
                let d = FileHandle.standardInput.availableData
                if d.isEmpty { break }
                chunkCont.yield(d)
            }
            chunkCont.finish()
        }
    } else {
        guard let h = FileHandle(forReadingAtPath: o.file) else {
            emit(["error": "failed", "detail": "cannot open the recording"])
            return 5
        }
        Thread.detachNewThread {
            while let line = readLine() { if line.trimmingCharacters(in: .whitespaces) == "stop" { break } }
            state.askStop()
        }
        Thread.detachNewThread {
            while true {
                let d = h.availableData
                if !d.isEmpty { chunkCont.yield(d); continue }
                if state.stopping {
                    if let rest = try? h.readToEnd(), !rest.isEmpty { chunkCont.yield(rest) }
                    break
                }
                usleep(40_000)
            }
            chunkCont.finish()
        }
    }
    var carry = Data()
    var samples: Int64 = 0
    var spoke = false
    var quietSince: Int64 = -1
    let quietLevel = 32768.0 * pow(10.0, o.quietDB / 20.0)

    func feed(_ data: Data) {
        carry.append(data)
        let n = carry.count / 2
        guard n > 0 else { return }
        guard let buf = AVAudioPCMBuffer(pcmFormat: src, frameCapacity: AVAudioFrameCount(n)) else { return }
        buf.frameLength = AVAudioFrameCount(n)
        var sum = 0.0
        carry.withUnsafeBytes { raw in
            let p = raw.bindMemory(to: Int16.self)
            let dst = buf.int16ChannelData![0]
            for i in 0..<n {
                let s = Int16(littleEndian: p[i])
                dst[i] = s
                sum += Double(s) * Double(s)
            }
        }
        carry.removeFirst(n * 2)
        let rms = (sum / Double(n)).squareRoot()
        if rms >= quietLevel { spoke = true; quietSince = -1 } else if quietSince < 0 { quietSince = samples }
        samples += Int64(n)
        if let conv = conv {
            let cap = AVAudioFrameCount(Double(n) * fmt.sampleRate / 16000) + 64
            guard let out = AVAudioPCMBuffer(pcmFormat: fmt, frameCapacity: cap) else { return }
            var given = false
            var err: NSError?
            conv.convert(to: out, error: &err) { _, status in
                if given { status.pointee = .noDataNow; return nil }
                given = true
                status.pointee = .haveData
                return buf
            }
            cont.yield(AnalyzerInput(buffer: out))
        } else {
            cont.yield(AnalyzerInput(buffer: buf))
        }
    }

    for await data in chunks {
        feed(data)
        // --gap: speech, then a pause: finish what was said and hand it over as one sentence
        if o.gap > 0, spoke, quietSince >= 0, Double(samples - quietSince) / 16000 >= o.gap {
            spoke = false
            let through = Double(samples) / 16000
            let upTo = CMTime(value: samples, timescale: 16000)
            let (now, id) = state.requestCut(through: Double(quietSince) / 16000)
            if let now = now { sentence(now, end: through) }
            Task { try? await analyzer.finalize(through: upTo) }   // not awaited: a stuck one must not stop the listening
            Task {
                try? await Task.sleep(nanoseconds: 2_500_000_000)
                if let late = state.expireCut(id) { sentence(late, end: through) }
            }
        }
    }
    cont.finish()
    do { try await analyzer.finalizeAndFinishThroughEndOfInput() } catch {}
    _ = await reader.result
    if o.gap > 0 { sentence(state.flush(), end: Double(samples) / 16000) }
    emit(["done": true])
    return 0
}

guard let opts = parse() else {
    FileHandle.standardError.write("usage: sf-speech (--file <pcm> | --stdin) [--locale zh-TW] [--gap 0.8] [--quiet-db -40]\n".data(using: .utf8)!)
    exit(64)
}
if #available(macOS 26.0, *) {
    let sem = DispatchSemaphore(value: 0)
    var code: Int32 = 0
    Task {
        code = await run(opts)
        sem.signal()
    }
    sem.wait()
    exit(code)
} else {
    emit(["error": "os"])
    exit(2)
}
