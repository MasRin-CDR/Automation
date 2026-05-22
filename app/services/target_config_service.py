from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from app.core.entities import PointerTarget, TargetConfig, WindowTarget


class TargetConfigService:
    def __init__(self, config_path: Path, logger: logging.Logger) -> None:
        self.config_path = config_path
        self.logger = logger

    def load(self) -> TargetConfig:
        if not self.config_path.exists():
            return self.empty()

        try:
            payload = json.loads(self.config_path.read_text(encoding="utf-8"))
            return TargetConfig(
                window=self._read_window(payload.get("window")),
                copy_target=self._read_pointer("COPY", payload.get("copy_target")),
                next_target=self._read_pointer("NEXT", payload.get("next_target")),
            )
        except Exception:
            self.logger.exception("Failed to load target config")
            return self.empty()

    def save(self, config: TargetConfig) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "window": self._window_to_dict(config.window),
            "copy_target": self._pointer_to_dict(config.copy_target),
            "next_target": self._pointer_to_dict(config.next_target),
        }
        temp_path = self.config_path.with_suffix(".tmp")
        temp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temp_path.replace(self.config_path)
        self.logger.info("Target config saved to %s", self.config_path)

    @staticmethod
    def empty() -> TargetConfig:
        return TargetConfig(
            window=WindowTarget(),
            copy_target=PointerTarget(name="COPY"),
            next_target=PointerTarget(name="NEXT"),
        )

    @staticmethod
    def _read_window(value: Any) -> WindowTarget:
        if not isinstance(value, dict):
            return WindowTarget()
        return WindowTarget(
            hwnd=TargetConfigService._optional_int(value.get("hwnd")),
            title=str(value.get("title") or ""),
            class_name=str(value.get("class_name") or ""),
            process_id=TargetConfigService._optional_int(value.get("process_id")),
        )

    @staticmethod
    def _read_pointer(name: str, value: Any) -> PointerTarget:
        if not isinstance(value, dict):
            return PointerTarget(name=name)
        return PointerTarget(
            name=name,
            relative_x=TargetConfigService._optional_float(value.get("relative_x")),
            relative_y=TargetConfigService._optional_float(value.get("relative_y")),
            window_width=int(value.get("window_width") or 0),
            window_height=int(value.get("window_height") or 0),
            element_name=str(value.get("element_name") or ""),
            control_type=str(value.get("control_type") or ""),
            automation_id=str(value.get("automation_id") or ""),
            class_name=str(value.get("class_name") or ""),
        )

    @staticmethod
    def _window_to_dict(window: WindowTarget) -> dict[str, int | str | None]:
        return {
            "hwnd": window.hwnd,
            "title": window.title,
            "class_name": window.class_name,
            "process_id": window.process_id,
        }

    @staticmethod
    def _pointer_to_dict(target: PointerTarget) -> dict[str, float | int | str | None]:
        return {
            "relative_x": target.relative_x,
            "relative_y": target.relative_y,
            "window_width": target.window_width,
            "window_height": target.window_height,
            "element_name": target.element_name,
            "control_type": target.control_type,
            "automation_id": target.automation_id,
            "class_name": target.class_name,
        }

    @staticmethod
    def _optional_int(value: Any) -> int | None:
        if value is None or value == "":
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _optional_float(value: Any) -> float | None:
        if value is None or value == "":
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
