"""Excel output: the master tracker you edit, plus a snapshot report for every run."""
from __future__ import annotations

import logging
import sys
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .config import REPORTS_DIR, ROOT, TRACKER_PATH, load_profile
from .cv_picker import CvPicker
from .db import (STATUS_APPLIED, STATUS_EXPIRED, STATUS_FAILED, STATUS_MANUAL, STATUS_NEW, STATUS_REPOST,
                 STATUS_SEEN, STATUS_SKIPPED, STATUS_SUPERSEDED, JobDB)
from .matcher import is_remote
from .models import APPLY_EMAIL, APPLY_LABELS, Job
from .ranker import Ranker

log = logging.getLogger("report")

FONT = "Arial"
HEADER_FILL = PatternFill("solid", fgColor="1F3864")
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")
STATUS_FILLS = {
    STATUS_NEW: PatternFill("solid", fgColor="DDEBF7"),
    STATUS_APPLIED: PatternFill("solid", fgColor="E2EFDA"),
    STATUS_MANUAL: PatternFill("solid", fgColor="FCE4D6"),
    STATUS_FAILED: PatternFill("solid", fgColor="F8CBAD"),
    STATUS_REPOST: PatternFill("solid", fgColor="EDEDED"),
}
REPLY_FILLS = {
    "Interview": PatternFill("solid", fgColor="A9D08E"),
    "Assessment": PatternFill("solid", fgColor="FFE699"),
    "Replied": PatternFill("solid", fgColor="BDD7EE"),
    "Rejected": PatternFill("solid", fgColor="D9D9D9"),
    "Bounced": PatternFill("solid", fgColor="FF9999"),
}
THIN = Side(style="thin", color="D9D9D9")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

COLUMNS = [  # (header, width)
    ("#", 5), ("Apply? (Y/N)", 11), ("Status", 22), ("Reply", 18), ("Match %", 9), ("Pick %", 8),
    ("Job title", 42), ("Company", 28), ("Site", 12), ("Role type", 20), ("CV to send", 22), ("Generated CV", 40),
    ("Fit check (Gemini)", 46), ("Your matching skills", 34), ("Other skills they ask for", 26),
    ("Why this Pick %", 32), ("Agent can apply?", 26), ("How to apply", 44),
    ("Closing date", 13), ("Location", 18), ("Posted", 11), ("Job link", 12),
    ("Notes", 46), ("First found", 16), ("Key", 18),
]
COL = {name: i + 1 for i, (name, _) in enumerate(COLUMNS)}
WRAP_COLS = ("Job title", "CV to send", "Generated CV", "Your matching skills", "Other skills they ask for", "How to apply",
             "Notes", "Agent can apply?", "Fit check (Gemini)", "Why this Pick %", "Reply", "Status")
STATUS_ORDER = {STATUS_NEW: 0, STATUS_SEEN: 1, STATUS_FAILED: 2, STATUS_MANUAL: 3,
                STATUS_APPLIED: 4, STATUS_SKIPPED: 5, STATUS_REPOST: 6}


def _style_header(ws, row: int, ncols: int):
    for c in range(1, ncols + 1):
        cell = ws.cell(row=row, column=c)
        cell.font = Font(name=FONT, bold=True, color="FFFFFF", size=10)
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER


def _how_to_apply(job: Job) -> str:
    if job.apply_method == APPLY_EMAIL:
        return f"Email to {job.apply_email}"
    return job.apply_note or "Open the link"


def _is_closed(job: Job) -> bool:
    if job.expired:
        return True
    if job.closing_iso:
        try:
            return datetime.strptime(job.closing_iso[:10], "%Y-%m-%d").date() < date.today()
        except ValueError:
            return False
    return False


def tracker_rows(db: JobDB, min_score: int, ranker: Ranker | None = None) -> list[tuple]:
    """(row, job) for every relevant job that is still open or already acted on."""
    out = []
    for row in db.all_rows():
        if row["status"] == STATUS_SUPERSEDED:
            continue   # the same ad is listed under another key
        job = db.job_of(row)
        acted = row["status"] in (STATUS_APPLIED, STATUS_FAILED, STATUS_MANUAL)
        if job.score < min_score and not acted:
            continue
        if _is_closed(job) and not acted:
            continue
        if is_remote(job) and not acted:
            continue   # fully remote: not wanted
        out.append((row, job))
    rank = (lambda j: ranker.rank_value(j)) if ranker else (lambda j: j.score)
    out.sort(key=lambda rj: (STATUS_ORDER.get(rj[0]["status"], 9), -rank(rj[1]), rj[1].title))
    return out


