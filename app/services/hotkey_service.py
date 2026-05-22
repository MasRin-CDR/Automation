from __future__ import annotations

import logging
from collections.abc import Callable


class HotkeyService:
    def __init__(self, logger: logging.Logger) -> None:
        self.logger = logger
        self._listener = None
        self._hotkeys: list[object] = []

    def start(
        self,
        toggle_hotkey: str,
        stop_hotkey: str,
        on_toggle: Callable[[], None],
        on_stop: Callable[[], None],
        overlay_hotkey: str | None = None,
        on_overlay_toggle: Callable[[], None] | None = None,
    ) -> bool:
        self.stop()

        try:
            from pynput import keyboard

            self._hotkeys = [
                keyboard.HotKey(
                    keyboard.HotKey.parse(self._normalize(toggle_hotkey)),
                    self._safe_callback(on_toggle),
                ),
                keyboard.HotKey(
                    keyboard.HotKey.parse(self._normalize(stop_hotkey)),
                    self._safe_callback(on_stop),
                ),
            ]
            if overlay_hotkey and on_overlay_toggle:
                self._hotkeys.append(
                    keyboard.HotKey(
                        keyboard.HotKey.parse(self._normalize(overlay_hotkey)),
                        self._safe_callback(on_overlay_toggle),
                    )
                )

            def on_press(key):
                canonical = self._listener.canonical(key)
                for hotkey in self._hotkeys:
                    hotkey.press(canonical)

            def on_release(key):
                canonical = self._listener.canonical(key)
                for hotkey in self._hotkeys:
                    hotkey.release(canonical)

            self._listener = keyboard.Listener(on_press=on_press, on_release=on_release)
            self._listener.start()
            self.logger.info(
                "Global hotkeys active: toggle=%s stop=%s overlay=%s",
                toggle_hotkey,
                stop_hotkey,
                overlay_hotkey or "-",
            )
            return True
        except Exception as exc:
            self._listener = None
            self._hotkeys = []
            self.logger.warning("Global hotkeys unavailable: %s", exc)
            return False

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                self.logger.exception("Failed to stop global hotkey listener")
        self._listener = None
        self._hotkeys = []

    @staticmethod
    def _normalize(hotkey: str) -> str:
        modifier_map = {
            "ctrl": "<ctrl>",
            "control": "<ctrl>",
            "alt": "<alt>",
            "shift": "<shift>",
            "win": "<cmd>",
            "windows": "<cmd>",
            "cmd": "<cmd>",
            "command": "<cmd>",
        }
        parts = [part.strip().lower() for part in hotkey.replace(" ", "").split("+") if part.strip()]
        return "+".join(modifier_map.get(part, part) for part in parts)

    def _safe_callback(self, callback: Callable[[], None]) -> Callable[[], None]:
        def wrapped() -> None:
            try:
                callback()
            except Exception:
                self.logger.exception("Global hotkey callback failed")

        return wrapped
