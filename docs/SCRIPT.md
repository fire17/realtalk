# Scripts

Many actions in one go, in a language any agent already knows: Python, with only the words below. It is read and carried out by realtalk, never by Python itself:
no import, no files, no shell, no attributes apart from a few on text. So it can do what realtalk can do, and nothing else.

```python
def message(who, text):
    "Opens a person's chat and puts the words in the field, without sending."
    open_app("WhatsApp")
    click("Search", "חיפוש")          # the first of these names that is there
    type(who, into="Search")
    click(who)
    type(text, into="Compose message")
    expect(text)                       # checks itself

message("Dana", "on my way")
```

Things are named by the words on them. Every step checks that it hits exactly one thing; if two fit, the script stops and the user is asked. What sends, deletes or
pays needs `asked=True`, and only when the user asked for exactly that.

## Running one

```bash
realtalk run message.txt               # or - for stdin. Prints what came out, or where it stopped and what is on the screen
realtalk run --background watch.txt    # goes on by itself; the user is told how it ended
realtalk jobs                          # what is running
realtalk macros                        # the functions it has learned
```

By voice it is the same: the model writes the script. A script in the foreground has two minutes, one in the background an hour. Escape stops the one in front.

## What it learns

A `def` that was called and worked is kept in `~/.realtalk/macros.py`, a file anybody can read, and is a word of the language from then on. `expect(...)` at its end is how it
checks itself. If it stops working, whoever used it is told where, and writes it anew under the same name; the old one stays in `macros-before.jsonl`. After three failures in a
row it is not offered any more. The short ways realtalk learns by itself (`realtalk ways`) can be called by name too.

## The words

| Word | What it does |
|---|---|
| `open_app(name)` | opens it, or brings it to the front; everything after this happens in it |
| `click(target, *or_these, pick=None, times=1, button='left', held=None, asked=False)` | clicks the one thing with these words; more names = the first that is there. pick = then choose this in the menu that opens. button right, middle; times 2, 3; held "cmd", "shift". asked=True only if the user asked for exactly this sending, deleting or paying |
| `right_click(target, pick=None, asked=False)` | opens its menu, and chooses `pick` in it |
| `type(text, into=None, replace=False, enter=False)` | writes text into a field, or where the cursor is. enter=True presses return after it |
| `press(keys, times=1)` | a key or keys together: "return", "escape", "cmd+f", "down" |
| `scroll(where=None, way='down', amount='page', until=None)` | scrolls one part of the window: its name, its side, or something in it. amount little, page, end. until = words to look for |
| `hover(target)` | rests the mouse on it |
| `drag(what, to=None, right=0, down=0)` | drags one thing onto another, or by so many points |
| `select(text=None, inside=None)` | marks words in a field, or all of it; typing then replaces them, press("cmd+c") copies them |
| `focus(target)` | puts the cursor in a field |
| `choose(option, menu)` | opens a pop-up menu and picks an option |
| `set(target, value)` | a checkbox or switch on or off (True, False), a slider to a number |
| `menu(*path)` | the menu bar: menu("File", "New Window") |
| `window(how='list', title=None)` | list, focus, left, right, full, fullscreen, minimize or close a window of this app |
| `see(text)` | True if these words are on the screen now |
| `look(kind='')` | a list of everything in the window, in order, each with its kind: button "Updates", field "Search" = "Dana". kind = only these: button, field, link, checkbox, heading |
| `find(text='')` | a list of everything on screen that contains these words |
| `read(target=None)` | all the text of one thing; without a target, all of the window's main part |
| `selected()` | the text that is marked right now |
| `expect(text, secs=6)` | checks that these words come up; if not, the script stops here and says so |
| `wait(for_, secs=20)` | waits so many seconds, or until these words come up (as long as secs, up to an hour in the background) |
| `wait_gone(text, secs=60)` | waits until these words are no longer on the screen |
| `quick(action, *args)` | any quick action: quick("emoji", "💜"), quick("volume", 30), quick("open_url", "…") |
| `ask_agent(who, task)` | gives an agent work; its answer comes back by itself, later |
| `tell(text)` | a short line for the user in realtalk while the script goes on. It is not in the app, and it is not the result: the result is the last line of the script |

Also: `if`, `for`, `while`, `try`/`except`, `def`, `return`, f-strings, lists, dicts, comparisons, arithmetic, and `len str int float range min max sorted list round abs sum any all enumerate
zip reversed`. On text: `.lower() .upper() .strip() .split() .replace() .startswith() .endswith() .join() .title() .count() .find()`. The last line of a script is its result.
