"""Decide the answer to every question of a form (DESIGN §7.2 steps 5 and 7, D7, D54).

Order, per question:
1. files: the resume, and the cover letter (always attached, even when optional), and the user's
   unofficial transcript when the question asks for a transcript (D75); any other file (portfolio,
   work sample) is the user's to give when required, left out when optional;
2. the knowledge base, same wording (`kb_exact`): used as it is when the form takes text, or when
   the answer is plainly one of the options ("Yes (F-1 ...)" -> "Yes");
3. everything else goes to the model in one call (task form_match): it may only point at a
   knowledge-base entry and copy an option; the program checks that the entry exists, that the
   option is on the form, and for sensitive questions that the answer says what the user's entry
   says (`kb_semantic`);
4. required free-text questions about the candidate's work or interest are written by the model
   from the resume sent with this application (D61) and the job (task open_question, `generated`), numbers checked;
5. what is left: required -> the user is asked (kb_pending, application needs_answer);
   optional -> left blank and listed (D54).

Sensitive questions (CLAUDE.md hard rule 6) are never written by the model and never guessed: only
an entry the user confirmed answers them. Nothing here touches the page.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field as PField

from apply.form import Field, Form
from kb.store import Entry, add_pending, all_entries, find_alias, find_exact, kb_wording, looks_sensitive, normalize
from llm.client import LLMError, load_prompt

Source = Literal["kb_exact", "kb_semantic", "generated", "guessed", "file", "rule", "none"]
Status = Literal["ok", "ask", "blank"]
SENSITIVE_SECTIONS = re.compile(r"eeo|diversity|demographic|survey|self.?identif|consent|voluntary", re.I)
def transcript_path():
    from apply.folders import TRANSCRIPT
    return TRANSCRIPT


RESUME = re.compile(r"resume|\bcv\b|curriculum vitae", re.I)
COVER = re.compile(r"cover\s*letter", re.I)
TRANSCRIPT_Q = re.compile(r"transcript", re.I)
# "Current company / employer" alone: Hao is a full-time student, his last internship ended (D93).
# Not "current or most recent ..." or "previous ...", which still take the most recent job.
CURRENT_CO = re.compile(r"\bcurrent(ly)?\s+(company|employer|organi[sz]ation|workplace)\b|"
                        r"\bwhere do you (currently )?work\b|\bcompany you (currently )?work (for|at)\b", re.I)
NOT_CURRENT_ONLY = re.compile(r"most recent|previous|past|former|recent or current|agreement|bonded|"
                              r"non-?compete|relative|family|employ(ed|ee)s? (of|at|by)", re.I)
MIN_CONF, MIN_CONF_SENSITIVE = 0.75, 0.85
OPTIONS_SENT = 80
# contact details never go to the model: it only picks the entry, the program copies the answer
PRIVATE = re.compile(r"e-?mail|phone|address|street|zip|postal|linkedin|github|website|portfolio|url", re.I)
WITHHELD = "(private: the program fills this in)"
# "now or in the future": a "No" needs an entry about the future, not one about now or this internship only
SPONSOR = re.compile(r"sponsor", re.I)
LATER = re.compile(r"\bfuture\b|\bever\b|any\s*time|at any point", re.I)
NEG = re.compile(r"\b(no|not|don'?t|won'?t|never)\b", re.I)
# "for any employer", "without restriction", "without sponsorship", "independently": narrower than "authorized to work"
QUALIFIED = re.compile(r"any\s+employer|without\s+(?:any\s+)?restrictions?|without\s+(?:\S+\s+){0,3}sponsorship|"
                       r"independently|time\s+limit", re.I)


# The user's standing rules (D68, 2026-12-20): a required consent, acknowledgement or terms question is
# agreed to without asking; a required demographic question the knowledge base does not answer gets the
# form's "decline to answer" option. Optional ones stay blank (D54): marketing, sharing with partners.
CONSENT = re.compile(r"\bagree\b|arbitration agreement|consent|acknowledg|\baccept\b|certif|attest|terms|condition|privacy|policy|notice|arbitration|"
                     r"i (?:have )?read|i understand|confirm (?:that|i)|truthful|accurate|electronic signature|"
                     r"authori[sz]e .{0,60}(?:verify|check|contact|process|share|retain|store|record)", re.I)
NOT_CONSENT = re.compile(r"sponsor|visa|authori[sz]ed to work|work authori|legally (?:authori|eligible|able|permitted|allowed)|citizen|clearance|salary|compensation|"
                         r"criminal|convict|felony|misdemeanor|years of age|\b18\b|related to (?:a|an|any|anyone|someone)\b|relative|employed by|"
                         r"worked (?:at|for)|previously|export|u\.?s\.? person|eligib|relocat|travel|on-?site|commute|"
                         r"start date|graduat|degree|gpa|non-?compete|notice period", re.I)
AFFIRM = re.compile(r"^\s*(?:yes\b|i\s+(?:\w+\s+)?(?:agree|acknowledge|accept|consent|confirm|certify|understand|have read|"
                    r"authori[sz]e|attest)|agree|accept|acknowledge|consent|confirm|understood|ok\b|okay\b)", re.I)
DEMOGRAPHIC = re.compile(r"gender|\bsex\b|\brace\b|ethnic|hispanic|latin[oax]|veteran|disabilit|sexual orientation|"
                         r"transgender|pronoun|lgbt", re.I)
DECLINE = re.compile(r"decline|prefer not|not to (?:answer|say|disclose|self)|don'?t wish|do not wish|choose not|"
                     r"rather not|not wish to", re.I)


# a question about a fact ("Do you have any agreement with your employer?") is not an agreement to make
FACT_QUESTION = re.compile(r"^\s*(?:do|have|are|were|did|is|was|will|would|can|could|has)\s+you\b"
                           r"(?!.{0,40}(?:\bagree\b|consent|\baccept\b|acknowledg|certify|understand|\bread\b))", re.I)


def consent_option(f: Field) -> str | None:
    """The option that agrees, for a required consent / acknowledgement / terms question (D68)."""
    one_box = f.kind == "multi_choice" and len(f.options or []) == 1      # a group of one box ("I have read ...")
    if not f.required or (f.kind not in ("choice", "checkbox") and not one_box) or not f.options:
        return None
    text = " ".join(x for x in (f.label, f.description[:400], f.section or "") if x)
    only = f.options[0] if len(f.options) == 1 else None
    if (only and len(f.label) > 150 and AFFIRM.search(only) and not NEG.search(only)
            and CONSENT.search(f"{text} {only}")):
        return only        # a long statement whose one option affirms it (TRI, ASM): mentioning export or citizenship
                           # in the legal text does not make it a question with another answer
    if not CONSENT.search(text) or NOT_CONSENT.search(f.label) or FACT_QUESTION.search(f.label):
        return None
    if one_box and not AFFIRM.search(f.options[0]):
        return None
    if f.kind == "checkbox" and len(f.options) == 1 or one_box:
        return f.options[0]                          # ticking the one box is agreeing
    ok = [o for o in f.options if AFFIRM.search(o) and not NEG.search(o) and not re.search(r"disagree|decline", o, re.I)]
    return ok[0] if ok else None


def decline_option(f: Field) -> str | None:
    """A required demographic question the knowledge base does not answer: the form's "decline" option (D68)."""
    if not f.required or f.kind not in ("choice", "multi_choice") or not f.options:
        return None
    text = " ".join(x for x in (f.label, f.section or "") if x)
    if not (DEMOGRAPHIC.search(text) or SENSITIVE_SECTIONS.search(f.section or "") and DEMOGRAPHIC.search(" ".join(f.options))):
        return None
    ok = [o for o in f.options if DECLINE.search(o)]
    return ok[0] if ok else None


