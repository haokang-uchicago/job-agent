"""Gmail access: OAuth (read + labels only) and a small REST client.

CLAUDE.md hard rule 4 and D45: only `gmail.readonly` is requested. The agent never changes
anything in Gmail (no labels, archive, read marks, delete, send); results show on the dashboard
with a link to the message. The client has read methods only, and nothing here opens links
found in emails.

The OAuth app stays in Testing status (D44), so the refresh token dies after 7 days. When that
happens `access_token()` raises GmailAuthError; the mail task records it in settings and the user
runs `uv run python -m agent gmail-auth` again.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Callable

import httpx

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
# granted by the first authorization (2026-11-08) before D45; tolerated on an existing token, never used or requested
_LEGACY_OK = ["https://www.googleapis.com/auth/gmail.modify"]
API = "https://gmail.googleapis.com/gmail/v1/users/me"
TIMEOUT = httpx.Timeout(30.0, connect=15.0)


def _check_scopes(scopes, allow_legacy: bool = False) -> None:
    ok = SCOPES + (_LEGACY_OK if allow_legacy else [])
    bad = [s for s in scopes if s not in ok]
    if bad:                                          # e.g. gmail.send or mail.google.com
        raise RuntimeError(f"refusing Gmail scopes beyond read-only: {bad}")


_check_scopes(SCOPES)


class GmailAuthError(Exception):
    """No token, or the token can no longer be refreshed: the user has to authorize again."""


# ---------------------------------------------------------------- authorization (run by the user)

def authorize(credentials_file: Path, token_file: Path) -> list[str]:
    """Open the Google consent page in the browser; save the token. Returns the granted scopes."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not credentials_file.exists():
        raise GmailAuthError(f"missing {credentials_file} (Google Cloud → Clients → Desktop app → Download JSON)")
    flow = InstalledAppFlow.from_client_secrets_file(str(credentials_file), SCOPES)
    creds = flow.run_local_server(
        host="127.0.0.1", bind_addr="127.0.0.1", port=0,      # not "localhost": browsers may try IPv6 (::1) first
        open_browser=True, prompt="consent", timeout_seconds=900,
        authorization_prompt_message="Opening the Google consent page in your browser...\n{url}\n",
        success_message="job-agent: Gmail is connected. You can close this tab.")
    granted = sorted(getattr(creds, "granted_scopes", None) or creds.scopes or [])
    _check_scopes(granted)
    missing = [s for s in SCOPES if s not in granted]
    if missing:
        raise GmailAuthError(f"this permission was not granted (tick the box on the consent page): {missing}")
    _save(creds, token_file)
    return granted


def _save(creds, token_file: Path) -> None:
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(creds.to_json(), encoding="utf-8")
    try:
        token_file.chmod(0o600)
    except OSError:                                  # Windows: permissions work differently
        pass


def token_provider(token_file: Path) -> Callable[[], str]:
    """A function returning a valid access token, refreshing (and saving) it when needed."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not token_file.exists():
        raise GmailAuthError("Gmail is not authorized yet: run `uv run python -m agent gmail-auth`")
    raw = json.loads(token_file.read_text(encoding="utf-8"))
    _check_scopes(raw.get("scopes") or [], allow_legacy=True)
    creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)

    def get() -> str:
        if not creds.valid:
            try:
                creds.refresh(Request())
            except RefreshError as e:
                raise GmailAuthError(f"Gmail authorization expired: run `uv run python -m agent gmail-auth` ({e})") from e
            _save(creds, token_file)
        return creds.token

    return get


def record_auth_state(conn: sqlite3.Connection, state: str, now: datetime) -> None:
    """settings.gmail_auth = {"state": ok | expired | missing, "at": ...}; the dashboard reads it."""
    conn.execute("INSERT INTO settings (key, value) VALUES ('gmail_auth', ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (json.dumps({"state": state, "at": now.isoformat(timespec="seconds")}),))
    conn.commit()


# ---------------------------------------------------------------- REST client

class Gmail:
    """Read messages. Nothing else (D45)."""

    def __init__(self, token: Callable[[], str], http: httpx.Client | None = None):
        self._token = token
        self.http = http or httpx.Client(timeout=TIMEOUT)

    def _get(self, path: str, params: dict | None = None) -> dict:
        r = self.http.get(API + path, params=params, headers={"Authorization": f"Bearer {self._token()}"})
        if r.status_code == 401:
            raise GmailAuthError("Gmail rejected the access token")
        r.raise_for_status()
        return r.json()

    def list_ids(self, query: str, max_pages: int = 20) -> list[str]:
        """Message ids matching a Gmail search (newest first). Spam and trash are excluded by Gmail."""
        ids, page = [], None
        for _ in range(max_pages):
            params = {"q": query, "maxResults": 100}
            if page:
                params["pageToken"] = page
            d = self._get("/messages", params)
            ids += [m["id"] for m in d.get("messages", [])]
            page = d.get("nextPageToken")
            if not page:
                break
        return ids

    def get(self, message_id: str) -> dict:
        return self._get(f"/messages/{message_id}", {"format": "full"})

    def address(self) -> str:
        """The account's email address (used only to build links that open the right Gmail account)."""
        return self._get("/profile")["emailAddress"]