def make_ranker(db: JobDB, picker=None):
    """Learns your picks; never lets a problem here break the tracker."""
    try:
        picker = picker or _cv_picker()
        return Ranker(db, lambda j: picker.choose(j).kind if picker else "")
    except Exception as e:
        log.warning("Pick %% not shown: %s", e)
        return None


def _reply_text(row) -> str:
    keys = row.keys()
    reply = row["reply"] if "reply" in keys else ""
    if reply:
        return f"{reply} {row['reply_at'][:10]}".strip()
    if "followup_at" in keys and row["followup_at"]:
        return f"Followed up {row['followup_at'][:10]}"
    return ""


def _cv_picker():
    try:
        return CvPicker(load_profile())
    except Exception as e:  # never let a CV config problem break the report
        log.warning("CV choice not shown in the report: %s", e)
        return None


def _cv_label(picker, job: Job, db=None, row=None) -> str:
    if picker is None:
        return ""
    choice = picker.choose(job)
    if choice.blocked:
        return "Not sent - BA ad has no CS/IT"
    if db is None or row is None:
        return choice.kind
    try:
        from .cv_tailor import tailored_state
        state = tailored_state(db, job, choice.kind)
    except Exception as e:                # never let this break the tracker
        log.warning("Tailored CV state not shown: %s", e)
        return choice.kind
    if state == "ready":
        return f"{choice.kind} - tailored CV ready"
    if row["decision"] == "Y" and row["status"] not in (STATUS_APPLIED, STATUS_SKIPPED, STATUS_REPOST, STATUS_EXPIRED) \
            and not is_remote(job) and not _is_closed(job):
        if row["status"] == STATUS_MANUAL:
            return f"{choice.kind} - assist.bat makes the CV"
        return f"{choice.kind} - CV out of date, run generateCV" if state == "stale" else f"{choice.kind} - run generateCV"
    return choice.kind


def _generated_cv(db, job: Job, picker, row=None) -> tuple[str, str]:
    """(text shown, link) for the CV generateCV.bat made for this job - ('', '') when there is none."""
    if db is None:
        return "", ""
    try:
        saved = db.get_tailored(job.key)
        if not saved:
            return "", ""
        rel = Path(str(saved["pdf_path"]).replace("\\", "/"))
        pdf = TRACKER_PATH.parent / rel
        if not pdf.exists():
            return "", ""
        state = ""
        if row is not None and row["status"] == STATUS_APPLIED:
            state = "  (the CV that was sent)"
        elif picker is not None:
            from .cv_tailor import tailored_state
            if tailored_state(db, job, picker.choose(job).kind) != "ready":
                manual = row is not None and row["status"] == STATUS_MANUAL
                state = "  (out of date - assist.bat remakes it)" if manual else "  (out of date - run generateCV)"
        return str(rel.parent).replace("/", "\\") + state, rel.as_posix()
    except Exception as e:                  # never let this break the tracker
        log.warning("Generated CV location not shown: %s", e)
        return "", ""


