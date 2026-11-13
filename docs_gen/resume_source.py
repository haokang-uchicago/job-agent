"""The resume a job is applied with, as the only source of the candidate's experience (D61).

Cover letters and open form questions may only use what this resume says, and are checked against it.
The resume's text is split into numbered units ("r1", "r2", ...): a heading, an entry line (school, job,
project with its dates) or one bullet with its wrapped continuation lines. The model cites these ids.

Contact details (email, phone, links) are removed before anything is sent to the model; the letter's
header comes from the fact sheet's identity, added locally.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from docs_gen.factcheck import numbers

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"\(?\+?\d{0,3}\)?[\s.-]?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}")
LINK = re.compile(r"(?:https?://)?(?:www\.)?(?:linkedin\.com|github\.com)/\S*", re.I)
BULLET = re.compile(r"^\s*[•●▪◦\-–]\s+")
DATE = re.compile(r"\b\d{1,2}/\d{4}\b")
HEADING = re.compile(r"^[A-Z][A-Z &/]{2,}$")                        # SKILLS, PROFESSIONAL EXPERIENCE


def strip_contact(text: str) -> str:
    text = LINK.sub("", EMAIL.sub("", text))
    text = PHONE.sub("", text)
    return re.sub(r"(?:\s*\|\s*)+", " | ", text).strip(" |")


def pdf_text(pdf: Path) -> str:
    from pypdf import PdfReader
    return "\n".join((page.extract_text() or "") for page in PdfReader(str(pdf)).pages)


@dataclass
class ResumeSource:
    """`units`: id -> text. Has the two methods the fact check uses: numbers() and index()."""
    name: str                                         # "AI_E.pdf"
    units: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_text(cls, text: str, name: str = "resume") -> ResumeSource:
        units: list[str] = []
        wrapped = False                               # the previous line ended in a space: it runs on (pypdf)
        for raw in text.splitlines():
            line = strip_contact(raw.strip())
            if line:
                if BULLET.match(line):
                    units.append(BULLET.sub("", line))
                elif wrapped and units and not HEADING.match(line):
                    units[-1] = f"{units[-1]} {line}"
                else:
                    units.append(line)
            wrapped = raw.endswith((" ", "\t"))
        return cls(name, {f"r{i}": u for i, u in enumerate(units, 1)})

    @classmethod
    def from_pdf(cls, pdf: Path) -> ResumeSource:
        return cls.from_text(pdf_text(pdf), pdf.name)

    def index(self) -> dict[str, str]:
        return dict(self.units)

    def numbers(self) -> set[str]:
        """Numbers the resume states, without its dates (else "12" from "12/2027" would pass any 12)."""
        return numbers(DATE.sub(" ", " ".join(self.units.values())))

    def for_model(self) -> str:
        return "\n".join(f"{k}: {v}" for k, v in self.units.items())



def read_resume(pdf: Path | None) -> ResumeSource | None:
    """The resume read for the model, or None when there is none or it cannot be read (open questions
    are then asked, not written)."""
    if pdf is None or not pdf.exists():
        return None
    try:
        src = ResumeSource.from_pdf(pdf)
    except Exception:                                 # not a readable PDF
        return None
    return src if src.units else None
