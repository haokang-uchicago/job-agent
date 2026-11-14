"""Render a cover letter to Word and PDF (DESIGN §7.5, D48).

The layout follows the University of Chicago Career Advancement guidance and Hao's own letter to
William Blair: Times 12 pt, one-inch margins, a left-aligned header (name, city, phone, email, date),
the recipient lines, the salutation, justified paragraphs, "Sincerely," and the name. No rule, no
graphics, no "Re:" line. Letter size.

Both files come from the same `Letter` content: python-docx writes the .docx, reportlab writes
the .pdf directly (no Word or LibreOffice needed, works on Mac and Windows). The one-page check
and the PNG preview use the PDF.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_validator

MARGIN_IN = 1.0                 # UChicago guidance: one-inch margins, 10-12 pt standard font (D48)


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
BODY_PT = 12
FONT_DOCX = "Times New Roman"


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


# ---------------------------------------------------------------- Word

def _lines(letter: Letter, header: Header) -> list[tuple[str, str, int]]:
    """(kind, text, points after) in page order; kind is "line" (left, no space) or "para" (justified)."""
    head = [header.name, header.location, *([header.phone] if header.phone else []), header.email, letter.date]
    out = [("line", x, 0) for x in head[:-1]] + [("line", head[-1], 12)]
    out += [("line", x, 12 if i == len(letter.recipient) - 1 else 0) for i, x in enumerate(letter.recipient)]
    out += [("line", letter.salutation, 10)] + [("para", x, 10) for x in letter.paragraphs]
    return out + [("line", letter.closing, 0), ("line", header.name, 0)]


def render_docx(letter: Letter, header: Header, path: Path) -> Path:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(sec, side, Inches(MARGIN_IN))
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = FONT_DOCX, Pt(BODY_PT)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), FONT_DOCX)
    for kind, text, after in _lines(letter, header):
        p = doc.add_paragraph(text)
        f = p.paragraph_format
        f.space_before, f.space_after, f.line_spacing = Pt(0), Pt(after), 1.0
        if kind == "para":
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    return path


# ---------------------------------------------------------------- PDF

def render_pdf(letter: Letter, header: Header, path: Path) -> Path:
    """Times 12 pt, one-inch margins, left-aligned header, justified body (UChicago guidance, D48).
    Times is one of the PDF standard fonts: no font file is needed on Mac or Windows."""
    from xml.sax.saxutils import escape

    from reportlab.lib.enums import TA_JUSTIFY, TA_LEFT
    from reportlab.lib.pagesizes import letter as LETTER
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate

    keep = lambda t: escape(t).replace(" ± ", "&nbsp;±&nbsp;").replace(" vs. ", " vs.&nbsp;")  # noqa: E731  keep "0.98 ± 0.007" together
    story = []
    for i, (kind, text, after) in enumerate(_lines(letter, header)):
        style = ParagraphStyle(f"s{i}", fontName="Times-Roman", fontSize=BODY_PT, leading=BODY_PT * 1.17,
                               spaceAfter=after, alignment=TA_JUSTIFY if kind == "para" else TA_LEFT)
        story.append(Paragraph(keep(text), style))
    path.parent.mkdir(parents=True, exist_ok=True)
    m = MARGIN_IN * inch
    SimpleDocTemplate(str(path), pagesize=LETTER, leftMargin=m - 6, rightMargin=m - 6, topMargin=m - 6, bottomMargin=m - 6,
                      title=f"{header.name} - Cover Letter - {letter.company}", author=header.name).build(story)
    return path      # (the page frame adds 6 pt padding on each side: the text sits one inch from the edge)


def page_count(pdf: Path) -> int:
    from pypdf import PdfReader
    return len(PdfReader(str(pdf)).pages)


def preview_png(pdf: Path, png: Path, scale: float = 1.2) -> Path:
    import pypdfium2 as pdfium
    page = pdfium.PdfDocument(str(pdf))[0]
    page.render(scale=scale).to_pil().save(png)
    return png
