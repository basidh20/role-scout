"""Makes a CV tailored to each internship you marked Y, so you can check it before apply.bat sends it.

  python generate_cv.py               -> CVs for NEW Y jobs that don't have an up-to-date one yet
  python generate_cv.py --all         -> also your apply-yourself list (normally assist.bat makes those
                                         one at a time, only for the jobs you actually go through)
  python generate_cv.py --regenerate  -> make every Y job's CV again (fresh DeepSeek answer)
  python generate_cv.py --masters     -> print your base CVs from config/cv_master into cv/master_preview
                                         (use after editing a master file, to check it still fits one page)
  python generate_cv.py --no-open     -> don't offer to open the new CVs at the end

For each job: the base CV is chosen exactly as before (SE / DevOps / QA / BA / General by the job title),
then DeepSeek rearranges a copy of it for the ad - skills, projects, tech lists and bullets in order of what
the ad asks for, and the Summary rewritten from facts already on that CV - and Gemini fact-checks the new
Summary. Nothing is added and no bullet is reworded. Every CV stays one page; if a new summary would push
it onto a second page, the original summary is kept. Without DeepSeek (no key, balance empty) the job gets
your base CV unchanged; it is made again with DeepSeek on the next run once DeepSeek works.

Results: cv\\tailored\\<date>_<company>_<title>\\<your CV file name> plus changes.txt (what moved, the old
and new summary, and what the ad wants that is not on your CV). apply.bat only applies to a Y job once its
CV has been generated here, and only while it is up to date (same ad, same master CV).
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from agent import config, cv_render
from agent.cv_picker import CvPicker
from agent.cv_tailor import (SOURCE_UNTAILORED, TAILORED_DIR, CvTailor, changes_text, cv_file_name, fingerprint,
                             folder_for, remake_reason)
from agent.deepseek import DeepSeekClient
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


def pick_jobs(db: JobDB, picker: CvPicker, include_assist: bool = False):
    """New Y jobs that apply.bat would act on (plus, with include_assist, your apply-yourself list),
    the ones left out with why, and how many apply-yourself jobs were not included."""
    hist = History(db)
    todo, left_out, assist_waiting = [], [], 0
    for row in db.all_rows():
        if row["decision"] != "Y" or row["status"] in (STATUS_APPLIED, STATUS_SKIPPED, STATUS_SUPERSEDED,
                                                       STATUS_REPOST):
            continue
        if row["status"] == STATUS_MANUAL and not include_assist:
            assist_waiting += 1             # assist.bat makes their CV when you get to them - no tokens spent now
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
    return todo, left_out, assist_waiting


def run_tailor(tailor: CvTailor, job, kind: str, log):
    """The slow part (DeepSeek writes, Gemini checks) - safe to run several at once.
    Returns (result, '') or (None, why it failed)."""
    try:
        res = tailor.tailor(job, kind)
    except Exception as e:
        log.exception("CV tailoring failed for %s", job.key)
        return None, str(e)
    if res.cv is None:
        return None, res.note or "no answer"
    return res, ""


def make_cv(tailor: CvTailor, printer, db: JobDB, job, choice, saved, head: str, log) -> Path | None:
    """Generates, checks and saves one job's CV. Returns the PDF path, or None if it could not be made."""
    res, err = run_tailor(tailor, job, choice.kind, log)
    if res is None:
        print(f"{head}\n      NOT generated - {err}. Try again later.")
        return None
    return save_cv(printer, db, job, choice, saved, res, head, log)


