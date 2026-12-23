"""The screen. Every control is a key and also a button you can click."""
from __future__ import annotations

import asyncio
import collections
import json
import time

from rich.cells import cell_len
from rich.text import Text
from textual import events as events_
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.theme import Theme
from textual.widgets import Input, OptionList, Static, TextArea
from textual.widgets.option_list import Option

from . import camera as cam
from . import asks, changes, events, health, trace
from .config import CHOICES, FPS_STEPS, HOODS, LIMITS
from .config import path as config_path
from .control import serve
from .engine import Engine
from .hebrew import display, is_hebrew, needs_reorder
from .quick import ACTIONS, execute

INK, PANEL, TEXT, DIM = "#101216", "#1a1d23", "#e8e4da", "#868a93"
YOU, TALK, STOP, HOLD = "#f0b35a", "#6fc9b8", "#f07f6f", "#e6c84f"

COMMANDS = {
    "/mute": "open or close the mic", "/hold": "collect turns, answer later", "/soft": "do not take in what is said, until you call it back", "/voice_on": "hear its voice, or not", "/stop": "stop talking", "/new": "start a clean conversation",
    "/look": "show it your screen", "/camera": "camera on or off", "/voice": "change the voice", "/speed": "how fast it talks (0.25-1.5)",
    "/model": "change the model", "/effort": "how hard it thinks", "/say": "read this aloud, word for word", "/context": "tell it a fact, no answer",
    "/event": "something happened, react to it", "/relay": "ask the slower, deeper mind", "/caps": "Caps Lock is the mic switch, on or off",
    "/jessica": "wake word on or off", "/agents": "who is here, and their inbox", "/graph": "see everything live", "/hears": "who hears you: all, or only what you hand over",
    "/asks": "what you asked for, and where each thing stands", "/hood": "what happens under the hood: off, short or full", "/ways": "what it has learned to do", "/tidy": "merge what it has learned into general ways", "/set": "change any setting", "/revert": "undo a setting", "/copy": "copy its last answer",
    "/reconnect": "reopen the line", "/help": "all keys", "/quit": "leave",
}

HELP = [
    ("Tab", "open or close the mic"), ("Space", "hold on or off: it listens and waits"), ("Ctrl+E", "soft mute: it takes nothing in until you say \"listen to me again\""), ("Ctrl+Y", "its voice on or off; it goes on either way"), ("Enter", "release: it answers everything held"),
    ("Esc", "stop it talking"), ("Ctrl+K", "quick tools"), ("Ctrl+L", "show it your screen"), ("Ctrl+S", "settings"),
    ("V", "camera on or off; it sees you when you speak"), ("B", "camera preview"), ("- +", "camera frames per second"),
    ("L", "who hears you: everything, or only what you hand over"), ("Ctrl+A", "agents and their inbox"), ("Ctrl+G", "the live graph"),
    ("U", "under the hood: hidden, short, or everything in full"), ("C", "the list of what you asked for"), ("Ctrl+N", "new conversation"), ("Ctrl+R", "reconnect"), ("Ctrl+T", "go to the typing line and back"), ("1-9", "answer a question on screen"),
    ("just type", "a typed turn; / for commands, : for the deeper mind"), ("Ctrl+O", "new line while typing"), ("PgUp PgDn", "scroll"),
    ("Ctrl+C", "copy the selection, or leave"),
]


def wrap(text: str, width: int) -> list[str]:
    """Wrap by what the terminal really draws, keeping the writer's own line breaks."""
    out = []
    for para in text.split("\n"):
        line = ""
        for word in para.split(" "):
            while cell_len(word) > width:
                if line:
                    out.append(line)
                    line = ""
                cut = next(i for i in range(len(word), 0, -1) if cell_len(word[:i]) <= width)
                out.append(word[:cut])
                word = word[cut:]
            if line and cell_len(line) + 1 + cell_len(word) > width:
                out.append(line)
                line = word
            else:
                line = f"{line} {word}" if line else word
        out.append(line)
    return out


DIGITS = {"0": "█▀█ █ █ █▄█", "1": "▄█   █  ▄█▄", "2": "▀▀█ █▀▀ ▀▀▀", "3": "▀▀█ ▀▀█ ▀▀▀", "4": "█ █ ▀▀█   ▀", "5": "█▀▀ ▀▀█ ▀▀▀", "6": "█▀▀ █▀█ ▀▀▀", "7": "▀▀█   █   ▀", "8": "█▀█ █▀█ ▀▀▀", "9": "█▀█ ▀▀█ ▀▀▀", "/": "  █ ▄▀  █  "}


def big(text: str) -> list[str]:
    """Numbers three lines high: the one way to write large in a terminal."""
    return ["  ".join(DIGITS[c][i * 4: i * 4 + 3].ljust(3) for c in text if c in DIGITS) for i in range(3)]


class Line(Static):
    """One turn, tool call or note."""

    def __init__(self, who: str, color: str, text: str = "", style: str = TEXT, flip: bool = False):
        super().__init__(classes="line " + ("turn" if who else "side"), markup=False)
        self.head = self.more = ""                # under the hood: the one line, and all of it
        self.who, self.color, self.body, self.style_, self.flip = who, color, text, style, flip
        self.spoken: float | None = None          # how much of it was said aloud, 0..1; None = all of it
        self.tail = ""

    def on_mount(self) -> None:
        self.draw()

    def on_resize(self) -> None:
        self.draw()

    def show(self, hood: str) -> None:
        """An event under the hood: one line, everything, or not at all. What failed is always there."""
        if self.head:
            self.display = hood != "off" or self.style_ == STOP
            self.body = self.head + (f"\n{self.more}" if hood == "full" and self.more else "")

    def draw(self) -> None:
        width = max(20, (self.size.width or (self.app.size.width - 4)) - 7)
        out, seen = Text(), 0
        limit = len(self.body) if self.spoken is None else int(len(self.body) * self.spoken)
        lines = wrap(self.body, width)
        for i, line in enumerate(lines):
            out.append((self.who if i == 0 else "").ljust(6) + " ", style=f"bold {self.color}")
            if self.spoken is None or limit >= seen + len(line):
                out.append(display(line, self.flip), style=self.style_)
            elif is_hebrew(line):                 # a reordered line lights up as a whole
                out.append(display(line, self.flip), style=self.style_ if limit > seen else DIM)
            else:
                cut = max(0, limit - seen)
                out.append(line[:cut], style=self.style_)
                out.append(line[cut:], style=DIM)
            seen += len(line) + 1
            if i < len(lines) - 1:
                out.append("\n")
        if self.tail:
            out.append(self.tail, style=DIM)
        self.update(out)


