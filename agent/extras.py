"""Optional helpers: OCR for image ads and Windows notifications."""
from __future__ import annotations

import io
import logging
from pathlib import Path

log = logging.getLogger("extras")


def make_ocr(settings: dict):
    """Returns ocr(session, image_url) -> text, or None when OCR is off/unavailable."""
    cfg = settings.get("ocr") or {}
    if not cfg.get("enabled"):
        return None
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        log.warning("OCR is enabled but pytesseract/Pillow are not installed (pip install pytesseract pillow)")
        return None
    exe = cfg.get("tesseract_path")
    if exe and Path(exe).exists():
        pytesseract.pytesseract.tesseract_cmd = exe
    elif exe:
        log.warning("Tesseract not found at %s - OCR disabled", exe)
        return None

    def ocr(session, url: str) -> str:
        try:
            r = session.get(url, timeout=40)
            r.raise_for_status()
            img = Image.open(io.BytesIO(r.content)).convert("L")
            return pytesseract.image_to_string(img)
        except Exception as e:
            log.warning("OCR failed for %s: %s", url, e)
            return ""

    return ocr


def notify(settings: dict, title: str, message: str, open_path: Path | None = None):
    if not settings.get("notify", True):
        return
    try:
        from winotify import Notification
        n = Notification(app_id="Internship Agent", title=title, msg=message, duration="long")
        if open_path:
            n.add_actions(label="Open", launch=str(open_path))
        n.show()
    except Exception as e:  # not on Windows / package missing
        log.info("Notification skipped: %s", e)
