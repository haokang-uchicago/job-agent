"""D81: each hand-off window runs as `python -m agent handoff` in a process of its own; the agent keeps the line
and the states the approve page shows."""
import io

import pytest

from apply import handoff as HO


class FakeProc:
    def __init__(self, lines, code=0, err=""):
        self.stdout = io.StringIO("".join(l + "\n" for l in lines))
        self.stderr = io.StringIO(err)
        self.returncode = None
        self._code = code
        self.terminated = False

    def wait(self):
        self.returncode = self._code
        return self._code

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    monkeypatch.setattr(HO, "DATA_DIR", tmp_path)
    HO.STATE.clear(); HO._queue.clear(); HO._cancel.clear()
    yield
    HO.STATE.clear(); HO._queue.clear(); HO._cancel.clear()


def run(app_ids, procs):
    seen = []

    def spawn(app_id, db_path):
        seen.append(app_id)
        return procs[app_id]
    HO._queue.extend(app_ids)
    HO._run(None, "agent.db", spawn)
    return seen


def test_states_from_the_process_and_its_result():
    seen = run(["a1"], {"a1": FakeProc(["STATE filling", "STATE waiting", 'RESULT {"status": "submitted", "reason": null}'])})
    assert seen == ["a1"]
    assert HO.state_of("a1")["state"] == "submitted"


def test_one_after_another_and_a_crash_never_stays_filling():
    procs = {"a1": FakeProc(['RESULT {"status": "closed", "reason": null}']),
             "a2": FakeProc(["STATE filling"], code=1, err="Traceback: boom")}
    assert run(["a1", "a2"], procs) == ["a1", "a2"]
    assert HO.state_of("a1")["state"] == "closed"
    s = HO.state_of("a2")
    assert s["state"] == "stopped" and "without a result" in s["reason"]


def test_cancel_while_open_writes_the_file_its_process_watches(tmp_path):
    HO.STATE["a1"] = {"state": "waiting", "reason": None, "at": None}
    HO.cancel("a1")
    assert (tmp_path / "handoff-cancel" / "a1").exists()
    HO._queue.append("a2"); HO.STATE["a2"] = {"state": "queued", "reason": None, "at": None}
    HO.cancel("a2")                                    # still in line: just leaves the line
    assert HO._queue == [] and HO.state_of("a2")["state"] == "closed"
    assert not (tmp_path / "handoff-cancel" / "a2").exists()


def test_asking_again_clears_an_old_cancel(tmp_path, monkeypatch):
    f = tmp_path / "handoff-cancel" / "a1"
    f.parent.mkdir(parents=True); f.touch()
    monkeypatch.setattr(HO.threading, "Thread", lambda **kw: type("T", (), {"start": lambda self: None, "is_alive": lambda self: True})())
    HO._thread = None
    HO.request("a1", None, "agent.db")
    assert not f.exists() and HO.state_of("a1")["state"] == "queued"
    HO._thread = None


def test_quitting_closes_the_open_window():
    p = FakeProc([])
    HO._proc = ("a1", p)
    HO._queue.append("a2")
    HO.stop_all()
    assert p.terminated and HO._queue == []
    HO._proc = None