class Answer(BaseModel):
    key: str
    label: str
    kind: str
    value: str | None = None                  # text to type, the chosen option, or "resume" / "cover_letter" for files
    values: list[str] = PField(default_factory=list)   # multi_choice
    source: Source = "none"
    status: Status = "ok"
    kb_id: int | None = None
    sensitive: bool = False
    confidence: float | None = None
    sources: list[str] = PField(default_factory=list)  # fact ids behind a generated answer
    problems: list[str] = PField(default_factory=list)  # what the user should look at
    note: str = ""
    picked: str | None = None                 # filled in by the filler: the picker option it clicked
    kb_answer: str | None = None              # the knowledge-base answer behind it, with its notes (for the option chooser)
    digits_only: str | None = None            # what to type instead when the box keeps digits only (salary boxes)
    alternatives: list[str] = PField(default_factory=list)   # tried in order when a picker's list lacks the value


class Plan(BaseModel):
    answers: list[Answer]

    @property
    def needs_answer(self) -> bool:
        return any(a.status == "ask" for a in self.answers)

    def review_level(self, cover_letter_counts: bool = True) -> str:
        """direct: every answer is the user's own, word for word; look: something was matched or written (§7.2 step 7)."""
        for a in self.answers:
            if a.status != "ok":
                continue
            if a.source in ("kb_semantic", "generated") or a.problems:
                return "look"
            if a.source == "file" and a.value == "cover_letter" and cover_letter_counts:
                return "look"
        return "direct"

    def get(self, key: str) -> Answer | None:
        return next((a for a in self.answers if a.key == key), None)


# ---------------------------------------------------------------- model replies

class Match(BaseModel):
    key: str
    kb_id: int | None = None
    value: str | None = None
    values: list[str] = PField(default_factory=list)
    confidence: float = PField(default=0, ge=0, le=1)
    open: bool = False
    note: str = ""


