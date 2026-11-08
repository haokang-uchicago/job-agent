"""Project paths. Everything is resolved from the repo root with pathlib so it works on Mac and Windows."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
PERSONAL_DIR = ROOT / "personal"
PROFILE_DIR = ROOT / "profile"
DB_PATH = DATA_DIR / "agent.db"
SCHEMA_PATH = ROOT / "db" / "schema.sql"
ENV_PATH = ROOT / ".env"
