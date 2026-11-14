"""A lightly tailored resume for one job, only when the posting calls for it (D64).

The candidate's Word resume (profile/resumes/<direction>.docx, next to the PDF) is read into skill
lines, entries and bullets. The model (task resume_tailor) decides from the posting whether to tailor
and may only reorder skills, skill lines and the bullets inside an entry, and reword up to 3 bullets in
the posting's words. The program checks every change and drops the ones that break a rule:

- a reordered skill line has exactly the same items, in the same " | " groups;
- a bullet order is a permutation of that entry's bullets;
- a reworded bullet keeps the same numbers, is at most 10% longer, and every capitalised or technical
  word in it is already on the resume (a tool or name from the posting that the resume lacks is refused);
- the result is one page once LibreOffice turns it into a PDF (otherwise the rewordings are dropped,
  then everything: the original resume is used).

Nothing here touches the original files. The output, named for the recruiter with the company in it
(Hao_Kang_Resume_JumpTrading.docx / .pdf), goes in the job's folder with tailor.json (what changed and
why). The Word file must say what the PDF says: if they differ, the PDF is used as it is.
"""
from __future__ import annotations

import copy
import json
import platform
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, Field

from docs_gen.factcheck import numbers
from docs_gen.resume_source import pdf_text, strip_contact
from llm.client import LLMError, load_prompt

HEADING = re.compile(r"^[A-Z][A-Z &/]{2,}$")
MAX_REWRITES = 3


# ---------------------------------------------------------------- reading the Word file

@dataclass
class Unit:
    id: str
    kind: str                  # "skill" | "entry" | "bullet"
    index: int                 # paragraph index in the document
    text: str
    entry: str | None = None   # a bullet's entry id


@dataclass
class Structure:
    units: list[Unit] = field(default_factory=list)

    def by_id(self) -> dict[str, Unit]:
        return {u.id: u for u in self.units}

    def bullets_of(self, entry: str) -> list[str]:
        return [u.id for u in self.units if u.kind == "bullet" and u.entry == entry]

    def skills(self) -> list[str]:
        return [u.id for u in self.units if u.kind == "skill"]

    def for_model(self) -> str:
        lines, section = [], None
        for u in self.units:
            lines.append(f"{u.id}: {u.text}" if u.kind != "entry" else f"\n{u.id}: {u.text}")
        return "\n".join(lines).strip()


def _is_bullet(p) -> bool:
    ppr = p._p.pPr
    return (ppr is not None and ppr.numPr is not None) or p.style.name.lower().startswith("list")


def read_structure(doc) -> Structure:
    s, section, n = Structure(), "", {"s": 0, "e": 0, "b": 0}
    entry, last_kind = None, None
    for i, p in enumerate(doc.paragraphs):
        text = p.text.replace("\t", "  ").strip()
        if not text:
            continue
        if HEADING.match(text):
            section, last_kind = text, "heading"
            continue
        if section == "SKILLS":
            n["s"] += 1
            s.units.append(Unit(f"s{n['s']}", "skill", i, text))
        elif "EXPERIENCE" in section or "PROJECT" in section:
            if _is_bullet(p):
                n["b"] += 1
                s.units.append(Unit(f"b{n['b']}", "bullet", i, text, entry))
                last_kind = "bullet"
            elif last_kind == "entry":             # a second header line (the title and dates)
                s.by_id()[entry].text += " | " + text
            else:
                n["e"] += 1
                entry = f"e{n['e']}"
                s.units.append(Unit(entry, "entry", i, text))
                last_kind = "entry"
    return s


# ---------------------------------------------------------------- the model's plan and its checks

class SkillLine(BaseModel):
    id: str
    items: str                                  # the line after its label, reordered


class EntryOrder(BaseModel):
    entry: str
    bullets: list[str]


class Rewrite(BaseModel):
    id: str
    text: str
    why: str = ""


class Plan(BaseModel):
    tailor: bool
    reason: str = ""
    skill_lines: list[SkillLine] = []
    skill_line_order: list[str] = []
    bullet_orders: list[EntryOrder] = []
    rewrites: list[Rewrite] = Field(default=[], max_length=10)


def _label_and_items(text: str) -> tuple[str, str]:
    label, _, items = text.partition(": ")
    return (label + ": ", items) if items else ("", text)


def _groups(items: str) -> list[list[str]]:
    return [sorted(x.strip() for x in g.split(",") if x.strip()) for g in items.split("|")]


TECH = re.compile(r"\b(?:[A-Za-z]*[A-Z][A-Za-z0-9.+#-]*[A-Z0-9][A-Za-z0-9.+#-]*|[A-Za-z]+\d[\w.+#-]*|[A-Z][a-z]+[A-Z]\w*)\b")


def _tech_words(text: str) -> set[str]:
    """Words that name something (MCP, Node.js, XGBoost, SQL, LLM-as-judge): they must already be on the resume."""
    return {w.lower() for w in TECH.findall(text)}


