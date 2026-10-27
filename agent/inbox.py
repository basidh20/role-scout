"""Finds replies to your applications in Gmail - read-only.

Uses the same Gmail address + app password as sending, over IMAP. The mailbox is opened
read-only and messages are fetched with BODY.PEEK, so nothing is marked as read, moved,
labelled or deleted. Only emails that match one of your applications are read past
their headers, and nothing from them is sent anywhere (no Gemini).

A reply is matched to an application by, in order: it answers your application email
(In-Reply-To), it comes from the address you applied to, it comes from the same company
domain, or the company name is in the sender or subject. Each match is sorted into
Interview / Assessment / Rejected / Replied / Acknowledged (automatic receipt) / Bounced.
"""
from __future__ import annotations

import email
import html as htmllib
import imaplib
import logging
import os
import re
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime

from .config import SENT_DIR
from .db import STATUS_APPLIED, JobDB
from .history import company_known, norm_company, norm_title

log = logging.getLogger("inbox")
IMAP_HOST = "imap.gmail.com"
FREE_MAIL = {"gmail.com", "googlemail.com", "yahoo.com", "ymail.com", "hotmail.com", "outlook.com", "live.com",
             "icloud.com", "msn.com", "aol.com", "proton.me", "protonmail.com"}
BOARD_DOMAINS = ("itpro.lk", "topjobs.lk", "xpress.jobs", "rooster.jobs", "rooster.org", "linkedin.com")
BOUNCE_RE = re.compile(r"^(mailer-daemon|postmaster)@", re.I)

# sentences in automatic receipts that mention interviews without inviting you to one
CONDITIONAL_RE = re.compile(
    r"[^.\n]*(only shortlisted|shortlisted candidates (will|would)|if (you are|you're|your (application|profile|cv) is) "
    r"(shortlisted|successful|selected)|should (you|your (application|profile|cv)) be (shortlisted|successful|selected)"
    r"|future (interview|opportunit))[^.\n]*", re.I)
KIND_RULES = [
    ("Rejected", re.compile(
        r"\b(regret to (inform|advise)|we regret|not been (successful|selected|shortlisted)|were not (successful|selected)"
        r"|unsuccessful|decided (to )?(move|proceed|go) (forward|ahead) with other|other candidates"
        r"|not (be )?(moving|proceeding|progressing) (forward|further|with your)|position has (now )?been filled"
        r"|will not be (proceeding|moving forward|progressing)|unfortunately,?\s+(we|your|you|the (position|role|vacancy)))",
        re.I)),
    ("Interview", re.compile(
        r"\b(interview|shortlisted|short-listed|short listed|invite you (to|for)|invitation (to|for) (an? )?(interview|meeting|discussion|call)"
        r"|schedule (a|an|your) (call|meeting|chat|discussion)|meet\.google\.com|zoom\.us/j|teams\.microsoft\.com"
        r"|microsoft teams meeting)", re.I)),
    ("Assessment", re.compile(
        r"\b(assessment|assignment|coding (test|challenge|task)|technical (test|task)|hackerrank|codility|testgorilla"
        r"|take[- ]home|aptitude test|online test)\b", re.I)),
    ("Acknowledged", re.compile(
        r"\b(received your (application|cv|resume|email)|receipt of your (application|cv|resume|email)"
        r"|thank(s| you) for (applying|your application|your interest|reaching out|sharing your (cv|resume))"
        r"|we will (review|get back|be in touch|contact you)|application (has been|was|is) received|we have received)",
        re.I)),
]
QUOTE_START_RE = re.compile(
    r"^\s*(On\s.{4,160}wrote:\s*$|-{2,}\s*Original Message\s*-{2,}|_{8,}\s*$|From:\s.+|Sent from my\s)", re.I | re.M)


def _decode(value) -> str:
    try:
        return str(make_header(decode_header(value or "")))
    except Exception:
        return str(value or "")


def _domain(addr: str) -> str:
    return addr.rsplit("@", 1)[-1].lower() if "@" in addr else ""


