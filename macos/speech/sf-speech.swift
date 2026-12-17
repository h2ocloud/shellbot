// sf-speech: live words from Apple's on-device speech recognition (SpeechAnalyzer + SpeechTranscriber, macOS 26+).
//
//   sf-speech --file <pcm> --locale zh-TW            read a raw PCM file another process is still writing (the
//                                                     microphone's recorder, -flush_packets), until "stop" on stdin
//   sf-speech --stdin --locale zh-TW [--gap 0.8]      read raw PCM from stdin until it closes; with --gap, a pause of
//             [--bar <idle words>] [--control-fd N]   that many seconds after speech ends a sentence (voice mode)
//   --context-file <path> (with either): words to expect, one per line (app names: "Chrome", "Notes"), given to the
//                                         analyzer as contextual strings (AnalysisContext, macOS 26) so that an English
//                                         name inside a Chinese sentence is written as the name
//
// --gap: speech is a 20 ms frame louder than the room's noise floor by 10 dB (the floor follows quieter frames at
// once and louder ones slowly) and than --quiet-db (default -50 dBFS); a sentence also ends when it has words and
// Apple gave nothing new for 2 s (a room so loud that the level never drops).
// --bar: a small floating bar at the bottom of the screen with a red dot and the words being spoken. It never takes
// the keyboard or the mouse (a non-activating panel that ignores clicks; the program is never the active app).
// --control-fd N: lines from ShellBot on file descriptor N: "note <text>" (the bar's second line, 3 s), "drop" (the
// sentence being spoken is thrown away, not handed over).
//
// The PCM is 16 kHz, 16-bit, mono, little-endian. Nothing here opens the microphone, asks for a permission or
// downloads a language model: a locale whose model is not installed is an error, and the caller uses whisper.
// Output, one JSON object per line on stdout:
//   {"ready":true}                     the model is loaded
//   {"v":"...","lb":s,"lp":s}          Apple's words since its last finished piece (volatile: may still change)
//   {"f":"...","s":s,"e":s}            a finished piece (final), with where it is in the audio
//   {"u":"...","lb":s,"lp":s}          --gap: one whole sentence, after the pause
//   lb, lp: the last burst of speech, in seconds (-1 while it goes on), and the pause before it (Bursts)
//   {"error":"os"|"no_model"|"format"|"failed","detail":"..."}   then the program ends
//   {"done":true}                      everything was read and finished
// `.fastResults` matters: without it the first words came after 11.6 s of speech (measured 12/17); with it, after 1 s.
//
// 中文摘要：用 Apple 裝置端辨識（macOS 26 以上）做即時字。讀錄音器正在寫的 PCM 檔，或從 stdin 讀；不開麥克風、
// 不要授權、不下載語言模型（沒有就回 no_model，呼叫端改用 whisper）。每有結果就印一行 JSON。--gap 時停頓就切一句。