class MatchOut(BaseModel):
    matches: list[Match]


class Written(BaseModel):
    key: str
    answer: str
    sources: list[str] = PField(default_factory=list)


class WrittenOut(BaseModel):
    answers: list[Written]


# ---------------------------------------------------------------- helpers

def is_sensitive(f: Field) -> bool:
    return looks_sensitive(f.label) or looks_sensitive(f.description[:200]) or bool(SENSITIVE_SECTIONS.search(f.section or ""))


def pick_option(answer: str, options: list[str]) -> str | None:
    """The option a stored answer plainly means: same words, or the answer starts with it ("Yes (F-1 ...)")."""
    a = normalize(answer)
    if not a:
        return None
    norm = {o: normalize(o) for o in options}
    same = [o for o, n in norm.items() if n == a]
    if same:
        return same[0]
    starts = [o for o, n in norm.items() if n and re.match(re.escape(n) + r"\b", a)]
    if starts:
        return max(starts, key=lambda o: len(norm[o]))
    longer = [o for o, n in norm.items() if re.match(re.escape(a) + r"\b", n)]
    return longer[0] if len(longer) == 1 else None


def _yes_no(s: str) -> str | None:
    m = re.match(r"\s*(yes|no)\b", s or "", re.I)
    return m.group(1).lower() if m else None


def _about_later(question: str) -> bool:
    """Asks about the future too; the entry's own notes in brackets ("(asked separately from the future)") do not count."""
    return bool(LATER.search(re.sub(r"\([^)]*\)", " ", question or "")))


def _says_no(value: str) -> bool:
    yn = _yes_no(value)
    return yn == "no" if yn else bool(NEG.search(value or ""))


def now_entry_for_later(label: str, entry_question: str, values: list[str]) -> bool:
    """A sponsorship question about now or the future answered "No" from an entry about now only (Nuro,
    2026-11-13: "Do you now, or will you in the future, require sponsorship?" got "No" from "Will you need
    sponsorship for this internship itself?"). Needing it now means needing it now or later, so a "Yes" from
    such an entry stands; a "No" does not follow from it."""
    return (bool(SPONSOR.search(label)) and _about_later(label) and not _about_later(entry_question)
            and any(_says_no(v) for v in values if v))


def _narrowing(text: str) -> set[str]:
    kinds = set()
    for m in QUALIFIED.finditer(text or ""):
        w = m.group(0).lower()
        kinds.add("any employer" if "employer" in w else "sponsorship" if "sponsor" in w else "restriction")
    return kinds


def narrow_entry(label: str, entries: dict[int, Entry]) -> Entry | None:
    """The one entry asked the same narrow way as this question ("for any employer" -> the user's entry about
    any employer), when the model pointed at a plainer one."""
    want = _narrowing(label)
    hits = [e for e in entries.values() if want and want <= _narrowing(e.question)]
    return hits[0] if len(hits) == 1 else None


def plain_entry_for_qualified(label: str, entry_question: str) -> bool:
    """A work-authorization question narrowed by "any employer / without restriction / without sponsorship"
    answered from an entry that only says whether the user may work (Sola, 2026-11-13: "authorized to work
    for any employer?" got "Yes" from "Are you legally authorized to work in the United States?"). Only an
    entry asked the same narrow way answers it."""
    return bool(QUALIFIED.search(label)) and not QUALIFIED.search(entry_question)


def agrees(value: str, entry_answer: str) -> bool:
    """A sensitive answer may not turn the user's Yes into a No, or the other way round."""
    v, e = _yes_no(value), _yes_no(entry_answer)
    return v is None or e is None or v == e


def kb_for(conn: sqlite3.Connection, company: str | None) -> list[Entry]:
    from mail.match import same_company
    return [e for e in all_entries(conn) if e.category != "company" or (company and same_company(company, e.company))]


# ---------------------------------------------------------------- the plan