def check_plan(plan: Plan, s: Structure, resume_text: str) -> tuple[Plan, list[str]]:
    """The plan with the changes that break a rule taken out, and what was taken out and why."""
    units, dropped = s.by_id(), []
    ok = Plan(tailor=plan.tailor, reason=plan.reason)
    for sl in plan.skill_lines:
        u = units.get(sl.id)
        if u is None or u.kind != "skill":
            dropped.append(f"{sl.id}: not a skill line"); continue
        label, items = _label_and_items(u.text)
        new = sl.items.removeprefix(label).strip()
        if _groups(new) != _groups(items) or new.count("|") != items.count("|"):
            dropped.append(f"{sl.id}: the skills changed, not only their order"); continue
        if new != items:
            ok.skill_lines.append(SkillLine(id=sl.id, items=new))
    if plan.skill_line_order:
        if sorted(plan.skill_line_order) == sorted(s.skills()):
            if plan.skill_line_order != s.skills():
                ok.skill_line_order = plan.skill_line_order
        else:
            dropped.append("skill line order: not every skill line once")
    for eo in plan.bullet_orders:
        have = s.bullets_of(eo.entry)
        if sorted(eo.bullets) != sorted(have):
            dropped.append(f"{eo.entry}: the bullet order must use each of its bullets once"); continue
        if eo.bullets != have:
            ok.bullet_orders.append(eo)
    known = _tech_words(resume_text)
    for rw in plan.rewrites:
        u = units.get(rw.id)
        new = rw.text.strip().lstrip("•").strip()
        if len(ok.rewrites) >= MAX_REWRITES:
            dropped.append(f"{rw.id}: more than {MAX_REWRITES} rewordings"); continue
        if u is None or u.kind != "bullet":
            dropped.append(f"{rw.id}: not a bullet"); continue
        if numbers(new) != numbers(u.text):
            dropped.append(f"{rw.id}: the numbers changed"); continue
        if len(new) > len(u.text) * 1.1 + 5:
            dropped.append(f"{rw.id}: more than 10% longer"); continue
        if extra := sorted(_tech_words(new) - known):
            dropped.append(f"{rw.id}: names something the resume does not have ({', '.join(extra)})"); continue
        if new != u.text:
            ok.rewrites.append(Rewrite(id=rw.id, text=new, why=rw.why))
    return ok, dropped


def changed(plan: Plan) -> bool:
    return bool(plan.skill_lines or plan.skill_line_order or plan.bullet_orders or plan.rewrites)


# ---------------------------------------------------------------- applying it to the Word file

def apply_plan(doc, s: Structure, plan: Plan) -> None:
    paras = doc.paragraphs
    units = s.by_id()
    for sl in plan.skill_lines:                          # text first, while the indexes still hold
        p = paras[units[sl.id].index]
        runs = p.runs
        if len(runs) >= 2:
            runs[1].text = sl.items
            for r in runs[2:]:
                r.text = ""
        else:
            label, _ = _label_and_items(p.text)
            runs[0].text = label + sl.items
    for rw in plan.rewrites:
        runs = paras[units[rw.id].index].runs
        runs[0].text = rw.text
        for r in runs[1:]:
            r.text = ""

    def reorder(ids_now: list[str], ids_new: list[str]) -> None:
        elems = [paras[units[i].index]._p for i in ids_now]
        anchor = elems[0].getprevious()
        parent = elems[0].getparent()
        for e in elems:
            parent.remove(e)
        for e in reversed([paras[units[i].index]._p for i in ids_new]):
            anchor.addnext(e)

    if plan.skill_line_order:
        reorder(s.skills(), plan.skill_line_order)
    for eo in plan.bullet_orders:
        reorder(s.bullets_of(eo.entry), eo.bullets)


def describe(plan: Plan, s: Structure) -> list[str]:
    """What changed, in plain words for the review."""
    units, out = s.by_id(), []
    for sl in plan.skill_lines:
        label, _ = _label_and_items(units[sl.id].text)
        out.append(f"Skills, {label.rstrip(': ')}: reordered to \"{sl.items}\"")
    if plan.skill_line_order:
        out.append("Skill lines reordered: " + ", ".join(_label_and_items(units[i].text)[0].rstrip(": ") for i in plan.skill_line_order))
    for eo in plan.bullet_orders:
        name = re.split(r"\s{2,}| \| ", units[eo.entry].text)[0]
        out.append(f"{name}: bullets reordered: " + "; ".join(f"{n}. {units[b].text[:60]}..." for n, b in enumerate(eo.bullets, 1)))
    for rw in plan.rewrites:
        out.append(f"Reworded: \"{units[rw.id].text}\" -> \"{rw.text}\"" + (f" ({rw.why})" if rw.why else ""))
    return out


# ---------------------------------------------------------------- PDF (LibreOffice, D64)

