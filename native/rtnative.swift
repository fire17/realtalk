// rtnative — realtalk's hands on the Mac. One JSON command per stdin line, one JSON reply per stdout line.
//
// Draws click-through elements over everything (emoji, text, glow, click markers), types at the caret,
// clicks, and answers permission questions. It has no network, no shell, and no file access.
// When stdin closes it leaves as soon as the last timed element has faded.
import AppKit
import ApplicationServices
import Carbon.HIToolbox
import CoreAudio
import CoreGraphics

setvbuf(stdout, nil, _IONBF, 0)

struct Refusal: Error { let why: String; let code: String }

func num(_ o: [String: Any], _ k: String) -> Double? { (o[k] as? NSNumber)?.doubleValue }
func str(_ o: [String: Any], _ k: String) -> String? { o[k] as? String }

final class Element {
    let id: String, name: String, window: NSWindow
    var hidden = false, leaving = false, waiting = false, ends = Date()
    init(id: String, name: String, window: NSWindow) { self.id = id; self.name = name; self.window = window }
}

final class Overlay {
    var elements: [String: Element] = [:]
    var next = 1
    var draining = false
    var light: Element?
    var cards: [String: Element] = [:]

    var screen: NSRect { (NSScreen.screens.first ?? NSScreen.main!).frame }

    func makeWindow(_ x: Double, _ y: Double, _ w: Double, _ h: Double) -> NSWindow {
        // callers speak top-left coordinates, AppKit speaks bottom-left
        let r = NSRect(x: x, y: screen.height - y - h, width: w, height: h)
        let win = NSWindow(contentRect: r, styleMask: .borderless, backing: .buffered, defer: false)
        win.isOpaque = false
        win.backgroundColor = .clear
        win.hasShadow = false
        win.ignoresMouseEvents = true
        win.isReleasedWhenClosed = false
        win.level = .screenSaver
        win.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        win.contentView?.wantsLayer = true
        return win
    }

    func add(_ name: String, _ win: NSWindow, secs: Double) -> Element {
        let e = Element(id: "el\(next)", name: name, window: win)
        next += 1
        elements[e.id] = e
        win.orderFrontRegardless()
        if secs > 0 {
            DispatchQueue.main.asyncAfter(deadline: .now() + max(0.05, secs - 0.28)) { [weak self] in self?.close(e.id) }
        }
        return e
    }

    func close(_ id: String) {
        guard let e = elements[id] else { return }
        NSAnimationContext.runAnimationGroup({ c in c.duration = 0.26; e.window.animator().alphaValue = 0 }, completionHandler: {
            e.window.orderOut(nil)
            self.elements[id] = nil
            self.leaveIfDone()
        })
    }

    func leaveIfDone() { if draining && elements.isEmpty { exit(0) } }

    func frame(_ e: Element) -> [String: Any] {
        let f = e.window.frame
        return ["id": e.id, "el": e.id, "name": e.name, "x": Int(f.minX), "y": Int(screen.height - f.maxY), "w": Int(f.width),
                "h": Int(f.height), "visible": e.window.isVisible && !e.hidden, "opacity": Double(e.window.alphaValue)]
    }

    func pop(_ o: [String: Any]) -> Element {
        let size = num(o, "size") ?? 74
        let secs = num(o, "secs") ?? 1.2
        let field = NSTextField(labelWithString: str(o, "text") ?? "✨")
        field.font = .systemFont(ofSize: size)
        field.sizeToFit()
        let w = field.frame.width + size * 0.7, h = field.frame.height + size * 0.7
        let x = num(o, "x") ?? (screen.width - w - 24), y = num(o, "y") ?? 44
        let win = makeWindow(x, y, w, h)
        field.setFrameOrigin(NSPoint(x: (w - field.frame.width) / 2, y: (h - field.frame.height) / 2))
        win.contentView!.addSubview(field)
        let e = add(str(o, "name") ?? "emoji", win, secs: secs)
        let layer = win.contentView!.layer!
        layer.anchorPoint = CGPoint(x: 0.5, y: 0.5)
        layer.position = CGPoint(x: w / 2, y: h / 2)
        let a = CAKeyframeAnimation(keyPath: "transform.scale")
        a.values = [0.2, 1.25, 1.0]; a.keyTimes = [0, 0.6, 1]; a.duration = 0.42
        a.timingFunctions = [CAMediaTimingFunction(name: .easeOut), CAMediaTimingFunction(name: .easeInEaseOut)]
        layer.add(a, forKey: "pop")
        return e
    }

