"""换简历提醒 (D49, mockup confirmed 2026-11-09).

GET  /api/resume-reviews                               open reviews + the fact sheet's items (for "add to")
POST /api/resume-reviews/{file}/items/{n}  {action}    one difference:
     new -> add | ignore;  changed -> replace | keep;  missing -> keep | delete | delete_item (the whole job / project)
POST /api/resume-reviews/{file}/done                   close what is left (nothing is changed)
Only add, replace, delete and delete_item edit profile/facts.yaml (backed up first, agent/facts_edit.py); every action is
written to action_log with actor = user.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Callable, Literal

from fastapi import APIRouter, Body, HTTPException

from agent.config import AppConfig
from agent.facts import FACTS_PATH, FactsError, load_facts
from agent.facts_edit import add_fact, delete_fact, delete_item, replace_fact
from agent.resume_watch import reviews, save_review
from db.database import connect


def make_router(cfg: AppConfig, db_path: Path, now: Callable[[], datetime], facts_path: Path = FACTS_PATH) -> APIRouter:
    r = APIRouter()

    def db() -> sqlite3.Connection:
        return connect(db_path)

    def label(file: str) -> str:
        for d in cfg.directions.directions:
            if d.resume and Path(d.resume).name == file:
                return d.display
        return file.rsplit(".", 1)[0]

    @r.get("/api/resume-reviews")
    def list_reviews() -> dict:
        conn = db()
        try:
            out = reviews(conn)
        finally:
            conn.close()
        try:
            f = load_facts(facts_path)
            items = [{"id": i.id, "name": i.name, "title": i.title, "facts": len(i.facts)}
                     for i in [*f.experience, *f.projects, *f.leadership, *f.education]]
        except FactsError:
            items = []
        for rv in out:
            rv["label"] = label(rv["file"])
            rv["open"] = sum(i["status"] == "open" for i in rv["items"])
        return {"reviews": out, "fact_items": items}

    def find(conn, file: str) -> dict:
        rv = next((x for x in reviews(conn) if x["file"] == file), None)
        if rv is None:
            raise HTTPException(404, "no such review")
        return rv

    @r.post("/api/resume-reviews/{file}/items/{n}")
    def act(file: str, n: int, action: Literal["add", "replace", "keep", "ignore", "delete", "delete_item"] = Body(..., embed=True),
            item_id: str | None = Body(None), new_name: str | None = Body(None), new_start: str | None = Body(None)) -> dict:
        t = now()
        conn = db()
        try:
            rv = find(conn, file)
            item = next((i for i in rv["items"] if i["n"] == n), None)
            if item is None or item["status"] != "open":
                raise HTTPException(404, "no such open difference")
            allowed = {"new": {"add", "ignore"}, "changed": {"replace", "keep"}, "missing": {"keep", "delete", "delete_item"}}[item["kind"]]
            if action not in allowed:
                raise HTTPException(400, f"{item['kind']} takes {sorted(allowed)}")
            detail = {"file": file, "n": n, "kind": item["kind"], "action": action}
            try:
                if action == "add":
                    detail["fact_id"] = add_fact(item["text"], t, item_id=item_id or None,
                                                 new_item=None if item_id else {"name": new_name, "start": new_start}, path=facts_path)
                elif action == "replace":
                    detail["fact_id"] = replace_fact(item["fact_id"], item["text"], t, path=facts_path)
                    detail["from"] = item["old_text"]
                elif action == "delete":
                    detail["fact_id"] = delete_fact(item["fact_id"], t, path=facts_path)
                    detail["text"] = item["old_text"]
                elif action == "delete_item":
                    whole = item["fact_id"].split(".", 1)[0]
                    detail["item_id"] = delete_item(whole, t, path=facts_path)
                    for other in rv["items"]:            # everything else about that item is settled with it
                        if other is not item and other["status"] == "open" and (other["fact_id"] or "").startswith(whole + "."):
                            other["status"] = "deleted"
            except (KeyError, ValueError, FactsError) as e:
                raise HTTPException(400, f"the fact sheet was not changed: {e}") from e
            item["status"] = {"add": "added", "replace": "replaced", "keep": "kept", "ignore": "ignored",
                              "delete": "deleted", "delete_item": "deleted"}[action]
            save_review(conn, rv)
            conn.execute("INSERT INTO action_log (ts, actor, action, detail) VALUES (?, 'user', ?, ?)",
                         (t.isoformat(timespec="seconds"), "resume_review" if action in ("keep", "ignore") else "facts_edit",
                          json.dumps(detail, ensure_ascii=False)))
            conn.commit()
            return {"status": item["status"], "fact_id": detail.get("fact_id")}
        finally:
            conn.close()

    @r.post("/api/resume-reviews/{file}/done")
    def done(file: str) -> dict:
        t = now()
        conn = db()
        try:
            rv = find(conn, file)
            left = [i for i in rv["items"] if i["status"] == "open"]
            for i in left:
                i["status"] = "ignored" if i["kind"] == "new" else "kept"      # closing never deletes anything
            save_review(conn, rv)
            conn.execute("INSERT INTO action_log (ts, actor, action, detail) VALUES (?, 'user', 'resume_review', ?)",
                         (t.isoformat(timespec="seconds"), json.dumps({"file": file, "closed": len(left)})))
            conn.commit()
            return {"closed": len(left)}
        finally:
            conn.close()

    return r
