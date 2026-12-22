"""Polishing the user's own short answer (D74, mockup docs/ui/mockup-polish-answer.html confirmed 2026-12-21).

The model gets only the question, what the user wrote, and the job's company and title, and returns a
rewrite plus at most one Chinese hint of something the user could add (task answer_polish). The program
checks the rewrite before showing it: no number the user did not write, not much longer than theirs.
Nothing is saved from here: the page shows the rewrite next to the user's text, and only the user's
"use this" replaces it; the user then still saves as usual.
"""
from __future__ import annotations

import difflib
import json
import re

from pydantic import BaseModel

from kb.store import looks_sensitive
from llm.client import load_prompt

MAX_IN = 6000
NUM = re.compile(r"\d+(?:[.,]\d+)*")
TOKEN = re.compile(r"\s+|[^\s]+")


class PolishOut(BaseModel):
    text: str
    hint_zh: str = ""


class PolishError(ValueError):
    pass


def _numbers(s: str) -> set[str]:
    return {n.replace(",", "") for n in NUM.findall(s)}


def problem(before: str, after: str) -> str | None:
    """Why a rewrite cannot be shown, or None."""
    if not after.strip():
        return "the rewrite is empty"
    extra = _numbers(after) - _numbers(before)
    if extra:
        return "the rewrite has numbers you did not write: " + ", ".join(sorted(extra))
    if len(after) > max(len(before) * 1.6, len(before) + 300):
        return "the rewrite is much longer than your answer"
    return None


def segments(before: str, after: str) -> list[list]:
    """The rewrite as [text, changed] pieces, word by word, so the page can mark what moved or changed."""
    a, b = TOKEN.findall(before), TOKEN.findall(after)
    out: list[list] = []
    for op, _, _, j1, j2 in difflib.SequenceMatcher(None, [t.lower() for t in a], [t.lower() for t in b],
                                                     autojunk=False).get_opcodes():
        if j1 == j2:
            continue
        piece, changed = "".join(b[j1:j2]), op != "equal"
        if changed and not piece.strip():
            changed = False
        if out and out[-1][1] == changed:
            out[-1][0] += piece
        else:
            out.append([piece, changed])
    return out


def polish(llm, question: str, text: str, company: str | None = None, title: str | None = None) -> dict:
    """{"text", "hint_zh", "segments"} for the user's own answer. Raises ValueError for input that cannot
    be polished, PolishError when the model's rewrite fails the checks twice."""
    text = (text or "").strip()
    if not text:
        raise ValueError("write something first")
    if len(text) > MAX_IN:
        raise ValueError("the answer is too long to polish")
    if looks_sensitive(question or ""):
        raise ValueError("sensitive questions are not polished")
    data = json.dumps({"question": question or "", "company": company or "", "job_title": title or "",
                       "answer": text}, ensure_ascii=False, indent=1)
    why = None
    for attempt in range(2):
        instr = load_prompt("answer_polish")
        if why:
            instr += f"\n\nYour previous rewrite was rejected: {why}. Follow the rules strictly."
        out = llm.ask("answer_polish", instr, data, PolishOut, max_tokens=3000)
        new = out.text.strip().strip('"').strip()
        why = problem(text, new)
        if why is None:
            return {"text": new, "hint_zh": out.hint_zh.strip(), "segments": segments(text, new)}
    raise PolishError(why)
