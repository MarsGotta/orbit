// Consented acceptance input, scoped to the exact Orbit Pruebas process.
// Built as «Orbit Pruebas Teclas.app» (build-fixture-apps.sh) and launched with
// `open`, so the Accessibility permission the owner grants is this app's own,
// never the SSH session's. Its answer goes to the file after `--result`.
import AppKit
import ApplicationServices
import Foundation

var args = CommandLine.arguments
var resultPath: String?
if let flag = args.firstIndex(of: "--result"), flag + 1 < args.count {
    resultPath = args[flag + 1]
    args.removeSubrange(flag...(flag + 1))
}
func answer(_ text: String, code: Int32) -> Never {
    if let resultPath {
        try? Data((text + "\n").utf8).write(to: URL(fileURLWithPath: resultPath), options: .atomic)
    } else if code == 0 {
        print(text)
    } else {
        FileHandle.standardError.write(Data((text + "\n").utf8))
    }
    exit(code)
}
func fail(_ text: String) -> Never {
    answer("{\"failure\":\(String(reflecting: text))}", code: 1)
}
// «trust» asks macOS once, with its own prompt, and says whether it is granted.
if args.count == 2, args[1] == "trust" {
    let options = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
    answer("{\"trusted\":\(AXIsProcessTrustedWithOptions(options))}", code: 0)
}
// The app, or its helper OrbitNative, which shows the folder panel (check 27):
// either by the bundle macOS gives it or by an executable inside Orbit Pruebas.
guard args.count >= 3, let pid = Int32(args[1]),
      let app = NSRunningApplication(processIdentifier: pid),
      app.bundleIdentifier == "app.orbit.companion.pruebas"
        || app.executableURL?.path.contains("/Orbit Pruebas.app/Contents/MacOS/") == true else {
    fail("expected Orbit Pruebas PID and action")
}
let action = args[2]
if action == "dock" {
    guard let dock = NSRunningApplication.runningApplications(withBundleIdentifier: "com.apple.dock").first else {
        fail("Dock is not running")
    }
    func children(_ element: AXUIElement) -> [AXUIElement] {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, kAXChildrenAttribute as CFString, &value) == .success else { return [] }
        return value as? [AXUIElement] ?? []
    }
    let root = AXUIElementCreateApplication(dock.processIdentifier)
    let tiles = children(root).flatMap { children($0) }
    let matches = tiles.filter { tile in
        var value: CFTypeRef?
        AXUIElementCopyAttributeValue(tile, "AXURL" as CFString, &value)
        return (value as? URL)?.standardizedFileURL == app.bundleURL?.standardizedFileURL
    }
    guard matches.count == 1,
          AXUIElementPerformAction(matches[0], kAXPressAction as CFString) == .success else {
        fail("Dock must contain exactly one Orbit Pruebas tile; could not press it")
    }
} else {
    // The source first: it connects this process to the window server, and
    // whatever that changes at the front shows up in the check below. One
    // run-loop turn at least, so the frontmost app is not a stale answer.
    let source = CGEventSource(stateID: .hidSystemState)
    let deadline = Date().addingTimeInterval(2)
    repeat {
        RunLoop.current.run(until: Date().addingTimeInterval(0.05))
    } while NSWorkspace.shared.frontmostApplication?.processIdentifier != pid && Date() < deadline
    let front = NSWorkspace.shared.frontmostApplication?.processIdentifier == pid
    // «focus» posts nothing: the role of the focused element, so a key waits for
    // the field it is meant for (the panel's «Go to folder»). Roles only.
    if action == "focus" {
        let target = AXUIElementCreateApplication(pid)
        var element: CFTypeRef?
        var role: CFTypeRef?
        var kind: CFTypeRef?
        if AXUIElementCopyAttributeValue(target, kAXFocusedUIElementAttribute as CFString, &element) == .success,
           let element, CFGetTypeID(element) == AXUIElementGetTypeID() {
            AXUIElementCopyAttributeValue(element as! AXUIElement, kAXRoleAttribute as CFString, &role)
            AXUIElementCopyAttributeValue(element as! AXUIElement, kAXSubroleAttribute as CFString, &kind)
        }
        let focused = String(reflecting: (role as? String) ?? "none")
        let subrole = String(reflecting: (kind as? String) ?? "none")
        answer("{\"front\":\(front),\"focused\":\(focused),\"subrole\":\(subrole)}", code: 0)
    }
    guard front else {
        fail("Orbit Pruebas is not frontmost; no key posted")
    }
    guard CGPreflightPostEventAccess() else { fail("posting keys requires the system Accessibility permission") }
    let keys: [String: (CGKeyCode, CGEventFlags)] = [
        "privacy": (53, [.maskControl, .maskAlternate]),
        "close": (13, .maskCommand), "quit": (12, .maskCommand),
        "undo": (6, .maskCommand), "redo": (6, [.maskCommand, .maskShift]),
        "copy": (8, .maskCommand), "paste": (9, .maskCommand),
        "select-all": (0, .maskCommand), "end": (124, .maskCommand),
        // The folder panel's «Go to folder» (check 27), and Return and Escape.
        "goto": (5, [.maskCommand, .maskShift]), "return": (36, []), "escape": (53, []),
    ]
    let key: CGKeyCode
    let flags: CGEventFlags
    if action == "text" { key = 0; flags = [] }
    else if let binding = keys[action] { (key, flags) = binding }
    else { fail("unsupported key action") }
    guard let down = CGEvent(keyboardEventSource: source, virtualKey: key, keyDown: true),
          let up = CGEvent(keyboardEventSource: source, virtualKey: key, keyDown: false) else {
        fail("could not create keyboard events")
    }
    down.flags = flags
    up.flags = flags
    if action == "text" {
        guard args.count == 4 else { fail("text action requires text") }
        let units = Array(args[3].utf16)
        down.keyboardSetUnicodeString(stringLength: units.count, unicodeString: units)
        up.keyboardSetUnicodeString(stringLength: units.count, unicodeString: units)
    }
    // Which kind of Orbit Pruebas window has focus, and whether it is still in
    // front just after: a key that changes nothing can then be told apart from
    // one that landed elsewhere. Roles only, never a title.
    let target = AXUIElementCreateApplication(pid)
    var focused: CFTypeRef?
    var subrole: CFTypeRef?
    if AXUIElementCopyAttributeValue(target, kAXFocusedWindowAttribute as CFString, &focused) == .success,
       let focused, CFGetTypeID(focused) == AXUIElementGetTypeID() {
        AXUIElementCopyAttributeValue(focused as! AXUIElement, kAXSubroleAttribute as CFString, &subrole)
    }
    down.post(tap: .cghidEventTap)
    up.post(tap: .cghidEventTap)
    RunLoop.current.run(until: Date().addingTimeInterval(0.05))
    let window = (subrole as? String) ?? "none"
    let frontAfter = NSWorkspace.shared.frontmostApplication?.processIdentifier == pid
    answer("{\"posted\":true,\"window\":\(String(reflecting: window)),\"front_after\":\(frontAfter)}", code: 0)
}
answer("{\"posted\":true}", code: 0)
