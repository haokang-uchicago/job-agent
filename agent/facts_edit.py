"""Edit profile/facts.yaml when the user accepts a resume difference (D49): replace a fact, add one,
or delete a fact / a whole item the new resume no longer has. Never called otherwise.

The file is the user's own: comments and order are kept (ruamel.yaml round-trip). Before every
change a copy goes to profile/backups/; after the change the file must still pass load_facts(),
otherwise the copy is put back and the change is refused. `updated` becomes today.
"""
from __future__ import annotations

import re
import shutil
from datetime import datetime
from pathlib import Path

from ruamel.yaml import YAML

from agent.facts import FACTS_PATH, FactsError, load_facts

SECTIONS = ("education", "experience", "projects", "leadership")


def _yaml() -> YAML:
    y = YAML()
    y.preserve_quotes = True
    y.width = 4096                                   # keep long fact lines on one line
    return y


def _slug(s: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:30].rstrip("_") or "fact"
    if not base[0].isalpha():
        base = "f_" + base
    sid, n = base, 2
    while sid in taken:
        sid, n = f"{base}_{n}", n + 1
    return sid


def backup(path: Path, now: datetime) -> Path:
    dest = path.parent / "backups" / f"{path.stem}-{now:%Y%m%d-%H%M%S}{path.suffix}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    n = 2
    while dest.exists():                             # several edits in the same second: keep every copy
        dest = dest.with_name(f"{path.stem}-{now:%Y%m%d-%H%M%S}-{n}{path.suffix}")
        n += 1
    shutil.copy2(path, dest)
    return dest


def _edit(path: Path, now: datetime, change) -> str:
    y = _yaml()
    data = y.load(path.read_text(encoding="utf-8"))
    result = change(data)
    data["updated"] = f"{now:%Y-%m-%d}"
    saved = backup(path, now)
    with path.open("w", encoding="utf-8") as fh:
        y.dump(data, fh)
    try:
        load_facts(path)
    except FactsError:
        shutil.copy2(saved, path)                    # put the user's file back exactly as it was
        raise
    return result


def _find(data, fact_id: str):
    item_id, fid = fact_id.split(".", 1)
    for sec in SECTIONS:
        for item in data.get(sec) or []:
            if item["id"] == item_id:
                for f in item.get("facts") or []:
                    if f["id"] == fid:
                        return f
    raise KeyError(fact_id)


def replace_fact(fact_id: str, new_text: str, now: datetime, path: Path = FACTS_PATH) -> str:
    def change(data):
        _find(data, fact_id)["text"] = new_text
        return fact_id
    return _edit(path, now, change)


def add_fact(text: str, now: datetime, item_id: str | None = None, new_item: dict | None = None,
             path: Path = FACTS_PATH) -> str:
    """Add a fact to an existing item, or to a new project item {"name", "start": "YYYY-MM"}. Returns its full id."""
    lead = text.split(":", 1)[0] if ":" in text[:60] else None
    body = text.split(":", 1)[1].strip() if lead else text

    def change(data):
        if item_id:
            item = next((i for sec in SECTIONS for i in (data.get(sec) or []) if i["id"] == item_id), None)
            if item is None:
                raise KeyError(item_id)
        else:
            if not new_item or not new_item.get("name") or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", new_item.get("start") or ""):
                raise ValueError("a new item needs a name and a start month (YYYY-MM)")
            taken = {i["id"] for sec in SECTIONS for i in (data.get(sec) or [])}
            item = {"id": _slug(new_item["name"], taken), "name": new_item["name"], "dates": {"start": new_item["start"]}, "facts": []}
            data.setdefault("projects", []).append(item)
        facts = item.setdefault("facts", [])
        fid = _slug(lead or body, {f["id"] for f in facts})
        entry = {"id": fid, "lead": lead, "text": body} if lead else {"id": fid, "text": body}
        facts.append(entry)
        return f"{item['id']}.{fid}"
    return _edit(path, now, change)


def delete_fact(fact_id: str, now: datetime, path: Path = FACTS_PATH) -> str:
    """Remove one fact (the item stays, with its other facts)."""
    item_id, fid = fact_id.split(".", 1)

    def change(data):
        for sec in SECTIONS:
            for item in data.get(sec) or []:
                if item["id"] == item_id:
                    facts = item.get("facts") or []
                    keep = [f for f in facts if f["id"] != fid]
                    if len(keep) == len(facts):
                        raise KeyError(fact_id)
                    facts.clear()
                    facts.extend(keep)
                    return fact_id
        raise KeyError(fact_id)
    return _edit(path, now, change)


def delete_item(item_id: str, now: datetime, path: Path = FACTS_PATH) -> str:
    """Remove a whole job / project / school with all its facts."""
    def change(data):
        for sec in SECTIONS:
            items = data.get(sec) or []
            for i, item in enumerate(items):
                if item["id"] == item_id:
                    del items[i]
                    return item_id
        raise KeyError(item_id)
    return _edit(path, now, change)
