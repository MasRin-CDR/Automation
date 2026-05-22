from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class WindowRect:
    left: int = 0
    top: int = 0
    right: int = 0
    bottom: int = 0

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    @property
    def is_valid(self) -> bool:
        return self.width > 0 and self.height > 0

    def label(self) -> str:
        return f"{self.left},{self.top} {self.width}x{self.height}"


@dataclass(frozen=True)
class WindowTarget:
    hwnd: int | None = None
    title: str = ""
    class_name: str = ""
    process_id: int | None = None

    @property
    def is_configured(self) -> bool:
        return bool(self.hwnd or self.title.strip())

    def label(self) -> str:
        if self.title:
            return self.title
        if self.hwnd:
            return f"HWND {self.hwnd}"
        return "No target window"


@dataclass(frozen=True)
class PointerTarget:
    name: str
    relative_x: float | None = None
    relative_y: float | None = None
    window_width: int = 0
    window_height: int = 0
    element_name: str = ""
    control_type: str = ""
    automation_id: str = ""
    class_name: str = ""

    @property
    def is_configured(self) -> bool:
        return (
            self.relative_x is not None
            and self.relative_y is not None
            and 0.0 <= self.relative_x <= 1.0
            and 0.0 <= self.relative_y <= 1.0
        )

    def label(self) -> str:
        if not self.is_configured:
            return f"{self.name}: not set"
        element = self.element_name or self.control_type or "pointer"
        return f"{self.name}: {self.relative_x:.4f}, {self.relative_y:.4f} ({element})"


@dataclass(frozen=True)
class TargetConfig:
    window: WindowTarget
    copy_target: PointerTarget
    next_target: PointerTarget


@dataclass(frozen=True)
class ScrapedRecord:
    id: int
    source: str
    text_content: str
    text_hash: str
    created_at: str


@dataclass
class AutomationSettings:
    source: str
    window: WindowTarget
    copy_target: PointerTarget
    next_target: PointerTarget
    start_delay: float = 3.0
    clipboard_timeout: float = 3.0
    max_retries: int = 2
    retry_delay: float = 0.35
    delay_after_copy: float = 0.3
    delay_after_next: float = 0.8
    click_duration: float = 0.05
    max_items: int = 0
    random_delay_min: float = 0.0
    random_delay_max: float = 0.5
    no_change_limit: int = 5
    auto_resume_on_error: bool = True


@dataclass
class AutomationStats:
    cycles: int = 0
    saved: int = 0
    duplicates_skipped: int = 0
    empty_clipboard: int = 0
    errors: int = 0
    retries: int = 0
    next_clicked: int = 0
    last_message: str = "Idle"
    clipboard_preview: str = ""
    stop_reason: str = ""
    target_status: str = ""


@dataclass
class AutomationCallbacks:
    on_record_saved: Callable[[ScrapedRecord], None] = lambda record: None
    on_stats: Callable[[AutomationStats], None] = lambda stats: None
    on_state: Callable[[str], None] = lambda state: None