class Composer(TextArea):
    """The typing line. Enter sends; Esc leaves and keeps the draft."""

    async def _on_key(self, event: events_.Key) -> None:
        if event.key == "enter":
            event.prevent_default()
            event.stop()
            text = self.text.strip()
            self.text = ""
            self.screen.set_focus(None)
            if text:
                self.screen.entered(text)
        elif event.key in ("ctrl+o", "shift+enter"):
            event.prevent_default()
            event.stop()
            self.insert("\n")
        elif event.key == "escape":
            event.prevent_default()
            event.stop()
            self.screen.set_focus(None)
        elif event.key == "tab" and self.text.startswith("/") and " " not in self.text:
            event.prevent_default()
            event.stop()
            hits = self.screen.matching(self.text)
            if hits:
                self.text = hits[0][0] + " "
                self.move_cursor(self.document.end)
        elif event.key == "tab":
            event.prevent_default()
            event.stop()
            self.screen.action_mute()
        else:
            await super()._on_key(event)


class Button(Static):
    def __init__(self, label: str, key: str, action: str, id: str):
        super().__init__(id=id, classes="button")
        self.label, self.key, self.action = label, key, action
        self.lit = ""

    def on_mount(self) -> None:
        self.draw()

    def draw(self) -> None:
        t = Text(no_wrap=True)
        t.append(self.label, style=f"bold {self.lit or TEXT}")
        t.append(f" {self.key}", style=DIM)
        self.update(t)

    @property
    def room(self) -> int:
        return cell_len(self.label) + cell_len(self.key) + 4

    def on_click(self) -> None:
        self.screen.run_worker(self.screen.run_action(self.action))


class Palette(ModalScreen):
    """Ctrl+K: every quick tool, found by typing."""

    BINDINGS = [Binding("escape", "back", show=False)]

    def __init__(self):
        super().__init__()
        self.chosen = ""

    def compose(self) -> ComposeResult:
        with Vertical(id="box"):
            yield Static("Quick tools", id="box-title")
            yield Input(placeholder="type to find one")
            yield OptionList()

    def on_mount(self) -> None:
        self.fill("")
        self.query_one(Input).focus()

    def fill(self, q: str) -> None:
        words = q.lower().split()
        menu = self.query_one(OptionList)
        menu.clear_options()
        for name, (what, args) in ACTIONS.items():
            if all(w in f"{name} {what}".lower() for w in words):
                t = Text(what.ljust(28))
                t.append(name.ljust(18) + args, style=DIM)
                menu.add_option(Option(t, id=name))
        if menu.option_count:
            menu.highlighted = 0

    @on(Input.Changed)
    def typed(self, e: Input.Changed) -> None:
        if not self.chosen:
            self.fill(e.value)

    def on_key(self, e: events_.Key) -> None:
        menu = self.query_one(OptionList)
        if e.key in ("down", "up") and not self.chosen and menu.option_count and self.focused is not menu:
            e.stop()
            menu.action_cursor_down() if e.key == "down" else menu.action_cursor_up()

    @on(Input.Submitted)
    def entered(self, e: Input.Submitted) -> None:
        menu = self.query_one(OptionList)
        if self.chosen:
            self.dismiss((self.chosen, e.value.strip()))
        elif menu.highlighted is not None:
            self.pick(menu.get_option_at_index(menu.highlighted).id)

    @on(OptionList.OptionSelected)
    def clicked(self, e: OptionList.OptionSelected) -> None:
        self.pick(e.option.id)

    def pick(self, name: str) -> None:
        what, args = ACTIONS[name]
        if not args:
            self.dismiss((name, ""))
            return
        self.chosen = name
        self.query_one("#box-title", Static).update(what)
        self.query_one(OptionList).display = False
        box = self.query_one(Input)
        box.value, box.placeholder = "", args
        box.focus()

    def action_back(self) -> None:
        if self.chosen:
            self.chosen = ""
            self.query_one("#box-title", Static).update("Quick tools")
            self.query_one(OptionList).display = True
            self.query_one(Input).placeholder = "type to find one"
            self.query_one(Input).value = ""
            self.fill("")
        else:
            self.dismiss(None)


class SettingsBox(ModalScreen):
    """Ctrl+S. Up and down choose, left and right change, Backspace puts the previous value back."""

    ROWS = [("voice", "Voice"), ("speed", "Speaking speed"), ("volume", "Its own volume"), ("voice_on", "Hear its voice"), ("model", "Model"), ("effort", "Thinking effort"),
            ("barge", "Talking over it stops it"), ("interrupt_level", "How loud to be to stop it"), ("vad_threshold", "Mic strictness"), ("vad_silence_ms", "Pause before it answers (ms)"),
            ("caps_gate", "Caps Lock is the mic switch, and its light"), ("wake_word", "Wake word: Jessica"), ("keep_sound", "Keep the sound for the lab, on this Mac only"), ("aware", "It knows everything the screen shows"), ("say_news", "Tell me aloud when something is new"), ("checklist", "The list of what you asked for, beside it"), ("hood", "Under the hood, in the conversation"), ("few_words", "Talk as little as possible"), ("learn", "Learn short ways to do things"), ("tidy_every", "Tidy after this many new ways (0: never)"), ("tidy_idle_min", "Tidy only after quiet minutes"), ("camera_fps", "Camera frames per second"),
            ("praise_emoji", "Emoji when you thank it"), ("text_animation", "Type text on screen letter by letter"), ("clipboard_history", "Remember what you copy")]
    STEPS = {"tidy_every": 1, "tidy_idle_min": 1, "interrupt_level": 200, "speed": .05, "volume": .1, "vad_threshold": .05, "vad_silence_ms": 100}
    SLOW = ("model", "voice")          # these reopen the line, so they are applied once, when you leave

    BINDINGS = [Binding("escape,ctrl+s,enter", "back", show=False), Binding("up,k", "move(-1)", show=False), Binding("down,j", "move(1)", show=False),
                Binding("left,h", "change(-1)", show=False), Binding("right,l,space", "change(1)", show=False), Binding("backspace", "undo", show=False)]

    def __init__(self, engine: Engine):
        super().__init__()
        self.engine, self.at, self.pending = engine, 0, {}

    def compose(self) -> ComposeResult:
        with Vertical(id="box"):
            yield Static("Settings", id="box-title")
            yield Static(id="rows")
            yield Static(Text("↑↓ choose   ←→ change   ⌫ previous value   esc done", style=DIM), id="box-foot")

    def on_mount(self) -> None:
        self.draw()

    def value(self, key):
        return self.pending.get(key, getattr(self.engine.settings, key))

    def draw(self) -> None:
        t = Text()
        for i, (key, label) in enumerate(self.ROWS):
            v = self.value(key)
            shown = {True: "on", False: "off"}[v] if isinstance(v, bool) else f"{v:g}" if isinstance(v, float) else str(v)
            here = i == self.at
            t.append(("› " if here else "  ") + label.ljust(42), style=f"bold {TEXT}" if here else DIM)
            t.append(f"{'◂ ' if here else '  '}{shown}{' ▸' if here else ''}\n", style=f"bold {TALK}" if here else TEXT)
        self.query_one("#rows", Static).update(t)

    def action_move(self, by: int) -> None:
        self.at = (self.at + by) % len(self.ROWS)
        self.draw()

    async def action_change(self, by: int) -> None:
        key = self.ROWS[self.at][0]
        v = self.value(key)
        if isinstance(v, bool):
            new = not v
        elif key in CHOICES:
            new = CHOICES[key][(CHOICES[key].index(v) + by) % len(CHOICES[key])]
        else:
            low, high = LIMITS[key]
            new = min(high, max(low, round(v + by * self.STEPS[key], 2)))
        await self.put(key, new)

    async def action_undo(self) -> None:
        key = self.ROWS[self.at][0]
        if key in self.pending:
            del self.pending[key]
        elif key in self.engine.settings.previous:
            await self.put(key, self.engine.settings.previous[key])
        self.draw()

    async def put(self, key, value) -> None:
        if key in self.SLOW:
            self.pending[key] = value
        else:
            await self.engine.change(key, value)
        self.draw()

    def on_click(self, e: events_.Click) -> None:
        rows = self.query_one("#rows")
        if rows.region.contains(e.screen_x, e.screen_y):
            i = e.screen_y - rows.region.y
            if i < len(self.ROWS):
                if i == self.at:
                    self.run_worker(self.action_change(1))
                else:
                    self.action_move(i - self.at)

    def action_back(self) -> None:
        self.dismiss({k: v for k, v in self.pending.items() if v != getattr(self.engine.settings, k)})