def _write_job_sheet(ws, items: list[tuple], with_input: bool, ranker: Ranker | None = None, db=None):
    picker = _cv_picker()
    for i, (name, width) in enumerate(COLUMNS, start=1):
        ws.cell(row=1, column=i, value=name)
        ws.column_dimensions[get_column_letter(i)].width = width
    _style_header(ws, 1, len(COLUMNS))
    ws.row_dimensions[1].height = 30
    ws.freeze_panes = "H2"

    body_font = Font(name=FONT, size=10)
    link_font = Font(name=FONT, size=10, color="0563C1", underline="single")
    for n, (row, job) in enumerate(items, start=1):
        r = n + 1
        status = row["status"]
        note = row["status_note"]
        notes = list(job.notes)
        if note:
            notes.insert(0, note)
        pick, why = ranker.score(job) if ranker else (None, "")
        values = {
            "#": n,
            "Apply? (Y/N)": row["decision"] or "",
            "Status": status + (f" {row['applied_at']}" if status == STATUS_APPLIED and row["applied_at"] else ""),
            "Reply": _reply_text(row),
            "Match %": job.score,
            "Pick %": pick if pick is not None else "",
            "Job title": job.title,
            "Company": job.company,
            "Site": job.site_name,
            "Role type": job.role,
            "CV to send": _cv_label(picker, job, db, row),
            "Generated CV": "",
            "Fit check (Gemini)": f"{job.fit} - {job.fit_reason}" if job.fit and job.fit_reason else job.fit,
            "Your matching skills": ", ".join(job.matched_skills + [f"{s}*" for s in job.secondary_matches]),
            "Other skills they ask for": ", ".join(job.other_skills),
            "Why this Pick %": why,
            "Agent can apply?": APPLY_LABELS.get(job.apply_method, job.apply_method),
            "How to apply": _how_to_apply(job),
            "Closing date": job.closing_iso or job.closing,
            "Location": job.location,
            "Posted": job.posted,
            "Job link": "Open job",
            "Notes": " | ".join(notes),
            "First found": row["first_seen"],
            "Key": job.key,
        }
        for name, val in values.items():
            cell = ws.cell(row=r, column=COL[name], value=val)
            cell.font = body_font
            cell.border = BORDER
            cell.alignment = Alignment(vertical="top", wrap_text=name in WRAP_COLS)
        link = ws.cell(row=r, column=COL["Job link"])
        link.hyperlink = job.url
        link.font = link_font
        cv_text, cv_link = _generated_cv(db, job, picker, row)
        if cv_text:
            gen = ws.cell(row=r, column=COL["Generated CV"], value=cv_text)
            gen.hyperlink = cv_link                     # relative to the tracker, so it still works if the folder moves
            gen.font = link_font
        fill = STATUS_FILLS.get(status)
        if fill:
            for c in range(1, len(COLUMNS) + 1):
                ws.cell(row=r, column=c).fill = fill
        reply_fill = REPLY_FILLS.get(str(row["reply"]) if "reply" in row.keys() else "")
        if reply_fill:
            ws.cell(row=r, column=COL["Reply"]).fill = reply_fill
        if with_input:
            ws.cell(row=r, column=COL["Apply? (Y/N)"]).fill = INPUT_FILL
        ws.cell(row=r, column=COL["Apply? (Y/N)"]).alignment = Alignment(horizontal="center", vertical="top")
        ws.cell(row=r, column=COL["Match %"]).alignment = Alignment(horizontal="center", vertical="top")
        ws.cell(row=r, column=COL["Pick %"]).alignment = Alignment(horizontal="center", vertical="top")

    last = max(2, len(items) + 1)
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{last}"
    ws.column_dimensions[get_column_letter(COL["Key"])].hidden = True
    if with_input:
        dv = DataValidation(type="list", formula1='"Y,N"', allow_blank=True,
                            showErrorMessage=True, errorTitle="Y or N",
                            error="Type Y to apply, N to skip, or leave it empty.")
        ws.add_data_validation(dv)
        col = get_column_letter(COL["Apply? (Y/N)"])
        dv.add(f"{col}2:{col}{max(last, 500)}")


def _guide_sheet(wb, title: str, lines: list[str]):
    ws = wb.create_sheet(title)
    ws.column_dimensions["A"].width = 110
    for i, text in enumerate(lines, start=1):
        c = ws.cell(row=i, column=1, value=text)
        c.font = Font(name=FONT, size=11 if i > 1 else 14, bold=(i == 1))
        c.alignment = Alignment(wrap_text=True, vertical="top")
    return ws


