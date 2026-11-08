"""Secrets and switches from .env (template: .env.example).

DRY_RUN is fail-safe: it is only off when explicitly set to a recognised "false" value.
Missing, empty or unrecognised values all mean dry run is ON (CLAUDE.md hard rule 2).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

from agent.paths import ENV_PATH, ROOT

_FALSE = {"false", "0", "no", "off"}


def parse_dry_run(value: str | None) -> bool:
    return (value or "").strip().lower() not in _FALSE


@dataclass(frozen=True)
class Env:
    deepseek_api_key: str | None
    dry_run: bool
    gmail_credentials_file: Path
    gmail_token_file: Path
    discord_bot_token: str | None
    discord_owner_id: str | None
    downloads_dir: Path | None

    def __repr__(self) -> str:  # never print secrets
        return f"Env(dry_run={self.dry_run}, deepseek_key={'set' if self.deepseek_api_key else 'missing'})"


def _path(value: str | None, default: str | None = None) -> Path | None:
    v = (value or "").strip() or default
    if not v:
        return None
    p = Path(v).expanduser()
    return p if p.is_absolute() else ROOT / p


def load_env(env_path: Path = ENV_PATH, environ: dict[str, str] | None = None) -> Env:
    """Read .env, with real environment variables taking precedence."""
    file_vals = {k: v for k, v in dotenv_values(env_path).items() if v is not None} if env_path.exists() else {}
    vals = {**file_vals, **(os.environ if environ is None else environ)}
    get = lambda k: (vals.get(k) or "").strip() or None  # noqa: E731
    return Env(
        deepseek_api_key=get("DEEPSEEK_API_KEY"),
        dry_run=parse_dry_run(vals.get("DRY_RUN")),
        gmail_credentials_file=_path(vals.get("GMAIL_CREDENTIALS_FILE"), "personal/gmail_credentials.json"),
        gmail_token_file=_path(vals.get("GMAIL_TOKEN_FILE"), "personal/gmail_token.json"),
        discord_bot_token=get("DISCORD_BOT_TOKEN"),
        discord_owner_id=get("DISCORD_OWNER_ID"),
        downloads_dir=_path(vals.get("DOWNLOADS_DIR")),
    )