import AppKit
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
    var quietDB = -50.0
    var bar: String? = nil
    var controlFd: Int32 = -1
    var contextFile = ""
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
        case "--bar": guard !args.isEmpty else { return nil }; o.bar = args.removeFirst()
        case "--control-fd": guard !args.isEmpty, let f = Int32(args.removeFirst()), f > 2 else { return nil }; o.controlFd = f
        case "--context-file": guard !args.isEmpty else { return nil }; o.contextFile = args.removeFirst()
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
    private var volatileStart = 0.0  // where they start, in seconds of audio
    private var cutThrough: Double? = nil
    private var cutId = 0
    private var stopAsked = false
    private var lastResult = 0.0     // when Apple last gave anything (uptime seconds)

    /// A final piece arrived. -> the sentence, when it completes a cut that was waiting.
    func addFinal(_ text: String, end: Double) -> String? {
        lock.lock(); defer { lock.unlock() }
        finals += text
        finalEnd = max(finalEnd, end)
        volatile = ""
        lastResult = ProcessInfo.processInfo.systemUptime
        if let c = cutThrough, finalEnd >= c - 0.05 { return takeLocked() }
        return nil
    }
    func setVolatile(_ text: String, start: Double) {
        lock.lock(); volatile = text; volatileStart = start; lastResult = ProcessInfo.processInfo.systemUptime; lock.unlock()
    }
    /// A final piece of a dropped sentence arrived: its volatile words go, and a cut waiting for it is called off.
    func discardFinal(end: Double) {
        lock.lock(); defer { lock.unlock() }
        volatile = ""
        if let c = cutThrough, end >= c - 0.05 { cutThrough = nil; cutId += 1 }
    }
    /// The words of the sentence being spoken (for the bar).
    func current() -> String { lock.lock(); defer { lock.unlock() }; return finals + volatile }
    /// Words are waiting and Apple has been silent for `seconds`.
    func stalled(_ seconds: Double) -> Bool {
        lock.lock(); defer { lock.unlock() }
        return cutThrough == nil && !(finals + volatile).isEmpty && ProcessInfo.processInfo.systemUptime - lastResult >= seconds
    }
    /// ShellBot said "drop": the sentence being spoken is thrown away, and so is any final piece that started before
    /// the drop (Apple's final piece covers the whole utterance, also the words said after the drop).
    func drop(through: Double) {
        lock.lock(); defer { lock.unlock() }
        finals = ""; volatile = ""; cutThrough = nil; cutId += 1; dropThrough = through
    }
    private var dropThrough = -1.0
    func dropped(start: Double) -> Bool { lock.lock(); defer { lock.unlock() }; return start < dropThrough }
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
        guard let c = cutThrough, id == cutId else { return nil }
        let late = volatileStart < c                   // volatile words after the pause belong to the next sentence
        let s = finals + (late ? volatile : "")
        if late { volatile = "" }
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
    if !t.isEmpty { emit(bursts.tag(["u": t, "end": end])) }
}

/// The bursts of speech in the audio, per 20 ms frame: a silence shorter than `hang` frames stays inside a burst. Apple
/// gives one time range for a whole result, so this is how ShellBot can tell a 「停」 said on its own after a pause
/// ("…delete this file … 停") from one inside a word (「暫停」).
final class Bursts {
    let lock = NSLock()
    let hang = 8                              // 0.16 s
    var frame = 0, start = 0, end = 0, pause = 0, silent = 1_000_000, inBurst = false, any = false

    func add(speech: Bool) {
        lock.lock(); defer { lock.unlock() }
        if speech {
            if !inBurst && silent >= hang {   // a new burst
                pause = any ? silent : 1_000_000
                start = frame
            }
            inBurst = true; any = true; silent = 0; end = frame + 1
        } else {
            silent += 1
            if silent >= hang { inBurst = false }
        }
        frame += 1
    }

    /// "lb": the last burst's length in seconds (-1 while it is still going, or before any), "lp": the pause before it.
    func tag(_ obj: [String: Any]) -> [String: Any] {
        lock.lock(); defer { lock.unlock() }
        var o = obj
        o["lb"] = (any && !inBurst) ? Double(end - start) * 0.02 : -1
        o["lp"] = pause >= 1_000_000 ? 99.0 : Double(pause) * 0.02
        return o
    }
}
let bursts = Bursts()

/// Speech or not, per 20 ms frame: louder than the room's noise floor by 10 dB, and than the fixed minimum.
struct Level {
    var floor = -1.0
    let minimum: Double
    init(quietDB: Double) { minimum = 32768.0 * pow(10.0, quietDB / 20.0) }
    mutating func isSpeech(_ rms: Double) -> Bool {
        let r = max(rms, 1)
        if floor < 0 || r < floor { floor = r } else { floor = min(floor * 1.002, r) }   // down at once, up slowly
        return rms > max(floor * 3.16, minimum)
    }
}

