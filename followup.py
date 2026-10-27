"""Sends ONE polite follow-up for email applications that got no reply.

  python followup.py            -> checks replies first, lists who is due, asks once, then sends
  python followup.py --preview  -> saves the follow-ups in reports\\sent_emails, sends nothing

Due = applied by email at least `replies: followup_after_days` days ago (settings.yaml, 10),
no reply yet (an automatic acknowledgement does not count), not bounced, never followed up,
and no newer application to the same address within that time. One follow-up per email
address, even when you applied there for several jobs. ITPro.lk form applications have no
address to write to, so they get none. The follow-up is sent as a reply to your application
email (same thread), with no attachment. Text: config/followup_template.txt.
"""
from __future__ import annotations

import argparse
import os
import random
import re
import sys
import time
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from agent import config
from agent.config import SENT_DIR, load_email_template
from agent.db import STATUS_APPLIED, JobDB
from agent.emailer import GmailSender, company_name, compose
from agent.history import clean_title
from agent.inbox import check_replies
from agent.report import write_tracker


def _when(stamp: str) -> datetime:
    return datetime.strptime(stamp[:16], "%Y-%m-%d %H:%M")


def due(db: JobDB, days: int) -> list[tuple]:
    """[(address, [(row, job), ...oldest first]), ...] that should get a follow-up now."""
    cutoff = datetime.now() - timedelta(days=days)
    groups: dict[str, list] = {}
    for row in db.all_rows():
        if row["status"] != STATUS_APPLIED or not row["applied_at"]:
            continue
        job = db.job_of(row)
        addr = (job.apply_email or "").lower()
        if "@" in addr:
            groups.setdefault(addr, []).append((row, job))
    out = []
    for addr, items in groups.items():
        if any(r["followup_at"] for r, _ in items):
            continue                                    # already followed up once
        if any(r["reply"] and r["reply"] != "Acknowledged" for r, _ in items):
            continue                                    # they answered (or the email bounced)
        if max(_when(r["applied_at"]) for r, _ in items) > cutoff:
            continue                                    # too soon after your last email to them
        items.sort(key=lambda rj: rj[0]["applied_at"])
        out.append((addr, items))
    out.sort(key=lambda t: t[1][0][0]["applied_at"])
    return out


def build(profile: dict, addr: str, items: list, sender: str) -> EmailMessage:
    titles = list(dict.fromkeys(clean_title(j.title) for _, j in items))
    first_row, first_job = items[0]
    last_job = items[-1][1]
    mids = [r["message_id"].strip() for r, _ in items if r["message_id"]]
    d = _when(first_row["applied_at"])
    subject_tpl, body_tpl = load_email_template("followup_template.txt")
    fields = {
        "job_title": " and ".join(titles),
        "position_word": "positions" if len(titles) > 1 else "position",
        "company": company_name(first_job),
        "applied_date": f"{d.day} {d:%B}",
        "original_subject": compose(profile, last_job)[0],
        **{k: v for k, v in profile.items() if isinstance(v, str)},
    }
    msg = EmailMessage()
    msg["From"] = formataddr((profile["name"], sender))
    msg["To"] = addr
    msg["Subject"] = subject_tpl.format(**fields)
    msg["Reply-To"] = profile["email"]
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1])
    if mids:                                            # same thread as your application
        msg["In-Reply-To"] = mids[-1]
        msg["References"] = " ".join(mids)
    msg.set_content(body_tpl.format(**fields))
    return msg


def save(msg: EmailMessage, job, preview: bool):
    SENT_DIR.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9]+", "_", f"{job.company}_{clean_title(job.title)}")[:60]
    path = SENT_DIR / f"{'PREVIEW_' if preview else ''}FOLLOWUP_{datetime.now():%Y-%m-%d_%H%M}_{safe}.eml"
    path.write_bytes(bytes(msg))
    return path


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", action="store_true", help="save the follow-ups, send nothing")
    ap.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    args = ap.parse_args()
    config.ensure_dirs()
    config.load_env()
    log = config.setup_logging("followup")
    settings, profile = config.load_settings(), config.load_profile()
    rcfg = settings.get("replies") or {}
    days = int(rcfg.get("followup_after_days", 10))
    db = JobDB()
    try:
        res = check_replies(db, log)                    # never follow up on someone who just replied
        if res.get("error"):
            print(f"Could not check Gmail for replies ({res['error']}).")
            if not args.preview:
                print("Nothing was sent - a reply might be waiting.")
                return 1
        for kind, job, subject, day in res.get("new", []):
            print(f"  New reply - {kind}: {job.company} ({day}): {subject}")
        items = due(db, days)
        if not items:
            print(f"\nNo follow-ups due (email applications with no reply after {days} days).")
            write_tracker(db, int(settings.get("min_score", 30)))
            return 0
        sender = os.environ.get("GMAIL_ADDRESS") or profile["email"]
        msgs = [(addr, its, build(profile, addr, its, sender)) for addr, its in items]
        print(f"\nFollow-ups due ({len(msgs)}) - one polite email each, as a reply to your application:")
        for n, (addr, its, _) in enumerate(msgs, 1):
            titles = ", ".join(dict.fromkeys(clean_title(j.title) for _, j in its))
            many = f"  [you applied {len(its)} times here]" if len(its) > 1 else ""
            print(f"  {n}. {its[0][1].company} - {titles} -> {addr} (applied {its[0][0]['applied_at'][:10]}){many}")
        if args.preview:
            for _, its, msg in msgs:
                save(msg, its[0][1], preview=True)
            print("\nSaved in reports\\sent_emails as PREVIEW_FOLLOWUP_*.eml. Nothing was sent.")
            return 0
        chosen = msgs
        if not args.yes:
            if not (sys.stdin and sys.stdin.isatty()):
                print("Double-click followup.bat - it asks before sending.")
                return 1
            print("\nExample (no. 1):\n" + "-" * 70 + f"\nSubject: {msgs[0][2]['Subject']}\n\n"
                  + msgs[0][2].get_content() + "-" * 70)
            try:
                ans = input("\nType Y to send all, the numbers to leave out (e.g. 2,5), or N to cancel: ").strip().upper()
            except EOFError:
                ans = "N"                         # nobody at the keyboard: send nothing
            if ans in ("", "N"):
                print("Cancelled. Nothing was sent.")
                return 0
            if ans != "Y":
                skip = {int(x) for x in re.findall(r"\d+", ans)}
                chosen = [m for i, m in enumerate(msgs, 1) if i not in skip]
        gmail = GmailSender(settings)
        ok, why = gmail.ready()
        if not ok:
            print(f"Cannot send: {why}")
            return 1
        sent = 0
        with gmail as g:
            for i, (addr, its, msg) in enumerate(chosen):
                try:
                    g.send(msg)
                    save(msg, its[0][1], preview=False)
                    for r, _ in its:
                        db.set_followup(r["key"])
                    db.commit()
                    sent += 1
                    print(f"  Sent: {its[0][1].company} -> {addr}")
                    log.info("Follow-up sent to %s", addr)
                except Exception as e:
                    log.exception("Follow-up failed for %s", addr)
                    print(f"  Failed: {addr} - {e}")
                if i < len(chosen) - 1:
                    time.sleep(random.uniform(*rcfg.get("delay_between_followups_seconds", [25, 50])))
        print(f"\nDone. Follow-ups sent: {sent}.")
        write_tracker(db, int(settings.get("min_score", 30)))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
