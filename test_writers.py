"""Test run of the writers + fact-checker on real job ads. Sends nothing.
DeepSeek writes the CV summaries, Gemini writes the letters, Gemini fact-checks both.

  python test_writers.py            -> 10 recent ads with enough text, CV summary + letter for each
  python test_writers.py --n 5      -> fewer ads

It does not touch the tracker, the database, cv\\tailored or any saved letters. Everything is
written to reports\\writer_test_<date>.txt (easy to read) and .json (full detail).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime

from agent import config
from agent.checker import Checker
from agent.cv_picker import CvPicker
from agent.cv_tailor import CvTailor
from agent.db import JobDB
from agent.deepseek import DeepSeekClient
from agent.emailer import clean_title, company_name
from agent.writer import LetterWriter


def pick_ads(db: JobDB, picker: CvPicker, n: int):
    """Recent ads with real text, spread over the CV types."""
    rows = db.conn.execute("SELECT key, data, last_seen FROM jobs ORDER BY last_seen DESC").fetchall()
    by_kind: dict[str, list] = {}
    for r in rows:
        job = JobDB.job_of(r)
        if job.description_source == "title only" or len(job.description or "") < 700 \
                or "intern" not in (job.title or "").lower():
            continue
        choice = picker.choose(job)
        if choice.blocked:
            continue
        by_kind.setdefault(choice.kind, []).append((job, choice.kind))
    out = []
    while len(out) < n and any(by_kind.values()):
        for kind in list(by_kind):
            if by_kind[kind] and len(out) < n:
                out.append(by_kind[kind].pop(0))
    return out


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--letters-only", action="store_true", help="skip the CVs")
    ap.add_argument("--workers", type=int, default=3, help="ads tested at the same time")
    args = ap.parse_args()
    config.ensure_dirs()
    config.load_env()
    config.setup_logging("test_writers")
    settings, profile = config.load_settings(), config.load_profile()
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    txt_path = config.REPORTS_DIR / f"writer_test_{stamp}.txt"
    json_path = config.REPORTS_DIR / f"writer_test_{stamp}.json"

    ds = DeepSeekClient(settings)
    ok, why = ds.ready()
    bal_before = ds.balance() if ok else ""
    letter_model = ((settings.get("letter_writer") or {}).get("models") or ["gemini"])[0]
    cv_writer = ds.label if ok else f"none - base CV unchanged ({why})"
    print(f"CV writer: {cv_writer}" + (f" (balance {bal_before})" if bal_before else "")
          + f" | letter writer: Gemini {letter_model} | checker: Gemini")


    # record every writer call and every checker verdict
    import threading
    local = threading.local()

    def ev() -> list:
        if not hasattr(local, "events"):
            local.events = []
        return local.events
    orig_ds_call, orig_check = DeepSeekClient.call, Checker.check

    def ds_call(self, *a, **k):
        t = time.time()
        try:
            out = orig_ds_call(self, *a, **k)
            ev().append({"what": "deepseek", "ok": True, "secs": round(time.time() - t, 1)})
            return out
        except Exception as e:
            ev().append({"what": "deepseek", "ok": False, "secs": round(time.time() - t, 1), "error": str(e)[:200]})
            raise

    def check(self, text, *a, **k):
        t = time.time()
        v = orig_check(self, text, *a, **k)
        ev().append({"what": "checker", "ok": v.ok, "checked": v.checked, "secs": round(time.time() - t, 1),
                       "problems": v.problems, "note": v.note, "text": text})
        return v

    DeepSeekClient.call, Checker.check = ds_call, check

    db = JobDB()
    picker = CvPicker(profile)
    ads = pick_ads(db, picker, args.n)
    if not ads:
        print("No saved job ads with enough text yet - run run_search.bat first, then try this again.")
        db.close()
        return 0
    results = [None] * len(ads)
    print(f"Testing {len(ads)} ads (CV summary + letter each), {args.workers} at a time. "
          "About 2-5 minutes per ad.\n")
    lock = threading.Lock()

    def run_one(idx, job, kind):
        tailor, writer = CvTailor(settings, profile), LetterWriter(settings, profile)   # own clients per thread
        item = {"key": job.key, "title": clean_title(job.title), "company": job.company, "kind": kind,
                "url": job.url}
        lines = [f"[{idx + 1}/{len(ads)}] {clean_title(job.title)} | {job.company} ({kind} CV)"]
        if not args.letters_only:
            ev().clear()
            t = time.time()
            try:
                res = tailor.tailor(job, kind)
                item["cv"] = {"secs": round(time.time() - t, 1), "model": res.model, "source": res.source,
                              "summary_changed": res.summary_after != res.summary_before,
                              "summary_before": res.summary_before, "summary_after": res.summary_after,
                              "check_note": res.check_note, "note": res.note, "missing": res.missing,
                              "priorities": res.priorities, "events": list(ev())}
                lines.append(f"    CV:     {'new summary' if item['cv']['summary_changed'] else 'kept original'}"
                             f" | {res.model} | {item['cv']['secs']}s | {res.check_note or res.note[:160]}")
            except Exception as e:
                item["cv"] = {"error": str(e)[:300], "events": list(ev())}
                lines.append(f"    CV:     ERROR {e}")
        else:
            item["cv"] = {"skipped": True}
        ev().clear()
        t = time.time()
        try:
            lt = writer.write(job, company_name(job), clean_title(job.title))
            item["letter"] = {"secs": round(time.time() - t, 1), "source": lt.source, "model": lt.model,
                              "note": lt.note, "text": lt.paragraphs, "events": list(ev())}
            lines.append(f"    Letter: {lt.source} | {item['letter']['secs']}s | {lt.note[:160]}")
        except Exception as e:
            item["letter"] = {"error": str(e)[:300], "events": list(ev())}
            lines.append(f"    Letter: ERROR {e}")
        with lock:
            results[idx] = item
            print("\n".join(lines))
            json_path.write_text(json.dumps([r for r in results if r], indent=1, ensure_ascii=False), encoding="utf-8")

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for f in [pool.submit(run_one, i, job, kind) for i, (job, kind) in enumerate(ads)]:
            f.result()
    results = [r for r in results if r]

    bal_after = ds.balance() if ds.api_key else ""
    # ---------- readable report ----------
    def count(kind, pred):
        return sum(1 for r in results if pred(r.get(kind, {})))
    rejections = [(r, k, e) for r in results for k in ("cv", "letter")
                  for e in r.get(k, {}).get("events", []) if e["what"] == "checker" and e.get("checked") and not e["ok"]]
    lines = [f"Writer + fact-checker test {stamp}",
             f"CV writer: {cv_writer} | letter writer: Gemini {letter_model} | "
             f"checker: {settings.get('checker', {}).get('models', ['?'])[0]}",
             f"DeepSeek balance before: {bal_before or '?'}  after: {bal_after or '?'}", "",
             f"CV summaries rewritten and passed: {count('cv', lambda c: c.get('summary_changed'))}/{len(results)}",
             f"Letters tailored and passed:       {count('letter', lambda l: l.get('source') == 'tailored')}/{len(results)}",
             f"Checker rejections (then rewritten or fallen back): {len(rejections)}", ""]
    if rejections:
        lines.append("WHAT THE CHECKER CAUGHT")
        for r, k, e in rejections:
            lines.append(f"- {r['company']} ({k}): " + "; ".join(e["problems"][:3]))
        lines.append("")
    for r in results:
        lines += ["=" * 90, f"{r['title']} | {r['company']} | {r['kind']} CV", r.get("url", "")]
        c, l = r.get("cv", {}), r.get("letter", {})
        lines += ["", f"CV ({c.get('secs', '?')}s, {c.get('model', '')}): {c.get('check_note') or c.get('note') or c.get('error', '')}"]
        if c.get("summary_changed"):
            lines += [f"  BEFORE: {c['summary_before']}", f"  AFTER:  {c['summary_after']}"]
        if c.get("missing"):
            lines.append(f"  Not on your CV: {', '.join(c['missing'])}")
        lines += ["", f"LETTER ({l.get('secs', '?')}s): {l.get('note') or l.get('error', '')}"]
        if l.get("text"):
            lines += ["  " + p for p in l["text"].split("\n")]
        lines.append("")
    txt_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nDone. Report: {txt_path}")
    db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
