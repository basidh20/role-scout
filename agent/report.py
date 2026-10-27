"""Excel output: the master tracker you edit, plus a snapshot report for every run."""
from __future__ import annotations

import logging
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .config import REPORTS_DIR, ROOT, TRACKER_PATH, load_profile
from .cv_picker import CvPicker
from .db import (STATUS_APPLIED, STATUS_EXPIRED, STATUS_FAILED, STATUS_MANUAL, STATUS_NEW,
                 STATUS_SEEN, STATUS_SKIPPED, JobDB)
from .matcher import is_remote
from .models import APPLY_EMAIL, APPLY_LABELS, Job

log = logging.getLogger("report")

FONT = "Arial"
HEADER_FILL = PatternFill("solid", fgColor="1F3864")
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")
STATUS_FILLS = {
    STATUS_NEW: PatternFill("solid", fgColor="DDEBF7"),
    STATUS_APPLIED: PatternFill("solid", fgColor="E2EFDA"),
    STATUS_MANUAL: PatternFill("solid", fgColor="FCE4D6"),
    STATUS_FAILED: PatternFill("solid", fgColor="F8CBAD"),
}
THIN = Side(style="thin", color="D9D9D9")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

COLUMNS = [  # (header, width)
    ("#", 5), ("Apply? (Y/N)", 11), ("Status", 22), ("Match %", 9), ("Job title", 42),
    ("Company", 28), ("Site", 12), ("Role type", 20), ("CV to send", 16), ("Your matching skills", 34),
    ("Other skills they ask for", 26), ("Agent can apply?", 26), ("How to apply", 44),
    ("Closing date", 13), ("Location", 18), ("Posted", 11), ("Job link", 12),
    ("Notes", 46), ("First found", 16), ("Key", 18),
]
COL = {name: i + 1 for i, (name, _) in enumerate(COLUMNS)}
STATUS_ORDER = {STATUS_NEW: 0, STATUS_SEEN: 1, STATUS_FAILED: 2, STATUS_MANUAL: 3,
                STATUS_APPLIED: 4, STATUS_SKIPPED: 5}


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


def tracker_rows(db: JobDB, min_score: int) -> list[tuple]:
    """(row, job) for every relevant job that is still open or already acted on."""
    out = []
    for row in db.all_rows():
        job = db.job_of(row)
        acted = row["status"] in (STATUS_APPLIED, STATUS_FAILED, STATUS_MANUAL)
        if job.score < min_score and not acted:
            continue
        if _is_closed(job) and not acted:
            continue
        if is_remote(job) and not acted:
            continue   # fully remote: not wanted
        out.append((row, job))
    out.sort(key=lambda rj: (STATUS_ORDER.get(rj[0]["status"], 9), -rj[1].score, rj[1].title))
    return out


def _cv_picker():
    try:
        return CvPicker(load_profile())
    except Exception as e:  # never let a CV config problem break the report
        log.warning("CV choice not shown in the report: %s", e)
        return None


def _cv_label(picker, job: Job) -> str:
    if picker is None:
        return ""
    choice = picker.choose(job)
    return "Not sent - BA ad has no CS/IT" if choice.blocked else choice.kind