# Questions the user answered once "for any wording" (D91): the model's matching was unsure about these
# (0.55-0.6 for "desired annual salary"), so plain patterns point at the user's entry instead.
_PAY = r"(?:salary|compensation|\bpay\b|\bctc\b|cost to company|wage)"
ANY_WORDING = [
    (re.compile(r"^\W*(?:name|full name|your name|your full name|legal name|full legal name|signature|"
                r"electronic signature|signature \(type your full name\))\W*$", re.I),
     "Full name", ("text",)),                       # the disability form's "Name" (Worldpac, 2026-12-27)
    (re.compile(r"\b(?:relative|related|family|familial)\b[^?]{0,80}\b(?:public official|government official|"
                r"senior public|politically exposed)|\bpolitically exposed person", re.I),
     "Are you a relative of a public official (any wording)?", ("choice", "checkbox")),
    (re.compile(r"\b(?:citizen|national|resident|citizenship)\b[^?]{0,80}\b(?:cuba|iran|north korea|syria|sudan|crimea)\b", re.I),
     "Are you a citizen of a sanctioned country such as Cuba, Iran, North Korea, Syria (any wording)?", ("choice", "checkbox")),
    (re.compile(r"\b(?:related to|relatives?|family members?|familial|romantic|close personal relationship|know anyone|"
                r"know someone|friends? or relatives?|acquainted with)\b[^?]{0,80}\b(?:works?|working|employ\w*|staff|current)", re.I),
     "Are you related to, or do you know, anyone who works at this company (any wording)?", ("choice", "checkbox")),
    (re.compile(r"^\W*if (?:yes|so)\b[^?]{0,80}\b(?:relationship|relative|related|the individual|the person|"
                r"the employee|their name|institution name)", re.I),
     "If yes, give the person's name / relationship (follow-up to a relative or connection question, any wording)",
     ("text", "long_text")),
    (re.compile(r"^\W*have you\b[^?]{0,40}\b(?:convicted|pled guilty|plead guilty|pleaded guilty)", re.I),
     "Have you ever been convicted of a crime (any wording)?", ("choice", "checkbox")),
    (re.compile(r"\b(?:are there any|do you (?:need|require)|will you (?:need|require)|would you (?:need|require))"
                r" (?:any )?(?:reasonable )?accommodations?\b", re.I),
     "Will you need any accommodation to do the job (any wording)?", ("choice", "checkbox")),
    (re.compile(r"\bcurrent\b[^?]{0,40}\b(?:salary|compensation|ctc|cost to company|bonus|payout|rsus?|stock|pay|wage)\b", re.I),
     "Current salary / compensation / CTC / bonus / stock (any wording)", ("text", "long_text")),
    (re.compile(r"\bbonded\b|\bservice bond\b", re.I),
     "Are you bonded to your current employer or school (any wording)?", ("text", "long_text", "choice")),
    (re.compile(r"\b(?:consent|agree|willing|authori[sz]e|submit|undergo)\b[^?]{0,60}\bbackground (?:check|screen|investigation)", re.I),
     "Are you willing to consent to a background check (any wording)?", ("choice", "checkbox")),
    (re.compile(r"^\W*(?:will|do|would) you\b(?:[^?]{0,40}\bnow or\b[^?]{0,30}\bfuture\b[^?]{0,40}\bsponsor"
                r"|[^?]{0,60}\bsponsor[^?]{0,60}\bnow or\b[^?]{0,20}\bfuture)", re.I),
     "Will you now or in the future require visa sponsorship (e.g. H-1B)?", ("choice",)),
    (re.compile(r"\b(?:legally )?(?:permitted|authori[sz]ed|eligible|able)\s+to\s+(?:legally\s+)?work\s+in\s+"
                r"(?:the|this)\s+(?:country|united states|u\.?\s?s\.?)\b", re.I),
     "Are you legally authorized to work in the United States?", ("choice",)),   # Axos, Finastra (2026-12-28): always Yes
    (re.compile(rf"(?:desired|expected|expectations?|requirements?|target)\b[^?]{{0,40}}{_PAY}|{_PAY}[^?]{{0,30}}"
                r"\b(?:expectations?|requirements?|desired|expected)\b", re.I),
     "Desired salary / expected compensation (any wording)", ("text", "long_text")),
]
NOT_DESIRED = re.compile(r"\b(?:current|previous|last|prior)\b", re.I)


DISABILITY_FORM = "Disability status (Form CC-305)"


def any_wording(f: Field, entries: dict[int, "Entry"]) -> "Entry | None":
    if f.kind in ("choice", "multi_choice", "checkbox") and any(re.search(r"\bhave (?:a|had a) disability", o, re.I) for o in f.options):
        # the federal disability form (CC-305): its question is often just "Please check one of the boxes below"
        return next((e for e in entries.values() if normalize(e.question) == normalize(DISABILITY_FORM)), None)
    for pattern, question, kinds in ANY_WORDING:
        if f.kind not in kinds or not pattern.search(f.label):
            continue
        if question.startswith("Desired") and NOT_DESIRED.search(f.label):
            continue
        if question.startswith("Will you now") and re.search(r"\bwithout\b|authori[sz]ed", f.label, re.I):
            continue                                 # "authorized to work without sponsorship now or in the future" is the opposite
        if question.startswith("Are you legally") and re.search(r"\bwithout\b|\bsponsor|\brestriction|\b(?:any|all) employers?\b",
                                                                f.label, re.I):
            continue                                 # "...without sponsorship / for any employer" has its own answer (No)
        return next((e for e in entries.values() if normalize(e.question) == normalize(question)), None)
    return None


