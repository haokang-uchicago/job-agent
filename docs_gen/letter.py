"""Render a cover letter to Word and PDF in the Classic look of the resume (DESIGN §7.5, D48).

Until the user's own template arrives (D48) the layout follows the old Stripe letter: Cambria,
centred capitalised name, one contact line with links, a black rule, date, recipient, "Re:" line,
salutation, justified paragraphs, closing and name. Letter size, 0.75" margins.

Both files come from the same `Letter` content: python-docx writes the .docx, reportlab writes
the .pdf directly (no Word or LibreOffice needed, works on Mac and Windows). The one-page check
and the PNG preview use the PDF.
"""
from __future__ import annotations

import os
import platform
from pathlib import Path

from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, field_validator

FONT_FILES = {   # regular, bold, italic, bold italic
    "mac": ["/Applications/Microsoft Word.app/Contents/Resources/DFonts/" + f for f in
            ("Cambria.ttc", "Cambriab.ttf", "Cambriai.ttf", "Cambriaz.ttf")],
    "windows": [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", f) for f in
                ("cambria.ttc", "cambriab.ttf", "cambriai.ttf", "cambriaz.ttf")],
}
MARGIN_IN = 0.75


@dataclass
class Header:
    """The sender's details at the top of the letter, from the knowledge base (D62)."""
    name: str
    location: str
    email: str
    phone: str | None = None
    links: dict[str, str] = field(default_factory=dict)        # "linkedin", "github"


HEADER_QUESTIONS = {"name": "Full name", "location": "City and state", "email": "Email", "phone": "Phone",
                    "linkedin": "LinkedIn profile", "github": "GitHub profile"}


def header_from_kb(conn) -> Header:
    """The header from the user's fixed knowledge-base answers. Name, city and email are needed."""
    from kb.store import find_exact
    got = {k: (e.answer.strip() if (e := find_exact(conn, q)) else None) for k, q in HEADER_QUESTIONS.items()}
    missing = [HEADER_QUESTIONS[k] for k in ("name", "location", "email") if not got[k]]
    if missing:
        raise LookupError(f"the knowledge base has no answer for: {', '.join(missing)} (needed for the letter header)")
    phone = got["phone"]
    if phone and phone.startswith("+1 "):
        phone = phone[3:]                                       # a US letter shows (555) 010-0199
    return Header(got["name"], got["location"], got["email"], phone,
                  {k: got[k] for k in ("linkedin", "github") if got[k]})
BODY_PT, CONTACT_PT, NAME_PT = 11, 9.5, 10


class Letter(BaseModel):
    """The letter's text. Header details come from the knowledge base (Header), not from here."""
    model_config = ConfigDict(extra="forbid")
    company: str
    re: str                         # the role line: "Data Scientist Intern (Summer 2027)"
    date: str                       # "November 10, 2026"
    recipient: list[str]            # ["Stripe University Recruiting", "Stripe, Inc."]
    salutation: str                 # "Dear Stripe Recruiting Team,"
    paragraphs: list[str]
    closing: str = "Sincerely,"

    @field_validator("paragraphs")
    @classmethod
    def _paras(cls, v):
        if not 3 <= len(v) <= 6 or any(not p.strip() for p in v):
            raise ValueError("a letter has 3 to 6 non-empty paragraphs")
        return v

    @field_validator("paragraphs", mode="after")
    @classmethod
    def _typography(cls, v):
        # a source may write "0.98 +/- 0.007"; a letter shows "0.98 ± 0.007" (same fact, as in the Stripe letter)
        return [p.replace(" +/- ", " ± ").replace("+/-", "±") for p in v]

    def words(self) -> int:
        return len(" ".join(self.paragraphs).split())


def _contact(h: Header) -> list[tuple[str, str | None]]:
    """[(text, link or None)] for the contact line."""
    items: list[tuple[str, str | None]] = [(h.location, None)]
    if h.phone:
        items.append((h.phone, None))
    items.append((h.email, "mailto:" + h.email))
    for key in ("linkedin", "github"):
        if url := h.links.get(key):
            items.append((url.removeprefix("https://").removeprefix("www.").rstrip("/"), url))
    return items


# ---------------------------------------------------------------- Word

def render_docx(letter: Letter, header: Header, path: Path) -> Path:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(sec, side, Inches(MARGIN_IN))
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Cambria", Pt(BODY_PT)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "Cambria")

    def para(text="", size=BODY_PT, bold=False, align=None, after=10, line=1.1):
        p = doc.add_paragraph()
        p.paragraph_format.space_after, p.paragraph_format.space_before = Pt(after), Pt(0)
        p.paragraph_format.line_spacing = line
        if align:
            p.alignment = align
        if text:
            r = p.add_run(text)
            r.font.size, r.bold = Pt(size), bold
        return p

    def hyperlink(p, text, url):
        rid = p.part.relate_to(url, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
                               is_external=True)
        h = OxmlElement("w:hyperlink")
        h.set(qn("r:id"), rid)
        r = OxmlElement("w:r")
        rpr = OxmlElement("w:rPr")
        sz = OxmlElement("w:sz")
        sz.set(qn("w:val"), str(int(CONTACT_PT * 2)))
        rpr.append(sz)
        r.append(rpr)
        t = OxmlElement("w:t")
        t.text = text
        r.append(t)
        h.append(r)
        p._p.append(h)

    name = para(header.name.upper(), size=NAME_PT * 2, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, after=2)
    name.runs[0].font.spacing = Pt(2)
    contact = para(align=WD_ALIGN_PARAGRAPH.CENTER, after=18)
    for i, (text, url) in enumerate(_contact(header)):
        if i:
            sep = contact.add_run("  |  ")
            sep.font.size, sep.font.color.rgb = Pt(CONTACT_PT), RGBColor(0x44, 0x44, 0x44)
        if url:
            hyperlink(contact, text, url)
        else:
            contact.add_run(text).font.size = Pt(CONTACT_PT)
    border = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for k, val in (("w:val", "single"), ("w:sz", "6"), ("w:space", "4"), ("w:color", "000000")):
        bottom.set(qn(k), val)
    border.append(bottom)
    contact._p.get_or_add_pPr().append(border)

    para(letter.date, after=12)
    for i, line in enumerate(letter.recipient):
        para(line, after=12 if i == len(letter.recipient) - 1 else 0)
    para("Re: " + letter.re, bold=True)
    para(letter.salutation)
    for text in letter.paragraphs:
        para(text, align=WD_ALIGN_PARAGRAPH.JUSTIFY)
    para(letter.closing, after=6)
    para(header.name, bold=True, after=0)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    return path


