# The browser: out of sight, or the user's own

`realtalk web` is the same few words for both places, for realtalk itself and for any agent.

```bash
realtalk web open edition.cnn.com/world        # an address, or words to search for. Says what is on the page, with numbers and addresses
realtalk web look israel                       # only what has these words
realtalk web read URL URL URL                  # whole articles, all at the same time (three from CNN: two seconds)
realtalk web click 17                          # a number from the last look, or the words on it
realtalk web type 4 "haifa" --enter
realtalk web scroll down | back
realtalk web show [URL]                        # to the user's own Chrome, and go on there
realtalk web hide                              # back out of sight, with the page that is open there now
realtalk web close
```

**Out of sight** is a Chrome without a window, with a profile of its own: none of the user's logins, nothing on their screen, nothing
moved. Each session has its own tab: realtalk is `me`, a helper is its task id, anything else says `--session NAME`. It ends by itself
ten minutes after the last use. It does not pretend to be anything else, so some sites (Sky News is one) do not let it in. Then it says so.

**The user's own browser** is read by the names on the screen (accessibility), so nothing has to be installed or allowed in it. The whole
page is read without scrolling, and the mouse is not moved. When realtalk itself shows a page it comes to the front, since the user asked
to see it. When an agent does, it does not. Only an agent that is working on a task from the user may; others are refused.

**It can be seen.** A page read out of sight is on a small card in the corner of the screen, with a light going over it. A click on the card
opens that page in the browser. A page or window that realtalk reads on the screen gets the same light on itself. Both let every click
through (except the card) and are off with `realtalk set magic false`.

## The agent in the background

The `helper` tool of the model starts Claude Code with Opus 5.6 on its lowest effort (`helper_model`, `helper_effort`), gives it the user's
words, and goes on talking. The answer comes back by itself (`desk.py`), with the files it made, and `more` goes on with the same agent.
The user's own settings and guards stay in force for it. "Stop everything" ends it; "stop" only stops realtalk.