def plan_answers(form: Form, conn: sqlite3.Connection, llm, job: dict, source=None) -> Plan:
    """`job`: company, title, job_type ("intern" | "new_grad"), jd_text. `source`: the resume uploaded with
    this application, read as a ResumeSource (D61): open questions may only use what it says."""
    company = job.get("company")
    entries = {e.id: e for e in kb_for(conn, company)}
    answers: dict[str, Answer] = {}
    to_model: list[tuple[Field, Entry | None]] = []
    for f in form.fields:
        a = Answer(key=f.key, label=f.label, kind=f.kind, sensitive=is_sensitive(f))
        answers[f.key] = a
        if f.kind == "file":
            if RESUME.search(f.label) or f.key in ("resume", "_systemfield_resume"):
                a.value, a.source = "resume", "file"
            elif COVER.search(f.label) or f.key == "cover_letter":
                a.value, a.source = "cover_letter", "file"
            elif TRANSCRIPT_Q.search(f.label) and transcript_path().exists():
                a.value, a.source = "transcript", "file"
            else:
                a.status, a.note = ("ask", "a file only you can give") if f.required else ("blank", "optional file")
            continue
        if (CURRENT_CO.search(f.label) and not NOT_CURRENT_ONLY.search(f.label)
                and f.kind in ("text", "long_text")):
            if f.required:                           # D93: a student now; the internship has ended
                a.value, a.source, a.confidence = "University of Chicago", "rule", 1.0
                a.note = "current company: a full-time student (your rule)"
            else:
                a.status, a.note = "blank", "current company: left blank, you are a student (your rule)"
            continue
        # saved with its part of the form ("Start date month (Education)"), else by the wording alone
        hit = (find_exact(conn, kb_wording(f.label, f.section), company, f.description)
               or find_exact(conn, f.label, company, f.description))
        if hit is None:                              # another wording the user confirmed once (D65)
            al = find_alias(conn, f.label, company, f.description, f.section)
            if al:
                hit = Entry(al.kb_id, "alias", al.company, al.question, al.answer, a.sensitive, 0)
        if hit is None:                              # a question the user answered once for every wording
            hit = any_wording(f, entries)
        if hit and not f.searchable:
            if f.kind == "multi_choice" and f.options:
                parts = [x for x in re.split(r"\s*;\s*", hit.answer) if x]       # "Mandarin; Cantonese"
                picked = [pick_option(x, f.options) for x in parts]
                if parts and all(picked):
                    a.value, a.values = None, list(dict.fromkeys(picked))
                    a.source, a.kb_id, a.confidence = "kb_exact", hit.id, 1.0
                    continue
            elif f.kind in ("choice", "checkbox") and f.options:
                opt = pick_option(hit.answer, f.options)
                if opt:
                    a.value, a.values = opt, []
                    a.source, a.kb_id, a.confidence = "kb_exact", hit.id, 1.0
                    continue
            elif f.kind not in ("choice", "multi_choice", "checkbox", "date", "number"):
                a.value, a.source, a.kb_id, a.confidence = hit.answer, "kb_exact", hit.id, 1.0
                continue
        opt = consent_option(f)
        if opt:                                      # the user's rule: required agreements are agreed to (D68)
            a.value, a.values = (None, [opt]) if f.kind == "multi_choice" else (opt, [])
            a.source, a.confidence = "rule", 1.0
            a.note = "required agreement: agreed by your rule"
            continue
        to_model.append((f, hit))

    open_fields: list[Field] = []
    to_guess: list[tuple[Field, Entry | None, "Match | None", str]] = []
    if to_model:
        matches = _match(llm, job, to_model, entries)
        for f, hit in to_model:
            a = answers[f.key]
            m = matches.get(f.key)
            problem = _accept(a, f, m, entries)
            if problem == "open":
                if f.required and not a.sensitive and f.kind in ("text", "long_text"):
                    open_fields.append(f)
                    continue
                problem = ("an optional open question: left blank (D54)" if not f.required
                           else "sensitive: only your own answer can go here" if a.sensitive
                           else "the model called it open, but the form does not take free text here")
            if problem:
                opt = decline_option(f)
                if opt:                              # the user's rule: a demographic question not in the knowledge base (D68)
                    a.value, a.values = (None, [opt]) if f.kind == "multi_choice" else (opt, [])
                    a.source, a.kb_id, a.confidence = "rule", None, 1.0
                    a.note = "demographic question not in your answers: declined by your rule"
                    continue
                if not a.sensitive and f.required and f.kind in ("choice", "checkbox", "multi_choice") and f.options:
                    to_guess.append((f, hit, m, problem))    # a minor question: the agent picks (D89)
                    continue
                _unanswered(a, f, problem)
    if to_guess:
        _guess(llm, job, to_guess, answers, entries)
    if open_fields:
        _write_open(llm, job, source, open_fields, answers)
    _salary_numbers(answers.values(), entries.values())
    return Plan(answers=[answers[f.key] for f in form.fields])


