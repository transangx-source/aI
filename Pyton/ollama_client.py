"""Gọi AI: Ollama local (mặc định) hoặc Gemini (BACKEND=gemini).

Mọi lỗi mạng / JSON hỏng đều trả về None để vòng lặp bỏ qua nhịp, không crash.
"""
import base64
import json
import logging
import os
import re
from typing import Optional, Tuple

import requests
from pydantic import ValidationError

from gamepad import Action, action_json_schema
from prompts import SYSTEM_PROMPT

log = logging.getLogger("ai")

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5vl:3b")
OLLAMA_TIMEOUT = float(os.getenv("OLLAMA_TIMEOUT", "90"))
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
GEMINI_TIMEOUT = float(os.getenv("GEMINI_TIMEOUT", "60"))


def parse_action(raw: str) -> Optional[Action]:
    """Chuỗi trả về của model -> Action. None nếu không parse được."""
    if not raw:
        return None
    text = raw.strip()
    # bỏ rào ```json ... ``` nếu có
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    try:
        return Action.model_validate_json(text)
    except (ValidationError, ValueError):
        pass
    # thử lấy khối {...} đầu tiên
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if match:
        try:
            return Action.model_validate_json(match.group(0))
        except (ValidationError, ValueError):
            pass
    log.warning("JSON lỗi, bỏ qua nhịp. Raw: %s", raw[:300].replace("\n", " "))
    return None


class Brain:
    def __init__(self, backend: Optional[str] = None):
        self.backend = (backend or os.getenv("BACKEND", "ollama")).strip().lower()
        if self.backend not in ("ollama", "gemini"):
            raise ValueError(f"BACKEND không hợp lệ: {self.backend} (dùng ollama hoặc gemini)")
        self._schema = action_json_schema()

    # ------------------------------------------------------------ kiểm tra
    def check(self) -> Tuple[bool, str]:
        if self.backend == "gemini":
            if not os.getenv("GEMINI_API_KEY"):
                return False, "Thiếu biến môi trường GEMINI_API_KEY."
            return True, f"Gemini model {GEMINI_MODEL}"
        try:
            resp = requests.get(f"{OLLAMA_URL}/api/tags", timeout=5)
            resp.raise_for_status()
            names = [m.get("name", "") for m in resp.json().get("models", [])]
        except Exception as exc:  # noqa: BLE001
            return False, f"Không kết nối được Ollama tại {OLLAMA_URL}: {exc}"
        want = OLLAMA_MODEL if ":" in OLLAMA_MODEL else OLLAMA_MODEL + ":latest"
        if want not in names:
            return False, f"Ollama chưa có model '{OLLAMA_MODEL}'. Chạy: ollama pull {OLLAMA_MODEL}"
        return True, f"Ollama model {OLLAMA_MODEL}"

    # ------------------------------------------------------------ gọi model
    def decide(self, jpeg: bytes, user_text: str) -> Optional[Action]:
        try:
            raw = self._call_gemini(jpeg, user_text) if self.backend == "gemini" else self._call_ollama(jpeg, user_text)
        except Exception as exc:  # noqa: BLE001
            log.warning("Gọi AI lỗi (%s): %s", self.backend, exc)
            return None
        return parse_action(raw)

    def _call_ollama(self, jpeg: bytes, user_text: str) -> str:
        payload = {
            "model": OLLAMA_MODEL,
            "stream": False,
            "format": self._schema,  # JSON schema ép cấu trúc đầu ra
            "keep_alive": "10m",
            "options": {"temperature": 0.2, "num_predict": 300, "num_ctx": 4096},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": user_text,
                    "images": [base64.b64encode(jpeg).decode("ascii")],
                },
            ],
        }
        resp = requests.post(f"{OLLAMA_URL}/api/chat", json=payload, timeout=OLLAMA_TIMEOUT)
        resp.raise_for_status()
        return resp.json().get("message", {}).get("content", "")

    def _call_gemini(self, jpeg: bytes, user_text: str) -> str:
        key = os.getenv("GEMINI_API_KEY", "")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
        payload = {
            "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(jpeg).decode("ascii")}},
                        {"text": user_text},
                    ],
                }
            ],
            "generationConfig": {
                "temperature": 0.3,
                "responseMimeType": "application/json",
                "maxOutputTokens": 1024,
            },
        }
        resp = requests.post(url, headers={"x-goog-api-key": key}, json=payload, timeout=GEMINI_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        return "".join(p.get("text", "") for p in parts)


if __name__ == "__main__":
    # Test nhanh: python ollama_client.py  (gửi 1 ảnh trắng, xem model có trả JSON hợp lệ không)
    import io
    import time

    from PIL import Image

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    brain = Brain()
    ok, msg = brain.check()
    print(("OK: " if ok else "LỖI: ") + msg)
    if ok:
        buf = io.BytesIO()
        Image.new("RGB", (640, 360), (40, 40, 60)).save(buf, format="JPEG")
        t0 = time.time()
        act = brain.decide(buf.getvalue(), "MỤC TIÊU LỚN: thử nghiệm\n\nTrả về JSON hành động.")
        print(f"{time.time() - t0:.1f}s ->", act.model_dump() if act else "None (JSON lỗi)")
