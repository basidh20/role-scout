"""Helps you apply yourself where the agent can't (site login, reCAPTCHA form, company portal).

For each job: the cover letter goes on your clipboard, the right CV is shown in Explorer
(drag it into the upload box), and the job page opens in your normal browser, where you
are already signed in. You submit it yourself, then tell the agent what happened.
The agent never signs in, solves a reCAPTCHA or presses submit for you.
A copy of everything (letter, CV path, links) is saved in reports\\apply_yourself.
"""
from __future__ import annotations

import re
import subprocess
import sys
import webbrowser
from pathlib import Path

from .config import REPORTS_DIR
from .models import APPLY_LABELS, Job

ASSIST_DIR = REPORTS_DIR / "apply_yourself"
URL_RE = re.compile(r"https?://[^\s)>\]]+")


def interactive() -> bool:
    return bool(sys.stdin) and sys.stdin.isatty()


def ask(prompt: str):
    """input() that returns None instead of crashing when nobody is at the keyboard (end of input)."""
    try:
        return input(prompt)
    except EOFError:
        return None


def apply_link(job: Job) -> str:
    """The company's own careers link when the ad gives one, otherwise the job page."""
    m = URL_RE.search(job.apply_note or "")
    return m.group(0).rstrip(".,;") if m else job.url


def where(job: Job) -> str:
    return "the company website" if apply_link(job) != job.url else job.site_name


def save_pack(job: Job, subject: str, body: str, cv, stamp: str) -> Path:
    ASSIST_DIR.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9]+", "_", f"{job.company}_{job.title}")[:70]
    path = ASSIST_DIR / f"{stamp}_{safe}.txt"
    link = apply_link(job)
    lines = [f"Apply yourself: {job.title} | {job.company}",
             f"Why the agent can't: {APPLY_LABELS.get(job.apply_method, job.apply_method)}. {job.apply_note}".strip(),
             f"Job page:   {job.url}"]
    if link != job.url:
        lines.append(f"Apply here: {link}")
    lines += [f"CV to upload: {cv.path}  ({cv.kind} version)",
              f"Subject line (if the form or an email asks for one): {subject}",
              "", "Cover letter:", "", body]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def copy_to_clipboard(text: str) -> bool:
    try:
        # UTF-16 little-endian without a byte-order mark, so no invisible character is pasted first
        subprocess.run(["clip"], input=text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le"),
                       check=True, timeout=10)
        return True
    except Exception:
        return False


def show_in_explorer(path: Path) -> None:
    try:
        subprocess.Popen(["explorer", f"/select,{path}"])
    except Exception:
        pass


def walk_one(n: int, total: int, job: Job, body: str, cv, pack: Path) -> str:
    """Opens everything for one job. Returns 'done', 'later', 'no' or 'quit'."""
    print(f"\n[{n}/{total}] {job.title} | {job.company}  ({job.site_name})")
    print(f"   {APPLY_LABELS.get(job.apply_method, '')}. {job.apply_note}".rstrip(" ."))
    if copy_to_clipboard(body):
        print("   Cover letter is on your clipboard - paste it with Ctrl+V.")
    else:
        print(f"   Could not use the clipboard - copy the letter from {pack}")
    print(f"   CV: {cv.path}  ({cv.kind} version) - shown in Explorer, drag it into the upload box.")
    show_in_explorer(cv.path)
    link = apply_link(job)
    webbrowser.open(link)
    print(f"   Opened {link}")
    answers = {"D": "done", "L": "later", "N": "no", "Q": "quit"}
    while True:
        a = ask("   D = I applied, L = later, N = not applying, Q = stop for now: ")
        if a is None:
            return "quit"
        a = a.strip().upper()[:1]
        if a in answers:
            return answers[a]