class AgentsBox(ModalScreen):
    """Ctrl+A. Everyone on this Mac, and the inbox. Enter opens one; the line at the bottom gives it work."""

    BINDINGS = [Binding("escape", "back", show=False), Binding("tab", "turn", show=False, priority=True)]

    def __init__(self, engine: Engine):
        super().__init__()
        self.engine, self.inbox, self.open, self.ids = engine, False, "", []

    def compose(self) -> ComposeResult:
        with Vertical(id="box", classes="tall"):
            yield Static(id="box-title")
            yield OptionList()
            with VerticalScroll(id="about", can_focus=False):
                yield Static(id="about-text")
            yield Input()
            yield Static(id="box-foot")

    async def on_mount(self) -> None:
        self.query_one("#about").display = False
        await self.fill()
        self.set_interval(2, self.fill)
        self.query_one(OptionList).focus()

    async def fill(self) -> None:
        d, menu, box = self.engine.desk, self.query_one(OptionList), self.query_one(Input)
        flip = needs_reorder(self.engine.settings.bidi)
        from .desk import OPEN, mail
        tasks = mail()
        waiting = sum(t.get("state") in OPEN for t in tasks.values())
        title = Text("Agents" if not self.inbox else "Inbox", style=f"bold {TEXT}")
        title.append(f"    {'inbox' if not self.inbox else 'agents'}: tab" + (f" ({waiting} open)" if waiting and not self.inbox else ""), style=DIM)
        self.query_one("#box-title", Static).update(title)
        box.placeholder = f"give {self.open_name()} a task" if self.open else "new agent: say what it should do   (codex: … picks the harness)" if not self.inbox else "find a task"
        self.query_one("#box-foot", Static).update(Text("↵ open   type below: work, or  model opus   effort high   name …   hears   esc back" if self.open else "↵ open   tab inbox   ↓ to the line below: start a new agent   esc close", style=DIM))
        if self.open:
            return
        rows = []
        if self.inbox:
            for i, t in sorted(tasks.items(), key=lambda x: (x[1].get("state") not in OPEN, -x[1]["changed"])):
                color = {"answered": TALK, "failed": STOP, "stopped": DIM}.get(t.get("state"), HOLD)
                rows.append((f"task {i}", [(f"{i:4} ", DIM), (f"{t.get('state', ''):9} ", color), (display((t.get("to_name") or "new agent")[:22].ljust(23), flip), TEXT), (display(" ".join((t.get("answer") or t["text"]).split())[:60], flip), DIM)]))
        else:
            order = {"waiting": 0, "working": 1, "idle": 2}
            heard = {r["agent"]: r for r in events.listeners() if r.get("agent")}
            for a in sorted((await d.refresh(1)).values(), key=lambda a: (order.get(a.state, 3), -a.updated))[:80]:
                color = {"waiting": HOLD, "working": TALK, "idle": YOU}.get(a.state, DIM)
                ear = f"  hears {heard[a.id]['gets']}" if a.id in heard else ""
                rows.append((a.id, [("● " if a.live else "○ ", color), (display(("↳ " if a.parent else "") + (a.name or a.native[:8])[:34], flip).ljust(37), TEXT if a.state != "resting" else DIM), (f"{a.state:8} ", color), (f"{a.harness} {a.model.removeprefix('claude-')} {a.effort}".strip(), DIM), (ear, YOU)]))
        ids = [i for i, _ in rows]
        at = menu.highlighted
        keep = self.ids[at] if at is not None and at < len(self.ids) else None
        menu.clear_options()
        for i, parts in rows:
            t = Text(no_wrap=True, overflow="ellipsis")
            for text, style in parts:
                t.append(text, style=style)
            menu.add_option(Option(t))
        self.ids = ids
        if ids:
            menu.highlighted = ids.index(keep) if keep in ids else 0

    def open_name(self) -> str:
        a = self.engine.desk.agents.get(self.open)
        return (a.name if a else self.open)[:40]

    async def look(self) -> None:
        d = self.engine.desk
        try:
            text = await d.read(self.open.removeprefix("task "), 8)
        except Exception as why:
            text = str(why)
        flip = needs_reorder(self.engine.settings.bidi)
        width = max(30, min(116, int(self.app.size.width * .94)) - 8)
        self.query_one("#about-text", Static).update(Text("\n".join(display(x, flip) for line in text.split("\n") for x in wrap(line, width))))
        self.query_one("#about").scroll_end(animate=False)

    @on(OptionList.OptionSelected)
    async def chosen(self, e: OptionList.OptionSelected) -> None:
        self.open = self.ids[e.option_index]
        self.query_one(OptionList).display, self.query_one("#about").display = False, True
        self.query_one(Input).focus()
        await self.fill()
        self.call_after_refresh(self.look)

    @on(Input.Submitted)
    async def said(self, e: Input.Submitted) -> None:
        text, box, d = e.value.strip(), self.query_one(Input), self.engine.desk
        if not text:
            return
        try:
            word, _, rest = text.partition(" ")
            if self.open and not self.open.startswith("task "):
                if word in ("model", "effort", "name") and rest and len(rest.split()) <= 3:
                    out = await d.configure(self.open, **{word: rest.strip()})
                elif word == "hears" and len(text.split()) <= 2:
                    out = self.connect(rest.strip() or "all")
                else:
                    out = await d.delegate(self.open, text)
            elif self.inbox or self.open:
                out = d.inbox(text)
            else:
                harness, _, work = text.partition(":")
                named = work and harness.strip().lower() in d.harnesses
                out = await d.create(harness.strip().lower() if named else "", (work if named else text).strip())
        except Exception as why:
            out = str(why)
        box.value = ""
        self.engine.note(out)
        self.notify(out, timeout=8)

    def connect(self, gets: str) -> str:
        """Make this agent hear you, under a name of its own."""
        known = next((r["name"] for r in events.listeners() if r.get("agent") == self.open), None)
        if known is None:
            import re
            known = re.sub(r"[^a-z0-9]+", "-", self.open_name().lower()).strip("-")[:24] or "agent"
            events.connect(known, agent=self.open)
        return events.hears(known, gets)

    def on_key(self, e: events_.Key) -> None:
        menu = self.query_one(OptionList)
        if e.key == "down" and self.focused is menu and menu.option_count and menu.highlighted == menu.option_count - 1:
            self.query_one(Input).focus()
            e.stop()
        elif e.key == "up" and isinstance(self.focused, Input) and menu.display:
            menu.focus()
            e.stop()
        elif self.focused is menu and e.character and e.character.isprintable() and e.character != " ":
            self.query_one(Input).focus()
            self.query_one(Input).insert_text_at_cursor(e.character)
            e.stop()

    async def action_turn(self) -> None:
        if not self.open:
            self.inbox = not self.inbox
            await self.fill()

    async def action_back(self) -> None:
        if self.open:
            self.open = ""
            self.query_one(OptionList).display, self.query_one("#about").display = True, False
            self.query_one(OptionList).focus()
            await self.fill()
        else:
            self.dismiss()


