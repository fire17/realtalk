// One small window with a control of each kind, to try every way of acting on it. Closes by itself.
import AppKit
final class D: NSObject { @objc func right(_ s: Any) { status.stringValue = "menu chose " + ((s as? NSMenuItem)?.title ?? "") } }
let app = NSApplication.shared; app.setActivationPolicy(.regular)
let d = D(), area = NSScreen.main!.visibleFrame
let w = NSWindow(contentRect: NSRect(x: area.maxX - 420, y: area.minY + 20, width: 400, height: 260), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
w.title = "Controls"; w.level = .floating
let v = w.contentView!
let status = NSTextField(labelWithString: "nothing yet"); status.frame = NSRect(x: 20, y: 225, width: 360, height: 20)
let name = NSTextField(string: "one two three"); name.frame = NSRect(x: 20, y: 185, width: 360, height: 24); name.setAccessibilityLabel("Name")
let slider = NSSlider(value: 20, minValue: 0, maxValue: 100, target: nil, action: nil); slider.frame = NSRect(x: 20, y: 145, width: 360, height: 24); slider.setAccessibilityLabel("Level")
let check = NSButton(checkboxWithTitle: "Loud", target: nil, action: nil); check.frame = NSRect(x: 20, y: 110, width: 100, height: 24)
let pop = NSPopUpButton(frame: NSRect(x: 140, y: 108, width: 160, height: 28)); pop.addItems(withTitles: ["Red", "Green", "Blue"]); pop.setAccessibilityLabel("Colour")
let spot = NSButton(title: "Spot", target: nil, action: nil); spot.frame = NSRect(x: 20, y: 60, width: 100, height: 30); spot.toolTip = "a tip"
let menu = NSMenu(); for t in ["Copy it", "Move it"] { let i = NSMenuItem(title: t, action: #selector(D.right(_:)), keyEquivalent: ""); i.target = d; menu.addItem(i) }; spot.menu = menu
for x in [status, name, slider, check, pop, spot] as [NSView] { v.addSubview(x) }
w.makeKeyAndOrderFront(nil); app.activate(ignoringOtherApps: true)
DispatchQueue.main.asyncAfter(deadline: .now() + 30) { exit(0) }
app.run()
