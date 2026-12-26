import threading
from contextlib import closing
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from agent.config import load_config
from agent.runs import finish_run, start_run
from agent.scheduler import Agent, last_slot, mark_interrupted, slot_done
from db.database import connect, init_db

TZ = ZoneInfo("America/Chicago")
_REAL = load_config()
# The tests fix their own times so the real schedule can change: collect 07:00, email 09:00 and 15:00, catch-up on.
CFG = _REAL.model_copy(update={"schedule": _REAL.schedule.model_copy(update={
    "collect": ["07:00"], "email_check": ["09:00", "15:00"], "catch_up_on_start": True})})


def at(day, h, m=0):
    return datetime(2026, 11, day, h, m, tzinfo=TZ)


@pytest.fixture
def db(tmp_path):
    p = tmp_path / "agent.db"
    init_db(p)
    return p


def _run(db, task, when, ok=True, summary=None):
    with closing(connect(db)) as c:
        finish_run(c, start_run(c, task, when), when + timedelta(minutes=80), ok=ok, summary=summary)


def test_last_slot():
    assert last_slot(["07:00"], at(8, 9)) == at(8, 7)
    assert last_slot(["07:00"], at(8, 6, 59)) == at(7, 7)          # before today's time: yesterday's
    assert last_slot(["09:00", "15:00"], at(8, 16)) == at(8, 15)
    assert last_slot(["09:00", "15:00"], at(8, 12)) == at(8, 9)


def test_slot_done_needs_a_full_successful_collect(db):
    with closing(connect(db)) as c:
        assert not slot_done(c, "collect", at(8, 7))
    _run(db, "collect", at(8, 7, 30), summary={"full": False})             # manual partial run
    _run(db, "collect", at(8, 8), ok=False, summary={})                    # failed run
    with closing(connect(db)) as c:
        assert not slot_done(c, "collect", at(8, 7))
    _run(db, "collect", at(8, 9), summary={"full": True})
    with closing(connect(db)) as c:
        assert slot_done(c, "collect", at(8, 7)) and not slot_done(c, "collect", at(9, 7))


def test_catch_up_runs_a_missed_task_once(db):
    calls = []
    agent = Agent(CFG, tasks={"collect": lambda: calls.append(1)}, db_path=db, now=lambda: at(8, 10))
    _run(db, "collect", at(7, 7), summary={"full": True})                 # yesterday's ran, today's was missed
    assert agent.setup() == ["collect"]
    assert {j.id for j in agent.scheduler.get_jobs()} == {"collect@07:00", "collect@catch-up"}
    # the daily job fires next at 07:00 tomorrow
    nxt = dict(agent.next_runs())
    assert nxt["collect@07:00"] == at(9, 7)


def test_no_catch_up_when_done_or_disabled(db):
    _run(db, "collect", at(8, 7), summary={"full": True})
    agent = Agent(CFG, tasks={"collect": lambda: None}, db_path=db, now=lambda: at(8, 10))
    assert agent.setup() == []
    off = CFG.model_copy(update={"schedule": CFG.schedule.model_copy(update={"catch_up_on_start": False})})
    agent = Agent(off, tasks={"collect": lambda: None}, db_path=db, now=lambda: at(9, 10))
    assert agent.setup() == []


def test_paused_skips_and_is_recorded(db):
    calls = []
    agent = Agent(CFG, tasks={"collect": lambda: calls.append(1)}, db_path=db, now=lambda: at(8, 7))
    with closing(connect(db)) as c:
        c.execute("INSERT INTO settings (key, value) VALUES ('paused', 'true')")
        c.commit()
    assert agent.run_task("collect") == "paused" and calls == []
    with closing(connect(db)) as c:
        assert slot_done(c, "collect", at(8, 7))                      # a paused day is not caught up later
        c.execute("UPDATE settings SET value = 'false' WHERE key = 'paused'")
        c.commit()
    assert agent.run_task("collect") == "ran" and calls == [1]


