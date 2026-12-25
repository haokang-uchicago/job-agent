from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
import yaml

from apply import accounts as ac
from db.database import connect, init_db
from kb.store import upsert

NOW = datetime(2026, 12, 24, 10, 0, tzinfo=ZoneInfo("America/Chicago"))


@pytest.fixture
def conn(tmp_path):
    p = tmp_path / "agent.db"
    init_db(p)
    with closing(connect(p)) as c:
        yield c


def test_site_key_is_the_workday_tenant():
    assert ac.site_key("https://Copart.wd12.myworkdayjobs.com/copart/job/X_JR1") == "copart.wd12.myworkdayjobs.com"


def test_password_default_and_override(tmp_path):
    f = tmp_path / "accounts.yaml"
    f.write_text(yaml.safe_dump({"default_password": "Shared1!x", "accounts": {"a.wd1.myworkdayjobs.com": {"password": "Own2@yy"}}}))
    assert ac.password_for("b.wd5.myworkdayjobs.com", f) == "Shared1!x"
    assert ac.password_for("a.wd1.myworkdayjobs.com", f) == "Own2@yy"


def test_no_file_or_no_password_raises(tmp_path):
    with pytest.raises(ac.NoPassword):
        ac.password_for("x", tmp_path / "missing.yaml")
    f = tmp_path / "accounts.yaml"
    f.write_text("accounts: {}\n")
    with pytest.raises(ac.NoPassword):
        ac.password_for("x", f)


def test_workday_password_rules():
    assert ac.meets_workday_rules("Abcdef1!")
    assert not ac.meets_workday_rules("abcdef1!")      # no uppercase
    assert not ac.meets_workday_rules("Abcdefg!")      # no digit
    assert not ac.meets_workday_rules("Abcdefg1")      # no special
    assert not ac.meets_workday_rules("Ab1!")          # too short


def test_save_password_keeps_the_default(tmp_path):
    f = tmp_path / "accounts.yaml"
    f.write_text(yaml.safe_dump({"default_password": "Shared1!x", "accounts": {}}))
    ac.save_password("old.wd1.myworkdayjobs.com", "Older3#z", f)
    data = yaml.safe_load(f.read_text())
    assert data["default_password"] == "Shared1!x"
    assert ac.password_for("old.wd1.myworkdayjobs.com", f) == "Older3#z"


def test_username_is_the_application_email(conn):
    upsert(conn, "fixed", "Email", "someone@example.com", NOW)
    assert ac.username(conn) == "someone@example.com"


def test_record_keeps_no_password_and_logs(conn):
    ac.record(conn, "workday", "copart.wd12.myworkdayjobs.com", "someone@example.com", NOW, "app1", created=True)
    ac.record(conn, "workday", "copart.wd12.myworkdayjobs.com", "someone@example.com", NOW, "app2", created=False)
    assert ac.known(conn, "workday", "copart.wd12.myworkdayjobs.com")
    cols = [r[1] for r in conn.execute("PRAGMA table_info(accounts)")]
    assert "password" not in cols
    acts = [r[0] for r in conn.execute("SELECT action FROM action_log ORDER BY id")]
    assert acts == ["account_created", "account_signed_in"]
    assert "Shared" not in str(conn.execute("SELECT detail FROM action_log").fetchall())
