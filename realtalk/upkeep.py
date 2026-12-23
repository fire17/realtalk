"""Seeing it through: what the user asked for is finished, or they are told it is not.

Once, asked for five articles in a document, realtalk said "I am starting", "waiting for it to finish" and "it is
still running", and nothing was running. A reply without a tool call ends the turn, and a word from the user in the middle
ended the work. So when a reply ends and work is open, or the reply promises some, it is looked at on the side: is it
there, did the user stop it, or is something missing? If something is, the next step is asked for, a few times without
progress at most; then the user is told how far it got.
"""
from __future__ import annotations

import re

HANDS = ("script", "computer", "known_way")
WITHOUT_PROGRESS, LOOKS = 3, 40

PROMISE = re.compile(r"(מתחיל|ממשיך|מתקדם|אטפל|מטפל|עובד על|עובדת על|עדיין רץ|רץ ברקע|מחכים|מחכה ל|תן לי רגע|תני לי רגע|רגע אחד|אעשה|אמשיך|אתחיל|בדרך|"
                     r"\b(i ?.?ll|i will|i ?.?m (on|start|work|go|do|look|open|continu)\w*|let me|starting|working on|on it|still running|in progress|one moment|give me a (sec|second|moment)|keep going)\b)", re.I)
STOP = re.compile(r"(תעצור|תעצרי|עצור|נעצור|לעצור|תפסיק|תפסיקי|להפסיק|נפסיק|עזוב את זה|תעזוב את זה|תבטל|\bstop\b|\bcancel\b|\babort\b|leave it\b|forget it\b)", re.I)
ALL = re.compile(r"(הכל|הכול|את זה|עכשיו|\b(everything|it|that|this|all|now)\b)", re.I)

LOOK = """You see the last minutes between a user and a voice assistant that does things on the user's Mac, and what its tools returned.
{background} If the assistant says it is working, waiting for something to finish, or going on, and that is not in the line before, it is not true: the work is unfinished.
Where does what the user asked for last stand? Believe what the tools returned, not what the assistant says. Answer with one line that begins with one of these words:
done: it is there, or it was only talk and nothing is owed (a word like "okay" or "nice" ends nothing)
  (a page out of the user's sight is not "open" or "playing" for them: asked to open, show or play something, it is done when `show` put it on their screen)
stopped: the user said to stop it, or to leave it
waiting: the last thing the assistant said is a question to the user, and it cannot go on without the answer
unfinished: what is still missing, and then the one next step
If the user stopped something and later asked for it again, it is asked for."""

NOBODY = "Nothing is running now, and nothing is running in the background."
HELPERS = "Working in the background now, and really: {names}. What they were given is not missing; it comes by itself. Nothing else is running."

GO_ON = """What the user asked for is not finished, and nobody is doing it now. {missing}
Take the next step now: call a tool in this reply. If a script did not work, go by hand with `computer`, one step at a time; if you do not know what is on the screen, look first. If what is in the way is a choice that is the user's (a profile, an account, a person, a payment), ask them now, in one short question with the names on the screen, instead. Otherwise say nothing before it. Go on step by step until it is all there."""
GIVE_UP = """What the user asked for is not finished, and several tries brought nothing new. {missing}
Tell the user now, in one or two short sentences: how far it got, and what is in the way. Do not say that anything is running or that you are going on."""


def stops(text: str) -> bool:
    """The user ends what is going on. Not: a request that happens to have the word in it."""
    return any(STOP.search(part) and (len(part.split()) <= 3 or len(part.split()) <= 8 and ALL.search(part)) for part in re.split(r"[.,!?;:\n]+", text))


def and_then(text: str) -> bool:
    """"Stop, take me home": it ends what is going on, and asks for something."""
    return any(len(part.split()) > 1 and not STOP.search(part) for part in re.split(r"[.,!?;:\n]+", text))


def everything(text: str) -> bool:
    """Stop, and also what runs in the background."""
    return bool(re.search(r"הכל|הכול|\b(everything|all of it|all)\b|ברקע|background", text, re.I))


def promises(text: str) -> bool:
    return bool(PROMISE.search(text))