    func text(_ o: [String: Any]) -> Element {
        let full = str(o, "text") ?? ""
        let typed = (o["typed"] as? Bool) ?? true
        let maxW = screen.width * 0.7
        let style = NSMutableParagraphStyle()
        style.alignment = .center
        let rtl = full.unicodeScalars.contains { $0.value >= 0x590 && $0.value <= 0x5FF }
        style.baseWritingDirection = rtl ? .rightToLeft : .leftToRight
        let attrs: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: 34, weight: .bold),
                                                    .foregroundColor: NSColor.white, .paragraphStyle: style]
        let label = NSTextField(wrappingLabelWithString: "")
        label.attributedStringValue = NSAttributedString(string: full, attributes: attrs)
        let need = label.cell!.cellSize(forBounds: NSRect(x: 0, y: 0, width: maxW - 48, height: 4000))
        let w = ceil(need.width) + 52, h = min(ceil(need.height) + 30, screen.height * 0.7)
        let win = makeWindow((screen.width - w) / 2, num(o, "y") ?? 44, w, h)
        let box = win.contentView!
        box.layer!.backgroundColor = NSColor(calibratedRed: 0.08, green: 0.08, blue: 0.11, alpha: 0.86).cgColor
        box.layer!.cornerRadius = 16
        label.frame = NSRect(x: 26, y: 14, width: w - 52, height: h - 28)
        box.addSubview(label)
        let secs = num(o, "secs") ?? min(14, 4 + (typed ? 0.032 * Double(full.count) : 0))
        let e = add("text", win, secs: secs)
        if typed && full.count > 1 {
            // letters appear in place: the untyped tail is present but transparent, so nothing reflows
            let chars = Array(full)
            var i = 0
            let step = max(1, Int(ceil(Double(chars.count) * 0.032 / 8)))
            Timer.scheduledTimer(withTimeInterval: 0.032, repeats: true) { t in
                i = min(chars.count, i + step)
                let s = NSMutableAttributedString(string: full, attributes: attrs)
                let done = String(chars[0..<i]).utf16.count
                s.addAttribute(.foregroundColor, value: NSColor.clear, range: NSRange(location: done, length: full.utf16.count - done))
                label.attributedStringValue = s
                if i >= chars.count { t.invalidate() }
            }
        }
        return e
    }

    func glow(_ o: [String: Any]) {
        let secs = num(o, "secs") ?? 1.3
        let violet = NSColor(calibratedRed: 0.59, green: 0.49, blue: 1.0, alpha: 1)
        for side in ["left", "right"] {
            let w = 46.0
            let win = makeWindow(side == "left" ? 0 : screen.width - w, 0, w, screen.height)
            for (i, inset) in [0.0, 6.0, 12.0].enumerated() {
                let g = CAGradientLayer()
                g.frame = CGRect(x: side == "left" ? inset : 0, y: 0, width: w - inset, height: screen.height)
                g.colors = [violet.withAlphaComponent(0.62).cgColor, violet.withAlphaComponent(0.22).cgColor, violet.withAlphaComponent(0).cgColor]
                g.locations = [0, 0.38, 1]
                g.startPoint = CGPoint(x: side == "left" ? 0 : 1, y: 0.5)
                g.endPoint = CGPoint(x: side == "left" ? 1 : 0, y: 0.5)
                g.opacity = 0.35
                win.contentView!.layer!.addSublayer(g)
                let a = CAKeyframeAnimation(keyPath: "opacity")
                a.values = [0.35, 0.95, 0.35]; a.keyTimes = [0, 0.12, 1]; a.duration = 1.1
                a.beginTime = CACurrentMediaTime() + Double(i) * 0.1
                g.add(a, forKey: "wave")
            }
            _ = add("glow-\(side)", win, secs: secs)
        }
    }
}

