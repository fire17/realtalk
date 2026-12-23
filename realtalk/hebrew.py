"""Hebrew helpers: spoken time, colour and emoji names, app nicknames, and screen order for terminals."""
from __future__ import annotations

import os
import re

HEBREW = re.compile(r"[\u0590-\u05ff]")
HOURS = ["שתים עשרה", "אחת", "שתיים", "שלוש", "ארבע", "חמש", "שש", "שבע", "שמונה", "תשע", "עשר", "אחת עשרה"]
HEARTS = {"red": "❤️", "purple": "💜", "blue": "💙", "green": "💚", "yellow": "💛", "orange": "🧡", "pink": "💗", "white": "🤍", "black": "🖤"}
COLORS = {"אדום": "red", "סגול": "purple", "כחול": "blue", "ירוק": "green", "צהוב": "yellow", "כתום": "orange", "ורוד": "pink", "לבן": "white", "שחור": "black"}
EMOJI = {"חד קרן": "unicorn", "חדקרן": "unicorn", "לב שבור": "broken heart", "לב": "red heart", "פיצה": "pizza", "רקטה": "rocket", "טיל": "rocket",
         "אש": "fire", "כלב": "dog face", "חתול": "cat face", "שמש": "sun", "ירח": "moon", "כוכב": "star", "בלון": "balloon",
         "עוגה": "birthday cake", "מסיבה": "party popper", "קשת": "rainbow", "שקיעה": "sunset", "פרח": "blossom", "ורד": "rose",
         "גלידה": "ice cream", "כדורגל": "soccer ball", "מוזיקה": "musical note", "ברק": "high voltage", "שלג": "snowflake"}
APPS = {"ווצאפ": "WhatsApp", "וואטסאפ": "WhatsApp", "ווטסאפ": "WhatsApp", "כרום": "Google Chrome", "דפדפן": "Google Chrome", "ספארי": "Safari",
        "ספוטיפיי": "Spotify", "מוזיקה": "Spotify", "טרמינל": "WezTerm", "פתקים": "Notes", "תזכורות": "Reminders", "יומן": "Calendar",
        "לוח שנה": "Calendar", "דואר": "Mail", "מייל": "Mail", "הודעות": "Messages", "טלגרם": "Telegram", "סלאק": "Slack", "זום": "zoom.us",
        "מחשבון": "Calculator", "הגדרות": "System Settings", "תמונות": "Photos", "מפות": "Maps", "פיינדר": "Finder", "מצלמה": "Photo Booth"}


def is_hebrew(text: str) -> bool:
    return bool(HEBREW.search(text or ""))


def spoken_time(h: int, m: int) -> str:
    def part(x):
        return ("בבוקר" if 5 <= x <= 11 else "בצהריים" if 12 <= x <= 15 else "אחר הצהריים" if 16 <= x <= 17
                else "בערב" if 18 <= x <= 21 else "בלילה")
    if m == 45:
        n = (h + 1) % 24
        return f"רבע ל{HOURS[n % 12]} {part(n)}"
    tail = {0: "", 15: " ורבע", 30: " וחצי"}.get(m, f" ו{m} דקות")
    return f"{HOURS[h % 12]}{tail} {part(h)}"


def needs_reorder(setting: str) -> bool:
    """Most terminals draw Hebrew backwards. Apple's Terminal reorders by itself, so there it is left alone."""
    if setting in ("on", "off"):
        return setting == "on"
    return os.environ.get("TERM_PROGRAM") != "Apple_Terminal"


def display(line: str, reorder: bool) -> str:
    if not (reorder and is_hebrew(line)):
        return line
    from bidi.algorithm import get_display
    return get_display(line)