def _write_job_sheet(ws, items: list[tuple], with_input: bool):
    picker = _cv_picker()
    for i, (name, width) in enumerate(COLUMNS, start=1):
        ws.cell(row=1, column=i, value=name)
        ws.column_dimensions[get_column_letter(i)].width = width
    _style_header(ws, 1, len(COLUMNS))
    ws.row_dimensions[1].height = 30
    ws.freeze_panes = "F2"

    body_font = Font(name=FONT, size=10)
    link_font = Font(name=FONT, size=10, color="0563C1", underline="single")
    for n, (row, job) in enumerate(items, start=1):
        r = n + 1
        status = row["status"]
        note = row["status_note"]
        notes = list(job.notes)
        if note:
            notes.insert(0, note)
        values = {
            "#": n,
            "Apply? (Y/N)": row["decision"] or "",
            "Status": status + (f" {row['applied_at']}" if status == STATUS_APPLIED and row["applied_at"] else ""),
            "Match %": job.score,
            "Job title": job.title,
            "Company": job.company,
            "Site": job.site_name,
            "Role type": job.role,
            "CV to send": _cv_label(picker, job),
            "Your matching skills": ", ".join(job.matched_skills + [f"{s}*" for s in job.secondary_matches]),
            "Other skills they ask for": ", ".join(job.other_skills),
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
            cell.alignment = Alignment(vertical="top", wrap_text=name in (
                "Job title", "CV to send", "Your matching skills", "Other skills they ask for", "How to apply", "Notes",
                "Agent can apply?"))
        link = ws.cell(row=r, column=COL["Job link"])
        link.hyperlink = job.url
        link.font = link_font
        fill = STATUS_FILLS.get(status)
        if fill:
            for c in range(1, len(COLUMNS) + 1):
                ws.cell(row=r, column=c).fill = fill
        if with_input:
            ws.cell(row=r, column=COL["Apply? (Y/N)"]).fill = INPUT_FILL
        ws.cell(row=r, column=COL["Apply? (Y/N)"]).alignment = Alignment(horizontal="center", vertical="top")
        ws.cell(row=r, column=COL["Match %"]).alignment = Alignment(horizontal="center", vertical="top")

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
    "1. Every 12 hours the agent adds new internships here. New ones are blue and sit at the top.",
    "2. In the yellow 'Apply? (Y/N)' column type Y for jobs you want, N for jobs you don't. Leave it empty to decide later.",
    "3. Save and close this file, then double-click apply.bat in the Internships folder.",
    "4. Jobs where 'Agent can apply?' says Yes get an email from your Gmail with your CV attached,",
    "   or (ITPro.lk) the site's application form is filled for you, with 'Email me a copy' ticked.",
    "   Jobs that need a login, a website form, or a company portal are listed in the application report with their links, for you to apply yourself.",
    "5. After applying, a new report appears in the reports folder and this tracker shows the status (green = applied).",
    "",
    "Columns",
    "Match %: how well the job fits the skills section of your CV (title, role type and skills found in the ad).",
    "CV to send: which CV goes with the application (SE, DevOps, QA, BA or General), decided by the job title.",
    "   Title has several roles -> SE first, then DevOps, then QA, then BA. AI/ML, data science or no clear role -> General.",
    "   BA internships are only applied to when the ad mentions computer science or IT.",
    "Your matching skills: skills from your CV found in the ad. A * means a skill from your projects (half weight).",
    "Other skills they ask for: technologies in the ad that are not on your CV.",
    "Notes 'Details are in the ad image': the site shows the ad as a picture, so only the title could be checked. Open the link.",
    "",
    "Do not rename the hidden 'Key' column - the agent uses it to read your Y/N choices.",
    "Keep this file closed while the agent runs, otherwise it saves a copy with a timestamp instead.",
]


def save_workbook(wb: Workbook, path: Path) -> Path:
    try:
        wb.save(path)
        return path
    except PermissionError:
        alt = path.with_name(f"{path.stem}_{datetime.now():%Y-%m-%d_%H%M}{path.suffix}")
        wb.save(alt)
        log.warning("%s is open in Excel; saved %s instead", path.name, alt.name)
        return alt


def write_tracker(db: JobDB, min_score: int) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Internships"
    _write_job_sheet(ws, tracker_rows(db, min_score), with_input=True)
    _guide_sheet(wb, "How to use", GUIDE)
    return save_workbook(wb, TRACKER_PATH)


def write_search_report(new_items: list[tuple], stats: dict, stamp: str) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "New internships"
    _write_job_sheet(ws, new_items, with_input=False)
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
