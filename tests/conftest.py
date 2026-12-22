import sys
from pathlib import Path

# make the repo root importable (agent/, db/, ...) without installing the project
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


import pytest


@pytest.fixture(autouse=True)
def no_real_transcript(monkeypatch, tmp_path):
    """The user's real transcript (profile/documents/) never leaks into a test: none unless a test makes one."""
    import apply.answers
    monkeypatch.setattr(apply.answers, "transcript_path", lambda: tmp_path / "no-transcript.pdf")
