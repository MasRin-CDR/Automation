from __future__ import annotations

import logging
from typing import Any

import pyautogui


class OcrService:
    def __init__(self, logger: logging.Logger) -> None:
        self.logger = logger
        self._ocr: Any | None = None
        self._load_error: str | None = None

    def is_available(self) -> bool:
        if self._ocr is not None:
            return True
        try:
            from paddleocr import PaddleOCR

            self._ocr = PaddleOCR(use_angle_cls=True, lang="en", show_log=False)
            return True
        except Exception as exc:
            self._load_error = str(exc)
            self.logger.warning("OCR fallback unavailable: %s", exc)
            return False

    def extract_screen_text(self) -> str:
        if not self.is_available():
            return ""

        try:
            import numpy as np

            screenshot = pyautogui.screenshot()
            result = self._ocr.ocr(np.array(screenshot), cls=True)
            return "\n".join(self._extract_text_lines(result)).strip()
        except Exception:
            self.logger.exception("OCR extraction failed")
            return ""

    @staticmethod
    def _extract_text_lines(result: Any) -> list[str]:
        lines: list[str] = []
        if not result:
            return lines

        for page in result:
            if not page:
                continue
            for line in page:
                text = OcrService._read_line_text(line)
                if text:
                    lines.append(text)
        return lines

    @staticmethod
    def _read_line_text(line: Any) -> str:
        if isinstance(line, (list, tuple)) and len(line) >= 2:
            payload = line[1]
            if isinstance(payload, (list, tuple)) and payload:
                return str(payload[0]).strip()
            if isinstance(payload, str):
                return payload.strip()
        return ""