// MARK: reading, so that it can be seen

/// The look of something being read: a border of light that turns, a soft beam that goes down the page, and a few sparks in it.
func readingLight(_ w: Double, _ h: Double, radius: Double, strong: Double = 1) -> CALayer {
    let violet = NSColor(calibratedRed: 0.56, green: 0.42, blue: 1.0, alpha: 1), sky = NSColor(calibratedRed: 0.35, green: 0.83, blue: 1.0, alpha: 1)
    let rose = NSColor(calibratedRed: 1.0, green: 0.48, blue: 0.80, alpha: 1), gold = NSColor(calibratedRed: 1.0, green: 0.86, blue: 0.55, alpha: 1)
    let all = CALayer()
    all.frame = CGRect(x: 0, y: 0, width: w, height: h)
    all.masksToBounds = true
    all.cornerRadius = radius
    for (width, alpha) in [(34.0, 0.05), (26.0, 0.07), (19.0, 0.09), (13.0, 0.13), (8.0, 0.22), (4.6, 0.42), (2.4, 1.0)] {
        let ring = CALayer(); ring.frame = all.bounds
        let line = CAShapeLayer()
        line.path = CGPath(roundedRect: all.bounds.insetBy(dx: 1.5, dy: 1.5), cornerWidth: radius, cornerHeight: radius, transform: nil)
        line.fillColor = nil; line.strokeColor = NSColor.black.cgColor; line.lineWidth = width * strong
        ring.mask = line
        ring.opacity = Float(alpha)
        let side = (w * w + h * h).squareRoot()
        let turn = CAGradientLayer()
        turn.type = .conic
        turn.frame = CGRect(x: (w - side) / 2, y: (h - side) / 2, width: side, height: side)
        turn.startPoint = CGPoint(x: 0.5, y: 0.5); turn.endPoint = CGPoint(x: 0.5, y: 0)
        turn.colors = [violet, sky, violet.withAlphaComponent(0.25), rose, gold, violet].map { $0.cgColor }
        let spin = CABasicAnimation(keyPath: "transform.rotation.z")
        spin.fromValue = 0; spin.toValue = -2 * Double.pi; spin.duration = 4.2; spin.repeatCount = .infinity
        turn.add(spin, forKey: "spin")
        ring.addSublayer(turn)
        all.addSublayer(ring)
    }
    let tall = max(70, h * 0.24)
    let beam = CAGradientLayer()
    beam.frame = CGRect(x: 0, y: h, width: w, height: tall)
    beam.colors = [sky.withAlphaComponent(0.42), sky.withAlphaComponent(0.20), violet.withAlphaComponent(0.13), violet.withAlphaComponent(0)].map { $0.cgColor }
    beam.locations = [0, 0.05, 0.35, 1]
    beam.startPoint = CGPoint(x: 0.5, y: 0); beam.endPoint = CGPoint(x: 0.5, y: 1)        // bright at its lower edge, fading upwards, as it moves down
    let down = CABasicAnimation(keyPath: "position.y")
    down.fromValue = h + tall / 2; down.toValue = -tall / 2; down.duration = min(3.2, 1.5 + h / 900); down.repeatCount = .infinity
    down.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
    beam.add(down, forKey: "down")
    let sparks = CAEmitterLayer()
    sparks.emitterShape = .line
    sparks.emitterPosition = CGPoint(x: w / 2, y: 2); sparks.emitterSize = CGSize(width: w * 0.96, height: 1)
    sparks.renderMode = .oldestLast
    let spark = CAEmitterCell()
    let size = 22.0, image = NSImage(size: NSSize(width: size, height: size), flipped: false) { _ in
        let p = NSBezierPath(), c = size / 2
        for i in 0..<8 { let a = Double(i) * .pi / 4, r = i % 2 == 0 ? c : c * 0.2, q = NSPoint(x: c + r * cos(a), y: c + r * sin(a)); if i == 0 { p.move(to: q) } else { p.line(to: q) } }
        p.close(); NSColor.white.setFill(); p.fill(); return true
    }
    spark.contents = image.cgImage(forProposedRect: nil, context: nil, hints: nil)
    spark.birthRate = Float(min(46, 8 + w / 38)); spark.lifetime = 0.9; spark.lifetimeRange = 0.4
    spark.velocity = 16; spark.velocityRange = 22; spark.emissionRange = .pi * 2
    spark.scale = 0.42; spark.scaleRange = 0.30; spark.scaleSpeed = -0.26; spark.alphaSpeed = -0.95; spark.spin = 1.2; spark.spinRange = 2
    spark.color = NSColor(calibratedRed: 0.52, green: 0.56, blue: 1, alpha: 0.95).cgColor; spark.redRange = 0.5; spark.greenRange = 0.35        // to be seen on white pages too
    sparks.emitterCells = [spark]
    beam.addSublayer(sparks)
    all.addSublayer(beam)
    let begin = CABasicAnimation(keyPath: "opacity"); begin.fromValue = 0; begin.toValue = 1; begin.duration = 0.35
    all.add(begin, forKey: "begin")
    return all
}