def soffice() -> str | None:
    """The LibreOffice program, if installed."""
    cands = (["/Applications/LibreOffice.app/Contents/MacOS/soffice"] if platform.system() == "Darwin" else
             [r"C:\Program Files\LibreOffice\program\soffice.exe", r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"])
    for c in cands:
        if Path(c).exists():
            return c
    return shutil.which("soffice")


def to_pdf(docx: Path, out_dir: Path, timeout: int = 120) -> Path:
    exe = soffice()
    if exe is None:
        raise FileNotFoundError("LibreOffice is not installed: the tailored resume cannot be turned into a PDF (D64)")
    with tempfile.TemporaryDirectory() as profile:      # its own profile: never clashes with a LibreOffice window the user has open
        subprocess.run([exe, f"-env:UserInstallation={Path(profile).as_uri()}", "--headless", "--convert-to", "pdf",
                        "--outdir", str(out_dir), str(docx)], check=True, capture_output=True, timeout=timeout)
    pdf = out_dir / (docx.stem + ".pdf")
    if not pdf.exists():
        raise RuntimeError(f"LibreOffice did not write {pdf.name}")
    return pdf


# ---------------------------------------------------------------- the step

def recruiter_name(full_name: str, kind: str, company: str) -> str:
    """Hao_Kang_Resume_JumpTrading (the company in the file name, as Hao names his own files)."""
    who = re.sub(r"[^A-Za-z0-9]+", "_", full_name).strip("_")
    co = "".join(w[:1].upper() + w[1:] for w in re.findall(r"[A-Za-z0-9]+", re.sub(r"['’]", "", company)))   # Moody's -> Moodys
    return f"{who}_{kind}_{co}"


@dataclass
class Tailored:
    pdf: Path                      # the resume to upload (tailored or the original, named for the company)
    docx: Path | None
    tailored: bool
    reason: str = ""
    changes: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    note: str | None = None        # why the original was used although tailoring was wanted


def _same_text(docx_text: str, pdf: Path) -> bool:
    squash = lambda t: re.sub(r"[^a-z0-9]", "", strip_contact(t).lower())     # noqa: E731
    return squash(docx_text) == squash(pdf_text(pdf))


def tailor_resume(llm, job: dict, pdf: Path, folder: Path, full_name: str, convert=to_pdf, page_count=None) -> Tailored:
    """`pdf`: the direction's resume; its Word file is the same name with .docx. `job`: company, title, jd_text."""
    from docx import Document
    if page_count is None:
        from docs_gen.letter import page_count as page_count
    base = recruiter_name(full_name, "Resume", job["company"])
    out_pdf, out_docx = folder / f"{base}.pdf", folder / f"{base}.docx"

    def original(note: str | None = None, reason: str = "", dropped: list[str] | None = None) -> Tailored:
        shutil.copy2(pdf, out_pdf)
        src = pdf.with_suffix(".docx")
        if src.exists():
            shutil.copy2(src, out_docx)
        t = Tailored(out_pdf, out_docx if src.exists() else None, False, reason, [], dropped or [], note)
        _record(folder, t)
        return t

    src = pdf.with_suffix(".docx")
    if not src.exists():
        return original("no Word file next to the PDF: the resume is used as it is")
    doc = Document(str(src))
    if not _same_text("\n".join(p.text for p in doc.paragraphs), pdf):
        return original("the Word file and the PDF say different things: the PDF is used as it is")
    s = read_structure(doc)
    jd = (job.get("jd_text") or "")[:9000]
    data = (f"=== JOB ===\nCompany: {job['company']}\nTitle: {job['title']}\n\n{jd}\n"
            f"=== RESUME ===\n{s.for_model()}\n")
    try:
        raw = llm.ask("resume_tailor", load_prompt("resume_tailor"), data, Plan, max_tokens=6000)
    except LLMError as e:
        return original(f"the model could not be asked ({e}): the resume is used as it is")
    if not raw.tailor:
        return original(reason=raw.reason)
    plan, dropped = check_plan(raw, s, "\n".join(u.text for u in s.units))
    if not changed(plan):
        return original("nothing the model proposed passed the checks", raw.reason, dropped)

    for attempt in (plan, Plan(tailor=True, reason=plan.reason, skill_lines=plan.skill_lines,
                               skill_line_order=plan.skill_line_order, bullet_orders=plan.bullet_orders)):
        if not changed(attempt):
            continue
        d = Document(str(src))
        apply_plan(d, read_structure(d), attempt)
        d.save(str(out_docx))
        try:
            made = convert(out_docx, folder)
        except Exception as e:                              # LibreOffice missing or failed
            out_docx.unlink(missing_ok=True)
            return original(f"the tailored Word file could not be turned into a PDF ({e})", plan.reason, dropped)
        if made != out_pdf:
            shutil.move(made, out_pdf)
        if page_count(out_pdf) == 1:
            if attempt is not plan:
                dropped.append("the rewordings made it longer than one page: only the reordering is kept")
            t = Tailored(out_pdf, out_docx, True, plan.reason, describe(attempt, s), dropped)
            _record(folder, t)
            return t
    out_pdf.unlink(missing_ok=True)
    out_docx.unlink(missing_ok=True)
    return original("the tailored resume did not fit on one page", plan.reason, dropped)


def _record(folder: Path, t: Tailored) -> None:
    (folder / "tailor.json").write_text(json.dumps({
        "tailored": t.tailored, "file": t.pdf.name, "reason": t.reason, "changes": t.changes,
        "dropped": t.dropped, "note": t.note}, ensure_ascii=False, indent=1), encoding="utf-8")
