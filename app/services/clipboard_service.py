from __future__ import annotations

import logging
import time

import pyautogui
import pyperclip


class ClipboardError(RuntimeError):
    pass


class ClipboardService:
    def __init__(self, logger: logging.Logger) -> None:
        self.logger = logger

    def read_text(self) -> str:
        try:
            return pyperclip.paste() or ""
        except pyperclip.PyperclipException as exc:
            self.logger.warning("Failed to read clipboard: %s", exc)
            return ""

    def set_text(self, text: str) -> None:
        try:
            pyperclip.copy(text)
        except pyperclip.PyperclipException as exc:
            raise ClipboardError(str(exc)) from exc

    def wait_for_change(self, previous_text: str, timeout: float) -> str:
        deadline = time.monotonic() + max(0.1, timeout)
        last_text = ""

        while time.monotonic() < deadline:
            last_text = self.read_text()
            if last_text and last_text != previous_text:
                return last_text
            time.sleep(0.05)

        return last_text

    def copy_selected_text(
        self,
        select_hotkey: str,
        copy_hotkey: str,
        timeout: float,
        max_retries: int,
        retry_delay: float,
    ) -> str:
        attempts = max(1, max_retries + 1)
        last_error: Exception | None = None

        for attempt in range(1, attempts + 1):
            try:
                pyperclip.copy("")
                self._send_hotkey(select_hotkey)
                time.sleep(0.08)
                self._send_hotkey(copy_hotkey)

                text = self._wait_for_clipboard(timeout)
                if text.strip():
                    return text
                last_error = ClipboardError("Clipboard was empty")
            except Exception as exc:
                last_error = exc
                self.logger.warning("Clipboard copy attempt %s failed: %s", attempt, exc)

            if attempt < attempts:
                time.sleep(max(0.0, retry_delay))

        message = str(last_error) if last_error else "Clipboard copy failed"
        raise ClipboardError(message)

    def _send_hotkey(self, hotkey: str) -> None:
        keys = self._parse_hotkey(hotkey)
        if not keys:
            return
        pyautogui.hotkey(*keys)

    @staticmethod
    def _parse_hotkey(hotkey: str) -> list[str]:
        aliases = {
            "control": "ctrl",
            "ctl": "ctrl",
            "escape": "esc",
            "windows": "win",
            "cmd": "win",
            "command": "win",
        }
        parts = [part.strip().lower() for part in hotkey.replace(" ", "").split("+")]
        return [aliases.get(part, part) for part in parts if part]

    @staticmethod
    def _wait_for_clipboard(timeout: float) -> str:
        deadline = time.monotonic() + max(0.1, timeout)
        last_text = ""

        while time.monotonic() < deadline:
            try:
                last_text = pyperclip.paste() or ""
            except pyperclip.PyperclipException:
                last_text = ""

            if last_text.strip():
                return last_text
            time.sleep(0.1)

        return last_text
