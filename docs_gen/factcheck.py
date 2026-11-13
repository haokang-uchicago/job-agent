"""Fact check a cover letter draft before anyone sees it (DESIGN §7.5).

Checks, each giving a plain-language problem for the user ("需要看一眼") rather than an error:
- every number in the letter is in the resume it goes with (D61), or in the job posting (company
  numbers), or is a year / the posting's term ("Summer 2027");
- every resume line a paragraph cites exists (ids "r12");
- a paragraph with numbers about the candidate cites the lines they come from, and the letter cites
  at least 2 lines;
- length: 280-400 words (the template aims for 300-380), one page (checked after rendering);
- no visa / sponsorship / salary talk (the form answers those, from the knowledge base).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
FORBIDDEN = re.compile(r"\b(?:visa|sponsor\w*|h-?1b|opt\b|cpt\b|work authori[sz]ation|green card|salary|compensation)\b", re.I)
WORDS = (280, 400)


@dataclass
class Check:
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in NUM.findall(text)}


def check_letter(paragraphs: list[str], sources: list[list[str]], source, job_text: str) -> Check:
    """`source`: what the candidate's claims may come from, with numbers() and index() (a ResumeSource)."""
    c = Check()
    known = source.numbers() | numbers(job_text)
    body = " ".join(paragraphs)
    unknown = sorted(n for n in numbers(body) - known if not re.fullmatch(r"20\d\d", n))
    if unknown:
        c.problems.append(f"numbers not in the resume or the posting: {', '.join(unknown)}")
    ids = source.index()
    sources = [[s.strip().lower() for s in src] for src in sources]
    bad = sorted({s for src in sources for s in src if s not in ids})
    if bad:
        c.problems.append(f"cites resume lines that do not exist: {', '.join(bad)}")
    job_numbers = numbers(job_text)
    for i, (p, src) in enumerate(zip(paragraphs, sources), 1):
        own = {n for n in numbers(p) - job_numbers if not re.fullmatch(r"20\d\d", n)}
        if own and not src:                          # a number about the candidate must say where it comes from
            c.problems.append(f"paragraph {i} has numbers ({', '.join(sorted(own))}) but cites no resume line")
    if len({s for src in sources for s in src}) < 2:
        c.problems.append("cites fewer than 2 resume lines: the letter needs concrete evidence")
    if m := FORBIDDEN.search(body):
        c.problems.append(f"mentions {m.group(0)!r}: visa and pay belong on the form, not in the letter")
    n = len(body.split())
    if not WORDS[0] <= n <= WORDS[1]:
        c.problems.append(f"{n} words (aim for 300-380)")
    return c
