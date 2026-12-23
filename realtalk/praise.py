"""Thanks shows an angel and praise shows a heart, by code: no reply is spent on it."""
from __future__ import annotations

import re

PRAISE = ("מדהים", "נייס", "מטורף", "יפה", "איזה כיף", "מעולה", "אלוף", "אדיר", "וואו", "כל הכבוד", "אהבתי", "אוהב אותך", "נדיר", "פצצה", "מושלם",
          "nice", "amazing", "awesome", "wow", "great job", "love it", "perfect", "love you", "you are the best", "youre the best", "well done",
          "beautiful", "brilliant", "genius", "incredible")
THANKS = ("תודה רבה", "תודה", "thanks", "thank you")
HOLD = ("המתן", "המתנה", "hold", "hold on", "wait")
RELEASE = ("שחרר", "שיחרור", "שחרור", "תשחרר", "release")
CLOSE = ("hashtag", "האשטג", "האשטאג")
NEVER_MIND = ("never mind", "nevermind", "עזוב", "עזבי", "עזוב את זה", "לא משנה", "לא חשוב", "בעצם לא")
FILLERS = ("בבקשה", "please", "עכשיו", "now")


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]+", " ", re.sub(r"['’`׳]", "", (text or "").lower())).split())


def emoji_for(text: str) -> list[str]:
    t = f" {_plain(text)} "
    out = []
    if len(t.split()) <= 8 and any(f" {w} " in t for w in THANKS):
        out.append("😇")
    if any(f" {w} " in t for w in PRAISE):
        out.append("❤️")
    return out


def command(text: str) -> str:
    """A turn that is ONLY a command word: 'hold', 'release', 'close', 'never mind' or ''. A sentence containing one is just a sentence."""
    t = " ".join(w for w in _plain(text).split() if w not in FILLERS)
    return next((name for name, words in (("hold", HOLD), ("release", RELEASE), ("close", CLOSE), ("never mind", NEVER_MIND)) if t in words), "")
