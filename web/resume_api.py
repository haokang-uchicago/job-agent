"""Resume reviews on the dashboard (D49; since D61 / D62 nothing here edits any file).

GET  /api/resume-reviews                 open reviews
POST /api/resume-reviews/{file}/done     close a review (written to action_log with actor = user)
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Callable

from fastapi import APIRouter, HTTPException

from agent.config import AppConfig
from agent.resume_watch import reviews, save_review
from db.database import connect


def make_router(cfg: AppConfig, db_path: Path, now: Callable[[], datetime]) -> APIRouter:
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
        for rv in out:
            rv["label"] = label(rv["file"])
            rv["open"] = sum(i["status"] == "open" for i in rv["items"])
        return {"reviews": out, "fact_items": []}          # no fact sheet any more (D62); the old panel expects the key

    def find(conn, file: str) -> dict:
        rv = next((x for x in reviews(conn) if x["file"] == file), None)
        if rv is None:
            raise HTTPException(404, "no such review")
        return rv

    @r.post("/api/resume-reviews/{file}/done")
    def done(file: str) -> dict:
        t = now()
        conn = db()
        try:
            rv = find(conn, file)
            left = [i for i in rv["items"] if i["status"] == "open"]
            for i in left:
                i["status"] = "closed"
            save_review(conn, rv)
            conn.execute("INSERT INTO action_log (ts, actor, action, detail) VALUES (?, 'user', 'resume_review', ?)",
                         (t.isoformat(timespec="seconds"), json.dumps({"file": file, "closed": len(left)})))
            conn.commit()
            return {"closed": len(left)}
        finally:
            conn.close()

    return r
