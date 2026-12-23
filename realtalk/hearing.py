"""Was that really said? The transcriber writes something even for a cough or a door, and it must not count as a turn.

Three kinds of such text are known from real evenings here and in mini-mouth: its own boilerplate, our hint to it read
back (even translated), and a few letters in a language the user does not speak. Anything longer or unsure is the user.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

BOILERPLATE = ("you will receive additional context", "additional context instructions", "do not include it in the final transcription", "thank you for watching", "thanks for watching",
               "subtitles by", "please subscribe", "transcribed by", "amara org", "תודה שצפיתם", "כתוביות על ידי")
HINT = ("in hebrew and english only", "switching between them mid sentence", "transcribe hebrew in hebrew letters", "בעברית ובאנגלית בלבד", "מחליף ביניהם באמצע המשפט", "מחליפים ביניהן באמצע המשפט", "תמלל עברית באותיות עבריות")
# "the speech is in English", said by nobody: the hint boiled down to one line
ABOUT = re.compile(r"(הדיבור|הדובר|הדוברת|השפה|השיחה|the (speech|speaker|language|audio|conversation))( הוא| היא| מדבר| מדברת| is| talks| speaks)?( in)? ב?(עברית|אנגלית|hebrew|english)( (and|or|או) | ו)?(ב?(עברית|אנגלית)|hebrew|english)?( בלבד| only)?")
COMMON = set("""the a an and or but so if to of in on at for with from by is are was were be been am do does did have has had not no yes ok okay hi hello hey bye thanks thank please what when where who
why how which this that these those it its i you he she we they me him her us them my your his our their can could will would should may might must just now then here there also very really good bad fine
great sure right wrong stop go come wait listen tell say said talk speak mute unmute volume louder quieter again more less open close show send next back up down one two three four five six seven eight nine
ten done cool nice wow continue cancel never mind release hold hashtag jessica lab agent agents""".split())


def plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]+", " ", (text or "").lower().replace("'", "")).split())


def not_speech(text: str, hint: str = "") -> str:
    """Why this is not something the user said, or '' if it is."""
    t = plain(text)
    if not t:
        return "nothing"
    if any(x in t for x in BOILERPLATE):
        return "the transcriber's own words"
    words, given = t.split(), set(plain(hint).split())
    if any(x in t for x in HINT) or ABOUT.fullmatch(t) or len(words) >= 5 and given and sum(w in given for w in words) / len(words) > 0.9:
        return "our hint read back"
    if len(words) <= 3 and len(t) <= 25 and not re.search(r"[\u0590-\u05ff0-9]", t) and not any(w in COMMON for w in words):
        if not re.fullmatch(r"[a-z ]+", t):
            return "another language"           # letters he does not use at all
        if len(words) == 1 and len(t) <= 2:
            return "a sound"
    return ""


def echo_of(text: str, said: str) -> str:
    """Our own words, heard after we had finished saying them. Only what is nearly the same: a person often repeats a word of ours."""
    words, ours = plain(text).split(), plain(said).split()
    if len(words) < 4 or not ours:
        return ""
    back = sum(any(w == o or len(w) > 2 and SequenceMatcher(None, w, o).ratio() > 0.74 for o in ours) for w in words) / len(words)
    return "our own words coming back" if back >= 0.75 else ""


# what is about realtalk itself, or said to whoever repairs it: the lab gets it even when it gets nothing else
ABOUT_US = re.compile(r"מעבדה|המוח\b|ריל ?טוק|ריאל ?טוק|תקלה|תקלות|באג|קטיעות|לא עובד|\b(the|a) lab\b|\blab\b|\breal ?talk\b|\bbugs?\b|glitch|\bbroken\b|(doesn|does not|not|isn).{0,4} work", re.I)


def about_us(text: str) -> bool:
    return bool(ABOUT_US.search(text))


# after "do not listen for a moment": the words that call it back
BACK = re.compile(r"(תקשיב|תקשיבי|תקשיבו)( \w+){0,2} (לי|לנו|שוב|עכשיו|אלי|אליי|אלינו)|(תחזור|תחזרי|חזור|חזרי|תמשיך|תמשיכי)( \w+){0,2} (להקשיב|אלי|אליי|אלינו)|(אתה|את) (שומע|שומעת|איתי|איתנו|מקשיב|מקשיבה)|"
                  r"\b(תתחיל|תתחילי|תמשיך|תמשיכי|תחזור|תחזרי|אפשר|תוכל|תוכלי) (שוב )?להקשיב\b|\blisten( \w+){0,2} (me|us|again|now)\b|\b(start|keep|resume) listening\b|\bare you (there|listening|with (me|us))\b|\b(do|can) you hear (me|us)\b|\bcome back\b")
NAMES = re.compile(r"^(היי |hey |הי )?(ג ני|גני|גיני|ג יני|genie|jenny|jeanie|realtalk|real talk|ריל טוק|ריאל טוק|jessica|ג סיקה)$")


# "do not listen to us now" has "listen to us now" in it, and that used to wake it
AWAY = re.compile(r"\bאל ?(תקשיב|תקשיבי|תקשיבו|להקשיב)( \w+){0,2}( (לי|לנו|אלינו|עכשיו|רגע|יותר|שוב|כרגע)|$)|\b(לא|די|נפסיק|תפסיק|תפסיקי|להפסיק|הפסק|הפסיקי)( \w+)? (להקשיב|תקשיב)( \w+){0,2}( (לי|לנו|אלינו|עכשיו|רגע|יותר|שוב|כרגע)|$)|"
                  r"\b(don t|do not|dont|stop|quit|no more|without) listen(ing)?( \w+){0,2}( (us|me|now|moment|second|minute|while|anymore|more)|$)|^(\w+ ){0,4}(soft mute|השתקה רכה)$")


def sends_away(text: str) -> bool:
    """The user asks it not to listen for now."""
    return any(len(part.split()) <= 10 and AWAY.search(plain(part.replace("'", " ").replace("’", " ").replace("׳", " "))) for part in re.split(r"[.,!?;\n]+", text))


def calls_back(text: str) -> bool:
    """Short, and to us. "Listen, this is..." in the middle of a talk between people is not a call."""
    t = plain(text.replace("'", " ").replace("׳", " "))
    named = re.search(r"\b(ג ני|גני|גיני|ג יני|genie|jenny|realtalk|real talk|ריל טוק|ריאל טוק)\b", t)
    return not sends_away(text) and len(t.split()) <= (14 if named else 7) and bool(BACK.search(t) or NAMES.search(t))


# words that mean "let me in", however short
STOPS = set("""stop wait no hold pause quiet enough shut cancel hey jessica listen what sorry hashtag release
תעצור עצור תעצרי רגע די לא שקט חכה חכי תפסיק תפסיקי מספיק שנייה שניה היי תקשיב תקשיבי מה סליחה עזוב עזבי המתן המתנה האשטג""".split())


def over_us(text: str, saying: str, more: bool) -> str:
    """Said while we were speaking `saying`: why it is no reason to stop, or ''. `more` = we still have something to say."""
    words, ours = plain(text).split(), plain(saying).split()
    if not words or any(w in STOPS and (len(words) <= 2 or w not in ours) for w in words[:3]):
        return ""
    asked = "?" in saying[-90:] and not more                     # an answer often repeats the question
    back = sum(any(w == o or len(w) > 1 and o.startswith(w) or len(w) > 2 and SequenceMatcher(None, w, o).ratio() > 0.74 for o in ours) for w in words) / len(words)
    if back >= 0.6 and not (asked and len(words) <= 4):
        return "our own words coming back"
    if more and len(words) <= 2:
        return "a word in passing"                               # nice, yes, hm: people go on talking over those
    return ""
