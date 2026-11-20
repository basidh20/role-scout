"""Turns a structured CV (config/cv_master/<type>.yaml, or a tailored copy of it) into a one-page PDF.

The layout copies the original CV PDFs exactly (same fonts, sizes, spacing, A4). It is drawn as HTML
and printed to PDF by Microsoft Edge through Playwright - the same browser the job search already uses.
"""
from __future__ import annotations

import copy
import html
import re
from pathlib import Path

import yaml

from .config import CONFIG_DIR

MASTER_DIR = CONFIG_DIR / "cv_master"

CSS = """
@page { size: A4; margin: 40px 57px 28px 58px; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body { font-family: Arial, "Liberation Sans", Helvetica, sans-serif; color: #000; font-size: 10px; line-height: 1.4; }
a { color: #000; text-decoration: underline; }
h1 { font-size: 20px; margin: 0; line-height: 1.2; }
.headline { font-size: 11px; font-weight: bold; margin: 0 0 2px; }
.contact { font-size: 9.5px; margin: 0; }
h2 { font-size: 10.5px; letter-spacing: 0.06em; margin: 7px 0 3px; padding-bottom: 2px; border-bottom: 1px solid #C9D0DB;
     line-height: 1.3; }
p { margin: 0; }
.summary p { line-height: 1.35; }
.row { line-height: 1.3; display: flex; justify-content: space-between; align-items: baseline; gap: 12px; }
.row .t { font-weight: bold; font-size: 10.5px; }
.row .d { font-size: 9.5px; white-space: nowrap; }
.sub { font-size: 9.5px; margin-bottom: 2px; }
.item { margin-bottom: 4px; }
.item:last-child { margin-bottom: 0; }
ul { margin: 0; padding-left: 14px; }
.row + ul { margin-top: 2px; }
li { margin: 0 0 1px; }
.skills p { margin: 0 0 1px; }
.cert { display: flex; justify-content: space-between; align-items: baseline; }
.cert .t { font-weight: bold; font-size: 10.5px; }
.cert .d { font-size: 9.5px; }
.refs { display: flex; }
.refs div { width: 50%; }
"""

e = html.escape


def load_master(kind: str) -> dict:
    path = MASTER_DIR / f"{kind}.yaml"
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def master_text(kind: str) -> str:
    return (MASTER_DIR / f"{kind}.yaml").read_text(encoding="utf-8")


def _linkify(text: str) -> str:
    out = e(text)
    for m in set(re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", text)):
        out = out.replace(e(m), f'<a href="mailto:{e(m)}">{e(m)}</a>')
    return out


def _section(sec: dict) -> str:
    t = sec["type"]
    parts = [f"<h2>{e(sec['title'])}</h2>"]
    if t in ("summary", "text"):
        parts.append(f"<p>{e(sec['text'])}</p>")
    elif t == "skills":
        parts.append('<div class="skills">' + "".join(
            f"<p><b>{e(g['name'])}:</b> {e(', '.join(g['items']))}</p>" for g in sec["groups"]) + "</div>")
    elif t == "education":
        for it in sec["items"]:
            lines = "".join(
                f"<p><b>{e(l['label'])}:</b> {e(l['text'])}</p>" if l.get("label") else f"<p>{e(l['text'])}</p>"
                for l in it.get("lines", []))
            parts.append(f'<div class="item"><div class="row"><span class="t">{e(it["title"])}</span>'
                         f'<span class="d">{e(it.get("date", ""))}</span></div>{lines}</div>')
    elif t in ("projects", "entries"):
        for it in sec["items"]:
            sub = ""
            if it.get("context") or it.get("tech"):
                tech = f' | <b>Tech:</b> {e(", ".join(it["tech"]))}' if it.get("tech") else ""
                sub = f'<div class="sub">{e(it.get("context", ""))}{tech}</div>'
            bullets = "".join(f"<li>{e(b)}</li>" for b in it.get("bullets", []))
            parts.append(f'<div class="item"><div class="row"><span class="t">{e(it["title"])}</span>'
                         f'<span class="d">{e(it.get("date", ""))}</span></div>{sub}'
                         + (f"<ul>{bullets}</ul>" if bullets else "") + "</div>")
    elif t == "certs":
        for it in sec["items"]:
            parts.append(f'<div class="cert"><span class="t">{e(it["title"])}</span><span class="d">{e(it.get("date", ""))}</span></div>')
    elif t == "references":
        cols = []
        for person in sec["people"]:
            lines = "".join((f"<b>{e(l)}</b>" if i == 0 else _linkify(l)) + "<br>" for i, l in enumerate(person))
            cols.append(f"<div>{lines}</div>")
        parts.append(f'<div class="refs">{"".join(cols)}</div>')
    return f'<section class="{t}">' + "".join(parts) + "</section>"


def to_html(cv: dict) -> str:
    contact = " | ".join(
        (f'<a href="{e(c["url"])}">{e(c["text"])}</a>' if c.get("url") else e(c["text"]))
        for c in cv.get("contact", []))
    body = (f"<h1>{e(cv['name'])}</h1><div class=\"headline\">{e(cv.get('headline', ''))}</div>"
            f'<p class="contact">{contact}</p>' + "".join(_section(s) for s in cv["sections"]))
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{e(cv["name"])} - CV</title>'
            f"<style>{CSS}</style></head><body>{body}</body></html>")


def page_count(pdf_bytes: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page(?![s\w])", pdf_bytes))


class PdfPrinter:
    """Keeps one browser open while many CVs are printed."""

    def __init__(self, channel: str | None = "msedge"):
        self.channel = channel
        self._pw = self._browser = None

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        kw = {"headless": True}
        if self.channel:
            kw["channel"] = self.channel
        self._browser = self._pw.chromium.launch(**kw)
        return self

    def __exit__(self, *exc):
        try:
            if self._browser:
                self._browser.close()
        finally:
            if self._pw:
                self._pw.stop()

    def print(self, page_html: str, out: Path) -> int:
        """Writes the PDF and returns its number of pages."""
        page = self._browser.new_page()
        try:
            page.set_content(page_html, wait_until="load")
            pdf = page.pdf(format="A4", print_background=True, prefer_css_page_size=True)
        finally:
            page.close()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(pdf)
        return page_count(pdf)


def deep(cv: dict) -> dict:
    return copy.deepcopy(cv)