/// A small card of the page being read out of sight. A click on it opens that page in the browser.
final class CardView: NSView {
    var url = ""
    let picture = CALayer(), title = NSTextField(labelWithString: ""), light = CALayer()
    override func mouseDown(with e: NSEvent) { if let u = URL(string: url), ["http", "https"].contains(u.scheme ?? "") { NSWorkspace.shared.open(u) } }
    override func resetCursorRects() { addCursorRect(bounds, cursor: .pointingHand) }
    override func acceptsFirstMouse(for e: NSEvent?) -> Bool { true }
}

extension Overlay {
    /// The light over a page or a window, for as long as it is being read. Asking again keeps it there, or moves it.
    func reading(_ o: [String: Any]) -> [String: Any] {
        let x = num(o, "x") ?? 0, y = num(o, "y") ?? 0, w = num(o, "w") ?? 0, h = num(o, "h") ?? 0, secs = num(o, "secs") ?? 1.8
        guard w > 60, h > 60 else { return [:] }
        if let e = light, elements[e.id] != nil, !e.leaving {
            let f = e.window.frame, r = NSRect(x: x, y: screen.height - y - h, width: w, height: h)
            if abs(f.minX - r.minX) < 6, abs(f.minY - r.minY) < 6, abs(f.width - r.width) < 6, abs(f.height - r.height) < 6 { until(e, secs); return frame(e) }
            close(e.id)
        }
        let win = makeWindow(x, y, w, h)
        win.level = .floating
        win.contentView!.layer!.addSublayer(readingLight(w, h, radius: num(o, "radius") ?? 10))
        let e = add("reading", win, secs: 0)
        light = e
        until(e, secs)
        return frame(e)
    }

    func until(_ e: Element, _ secs: Double) {
        e.ends = Date().addingTimeInterval(secs)
        func look() {
            let left = e.ends.timeIntervalSinceNow
            if left <= 0.02 { e.leaving = true; close(e.id) } else { DispatchQueue.main.asyncAfter(deadline: .now() + left) { if !e.leaving { look() } } }
        }
        if !e.waiting { e.waiting = true; look() }
    }