def save_cv(printer, db: JobDB, job, choice, saved, res, head: str, log) -> Path:
    """The quick part (PDF + changes.txt + database) - done one at a time."""
    if saved:
        folder = config.ROOT / Path(saved["pdf_path"]).parent
    else:
        folder = folder_for(job)
        # two different ads with the same company + title on the same day must not share (overwrite) a folder
        owner = db.conn.execute("SELECT key FROM tailored_cvs WHERE pdf_path LIKE ?",
                                (f"%{folder.name}%",)).fetchone()
        if owner and owner["key"] != job.key:
            folder = folder.with_name(f"{folder.name}_{re.sub(r'[^A-Za-z0-9]+', '', job.key.split(':')[-1])}")
    pdf = folder / cv_file_name(config.load_profile())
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
    db.save_tailored(job.key, fingerprint(job, choice.kind), choice.kind, str(rel), res.source, res.note, res.model)
    db.commit()
    tag = {"tailored": "tailored", SOURCE_UNTAILORED: "base CV unchanged (DeepSeek not available)"}.get(
        res.source, "base CV (ad too short to tailor)")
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
    return pdf


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--regenerate", action="store_true", help="make every Y job's CV again")
    ap.add_argument("--all", action="store_true", help="also make CVs for your apply-yourself list")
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
        print(f"\nStopped: no master CV for {', '.join(sorted(missing))} in config\\cv_master. "
              "Run setup_cv.bat (or copy the example in config\\cv_master_example) first.")
        return 1

    db = JobDB()
    try:
        wait_until_tracker_closed("so your latest Y/N choices are read")
        sync_decisions(db, log)
        reconcile(db, log)
        db.commit()
        todo, left_out, assist_waiting = pick_jobs(db, picker, include_assist=args.all)
        for job, why in left_out:
            print(f"  Left out: {clean_title(job.title)} | {job.company} - {why}")
        if assist_waiting:
            print(f"  ({assist_waiting} job(s) on your apply-yourself list are not included - assist.bat offers to make "
                  "each one's CV when you get to it, or run generateCV.bat --all)")
        if not todo:
            print("\nNo jobs marked Y that still need applying. Mark some with Y in Internship_Tracker.xlsx, "
                  "save, close Excel and run again.")
            return 0

        ready, work = [], []
        ds_ready = DeepSeekClient(settings).ready()[0]
        for row, job, choice in todo:
            saved = db.get_tailored(job.key)
            fresh = (saved and saved["base_kind"] == choice.kind and saved["fingerprint"] == fingerprint(job, choice.kind)
                     and (config.ROOT / saved["pdf_path"]).exists())
            remake = remake_reason(saved, ds_ready) if fresh else ""
            if remake:
                print(f"  Making again: {clean_title(job.title)} | {job.company} - {remake}")
            if fresh and not remake and not args.regenerate:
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
        ds = tailor.deepseek
        ds_ok, ds_why = ds.ready()
        checker = (f"Gemini {tailor.llm.checker.models[0]}" if tailor.llm.api_key
                   else "none (GEMINI_API_KEY missing - new summaries can't be checked, so your original summary is kept)")
        if ds_ok:
            bal = ds.balance()
            print(f"\nCV writer: {ds.label}" + (f" (balance {bal})" if bal else "") + f" | fact-checker: {checker}")
        else:
            print(f"\nCV writer: none - {ds_why}.\n"
                  "  -> Every job gets your base CV UNCHANGED (only DeepSeek tailors CVs). Add DEEPSEEK_API_KEY "
                  "to .env and run generateCV.bat again to have them tailored.")
        workers = max(1, min(int((settings.get("cv_tailor") or {}).get("parallel", 3)), len(work)))
        print(f"Generating {len(work)} CV(s), {workers} at a time (each takes about 1-3 minutes: the writer "
              "thinks first, then the checker reads it). They are listed as they finish.")
        made, failed = [], []
        local = threading.local()

        def worker(job, kind):
            # each thread has its own writer / checker clients; only this slow part runs in parallel
            if not hasattr(local, "tailor"):
                local.tailor = CvTailor(settings, profile)
            res, err = run_tailor(local.tailor, job, kind, log)
            key_trouble = "rejected the API key" in (local.tailor.llm.stop_reason or "")    # Gemini key
            return res, err, key_trouble

        done_n, stopping = 0, False
        with cv_render.PdfPrinter(channel) as printer, ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(worker, job, choice.kind): (row, job, choice, saved)
                       for row, job, choice, saved in work}
            for fut in as_completed(futures):
                if fut.cancelled():
                    continue
                row, job, choice, saved = futures[fut]
                done_n += 1
                head = (f"  [{done_n}/{len(work)}] {clean_title(job.title)} | {job.company}  ({choice.kind} CV)"
                        + ("  [apply-yourself list]" if row["status"] == STATUS_MANUAL else ""))
                try:
                    res, err, key_trouble = fut.result()
                except Exception as e:                     # should not happen - run_tailor catches errors
                    res, err, key_trouble = None, str(e), False
                if key_trouble and not stopping:
                    stopping = True                        # warn once; CVs are still reordered by DeepSeek
                    print("  WARNING: Google rejected GEMINI_API_KEY - new summaries can't be fact-checked, so "
                          "your original summaries are kept. Fix the key in .env and run with --regenerate.")
                if res is None:
                    print(f"{head}\n      NOT generated - {err}. Run generateCV.bat again later.")
                    failed.append(job)
                    continue
                try:
                    made.append(save_cv(printer, db, job, choice, saved, res, head, log))
                except Exception as e:
                    log.exception("Saving the CV failed for %s", job.key)
                    print(f"{head}\n      NOT saved - {e}")
                    failed.append(job)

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
