// Main executable of "Translate Monitor.app".
//
// macOS grants Screen Recording per app. A shell-script launcher that execs Homebrew's Python
// gives the system nothing stable to attach that permission to, so captures come back as the
// bare wallpaper. This signed binary owns the permission (asks for it on first run) and starts
// Python as its child process, which inherits it.
import CoreGraphics
import Foundation

let info = Bundle.main.infoDictionary ?? [:]
guard let dir = info["TMProjectDir"] as? String else {
    FileHandle.standardError.write("TMProjectDir missing in Info.plist\n".data(using: .utf8)!)
    exit(1)
}

if !CGPreflightScreenCaptureAccess() {
    // Shows the system prompt and adds "Translate Monitor" to
    // System Settings > Privacy & Security > Screen & System Audio Recording.
    _ = CGRequestScreenCaptureAccess()
}

let logDir = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs")
try? FileManager.default.createDirectory(at: logDir, withIntermediateDirectories: true)
let logURL = logDir.appendingPathComponent("TranslateMonitor.log")
if !FileManager.default.fileExists(atPath: logURL.path) {
    FileManager.default.createFile(atPath: logURL.path, contents: nil)
}
let log = try? FileHandle(forWritingTo: logURL)
log?.seekToEndOfFile()

let p = Process()
p.executableURL = URL(fileURLWithPath: "/bin/zsh")
// login shell so an API key exported in the user's login profile is visible
p.arguments = ["-l", "-c", "exec \"$0\"/.venv/bin/python \"$0\"/desktop.py", dir]
p.environment = ProcessInfo.processInfo.environment.merging(["TM_APP": Bundle.main.bundlePath]) { $1 }
if let log = log {
    p.standardOutput = log
    p.standardError = log
}
do {
    try p.run()
} catch {
    log?.write("launch failed: \(error)\n".data(using: .utf8)!)
    exit(1)
}
p.waitUntilExit()
exit(p.terminationStatus)