    func card(_ o: [String: Any]) -> [String: Any] {
        let key = str(o, "key") ?? "page"
        if (o["close"] as? Bool) == true { if let e = cards.removeValue(forKey: key) { e.leaving = true; close(e.id) }; return [:] }
        let w = 336.0, picH = 210.0, bar = 34.0
        var e = cards[key]
        if e == nil || elements[e!.id] == nil {
            let slot = Double(cards.count)
            let area = (NSScreen.screens.first ?? NSScreen.main!).visibleFrame
            let panel = NSPanel(contentRect: NSRect(x: num(o, "x") ?? (area.maxX - w - 18), y: area.minY + 18 + slot * (picH + bar + 14), width: w, height: picH + bar), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
            panel.isOpaque = false; panel.backgroundColor = .clear; panel.hasShadow = true; panel.level = .floating; panel.isReleasedWhenClosed = false
            panel.hidesOnDeactivate = false; panel.becomesKeyOnlyIfNeeded = true
            panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
            let v = CardView(frame: NSRect(x: 0, y: 0, width: w, height: picH + bar))
            v.wantsLayer = true
            v.layer!.cornerRadius = 14; v.layer!.masksToBounds = true
            v.layer!.backgroundColor = NSColor(calibratedRed: 0.07, green: 0.07, blue: 0.10, alpha: 0.97).cgColor
            v.picture.frame = CGRect(x: 0, y: 0, width: w, height: picH); v.picture.contentsGravity = .resizeAspectFill; v.picture.masksToBounds = true
            v.picture.backgroundColor = NSColor(calibratedWhite: 0.14, alpha: 1).cgColor
            v.layer!.addSublayer(v.picture)
            v.light.frame = CGRect(x: 0, y: 0, width: w, height: picH); v.light.addSublayer(readingLight(w, picH, radius: 6, strong: 0.7))
            v.layer!.addSublayer(v.light)
            v.title.frame = NSRect(x: 14, y: picH + 7, width: w - 28, height: 19)
            v.title.font = .systemFont(ofSize: 12.5, weight: .medium); v.title.textColor = NSColor(calibratedWhite: 0.93, alpha: 1); v.title.lineBreakMode = .byTruncatingTail
            v.addSubview(v.title)
            panel.contentView = v
            panel.alphaValue = 0
            let made = add("card", panel, secs: 0)
            NSAnimationContext.runAnimationGroup { c in c.duration = 0.3; panel.animator().alphaValue = 1 }
            cards[key] = made; e = made
        }
        let v = e!.window.contentView as! CardView
        if let t = str(o, "title") { v.title.stringValue = t }
        if let u = str(o, "url") { v.url = u }
        if let p = str(o, "image"), let i = NSImage(contentsOfFile: p) {
            let fade = CATransition(); fade.type = .fade; fade.duration = 0.35
            v.picture.add(fade, forKey: "fade")
            v.picture.contents = i.cgImage(forProposedRect: nil, context: nil, hints: nil)
        }
        if let r = o["reading"] as? Bool { v.light.isHidden = !r }
        until(e!, num(o, "secs") ?? 40)
        return frame(e!)
    }
}

// MARK: caret typing

func focusedElement() -> AXUIElement? {
    var ref: CFTypeRef?
    let sys = AXUIElementCreateSystemWide()
    AXUIElementSetMessagingTimeout(sys, 1.0)
    guard AXUIElementCopyAttributeValue(sys, kAXFocusedUIElementAttribute as CFString, &ref) == .success, let r = ref else { return nil }
    return (r as! AXUIElement)
}

func attribute(_ e: AXUIElement, _ name: String) -> CFTypeRef? {
    var ref: CFTypeRef?
    return AXUIElementCopyAttributeValue(e, name as CFString, &ref) == .success ? ref : nil
}

func caretTarget() throws -> [String: Any] {
    if !AXIsProcessTrusted() {
        throw Refusal(why: "Accessibility permission is missing for the terminal app (System Settings → Privacy & Security → Accessibility)", code: "accessibility")
    }
    if IsSecureEventInputEnabled() { throw Refusal(why: "a secure field (like a password box) has the keyboard; nothing can type there", code: "secure") }
    guard let app = NSWorkspace.shared.frontmostApplication else { throw Refusal(why: "no app is in front", code: "nofield") }
    var out: [String: Any] = ["app": app.localizedName ?? "?", "pid": Int(app.processIdentifier), "certain": false]
    guard let e = focusedElement() else { return out }   // Electron and Chrome often hide their focus: allowed, but reported as uncertain
    let role = attribute(e, kAXRoleAttribute) as? String ?? ""
    let sub = attribute(e, kAXSubroleAttribute) as? String ?? ""
    out["role"] = role
    if sub == "AXSecureTextField" { throw Refusal(why: "that is a password field; typing there is never allowed", code: "secure") }
    var settable = DarwinBoolean(false)
    AXUIElementIsAttributeSettable(e, kAXSelectedTextAttribute as CFString, &settable)
    let texty = ["AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"].contains(role) || settable.boolValue
    if texty { out["certain"] = true; return out }
    if ["AXWebArea", "AXGroup", "AXUnknown", "AXWindow", ""].contains(role) { return out }
    throw Refusal(why: "nothing that takes text is focused in \(app.localizedName ?? "the front app"); click where the text should go", code: "nofield")
}

func typeText(_ text: String) throws -> [String: Any] {
    var target = try caretTarget()
    let pid = target["pid"] as! Int
    let source = CGEventSource(stateID: .privateState)
    func press(_ units: [UniChar], key: CGKeyCode = 0, flags: CGEventFlags = []) {
        for down in [true, false] {
            guard let ev = CGEvent(keyboardEventSource: source, virtualKey: key, keyDown: down) else { continue }
            ev.flags = flags
            if !units.isEmpty { ev.keyboardSetUnicodeString(stringLength: units.count, unicodeString: units) }
            ev.post(tap: .cghidEventTap)
        }
        usleep(9000)
    }
    var batch: [UniChar] = []
    func flush() { if !batch.isEmpty { press(batch); batch = [] } }
    var sent = 0
    for ch in text {
        if sent % 12 == 0, NSWorkspace.shared.frontmostApplication.map({ Int($0.processIdentifier) }) != pid {
            throw Refusal(why: "the front app changed while typing, so it stopped after \(sent) characters", code: "detached")
        }
        if ch == "\n" { flush(); press([], key: 0x24, flags: .maskShift) }   // shift-return: a new line, never "send"
        else {
            let u = Array(String(ch).utf16)
            if batch.count + u.count > 16 { flush() }
            batch += u
        }
        sent += 1
    }
    flush()
    usleep(120_000)
    target["typed"] = text.count
    if let e = focusedElement(), let value = attribute(e, kAXValueAttribute) as? String {
        target["verified"] = value.contains(text.trimmingCharacters(in: .whitespacesAndNewlines))
    }
    return target
}

// MARK: commands

let overlay = Overlay()

func click(_ o: [String: Any]) throws {
    guard AXIsProcessTrusted() else {
        throw Refusal(why: "Accessibility permission is missing for the terminal app (System Settings → Privacy & Security → Accessibility)", code: "accessibility")
    }
    guard let x = num(o, "x"), let y = num(o, "y"), x >= 0, y >= 0, x < overlay.screen.width, y < overlay.screen.height else {
        throw Refusal(why: "that point is outside the main display", code: "bounds")
    }
    let right = (o["right"] as? Bool) ?? false
    let p = CGPoint(x: x, y: y), b: CGMouseButton = right ? .right : .left
    for t in [CGEventType.mouseMoved, right ? .rightMouseDown : .leftMouseDown, right ? .rightMouseUp : .leftMouseUp] {
        CGEvent(mouseEventSource: nil, mouseType: t, mouseCursorPosition: p, mouseButton: b)?.post(tap: .cghidEventTap)
        usleep(35_000)
    }
}

func element(_ o: [String: Any]) throws -> Element {
    guard let id = str(o, "el"), let e = overlay.elements[id] else { throw Refusal(why: "no element \(str(o, "el") ?? "?")", code: "missing") }
    return e
}

/// The programs whose sound comes out of this Mac now. Only who, never what: that needs no permission.
func whoPlays() -> [[String: Any]] {
    guard #available(macOS 14.2, *) else { return [] }
    func at(_ s: AudioObjectPropertySelector) -> AudioObjectPropertyAddress { AudioObjectPropertyAddress(mSelector: s, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain) }
    let system = AudioObjectID(kAudioObjectSystemObject)
    var list = at(kAudioHardwarePropertyProcessObjectList), size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(system, &list, 0, nil, &size) == 0, size > 0 else { return [] }
    var ids = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
    guard AudioObjectGetPropertyData(system, &list, 0, nil, &size, &ids) == 0 else { return [] }
    return ids.compactMap { id in
        var on: UInt32 = 0, pid: pid_t = 0, n = UInt32(4)
        var a = at(kAudioProcessPropertyIsRunningOutput)
        guard AudioObjectGetPropertyData(id, &a, 0, nil, &n, &on) == 0, on != 0 else { return nil }
        a = at(kAudioProcessPropertyPID); n = 4
        AudioObjectGetPropertyData(id, &a, 0, nil, &n, &pid)
        var bundle: Unmanaged<CFString>?
        a = at(kAudioProcessPropertyBundleID); n = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        AudioObjectGetPropertyData(id, &a, 0, nil, &n, &bundle)
        return ["pid": Int(pid), "bundle": bundle?.takeRetainedValue() as String? ?? ""]
    }
}

func handle(_ o: [String: Any]) throws -> [String: Any] {
    switch str(o, "op") ?? "" {
    case "ping": return [:]
    case "version": return ["shot": true, "reading": true]
    case "bounds": return ["w": Int(overlay.screen.width), "h": Int(overlay.screen.height)]
    case "pop": return overlay.frame(overlay.pop(o))
    case "text": return overlay.frame(overlay.text(o))
    case "glow": overlay.glow(o); return [:]
    case "reading": return overlay.reading(o)
    case "card": return overlay.card(o)
    case "shot":          // how one of our own elements looks, for the tests: they draw it beside the screen
        let e = try element(o)
        guard let file = str(o, "file"), let image = CGWindowListCreateImage(.null, .optionIncludingWindow, CGWindowID(e.window.windowNumber), [.boundsIgnoreFraming]),
              let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]) else { throw Refusal(why: "it cannot be seen", code: "missing") }
        try png.write(to: URL(fileURLWithPath: file)); return ["w": image.width, "h": image.height]
    case "list": return ["elements": overlay.elements.values.sorted { $0.id.count == $1.id.count ? $0.id < $1.id : $0.id.count < $1.id.count }.map(overlay.frame)]
    case "clear": let n = overlay.elements.count; overlay.elements.keys.forEach(overlay.close); return ["closed": n]
    case "opacity": let e = try element(o); e.window.alphaValue = CGFloat(num(o, "value") ?? 1); return overlay.frame(e)
    case "hide": let e = try element(o); e.hidden = true; e.window.orderOut(nil); return overlay.frame(e)
    case "show": let e = try element(o); e.hidden = false; e.window.orderFrontRegardless(); return overlay.frame(e)
    case "move":
        let e = try element(o)
        let f = e.window.frame
        e.window.setFrameOrigin(NSPoint(x: num(o, "x") ?? Double(f.minX), y: Double(overlay.screen.height) - (num(o, "y") ?? 0) - Double(f.height)))
        return overlay.frame(e)
    case "click": try click(o); return [:]
    case "perms": return ["accessibility": AXIsProcessTrusted(), "screen": CGPreflightScreenCaptureAccess()]
    case "ask_perms":
        if str(o, "what") == "screen" { return ["granted": CGRequestScreenCaptureAccess()] }
        return ["granted": AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)]
    case "apps":
        let apps = NSWorkspace.shared.runningApplications.filter { $0.activationPolicy == .regular }
        return ["apps": apps.map { ["name": appName($0), "path": $0.bundleURL?.path ?? "", "hidden": $0.isHidden, "front": $0.isActive] as [String: Any] }]
    case "playing": return ["apps": whoPlays()]
    case "clipboard":
        let pb = NSPasteboard.general
        let types = (pb.types ?? []).map(\.rawValue)
        // password managers mark what must never be recorded
        let secret = types.contains { $0.hasPrefix("org.nspasteboard.") }
        var r: [String: Any] = ["change": pb.changeCount, "secret": secret, "image": pb.canReadObject(forClasses: [NSImage.self]) && pb.string(forType: .string) == nil]
        if !secret { r["text"] = pb.string(forType: .string) ?? "" }
        return r
    case "clipboard_image":
        guard let img = NSImage(pasteboard: .general), let tiff = img.tiffRepresentation,
              let png = NSBitmapImageRep(data: tiff)?.representation(using: .png, properties: [:]) else { throw Refusal(why: "no image on the clipboard", code: "missing") }
        return ["png": png.base64EncodedString()]
    default: throw Refusal(why: "unknown op", code: "usage")
    }
}

