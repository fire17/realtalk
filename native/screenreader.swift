// What is on screen, by name. Reads any app through macOS Accessibility, gives each control a number that stays the
// same for as long as the control exists, and acts on it. Every action checks that it is about to hit the right thing.
import AppKit
import ApplicationServices
import Carbon.HIToolbox

/// Some apps, WhatsApp among them, carry invisible direction marks in their own name.
func appName(_ a: NSRunningApplication) -> String {
    String((a.localizedName ?? "?").unicodeScalars.filter { !(0x200E...0x200F).contains($0.value) && !(0x202A...0x202E).contains($0.value) })
}

final class ScreenReader {
    struct Node { var area = 0; var ref = 0; var role = ""; var label = ""; var value = ""; var frame = CGRect.zero; var press = false; var field = false; var focused = false; var selected = false; var enabled = true }
    private var elements: [Int: AXUIElement] = [:]
    private var known: [CFHashCode: [Int]] = [:]
    private var next = 1
    private var awake: Set<pid_t> = []

    static let fields: Set<String> = ["AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"]
    static let controls: Set<String> = ["AXButton", "AXRadioButton", "AXCheckBox", "AXPopUpButton", "AXMenuButton", "AXLink", "AXMenuItem", "AXSlider", "AXTab", "AXDisclosureTriangle", "AXSwitch", "AXIncrementor", "AXCell", "AXRow", "AXHeading"]

    func get(_ e: AXUIElement, _ name: String) -> CFTypeRef? {
        var r: CFTypeRef?
        return AXUIElementCopyAttributeValue(e, name as CFString, &r) == .success ? r : nil
    }
    func text(_ v: Any?) -> String {
        if let s = v as? String { return s.trimmingCharacters(in: .whitespacesAndNewlines) }
        if let a = v as? NSAttributedString { return a.string }
        if let n = v as? NSNumber { return n.stringValue }
        return ""
    }
    func frame(_ e: AXUIElement) -> CGRect {
        var p = CGPoint.zero, s = CGSize.zero
        guard let pv = get(e, kAXPositionAttribute), let sv = get(e, kAXSizeAttribute),
              CFGetTypeID(pv) == AXValueGetTypeID(), CFGetTypeID(sv) == AXValueGetTypeID() else { return .zero }
        AXValueGetValue(pv as! AXValue, .cgPoint, &p); AXValueGetValue(sv as! AXValue, .cgSize, &s)
        return CGRect(origin: p, size: s)
    }
    func actions(_ e: AXUIElement) -> [String] {
        var a: CFArray?
        return AXUIElementCopyActionNames(e, &a) == .success ? (a as? [String] ?? []) : []
    }
    func trusted() throws {
        if !AXIsProcessTrusted() { throw Refusal(why: "Accessibility permission is missing for the terminal app (System Settings → Privacy & Security → Accessibility)", code: "accessibility") }
    }

    func app(_ o: [String: Any]) throws -> NSRunningApplication {
        try trusted()
        if let pid = num(o, "pid"), let a = NSRunningApplication(processIdentifier: pid_t(pid)) { return a }
        if let name = str(o, "app")?.lowercased(), !name.isEmpty {
            let hits = NSWorkspace.shared.runningApplications.filter { $0.activationPolicy == .regular && (appName($0).lowercased() == name || $0.bundleURL?.path.lowercased() == name) }
            guard let a = hits.first else { throw Refusal(why: "\(str(o, "app")!) is not running", code: "missing") }
            return a
        }
        guard let a = NSWorkspace.shared.frontmostApplication else { throw Refusal(why: "no app is in front", code: "missing") }
        return a
    }

    func number(_ e: AXUIElement) -> Int {
        let h = CFHash(e)
        for r in known[h] ?? [] where elements[r].map({ CFEqual($0, e) }) == true { return r }
        let r = next; next += 1
        elements[r] = e; known[h, default: []].append(r)
        if elements.count > 20000 { elements = [r: e]; known = [h: [r]] }
        return r
    }

