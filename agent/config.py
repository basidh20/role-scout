"""Loads settings, profile and secrets. Everything lives next to the project folder."""
from __future__ import annotations

import logging
import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
REPORTS_DIR = ROOT / "reports"
SENT_DIR = REPORTS_DIR / "sent_emails"
LOG_DIR = ROOT / "logs"
DB_PATH = ROOT / "data" / "jobs.db"
TRACKER_PATH = ROOT / "Internship_Tracker.xlsx"


def _load_yaml(name: str) -> dict:
    with open(CONFIG_DIR / name, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_settings() -> dict:
    return _load_yaml("settings.yaml")


def load_profile() -> dict:
    profile = _load_yaml("profile.yaml")
    if not str(profile.get("name") or "").strip() or not profile.get("skills"):
        raise SystemExit("\nconfig\\profile.yaml has no name or skills yet. Run setup_cv.bat first "
                         "(it reads your CV PDF from the my_cv folder) - see README.md.")
    return profile


def load_email_template(name: str = "email_template.txt") -> tuple[str, str]:
    raw = (CONFIG_DIR / name).read_text(encoding="utf-8")
    first, _, body = raw.partition("\n")
    if not first.upper().startswith("SUBJECT:"):
        raise ValueError(f"{name} must start with a 'SUBJECT:' line")
    return first.split(":", 1)[1].strip(), body.strip("\n")


def load_env() -> None:
    """Reads KEY=VALUE lines from .env into the environment (no extra package needed)."""
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def setup_logging(name: str) -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-7s %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(LOG_DIR / "agent.log", encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )
    return logging.getLogger(name)


def ensure_dirs() -> None:
    for d in (REPORTS_DIR, SENT_DIR, LOG_DIR, DB_PATH.parent):
        d.mkdir(parents=True, exist_ok=True)
