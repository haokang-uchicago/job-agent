"""The desktop app (D57): built in a temporary folder; nothing is put on the real Desktop."""
import plistlib
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from agent.config import load_config
from db.database import init_db
from web.app import create_app

mac = pytest.mark.skipif(sys.platform != "darwin", reason="the desktop app is Mac only for now")


def test_ping_says_whether_the_scheduler_runs(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    now = lambda: datetime(2026, 11, 10, tzinfo=ZoneInfo("America/Chicago"))   # noqa: E731
    assert TestClient(create_app(load_config(), db_path=db, now=now)).get("/api/ping").json() == {"app": "job-agent", "scheduler": False}
    assert TestClient(create_app(load_config(), db_path=db, now=now, scheduler=True)).get("/api/ping").json()["scheduler"] is True


@mac
def test_build_the_app_bundle(tmp_path):
    from PIL import Image
    from agent.desktop import build_mac_app
    png = tmp_path / "icon.png"
    Image.new("RGBA", (1024, 1024), (15, 98, 254, 255)).save(png)
    app = build_mac_app(dest_dir=tmp_path, port=8123, icon_png=png)
    assert app.name == "Job Agent.app"
    info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    assert info["CFBundleExecutable"] == "job-agent" and info["CFBundleIconFile"] == "icon"
    script = app / "Contents" / "MacOS" / "job-agent"
    text = script.read_text()
    assert script.stat().st_mode & 0o111 and "PORT=8123" in text
    assert '"$HERE/../../../.."' in text and "/Users/" not in text           # no personal path inside: found from where it sits
    assert "agent \"${JOB_AGENT_MODE:-run}\"" in text and "--app=\"$URL\"" in text
    assert (app / "Contents" / "Resources" / "icon.icns").stat().st_size > 1000
    first = (app / "Contents" / "MacOS" / "job-agent").stat().st_mtime_ns
    assert build_mac_app(dest_dir=tmp_path, port=8123, icon_png=png) == app   # unchanged: not rebuilt (keeps the user's permission)
    assert (app / "Contents" / "MacOS" / "job-agent").stat().st_mtime_ns == first
    build_mac_app(dest_dir=tmp_path, port=8124, icon_png=png)                 # something changed: rebuilt
    assert "PORT=8124" in (app / "Contents" / "MacOS" / "job-agent").read_text()


def test_only_the_newest_window_stays(tmp_path):
    """D82: each start of the desktop app opens a window; older windows are told to close themselves."""
    db = tmp_path / "agent.db"
    init_db(db)
    now = lambda: datetime(2026, 11, 10, tzinfo=ZoneInfo("America/Chicago"))   # noqa: E731
    c = TestClient(create_app(load_config(), db_path=db, now=now))
    assert c.post("/api/window", json={"id": "old", "loaded": False}).json() == {"close": False}   # nobody new yet
    assert c.post("/api/window", json={"id": "w1", "loaded": True}).json() == {"close": False}
    assert c.post("/api/window", json={"id": "old", "loaded": False}).json() == {"close": True}
    assert c.post("/api/window", json={"id": "w2", "loaded": True}).json() == {"close": False}
    assert c.post("/api/window", json={"id": "w1", "loaded": False}).json() == {"close": True}
    assert c.post("/api/window", json={"id": "w2", "loaded": False}).json() == {"close": False}


def test_launcher_brings_back_the_open_window():
    """D82: double-clicking with the window open brings it forward; only no window opens a new one."""
    from agent.desktop import LAUNCHER
    reuse, opens = LAUNCHER.index("activateWithOptions"), LAUNCHER.index('open -na "Google Chrome"')
    assert reuse < opens and "exit 0" in LAUNCHER[reuse:opens]
    assert "CGWindowListCopyWindowInfo(1, 0)" in LAUNCHER          # on-screen windows only: a minimized one opens anew
