from __future__ import annotations

import logging
import random
import threading
import time

import pyautogui

from app.core.entities import AutomationCallbacks, AutomationSettings, AutomationStats, PointerTarget
from app.database.db_manager import DatabaseManager
from app.services.clipboard_service import ClipboardError, ClipboardService
from app.services.window_service import WindowService
from app.utils.hash_utils import content_hash, normalize_text_content


class AutomationWorker:
    def __init__(
        self,
        settings: AutomationSettings,
        database: DatabaseManager,
        clipboard: ClipboardService,
        window_service: WindowService,
        callbacks: AutomationCallbacks,
        logger: logging.Logger,
    ) -> None:
        self.settings = settings
        self.database = database
        self.clipboard = clipboard
        self.window_service = window_service
        self.callbacks = callbacks
        self.logger = logger
        self.stats = AutomationStats()
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_text_hash = ""
        self._unchanged_count = 0
        self._state = "idle"

    def start(self) -> None:
        if self.is_alive:
            return
        self._stop_event.clear()
        self._pause_event.clear()
        self._thread = threading.Thread(target=self._run, name="PointerAutomationWorker", daemon=True)
        self._thread.start()

    def pause(self) -> None:
        if self.is_alive and not self._pause_event.is_set():
            self._pause_event.set()
            self._set_state("paused")
            self._set_message("Paused")

    def resume(self) -> None:
        if self.is_alive and self._pause_event.is_set():
            self._pause_event.clear()
            self._set_state("running")
            self._set_message("Running")

    def toggle_pause(self) -> None:
        if self._pause_event.is_set():
            self.resume()
        else:
            self.pause()

    def stop(self, reason: str = "Stopped by user") -> None:
        self.stats.stop_reason = reason
        self._stop_event.set()
        self._pause_event.clear()
        self._set_message(reason)

    def join(self, timeout: float | None = None) -> None:
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    @property
    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def state(self) -> str:
        return self._state

    def _run(self) -> None:
        pyautogui.FAILSAFE = True
        self._set_state("starting")

        try:
            self._validate_targets()
            self._set_message(f"Starting in {self.settings.start_delay:.1f}s")
            if not self._sleep_interruptible(self.settings.start_delay):
                self._finish_stopped()
                return

            snapshot = self.window_service.focus_window(self.settings.window)
            self.stats.target_status = f"Window ready: {snapshot.label()}"
            self.callbacks.on_stats(self.stats)
            self._set_state("running")
            self.logger.info(
                "Pointer automation started. Window=%s COPY=%s NEXT=%s",
                snapshot.label(),
                self.settings.copy_target.label(),
                self.settings.next_target.label(),
            )

            while not self._stop_event.is_set():
                self._wait_if_paused()
                if self._stop_event.is_set():
                    break

                if self._limit_reached():
                    self.stop("Limit data reached")
                    break

                text = self._copy_from_target()
                if self._stop_event.is_set():
                    break

                if text:
                    self._save_text(text)
                    self.stats.cycles += 1
                    self.callbacks.on_stats(self.stats)

                    if self._limit_reached():
                        self.stop("Limit data reached")
                        break
                else:
                    self.stats.empty_clipboard += 1
                    self.callbacks.on_stats(self.stats)
                    if self._unchanged_count >= max(1, self.settings.no_change_limit):
                        self.stop("Clipboard did not change repeatedly")
                        break

                if not self._click_next():
                    self.stop("NEXT target failed")
                    break

                delay = self._natural_delay(self.settings.delay_after_next)
                if not self._sleep_interruptible(delay):
                    break

            self._finish_stopped()
        except pyautogui.FailSafeException:
            self.stats.errors += 1
            self.logger.warning("PyAutoGUI fail-safe triggered")
            self.stop("Stopped by PyAutoGUI fail-safe")
            self._finish_stopped()
        except Exception as exc:
            self.stats.errors += 1
            self.stats.stop_reason = str(exc)
            self.logger.exception("Automation worker crashed")
            self._set_state("error")
            self._set_message("Automation error")
        finally:
            self.callbacks.on_stats(self.stats)

    def _validate_targets(self) -> None:
        if not self.settings.window.is_configured:
            raise ValueError("Target window is not configured")
        if not self.settings.copy_target.is_configured:
            raise ValueError("COPY target is not configured")
        if not self.settings.next_target.is_configured:
            raise ValueError("NEXT target is not configured")

    def _copy_from_target(self) -> str:
        attempts = max(1, self.settings.max_retries + 1)

        for attempt in range(1, attempts + 1):
            if self._stop_event.is_set():
                return ""

            try:
                previous_text = self.clipboard.read_text()
                self._click_target(self.settings.copy_target)
                self.logger.info("COPY clicked: %s", self.settings.copy_target.label())

                if not self._sleep_interruptible(self.settings.delay_after_copy):
                    return ""

                raw_text = self.clipboard.wait_for_change(previous_text, self.settings.clipboard_timeout)
                text = normalize_text_content(raw_text or self.clipboard.read_text())

                if not text:
                    self._unchanged_count += 1
                    self._register_retry(attempt, attempts, "clipboard empty")
                    continue

                text_hash = content_hash(text)
                if self._last_text_hash and text_hash == self._last_text_hash:
                    self._unchanged_count += 1
                    self._register_retry(attempt, attempts, "same text as previous page")
                    continue

                if normalize_text_content(previous_text) == text and self._last_text_hash:
                    self._unchanged_count += 1
                    self._register_retry(attempt, attempts, "clipboard did not change")
                    continue

                self._last_text_hash = text_hash
                self._unchanged_count = 0
                self.stats.clipboard_preview = self._preview(text)
                self.logger.info("Clipboard updated: %s chars", len(text))
                self._set_message("Clipboard updated")
                return text
            except ClipboardError as exc:
                self._unchanged_count += 1
                self.stats.errors += 1
                self.logger.warning("Clipboard failed: %s", exc)
                self._register_retry(attempt, attempts, "clipboard failed")
            except pyautogui.FailSafeException:
                raise
            except Exception as exc:
                self._unchanged_count += 1
                self.stats.errors += 1
                self.logger.warning("COPY target attempt failed: %s", exc)
                self._register_retry(attempt, attempts, "copy target failed")

        self.logger.warning("COPY failed after %s attempts", attempts)
        return ""

    def _save_text(self, text: str) -> None:
        try:
            record, inserted = self.database.insert_text(self.settings.source, text)
            if inserted and record is not None:
                self.stats.saved += 1
                self.callbacks.on_record_saved(record)
                self.logger.info("Saved record #%s", record.id)
                self._set_message(f"Saved record #{record.id}")
            else:
                self.stats.duplicates_skipped += 1
                self.logger.info("Duplicate skipped")
                self._set_message("Duplicate skipped")
            self.callbacks.on_stats(self.stats)
        except Exception:
            self.stats.errors += 1
            self.logger.exception("Failed to save copied text")
            self._set_message("Save failed")
            if not self.settings.auto_resume_on_error:
                self.stop("Save failed")

    def _click_next(self) -> bool:
        attempts = max(1, self.settings.max_retries + 1)

        for attempt in range(1, attempts + 1):
            if self._stop_event.is_set():
                return False

            try:
                self._click_target(self.settings.next_target)
                self.stats.next_clicked += 1
                self.logger.info("NEXT clicked: %s", self.settings.next_target.label())
                self._set_message("NEXT clicked")
                self.callbacks.on_stats(self.stats)
                return True
            except pyautogui.FailSafeException:
                raise
            except Exception as exc:
                self.stats.errors += 1
                self.logger.warning("NEXT target attempt %s failed: %s", attempt, exc)
                self._register_retry(attempt, attempts, "next target failed")

        return False

    def _click_target(self, target: PointerTarget) -> None:
        self.window_service.click_target(
            self.settings.window,
            target,
            duration=max(0.0, self.settings.click_duration),
        )
        point_x, point_y, snapshot = self.window_service.target_to_screen_point(self.settings.window, target)
        self.stats.target_status = f"{target.name} at {point_x},{point_y} in {snapshot.target.label()}"
        self.callbacks.on_stats(self.stats)

    def _register_retry(self, attempt: int, attempts: int, reason: str) -> None:
        self.stats.retries += 1
        self.logger.warning("Retry %s/%s: %s", attempt, attempts, reason)
        self._set_message(f"Retry: {reason}")
        self.callbacks.on_stats(self.stats)
        if attempt < attempts:
            self._sleep_interruptible(self.settings.retry_delay)

    def _wait_if_paused(self) -> None:
        while self._pause_event.is_set() and not self._stop_event.is_set():
            self._sleep_interruptible(0.15)

    def _limit_reached(self) -> bool:
        return self.settings.max_items > 0 and self.stats.cycles >= self.settings.max_items

    def _finish_stopped(self) -> None:
        if not self.stats.stop_reason:
            self.stats.stop_reason = "Stopped"
        self._set_state("stopped")
        self._set_message(self.stats.stop_reason)
        self.logger.info("Automation stopped: %s", self.stats.stop_reason)

    def _natural_delay(self, base_delay: float) -> float:
        low = max(0.0, self.settings.random_delay_min)
        high = max(low, self.settings.random_delay_max)
        return max(0.0, base_delay + random.uniform(low, high))

    def _sleep_interruptible(self, seconds: float) -> bool:
        deadline = time.monotonic() + max(0.0, seconds)
        while time.monotonic() < deadline:
            if self._stop_event.is_set():
                return False
            time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))
        return not self._stop_event.is_set()

    def _set_state(self, state: str) -> None:
        self._state = state
        self.callbacks.on_state(state)
        self.logger.info("Automation state: %s", state)

    def _set_message(self, message: str) -> None:
        self.stats.last_message = message
        self.callbacks.on_stats(self.stats)

    @staticmethod
    def _preview(text: str, limit: int = 400) -> str:
        compact = " ".join(text.split())
        if len(compact) <= limit:
            return compact
        return compact[: limit - 3] + "..."