let printing = NSLock()
func reply(_ o: [String: Any]) {
    printing.lock(); defer { printing.unlock() }
    if let d = try? JSONSerialization.data(withJSONObject: o), let s = String(data: d, encoding: .utf8) { print(s) }
}

// Reading and driving other apps can take seconds, so it has its own thread and the overlay stays smooth.
let reader = ScreenReader()
final class Worker {
    private var jobs: [() -> Void] = []
    private let gate = NSCondition()
    init() {
        let t = Thread { [unowned self] in
            while true {
                self.gate.lock()
                while self.jobs.isEmpty { self.gate.wait() }
                let job = self.jobs.removeFirst()
                self.gate.unlock()
                autoreleasepool { job() }
            }
        }
        t.stackSize = 64 << 20          // web pages nest very deep
        t.start()
    }
    func add(_ job: @escaping () -> Void) { gate.lock(); jobs.append(job); gate.signal(); gate.unlock() }
}
let slow = Worker()
let slowOps: [String: ([String: Any]) throws -> [String: Any]] = [
    "look": reader.look, "front": reader.front, "press": reader.press, "type_in": reader.typeIn, "keys": reader.keys, "scroll": reader.scroll, "point": { try reader.point($0) }, "drag": reader.drag, "select": reader.select, "selection": reader.selection, "read": reader.read, "set": reader.set, "window": reader.window, "menu": reader.menu,
    "type": { try typeText(str($0, "text") ?? "") }, "caret": { _ in try caretTarget() }]

func answer(_ o: [String: Any], _ work: ([String: Any]) throws -> [String: Any]) {
    var out: [String: Any]
    do { out = try work(o); out["ok"] = true }
    catch let r as Refusal { out = ["ok": false, "error": r.why, "code": r.code] }
    catch { out = ["ok": false, "error": "\(error)", "code": "error"] }
    out["id"] = o["id"] ?? 0
    reply(out)
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
signal(SIGPIPE, SIG_IGN)
signal(SIGINT, SIG_IGN)   // ctrl-c in the terminal belongs to realtalk, which closes our stdin

Thread.detachNewThread {
    while let line = readLine() {
        guard let d = line.data(using: .utf8), let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { continue }
        if let work = slowOps[str(o, "op") ?? ""] { slow.add { answer(o, work) } }
        else { DispatchQueue.main.async { answer(o, handle) } }
    }
    slow.add { DispatchQueue.main.async { overlay.draining = true; overlay.leaveIfDone() } }      // after everything already asked
}
app.run()