def test_same_task_never_runs_twice_at_once(db):
    started, release = threading.Event(), threading.Event()

    def slow():
        started.set()
        release.wait(5)

    agent = Agent(CFG, tasks={"collect": slow}, db_path=db, now=lambda: at(8, 7))
    t = threading.Thread(target=agent.run_task, args=("collect",))
    t.start()
    started.wait(5)
    assert agent.run_task("collect") == "busy"
    release.set()
    t.join(5)


def test_failing_task_does_not_stop_the_agent(db):
    def boom():
        raise RuntimeError("network down")

    agent = Agent(CFG, tasks={"collect": boom}, db_path=db, now=lambda: at(8, 7))
    assert agent.run_task("collect") == "failed"


def test_unfinished_runs_are_marked_interrupted(db):
    with closing(connect(db)) as c:
        old = start_run(c, "collect", at(8, 7))
        recent = start_run(c, "collect", at(8, 9, 30))                # maybe a manual run still going
        assert mark_interrupted(c, at(8, 10, 30)) == 1
        rows = {r["id"]: r for r in c.execute("SELECT id, ok, finished_at, error FROM runs")}
    assert rows[old]["ok"] == 0 and "interrupted" in rows[old]["error"]
    assert rows[recent]["finished_at"] is None


def test_email_runs_at_nine_and_three_and_catches_up(db):
    tasks = {"collect": lambda: None, "email": lambda: None}
    _run(db, "collect", at(8, 7), summary={"full": True})
    _run(db, "email", at(8, 9), summary={"emails": 0})             # 09:00 ran, 15:00 was missed
    agent = Agent(CFG, tasks=tasks, db_path=db, now=lambda: at(8, 16))
    assert agent.setup() == ["email"]
    assert {j.id for j in agent.scheduler.get_jobs()} == {"collect@07:00", "email@09:00", "email@15:00", "email@catch-up"}
    nxt = dict(agent.next_runs())
    assert nxt["email@09:00"] == at(9, 9) and nxt["email@15:00"] == at(9, 15)


def test_email_slot_needs_a_successful_run(db):
    _run(db, "email", at(8, 9, 1), ok=False, summary={})           # e.g. Gmail authorization expired
    with closing(connect(db)) as c:
        assert not slot_done(c, "email", at(8, 9))
    _run(db, "email", at(8, 9, 30), summary={"emails": 2})
    with closing(connect(db)) as c:
        assert slot_done(c, "email", at(8, 9))


def test_default_agent_has_both_tasks(db):
    assert set(Agent(CFG, db_path=db).tasks) == {"collect", "email"}


def test_submit_runs_in_its_own_process(monkeypatch, tmp_path):
    """D80: the agent submits through `python -m agent submit` in a separate process, stopping when paused."""
    import subprocess
    from agent import scheduler as S

    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"], seen["cwd"] = cmd, kw.get("cwd")
        return subprocess.CompletedProcess(cmd, 0, stdout="2 approved and waiting; submitting all (greenhouse)\n"
                                                          "4c7bf174 submitted \nffc47a18 not_sent no code\n", stderr="")
    monkeypatch.setattr(subprocess, "run", fake_run)
    out = S.submit_in_subprocess(tmp_path / "agent.db", {"greenhouse"})
    assert out == ["4c7bf174 submitted", "ffc47a18 not_sent no code"]
    assert seen["cmd"][1:4] == ["-m", "agent", "submit"]
    assert "--stop-when-paused" in seen["cmd"]
    assert seen["cmd"][seen["cmd"].index("--db") + 1] == str(tmp_path / "agent.db")
    assert seen["cmd"][seen["cmd"].index("--only") + 1] == "greenhouse"


def test_submit_process_failure_is_logged_not_raised(monkeypatch, tmp_path, caplog):
    import subprocess
    from agent import scheduler as S
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom"))
    with caplog.at_level("ERROR"):
        assert S.submit_in_subprocess(tmp_path / "agent.db", None) == []
    assert "boom" in caplog.text