GUIDE = [
    "How to use this tracker",
    "1. Each time you run run_search.bat the agent adds new internships here. New ones are blue and sit at the top.",
    "2. In the yellow 'Apply? (Y/N)' column type Y for jobs you want, N for jobs you don't. Leave it empty to decide later.",
    "3. Save and close this file, double-click generateCV.bat and check the CVs it makes, then double-click apply.bat.",
    "4. Jobs where 'Agent can apply?' says Yes get an email from your Gmail with your CV attached,",
    "   or (ITPro.lk) the site's application form is filled for you, with 'Email me a copy' ticked.",
    "   Jobs that need a login, a website form, or a company portal are listed in the application report with their links, for you to apply yourself.",
    "5. After applying, a new report appears in the reports folder and this tracker shows the status (green = applied).",
    "6. Jobs you have to apply for yourself: run assist.bat - it opens each one with the letter on your clipboard.",
    "7. Replies: check_replies.bat reads your Gmail (read-only) and fills the Reply column. followup.bat sends one",
    "   polite follow-up for email applications with no reply after 10 days (you see the list and confirm first).",
    "",
    "Columns",
    "Reply: Interview / Assessment / Rejected / Replied / Acknowledged (auto-reply) / Bounced (email did not arrive).",
    "Match %: how well the job fits the skills section of your CV (title, role type and skills found in the ad).",
    "Pick %: how much the job looks like the ones you usually mark Y (learned from your own choices).",
    "   'Why this Pick %' says what pushed it up or down. Waiting jobs are sorted by Match % and Pick % together.",
    "Fit check (Gemini): High / Medium / Low with the strongest match and the biggest gap, from the ad and your CV facts.",
    "Status 'Already applied (repost)': the same ad you already applied to was posted again. It is never sent twice",
    "   (apply.py --allow-reapply overrides this if you really want to apply again).",
    "CV to send: which base CV the job gets (SE, DevOps, QA, BA or General, by the job title). For Y jobs it also says",
    "   whether generateCV.bat has made the tailored copy yet - apply.bat only applies once it says 'tailored CV ready'.",
    "Generated CV: where the CV made for that job is saved (cv\\tailored\\...). Click it to open the PDF; changes.txt is in the same folder.",
    "   Title has several roles -> SE first, then DevOps, then QA, then BA. AI/ML, data science or no clear role -> General.",
    "   BA internships are only applied to when the ad mentions computer science or IT.",
    "Your matching skills: skills from your CV found in the ad. A * means a skill from your projects (half weight).",
    "Other skills they ask for: technologies in the ad that are not on your CV.",
    "Notes 'Details are in the ad image': the site shows the ad as a picture, so only the title could be checked. Open the link.",
    "",
    "Do not rename the hidden 'Key' column - the agent uses it to read your Y/N choices.",
    "Keep this file closed while the agent runs. If it is open, the agent asks you to save and close it.",
]


# ---------------- Excel lock ----------------
def tracker_locked(path: Path = TRACKER_PATH) -> bool:
    """True while Excel has the file open (Windows blocks writing to it)."""
    if not path.exists():
        return False
    try:
        with open(path, "r+b"):
            return False
    except PermissionError:
        return True
    except OSError:
        return False


def _interactive() -> bool:
    return bool(sys.stdin) and sys.stdin.isatty()


def wait_until_tracker_closed(reason: str) -> bool:
    """If the tracker is open in Excel, asks you to save and close it. True once it is closed."""
    if not tracker_locked():
        return True
    if not _interactive():
        log.warning("%s is open in Excel (%s)", TRACKER_PATH.name, reason)
        return False
    print(f"\n{TRACKER_PATH.name} is open in Excel. Save your Y/N choices and close Excel ({reason}).")
    for _ in range(30):
        try:
            input("  Press Enter when Excel is closed... ")
        except EOFError:
            return False                  # nobody at the keyboard
        if not tracker_locked():
            return True
        print("  It is still open - close the Excel window first.")
    return False


def save_workbook(wb: Workbook, path: Path) -> Path:
    try:
        wb.save(path)
        return path
    except PermissionError:
        if path == TRACKER_PATH and wait_until_tracker_closed("so the tracker can be updated"):
            wb.save(path)
            return path
        alt = path.with_name(f"{path.stem}_{datetime.now():%Y-%m-%d_%H%M}{path.suffix}")
        wb.save(alt)
        log.warning("%s is open in Excel; saved %s instead", path.name, alt.name)
        return alt


def write_tracker(db: JobDB, min_score: int) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Internships"
    ranker = make_ranker(db)
    _write_job_sheet(ws, tracker_rows(db, min_score, ranker), with_input=True, ranker=ranker, db=db)
    _guide_sheet(wb, "How to use", GUIDE)
    return save_workbook(wb, TRACKER_PATH)