# Some salary boxes keep digits only and drop "Negotiable"; the user's number for those boxes rides along.
SALARY_Q = re.compile(r"salary|compensation|desired pay|pay (?:expect|range|requirement)|hourly rate|pay rate|wage", re.I)
NUMBER_ONLY_SALARY = "Desired compensation (box takes numbers only)"


def _salary_numbers(answers, entries) -> None:
    number = next((e.answer for e in entries if normalize(e.question) == normalize(NUMBER_ONLY_SALARY)), None)
    if not number:
        return
    for a in answers:
        if a.kind == "text" and a.value and SALARY_Q.search(a.label) and not re.search(r"\d", a.value):
            a.digits_only = number


GUESSED = "a minor question: picked by the agent (your rule, D89)"


# who the user is, shown with every minor pick ("Are you pursuing a PhD?" needs the current degree)
EDUCATION = re.compile(r"^(?:school / university|degree|previous degree|expected graduation date)$", re.I)


def _guess(llm, job: dict, items: list, answers: dict[str, Answer], entries: dict[int, Entry]) -> None:
    """Required, non-sensitive choice questions with no confirmed answer that fits: the model picks the most
    reasonable option, using the user's related saved answers as hints. Never for sensitive questions."""
    for f, hit, m, why in items:
        a = answers[f.key]
        about = [e for e in entries.values() if e.category == "fixed" and not e.company and EDUCATION.search(e.question)]
        hints = list({e.id: e for e in (hit, entries.get(m.kb_id) if m and m.kb_id else None, *about)
                      if e and not PRIVATE.search(e.question) and not e.sensitive}.values())
        opts = f.options[:200]
        listed = "\n".join(f"{i}. {o.splitlines()[0]}" for i, o in enumerate(opts))
        where = f" ({job['location']})" if job.get("location") else ""
        data = (f"JOB: {job.get('title')} at {job.get('company')}{where}\nQUESTION: {f.label}\n"
                + (f"DESCRIPTION: {f.description[:300]}\n" if f.description else "")
                + "HINTS:\n" + ("\n".join(f"- {e.question}: {e.answer}" for e in hints) or "(none)")
                + f"\nOPTIONS:\n{listed}\n")
        try:
            p = llm.ask("option_guess", load_prompt("option_guess"), data, Pick, max_tokens=500)
        except LLMError:
            p = None
        if p is None or p.index is None or not 0 <= p.index < len(opts):
            _unanswered(a, f, why)
            continue
        pick = opts[p.index]
        a.value, a.values = (None, [pick]) if f.kind == "multi_choice" else (pick, [])
        a.status, a.source, a.kb_id, a.confidence, a.note = "ok", "guessed", None, p.confidence, GUESSED


def _unanswered(a: Answer, f: Field, why: str) -> None:
    a.value, a.values, a.kb_id, a.source = None, [], None, "none"
    a.status, a.note = ("ask", why) if f.required else ("blank", why)


STOP = {"the", "of", "and", "in", "at", "a", "an", "for", "to", "or"}


def shortlist(options: list[str], answers: list[str], n: int = OPTIONS_SENT) -> list[str]:
    """A list too long to send (Palantir: 3,301 schools, "University of Chicago" far past the first 80):
    the options closest in words to the knowledge base answers, plus the list's last few ("Other -
    School Not Listed"), in the form's order."""
    if len(options) <= n:
        return options
    keys = [k for k in (set(normalize(x).split()) - STOP for x in answers) if k]

    def score(o: str) -> float:
        w = set(normalize(o).split()) - STOP
        return max((len(w & k) / len(w | k) for k in keys), default=0.0) if w else 0.0
    ranked = sorted(range(len(options) - 5), key=lambda i: -score(options[i]))
    keep = set(ranked[:n - 5]) | set(range(len(options) - 5, len(options)))
    return [o for i, o in enumerate(options) if i in keep]


