"""Label a candidate email (DESIGN §7.3).

LinkedIn "invitation accepted" and "data export ready" mails have a fixed form, so plain rules
handle them and they are never sent to the model. Everything else goes to the model task
`email_classify` (llm/prompts/email_classify.md) and comes back as an EmailVerdict. If the model
fails twice the result is None: the caller puts the email in 待确认 for the user.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from llm.client import LLMError, load_prompt
from mail.fetch import EmailMsg

Category = Literal["received", "rejection", "assessment", "interview", "request_info", "offer",
                   "suspicious", "other", "linkedin_accept", "linkedin_export_ready"]


class EmailVerdict(BaseModel):
    category: Category
    company: str | None = None
    role: str | None = None
    deadline: date | None = None
    confidence: float = Field(ge=0, le=1)
    summary_en: str = ""
    summary_zh: str = ""
    suspicious_reason: str | None = None
    by: Literal["model", "rule"] = "model"

    @field_validator("company", "role", "suspicious_reason", mode="before")
    @classmethod
    def _blank_is_none(cls, v):
        return None if isinstance(v, str) and not v.strip() else v


class ModelVerdict(EmailVerdict):
    """What the model may answer: no LinkedIn categories (rules own those), no `by`."""
    category: Literal["received", "rejection", "assessment", "interview", "request_info", "offer", "suspicious", "other"]


ACCEPTED = re.compile(r"^(?P<name>.+?) accepted your invitation", re.I)
EXPORT = re.compile(r"data (archive|export)|download (a copy of )?your data", re.I)


# an application system's own account mail is not news about an application: Workday's "Verify your candidate
# account" (sent the moment the agent signs up) was read as "application received" on 2026-12-27
ACCOUNT_MAIL = re.compile(r"verify your (?:candidate )?account|activate your (?:candidate )?account|candidate account|"
                          r"account (?:has been )?created|(?:reset|change) your password|password reset|"
                          r"confirm your email|verify your email|security code|verification code", re.I)


def rule_verdict(m: EmailMsg) -> EmailVerdict | None:
    if ACCOUNT_MAIL.search(m.subject):
        return EmailVerdict(category="other", confidence=1, by="rule",
                            summary_en="An account email from an application system (not about an application).",
                            summary_zh="申请系统的账号邮件（验证邮箱、验证码等），不是申请进展。")
    if not m.sender_addr.endswith("linkedin.com"):
        return None
    if m.sender_addr == "invitations@linkedin.com" and (a := ACCEPTED.match(m.subject)):
        name = a["name"].strip()
        return EmailVerdict(category="linkedin_accept", confidence=1, by="rule",
                            summary_en=f"{name} accepted your LinkedIn invitation.", summary_zh=f"{name} 接受了你的 LinkedIn 邀请。")
    if EXPORT.search(m.subject):
        return EmailVerdict(category="linkedin_export_ready", confidence=1, by="rule",
                            summary_en="Your LinkedIn data export is ready to download.", summary_zh="LinkedIn 数据导出已准备好，可以下载。")
    return None


def classify(m: EmailMsg, llm) -> EmailVerdict | None:
    """Rules first, then the model. None means the model failed: 待确认."""
    if (v := rule_verdict(m)) is not None:
        return v
    try:
        v = llm.ask("email_classify", load_prompt("email_classify"), m.as_text(), ModelVerdict, max_tokens=800)
    except LLMError:
        return None
    return EmailVerdict(**v.model_dump(exclude={"by"}), by="model")


# ---------------------------------------------------------------- made-up cases (tests + `agent mail-eval`)

def load_cases(path) -> list[tuple[dict, EmailMsg]]:
    import yaml
    from email.utils import parseaddr

    out = []
    for c in yaml.safe_load(path.read_text(encoding="utf-8")):
        m = EmailMsg(gmail_id=c["id"], thread_id=c["id"], received_at="2026-11-09T09:00:00-06:00", sender=c["from"],
                     sender_addr=parseaddr(c["from"])[1].lower(), subject=c["subject"], body=c["body"].strip(), labels=[])
        out.append((c, m))
    return out
