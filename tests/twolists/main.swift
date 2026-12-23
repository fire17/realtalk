// A window with two lists side by side, to test scrolling one and not the other. It never takes the keyboard, and closes by itself.
import AppKit
final class Rows: NSObject, NSTableViewDataSource, NSTableViewDelegate {
    let kind: String; init(_ k: String) { kind = k }
    func numberOfRows(in t: NSTableView) -> Int { 200 }
    func tableView(_ t: NSTableView, viewFor c: NSTableColumn?, row: Int) -> NSView? { NSTextField(labelWithString: "\(kind) \(row + 1)") }
}
let app = NSApplication.shared; app.setActivationPolicy(.regular)
let area = NSScreen.main!.visibleFrame
let w = NSWindow(contentRect: NSRect(x: area.maxX - 520, y: area.minY + 10, width: 500, height: 320), styleMask: [.titled], backing: .buffered, defer: false)
w.title = "Two lists"; w.level = .floating
var keep: [Rows] = []
for (i, k) in ["Contact", "Message"].enumerated() {
    let r = Rows(k); keep.append(r)
    let t = NSTableView(); t.addTableColumn(NSTableColumn(identifier: .init("a"))); t.headerView = nil; t.dataSource = r; t.delegate = r
    let s = NSScrollView(frame: NSRect(x: i * 180, y: 0, width: i == 0 ? 180 : 320, height: 320)); s.documentView = t; s.hasVerticalScroller = true
    s.setAccessibilityLabel(k + "s"); w.contentView!.addSubview(s)
}
w.orderFrontRegardless()
DispatchQueue.main.asyncAfter(deadline: .now() + 25) { exit(0) }
app.run()