    /// Words inside a control that has no name of its own, like a chat row.
    func inside(_ e: AXUIElement, _ depth: Int = 0, _ budget: inout Int) -> [String] {
        if depth > 6 || budget <= 0 { return [] }
        var out: [String] = []
        for c in (get(e, kAXChildrenAttribute) as? [AXUIElement]) ?? [] {
            budget -= 1
            if budget <= 0 { break }
            let t = [text(get(c, kAXDescriptionAttribute)), text(get(c, kAXTitleAttribute)), text(get(c, kAXValueAttribute))].first { !$0.isEmpty } ?? ""
            if !t.isEmpty { out.append(t) } else { out += inside(c, depth + 1, &budget) }
        }
        return out
    }

    func look(_ o: [String: Any]) throws -> [String: Any] {
        let a = try app(o)
        let root = AXUIElementCreateApplication(a.processIdentifier)
        AXUIElementSetMessagingTimeout(root, 1.0)
        if !awake.contains(a.processIdentifier) {      // browsers and Electron apps describe themselves only when asked
            awake.insert(a.processIdentifier)
            let asked = AXUIElementSetAttributeValue(root, "AXManualAccessibility" as CFString, kCFBooleanTrue) == .success
            if a.bundleIdentifier?.lowercased().contains("chrom") == true { AXUIElementSetAttributeValue(root, "AXEnhancedUserInterface" as CFString, kCFBooleanTrue); usleep(700_000) }
            else if asked { usleep(500_000) }
        }
        var top: [AXUIElement] = []
        if let w = get(root, kAXFocusedWindowAttribute), CFGetTypeID(w) == AXUIElementGetTypeID() { top = [w as! AXUIElement] }
        else if let ws = get(root, kAXWindowsAttribute) as? [AXUIElement], let w = ws.first { top = [w] }
        // an open menu lives outside the window
        for c in (get(root, kAXChildrenAttribute) as? [AXUIElement]) ?? [] where text(get(c, kAXRoleAttribute)) == "AXMenu" { top.append(c) }
        guard let window = top.first else { return ["app": appName(a), "pid": Int(a.processIdentifier), "front": a.isActive, "window": "", "nodes": []] }
        let focused = get(root, kAXFocusedUIElementAttribute).flatMap { CFGetTypeID($0) == AXUIElementGetTypeID() ? ($0 as! AXUIElement) : nil }
        let entire = (o["all"] as? Bool) == true          // also what is further down on a page
        let began = Date()
        var out: [Node] = [], visited = 0, cut = false
        var areas: [(ref: Int, label: String, frame: CGRect, web: Bool)] = []

        func walk(_ e: AXUIElement, _ clip: CGRect, _ depth: Int, _ owner: String, _ outer: Int) {
            visited += 1
            if visited > (entire ? 16000 : 6000) || out.count > (entire ? 1800 : 500) || Date().timeIntervalSince(began) > (entire ? 9 : 3.5) { cut = true; return }
            if depth > 70 { return }
            var values: CFArray?
            let names = [kAXRoleAttribute, kAXTitleAttribute, kAXDescriptionAttribute, kAXValueAttribute, kAXChildrenAttribute, kAXEnabledAttribute, kAXSelectedAttribute, kAXSubroleAttribute, "AXPlaceholderValue", kAXHelpAttribute]
            guard AXUIElementCopyMultipleAttributeValues(e, names as CFArray, AXCopyMultipleAttributeOptions(rawValue: 0), &values) == .success, let v = values as? [Any], v.count == names.count else { return }
            let role = text(v[0]), box = frame(e)
            var within = clip
            if role != "AXMenu" && depth > 0 && box.width > 0 && box.height > 0 {
                if !box.intersects(clip) { return }
                if ["AXScrollArea", "AXTable", "AXList", "AXOutline", "AXWebArea"].contains(role) { within = entire && (role == "AXWebArea" || clip.isInfinite) ? .infinite : clip.intersection(box) }
            }
            // a part of the window that scrolls by itself: a list, a conversation, a page
            var area = outer
            let shown = within.intersection(box)
            if depth > 0, shown.height > 120, shown.width > 80, areas.count < 12, role == "AXWebArea" || get(e, "AXVerticalScrollBar") != nil {
                area = number(e)
                var name = [text(v[2]), text(v[1])].first { !$0.isEmpty } ?? ""
                if name.isEmpty {
                    for c in ((v[4] as? [AXUIElement]) ?? []).prefix(3) where name.isEmpty { name = [text(get(c, kAXDescriptionAttribute)), text(get(c, kAXTitleAttribute))].first { !$0.isEmpty } ?? "" }
                }
                areas.append((area, String(name.prefix(120)), shown, role == "AXWebArea"))
            }
            let field = Self.fields.contains(role), secret = text(v[7]) == "AXSecureTextField"
            let can = field ? [] : actions(e)
            let press = !field && (can.contains(kAXPressAction as String) || can.contains("AXOpen")) || Self.controls.contains(role) && role != "AXHeading"
            var label = [text(v[1]), text(v[2]), text(v[8]), text(v[9])].first { !$0.isEmpty } ?? ""
            var value = field || ["AXCheckBox", "AXRadioButton", "AXSlider", "AXPopUpButton", "AXSwitch", "AXButton", "AXCell"].contains(role) ? text(v[3]) : ""
            if secret { value = value.isEmpty ? "" : "(hidden)" }
            if role == "AXStaticText" && label.isEmpty { label = text(v[3]) }
            else if role == "AXStaticText" && !text(v[3]).isEmpty { label = text(v[3]) }
            if press && label.isEmpty && value.isEmpty { var budget = 40; label = inside(e, 0, &budget).joined(separator: ", ") }
            let plain = ["AXStaticText", "AXHeading"].contains(role)
            var mine = owner
            if box.width > 1 && box.height > 1 && (field || press || plain) && !(label.isEmpty && value.isEmpty && !field) && !(plain && owner.contains(label)) {
                var n = Node(); n.area = area; n.ref = number(e); n.role = role; n.label = String(label.prefix(300)); n.value = String(value.count > 600 && role == "AXTextArea" ? value.suffix(600) : value.prefix(600)); n.frame = box
                n.press = press && role != "AXHeading"; n.field = field; n.enabled = (v[5] as? Bool) ?? true; n.selected = (v[6] as? Bool) ?? false
                n.focused = focused.map { CFEqual($0, e) } ?? false
                out.append(n)
                if press { mine = label }
            }
            for c in (v[4] as? [AXUIElement]) ?? [] { walk(c, within, depth + 1, mine, area) }
        }
        let wide = CGRect(x: -20000, y: -20000, width: 40000, height: 40000)
        for t in top { let f = frame(t); walk(t, t === window && f.width > 1 ? f : wide, 0, "", 0) }
        let whole = frame(window)
        return ["app": appName(a), "pid": Int(a.processIdentifier), "front": a.isActive, "window": text(get(window, kAXTitleAttribute)), "cut": cut,
                "frame": [Int(whole.minX), Int(whole.minY), Int(whole.width), Int(whole.height)],
                "areas": areas.map { ["r": $0.ref, "label": $0.label, "x": Int($0.frame.midX), "y": Int($0.frame.midY), "web": $0.web, "w": Int($0.frame.width), "h": Int($0.frame.height)] as [String: Any] },
                "nodes": out.map { n in ["r": n.ref, "a": n.area, "role": n.role.replacingOccurrences(of: "AX", with: ""), "label": n.label, "value": n.value, "x": Int(n.frame.midX), "y": Int(n.frame.midY),
                                         "press": n.press, "field": n.field, "focused": n.focused, "selected": n.selected, "enabled": n.enabled] as [String: Any] }]
    }

