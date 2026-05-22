from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import pyautogui

from app.core.entities import PointerTarget, WindowRect, WindowTarget


@dataclass(frozen=True)
class WindowSnapshot:
    target: WindowTarget
    rect: WindowRect

    def label(self) -> str:
        return f"{self.target.label()} | {self.rect.label()}"


class WindowService:
    def __init__(self, logger: logging.Logger) -> None:
        self.logger = logger

    def list_windows(self) -> list[WindowSnapshot]:
        try:
            import win32gui
            import win32process
        except Exception as exc:
            self.logger.warning("win32gui unavailable: %s", exc)
            return self._list_windows_pygetwindow()

        snapshots: list[WindowSnapshot] = []

        def callback(hwnd: int, _extra: object) -> None:
            try:
                if not win32gui.IsWindowVisible(hwnd):
                    return
                title = win32gui.GetWindowText(hwnd).strip()
                if not title:
                    return
                left, top, right, bottom = win32gui.GetWindowRect(hwnd)
                rect = WindowRect(left=left, top=top, right=right, bottom=bottom)
                if not rect.is_valid:
                    return
                _, process_id = win32process.GetWindowThreadProcessId(hwnd)
                target = WindowTarget(
                    hwnd=hwnd,
                    title=title,
                    class_name=win32gui.GetClassName(hwnd),
                    process_id=int(process_id),
                )
                snapshots.append(WindowSnapshot(target=target, rect=rect))
            except Exception:
                return

        win32gui.EnumWindows(callback, None)
        snapshots.sort(key=lambda item: item.target.title.lower())
        return snapshots

    def get_foreground_window(self) -> WindowSnapshot | None:
        try:
            import win32gui
            import win32process

            hwnd = win32gui.GetForegroundWindow()
            if not hwnd:
                return None
            title = win32gui.GetWindowText(hwnd).strip()
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            _, process_id = win32process.GetWindowThreadProcessId(hwnd)
            return WindowSnapshot(
                target=WindowTarget(
                    hwnd=hwnd,
                    title=title,
                    class_name=win32gui.GetClassName(hwnd),
                    process_id=int(process_id),
                ),
                rect=WindowRect(left=left, top=top, right=right, bottom=bottom),
            )
        except Exception:
            self.logger.exception("Failed to get foreground window")
            return None

    def get_window_from_point(self, x: int, y: int) -> WindowSnapshot | None:
        try:
            import win32con
            import win32gui
            import win32process

            hwnd = win32gui.WindowFromPoint((int(x), int(y)))
            if not hwnd:
                return None
            hwnd = win32gui.GetAncestor(hwnd, win32con.GA_ROOT)
            title = win32gui.GetWindowText(hwnd).strip()
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            _, process_id = win32process.GetWindowThreadProcessId(hwnd)
            return WindowSnapshot(
                target=WindowTarget(
                    hwnd=hwnd,
                    title=title,
                    class_name=win32gui.GetClassName(hwnd),
                    process_id=int(process_id),
                ),
                rect=WindowRect(left=left, top=top, right=right, bottom=bottom),
            )
        except Exception:
            self.logger.exception("Failed to get window from point")
            return None

    def resolve_window(self, target: WindowTarget) -> WindowSnapshot | None:
        if not target.is_configured:
            return None

        snapshots = self.list_windows()
        if target.hwnd:
            for snapshot in snapshots:
                if snapshot.target.hwnd == target.hwnd:
                    return snapshot

        title = target.title.strip().lower()
        if title:
            for snapshot in snapshots:
                if snapshot.target.title.strip().lower() == title:
                    return snapshot
            for snapshot in snapshots:
                if title in snapshot.target.title.strip().lower():
                    return snapshot

        return None

    def focus_window(self, target: WindowTarget) -> WindowSnapshot:
        snapshot = self.resolve_window(target)
        if snapshot is None:
            raise RuntimeError(f"Target window not found: {target.label()}")

        try:
            import win32con
            import win32gui

            hwnd = snapshot.target.hwnd
            if hwnd is not None:
                if win32gui.IsIconic(hwnd):
                    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                    time.sleep(0.15)
                win32gui.SetForegroundWindow(hwnd)
                time.sleep(0.08)
        except Exception as exc:
            self.logger.warning("Failed to focus via win32gui: %s", exc)
            self._focus_window_pygetwindow(snapshot.target.title)

        refreshed = self.resolve_window(snapshot.target)
        return refreshed or snapshot

    def capture_pointer_target(self, name: str, window: WindowTarget) -> PointerTarget:
        snapshot = self.resolve_window(window)
        if snapshot is None:
            raise RuntimeError("Target window is not available")

        position = pyautogui.position()
        rect = snapshot.rect
        if not self.is_point_inside_rect(position.x, position.y, rect):
            raise ValueError("Pointer is outside the selected target window")

        metadata = self.inspect_element_at(position.x, position.y)
        relative_x = (position.x - rect.left) / max(1, rect.width)
        relative_y = (position.y - rect.top) / max(1, rect.height)

        return PointerTarget(
            name=name,
            relative_x=relative_x,
            relative_y=relative_y,
            window_width=rect.width,
            window_height=rect.height,
            element_name=metadata.get("element_name", ""),
            control_type=metadata.get("control_type", ""),
            automation_id=metadata.get("automation_id", ""),
            class_name=metadata.get("class_name", ""),
        )

    def target_to_screen_point(self, window: WindowTarget, target: PointerTarget) -> tuple[int, int, WindowSnapshot]:
        if not target.is_configured:
            raise ValueError(f"{target.name} target is not configured")
        snapshot = self.focus_window(window)
        rect = snapshot.rect
        x = rect.left + int(round(float(target.relative_x) * rect.width))
        y = rect.top + int(round(float(target.relative_y) * rect.height))
        return x, y, snapshot

    def target_to_screen_point_without_focus(
        self,
        window: WindowTarget,
        target: PointerTarget,
    ) -> tuple[int, int, WindowSnapshot] | None:
        if not target.is_configured:
            return None
        snapshot = self.resolve_window(window)
        if snapshot is None:
            return None
        rect = snapshot.rect
        x = rect.left + int(round(float(target.relative_x) * rect.width))
        y = rect.top + int(round(float(target.relative_y) * rect.height))
        return x, y, snapshot

    def click_target(self, window: WindowTarget, target: PointerTarget, duration: float = 0.05) -> None:
        x, y, _snapshot = self.target_to_screen_point(window, target)
        try:
            from pywinauto import Desktop

            element = Desktop(backend="uia").from_point(x, y)
            element.click_input()
        except Exception as exc:
            self.logger.debug("UIA click fallback to pyautogui for %s: %s", target.name, exc)
            pyautogui.click(x, y, duration=max(0.0, duration))

    def inspect_element_at(self, x: int, y: int) -> dict[str, str]:
        try:
            from pywinauto import Desktop

            element = Desktop(backend="uia").from_point(x, y)
            info = element.element_info
            return {
                "element_name": str(info.name or ""),
                "control_type": str(info.control_type or ""),
                "automation_id": str(info.automation_id or ""),
                "class_name": str(info.class_name or ""),
            }
        except Exception:
            return {}

    @staticmethod
    def is_point_inside_rect(x: int, y: int, rect: WindowRect) -> bool:
        return rect.left <= x <= rect.right and rect.top <= y <= rect.bottom

    def _list_windows_pygetwindow(self) -> list[WindowSnapshot]:
        try:
            import pygetwindow as gw
        except Exception:
            return []

        snapshots: list[WindowSnapshot] = []
        for window in gw.getAllWindows():
            if not window.title or window.width <= 0 or window.height <= 0:
                continue
            snapshots.append(
                WindowSnapshot(
                    target=WindowTarget(title=window.title),
                    rect=WindowRect(
                        left=int(window.left),
                        top=int(window.top),
                        right=int(window.left + window.width),
                        bottom=int(window.top + window.height),
                    ),
                )
            )
        snapshots.sort(key=lambda item: item.target.title.lower())
        return snapshots

    def _focus_window_pygetwindow(self, title: str) -> None:
        try:
            import pygetwindow as gw

            windows = gw.getWindowsWithTitle(title)
            if windows:
                windows[0].activate()
                time.sleep(0.08)
        except Exception:
            self.logger.exception("pygetwindow focus fallback failed")