def write_search_report(new_items: list[tuple], stats: dict, stamp: str, db: JobDB | None = None) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "New internships"
    ranker = make_ranker(db) if db is not None else None
    if ranker:
        new_items = sorted(new_items, key=lambda rj: -ranker.rank_value(rj[1]))
    _write_job_sheet(ws, new_items, with_input=False, ranker=ranker)
    lines = [f"Search run {stamp}", ""]
    for site, s in stats.items():
        lines.append(f"{site}: {s.get('listed', 0)} internship candidates checked, "
                     f"{s.get('relevant', 0)} match your CV, {s.get('new', 0)} new"
                     + (f"  (ERROR: {s['error']})" if s.get("error") else ""))
    emailable = sum(1 for _, j in new_items if j.apply_method in (APPLY_EMAIL, "SITE_FORM_OPEN"))
    lines += ["", f"New internships this run: {len(new_items)} (agent can apply to {emailable} of them)",
              "To choose which ones to apply for, open Internship_Tracker.xlsx in the Internships folder."]
    _guide_sheet(wb, "Summary", lines)
    return save_workbook(wb, REPORTS_DIR / f"search_{stamp}.xlsx")


def write_apply_report(results: list[dict], stamp: str) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Applications"
    headers = [("#", 5), ("Result", 26), ("Job title", 42), ("Company", 28), ("Site", 12),
               ("Sent to", 30), ("Email subject", 52), ("Time", 17), ("Job link", 12), ("Details", 60)]
    for i, (h, w) in enumerate(headers, start=1):
        ws.cell(row=1, column=i, value=h)
        ws.column_dimensions[get_column_letter(i)].width = w
    _style_header(ws, 1, len(headers))
    ws.freeze_panes = "C2"
    fills = {"Applied": STATUS_FILLS[STATUS_APPLIED], "Apply yourself": STATUS_FILLS[STATUS_MANUAL],
             "Failed": STATUS_FILLS[STATUS_FAILED], "Preview only": STATUS_FILLS[STATUS_NEW]}
    for n, res in enumerate(results, start=1):
        vals = [n, res["result"], res["title"], res["company"], res["site"], res.get("to", ""),
                res.get("subject", ""), res.get("time", ""), "Open job", res.get("detail", "")]
        for c, v in enumerate(vals, start=1):
            cell = ws.cell(row=n + 1, column=c, value=v)
            cell.font = Font(name=FONT, size=10)
            cell.border = BORDER
            cell.alignment = Alignment(vertical="top", wrap_text=c in (3, 7, 10))
            f = next((fl for k, fl in fills.items() if res["result"].startswith(k)), None)
            if f:
                cell.fill = f
        link = ws.cell(row=n + 1, column=9)
        link.hyperlink = res["url"]
        link.font = Font(name=FONT, size=10, color="0563C1", underline="single")
    ws.auto_filter.ref = f"A1:J{max(2, len(results) + 1)}"
    return save_workbook(wb, REPORTS_DIR / f"applications_{stamp}.xlsx")


def read_decisions() -> dict[str, str]:
    """Reads your Y/N choices from the tracker (and any timestamped copies, newest wins)."""
    decisions: dict[str, str] = {}
    files = sorted(ROOT.glob("Internship_Tracker*.xlsx"), key=lambda p: p.stat().st_mtime)
    for path in files:
        if path.name.startswith("~$"):
            continue
        try:
            wb = load_workbook(path, read_only=True, data_only=True)
        except Exception as e:  # file open/locked or damaged
            log.warning("Could not read %s: %s", path.name, e)
            continue
        ws = wb["Internships"] if "Internships" in wb.sheetnames else wb.active
        header = [str(c.value or "").strip() for c in next(ws.iter_rows(min_row=1, max_row=1))]
        try:
            ki = header.index("Key")
            ai = header.index("Apply? (Y/N)")
        except ValueError:
            wb.close()
            continue
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or ki >= len(row) or not row[ki]:
                continue
            val = str(row[ai] or "").strip().upper()[:1]
            decisions[str(row[ki])] = val if val in ("Y", "N") else ""
        wb.close()
    return decisions
