"""Makes a CV tailored to each internship you marked Y, so you can check it before apply.bat sends it.

  python generate_cv.py               -> CVs for Y jobs that don't have an up-to-date one yet
  python generate_cv.py --regenerate  -> make every Y job's CV again (fresh Gemini answer)
  python generate_cv.py --masters     -> print your 5 base CVs from config/cv_master into cv/master_preview
                                         (use after editing a master file, to check it still fits one page)
  python generate_cv.py --no-open     -> don't offer to open the new CVs at the end

For each job: the base CV is chosen exactly as before (SE / DevOps / QA / BA / General by the job title),
then Gemini rearranges a copy of it for the ad - skills, projects, tech lists and bullets in order of what
the ad asks for, and the Summary rewritten from facts already on that CV. Nothing is added and no bullet is
reworded. Every CV stays one page; if a new summary would push it onto a second page, the original
summary is kept.

Results: cv\\tailored\\<date>_<company>_<title>\\Basidh_Nizam_CV.pdf plus changes.txt (what moved, the old
and new summary, and what the ad wants that is not on your CV). apply.bat only applies to a Y job once its
CV has been generated here, and only while it is up to date (same ad, same master CV).
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from agent import config, cv_render
from agent.cv_picker import CvPicker
from agent.cv_tailor import CV_FILE_NAME, TAILORED_DIR, CvTailor, changes_text, fingerprint, folder_for
from agent.db import (STATUS_APPLIED, STATUS_MANUAL, STATUS_REPOST, STATUS_SKIPPED, STATUS_SUPERSEDED, JobDB)
from agent.history import History, clean_title, reconcile
from agent.matcher import remote_reason
from agent.report import _is_closed, wait_until_tracker_closed, write_tracker
from search import sync_decisions

MASTER_PREVIEW_DIR = config.ROOT / "cv" / "master_preview"


def _open(path: Path) -> None:
    try:
        os.startfile(str(path))          # Windows: opens with your PDF viewer / Explorer
    except Exception:
        print(f"    (open it yourself: {path})")


def print_masters(settings, open_folder: bool = True) -> int:
    channel = (settings.get("browser") or {}).get("channel", "msedge")
    print("Printing your base CVs from config\\cv_master ...")
    bad = 0
    with cv_render.PdfPrinter(channel) as printer:
        for kind in sorted(p.stem for p in cv_render.MASTER_DIR.glob("*.yaml")):
            out = MASTER_PREVIEW_DIR / f"{kind}_CV.pdf"
            try:
                pages = printer.print(cv_render.to_html(cv_render.load_master(kind)), out)
            except Exception as e:
                print(f"  {kind:8s} FAILED - {e}")
                bad += 1
                continue
            flag = "" if pages == 1 else f"  <-- {pages} pages! Shorten config\\cv_master\\{kind}.yaml"
            bad += pages != 1
            print(f"  {kind:8s} {out}{flag}")
    if open_folder:
        _open(MASTER_PREVIEW_DIR)
    return 1 if bad else 0


def pick_jobs(db: JobDB, picker: CvPicker):
    """Y jobs that apply.bat would act on (plus your apply-yourself list) and the ones left out, with why."""
    hist = History(db)
    todo, left_out = [], []
    for row in db.all_rows():
        if row["decision"] != "Y" or row["status"] in (STATUS_APPLIED, STATUS_SKIPPED, STATUS_SUPERSEDED,
                                                       STATUS_REPOST):
            continue
        job = JobDB.job_of(row)
        prev = hist.previous(job)
        if prev:
            left_out.append((job, f"already applied on {prev['applied_at'][:10]}"))
            continue
        why = remote_reason(job)
        if why:
            left_out.append((job, f"fully remote ({why})"))
            continue
        if _is_closed(job):
            left_out.append((job, "closed"))
            continue
        choice = picker.choose(job)
        if choice.blocked:
            left_out.append((job, choice.blocked))
            continue
        todo.append((row, job, choice))
    todo.sort(key=lambda t: t[0]["status"] == STATUS_MANUAL)     # new Y jobs first, then your apply-yourself list
    return todo, left_out


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--regenerate", action="store_true", help="make every Y job's CV again")
    ap.add_argument("--masters", action="store_true", help="print the base CVs from config/cv_master")
    ap.add_argument("--no-open", action="store_true", help="don't offer to open the CVs at the end")
    args = ap.parse_args()

    config.ensure_dirs()
    config.load_env()
    log = config.setup_logging("generate_cv")
    settings, profile = config.load_settings(), config.load_profile()
    if args.masters:
        return print_masters(settings, open_folder=not args.no_open)

    try:
        picker = CvPicker(profile)
        missing = [k for k in set(picker.files) if not (cv_render.MASTER_DIR / f"{k}.yaml").exists()]
    except Exception as e:
        print(f"\nStopped: {e}")
        return 1
    if missing:
        print(f"\nStopped: no master CV for {', '.join(sorted(missing))} in config\\cv_master.")
        return 1

    db = JobDB()
    try:
        wait_until_tracker_closed("so your latest Y/N choices are read")
        sync_decisions(db, log)
        reconcile(db, log)
        db.commit()
        todo, left_out = pick_jobs(db, picker)
        for job, why in left_out:
            print(f"  Left out: {clean_title(job.title)} | {job.company} - {why}")
        if not todo:
            print("\nNo jobs marked Y that still need applying. Mark some with Y in Internship_Tracker.xlsx, "
                  "save, close Excel and run again.")
            return 0

        ready, work = [], []
        for row, job, choice in todo:
            saved = db.get_tailored(job.key)
            fresh = (saved and saved["base_kind"] == choice.kind and saved["fingerprint"] == fingerprint(job, choice.kind)
                     and (config.ROOT / saved["pdf_path"]).exists())
            if fresh and not args.regenerate:
                ready.append((job, saved))
            else:
                work.append((row, job, choice, saved))
        if ready:
            print(f"\n{len(ready)} job(s) already have an up-to-date CV (use --regenerate to make them again):")
            for job, saved in ready:
                print(f"  - {clean_title(job.title)} | {job.company}  ->  {Path(saved['pdf_path']).parent}")
        if not work:
            print("\nNothing new to generate. Check the CVs in cv\\tailored, then run apply.bat.")
            return 0

        tailor = CvTailor(settings, profile)
        ok, why = tailor.ready()
        if not ok:
            print(f"\nCannot tailor CVs: {why}.")
            return 1
        channel = (settings.get("browser") or {}).get("channel", "msedge")
        ds = tailor.llm.deepseek
        ds_ok, ds_why = ds.ready()
        if ds_ok:
            bal = ds.balance()
            print(f"\nWriter: {ds.label}" + (f" (balance {bal})" if bal else "") +
                  f" | fact-checker: Gemini {tailor.llm.checker.models[0]}")
        else:
            print(f"\nWriter: Gemini ({ds_why}) | fact-checker: Gemini {tailor.llm.checker.models[0]}")
        print(f"Generating {len(work)} CV(s) (about 30-90 seconds each - the writer thinks first, then the checker reads it)...")
        made, failed = [], []
        with cv_render.PdfPrinter(channel) as printer:
            for n, (row, job, choice, saved) in enumerate(work, 1):
                head = (f"  [{n}/{len(work)}] {clean_title(job.title)} | {job.company}  ({choice.kind} CV)"
                        + ("  [apply-yourself list]" if row["status"] == STATUS_MANUAL else ""))
                try:
                    res = tailor.tailor(job, choice.kind)
                except Exception as e:
                    log.exception("CV tailoring failed for %s", job.key)
                    print(f"{head}\n      NOT generated - {e}")
                    failed.append(job)
                    continue
                if res.cv is None:
                    print(f"{head}\n      NOT generated - {res.note}. Run generateCV.bat again later.")
                    failed.append(job)
                    if "API key" in res.note:
                        print("      Stopping - fix the Gemini key in .env first.")
                        break
                    continue
                folder = (config.ROOT / Path(saved["pdf_path"]).parent) if saved else folder_for(job)
                pdf = folder / CV_FILE_NAME
                pages = printer.print(cv_render.to_html(res.cv), pdf)
                if pages > 1 and res.summary_after != res.summary_before:
                    # the new summary made it spill over: keep the original summary
                    for sec in res.cv["sections"]:
                        if sec["type"] == "summary":
                            sec["text"] = res.summary_before
                    res.summary_after = res.summary_before
                    res.changes = [c for c in res.changes if not c.startswith("Summary")]
                    res.note = "; ".join(x for x in [res.note, "Kept your original summary - the new one made the "
                                                     "CV two pages"] if x)
                    pages = printer.print(cv_render.to_html(res.cv), pdf)
                if pages > 1:
                    res.note = "; ".join(x for x in [res.note, f"WARNING: this CV is {pages} pages - check it"] if x)
                (folder / "changes.txt").write_text(changes_text(job, choice.kind, res, pdf), encoding="utf-8")
                rel = pdf.relative_to(config.ROOT)
                db.save_tailored(job.key, fingerprint(job, choice.kind), choice.kind, str(rel), res.source,
                                 res.note, res.model)
                db.commit()
                made.append(pdf)
                tag = "tailored" if res.source == "tailored" else "base CV (ad too short to tailor)"
                print(f"{head}\n      {tag} -> {rel.parent}")
                if res.priorities:
                    print(f"      ad stresses: {', '.join(res.priorities[:5])}")
                if res.missing:
                    print(f"      not on your CV: {', '.join(res.missing[:5])}")
                if res.check_note:
                    print(f"      {res.check_note}")
                if res.note:
                    print(f"      note: {res.note}")
                log.info("CV for %s: %s (%s, %s)", job.key, rel, res.source, res.model)

        write_tracker(db, int(settings.get("min_score", 30)))
        print(f"\nDone. {len(made)} CV(s) generated" + (f", {len(failed)} not generated (run again later)" if failed else "")
              + f". They are in {TAILORED_DIR}")
        print("Each folder has the CV and changes.txt (what moved and why). When you're happy, run apply.bat.")
        if made and not args.no_open and sys.stdin and sys.stdin.isatty():
            ans = input("\nOpen the new CVs now? Type Y and press Enter (Enter alone opens the folder): ").strip().upper()
            if ans == "Y":
                for pdf in made:
                    _open(pdf)
            else:
                _open(TAILORED_DIR)
        return 0 if not failed else 2
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