class HelpBox(ModalScreen):
    BINDINGS = [Binding("escape,enter,question_mark,q,space", "dismiss", show=False)]

    def compose(self) -> ComposeResult:
        t = Text()
        for key, what in HELP:
            t.append(key.rjust(10), style=f"bold {YOU}")
            t.append("  " + what + "\n", style=TEXT)
        t.append('\nIt also obeys these words when you say nothing else: "hold", "release",\n"hashtag" (closes the mic). While the mic is closed, "Jessica" opens it.', style=DIM)
        with Vertical(id="box"):
            yield Static("Keys", id="box-title")
            yield Static(t)

    def on_click(self) -> None:
        self.dismiss()


class Main(Screen):
    AUTO_FOCUS = ""          # nothing is being typed at the start, so the single keys work at once
    BINDINGS = [
        Binding("tab", "mute", show=False), Binding("ctrl+k", "palette", show=False, priority=True), Binding("ctrl+e", "soft", show=False, priority=True), Binding("ctrl+y", "voice", show=False, priority=True), Binding("ctrl+l", "look", show=False, priority=True),
        Binding("ctrl+s", "settings", show=False, priority=True), Binding("ctrl+n", "new", show=False, priority=True), Binding("ctrl+r", "reconnect", show=False, priority=True),
        Binding("ctrl+t", "typing", show=False, priority=True), Binding("ctrl+a", "agents", show=False, priority=True), Binding("ctrl+g", "graph", show=False, priority=True), Binding("ctrl+c", "copy_or_quit", show=False, priority=True), Binding("ctrl+q", "quit", show=False, priority=True),
        Binding("pageup", "page(-1)", show=False), Binding("pagedown", "page(1)", show=False), Binding("up", "scroll(-1)", show=False), Binding("down", "scroll(1)", show=False),
    ]

    def __init__(self, engine: Engine):
        super().__init__()
        self.engine = engine
        self.flip = needs_reorder(engine.settings.bidi)
        self.lines: dict[str, Line] = {}
        self.levels = {"you": collections.deque([0] * 200, 200), "talk": collections.deque([0] * 200, 200)}
        self.began = time.monotonic()
        self.last_answer = ""
        self.preview = True
        self.asking: tuple[str, list] | None = None
        self.closing = self.restart = False
        self.laid = self.LAYOUT

    def compose(self) -> ComposeResult:
        yield Static(id="top")
        yield Static(id="banner")
        with Horizontal(id="middle"):
            with VerticalScroll(id="talk", can_focus=False):
                yield Static(id="welcome")
            yield Static(id="camera")
            with VerticalScroll(id="asks", can_focus=False):
                yield Static(id="asks-head")
                yield Static(id="asks-list")
        yield Static(id="pin")
        yield Static(id="ask")
        yield Static(id="meters")
        yield Composer(id="composer", compact=True, show_line_numbers=False, highlight_cursor_line=False, placeholder="talk, or type here")
        yield Static(id="hint")
        with Horizontal(id="buttons"):
            yield Button("Mic", "tab", "mute", "b-mute")
            yield Button("Hold", "space", "hold", "b-hold")
            yield Button("Stop", "esc", "stop", "b-stop")
            yield Button("Quick", "^K", "palette", "b-quick")
            yield Button("Look", "^L", "look", "b-look")
            yield Button("Camera", "V", "camera", "b-camera")
            yield Button("Agents", "^A", "agents", "b-agents")
            yield Button("Graph", "^G", "graph", "b-graph")
            yield Button("Heard by", "L", "hears", "b-hears")
            yield Button("Settings", "^S", "settings", "b-settings")
            yield Button("Keys", "?", "help", "b-help")

    async def on_mount(self) -> None:
        for i in ("#pin", "#ask", "#camera", "#hint", "#banner"):
            self.query_one(i).display = False
        self.set_focus(None)
        past = [r for r in self.engine.past() if r["who"] in ("user", "reply")][-12:]
        self.query_one("#welcome", Static).update(Text("Continuing where you left off. Ctrl+N starts fresh." if past else
                                                       "Say something. Tab closes the mic, ? shows every key.", style=DIM))
        for r in past:
            self.add(Line("you" if r["who"] == "user" else "talk", DIM, r["text"], DIM, self.flip))
        self.engine.listen(lambda kind, d: self.heard(kind, d))
        self.server = await serve(lambda m: self.engine.command(m))
        self.engine.spawn(self.engine.run())
        self.engine.screen = self
        self.set_interval(1 / 15, lambda: self.tick())

    # ── what the engine reports ──────────────────────────────────────────────

    def add(self, line: Line, key: str = "") -> Line:
        talk = self.query_one("#talk", VerticalScroll)
        stick = talk.max_scroll_y - talk.scroll_y < 3
        if key:
            self.lines[key] = line
        before = talk.children[-1] if talk.children else None
        if not line.who and isinstance(before, Line) and not before.who:
            before.add_class("joined")          # several tool lines in a row read as one block
        talk.mount(line)
        if len(talk.children) > 400:
            talk.children[1].remove()
        if stick:
            talk.scroll_end(animate=False)
        return line

    def grow(self, line: Line) -> None:
        talk = self.query_one("#talk", VerticalScroll)
        stick = talk.max_scroll_y - talk.scroll_y < 3
        line.draw()
        if stick:
            talk.scroll_end(animate=False)

    def heard(self, kind: str, d: dict) -> None:
        if self.closing:
            return
        if self.laying:                           # for a tenth of a second its parts are being put in place
            self.set_timer(0.1, lambda: self.heard(kind, d))
            return
        if kind in ("user", "reply"):
            line = self.lines.get(d["id"])
            text = d["text"]
            if kind == "reply" and d["done"] and text:
                self.last_answer = text
            if d["done"] and not text:
                if line:
                    line.remove()
                    self.lines.pop(d["id"], None)
                return
            if line is None:
                line = self.add(Line("you" if kind == "user" else "talk", YOU if kind == "user" else TALK, flip=self.flip), d["id"])
            line.body = text or "…"
            line.style_ = DIM if kind == "user" and not d["done"] else TEXT
            line.style_ = DIM if d.get("aside") else line.style_
            line.tail = "  (not taken in)" if d.get("aside") else "  held" if d.get("held") and d["done"] else "  (stopped)" if d.get("cut") else ""
            line.spoken = 0 if kind == "reply" and not d["done"] and line.spoken is None else line.spoken
            if d["done"]:
                line.spoken = None
                self.lines.pop(d["id"], None)
            self.grow(line)
        elif kind == "tool":
            line = self.lines.get(d["id"]) or self.add(Line("", DIM, flip=self.flip), d["id"])
            mark = {"running": "…", "ok": "✓", "failed": "✗"}[d["state"]]
            line.head = f"{mark} {d['name'][:160]}" + (f"  {d['secs']:g}s" if d.get("secs", 0) >= 0.2 else "") + (f": {' '.join(d['text'].split())[:160]}" if d["state"] == "failed" else "")
            line.more = "\n".join(filter(None, (json.dumps({d.get("tool", ""): d.get("args")}, ensure_ascii=False) if d.get("args") else "", d["text"][:6000])))
            line.style_ = STOP if d["state"] == "failed" else DIM
            line.show(self.engine.settings.hood)
            self.grow(line)
        elif kind == "news":
            line = self.add(Line((d.get("who") or "new")[:6], HOLD, (f"{d['version']}  " if d.get("version") else "") + d["text"], TEXT, self.flip))
            line.add_class("news")
            if d.get("version"):
                self.banner(d["version"], d["text"])
        elif kind == "note":
            self.add(Line("", DIM, d["text"], {"error": STOP, "warn": HOLD}.get(d["level"], DIM), self.flip))
        elif kind == "restart":
            self.restart = True
            self.run_worker(self.action_quit("restart"))
        elif kind == "cleared":
            for line in list(self.query(Line)):
                line.remove()
            self.lines.clear()
            self.query_one("#welcome", Static).update(Text("A clean conversation.", style=DIM))
        elif kind == "pin":
            pin = self.query_one("#pin", Static)
            pin.update(display(str(d.get("text", "")), self.flip))
            pin.display = bool(d.get("text"))
        elif kind == "clear":
            self.query_one("#pin").display = self.query_one("#ask").display = False
            self.asking = None
        elif kind == "ask":
            self.asking = (str(d["text"]), [str(o) for o in d["options"]][:9])
            t = Text(display(self.asking[0], self.flip) + "   ", style=f"bold {TEXT}")
            for i, o in enumerate(self.asking[1], 1):
                t.append(f"{i}", style=f"bold {YOU}")
                t.append(f" {display(o, self.flip)}   ")
            box = self.query_one("#ask", Static)
            box.update(t)
            box.display = True

    # ── what is new, and what was asked for ──────────────────────────────────

    asked_at: float | None = None
    banner_until = 0.0

    def banner(self, version: str, text: str) -> None:
        """An update cannot be missed: across the whole window, for as long as it takes to read."""
        t = Text()
        t.append(f"  UPDATED TO {version}  ", style=f"bold {INK} on {HOLD}")
        t.append(f"   {time.strftime('%H:%M')}\n\n", style=DIM)
        t.append("\n".join("  " + display(x, self.flip) for x in wrap(text, max(30, self.size.width - 8))), style=f"bold {TEXT}")
        box = self.query_one("#banner", Static)
        box.update(t)
        box.display = True
        self.banner_until = time.monotonic() + 25

    def checklist(self) -> None:
        """Drawn only when the list has changed, or the window has."""
        pane, on = self.query_one("#asks"), self.engine.settings.checklist and self.size.width >= 112
        file = config_path("asks.json")
        stamp = (file.stat().st_mtime if on and file.exists() else 0, self.size.width)
        if pane.display != bool(on and stamp[0]):
            pane.display = bool(on and stamp[0])
        if not pane.display or stamp == self.asked_at:
            return
        self.asked_at = stamp
        every = asks.load()
        done, width = sum(r["state"] == "done" for r in every), pane.size.width - 6 if pane.size.width > 20 else 38
        head = Text(f"WHAT YOU ASKED FOR\n\n", style=f"bold {TEXT}")
        for row in big(f"{done}/{len(every)}"):
            head.append(row + "\n", style=f"bold {TALK}")
        cells = max(10, width)
        head.append("█" * round(cells * done / max(1, len(every))), style=TALK)
        ready = sum(r["state"] in ("ready", "working") for r in every)
        head.append("█" * round(cells * ready / max(1, len(every))), style=HOLD)
        head.append("░" * max(0, cells - round(cells * done / max(1, len(every))) - round(cells * ready / max(1, len(every)))), style="#333843")
        self.query_one("#asks-head", Static).update(head)
        t = Text()
        for state, title, color in (("working", "IN WORK NOW", YOU), ("ready", "READY, TRY IT", HOLD), ("open", "STILL TO DO", DIM), ("done", "DONE", TALK)):
            mine = [r for r in every if r["state"] == state]
            if mine:
                t.append(f"\n{title}  {len(mine)}\n\n", style=f"bold {color}")
            for r in mine:
                lines = wrap(r["text"], width - 3)
                t.append(f"{asks.MARKS[state]}  ", style=f"bold {color}")
                t.append("\n   ".join(display(x, self.flip) for x in lines) + "\n\n", style=DIM if state == "done" else f"bold {TEXT}")
        self.query_one("#asks-list", Static).update(t)

    def action_checklist(self) -> None:
        on = self.engine.settings.set("checklist", not self.engine.settings.checklist)
        self.asked_at = None
        if on and self.size.width < 112:
            self.engine.note("the list needs a wider window; it is also in the live window, Ctrl+G")

    # ── under the hood ───────────────────────────────────────────────────────

    laying = False
    flowed = 0                                    # the last event of trace.py that is on screen
    LAYOUT = 2                                    # count up when compose() changes, so an update puts the new parts in place

    def under(self) -> None:
        """In full: every event as it happens. The endless ones, sound and pieces of words, stay in the graph."""
        new = trace.since(self.flowed)
        first, self.flowed = not self.flowed, new["seq"]
        if self.engine.settings.hood != "full" or first:
            return
        for f in new["flows"][-40:]:
            what = f["what"]
            if what in trace.MERGE or what.endswith((".delta", ".added")) or "rate_limits" in what or f["a"].startswith("memory:") or f["b"].startswith("record:"):
                continue
            line = Line("", DIM, flip=self.flip)
            line.head = f"{time.strftime('%H:%M:%S', time.localtime(f['t']))} {f['a'].partition(':')[2] or f['a']} → {f['b'].partition(':')[2] or f['b']}  {what}" + (f"  {f['text'][:300]}" if f["text"] else "")
            line.style_ = STOP if not f["ok"] else DIM
            line.show("full")
            line.add_class("flow")
            self.add(line)

    def set_hood(self, how: str) -> None:
        for line in self.query(Line):
            if line.has_class("flow"):
                line.display = how == "full"
            elif line.head:
                line.show(how)
                line.draw()
        self.query_one("#talk", VerticalScroll).scroll_end(animate=False)
        self.engine.note({"off": "under the hood: hidden, except what fails", "short": "under the hood: one line for each thing it does", "full": "under the hood: everything, in full"}[how])

    def action_hood(self) -> None:
        how = HOODS[(HOODS.index(self.engine.settings.hood) + 1) % len(HOODS)]
        self.engine.settings.set("hood", how)
        self.set_hood(how)

    def renewed(self) -> None:
        """This screen is new code now (live.py): its colours, its keys, and its parts if they changed."""
        app = self.app
        for key in [k for k, s in app.stylesheet.source.items() if k[1].endswith(".CSS") and not s.is_defaults]:
            app.stylesheet.source.pop(key)
        app.stylesheet.add_source(app.CSS, read_from=(__file__, "RealTalk.CSS"), is_default_css=False)
        app.stylesheet.parse()
        for screen in app.screen_stack:
            app.stylesheet.update(screen)
        self._bindings = self._merge_bindings()
        if self.LAYOUT != self.laid:
            self.laying = True                    # from this moment, so nothing is drawn on the parts that are about to go
            self.run_worker(self.lay_again())
        for line in self.query(Line):
            line.draw()

    async def lay_again(self) -> None:
        self.laying = True
        try:
            await self._lay_again()
        finally:
            self.laying = False

    async def _lay_again(self) -> None:
        kept = [(w.who, w.color, w.body, w.style_, w.head, w.more, w.classes) for w in self.query(Line)]
        await self.recompose()
        self.laid = self.LAYOUT
        self.lines.clear()
        for i in ("#pin", "#ask", "#camera", "#hint", "#banner"):
            self.query_one(i).display = False
        self.asked_at = None
        for who, color, body, style, head, more, classes in kept:
            line = Line(who, color, body, style, self.flip)
            line.head, line.more = head, more
            line.set_classes(classes)
            self.query_one("#talk", VerticalScroll).mount(line)
        self.set_focus(None)

    # ── drawing ──────────────────────────────────────────────────────────────

    def state(self) -> tuple[str, str]:
        word, kind = self.engine.mood()
        return word, {"off": DIM, "talk": TALK, "hold": HOLD, "you": YOU, "stop": STOP}[kind]

    def tick(self) -> None:
        if self.laying:
            return
        e, s = self.engine, self.engine.settings
        self.under()
        self.checklist()
        if self.banner_until and time.monotonic() > self.banner_until:
            self.banner_until = 0.0
            self.query_one("#banner").display = False
        word, color = self.state()
        top = Text(no_wrap=True, overflow="ellipsis")
        top.append(" realtalk ", style=f"bold {INK} on {color}")
        top.append(f"  {word}", style=f"bold {color}")
        if e.muted and word != "mic closed":
            top.append("  mic closed", style=f"bold {STOP}")
        extra = [f"v{changes.version()}", s.model.removeprefix("gpt-"), s.voice, f"{s.speed:g}×"]
        if e.audience:
            extra.insert(0, "→ " + ", ".join(e.audience))
        if e.wake is not None:
            extra.append("Jessica")
        if not s.voice_on:
            extra.append("voice off")
        if e.gated and e.muted:
            extra.append("Caps Lock to talk")
        if e.camera.on:
            extra.append(f"camera {s.camera_fps}/s")
        m, sec = divmod(int(time.monotonic() - self.began), 60)
        right = " · ".join(extra) + f" · {m}:{sec:02d} "
        gap = self.size.width - top.cell_len - cell_len(right)
        if gap > 0:
            top.append(" " * gap + right, style=DIM)
        self.query_one("#top", Static).update(top)

        self.levels["you"].append(0 if e.muted else e.mic_level)
        self.levels["talk"].append(e.speaker.level)
        half = max(8, (self.size.width - 20) // 2)
        t = Text(no_wrap=True)
        for who, c in (("you", YOU), ("talk", TALK)):
            t.append(f" {who:<5}", style=f"bold {c}")
            if who == "you" and e.muted:
                t.append("closed, press Tab to talk"[:half].ljust(half), style=STOP)
            else:
                t.append("".join("▁▂▃▄▅▆▇█"[min(7, int((v / 32768) ** 0.5 * 11))] for v in list(self.levels[who])[-half:]), style=c)
            t.append("  ")
        self.query_one("#meters", Static).update(t)

        for item, line in list(self.lines.items()):
            if line.who == "talk" and item in e.speaker.received:
                now = min(1.0, e.speaker.position(item) / max(1, e.speaker.received[item] // 48))
                if line.spoken is None or abs(now - line.spoken) > .01:
                    line.spoken = now
                    line.draw()
        for i, lit in (("#b-mute", STOP if e.muted else YOU), ("#b-hold", HOLD if e.hold else ""), ("#b-camera", TALK if e.camera.on else ""), ("#b-hears", YOU if e.audience else ""),
                       ("#b-stop", TALK if e.speaker.speaking else "")):
            b = self.query_one(i, Button)
            label = {"#b-hears": f"{e.audience[0] if len(e.audience) == 1 else len(e.audience)} hears all" if e.audience else "Heard by nobody", "#b-mute": "Open mic" if e.muted else "Mute", "#b-hold": "Release" if e.hold else "Hold"}.get(i, b.label)
            if (b.lit, b.label) != (lit, label):
                b.lit, b.label = lit, label
                b.draw()
        # in a narrow window the buttons with the least use give way; their keys still work
        buttons, room = {b.id: b for b in self.query(Button)}, self.size.width - 2
        hide = set()
        for i in ("b-camera", "b-look", "b-graph", "b-settings", "b-stop", "b-hold", "b-agents", "b-quick"):
            if sum(b.room for k, b in buttons.items() if k not in hide) <= room:
                break
            hide.add(i)
        for k, b in buttons.items():
            if b.display == (k in hide):
                b.display = k not in hide
        box = self.query_one("#camera", Static)
        show = self.preview and e.camera.on and self.size.width > 110
        box.display = show
        if show:
            box.update(self.picture(e.camera.preview) if e.camera.preview else Text("opening the camera…", style=DIM))

    def picture(self, rgb: bytes) -> Text:
        t = Text(no_wrap=True)
        px = lambda x, y: "#%02x%02x%02x" % tuple(rgb[(y * cam.W + x) * 3: (y * cam.W + x) * 3 + 3])
        for y in range(0, cam.H, 2):
            for x in range(cam.W):
                t.append("▀", style=f"{px(x, y)} on {px(x, y + 1)}")
            t.append("\n")
        return t

    # ── keys ─────────────────────────────────────────────────────────────────

    def on_key(self, e: events_.Key) -> None:
        """Single keys work only while nothing is being typed; any other letter starts typing."""
        if self.focused is not None:
            return
        c = e.character or ""
        composer = self.query_one("#composer", Composer)
        draft = bool(composer.text)
        if e.key == "escape":
            self.do(self.engine.halt())
        elif e.key == "enter":
            if draft:
                text, composer.text = composer.text.strip(), ""
                self.entered(text)
            else:
                self.do(self.engine.set_hold(False))
        elif c == " " and not draft:
            self.do(self.engine.set_hold(not self.engine.hold))
        elif self.asking and c.isdigit() and 0 < int(c) <= len(self.asking[1]):
            answer = self.asking[1][int(c) - 1]
            self.asking = None
            self.query_one("#ask").display = False
            self.engine.answer(answer)
        elif c in ("v", "V") and not draft:
            self.action_camera()
        elif c in ("l", "L") and not draft:
            self.action_hears()
        elif c in ("u", "U") and not draft:
            self.action_hood()
        elif c in ("c", "C") and not draft:
            self.action_checklist()
        elif c in ("b", "B") and not draft:
            self.preview = not self.preview
        elif c in ("-", "+", "=") and not draft:
            if not self.engine.camera.on:
                self.engine.note("the camera is off; V turns it on")
            else:
                i = FPS_STEPS.index(self.engine.settings.camera_fps) + (-1 if c == "-" else 1)
                self.do(self.engine.change("camera_fps", FPS_STEPS[max(0, min(i, len(FPS_STEPS) - 1))]))
        elif c == "?" and not draft:
            self.app.push_screen(HelpBox())
        elif e.key == "backspace" and draft:
            composer.focus()
            composer.move_cursor(composer.document.end)
            composer.action_delete_left()
        elif c and c.isprintable():
            composer.focus()
            composer.move_cursor(composer.document.end)
            composer.insert(c)
        else:
            return
        e.stop()

    def on_paste(self, e: events_.Paste) -> None:
        if self.focused is None:
            composer = self.query_one("#composer", Composer)
            composer.focus()
            composer.move_cursor(composer.document.end)
            composer.insert(e.text)
            e.stop()

    def matching(self, text: str) -> list[tuple[str, str]]:
        every = {**COMMANDS, **{"/" + k: v[0] + (f" ({v[1]})" if v[1] else "") for k, v in ACTIONS.items()}}
        return [(k, v) for k, v in every.items() if k.startswith(text)]

    @on(TextArea.Changed)
    def drafting(self, e: TextArea.Changed) -> None:
        text = e.text_area.text
        hint = self.query_one("#hint", Static)
        t = Text(no_wrap=True, overflow="ellipsis")
        if text.startswith("/") and " " not in text:
            for i, (k, v) in enumerate(self.matching(text)[:4]):
                t.append(k, style=f"bold {YOU}" if i == 0 else TEXT)
                t.append(f" {v}    ", style=DIM)
        elif self.flip and is_hebrew(text):
            t.append(display(text.replace("\n", " ⏎ "), True), style=DIM)     # the typing line itself is drawn backwards by most terminals
        hint.display = bool(t.plain)
        hint.update(t)

    def do(self, coro) -> None:
        async def safely():
            try:
                await coro
            except (ValueError, RuntimeError, OSError) as why:          # said to the user in words
                self.engine.note(str(why) or type(why).__name__, "error")
            except Exception as why:
                health.report(why, "something done on the screen")
        self.run_worker(safely(), exit_on_error=False)

    def entered(self, text: str) -> None:
        self.do(self.obey(text))

    async def obey(self, text: str) -> None:
        e = self.engine
        if text.startswith(":") and len(text) > 1:
            out = await e.tools.run("relay", {"text": text[1:].strip()})
            e.note(out["text"], "info" if out["ok"] else "error")
            return
        if not text.startswith("/"):
            await e.type(text)
            return
        name, _, rest = text[1:].partition(" ")
        rest = rest.strip()
        if name in ACTIONS or name == "quick":
            if name == "quick":
                name, _, rest = rest.partition(" ")
            await self.quick(name, rest)
        elif name in ("voice", "speed", "model", "effort"):
            if not rest:
                raise ValueError(f"{name} is {getattr(e.settings, name)}" + (f"; it can be {', '.join(map(str, CHOICES[name]))}" if name in CHOICES else ""))
            e.note(await e.change(name, rest))
        elif name == "set":
            key, _, value = rest.partition(" ")
            if not value:
                e.note("  ".join(f"{k}={v}" for k, v in e.settings.values.items()))
            else:
                e.note(await e.change(key, value.strip()))
        elif name == "revert":
            e.note((await e.command({"cmd": "revert", "key": rest}))["text"])
        elif name in ("caps", "jessica"):
            key = {"caps": "caps_gate", "jessica": "wake_word"}[name]
            e.note(await e.change(key, rest or (not getattr(e.settings, key))))
        elif name in ("say", "context", "event"):
            if not rest:
                raise ValueError(f"/{name} needs some text")
            await getattr(e, name)(rest)
        elif name == "relay":
            await self.obey(":" + rest)
        elif name == "soft":
            await e.set_soft(not e.soft)
        elif name == "asks":
            self.action_checklist()
        elif name == "hood":
            how = rest or HOODS[(HOODS.index(e.settings.hood) + 1) % len(HOODS)]
            e.settings.set("hood", how)
            self.set_hood(how)
        elif name == "ways":
            from . import ways
            e.note("\n".join(f"{w['name']}({', '.join(w['params'])}) in {w['app']}: {w['about']}. {w.get('uses', 0)} uses" + (f", best {w['best']}s, first time {w['first']['secs']}s" if w.get("best") and w.get("first") else "") for w in ways.load().values()) or "nothing learned yet")
        elif name == "tidy":
            e.note(await e.tidy())
        elif name == "copy":
            await e.tools.quick.run("clipboard_copy", [self.last_answer])
            e.note("copied its last answer" if self.last_answer else "there is no answer to copy yet")
        elif name in ("mute", "hold", "stop", "new", "look", "camera", "reconnect", "help", "quit", "agents", "graph", "hears"):
            await self.run_action(name)
        else:
            raise ValueError(f"there is no /{name}; /help shows the keys")

    async def quick(self, name: str, rest: str) -> None:
        args = [rest] if rest else []
        if name in ("ui_set", "show_element"):
            args = rest.split()
        elif name == "desktop_file" and rest:
            args = rest.split(" ", 1)
        elif name == "remind_set" and "," in rest:
            args = [p.strip() for p in rest.split(",", 1)]
        out = await self.engine.command({"cmd": "quick", "action": name, "args": args})
        self.engine.note(("✓ " if out["ok"] else "✗ ") + out["text"], "info" if out["ok"] else "error")

    # ── actions ──────────────────────────────────────────────────────────────

    def action_mute(self) -> None:
        self.do(self.engine.set_muted(not self.engine.muted))

    def action_soft(self) -> None:
        self.do(self.engine.set_soft(not self.engine.soft))

    def action_voice(self) -> None:
        async def turn():
            on = not self.engine.settings.voice_on
            await self.engine.change("voice_on", on)
            self.engine.note("you hear it again" if on else "you do not hear it now; it goes on, and writes here")
        self.do(turn())

    def action_hold(self) -> None:
        self.do(self.engine.set_hold(not self.engine.hold))

    def action_stop(self) -> None:
        self.do(self.engine.halt())

    def action_look(self) -> None:
        async def look():
            out = await self.engine.tools.quick.run("screenshot")
            if not out["ok"]:
                raise RuntimeError(out["text"])
            await self.engine.picture(out["image"], "This is my screen right now. Tell me briefly what matters on it.")
            await self.engine.respond()
        self.do(look())

    def action_camera(self) -> None:
        self.do(self.engine.set_camera(not self.engine.camera.on))

    def action_palette(self) -> None:
        def ran(got):
            if got:
                self.do(self.quick(*got))
        self.app.push_screen(Palette(), ran)

    def action_settings(self) -> None:
        async def apply(got):
            for k, v in (got or {}).items():
                await self.engine.change(k, v)
        self.app.push_screen(SettingsBox(self.engine), apply)

    def action_agents(self) -> None:
        self.app.push_screen(AgentsBox(self.engine))

    def action_graph(self) -> None:
        self.do(execute("open", self.engine.view.url))

    unhear_at = 0.0

    def action_hears(self) -> None:
        """Like the mic switch, but for the others: everything you say, or only what you hand over."""
        every = events.listeners()
        if not every:
            self.engine.note("nobody else is connected. Connect an agent from Ctrl+A, or with: realtalk connect NAME --agent AGENT")
            return
        want = "asked" if any(r["gets"] == "all" for r in every) else "all"
        if want == "asked" and time.monotonic() - self.unhear_at > 6:              # a key pressed by accident must not make anybody deaf
            self.unhear_at = time.monotonic()
            self.notify(f"{', '.join(r['name'] for r in every if r['gets'] == 'all')} will stop hearing you. Press L again to do it.", severity="warning", timeout=6)
            return
        self.unhear_at = 0.0
        for r in every:
            events.hears(r["name"], want)
        names = ", ".join(r["name"] for r in every)
        self.engine.note(f"{names}: hears everything you say" if want == "all" else f"{names}: hears only what you hand over")

    def action_help(self) -> None:
        self.app.push_screen(HelpBox())

    def action_new(self) -> None:
        self.do(self.engine.new())

    def action_reconnect(self) -> None:
        self.do(self.engine.reconnect())

    def action_typing(self) -> None:
        composer = self.query_one("#composer")
        self.set_focus(None if self.focused is composer else composer)

    def action_page(self, by: int) -> None:
        talk = self.query_one("#talk")
        talk.scroll_page_down() if by > 0 else talk.scroll_page_up()

    def action_scroll(self, by: int) -> None:
        self.query_one("#talk").scroll_relative(y=by * 2, animate=False)

    async def action_copy_or_quit(self) -> None:
        picked = self.get_selected_text()
        if picked:
            await self.engine.tools.quick.run("clipboard_copy", [picked])
            self.clear_selection()
            self.engine.note("copied")
        elif time.monotonic() - self.leave_at < 4:
            await self.action_quit("Ctrl+C twice")
        else:                                              # somebody who wanted to copy closed the whole thing, and did not know why it was gone
            self.leave_at = time.monotonic()
            self.notify("Nothing is selected, so nothing was copied. Press Ctrl+C again to close realtalk.", severity="warning", timeout=4)

    leave_at = 0.0

    async def action_quit(self, how: str = "Ctrl+Q or /quit") -> None:
        self.closing = True
        self.app.how = how
        self.server.close()
        try:
            await asyncio.wait_for(self.engine.close(), 0.5)
        except Exception:
            pass                    # leaving must always work; the helpers stop by themselves
        self.app.exit("restart" if self.restart else None)


class RealTalk(App):
    broke: collections.deque = collections.deque(maxlen=30)
    how = ""                                              # how it was closed

    def _handle_exception(self, error: Exception) -> None:
        """One thing on the screen that fails is reported, and the rest goes on. Only if it fails without end does the screen start anew."""
        now = time.monotonic()
        self.broke.append(now)
        health.report(error, "the screen")
        if len(self.broke) == self.broke.maxlen and now - self.broke[0] < 5:
            self._exit_renderables.clear()
            self.exit("again", return_code=0)

    TITLE = "realtalk"
    ENABLE_COMMAND_PALETTE = False
    CSS = f"""
    Screen {{ background: {INK}; color: {TEXT}; }}
    #top {{ height: 1; }}
    #middle {{ height: 1fr; margin: 1 0 0 0; }}
    #talk {{ width: 1fr; padding: 0 2; scrollbar-size-vertical: 1; scrollbar-color: #333843; scrollbar-background: {INK}; }}
    #welcome {{ margin-bottom: 1; }}
    .turn {{ margin-bottom: 1; }}
    .side {{ margin-bottom: 1; }}
    .side.joined, .flow {{ margin-bottom: 0; }}
    #banner {{ height: auto; margin: 1 0 0 0; padding: 1 1; background: {PANEL}; border-left: thick {HOLD}; border-right: thick {HOLD}; }}
    #asks {{ width: 48; padding: 0 2 0 3; margin-left: 1; background: {PANEL}; scrollbar-size-vertical: 1; scrollbar-color: #444b58; scrollbar-background: {PANEL}; }}
    #asks-head {{ margin: 1 0 0 0; }}
    .news {{ background: {PANEL}; border-left: thick {HOLD}; padding: 0 1; }}
    #camera {{ width: {cam.W}; height: {cam.H // 2}; margin: 0 1; }}
    #pin, #ask {{ height: auto; max-height: 4; padding: 0 2; background: {PANEL}; margin-top: 1; }}
    #meters {{ height: 1; margin: 1 0; }}
    #composer {{ height: auto; max-height: 8; padding: 0 2; background: {PANEL}; border: none; }}
    #hint {{ height: 1; padding: 0 2; }}
    #buttons {{ height: 1; margin: 1 0 0 1; }}
    .button {{ width: auto; padding: 0 1; margin-right: 1; background: {PANEL}; }}
    .button:hover {{ background: #2a2f39; }}
    ModalScreen {{ align: center middle; background: {INK} 60%; }}
    #box {{ width: 80; max-width: 94%; height: auto; max-height: 90%; background: {PANEL}; padding: 1 2; }}
    #box.tall {{ width: 116; height: 90%; }}
    #box.tall OptionList {{ height: 1fr; max-height: 100%; }}
    #about {{ height: 1fr; margin-bottom: 1; scrollbar-size-vertical: 1; }}
    #box OptionList > .option-list--option-highlighted, #box OptionList:focus > .option-list--option-highlighted {{ background: #303744; color: {TEXT}; text-style: bold; }}
    #box-title {{ text-style: bold; margin-bottom: 1; }}
    #box-foot {{ margin-top: 1; }}
    #box Input {{ border: none; height: 1; padding: 0 1; background: {INK}; margin-bottom: 1; }}
    #box OptionList {{ border: none; height: auto; max-height: 22; background: {PANEL}; padding: 0; scrollbar-size-vertical: 1; scrollbar-color: #444b58; scrollbar-background: {PANEL}; }}
    """

    def __init__(self, engine: Engine):
        super().__init__()
        self.engine = engine

    def on_mount(self) -> None:
        self.register_theme(Theme(name="realtalk", primary=TALK, secondary=YOU, accent=YOU, error=STOP, warning=HOLD, foreground=TEXT,
                                  background=INK, surface=PANEL, panel=PANEL, dark=True))
        self.theme = "realtalk"
        self.push_screen(Main(self.engine))
