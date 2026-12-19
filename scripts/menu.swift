// Run with swift scripts/menu.swift /absolute/path/to/codex-stats
import AppKit

guard CommandLine.arguments.count == 2,
      FileManager.default.isExecutableFile(atPath: CommandLine.arguments[1]) else {
    fatalError("Pass the path to the installed codex-stats executable")
}
let executable = URL(fileURLWithPath: CommandLine.arguments[1])
let app = NSApplication.shared
app.setActivationPolicy(.accessory)

final class Companion: NSObject {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    var loading = false

    override init() {
        super.init()
        item.button?.title = "Agent usage…"
        item.button?.toolTip = "Estimated spend for sessions started today"
        let menu = NSMenu()
        for (title, action) in [("Open Canvas", #selector(openCanvas)),
                                ("Refresh", #selector(refresh)), ("Quit", #selector(quit))] {
            menu.addItem(withTitle: title, action: action, keyEquivalent: "").target = self
        }
        item.menu = menu
        Timer.scheduledTimer(timeInterval: 60, target: self, selector: #selector(refresh),
                             userInfo: nil, repeats: true)
        refresh()
    }

    @objc func refresh() {
        guard !loading else { return }
        loading = true
        let task = Process()
        let output = Pipe()
        task.executableURL = executable
        task.arguments = ["--menu-status"]
        task.standardOutput = output
        task.terminationHandler = { process in
            let bytes = output.fileHandleForReading.readDataToEndOfFile()
            let text = String(decoding: bytes, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
            let title = process.terminationStatus == 0 && !text.isEmpty ? text : "Usage unavailable"
            DispatchQueue.main.async {
                self.item.button?.title = title
                self.loading = false
            }
        }
        do { try task.run() } catch {
            loading = false
            item.button?.title = "Usage unavailable"
        }
    }

    @objc func openCanvas() {
        let task = Process()
        task.executableURL = executable
        task.arguments = ["--live"]
        do { try task.run() } catch { item.button?.title = "Cannot open Canvas" }
    }
    @objc func quit() { app.terminate(nil) }
}
let companion = Companion()
app.run()