def _parents(domain: str) -> list[str]:
    """mail.hr.delmege.com -> [mail.hr.delmege.com, hr.delmege.com, delmege.com]"""
    parts = domain.split(".")
    return [".".join(parts[i:]) for i in range(len(parts) - 1)]


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def body_text(msg) -> str:
    plain, html = [], []
    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue
        if (part.get("Content-Disposition") or "").lower().startswith("attachment"):
            continue
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        try:
            text = (part.get_payload(decode=True) or b"").decode(part.get_content_charset() or "utf-8", errors="replace")
        except Exception:
            continue
        (plain if ctype == "text/plain" else html).append(text)
    if plain:
        return "\n".join(plain)
    h = "\n".join(html)
    h = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", h)
    h = re.sub(r"(?is)<blockquote\b.*?</blockquote>", " ", h)              # quoted earlier messages
    h = re.sub(r"(?is)<div[^>]*gmail_quote.*", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", h)
    return htmllib.unescape(re.sub(r"<[^>]+>", " ", h))


def fresh_text(text: str) -> str:
    """The new part of a reply: drops the quoted application below it."""
    m = QUOTE_START_RE.search(text or "")
    if m:
        text = text[: m.start()]
    lines = [l for l in text.splitlines() if not l.lstrip().startswith(">")]
    return re.sub(r"[ \t]+", " ", "\n".join(lines)).strip()[:4000]


def classify(subject: str, text: str) -> str:
    blob = CONDITIONAL_RE.sub(" ", f"{subject}\n{text}")
    for kind, rx in KIND_RULES:
        if rx.search(blob):
            return kind
    return "Replied"

# ---------------- your applications ----------------
def backfill_message_ids(db: JobDB) -> int:
    """Older applications: read the Message-ID from the saved copy in reports\\sent_emails."""
    rows = [r for r in db.all_rows() if r["status"] == STATUS_APPLIED and not r["message_id"]]
    if not rows or not SENT_DIR.exists():
        return 0
    sent = []
    for p in SENT_DIR.glob("*.eml"):
        if p.name.startswith(("PREVIEW_", "FOLLOWUP_")):
            continue
        try:
            with open(p, "rb") as f:
                head = f.read(8192)
            m = email.message_from_bytes(head)
            sent.append((parseaddr(m.get("To", ""))[1].lower(), _norm(_decode(m.get("Subject", ""))),
                         (m.get("Message-ID") or "").strip(), p.name[:10]))
        except Exception:
            continue
    n = 0
    for r in rows:
        job = db.job_of(r)
        addr, title = (job.apply_email or "").lower(), norm_title(job.title)
        for to, subj, mid, day in sent:
            if mid and addr and to == addr and day == r["applied_at"][:10] and title and title in subj:
                db.set_message_id(r["key"], mid)
                n += 1
                break
    db.commit()
    return n


class _Applications:
    def __init__(self, db: JobDB):
        self.jobs = {}                      # key -> (row, job)
        self.by_msgid, self.by_addr, self.by_domain, self.by_company = {}, {}, {}, {}
        for row in db.all_rows():
            if row["status"] != STATUS_APPLIED or not row["applied_at"]:
                continue
            job = db.job_of(row)
            key = row["key"]
            self.jobs[key] = (row, job)
            if row["message_id"]:
                self.by_msgid.setdefault(row["message_id"].strip(), []).append(key)
            addr = (job.apply_email or "").lower()
            if addr:
                self.by_addr.setdefault(addr, []).append(key)
                if _domain(addr) not in FREE_MAIL:
                    self.by_domain.setdefault(_domain(addr), []).append(key)
            if company_known(job) and len(norm_company(job.company)) >= 5:
                self.by_company.setdefault(norm_company(job.company), []).append(key)

    def earliest(self) -> datetime:
        days = [r["applied_at"][:10] for r, _ in self.jobs.values()]
        return datetime.strptime(min(days), "%Y-%m-%d") if days else datetime.now()

    def match(self, addr: str, name: str, subject: str, refs: list[str]) -> list[str]:
        for mid in refs:
            if mid in self.by_msgid:
                return list(self.by_msgid[mid])
        if addr in self.by_addr:
            keys = self.by_addr[addr]
        else:
            keys = next((self.by_domain[d] for d in _parents(_domain(addr)) if d in self.by_domain), [])
        if not keys:
            who = _norm(name) + _norm(_domain(addr).split(".")[0] if _domain(addr) else "")
            subj = _norm(subject)
            keys = [k for c, ks in self.by_company.items() if c in who or c in subj for k in ks]
        if len(keys) > 1:                   # several applications there: the subject may say which
            subj = _norm(subject)
            named = [k for k in keys if norm_title(self.jobs[k][1].title) and norm_title(self.jobs[k][1].title) in subj]
            keys = named or keys
        return list(dict.fromkeys(keys))


def _all_mail(M) -> str:
    typ, boxes = M.list()
    for b in boxes or []:
        line = b.decode("utf-8", errors="replace") if isinstance(b, bytes) else str(b)
        if "\\All" in line:
            m = re.search(r'"([^"]+)"\s*$', line)
            return f'"{m.group(1)}"' if m else line.rsplit(" ", 1)[-1]
    return "INBOX"


def _summarise(db: JobDB, keys) -> None:
    for key in keys:
        rs = db.replies_for(key)
        if not rs:
            continue
        real = [r for r in rs if r["kind"] not in ("Acknowledged", "Bounced")]
        acks = [r for r in rs if r["kind"] == "Acknowledged"]
        final = (real or acks or rs)[-1]
        db.set_reply(key, final["kind"], final["received"], f"{final['subject'][:90]} - from {final['sender']}")

def check_replies(db: JobDB, log_=None) -> dict:
    """Updates replies in the database. Returns {"new": [(kind, job, subject, day)], "checked": n}
    or {"error": "..."} when Gmail could not be read."""
    lg = log_ or log
    user = os.environ.get("GMAIL_ADDRESS", "").strip()
    password = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "")
    if not user or not password:
        return {"error": "GMAIL_ADDRESS / GMAIL_APP_PASSWORD missing in the .env file"}
    backfill_message_ids(db)
    apps = _Applications(db)
    if not apps.jobs:
        return {"new": [], "checked": 0}
    since = apps.earliest() - timedelta(days=1)
    try:
        M = imaplib.IMAP4_SSL(IMAP_HOST, timeout=60)
        M.login(user, password)
    except Exception as e:
        return {"error": f"could not sign in to Gmail over IMAP ({e})"}
    new, checked, touched = [], 0, set()
    try:
        typ, _ = M.select(_all_mail(M), readonly=True)
        if typ != "OK":
            M.select("INBOX", readonly=True)
        try:
            typ, data = M.search(None, "X-GM-RAW",
                                 f'"after:{since:%Y/%m/%d} -from:me -category:promotions -category:social -category:forums"')
        except imaplib.IMAP4.error:
            typ, data = M.search(None, "SINCE", since.strftime("%d-%b-%Y"))
        ids = data[0].split() if data and data[0] else []
        checked = len(ids)
        candidates = []
        for i in range(0, len(ids), 200):
            batch = b",".join(ids[i:i + 200])
            typ, resp = M.fetch(batch, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID IN-REPLY-TO REFERENCES)])")
            for part in resp or []:
                if not isinstance(part, tuple):
                    continue
                num = part[0].split()[0]
                h = email.message_from_bytes(part[1])
                name, addr = parseaddr(_decode(h.get("From", "")))
                addr = addr.lower()
                if not addr or addr == user.lower() or _domain(addr).endswith(BOARD_DOMAINS):
                    continue
                subject = _decode(h.get("Subject", ""))
                refs = re.findall(r"<[^>]+>", f"{h.get('In-Reply-To', '')} {h.get('References', '')}")
                try:
                    when = parsedate_to_datetime(h.get("Date")).astimezone().replace(tzinfo=None)
                except Exception:
                    when = datetime.now()
                mid = (h.get("Message-ID") or f"<no-id-{num.decode()}>").strip()
                if BOUNCE_RE.match(addr):
                    candidates.append((num, mid, "bounce", [], addr, subject, when))
                    continue
                keys = apps.match(addr, name, subject, refs)
                if keys:
                    candidates.append((num, mid, "reply", keys, f"{name} <{addr}>" if name else addr, subject, when))
        for num, mid, what, keys, sender, subject, when in candidates:
            typ, resp = M.fetch(num, "(BODY.PEEK[])")
            raw = next((p[1] for p in resp or [] if isinstance(p, tuple)), b"")
            text = body_text(email.message_from_bytes(raw))
            if what == "bounce":
                low = text.lower()
                keys = [k for k, (r, j) in apps.jobs.items() if j.apply_email and j.apply_email.lower() in low]
                kind = "Bounced"
            else:
                kind = classify(subject, fresh_text(text))
            stamp = when.strftime("%Y-%m-%d %H:%M")
            snippet = re.sub(r"\s+", " ", fresh_text(text))[:300]
            for key in keys:
                row, job = apps.jobs[key]
                if stamp < row["applied_at"]:
                    continue                # older than the application: not a reply to it
                if db.save_reply(mid, key, kind, sender, subject, stamp, snippet):
                    new.append((kind, job, subject, stamp[:10]))
                touched.add(key)
        _summarise(db, touched)
        db.commit()
    finally:
        try:
            M.logout()
        except Exception:
            pass
    lg.info("Replies: %d emails checked, %d new replies to your applications", checked, len(new))
    return {"new": new, "checked": checked}
