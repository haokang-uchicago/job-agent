"""Read-only trial classification (D43): label recent mail and show what the agent *would* do,
without changing Gmail or the database. Used for the phase 2 acceptance check.

The report is a standalone HTML file under data/reports/ (git-ignored: it holds email subjects).
"""
from __future__ import annotations

import html
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from mail.actions import APP_EVENTS
from mail.classify import EmailVerdict, classify
from mail.fetch import EmailMsg
from mail.match import find_application
from mail.organize import plan

CAT_ZH = {"received": "已收到申请", "rejection": "拒信", "assessment": "笔试", "interview": "面试", "request_info": "补材料",
          "offer": "Offer", "suspicious": "可疑", "other": "其他", "linkedin_accept": "LinkedIn 邀请已接受",
          "linkedin_export_ready": "LinkedIn 导出就绪"}


@dataclass
class TrialRow:
    msg: EmailMsg
    verdict: EmailVerdict | None
    gmail_action: str
    dashboard: str


def would_do(conn: sqlite3.Connection, m: EmailMsg, v: EmailVerdict | None) -> tuple[str, str]:
    """(what would happen in Gmail, what would happen on the dashboard), in Chinese. Reads only."""
    label, archive, reason = plan(m, v)
    if label:
        gmail = f"打标签“{label.split('/', 1)[1]}”" + ("并归档" if archive else "，留在收件箱")
    elif reason == "school mail is never changed":
        gmail = "不动（学校邮件）"
    elif v is None:
        gmail = "不动（模型失败）"
    elif v.category in ("other", "linkedin_accept", "linkedin_export_ready"):
        gmail = "不动"
    else:
        gmail = f"不动（置信度 {v.confidence:.2f} 不够）"
    if v is None:
        board = "进待确认（模型失败）"
    elif v.category in APP_EVENTS:
        app = find_application(conn, v.company, v.role)
        if app:
            board = "更新对应的申请"
        elif v.category == "received" and v.company:
            board = "新建一份“已申请”记录"
        else:
            board = "进待确认（对不上申请）"
    elif v.category == "suspicious":
        board = "今天页提醒“可疑邮件”"
    elif v.category == "linkedin_accept":
        board = "记录（阶段 8 人脉用）"
    elif v.category == "linkedin_export_ready":
        board = "提醒你下载导出文件"
    else:
        board = "只记录，不显示"
    return gmail, board


def run_trial(conn: sqlite3.Connection, msgs: list[EmailMsg], llm) -> list[TrialRow]:
    rows = []
    for m in msgs:
        v = classify(m, llm)
        g, b = would_do(conn, m, v)
        rows.append(TrialRow(m, v, g, b))
    return rows


def render(rows: list[TrialRow], days: int, now: datetime) -> str:
    e = html.escape
    counts = Counter(CAT_ZH.get(r.verdict.category, "?") if r.verdict else "模型失败" for r in rows)
    changes = sum(1 for r in rows if not r.gmail_action.startswith("不动"))
    body = "".join(
        f"<tr><td>{e(r.msg.received_at[:16].replace('T', ' '))}</td><td>{e(r.msg.sender_addr)}</td><td>{e(r.msg.subject)}</td>"
        f"<td><b>{e(CAT_ZH.get(r.verdict.category, r.verdict.category)) if r.verdict else '模型失败'}</b>"
        f"{f' <span class=s>{r.verdict.confidence:.2f}</span>' if r.verdict else ''}</td>"
        f"<td>{e((r.verdict.company or '') if r.verdict else '')}{(' · ' + e(r.verdict.role)) if r.verdict and r.verdict.role else ''}</td>"
        f"<td>{e(r.verdict.summary_zh) if r.verdict else ''}</td><td>{e(r.gmail_action)}</td><td>{e(r.dashboard)}</td></tr>"
        for r in rows)
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>邮件试分类 {now:%Y-%m-%d}</title>
<style>
:root{{--bg:#fff;--fg:#161616;--mute:#525252;--line:#e0e0e0;--head:#f4f4f4}}
@media (prefers-color-scheme:dark){{:root{{--bg:#161616;--fg:#f4f4f4;--mute:#c6c6c6;--line:#393939;--head:#262626}}}}
body{{background:var(--bg);color:var(--fg);font:14px/1.5 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif;margin:32px}}
p{{color:var(--mute)}} table{{border-collapse:collapse;width:100%}} th,td{{border-bottom:1px solid var(--line);padding:8px;text-align:left;vertical-align:top}}
th{{background:var(--head)}} .s{{color:var(--mute);font-size:12px}}
</style></head><body>
<h2>邮件试分类：最近 {days} 天</h2>
<p>{now:%Y-%m-%d %H:%M} 运行。只读：没有打标签、没有归档、没有写数据库。右边两列是“正式运行时会做什么”。</p>
<p>共 {len(rows)} 封候选邮件：{'、'.join(f'{k} {v}' for k, v in counts.most_common())}。正式运行时会改动 Gmail 的：{changes} 封。</p>
<table><tr><th>收到</th><th>发件人</th><th>标题</th><th>类别 / 置信度</th><th>公司 · 岗位</th><th>说明</th><th>Gmail 里会</th><th>Dashboard 上会</th></tr>
{body}</table></body></html>"""


def write_report(text: str, reports_dir: Path, now: datetime) -> Path:
    reports_dir.mkdir(parents=True, exist_ok=True)
    p = reports_dir / f"mail-trial-{now:%Y%m%d-%H%M}.html"
    p.write_text(text, encoding="utf-8")
    return p
