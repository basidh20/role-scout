"""DeepSeek API client - writes the tailored CVs (new order + Summary) and nothing else.

Cover letters are never written by DeepSeek: Gemini writes and checks those (agent/writer.py).
Uses DeepSeek's OpenAI-style chat endpoint with JSON output. Needs DEEPSEEK_API_KEY in .env.
DeepSeek is prepaid: when the balance runs out the API answers 402 and nothing more is charged.
When DeepSeek can't be used (no key, key rejected, balance empty), CVs are NOT tailored by anyone
else - the base CV is used unchanged. Gemini only ever checks what DeepSeek wrote.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time

import requests

log = logging.getLogger("deepseek")

API_URL = "https://api.deepseek.com/chat/completions"
BALANCE_URL = "https://api.deepseek.com/user/balance"


class DeepSeekStopped(RuntimeError):
    """Key rejected or balance empty - don't try DeepSeek again in this run."""


class DeepSeekClient:
    def __init__(self, settings: dict):
        # settings.yaml -> cv_writer: (older copies call it creator:)
        cfg = settings.get("cv_writer") or settings.get("creator") or {}
        self.provider = str(cfg.get("provider", "deepseek")).lower()
        self.model = cfg.get("model", "deepseek-v4-pro")
        self.thinking = bool(cfg.get("thinking", True))
        self.effort = cfg.get("reasoning_effort", "high")
        self.timeout = int(cfg.get("timeout_seconds", 300))
        self.api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        self.stop_reason = ""
        if self.provider != "deepseek":
            self.stop_reason = f"cv_writer provider is '{self.provider}' in settings.yaml (DeepSeek turned off)"
        elif not self.api_key:
            self.stop_reason = "DEEPSEEK_API_KEY is missing in the .env file"
        self.session = requests.Session()
        self._json_mode = True          # turned off if the API refuses response_format with thinking on

    @property
    def label(self) -> str:
        return f"DeepSeek {self.model}"

    def ready(self) -> tuple[bool, str]:
        return (not self.stop_reason), self.stop_reason

    def balance(self) -> str:
        """Human-readable balance, or '' if it can't be read (never raises)."""
        if not self.api_key:
            return ""
        try:
            r = self.session.get(BALANCE_URL, headers={"Authorization": f"Bearer {self.api_key}"}, timeout=15)
            if r.status_code != 200:
                return ""
            data = r.json()
            infos = data.get("balance_infos") or []
            parts = [f"{i.get('total_balance')} {i.get('currency')}" for i in infos if i.get("total_balance")]
            text = ", ".join(parts)
            if not data.get("is_available", True):
                text += " (not enough for API calls - top up at platform.deepseek.com)"
            return text
        except Exception:
            return ""

    @staticmethod
    def _parse(content: str) -> dict:
        raw = (content or "").strip()
        if not raw:
            raise ValueError("empty answer")
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            m = re.search(r"\{.*\}", raw, re.S)
            if not m:
                raise ValueError("answer was not JSON")
            obj = json.loads(m.group(0))
        if not isinstance(obj, dict):
            raise ValueError("answer was not a JSON object")
        return obj

    def call(self, prompt: str, system: str, example_json: str, max_tokens: int = 16000) -> dict:
        """One JSON answer. Raises DeepSeekStopped (don't retry this run), RuntimeError (temporary)
        or ValueError (answer unusable)."""
        if self.stop_reason:
            raise DeepSeekStopped(self.stop_reason)
        sys_text = (f"{system}\n\nReturn ONLY one json object, exactly in this format:\n{example_json}")
        last = "no answer"
        for attempt in range(3):
            body = {
                "model": self.model,
                "messages": [{"role": "system", "content": sys_text}, {"role": "user", "content": prompt}],
                "max_tokens": max_tokens,
                "stream": False,
                "thinking": {"type": "enabled" if self.thinking else "disabled"},
            }
            if self.thinking:
                body["reasoning_effort"] = self.effort
            if self._json_mode:
                body["response_format"] = {"type": "json_object"}
            try:
                r = self.session.post(API_URL, json=body, timeout=self.timeout,
                                      headers={"Authorization": f"Bearer {self.api_key}"})
            except requests.Timeout:
                raise RuntimeError(f"{self.label} did not answer within {self.timeout}s")
            except requests.RequestException as e:
                last = f"network error ({type(e).__name__})"
                time.sleep(5 * (attempt + 1))
                continue
            msg = ""
            try:
                msg = ((r.json().get("error") or {}).get("message") or "")[:200]
            except ValueError:
                pass
            if r.status_code == 200:
                choice = (r.json().get("choices") or [{}])[0]
                content = (choice.get("message") or {}).get("content", "")
                try:
                    return self._parse(content)
                except ValueError as e:
                    last = f"{e} (finish: {choice.get('finish_reason', '')})"
                    if choice.get("finish_reason") == "length":
                        max_tokens = min(max_tokens * 2, 64000)
                    continue                                   # JSON mode can return blank content: ask again
            if r.status_code in (401, 403):
                self.stop_reason = f"DeepSeek rejected the API key ({r.status_code}: {msg})"
                raise DeepSeekStopped(self.stop_reason)
            if r.status_code == 402:
                self.stop_reason = "DeepSeek balance is empty - top up at platform.deepseek.com"
                raise DeepSeekStopped(self.stop_reason)
            if r.status_code in (400, 422) and self._json_mode and re.search(r"response_format|json", msg, re.I):
                self._json_mode = False                        # ask for JSON in the prompt only
                last = f"JSON mode refused ({msg})"
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                last = f"{self.label} busy ({r.status_code})"
                time.sleep(min(60, 10 * (attempt + 1)))
                continue
            raise RuntimeError(f"{self.label} error {r.status_code}: {msg}")
        if last.startswith(("empty", "answer was")) or "finish" in last:
            raise ValueError(last)
        raise RuntimeError(last)
