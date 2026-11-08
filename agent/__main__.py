"""Command line entry point.

    uv run python -m agent check-config   # validate config/ and print a summary
    uv run python -m agent init-db        # create data/agent.db (safe to re-run)
"""
from __future__ import annotations

import argparse
import sys

from agent.config import ConfigError, load_config
from agent.env import load_env
from agent.paths import DB_PATH
from db.database import init_db


def cmd_check_config() -> int:
    try:
        cfg = load_config()
    except ConfigError as e:
        print(f"Config error: {e}", file=sys.stderr)
        return 1
    env = load_env()
    d = cfg.directions
    print("Directions (match order):")
    for s in d.match_order:
        x = d.get(s)
        print(f"  {'on ' if x.enabled else 'off'}  {x.display:5} {x.name}  base={x.base_score:g}  resume={x.resume}")
    b = cfg.sources.company_boards
    print(f"Sources: {len(cfg.sources.github_lists)} GitHub lists; boards greenhouse={len(b.greenhouse)} "
          f"lever={len(b.lever)} ashby={len(b.ashby)} unresolved={len(b.unresolved)}")
    s = cfg.schedule
    print(f"Schedule ({s.timezone}): collect {s.collect}, email {s.email_check}, summary {s.daily_summary}")
    print(f"DRY_RUN: {'ON' if env.dry_run else 'OFF'}   DeepSeek key: {'set' if env.deepseek_api_key else 'missing'}")
    return 0


def cmd_init_db() -> int:
    tables = init_db()
    print(f"Database ready: {DB_PATH}")
    print(f"{len(tables)} tables: {', '.join(tables)}")
    return 0


def cmd_collect() -> int:
    from collect.http import make_client
    from collect.pipeline import run_collect
    from db.database import connect

    cfg = load_config()
    init_db()
    conn = connect()
    try:
        with make_client() as client:
            s = run_collect(conn, cfg, client)
    finally:
        conn.close()
    for name, st in s["sources"].items():
        if "error" in st:
            print(f"  {name:18} ERROR {st['error']}")
            continue
        drops = ", ".join(f"{k[5:]}={v}" for k, v in sorted(st.items(), key=lambda kv: -kv[1]) if k.startswith("drop_"))
        print(f"  {name:18} listed={st['listed']} active={st['active']} kept={st['kept']}  ({drops})")
    print(f"Unique jobs: {s['total_unique']}  new={s['inserted']} already_seen={s['updated']}")
    print(f"By direction: {s['by_direction']}   By type: {s['by_job_type']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check-config", help="validate config/*.yaml and print a summary")
    sub.add_parser("init-db", help="create data/agent.db from db/schema.sql")
    sub.add_parser("collect", help="run one collection now and write jobs to the database")
    args = ap.parse_args(argv)
    return {"check-config": cmd_check_config, "init-db": cmd_init_db, "collect": cmd_collect}[args.cmd]()


if __name__ == "__main__":
    sys.exit(main())
