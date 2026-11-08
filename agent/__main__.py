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


def cmd_collect(sources: str) -> int:
    from collect.http import make_client
    from collect.pipeline import ALL_SOURCES, run_collect
    from db.database import connect

    chosen = tuple(x.strip() for x in sources.split(",") if x.strip())
    bad = [x for x in chosen if x not in ALL_SOURCES]
    if bad:
        print(f"Unknown source(s) {bad}; choose from {list(ALL_SOURCES)}", file=sys.stderr)
        return 2
    cfg = load_config()
    init_db()
    conn = connect()
    try:
        with make_client() as client:
            s = run_collect(conn, cfg, client, sources=chosen, progress=lambda m: print(m, flush=True))
    finally:
        conn.close()
    for name, st in s["sources"].items():
        if "error" in st:
            print(f"  {name:18} ERROR {st['error']}")
            continue
        drop_items = [(k, v) for k, v in st.items() if k.startswith("drop_") and isinstance(v, int)]
        drops = ", ".join(f"{k[5:]}={v}" for k, v in sorted(drop_items, key=lambda kv: -kv[1]))
        extra = {k: st[k] for k in ("boards_answered", "sites", "sites_answered", "requests") if k in st}
        print(f"  {name:18} listed={st.get('listed', 0)} kept={st.get('kept', 0)} {extra}  ({drops})")
        for k in ("boards_no_answer", "unresolved_found"):
            if st.get(k):
                print(f"  {'':18} {k}: {', '.join(st[k])}")
    print(f"Unique jobs this run: {s['total_unique']}  (rows added {s['inserted']}, seen again {s['updated']}, "
          f"merged into an existing row {s['merged']})")
    if s["baseline"]:
        print("This was the first full collection: it is the baseline, so none of these jobs count as new (D26).")
    elif not s["full"]:
        print("Partial run (not every source): it does not close jobs or set the baseline.")
    print(f"New jobs: {s['new']}   Closed (missing {load_config().sources.close_after_missed_runs} full runs): {s['closed']}")
    print(f"By source: {s['by_source']}")
    print(f"By direction: {s['by_direction']}   By type: {s['by_job_type']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check-config", help="validate config/*.yaml and print a summary")
    sub.add_parser("init-db", help="create data/agent.db from db/schema.sql")
    c = sub.add_parser("collect", help="run one collection now and write jobs to the database")
    c.add_argument("--sources", default="lists,boards,workday", help="comma list from: lists, boards, workday")
    args = ap.parse_args(argv)
    if args.cmd == "collect":
        return cmd_collect(args.sources)
    return {"check-config": cmd_check_config, "init-db": cmd_init_db}[args.cmd]()


if __name__ == "__main__":
    sys.exit(main())
