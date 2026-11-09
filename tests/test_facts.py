from pathlib import Path

import pytest
import yaml

from agent.facts import FactsError, load_facts

EXAMPLE = Path(__file__).parent.parent / "profile" / "facts.example.yaml"


def test_example_loads_and_indexes_by_id():
    f = load_facts(EXAMPLE)
    assert f.index() == {"acme.forecast": "Built a weekly demand forecast for 120 stores in Python that cut stock-outs by 8%",
                         "thesis.model": "Trained a gradient-boosted model on 50K records to 0.91 AUC"}
    assert {"120", "8", "50", "0.91", "3.8"} <= f.numbers()
    assert not {"2025", "06", "12", "555", "010"} & f.numbers()                    # no dates or phone digits
    assert f.education[0].dates.expected and f.projects[0].dates.end is None


def write(tmp_path, change):
    d = yaml.safe_load(EXAMPLE.read_text())
    change(d)
    p = tmp_path / "facts.yaml"
    p.write_text(yaml.safe_dump(d, allow_unicode=True))
    return p


@pytest.mark.parametrize("change,msg", [
    (lambda d: d["experience"].append(dict(d["experience"][0])), "duplicate id"),
    (lambda d: d["experience"][0]["facts"].append(dict(d["experience"][0]["facts"][0])), "duplicate fact id"),
    (lambda d: d["experience"][0].update(dates={"start": "06/2025"}), "YYYY-MM"),
    (lambda d: d["experience"][0]["facts"][0].update(id="Bad Id"), "lower_snake_case"),
    (lambda d: d.update(salary="100k"), "Extra inputs"),                      # no sensitive / unknown fields
])
def test_bad_files_are_rejected(tmp_path, change, msg):
    with pytest.raises(FactsError, match=msg):
        load_facts(write(tmp_path, change))


def test_missing_file(tmp_path):
    with pytest.raises(FactsError, match="facts.example.yaml"):
        load_facts(tmp_path / "nope.yaml")


def test_example_is_tracked_and_real_file_is_not():
    import subprocess
    root = EXAMPLE.parent.parent
    ignored = lambda p: subprocess.run(["git", "check-ignore", "-q", p], cwd=root).returncode == 0  # noqa: E731
    assert not ignored("profile/facts.example.yaml") and ignored("profile/facts.yaml")
    assert ignored("applications/2026-11-10_Acme_Data-Intern/resume.pdf") and ignored("profile/kb_seed.yaml")   # D51, personal