def _match(llm, job: dict, items: list[tuple[Field, Entry | None]], entries: dict[int, Entry]) -> dict[str, Match]:
    qs = []
    known = [e.answer for e in entries.values() if not PRIVATE.search(e.question)]
    for f, hit in items:
        q = {"key": f.key, "label": f.label, "kind": f.kind, "required": f.required, "sensitive": is_sensitive(f)}
        if f.description:
            q["description"] = f.description[:300]
        if f.section:
            q["section"] = f.section
        if f.options:
            q["options"] = shortlist(f.options, known)
            if len(f.options) > OPTIONS_SENT:
                q["options_note"] = f"{len(q['options'])} of {len(f.options)} options: the ones closest to the knowledge base answers"
        if f.searchable:
            q["searchable"] = True
        if hit:
            q["hint"] = hit.id
        qs.append(q)
    kb = [{"id": e.id, "question": e.question, "answer": WITHHELD if PRIVATE.search(e.question) else e.answer}
          | ({"description": e.description[:300]} if e.description else {}) for e in entries.values()]
    data = (f"=== JOB ===\nCompany: {job.get('company')}\nTitle: {job.get('title')}\n"
            f"Type: {'internship' if job.get('job_type') == 'intern' else 'full-time new grad'}\n"
            f"=== QUESTIONS ===\n{json.dumps(qs, ensure_ascii=False)}\n"
            f"=== KNOWLEDGE_BASE ===\n{json.dumps(kb, ensure_ascii=False)}\n")
    try:
        out = llm.ask("form_match", load_prompt("form_match"), data, MatchOut, max_tokens=8000)
    except LLMError:
        return {}                                    # every question then waits for the user
    return {m.key: m for m in out.matches}


def _accept(a: Answer, f: Field, m: Match | None, entries: dict[int, Entry]) -> str | None:
    """Fill `a` from the model's match if it passes every check; else say why not ("open" for an open question)."""
    # "for any employer / without restriction / without sponsorship": the user's entry asked the same narrow way
    # decides, whatever the model pointed at (it tends to pick the plainer "authorized to work" entry)
    narrow = narrow_entry(f.label, entries) if a.sensitive and f.kind in ("choice", "checkbox") and f.options else None
    opt = narrow and pick_option(narrow.answer, f.options)
    if opt:
        a.value, a.values, a.kb_id, a.source, a.confidence, a.kb_answer = opt, [], narrow.id, "kb_semantic", 1.0, narrow.answer
        a.problems.append(f"matched to your answer to '{narrow.question}'")
        return None
    if m is None:
        return "no answer from the model"
    if m.open and m.kb_id is None:
        return "open"
    if m.kb_id is None:
        return m.note or "nothing in the knowledge base"
    e = entries.get(m.kb_id)
    if e is None:
        return "the model pointed at an entry that does not exist"
    if m.confidence < (MIN_CONF_SENSITIVE if a.sensitive else MIN_CONF):
        return f"not sure enough ({m.confidence:.2f}) that '{e.question}' answers it"
    if f.kind == "multi_choice":
        chosen = [o for o in f.options if o in set(m.values or ([m.value] if m.value else []))]
        if not chosen or len(chosen) != len(set(m.values or [m.value])):
            return "the model chose options that are not on the form"
        a.values = chosen
    elif f.options and not f.searchable:
        if m.value not in f.options:
            return "the model chose an option that is not on the form"
        a.value = m.value
    elif PRIVATE.search(e.question):
        a.value = e.answer                           # the model never saw it
    else:
        if not (m.value or "").strip():
            return "the model gave no value"
        a.value = m.value.strip()
        # typed into a search box: the user's full answer, not the model's shortening of it ("Chicago" for
        # "Chicago, Illinois, United States" picked Chicago, Belize); an answer with a note in brackets stays as the model put it
        if f.searchable and "(" not in e.answer and normalize(e.answer).startswith(normalize(a.value) + " "):
            a.value = e.answer
        if a.sensitive and f.kind in ("text", "long_text") and normalize(a.value) not in normalize(e.answer):
            a.value = e.answer                       # a sensitive text answer is the user's own words, not a rewording
    if a.sensitive and plain_entry_for_qualified(f.label, e.question):
        a.value, a.values = None, []
        return f"the question asks something narrower than '{e.question}' answers"
    if a.sensitive and now_entry_for_later(f.label, e.question, [a.value] if a.value else a.values):
        a.value, a.values = None, []
        return f"the question asks about the future too, but '{e.question}' only answers for now"
    if a.sensitive and not all(agrees(v, e.answer) for v in ([a.value] if a.value else a.values)):
        a.value, a.values = None, []
        return f"the chosen option does not say what your answer says ('{e.answer}')"
    a.kb_id, a.source, a.confidence = e.id, "kb_semantic", m.confidence
    a.kb_answer = e.answer
    if a.sensitive:
        a.problems.append(f"matched to your answer to '{e.question}'")
    return None