def test_submit_command_stops_on_pause_only_when_asked(monkeypatch, tmp_path):
    import agent.__main__ as M
    import apply.submit as SUB
    db = tmp_path / "agent.db"
    init_db(db)
    got = []

    def fake_run(conn, cfg, now, **kw):
        stop = kw["stop"]
        if stop is None:
            got.append(None)
            return []
        before = stop()
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('paused', 'true')")
        conn.commit()
        got.append((before, stop()))
        return []
    monkeypatch.setattr(SUB, "run", fake_run)
    M.cmd_submit("greenhouse", None, str(db))
    M.cmd_submit("greenhouse", None, str(db), stop_when_paused=True)
    assert got == [None, (False, True)]


class _FakePopen:
    """Stands in for subprocess.Popen: a finished `python -m agent prepare` run."""
    def __init__(self, cmd, out="", err="", code=0, **kw):
        self.cmd, self.kw, self._out, self._err, self.returncode = cmd, kw, out, err, None
        self._code = code

    def poll(self):
        return self.returncode

    def communicate(self, timeout=None):
        from agent import scheduler as S
        _FakePopen.running_seen = S.preparing_now()
        self.returncode = self._code
        return self._out, self._err


def test_prepare_runs_in_its_own_process(monkeypatch, tmp_path):
    """D81: the prepare queue runs as `python -m agent prepare` in a process of its own, stopping when paused."""
    import subprocess
    from agent import scheduler as S
    made = []

    def popen(cmd, **kw):
        made.append(_FakePopen(cmd, out="1 new job(s) to prepare ...\n  e991783f ready (light)\n  0e369c51 needs_answer\n", **kw))
        return made[-1]
    monkeypatch.setattr(subprocess, "Popen", popen)
    out = S.prepare_in_subprocess(tmp_path / "agent.db")
    assert out == ["e991783f ready (light)", "0e369c51 needs_answer"]
    cmd = made[0].cmd
    assert cmd[1:4] == ["-m", "agent", "prepare"] and "--stop-when-paused" in cmd
    assert cmd[cmd.index("--db") + 1] == str(tmp_path / "agent.db")
    assert _FakePopen.running_seen is True                 # the dashboard sees "filling" while it runs
    assert S.preparing_now() is False


def test_prepare_process_failure_is_logged_not_raised(monkeypatch, tmp_path, caplog):
    import subprocess
    from agent import scheduler as S
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: _FakePopen(cmd, err="boom", code=1, **kw))
    with caplog.at_level("ERROR"):
        assert S.prepare_in_subprocess(tmp_path / "agent.db") == []
    assert "boom" in caplog.text


def test_prepare_task_starts_a_process_only_when_there_is_work(monkeypatch, tmp_path):
    from agent import scheduler as S
    import apply.prepare as P
    import apply.suggest as SG
    db = tmp_path / "agent.db"
    init_db(db)
    calls = []
    monkeypatch.setattr(S, "prepare_in_subprocess", lambda path: calls.append(path) or [])
    monkeypatch.setattr(SG, "run", lambda *a, **kw: {"groups": 0, "suggested": 0})
    monkeypatch.setattr(P, "work_order", lambda *a, **kw: [])
    S.prepare_task(CFG, db)
    assert calls == []                                     # nothing to fill: no process, no browser
    monkeypatch.setattr(P, "work_order", lambda *a, **kw: [("job", "j1")])
    S.prepare_task(CFG, db)
    assert calls == [db]


def test_prepare_command_stops_on_pause_or_approval_only_when_asked(monkeypatch, tmp_path):
    import agent.__main__ as M
    import apply.prepare as P
    import llm.client as LC
    db = tmp_path / "agent.db"
    init_db(db)
    got = []
    monkeypatch.setattr(LC, "from_env", lambda *a, **kw: object())

    def fake_queue(conn, cfg, now, llm, visible=None, stop=None, **kw):
        if stop is None:
            got.append(None)
            return []
        before = stop()
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('paused', 'true')")
        conn.commit()
        got.append((before, stop()))
        return []
    monkeypatch.setattr(P, "run_queue", fake_queue)
    M.cmd_prepare(None, None, str(db))
    M.cmd_prepare(None, None, str(db), stop_when_paused=True)
    assert got == [None, (False, True)]