    func element(_ o: [String: Any]) throws -> AXUIElement {
        guard let r = num(o, "ref").map({ Int($0) }), let e = elements[r], get(e, kAXRoleAttribute) != nil else { throw Refusal(why: "that is no longer on screen; look again", code: "gone") }
        return e
    }

    func front(_ o: [String: Any]) throws -> [String: Any] {
        let a = try app(o)
        a.unhide()
        for attempt in 0..<16 {
            if NSWorkspace.shared.frontmostApplication?.processIdentifier == a.processIdentifier { return ["front": true] }
            if attempt % 5 == 0 {
                a.activate(options: [.activateAllWindows])
                AXUIElementSetAttributeValue(AXUIElementCreateApplication(a.processIdentifier), kAXFrontmostAttribute as CFString, kCFBooleanTrue)
            }
            usleep(100_000)
        }
        throw Refusal(why: "\(appName(a)) did not come to the front", code: "front")
    }

    /// A real mouse click, only if the point under it really belongs to that element's app.
    func mouse(_ e: AXUIElement, right: Bool, count: Int) throws {
        let f = frame(e)
        guard f.width > 0 else { throw Refusal(why: "that has no place on screen", code: "gone") }
        var pid: pid_t = 0; AXUIElementGetPid(e, &pid)
        var hit: AXUIElement?, hitPid: pid_t = 0
        let p = CGPoint(x: f.midX, y: f.midY)
        AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(p.x), Float(p.y), &hit)
        if let h = hit { AXUIElementGetPid(h, &hitPid) }
        guard hitPid == pid || hitPid == getpid() else { throw Refusal(why: "something is covering it, so nothing was clicked", code: "covered") }
        let b: CGMouseButton = right ? .right : .left
        CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: p, mouseButton: b)?.post(tap: .cghidEventTap); usleep(40_000)
        for i in 1...count {
            for t in [right ? CGEventType.rightMouseDown : .leftMouseDown, right ? .rightMouseUp : .leftMouseUp] {
                let ev = CGEvent(mouseEventSource: nil, mouseType: t, mouseCursorPosition: p, mouseButton: b)
                ev?.setIntegerValueField(.mouseEventClickState, value: Int64(i)); ev?.post(tap: .cghidEventTap); usleep(25_000)
            }
        }
    }

    static func flags(_ names: [String]) -> CGEventFlags {
        var f: CGEventFlags = []
        for n in names { switch n.lowercased() { case "cmd", "command": f.insert(.maskCommand); case "shift": f.insert(.maskShift); case "alt", "option", "opt": f.insert(.maskAlternate); case "ctrl", "control": f.insert(.maskControl); default: break } }
        return f
    }

    /// Where to act on an element with the mouse: its middle, if that really belongs to its app and nothing is over it.
    func point(_ e: AXUIElement) throws -> CGPoint {
        if actions(e).contains("AXScrollToVisible") { AXUIElementPerformAction(e, "AXScrollToVisible" as CFString); usleep(80_000) }
        let f = frame(e)
        guard f.width > 0 else { throw Refusal(why: "that has no place on screen", code: "gone") }
        var pid: pid_t = 0, hitPid: pid_t = 0, hit: AXUIElement?
        AXUIElementGetPid(e, &pid)
        let p = CGPoint(x: f.midX, y: f.midY)
        AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(p.x), Float(p.y), &hit)
        if let h = hit { AXUIElementGetPid(h, &hitPid) }
        guard hitPid == pid || hitPid == getpid() else { throw Refusal(why: "something is covering it, so nothing was done", code: "covered") }
        return p
    }

    /// Mouse things a name alone cannot do: rest on it, click with keys held, three times, or with the middle button.
    func point(_ o: [String: Any]) throws -> [String: Any] {
        try trusted()
        let p = try point(try element(o)), how = str(o, "how") ?? "hover", held = Self.flags((o["with"] as? [String]) ?? [])
        CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: p, mouseButton: .left)?.post(tap: .cghidEventTap); usleep(60_000)
        if how == "hover" { CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: CGPoint(x: p.x + 1, y: p.y), mouseButton: .left)?.post(tap: .cghidEventTap); return [:] }
        let middle = how == "middle", b: CGMouseButton = middle ? .center : .left
        for i in 1...(how == "triple" ? 3 : 1) {
            for t in [middle ? CGEventType.otherMouseDown : .leftMouseDown, middle ? .otherMouseUp : .leftMouseUp] {
                let ev = CGEvent(mouseEventSource: nil, mouseType: t, mouseCursorPosition: p, mouseButton: b)
                ev?.setIntegerValueField(.mouseEventClickState, value: Int64(i)); ev?.flags = held; ev?.post(tap: .cghidEventTap); usleep(25_000)
            }
        }
        return [:]
    }

    /// Take one thing and drop it on another, at a pace apps can follow.
    func drag(_ o: [String: Any]) throws -> [String: Any] {
        try trusted()
        let from = try point(try element(o))
        var to = CGPoint(x: from.x + (num(o, "dx") ?? 0), y: from.y + (num(o, "dy") ?? 0))
        if let r = num(o, "to") { to = try point(try element(["ref": r])) }
        func go(_ t: CGEventType, _ p: CGPoint) { CGEvent(mouseEventSource: nil, mouseType: t, mouseCursorPosition: p, mouseButton: .left)?.post(tap: .cghidEventTap) }
        go(.mouseMoved, from); usleep(80_000); go(.leftMouseDown, from); usleep(180_000)
        for i in 1...24 { let k = CGFloat(i) / 24; go(.leftMouseDragged, CGPoint(x: from.x + (to.x - from.x) * k, y: from.y + (to.y - from.y) * k)); usleep(16_000) }
        usleep(220_000); go(.leftMouseUp, to)
        return [:]
    }

    /// Mark words in a field, or all of it. What is marked can be replaced by typing, or copied.
    func select(_ o: [String: Any]) throws -> [String: Any] {
        try trusted()
        let e = try element(o), whole = self.text(get(e, kAXValueAttribute)) as NSString
        var r = NSRange(location: 0, length: whole.length)
        if let want = str(o, "text"), !want.isEmpty {
            r = whole.range(of: want, options: [.caseInsensitive, .diacriticInsensitive])
            if r.location == NSNotFound { throw Refusal(why: "\"\(want)\" is not in that field", code: "missing") }
        }
        AXUIElementSetAttributeValue(e, kAXFocusedAttribute as CFString, kCFBooleanTrue); usleep(80_000)
        var c = CFRange(location: r.location, length: r.length)
        guard let v = AXValueCreate(.cfRange, &c), AXUIElementSetAttributeValue(e, kAXSelectedTextRangeAttribute as CFString, v) == .success else { throw Refusal(why: "this field does not let me mark text in it", code: "refused") }
        usleep(60_000)
        return ["selected": self.text(get(e, kAXSelectedTextAttribute))]
    }

    func selection(_ o: [String: Any]) throws -> [String: Any] {
        try trusted()
        guard let e = focusedElement() else { return ["selected": ""] }
        return ["selected": text(get(e, kAXSelectedTextAttribute))]
    }

    /// All the words of one thing, or of everything inside it, however long.
    func read(_ o: [String: Any]) throws -> [String: Any] {
        try trusted()
        let e = try element(o), own = text(get(e, kAXValueAttribute))
        if own.count > 0 && Self.fields.contains(text(get(e, kAXRoleAttribute))) { return ["text": String(own.suffix(30000))] }
        var out: [String] = [], left = 5000, size = 0
        func walk(_ e: AXUIElement, _ d: Int) {
            left -= 1; if left < 0 || d > 60 || size > 30000 { return }
            if text(get(e, kAXRoleAttribute)) == "AXStaticText" { let t = [text(get(e, kAXValueAttribute)), text(get(e, kAXTitleAttribute)), text(get(e, kAXDescriptionAttribute))].first { !$0.isEmpty } ?? ""; if !t.isEmpty && out.last != t { out.append(t); size += t.count }; return }
            for c in (get(e, kAXChildrenAttribute) as? [AXUIElement]) ?? [] { walk(c, d + 1) }
        }
        walk(e, 0)
        return ["text": out.isEmpty ? [own, text(get(e, kAXTitleAttribute)), text(get(e, kAXDescriptionAttribute))].first { !$0.isEmpty } ?? "" : out.joined(separator: "\n")]
    }

    /// A slider or a stepper, to an exact value.
    func set(_ o: [String: Any]) throws -> [String: Any] {
        try trusted()
        let e = try element(o)
        guard let v = num(o, "value"), AXUIElementSetAttributeValue(e, kAXValueAttribute as CFString, NSNumber(value: v)) == .success else { throw Refusal(why: "it does not take a value", code: "refused") }
        usleep(60_000)
        return ["value": text(get(e, kAXValueAttribute))]
    }

    /// The windows of an app: which there are, and where one of them should be.
    func window(_ o: [String: Any]) throws -> [String: Any] {
        let a = try app(o), root = AXUIElementCreateApplication(a.processIdentifier), how = str(o, "how") ?? "list"
        let all = (get(root, kAXWindowsAttribute) as? [AXUIElement]) ?? []
        let titles = all.map { text(get($0, kAXTitleAttribute)) }
        if how == "list" { return ["windows": titles] }
        var w = get(root, kAXFocusedWindowAttribute).map { $0 as! AXUIElement } ?? all.first
        if let t = str(o, "title")?.lowercased(), !t.isEmpty {
            let hits = zip(all, titles).filter { $0.1.lowercased().contains(t) }
            guard hits.count == 1 || hits.contains(where: { $0.1.lowercased() == t }) else { throw Refusal(why: hits.isEmpty ? "no window is called that; there is: \(titles.joined(separator: ", "))" : "several windows fit: \(hits.map { $0.1 }.joined(separator: ", "))", code: "missing") }
            w = (hits.first { $0.1.lowercased() == t } ?? hits[0]).0
        }
        guard let win = w else { throw Refusal(why: "it has no window", code: "missing") }
        func put(_ r: CGRect) {
            AXUIElementSetAttributeValue(win, "AXFullScreen" as CFString, kCFBooleanFalse)
            var p = r.origin, s = r.size
            for _ in 0..<2 { AXUIElementSetAttributeValue(win, kAXPositionAttribute as CFString, AXValueCreate(.cgPoint, &p)!); AXUIElementSetAttributeValue(win, kAXSizeAttribute as CFString, AXValueCreate(.cgSize, &s)!) }
        }
        let here = frame(win), main = NSScreen.screens.first!.frame.height
        let screen = NSScreen.screens.first { s in CGRect(x: s.frame.minX, y: main - s.frame.maxY, width: s.frame.width, height: s.frame.height).contains(CGPoint(x: here.midX, y: here.midY)) } ?? NSScreen.main!
        let v = screen.visibleFrame, area = CGRect(x: v.minX, y: main - v.maxY, width: v.width, height: v.height)
        switch how {
        case "focus": AXUIElementSetAttributeValue(win, kAXMinimizedAttribute as CFString, kCFBooleanFalse); AXUIElementPerformAction(win, kAXRaiseAction as CFString); AXUIElementSetAttributeValue(win, kAXMainAttribute as CFString, kCFBooleanTrue)
        case "left": put(CGRect(x: area.minX, y: area.minY, width: area.width / 2, height: area.height))
        case "right": put(CGRect(x: area.midX, y: area.minY, width: area.width / 2, height: area.height))
        case "full": put(area)
        case "fullscreen": AXUIElementSetAttributeValue(win, "AXFullScreen" as CFString, kCFBooleanTrue)
        case "minimize": AXUIElementSetAttributeValue(win, kAXMinimizedAttribute as CFString, kCFBooleanTrue)
        case "close": guard let b = get(win, kAXCloseButtonAttribute) else { throw Refusal(why: "it has no close button", code: "missing") }; AXUIElementPerformAction(b as! AXUIElement, kAXPressAction as CFString)
        default: throw Refusal(why: "a window can: list, focus, left, right, full, fullscreen, minimize, close", code: "usage")
        }
        return ["window": text(get(win, kAXTitleAttribute))]
    }

    func press(_ o: [String: Any]) throws -> [String: Any] {
        try trusted()
        let e = try element(o), how = str(o, "how") ?? "press", can = actions(e)
        if (get(e, kAXEnabledAttribute) as? Bool) == false { throw Refusal(why: "it is greyed out right now", code: "disabled") }
        if can.contains("AXScrollToVisible") { AXUIElementPerformAction(e, "AXScrollToVisible" as CFString); usleep(80_000) }
        if how == "right", can.contains(kAXShowMenuAction as String), AXUIElementPerformAction(e, kAXShowMenuAction as CFString) == .success { return ["by": "name"] }
        if how == "press" {
            for name in [kAXPressAction as String, "AXOpen"] where can.contains(name) {
                let r = AXUIElementPerformAction(e, name as CFString)
                if r == .success || r == .cannotComplete { return ["by": "name"] }      // cannotComplete: it opened something and has not returned yet
            }
        }
        try mouse(e, right: how == "right", count: how == "double" ? 2 : 1)
        return ["by": "mouse"]
    }

    func holds(_ e: AXUIElement) -> Bool {
        guard var f = focusedElement() else { return false }
        for _ in 0..<6 {
            if CFEqual(f, e) { return true }
            guard let p = get(f, kAXParentAttribute), CFGetTypeID(p) == AXUIElementGetTypeID() else { return false }
            f = p as! AXUIElement
        }
        return false
    }

    func typeIn(_ o: [String: Any]) throws -> [String: Any] {
        try trusted()
        let e = try element(o), text = str(o, "text") ?? ""
        if self.text(get(e, kAXSubroleAttribute)) == "AXSecureTextField" { throw Refusal(why: "that is a password field; typing there is never allowed", code: "secure") }
        AXUIElementSetAttributeValue(e, kAXFocusedAttribute as CFString, kCFBooleanTrue); usleep(120_000)
        if !holds(e) { try mouse(e, right: false, count: 1); usleep(200_000) }
        guard holds(e) else { throw Refusal(why: "I could not put the cursor in that field, so nothing was typed", code: "nofield") }
        if (o["replace"] as? Bool) == true, !self.text(get(e, kAXValueAttribute)).isEmpty { key(0x00, .maskCommand); usleep(60_000); if text.isEmpty { key(0x33, []) } }
        if !text.isEmpty { _ = try typeText(text) }
        usleep(120_000)
        let now = self.text(get(e, kAXValueAttribute))
        return ["value": String(now.suffix(2000)), "verified": text.isEmpty || now.contains(text.trimmingCharacters(in: .whitespacesAndNewlines))]
    }

    func key(_ code: CGKeyCode, _ flags: CGEventFlags) {
        for down in [true, false] {
            let ev = CGEvent(keyboardEventSource: CGEventSource(stateID: .privateState), virtualKey: code, keyDown: down)
            ev?.flags = flags; ev?.post(tap: .cghidEventTap); usleep(15_000)
        }
    }

    static let codes: [String: CGKeyCode] = [
        "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22,
        "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "return": 36, "enter": 36, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41,
        "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "tab": 48, "space": 49, "`": 50, "backspace": 51, "delete": 51, "escape": 53, "esc": 53, "home": 115, "pageup": 116, "forwarddelete": 117, "end": 119,
        "pagedown": 121, "left": 123, "right": 124, "down": 125, "up": 126, "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f11": 103, "f12": 111]

    func keys(_ o: [String: Any]) throws -> [String: Any] {
        let a = try app(o)
        guard NSWorkspace.shared.frontmostApplication?.processIdentifier == a.processIdentifier else { throw Refusal(why: "\(appName(a)) is not in front, so no key was pressed", code: "front") }
        var parts = (str(o, "combo") ?? "").lowercased().replacingOccurrences(of: " ", with: "").split(separator: "+", omittingEmptySubsequences: true).map(String.init)
        guard let name = parts.popLast(), let code = Self.codes[name] else { throw Refusal(why: "I do not know the key \(str(o, "combo") ?? "")", code: "usage") }
        var flags: CGEventFlags = []
        for p in parts {
            switch p {
            case "cmd", "command": flags.insert(.maskCommand)
            case "shift": flags.insert(.maskShift)
            case "alt", "option", "opt": flags.insert(.maskAlternate)
            case "ctrl", "control": flags.insert(.maskControl)
            case "fn": flags.insert(.maskSecondaryFn)
            default: throw Refusal(why: "I do not know the key \(p)", code: "usage")
            }
        }
        if code >= 115 { flags.insert(.maskSecondaryFn) }
        for _ in 0..<max(1, min(20, Int(num(o, "times") ?? 1))) { key(code, flags) }
        return [:]
    }

    /// Scroll one part of the window. `part` is how much of its height (or width) to move. The pointer goes back to where it was.
    func scroll(_ o: [String: Any]) throws -> [String: Any] {
        let a = try app(o), way = str(o, "way") ?? "down"
        let e: AXUIElement
        if num(o, "ref") != nil { e = try element(o) }
        else { guard let w = get(AXUIElementCreateApplication(a.processIdentifier), kAXFocusedWindowAttribute) else { throw Refusal(why: "it has no window", code: "missing") }; e = w as! AXUIElement }
        var f = frame(e)
        if let screen = NSScreen.screens.first?.frame { let seen = f.intersection(CGRect(origin: .zero, size: CGSize(width: max(screen.width, f.maxX), height: screen.height))); if seen.height > 20 { f = seen } }
        let p = CGPoint(x: f.midX, y: f.midY)
        var hit: AXUIElement?, hitPid: pid_t = 0
        AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(p.x), Float(p.y), &hit)
        if let h = hit { AXUIElementGetPid(h, &hitPid) }
        let byName = ["down": "AXScrollDownByPage", "up": "AXScrollUpByPage", "left": "AXScrollLeftByPage", "right": "AXScrollRightByPage"][way] ?? ""
        if hitPid != a.processIdentifier && hitPid != getpid() {        // covered by another window
            guard actions(e).contains(byName), [.success, .cannotComplete].contains(AXUIElementPerformAction(e, byName as CFString)) else {
                throw Refusal(why: "something is covering it, so nothing was scrolled", code: "covered")
            }
            return ["by": "name"]
        }
        let was = CGEvent(source: nil)?.location
        CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: p, mouseButton: .left)?.post(tap: .cghidEventTap); usleep(40_000)
        let flat = way == "left" || way == "right"
        var rest = Int(max(40, (flat ? f.width : f.height) * CGFloat(num(o, "part") ?? 0.8)))
        while rest > 0 {
            let d = Int32(min(rest, 60)) * (way == "up" || way == "left" ? 1 : -1); rest -= 60
            let ev = CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 2, wheel1: flat ? 0 : d, wheel2: flat ? d : 0, wheel3: 0)
            ev?.location = p; ev?.post(tap: .cghidEventTap); usleep(10_000)
        }
        usleep(60_000)
        if let was = was { CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: was, mouseButton: .left)?.post(tap: .cghidEventTap) }
        return ["by": "wheel"]
    }

    /// The menu bar, by words. Without a full path it says what is there.
    func menu(_ o: [String: Any]) throws -> [String: Any] {
        let a = try app(o)
        guard let bar = get(AXUIElementCreateApplication(a.processIdentifier), kAXMenuBarAttribute) else { throw Refusal(why: "it has no menu bar", code: "missing") }
        var at = bar as! AXUIElement
        var path = (o["path"] as? [String]) ?? []
        func items(_ e: AXUIElement) -> [AXUIElement] {
            let c = (get(e, kAXChildrenAttribute) as? [AXUIElement]) ?? []
            return c.count == 1 && text(get(c[0], kAXRoleAttribute)) == "AXMenu" ? items(c[0]) : c
        }
        while !path.isEmpty {
            let want = path.removeFirst().lowercased().replacingOccurrences(of: "…", with: "").replacingOccurrences(of: "...", with: "")
            let all = items(at), name = { (e: AXUIElement) in self.text(self.get(e, kAXTitleAttribute)).lowercased().replacingOccurrences(of: "…", with: "") }
            guard let hit = all.first(where: { name($0) == want }) ?? all.first(where: { name($0).contains(want) }) else {
                return ["done": false, "items": all.map { text(get($0, kAXTitleAttribute)) }.filter { !$0.isEmpty }]
            }
            at = hit
        }
        let below = items(at)
        if !below.isEmpty { return ["done": false, "items": below.map { text(get($0, kAXTitleAttribute)) }.filter { !$0.isEmpty }] }
        if (get(at, kAXEnabledAttribute) as? Bool) == false { throw Refusal(why: "that menu item is greyed out right now", code: "disabled") }
        AXUIElementPerformAction(at, kAXPressAction as CFString)
        return ["done": true]
    }
}