/// The floating bar (--bar). Only touched on the main thread.
final class Bar {
    let panel: NSPanel
    let words = NSTextField(labelWithString: "")
    let note = NSTextField(labelWithString: "")
    let idle: String
    var noteUntil = 0.0

    init(idle: String) {
        self.idle = idle
        let screen = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let w: CGFloat = 600, h: CGFloat = 58
        panel = NSPanel(contentRect: NSRect(x: screen.midX - w / 2, y: screen.minY + 28, width: w, height: h),
                        styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        panel.level = .statusBar
        panel.isFloatingPanel = true
        panel.hidesOnDeactivate = false
        panel.ignoresMouseEvents = true
        panel.becomesKeyOnlyIfNeeded = true
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        panel.backgroundColor = NSColor.black.withAlphaComponent(0.74)
        panel.isOpaque = false
        panel.hasShadow = true
        let dot = NSTextField(labelWithString: "●")
        dot.textColor = .systemRed
        dot.font = .systemFont(ofSize: 15)
        dot.frame = NSRect(x: 14, y: 28, width: 18, height: 20)
        words.textColor = .white
        words.font = .systemFont(ofSize: 16, weight: .medium)
        words.lineBreakMode = .byTruncatingHead
        words.frame = NSRect(x: 36, y: 27, width: w - 50, height: 22)
        note.textColor = NSColor.white.withAlphaComponent(0.62)
        note.font = .systemFont(ofSize: 11.5)
        note.lineBreakMode = .byTruncatingTail
        note.frame = NSRect(x: 36, y: 8, width: w - 50, height: 16)
        for v in [dot, words, note] { panel.contentView?.addSubview(v) }
        show("")
        panel.orderFrontRegardless()
    }

    func show(_ text: String) {
        words.stringValue = text.isEmpty ? idle : text
        words.textColor = text.isEmpty ? NSColor.white.withAlphaComponent(0.55) : .white
        if ProcessInfo.processInfo.systemUptime >= noteUntil { note.stringValue = "" }
    }

    func say(_ text: String) {
        note.stringValue = text
        noteUntil = ProcessInfo.processInfo.systemUptime + 3
    }
}

nonisolated(unsafe) var bar: Bar? = nil
func barShow(_ text: String) { if bar != nil { DispatchQueue.main.async { bar?.show(text) } } }
func barSay(_ text: String) { if bar != nil { DispatchQueue.main.async { bar?.say(text) } } }

/// How much audio has been read, for the control thread.
final class Counter: @unchecked Sendable {
    private let lock = NSLock()
    private var n: Int64 = 0
    var value: Int64 {
        get { lock.lock(); defer { lock.unlock() }; return n }
        set { lock.lock(); n = newValue; lock.unlock() }
    }
}

/// The words to expect (--context-file): one per line, at most 200 of at most 64 characters. A missing or unreadable
/// file is no words: the recognition goes on without them.
func contextWords(_ path: String) -> [String] {
    guard !path.isEmpty, let text = try? String(contentsOfFile: path, encoding: .utf8) else { return [] }
    var seen = Set<String>()
    var words: [String] = []
    for line in text.split(whereSeparator: \.isNewline) {
        let w = line.trimmingCharacters(in: .whitespaces)
        if w.isEmpty || w.count > 64 || !seen.insert(w).inserted { continue }
        words.append(w)
        if words.count >= 200 { break }
    }
    return words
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
    let words = contextWords(o.contextFile)
    if !words.isEmpty {
        let context = AnalysisContext()
        context.contextualStrings[.general] = words
        do { try await analyzer.setContext(context) } catch {}   // only a hint: without it the words are as before
    }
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
                    if state.dropped(start: piece.1) {             // part of a sentence ShellBot threw away
                        state.discardFinal(end: piece.2)
                        continue
                    }
                    emit(["f": text, "s": piece.1, "e": piece.2])
                    if let s = state.addFinal(text, end: r.range.end.seconds) { sentence(s, end: r.range.end.seconds) }
                    barShow(state.current())
                } else {
                    state.setVolatile(text, start: r.range.start.seconds)
                    emit(bursts.tag(["v": text]))
                    barShow(state.current())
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
    let heard = Counter()
    if o.controlFd > 2, let control = fdopen(o.controlFd, "r") {
        Thread.detachNewThread {
            var buf = [CChar](repeating: 0, count: 4096)
            while fgets(&buf, Int32(buf.count), control) != nil {
                let line = String(cString: buf).trimmingCharacters(in: .whitespacesAndNewlines)
                if line == "drop" {
                    state.drop(through: Double(heard.value) / 16000)
                    barShow("")
                } else if line.hasPrefix("note ") {
                    barSay(String(line.dropFirst(5)))
                }
            }
        }
    }
    var carry = Data()
    var samples: Int64 = 0
    var spoke = false
    var lastSpeech: Int64 = 0
    var level = Level(quietDB: o.quietDB)

    func feed(_ data: Data) {
        autoreleasepool { feedChunk(data) }   // hours of listening: the audio objects are released chunk by chunk
    }

    func feedChunk(_ data: Data) {
        carry.append(data)
        let n = carry.count / 2
        guard n > 0 else { return }
        guard let buf = AVAudioPCMBuffer(pcmFormat: src, frameCapacity: AVAudioFrameCount(n)) else { return }
        buf.frameLength = AVAudioFrameCount(n)
        var sum = 0.0
        var inFrame = 0
        let frame = 320                       // 20 ms
        carry.withUnsafeBytes { raw in
            let p = raw.bindMemory(to: Int16.self)
            let dst = buf.int16ChannelData![0]
            for i in 0..<n {
                let s = Int16(littleEndian: p[i])
                dst[i] = s
                sum += Double(s) * Double(s)
                inFrame += 1
                if inFrame == frame {
                    let loud = level.isSpeech((sum / Double(frame)).squareRoot())
                    bursts.add(speech: loud)
                    if loud {
                        spoke = true
                        lastSpeech = samples + Int64(i) + 1
                    }
                    sum = 0; inFrame = 0
                }
            }
        }
        carry.removeFirst(n * 2)
        samples += Int64(n)
        heard.value = samples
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
        // --gap: speech, then a pause (or words and 2 s without anything new from Apple): finish what was said and
        // hand it over as one sentence
        let paused = spoke && Double(samples - lastSpeech) / 16000 >= o.gap
        if o.gap > 0, paused || state.stalled(2.0) {
            spoke = false
            let through = Double(samples) / 16000
            let upTo = CMTime(value: samples, timescale: 16000)
            let (now, id) = state.requestCut(through: paused ? Double(lastSpeech) / 16000 : through)
            if let now = now { sentence(now, end: through) }
            Task { try? await analyzer.finalize(through: upTo) }   // not awaited: a stuck one must not stop the listening
            Task {
                try? await Task.sleep(nanoseconds: 2_500_000_000)
                if let late = state.expireCut(id) { sentence(late, end: through) }
                barShow(state.current())
            }
            barShow(state.current())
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
    FileHandle.standardError.write(("usage: sf-speech (--file <pcm> | --stdin) [--locale zh-TW] [--gap 0.8] [--quiet-db -50] "
                                    + "[--bar <idle words>] [--control-fd N] [--context-file <path>]\n").data(using: .utf8)!)
    exit(64)
}
if #available(macOS 26.0, *), let idle = opts.bar {
    // the bar needs AppKit's main loop: the work runs in a task, the main thread runs the app (never the active one)
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)
    bar = Bar(idle: idle)
    Task {
        let code = await run(opts)
        exit(code)
    }
    app.run()
} else if #available(macOS 26.0, *) {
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
