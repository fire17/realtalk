"""`realtalk doc PAGE.html NAME.docx`: a Word document out of plain HTML, right to left where the words are, with links that work.

macOS' own converter loses the links and the direction. This knows what a written page needs and no more: headings, paragraphs,
bold and italic, links, lists, tables, quotes and lines.
"""
from __future__ import annotations

import html.parser
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

RTL = re.compile(r"[\u0590-\u08ff]")
LETTER = re.compile(r"[A-Za-z\u0590-\u08ff]")
BLOCKS = {"p", "div", "h1", "h2", "h3", "h4", "li", "blockquote", "td", "th", "section", "article", "header", "footer", "pre", "dt", "dd", "caption", "figcaption", "body"}
STYLE = {"h1": "Title", "h2": "Heading1", "h3": "Heading2", "h4": "Heading2", "blockquote": "Quote"}
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


class Reader(html.parser.HTMLParser):
    """The page as a list: ("p", style, list level, [(words, bold, italic, link)]), ("line",) or ("table", rows)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.runs, self.kind, self.deep, self.lists, self.table, self.row, self.quiet = [], [], "p", {"b": 0, "i": 0}, [], None, None, 0
        self.link = ""

    def flush(self) -> None:
        runs = [r for r in self.runs]
        while runs and not runs[0][0].strip():
            runs.pop(0)
        while runs and not runs[-1][0].strip():
            runs.pop()
        self.runs = []
        if not runs:
            return
        runs[0] = (runs[0][0].lstrip(), *runs[0][1:])
        runs[-1] = (runs[-1][0].rstrip(), *runs[-1][1:])
        if self.row is not None:
            self.row[-1].append(("p", "p", None, runs))
        else:
            self.out.append(("p", self.kind if self.kind in STYLE else "p", (len(self.lists), self.lists[-1]) if self.kind == "li" and self.lists else None, runs))

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("style", "script", "title", "head"):
            self.quiet += tag != "head"
        elif tag in BLOCKS:
            self.flush()
            if tag in ("td", "th"):
                if self.row is not None:
                    self.row.append([])
                self.deep["b"] += tag == "th"
            self.kind = tag if tag in STYLE or tag == "li" else "li" if self.lists and tag == "p" and self.kind == "li" else "blockquote" if self.kind == "blockquote" and tag == "p" else "p"
        elif tag in ("ul", "ol"):
            self.flush()
            self.lists.append(tag)
        elif tag in ("b", "strong", "i", "em"):
            self.deep["b" if tag in ("b", "strong") else "i"] += 1
        elif tag == "a":
            self.link = a.get("href") or ""
        elif tag == "br":
            self.runs.append(("\n", False, False, ""))
        elif tag == "hr":
            self.flush()
            self.out.append(("line",))
        elif tag == "table":
            self.flush()
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
            self.table.append(self.row)

    def handle_endtag(self, tag):
        if tag in ("style", "script", "title"):
            self.quiet = max(0, self.quiet - 1)
        elif tag in BLOCKS:
            self.flush()
            self.deep["b"] -= tag == "th" and self.deep["b"] > 0
            if tag not in ("td", "th", "p") or self.kind != "li":
                self.kind = "p"
        elif tag in ("ul", "ol"):
            self.flush()
            if self.lists:
                self.lists.pop()
        elif tag in ("b", "strong", "i", "em"):
            k = "b" if tag in ("b", "strong") else "i"
            self.deep[k] = max(0, self.deep[k] - 1)
        elif tag == "a":
            self.link = ""
        elif tag == "tr":
            self.flush()
            self.row = None
        elif tag == "table" and self.table is not None:
            self.flush()
            self.out.append(("table", [r for r in self.table if r]))
            self.table = self.row = None

    def handle_data(self, data):
        words = re.sub(r"\s+", " ", data)
        if not self.quiet and (words.strip() or self.runs):
            self.runs.append((words, bool(self.deep["b"]), bool(self.deep["i"]), self.link))


def rtl(words: str) -> bool:
    """Which way a paragraph goes: by most of its letters."""
    letters = LETTER.findall(words)
    return len(RTL.findall(words)) * 2 >= len(letters) > 0


def convert(page: str) -> tuple[bytes, dict]:
    """The document, and what is in it."""
    import io
    r = Reader()
    r.feed(page)
    r.close()
    r.flush()
    if not r.out:
        raise ValueError("there are no words in that page")
    links: list[str] = []

    def run(words, bold, italic, link, right) -> str:
        words = words.replace("\n", "\x00")
        text = "".join("<w:br/>" if part == "\x00" else f'<w:t xml:space="preserve">{escape(part)}</w:t>' for part in re.split("(\x00)", words) if part)
        look = ('<w:rStyle w:val="Hyperlink"/>' if link else "") + ("<w:b/><w:bCs/>" if bold else "") + ("<w:i/><w:iCs/>" if italic else "") + ("<w:rtl/>" if right and (RTL.search(words) or not LETTER.search(words)) else "")
        out = f"<w:r>{f'<w:rPr>{look}</w:rPr>' if look else ''}{text}</w:r>"
        if link and re.match(r"^(https?|mailto):", link):
            if link not in links:
                links.append(link)
            out = f'<w:hyperlink r:id="L{links.index(link) + 1}">{out}</w:hyperlink>'
        return out

    def paragraph(p) -> str:
        _, kind, item, runs = p
        right = rtl("".join(x[0] for x in runs))
        look = (f'<w:pStyle w:val="{STYLE[kind]}"/>' if kind in STYLE else "") + (f'<w:numPr><w:ilvl w:val="{min(item[0], 4) - 1}"/><w:numId w:val="{2 if item[1] == "ol" else 1}"/></w:numPr>' if item else "") + ("<w:bidi/>" if right else "")
        return f"<w:p>{f'<w:pPr>{look}</w:pPr>' if look else ''}{''.join(run(*x, right) for x in runs)}</w:p>"

    body, count = [], {"paragraphs": 0, "headings": 0, "tables": 0}
    for p in r.out:
        if p[0] == "p":
            body.append(paragraph(p))
            count["headings" if p[1].startswith("h") else "paragraphs"] += 1
        elif p[0] == "line":
            body.append('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="C9CBD6"/></w:pBdr></w:pPr></w:p>')
        else:
            count["tables"] += 1
            wide = max(len(row) for row in p[1])
            right = rtl(" ".join(x[0] for row in p[1] for cell in row for q in cell for x in q[3]))
            edges = "".join(f'<w:{e} w:val="single" w:sz="4" w:space="0" w:color="C9CBD6"/>' for e in ("top", "left", "bottom", "right", "insideH", "insideV"))
            rows = "".join("<w:tr>" + "".join(f'<w:tc><w:tcPr><w:tcW w:w="{9000 // wide}" w:type="dxa"/></w:tcPr>{"".join(map(paragraph, cell)) or "<w:p/>"}</w:tc>' for cell in row + [[]] * (wide - len(row))) + "</w:tr>" for row in p[1])
            body.append(f'<w:tbl><w:tblPr>{"<w:bidiVisual/>" if right else ""}<w:tblW w:w="5000" w:type="pct"/><w:tblBorders>{edges}</w:tblBorders><w:tblCellMar><w:left w:w="110" w:type="dxa"/><w:right w:w="110" w:type="dxa"/></w:tblCellMar></w:tblPr>{rows}</w:tbl><w:p/>')
    font = '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Arial" w:eastAsia="Calibri"/>'

    def style(i, name, size, more="", para="", color=""):
        return (f'<w:style w:type="paragraph" w:styleId="{i}"><w:name w:val="{name}"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr>{para}</w:pPr>'
                f'<w:rPr>{more}{f"<w:color w:val={quoteattr(color)}/>" if color else ""}<w:sz w:val="{size}"/><w:szCs w:val="{size}"/></w:rPr></w:style>')
    styles = (f'<w:styles {W}><w:docDefaults><w:rPrDefault><w:rPr>{font}<w:sz w:val="23"/><w:szCs w:val="23"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="140" w:line="288" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
              '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
              + style("Title", "Title", 44, "<w:b/><w:bCs/>", '<w:spacing w:after="220"/>', "1F2A5A") + style("Heading1", "heading 1", 30, "<w:b/><w:bCs/>", '<w:keepNext/><w:spacing w:before="320" w:after="90"/><w:outlineLvl w:val="0"/>', "2B3A8C")
              + style("Heading2", "heading 2", 26, "<w:b/><w:bCs/>", '<w:keepNext/><w:spacing w:before="220" w:after="70"/><w:outlineLvl w:val="1"/>', "2B3A8C") + style("Quote", "Quote", 23, "<w:i/><w:iCs/>", '<w:ind w:left="500" w:right="500"/>', "50556B")
              + '<w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/><w:rPr><w:color w:val="2458D3"/><w:u w:val="single"/></w:rPr></w:style></w:styles>')
    level = lambda n, ordered: f'<w:lvl w:ilvl="{n}"><w:start w:val="1"/><w:numFmt w:val="{"decimal" if ordered else "bullet"}"/><w:lvlText w:val="{f"%{n + 1}." if ordered else "•"}"/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="{520 * (n + 1)}" w:hanging="340"/></w:pPr></w:lvl>'
    numbers = f'<w:numbering {W}>' + "".join(f'<w:abstractNum w:abstractNumId="{i}">{"".join(level(n, i) for n in range(4))}</w:abstractNum>' for i in (0, 1)) + '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num><w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num></w:numbering>'
    first = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    files = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                               + "".join(f'<Override PartName="/word/{n}.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.{t}+xml"/>' for n, t in (("document", "document.main"), ("styles", "styles"), ("numbering", "numbering"))) + "</Types>",
        "_rels/.rels": f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="R1" Type="{rel}/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": f'<w:document {W}><w:body>{"".join(body)}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1250" w:right="1250" w:bottom="1250" w:left="1250" w:header="700" w:footer="700" w:gutter="0"/></w:sectPr></w:body></w:document>',
        "word/styles.xml": styles, "word/numbering.xml": numbers,
        "word/_rels/document.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + f'<Relationship Id="S1" Type="{rel}/styles" Target="styles.xml"/><Relationship Id="S2" Type="{rel}/numbering" Target="numbering.xml"/>'
                                        + "".join(f'<Relationship Id="L{i + 1}" Type="{rel}/hyperlink" Target={quoteattr(u)} TargetMode="External"/>' for i, u in enumerate(links)) + "</Relationships>"}
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, first + text)
    return held.getvalue(), count | {"links": len(links)}


def make(page: str, name: str) -> str:
    """Never over something that is there: then it gets a number."""
    to = Path(name).expanduser()
    if to.suffix.lower() != ".docx":
        to = to.with_name(to.name + ".docx")
    data, count = convert(page)
    to.parent.mkdir(parents=True, exist_ok=True)
    stem, n = to.stem, 2
    while to.exists():
        to, n = to.with_name(f"{stem} {n}.docx"), n + 1
    to.write_bytes(data)
    return f"FILE: {to}\n" + ", ".join(f"{v} {k}" for k, v in count.items() if v)