# ---------------------------------------------------------------- PDF

def _fonts() -> tuple[str, str]:
    """Register Cambria if it can be found; else fall back to Times. Returns (regular, bold) names."""
    from reportlab.lib.fonts import addMapping
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    if "Cambria" in pdfmetrics.getRegisteredFontNames():
        return "Cambria", "Cambria-Bold"
    files = FONT_FILES["windows" if platform.system() == "Windows" else "mac"]
    if all(Path(f).exists() for f in files):
        reg, bold, ital, bi = files
        pdfmetrics.registerFont(TTFont("Cambria", reg, subfontIndex=0) if reg.endswith(".ttc") else TTFont("Cambria", reg))
        pdfmetrics.registerFont(TTFont("Cambria-Bold", bold))
        pdfmetrics.registerFont(TTFont("Cambria-Italic", ital))
        pdfmetrics.registerFont(TTFont("Cambria-BoldItalic", bi))
        addMapping("Cambria", 0, 0, "Cambria")
        addMapping("Cambria", 1, 0, "Cambria-Bold")
        addMapping("Cambria", 0, 1, "Cambria-Italic")
        addMapping("Cambria", 1, 1, "Cambria-BoldItalic")
        return "Cambria", "Cambria-Bold"
    return "Times-Roman", "Times-Bold"


def render_pdf(letter: Letter, header: Header, path: Path) -> Path:
    from xml.sax.saxutils import escape

    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
    from reportlab.lib.pagesizes import letter as LETTER
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer

    font, bold = _fonts()
    body = ParagraphStyle("body", fontName=font, fontSize=BODY_PT, leading=BODY_PT * 1.25, spaceAfter=10)
    width = LETTER[0] - 2 * MARGIN_IN * inch - 12          # the page frame keeps 6 pt padding on each side
    items = _contact(header)
    just = ParagraphStyle("just", parent=body, alignment=TA_JUSTIFY)
    name = ParagraphStyle("name", fontName=bold, fontSize=NAME_PT * 2, leading=NAME_PT * 2 * 1.2, alignment=TA_CENTER,
                          spaceAfter=2)
    parts = []
    for text, url in items:
        t = escape(text).replace(" ", "&nbsp;")                    # never break inside "(555) 010-0000"
        parts.append(f'<link href="{escape(url)}">{t}</link>' if url else t)
    contact_markup = '<font color="#444444"> &nbsp;| &nbsp;</font>'.join(parts)
    size = CONTACT_PT
    while True:                                                    # the contact line must stay on one line
        contact = ParagraphStyle("contact", fontName=font, fontSize=size, leading=size * 1.3, alignment=TA_CENTER)
        _, height = Paragraph(contact_markup, contact).wrap(width, 1000)
        if height <= contact.leading * 1.01 or size <= 7:
            break
        size -= 0.25
    spaced = "&nbsp;".join(header.name.upper())
    story = [
        Paragraph(spaced, name),
        Paragraph(contact_markup, contact),
        HRFlowable(width="100%", thickness=0.75, color="#000000", spaceBefore=4, spaceAfter=18),
        Paragraph(escape(letter.date), ParagraphStyle("date", parent=body, spaceAfter=12)),
    ]
    for i, line in enumerate(letter.recipient):
        story.append(Paragraph(escape(line), ParagraphStyle(f"r{i}", parent=body,
                                                            spaceAfter=12 if i == len(letter.recipient) - 1 else 0)))
    story += [Paragraph(f"<b>Re: {escape(letter.re)}</b>", ParagraphStyle("re", parent=body, fontName=bold)),
              Paragraph(escape(letter.salutation), body)]
    keep = lambda t: escape(t).replace(" ± ", "&nbsp;±&nbsp;").replace(" vs. ", " vs.&nbsp;")  # noqa: E731  keep "0.98 ± 0.007" together
    story += [Paragraph(keep(p), just) for p in letter.paragraphs]
    story += [Paragraph(escape(letter.closing), ParagraphStyle("close", parent=body, spaceAfter=6)),
              Paragraph(escape(header.name), ParagraphStyle("sig", parent=body, fontName=bold, spaceAfter=0)),
              Spacer(1, 0)]
    path.parent.mkdir(parents=True, exist_ok=True)
    m = MARGIN_IN * inch
    SimpleDocTemplate(str(path), pagesize=LETTER, leftMargin=m, rightMargin=m, topMargin=m, bottomMargin=m,
                      title=f"{header.name} - Cover Letter - {letter.company}", author=header.name).build(story)
    return path


def page_count(pdf: Path) -> int:
    from pypdf import PdfReader
    return len(PdfReader(str(pdf)).pages)


def preview_png(pdf: Path, png: Path, scale: float = 1.2) -> Path:
    import pypdfium2 as pdfium
    page = pdfium.PdfDocument(str(pdf))[0]
    page.render(scale=scale).to_pil().save(png)
    return png
