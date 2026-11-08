import pytest

from agent.env import load_env, parse_dry_run


@pytest.mark.parametrize("value", [None, "", "true", "TRUE", "1", "yes", "flase", "maybe"])
def test_dry_run_on_unless_explicitly_false(value):
    assert parse_dry_run(value) is True


@pytest.mark.parametrize("value", ["false", "False", " 0 ", "no", "off"])
def test_dry_run_off_only_when_explicit(value):
    assert parse_dry_run(value) is False


def test_missing_env_file_means_dry_run(tmp_path):
    env = load_env(tmp_path / "nope.env", environ={})
    assert env.dry_run is True
    assert env.deepseek_api_key is None


def test_env_file_with_inline_comment(tmp_path):
    p = tmp_path / ".env"
    p.write_text("DRY_RUN=true   # keep true\nDEEPSEEK_API_KEY=sk-test\n", encoding="utf-8")
    env = load_env(p, environ={})
    assert env.dry_run is True
    assert env.deepseek_api_key == "sk-test"


def test_real_environment_overrides_file(tmp_path):
    p = tmp_path / ".env"
    p.write_text("DRY_RUN=false\n", encoding="utf-8")
    assert load_env(p, environ={"DRY_RUN": "true"}).dry_run is True


def test_repr_hides_secrets(tmp_path):
    p = tmp_path / ".env"
    p.write_text("DEEPSEEK_API_KEY=sk-secret\nDISCORD_BOT_TOKEN=tok-secret\n", encoding="utf-8")
    text = repr(load_env(p, environ={}))
    assert "sk-secret" not in text and "tok-secret" not in text
