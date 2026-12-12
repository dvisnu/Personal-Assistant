"""Minimal .docx writer/reader with the standard library only (no python-docx).

Why: python-docx isn't in Hermes's venv, and anything we pip-install there can vanish on a
Hermes update. A .docx is just a ZIP of XML files ("Office Open XML"):

    [Content_Types].xml            which part is what (MIME-like types)
    _rels/.rels                    "the main document is word/document.xml"
    word/document.xml              the text: <w:p> = paragraph, <w:r> = run, <w:t> = text
    word/_rels/document.xml.rels   "my styles are in styles.xml"
    word/styles.xml                Normal, Heading 1-3, List Bullet

Input is simple Markdown-like text, one paragraph per line:
    # / ## / ###  -> Heading 1/2/3      - or * item -> bullet      **bold** -> bold
Anything else (tables, images, links) stays plain text. Overwriting a .docx therefore
replaces its formatting: the old version goes to the trash first (fs.py).
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

DOCUMENT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""


def _heading(level: int, size: int) -> str:
    return (f'<w:style w:type="paragraph" w:styleId="Heading{level}"><w:name w:val="heading {level}"/>'
            f'<w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:pPr><w:keepNext/>'
            f'<w:spacing w:before="240" w:after="80"/><w:outlineLvl w:val="{level - 1}"/></w:pPr>'
            f'<w:rPr><w:b/><w:sz w:val="{size}"/></w:rPr></w:style>')


STYLES = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:styles xmlns:w="{W}">'
          '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" '
          'w:cs="Calibri"/><w:sz w:val="22"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr>'
          '<w:spacing w:after="120"/></w:pPr></w:pPrDefault></w:docDefaults>'
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
          + _heading(1, 32) + _heading(2, 28) + _heading(3, 24) +
          '<w:style w:type="paragraph" w:styleId="ListBullet"><w:name w:val="List Bullet"/>'
          '<w:basedOn w:val="Normal"/><w:pPr><w:ind w:left="360" w:hanging="360"/></w:pPr></w:style>'
          '</w:styles>')

# XML 1.0 forbids most control characters: a model could emit one and corrupt the file.
_ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_BOLD = re.compile(r"\*\*(.+?)\*\*")


def _runs(text: str) -> str:
    """'a **b** c' -> three <w:r> runs, the middle one bold."""
    out, pos = [], 0
    for match in _BOLD.finditer(text):
        out.append((text[pos:match.start()], False))
        out.append((match.group(1), True))
        pos = match.end()
    out.append((text[pos:], False))
    return "".join(
        f'<w:r>{"<w:rPr><w:b/></w:rPr>" if bold else ""}'
        f'<w:t xml:space="preserve">{escape(part)}</w:t></w:r>'
        for part, bold in out if part)


def _paragraph(line: str) -> str:
    style, text = None, line
    heading = re.match(r"^(#{1,3})\s+(.*)$", line)
    bullet = re.match(r"^\s*[-*]\s+(.*)$", line)
    if heading:
        style, text = f"Heading{len(heading.group(1))}", heading.group(2)
    elif bullet:
        style, text = "ListBullet", "•\t" + bullet.group(1)
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{ppr}{_runs(text)}</w:p>"


def document_xml(text: str) -> str:
    text = _ILLEGAL_XML.sub("", text)
    body = "".join(_paragraph(line) for line in text.splitlines() if line.strip())
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<w:document xmlns:w="{W}"><w:body>{body or "<w:p/>"}</w:body></w:document>')


def write(path: Path, text: str) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)  # conventionally the first entry
        z.writestr("_rels/.rels", ROOT_RELS)
        z.writestr("word/document.xml", document_xml(text))
        z.writestr("word/_rels/document.xml.rels", DOCUMENT_RELS)
        z.writestr("word/styles.xml", STYLES)


def read_text(path: Path) -> str:
    """Plain text, one line per paragraph. Fallback when Hermes's extractor isn't available."""
    with zipfile.ZipFile(path) as z:
        root = ElementTree.fromstring(z.read("word/document.xml"))
    return "\n".join("".join(t.text or "" for t in p.iter(f"{{{W}}}t"))
                     for p in root.iter(f"{{{W}}}p"))