def _write_open(llm, job: dict, source, fields: list[Field], answers: dict[str, Answer]) -> None:
    from docs_gen.factcheck import FORBIDDEN, numbers
    if source is None:
        for f in fields:
            _unanswered(answers[f.key], f, "an open question (no resume for this job)")
        return
    qs = [{"key": f.key, "label": f.label, **({"description": f.description[:400]} if f.description else {}),
           **({"max_chars": f.max_length} if f.max_length and f.max_length < 5000 else {})} for f in fields]
    jd = (job.get("jd_text") or "(no job description captured)")[:9000]
    data = (f"=== JOB ===\nCompany: {job.get('company')}\nTitle: {job.get('title')}\n\n{jd}\n"
            f"=== RESUME ===\n{source.for_model()}\n=== QUESTIONS ===\n{json.dumps(qs, ensure_ascii=False)}\n")
    try:
        out = llm.ask("open_question", load_prompt("open_question"), data, WrittenOut, max_tokens=8000)
        got = {w.key: w for w in out.answers}
    except LLMError:
        got = {}
    known = source.numbers() | numbers(jd)
    ids = source.index()
    for f in fields:
        a, w = answers[f.key], got.get(f.key)
        if w is None or not w.answer.strip():
            _unanswered(a, f, "the model could not write it")
            continue
        a.value, a.sources, a.source, a.confidence = w.answer.strip(), w.sources, "generated", None
        unknown = sorted(n for n in numbers(a.value) - known if not re.fullmatch(r"20\d\d", n))
        if unknown:
            a.problems.append(f"numbers not in the resume or the posting: {', '.join(unknown)}")
        if bad := [s for s in w.sources if s.strip().lower() not in ids]:
            a.problems.append(f"cites resume lines that do not exist: {', '.join(bad)}")
        if m := FORBIDDEN.search(a.value):
            a.problems.append(f"mentions {m.group(0)!r}")
        if f.max_length and len(a.value) > f.max_length:
            a.problems.append(f"{len(a.value)} characters, the form allows {f.max_length}")
        a.problems.insert(0, "written by the model from your resume")


# ---------------------------------------------------------------- saving

def save_plan(conn: sqlite3.Connection, application_id: str, form: Form, plan: Plan, now: datetime) -> list[int]:
    """Write the plan to form_answers (replacing an earlier one) and every question for the user to
    kb_pending. Returns the kb_pending ids. The caller commits."""
    conn.execute("DELETE FROM form_answers WHERE application_id = ?", (application_id,))
    pending = []
    fields = {f.key: f for f in form.fields}
    for a in plan.answers:
        f = fields[a.key]
        options = json.dumps(f.options, ensure_ascii=False) if f.options else None
        # what is on the page: the option the filler clicked when it differs from the planned text
        answer = json.dumps(a.values, ensure_ascii=False) if a.values else (a.picked or a.value)
        conn.execute("INSERT INTO form_answers (application_id, page, question_text, field_type, options, answer, source, "
                     "kb_id, sensitive, confidence) VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (application_id, a.label, a.kind, options, answer if a.status == "ok" else None,
                      a.source if a.status == "ok" else None, a.kb_id, int(a.sensitive), a.confidence))
        if a.status == "ask":
            pending.append(add_pending(conn, a.label, now, application_id=application_id, field_type=a.kind, options=options,
                                       description=f.description, section=f.section))
    # questions this application asked before but no longer does (answered by a rule now): off the waiting page
    keep = f" AND id NOT IN ({','.join('?' * len(pending))})" if pending else ""
    conn.execute("UPDATE kb_pending SET answered_at = ? WHERE application_id = ? AND answered_at IS NULL" + keep,
                 (now.isoformat(timespec="seconds"), application_id, *pending))
    return pending


class Pick(BaseModel):
    index: int | None = None
    confidence: float = PField(default=0, ge=0, le=1)


def option_chooser(llm, min_conf: float = 0.7, job: dict | None = None):
    """For the filler: when a picker's list has no option with the answer's words, the model may pick
    the option that means the same (never for sensitive questions; the filler checks that). A required,
    non-sensitive question whose answer is on no option at all ("LinkedIn" on a list without it) then gets
    the agent's own reasonable pick, as at planning time (D89)."""
    def choose(f: Field, wanted: str, options: list[str]) -> int | None:
        opts = options[:200]
        listed = "\n".join(f"{i}. {o.splitlines()[0]}" for i, o in enumerate(opts))
        data = f"QUESTION: {f.label}\nANSWER: {wanted}\nOPTIONS:\n{listed}\n"
        try:
            p = llm.ask("form_match", load_prompt("option_pick"), data, Pick, max_tokens=500)
        except LLMError:
            p = None
        if p is not None and p.index is not None and 0 <= p.index < len(opts) and p.confidence >= min_conf:
            return p.index
        if not f.required or is_sensitive(f):
            return None
        j = job or {}
        where = f" ({j['location']})" if j.get("location") else ""
        data = (f"JOB: {j.get('title')} at {j.get('company')}{where}\nQUESTION: {f.label}\n"
                + f"HINTS:\n- {f.label}: {wanted}\nOPTIONS:\n{listed}\n")
        try:
            g = llm.ask("option_guess", load_prompt("option_guess"), data, Pick, max_tokens=500)
        except LLMError:
            return None
        return g.index if g is not None and g.index is not None and 0 <= g.index < len(opts) else None
    return choose
