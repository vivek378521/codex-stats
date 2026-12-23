// Run with swift scripts/menu.swift /absolute/path/to/codex-stats
import AppKit

guard CommandLine.arguments.count == 2,
      FileManager.default.isExecutableFile(atPath: CommandLine.arguments[1]) else {
    fatalError("Pass the path to the installed codex-stats executable")
}
let executable = URL(fileURLWithPath: CommandLine.arguments[1])
let app = NSApplication.shared
app.setActivationPolicy(.accessory)

struct Usage: Decodable {
    let price: String
    let active, waiting, tokens, sessions: Int
    let projects: [String]
}

final class Companion: NSObject {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    var loading = false

    override init() {
        super.init()
        item.button?.title = "Agent usage…"
        item.button?.toolTip = "Estimated spend for sessions started today"
        updateMenu(nil)
        Timer.scheduledTimer(timeInterval: 60, target: self, selector: #selector(refresh),
                             userInfo: nil, repeats: true)
        refresh()
    }

    func updateMenu(_ usage: Usage?) {
        let menu = NSMenu()
        if let usage = usage {
            let requests = usage.waiting > 0 ? " · \(usage.waiting) awaiting input" : ""
            item.button?.title = "\(usage.active) working" + requests
            let tokens = NumberFormatter.localizedString(from: NSNumber(value: usage.tokens), number: .decimal)
            let lines = ["Today · \(usage.price) estimated", "\(tokens) tokens · \(usage.sessions) sessions"]
            for line in lines + usage.projects {
                menu.addItem(withTitle: line, action: nil, keyEquivalent: "")
            }
            menu.addItem(.separator())
        }
        for (title, action) in [("Open dashboard", #selector(openDashboard)),
                                ("Open agents", #selector(openCanvas)), ("New agent…", #selector(newAgent)),
                                ("Refresh", #selector(refresh)), ("Quit", #selector(quit))] {
            menu.addItem(withTitle: title, action: action, keyEquivalent: "").target = self
        }
        item.menu = menu
    }

    @objc func refresh() {
        guard !loading else { return }
        loading = true
        let task = Process()
        let output = Pipe()
        task.executableURL = executable
        task.arguments = ["--menu-json"]
        task.standardOutput = output
        task.terminationHandler = { process in
            let bytes = output.fileHandleForReading.readDataToEndOfFile()
            let usage = try? JSONDecoder().decode(Usage.self, from: bytes)
            DispatchQueue.main.async {
                self.updateMenu(usage)
                if usage == nil { self.item.button?.title = "Usage unavailable" }
                self.loading = false
            }
        }
        do { try task.run() } catch {
            loading = false
            item.button?.title = "Usage unavailable"
        }
    }

    @objc func openDashboard() { open([]) }
    @objc func newAgent() { open(["--new-agent"]) }
    @objc func openCanvas() { open(["--live"]) }
    func open(_ arguments: [String]) {
        let task = Process()
        task.executableURL = executable
        task.arguments = arguments
        do { try task.run() } catch { item.button?.title = "Cannot open Canvas" }
    }
    @objc func quit() { app.terminate(nil) }
}
let companion = Companion()
app.run()
