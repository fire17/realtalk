"""Understands when you mean. Hebrew and English: "in 20 minutes", "מחר ב-9", "every day at 8", "ביום ראשון בערב".

On this Mac's own time zone. Times it cannot resolve raise
Unparsed; it never guesses.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


def _zone():
    name = os.environ.get("TZ") or os.path.realpath("/etc/localtime").partition("zoneinfo/")[2]
    try:
        return ZoneInfo(name)
    except Exception:
        return datetime.now().astimezone().tzinfo


TZ = _zone()


def now_tz():
    return datetime.now(TZ)


def human_when(dt, now=None):
    now = now or now_tz()
    d = dt - now
    secs = int(d.total_seconds())
    if abs(secs) < 60:
        rel = "now"
    else:
        a = abs(secs)
        h, m = divmod(a // 60, 60)
        dd, h = divmod(h, 24)
        parts = ([str(dd) + "d"] if dd else []) + ([str(h) + "h"] if h else []) + ([str(m) + "m"] if m or not (dd or h) else [])
        rel = ("in %s" if secs > 0 else "%s ago") % " ".join(parts)
    day = "today" if dt.date() == now.date() else "tomorrow" if dt.date() == (now + timedelta(days=1)).date() else dt.strftime("%a %d.%m")
    return "%s %s (%s)" % (day, dt.strftime("%H:%M"), rel)


HE_DAYS = {"ראשון": 6, "שני": 0, "שלישי": 1, "רביעי": 2, "חמישי": 3, "שישי": 4, "שבת": 5,
           "א": 6, "ב": 0, "ג": 1, "ד": 2, "ה": 3, "ו": 4}
EN_DAYS = {"monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2, "thursday": 3, "thu": 3,
           "thur": 3, "thurs": 3, "friday": 4, "fri": 4, "saturday": 5, "sat": 5, "sunday": 6, "sun": 6}
# a single-letter Hebrew day (א׳..ו׳) counts ONLY with its apostrophe — bare "ב" is the preposition of "ב-8"
HE_DAY_RE = "|".join(w for w in sorted(HE_DAYS, key=len, reverse=True) if len(w) > 1) + "|[אבגדהו](?:'|׳)"
EN_DAY_RE = "|".join(sorted(EN_DAYS, key=len, reverse=True))
PERIODS = [  # (regex, default hour when alone, kind)
    (r"בבוקר|in the morning|morning", 9, "am"),
    (r"בצהריים|בצהרים|at noon|noon|midday", 12, "noon"),
    (r"אחרי הצהריים|אחר הצהריים|אחה\"צ|אחהצ|afternoon|in the afternoon", 16, "pm"),
    (r"בערב|הערב|this evening|in the evening|evening|tonight", 20, "pm"),
    (r"בלילה|הלילה|at night|night", 22, "night"),
]
UNITS = {"m": ("דקות", "דקה", "דק", "minutes", "minute", "mins", "min", "m"),
         "h": ("שעות", "שעה", "hours", "hour", "hrs", "hr", "h"),
         "d": ("ימים", "יום", "days", "day", "d"),
         "w": ("שבועות", "שבוע", "weeks", "week", "w")}
UNIT_RE = "|".join(re.escape(u) for us in UNITS.values() for u in sorted(us, key=len, reverse=True))
NUMWORDS = {"חצי": 0.5, "רבע": 0.25, "שעה וחצי": 1.5, "an": 1, "a": 1, "one": 1, "half an": 0.5, "half": 0.5,
            "אחת": 1, "שתיים": 2, "שלוש": 3, "ארבע": 4, "חמש": 5, "עשר": 10, "two": 2, "three": 3, "five": 5, "ten": 10}


def unit_of(word):
    for k, us in UNITS.items():
        if word in us:
            return k
    return None


class Unparsed(Exception):
    pass


def _norm(s):
    s = s.strip().lower()
    s = re.sub(r"[־–—]", "-", s)   # maqaf / dashes → '-'
    s = re.sub(r"\s+", " ", s)
    return s


def parse_delta(s):
    """'10m' · '1h' · '20 דקות' · 'in 20 minutes' · 'חצי שעה' → timedelta. Raises Unparsed."""
    s = _norm(s)
    if re.fullmatch(r"\d+", s):            # a bare number = minutes ("!snooze 5", "Snooze 5")
        return timedelta(minutes=int(s))
    m = re.fullmatch(r"(?:snooze |בעוד |עוד |in )?(\d+|[a-zא-ת ]+?)\s*(%s)\.?" % UNIT_RE, s)
    if not m:
        raise Unparsed("delta not understood: %r (use 10m · 1h · 20 דקות)" % s)
    n = float(m.group(1)) if m.group(1).isdigit() else NUMWORDS.get(m.group(1).strip())
    if n is None:
        raise Unparsed("delta amount not understood: %r" % m.group(1))
    u = unit_of(m.group(2))
    mult = {"m": 60, "h": 3600, "d": 86400, "w": 7 * 86400}[u]
    return timedelta(seconds=n * mult)


def parse_when(text, now=None, strict_number=False):
    """Resolve a natural time expression → dict(at, recur, note, rest, consumed).

    strict_number: a bare number counts as an hour only with a prefix (ב/בשעה/at/:MM/am/pm) —
    sentence mode, where '20 שקל' must not become 20:00.
    """
    now = now or now_tz()
    s = _norm(text)
    spans = []           # (start, end) consumed
    recur = None
    note = []
    weekday = None
    next_week = False
    day_offset = None
    date = None
    delta = None
    hour = minute = None
    period = None        # am / pm / noon / night / None
    explicit_time = False

    def take(m):
        spans.append((m.start(), m.end()))

    # 1. ISO / numeric dates
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})(?:[t ](\d{1,2}):(\d{2}))?", s)
    if m:
        date = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if m.group(4):
            hour, minute, explicit_time = int(m.group(4)), int(m.group(5)), True
        take(m)
    else:
        m = re.search(r"(?<![\d:])(\d{1,2})[./](\d{1,2})(?:[./](\d{4}|\d{2}))?(?![\d:])", s)
        if m:
            y = int(m.group(3)) if m.group(3) else now.year
            y = y + 2000 if y < 100 else y
            date = (y, int(m.group(2)), int(m.group(1)))
            take(m)

    # 2. recurrence phrases
    m = re.search(r"(?:כל|every)\s+(?:(\d+|חצי|half an?|an?)\s+)?(%s)(?![a-zא-ת])" % UNIT_RE, s)
    if m and not re.search(r"(?:כל|every)\s+(?:יום\s+)?(?:%s|%s)(?![a-zא-ת])" % (HE_DAY_RE, EN_DAY_RE), s):
        n_raw = m.group(1)
        n = 1 if not n_raw else (int(n_raw) if n_raw.isdigit() else NUMWORDS.get(n_raw, 1))
        u = unit_of(m.group(2))
        if u == "d" and n == 1:
            recur = "daily"
        elif u == "w" and n == 1:
            recur = "weekly"
        elif u in ("m", "h", "d"):
            recur = "every %d%s" % (int(n * (60 if (u == "h" and n != int(n)) else 1)), "m" if (u == "h" and n != int(n)) else u)
        else:
            recur = "every %dd" % (int(n) * 7)
        take(m)
    m = re.search(r"(?:כל יום|every|כל)\s+(?:יום\s+)?(%s|%s)(?![a-zא-ת])" % (HE_DAY_RE, EN_DAY_RE), s)
    if m:
        w = m.group(1).rstrip("'׳")
        weekday = HE_DAYS.get(w, EN_DAYS.get(w))
        recur = "weekly"
        take(m)
    m = re.search(r"(?:בימי חול|כל יום חול|ימי חול|weekdays|every weekday|on weekdays)", s)
    if m:
        recur = "weekdays"
        take(m)
    m = re.search(r"(?<![a-zא-ת])(daily|כל יום|every day|יומי)(?![a-zא-ת])", s)
    if m and recur is None:
        recur = "daily"
        take(m)
    m = re.search(r"(?<![a-zא-ת])(weekly|כל שבוע|every week|שבועי)(?![a-zא-ת])", s)
    if m and recur is None:
        recur = "weekly"
        take(m)

    # 3. relative: בעוד 20 דקות · in 20 minutes · בעוד שעה וחצי · in half an hour
    m = re.search(r"(?<![a-zא-ת])(?:בעוד|עוד|in)\s+(?:(\d+|חצי|רבע|half an|half|an|a|one|two|three|five|ten)\s+)?(%s)(?:\s+(וחצי|and a half))?(?![a-zא-ת])" % UNIT_RE, s)
    if m and not any(m.start() >= a and m.end() <= b for a, b in spans):
        n_raw = m.group(1)
        n = 1.0 if not n_raw else (float(n_raw) if n_raw.isdigit() else NUMWORDS.get(n_raw))
        if n is None:
            raise Unparsed("amount not understood: %r" % n_raw)
        if m.group(3):
            n += 0.5
        u = unit_of(m.group(2))
        delta = timedelta(seconds=n * {"m": 60, "h": 3600, "d": 86400, "w": 604800}[u])
        take(m)
        if u in ("d", "w"):
            day_offset = delta
            delta = None

    # 4. day words
    for pat, off in ((r"מחרתיים|the day after tomorrow|day after tomorrow", 2), (r"מחר|tomorrow|tmrw", 1), (r"היום|today", 0)):
        m = re.search(r"(?<![a-zא-ת])(?:%s)(?![a-zא-ת])" % pat, s)
        if m and not any(m.start() >= a and m.end() <= b for a, b in spans):
            day_offset = timedelta(days=off)
            take(m)
            break

    # 5. weekday (one-shot): ביום ראשון · on sunday · next monday · יום ג'
    if weekday is None:
        m = re.search(r"(?:(ביום|יום|on|next|this|הבא)\s+)?(?<![a-zא-ת])(%s|%s)(?![a-zא-ת\-\d])" % (EN_DAY_RE, HE_DAY_RE), s)
        if m and not any(m.start() < b and m.end() > a for a, b in spans):
            w = m.group(2).rstrip("'׳")
            weekday = HE_DAYS.get(w, EN_DAYS.get(w))
            next_week = m.group(1) == "next" or re.search(r"(?<![a-zא-ת])הבא(?![a-zא-ת])", s) is not None
            take(m)

    # 6. period words (also disambiguate the hour)
    for pat, dflt, kind in PERIODS:
        m = re.search(r"(?<![a-zא-ת])(?:%s)(?![a-zא-ת])" % pat, s)
        if m and not any(m.start() < b and m.end() > a for a, b in spans):
            period = (kind, dflt)
            take(m)
            break
    # 7. clock time: בשעה 12 · ב-12 · ב12 · at 12 · 12:30 · 9am · 8 וחצי · 8 pm
    if not explicit_time:
        prefix = r"(?:בשעה|ב-|ב|at|@)\s*"
        core = r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?(?:\s*(וחצי|ורבע|and a half|thirty|fifteen|:30|:15))?"
        found = None
        for m in re.finditer(r"(?<![\d:.\-/])(?:%s)?%s(?![\d:.\-/])" % (prefix, core), s):
            if any(m.start() < b and m.end() > a for a, b in spans):
                continue
            has_prefix = re.match(r"(בשעה|ב-|ב|at|@)", s[m.start():]) is not None
            if strict_number and not (has_prefix or m.group(2) or m.group(3)):
                continue
            found = m
            break
        if found:
            hour = int(found.group(1))
            minute = int(found.group(2) or 0)
            if found.group(4):
                minute = 15 if found.group(4) in ("ורבע", "fifteen", ":15") else 30
            ap = (found.group(3) or "").replace(".", "")
            if ap == "am":
                period = ("am", 9)
            elif ap == "pm":
                period = ("pm", 20)
            explicit_time = True
            take(found)
            if hour > 24 or minute > 59:
                raise Unparsed("no such clock time: %02d:%02d" % (hour, minute))

    if not spans:
        raise Unparsed("no time expression found in %r" % text)

    # ---- resolve
    if delta is not None:
        if explicit_time:
            raise Unparsed("both a relative delay and a clock time given — say one")
        at = (now + delta).replace(second=0, microsecond=0)
        if delta.total_seconds() < 60:
            at = now + delta
        return dict(at=at, recur=recur, note=" · ".join(note), spans=spans, rest=_rest(text, s, spans))

    if hour is None and recur and re.fullmatch(r"every \d+[mh]", recur) and not (period or date or day_offset is not None or weekday is not None):
        # a pure interval ("every 20 minutes", "כל שעה") starts one interval from now
        at = _advance(now.replace(second=0, microsecond=0), recur)
        return dict(at=at, recur=recur, note="", spans=spans, rest=_rest(text, s, spans))
    if hour is None:
        if period:
            hour, minute = period[1], 0
            note.append("%s read as %02d:00" % (period[0], hour))
        else:
            raise Unparsed("no hour given — say the time (e.g. ב-9 / at 9)")

    # 12h disambiguation
    kind = period[0] if period else None
    h24 = hour
    if hour == 24:
        h24 = 0
    elif kind == "pm" and hour < 12:
        h24 = hour + 12
    elif kind == "night":
        h24 = 0 if hour == 12 else (hour + 12 if 6 <= hour <= 11 else hour)
    elif kind == "noon":
        h24 = 12 if hour == 12 else (hour + 12 if hour < 6 else hour)
    elif kind == "am":
        h24 = 0 if hour == 12 else hour

    # base date
    if date:
        try:
            base = datetime(date[0], date[1], date[2], tzinfo=TZ)
        except ValueError:
            raise Unparsed("no such date: %r" % (date,))
    elif day_offset is not None:
        base = (now + day_offset).replace(hour=0, minute=0, second=0, microsecond=0)
    elif weekday is not None:
        ahead = (weekday - now.weekday()) % 7
        if ahead == 0 and next_week:
            ahead = 7
        base = (now + timedelta(days=ahead)).replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        base = now.replace(hour=0, minute=0, second=0, microsecond=0)
    at = base.replace(hour=h24, minute=minute)
    anchored = bool(date or day_offset is not None or weekday is not None)

    if at <= now:
        if not anchored and not period and 1 <= hour <= 11 and recur is None:
            evening = base.replace(hour=hour + 12, minute=minute)
            if evening > now:
                at = evening
                note.append("%02d:%02d already passed today → read as %s (this evening)" % (hour, minute, at.strftime("%H:%M")))
        if at <= now:
            if weekday is not None:
                at = at + timedelta(days=7)
                note.append("that weekday's time already passed → next week")
            elif recur is not None or not anchored:
                at = at + timedelta(days=1)
                note.append("%s already passed today → tomorrow" % at.strftime("%H:%M"))
            else:
                raise Unparsed("%s is in the past" % at.strftime("%a %d.%m %H:%M"))
    if recur == "weekdays" and at.weekday() >= 5:
        at = _advance(at, "weekdays")
        note.append("moved to the next weekday")
    return dict(at=at, recur=recur, note=" · ".join(note), spans=spans, rest=_rest(text, s, spans))


def _rest(orig, norm, spans):
    """The words the time expression did NOT consume (sentence mode → the reminder text)."""
    out = list(norm)
    for a, b in spans:
        for i in range(a, b):
            out[i] = " "
    rest = re.sub(r"\s+", " ", "".join(out)).strip(" ,.-")
    rest = re.sub(r"^(?:תזכיר לי|תזכירי לי|להזכיר לי|remind me to|remind me|reminder to|reminder)\s*", "", rest).strip(" ,.-")
    return rest


def _advance(at, recur):
    """The next occurrence strictly after `at` for a recurrence spec."""
    if recur == "daily":
        return at + timedelta(days=1)
    if recur == "weekly":
        return at + timedelta(days=7)
    if recur == "weekdays":
        nxt = at + timedelta(days=1)
        while nxt.weekday() >= 5:
            nxt += timedelta(days=1)
        return nxt
    m = re.fullmatch(r"every (\d+)([mhd])", recur)
    if m:
        return at + timedelta(seconds=int(m.group(1)) * {"m": 60, "h": 3600, "d": 86400}[m.group(2)])
    if recur.startswith("cron "):
        return cron_next(recur[5:], at)
    raise ValueError("bad recur: %r" % recur)


# ------------------------------------------------------------------ cron (5 fields, stdlib)
def _cron_field(spec, lo, hi):
    vals = set()
    for part in spec.split(","):
        step = 1
        if "/" in part:
            part, step = part.split("/", 1)
            step = int(step)
        if part == "*":
            a, b = lo, hi
        elif "-" in part:
            a, b = (int(x) for x in part.split("-", 1))
        else:
            a = b = int(part)
        vals.update(range(a, b + 1, step))
    return vals


def cron_next(expr, after):
    f = expr.split()
    if len(f) != 5:
        raise ValueError("cron needs 5 fields: min hour dom mon dow")
    mins, hours = _cron_field(f[0], 0, 59), _cron_field(f[1], 0, 23)
    doms, mons, dows = _cron_field(f[2], 1, 31), _cron_field(f[3], 1, 12), {(x % 7) for x in _cron_field(f[4], 0, 7)}
    t = (after + timedelta(minutes=1)).replace(second=0, microsecond=0)
    for _ in range(366 * 24 * 60):
        if t.month not in mons or t.day not in doms or ((t.weekday() + 1) % 7) not in dows:
            t = (t + timedelta(days=1)).replace(hour=0, minute=0)
            continue
        if t.hour not in hours:
            t = (t + timedelta(hours=1)).replace(minute=0)
            continue
        if t.minute not in mins:
            t += timedelta(minutes=1)
            continue
        return t
    raise ValueError("cron never matches within a year: %r" % expr)


