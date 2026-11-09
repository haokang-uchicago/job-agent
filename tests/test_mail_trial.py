from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from db.database import connect, init_db
from mail.classify import load_cases
from mail.trial import render, run_trial, write_report

CASES = {c["id"]: m for c, m in load_cases(Path(__file__).parent / "fixtures" / "mail" / "cases.yaml")}
NOW = datetime(2026, 11, 9, 10, 0, tzinfo=ZoneInfo("America/Chicago"))


class Fake:
    def __init__(self, answers):
        self.answers = answers

    def ask(self, task, instructions, data, schema, max_tokens=4000):
        cat = next(c for k, c in self.answers.items() if k in data)
        return schema.model_validate({"category": cat, "company": "Fabrikam", "confidence": 0.9, "summary_zh": "说明"})


def test_trial_changes_nothing_and_says_what_would_happen(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    school = CASES["other_school_list"]
    school.sender_addr = "careers@uchicago.edu"
    msgs = [CASES["rejection_plain"], CASES["received_greenhouse"], school, CASES["linkedin_accept"]]
    for m in msgs:
        m.labels = ["INBOX"]
    with closing(connect(db)) as c:
        rows = run_trial(c, msgs, Fake({"move forward": "rejection", "Thanks for applying": "received", "Resume Book": "rejection"}))
        assert c.execute("SELECT (SELECT COUNT(*) FROM emails) + (SELECT COUNT(*) FROM applications) "
                         "+ (SELECT COUNT(*) FROM action_log)").fetchone()[0] == 0
    got = [(r.gmail_action, r.dashboard) for r in rows]
    assert got == [("打标签“拒信”并归档", "进待确认（对不上申请）"),
                   ("打标签“已投递”，留在收件箱", "新建一份“已申请”记录"),
                   ("不动（学校邮件）", "进待确认（对不上申请）"),
                   ("不动", "记录（阶段 8 人脉用）")]
    page = render(rows, 30, NOW)
    assert "正式运行时会改动 Gmail 的：2 封" in page and "<script" not in page
    assert write_report(page, tmp_path / "reports", NOW).name == "mail-trial-20261109-1000.html"
