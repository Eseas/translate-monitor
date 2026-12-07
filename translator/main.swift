// On-device Japanese -> Korean translation helper using Apple's Translation framework.
//
// Protocol (JSON lines):
//   stdin:  {"id": 1, "text": "日本語"}
//   stdout: {"id": 1, "text": "한국어"}   or   {"id": 1, "error": "..."}
//   stdout at start: {"status": "ready"} | {"status": "downloading"} | {"status": "unsupported"}
//
// On macOS 15 a TranslationSession is only available through SwiftUI's .translationTask,
// so this runs as a tiny accessory app hosting an (almost) invisible view.
import AppKit
import Foundation
import SwiftUI
import Translation

let source = Locale.Language(identifier: "ja")
let target = Locale.Language(identifier: "ko")

final class Output: @unchecked Sendable {
    private let lock = NSLock()
    func send(_ obj: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: obj),
              let line = String(data: data, encoding: .utf8) else { return }
        lock.lock(); defer { lock.unlock() }
        FileHandle.standardOutput.write((line + "\n").data(using: .utf8)!)
    }
}
let out = Output()

struct Job: Sendable { let id: Int; let text: String }

// stdin -> AsyncStream of jobs; exit when the parent closes stdin
let (jobs, jobsContinuation) = AsyncStream<Job>.makeStream()
Thread.detachNewThread {
    while let line = readLine(strippingNewline: true) {
        guard let data = line.data(using: .utf8),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let id = obj["id"] as? Int, let text = obj["text"] as? String else { continue }
        jobsContinuation.yield(Job(id: id, text: text))
    }
    exit(0)
}

struct TranslatorView: View {
    @State private var config = TranslationSession.Configuration(source: source, target: target)
    var body: some View {
        Text("일본어 → 한국어 번역 모델 준비 중…").padding()
            .translationTask(config) { session in
                do {
                    try await session.prepareTranslation()  // prompts to download the model if needed
                } catch {
                    out.send(["status": "error", "error": "\(error)"])
                    return
                }
                out.send(["status": "ready"])
                DispatchQueue.main.async { hideWindow() }
                for await job in jobs {
                    do {
                        let r = try await session.translate(job.text)
                        out.send(["id": job.id, "text": r.targetText])
                    } catch {
                        out.send(["id": job.id, "error": "\(error)"])
                    }
                }
            }
    }
}

var window: NSWindow!

func hideWindow() {
    window.alphaValue = 0
    window.ignoresMouseEvents = true
    window.setFrame(NSRect(x: -10000, y: -10000, width: 1, height: 1), display: false)
}

class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ note: Notification) {
        Task { @MainActor in
            let status = await LanguageAvailability().status(from: source, to: target)
            switch status {
            case .unsupported:
                out.send(["status": "unsupported"]); exit(2)
            case .supported:
                out.send(["status": "downloading"])  // window stays visible for the download prompt
            default:
                break
            }
            window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 360, height: 120),
                              styleMask: [.titled], backing: .buffered, defer: false)
            window.title = "Translate Monitor — 번역 모델"
            window.contentView = NSHostingView(rootView: TranslatorView())
            window.center()
            window.level = .floating
            window.sharingType = .none
            if status == .installed {
                window.alphaValue = 0
                window.ignoresMouseEvents = true
            } else {
                NSApp.activate(ignoringOtherApps: true)
            }
            window.orderFrontRegardless()
        }
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let delegate = AppDelegate()
app.delegate = delegate
app.run()
