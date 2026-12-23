"""A Word document that Word and Pages open, in Hebrew, with links."""
import subprocess
import zipfile
from xml.dom import minidom

from realtalk import doc

PAGE = """<!doctype html><html dir=rtl><head><title>not this</title><style>p{color:red}</style></head><body><h1>חמישה סיפורים מן הים</h1>
<p>סיכום קצר &amp; ברור, עם <b>מודגש</b> ו-<a href="https://edition.cnn.com/a?x=1&y=2">CNN</a>.</p><h2>English title inside</h2><p>All in English here.</p>
<ul><li>ראשון</li><li><p>שני</p><ul><li>פנימי</li></ul></li></ul><ol><li>one</li></ol><hr><table><tr><th>אתר</th><th>כמה</th></tr><tr><td>CNN</td><td>3</td></tr></table><blockquote>ציטוט</blockquote></body></html>"""


def test_everything_is_in_it_and_goes_the_right_way(tmp_path):
    said = doc.make(PAGE, str(tmp_path / "חמש כתבות.docx"))
    assert said.startswith(f"FILE: {tmp_path}/חמש כתבות.docx") and "1 links" in said and "1 tables" in said and "2 headings" in said
    with zipfile.ZipFile(tmp_path / "חמש כתבות.docx") as z:
        assert z.testzip() is None
        parts = {n: z.read(n).decode() for n in z.namelist()}
        for text in parts.values():
            minidom.parseString(text.encode())
    d = parts["word/document.xml"]
    first, english = d[d.index("<w:p>"):d.index("</w:p>")], d[d.index("All in English") - 200:d.index("All in English")]
    assert "<w:bidi/>" in first and "<w:rtl/>" in first and "<w:bidi/>" not in english.split("<w:p>")[-1]
    assert "not this" not in d and "color:red" not in d and "&amp; ברור" in d and 'Target="https://edition.cnn.com/a?x=1&amp;y=2"' in parts["word/_rels/document.xml.rels"]
    assert d.count('w:numId w:val="1"') == 3 and d.count('w:numId w:val="2"') == 1 and 'w:ilvl w:val="1"' in d
    text = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(tmp_path / "חמש כתבות.docx")], capture_output=True, text=True, check=True).stdout          # another program can read it
    assert all(w in text for w in ("חמישה סיפורים מן הים", "מודגש", "CNN", "פנימי", "ציטוט", "3"))


def test_it_never_writes_over_anything(tmp_path):
    for n in ("a.docx", "a 2.docx", "a 3.docx"):
        assert doc.make("<p>x</p>", str(tmp_path / "a")).splitlines()[0] == f"FILE: {tmp_path}/{n}"
