import pytest

from mail.classify import EmailVerdict
from mail.fetch import EmailMsg
from mail.gmail import Gmail
from mail.organize import LABELS, from_school, plan


def mail(sender_addr, labels=("INBOX",)):
    return EmailMsg(gmail_id="m", thread_id="t", received_at="2026-11-09T09:00:00-06:00", sender=sender_addr,
                    sender_addr=sender_addr, subject="s", body="b", labels=list(labels))


def v(category, confidence=0.95):
    return EmailVerdict(category=category, confidence=confidence)


@pytest.mark.parametrize("addr,school", [
    ("careers@uchicago.edu", True), ("admissions@applieddatascience.uchicago.edu", True),
    ("staff@uchicago.edu", True), ("no-reply@greenhouse.io", False), ("x@notuchicago.edu", False),
    ("hr@uchicago.edu.fake.com", False),
])
def test_from_school(addr, school):
    assert from_school(mail(addr)) is school


def test_school_mail_is_never_changed_even_a_rejection():
    assert plan(mail("careers@uchicago.edu"), v("rejection")) == (None, False, "school mail is never changed")


@pytest.mark.parametrize("category,label,archive", [
    ("rejection", "job-agent/拒信", True), ("received", "job-agent/已投递", False), ("assessment", "job-agent/笔试", False),
    ("interview", "job-agent/面试", False), ("request_info", "job-agent/补材料", False), ("offer", "job-agent/Offer", False),
    ("suspicious", "job-agent/可疑", False), ("other", None, False), ("linkedin_accept", None, False),
])
def test_one_label_per_category_and_only_rejections_archived(category, label, archive):
    name, arch, _ = plan(mail("no-reply@greenhouse.io"), v(category))
    assert (name, arch) == (label, archive)


def test_unsure_verdicts_do_not_change_gmail():
    assert plan(mail("a@b.com"), v("rejection", 0.6))[0] is None                 # below 0.7: dashboard only
    assert plan(mail("a@b.com"), v("rejection", 0.8))[:2] == ("job-agent/拒信", False)   # labelled, kept in inbox
    assert plan(mail("a@b.com"), None)[0] is None
    assert plan(mail("a@b.com", labels=["CATEGORY_UPDATES"]), v("rejection"))[1] is False  # already out of the inbox


def test_client_refuses_trash_spam_and_read_marks():
    gm = Gmail(lambda: "t")
    for bad in ("TRASH", "SPAM", "UNREAD"):
        with pytest.raises(ValueError):
            gm.change_labels("m", add=[bad])
        with pytest.raises(ValueError):
            gm.change_labels("m", remove=[bad])


def test_labels_cover_every_job_category():
    assert set(LABELS) == {"received", "rejection", "assessment", "interview", "request_info", "offer", "suspicious"}
