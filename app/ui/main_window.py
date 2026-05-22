from __future__ import annotations

import logging
import queue
import tkinter as tk
from logging import LogRecord
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable

import customtkinter as ctk
import pyautogui

from app.automation.worker import AutomationWorker
from app.config.settings import AppSettings
from app.core.entities import (
    AutomationCallbacks,
    AutomationSettings,
    AutomationStats,
    PointerTarget,
    ScrapedRecord,
    TargetConfig,
    WindowTarget,
)
from app.database.db_manager import DatabaseManager
from app.services.clipboard_service import ClipboardService
from app.services.export_service import ExportService
from app.services.hotkey_service import HotkeyService
from app.services.target_config_service import TargetConfigService
from app.services.window_service import WindowService, WindowSnapshot
from app.ui import theme
from app.ui.floating_pointer import FloatingPointerOverlay, FloatingPointerPosition


class QueueLogHandler(logging.Handler):
    def __init__(self, event_queue: queue.Queue[tuple[Any, ...]]) -> None:
        super().__init__()
        self.event_queue = event_queue

    def emit(self, record: LogRecord) -> None:
        try:
            self.event_queue.put(("log", record.levelname, self.format(record)))
        except Exception:
            self.handleError(record)


class MainWindow(ctk.CTk):
    def __init__(self, settings: AppSettings, database: DatabaseManager, logger: logging.Logger) -> None:
        super().__init__()
        self.settings = settings
        self.database = database
        self.logger = logger
        self.event_queue: queue.Queue[tuple[Any, ...]] = queue.Queue()

        self.clipboard = ClipboardService(logger)
        self.export_service = ExportService(database, settings.exports_dir, logger)
        self.hotkey_service = HotkeyService(logger)
        self.window_service = WindowService(logger)
        self.target_service = TargetConfigService(settings.data_dir / "target_config.json", logger)
        self.target_config = self.target_service.load()
        self.pointer_overlay = FloatingPointerOverlay(self, opacity=0.82)
        self.worker: AutomationWorker | None = None
        self.window_snapshots: list[WindowSnapshot] = []
        self.window_display_map: dict[str, WindowSnapshot] = {}
        self.capture_listener: Any | None = None
        self.capture_mode: str | None = None
        self._is_shutting_down = False

        self._setup_logging_bridge()
        self._configure_window()
        self._build_variables()
        self._build_layout()
        self._refresh_windows(select_saved=True)
        self._load_table()
        self._apply_global_hotkeys()

        self.after(self.settings.ui_refresh_ms, self._process_events)
        self.after(200, self._update_pointer_preview)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def shutdown_services(self) -> None:
        if self._is_shutting_down:
            return
        self._is_shutting_down = True
        self._stop_capture_listener()
        self.pointer_overlay.destroy()
        self.hotkey_service.stop()
        if self.worker and self.worker.is_alive:
            self.worker.stop("Application shutdown")
            self.worker.join(timeout=2.0)
        if hasattr(self, "_ui_log_handler"):
            self.logger.removeHandler(self._ui_log_handler)

    def _setup_logging_bridge(self) -> None:
        self._ui_log_handler = QueueLogHandler(self.event_queue)
        self._ui_log_handler.setLevel(logging.INFO)
        self._ui_log_handler.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)s | %(message)s", datefmt="%H:%M:%S")
        )
        self.logger.addHandler(self._ui_log_handler)

    def _configure_window(self) -> None:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("green")
        self.title(self.settings.app_name)
        self.geometry("1380x860")
        self.minsize(1160, 720)
        self.configure(fg_color=theme.BG)

        self.grid_columnconfigure(0, minsize=340, weight=0)
        self.grid_columnconfigure(1, weight=1)
        self.grid_columnconfigure(2, minsize=310, weight=0)
        self.grid_rowconfigure(0, minsize=72, weight=0)
        self.grid_rowconfigure(1, weight=1)
        self.grid_rowconfigure(2, minsize=190, weight=0)
        self.grid_rowconfigure(3, minsize=155, weight=0)

        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Cyber.Treeview",
            background=theme.ROW,
            foreground=theme.TEXT,
            fieldbackground=theme.ROW,
            borderwidth=0,
            rowheight=34,
            font=(theme.FONT_FAMILY, 10),
        )
        style.map("Cyber.Treeview", background=[("selected", theme.CYAN)], foreground=[("selected", "#041015")])
        style.configure(
            "Cyber.Treeview.Heading",
            background=theme.PANEL_ALT,
            foreground=theme.TEXT,
            borderwidth=0,
            font=(theme.FONT_FAMILY, 10, "bold"),
        )

    def _build_variables(self) -> None:
        self.source_var = tk.StringVar(value=self.settings.default_source)
        self.window_choice_var = tk.StringVar(value="")
        self.window_status_var = tk.StringVar(value="Window: not selected")
        self.current_pointer_var = tk.StringVar(value="Pointer: -")
        self.copy_target_var = tk.StringVar(value=self.target_config.copy_target.label())
        self.next_target_var = tk.StringVar(value=self.target_config.next_target.label())
        self.target_status_var = tk.StringVar(value="Target status: idle")
        self.overlay_position_var = tk.StringVar(value="Overlay: hidden")
        self.overlay_opacity_var = tk.DoubleVar(value=0.82)
        self.overlay_opacity_label_var = tk.StringVar(value="Opacity: 82%")
        self.snap_to_window_var = tk.BooleanVar(value=True)

        self.start_delay_var = tk.StringVar(value="5.0")
        self.delay_after_copy_var = tk.StringVar(value="0.35")
        self.delay_after_next_var = tk.StringVar(value="0.8")
        self.clipboard_timeout_var = tk.StringVar(value="2.0")
        self.max_retries_var = tk.StringVar(value="2")
        self.retry_delay_var = tk.StringVar(value="0.35")
        self.random_min_var = tk.StringVar(value="0.0")
        self.random_max_var = tk.StringVar(value="0.25")
        self.no_change_limit_var = tk.StringVar(value="5")
        self.max_items_var = tk.StringVar(value="0")
        self.click_duration_var = tk.StringVar(value="0.05")
        self.auto_resume_var = tk.BooleanVar(value=True)

        self.global_toggle_hotkey_var = tk.StringVar(value=self.settings.default_global_toggle_hotkey)
        self.global_stop_hotkey_var = tk.StringVar(value=self.settings.default_global_stop_hotkey)
        self.overlay_hotkey_var = tk.StringVar(value=self.settings.default_overlay_hotkey)

        self.state_var = tk.StringVar(value="IDLE")
        self.total_records_var = tk.StringVar(value="0")
        self.saved_var = tk.StringVar(value="0")
        self.duplicate_var = tk.StringVar(value="0")
        self.empty_var = tk.StringVar(value="0")
        self.error_var = tk.StringVar(value="0")
        self.retry_var = tk.StringVar(value="0")
        self.next_clicked_var = tk.StringVar(value="0")
        self.message_var = tk.StringVar(value="Ready")

    def _build_layout(self) -> None:
        self._build_sidebar()
        self._build_header()
        self._build_table()
        self._build_preview()
        self._build_actions()
        self._build_log_panel()

    def _build_sidebar(self) -> None:
        sidebar = ctk.CTkScrollableFrame(
            self,
            fg_color=theme.PANEL,
            border_color=theme.BORDER,
            border_width=1,
            corner_radius=0,
        )
        sidebar.grid(row=0, column=0, rowspan=4, sticky="nsew", padx=(0, 10), pady=0)
        sidebar.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            sidebar,
            text="Pointer Target\nCopy Extractor",
            justify="left",
            font=(theme.FONT_FAMILY, 24, "bold"),
            text_color=theme.TEXT,
        ).grid(row=0, column=0, sticky="ew", padx=22, pady=(22, 8))

        self.state_badge = ctk.CTkLabel(
            sidebar,
            textvariable=self.state_var,
            height=32,
            corner_radius=8,
            fg_color="#123422",
            text_color=theme.EMERALD,
            font=(theme.FONT_FAMILY, 12, "bold"),
        )
        self.state_badge.grid(row=1, column=0, sticky="ew", padx=22, pady=(0, 14))

        self._build_window_panel(sidebar, 2)
        self._build_target_panel(sidebar, 3)
        self._build_overlay_panel(sidebar, 4)
        self._build_run_panel(sidebar, 5)

        run_buttons = ctk.CTkFrame(sidebar, fg_color="transparent")
        run_buttons.grid(row=6, column=0, sticky="ew", padx=14, pady=(4, 16))
        run_buttons.grid_columnconfigure((0, 1, 2), weight=1)
        self._button(run_buttons, "Start", self._start_worker, theme.EMERALD).grid(
            row=0, column=0, sticky="ew", padx=(0, 6)
        )
        self._button(run_buttons, "Pause", self._toggle_pause, theme.CYAN).grid(
            row=0, column=1, sticky="ew", padx=6
        )
        self._button(run_buttons, "Stop", self._stop_worker, theme.DANGER).grid(
            row=0, column=2, sticky="ew", padx=(6, 0)
        )

    def _build_window_panel(self, parent: Any, row: int) -> None:
        panel = self._panel(parent)
        panel.grid(row=row, column=0, sticky="ew", padx=14, pady=(0, 12))
        panel.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            panel,
            text="Target Window",
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 14, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(12, 6))

        self.window_combo = ctk.CTkComboBox(
            panel,
            variable=self.window_choice_var,
            values=[],
            command=lambda _value: self._on_window_selected(),
            fg_color=theme.BG,
            border_color=theme.BORDER,
            button_color=theme.CYAN,
            button_hover_color=self._darken(theme.CYAN),
            text_color=theme.TEXT,
            dropdown_fg_color=theme.PANEL_ALT,
            dropdown_text_color=theme.TEXT,
            height=34,
        )
        self.window_combo.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 8))

        buttons = self._button_row(panel, 2)
        self._button(buttons, "Refresh", lambda: self._refresh_windows(select_saved=False), theme.CYAN).grid(
            row=0, column=0, sticky="ew", padx=(0, 4)
        )
        self._button(buttons, "Use Active", self._arm_active_window_capture, theme.EMERALD).grid(
            row=0, column=1, sticky="ew", padx=(4, 0)
        )

        self._button(panel, "Focus Target Window", self._focus_target_window, theme.EMERALD).grid(
            row=3, column=0, sticky="ew", padx=12, pady=4
        )
        self._button(panel, "Save Target Config", self._save_target_config, theme.CYAN).grid(
            row=4, column=0, sticky="ew", padx=12, pady=(4, 8)
        )
        ctk.CTkLabel(
            panel,
            textvariable=self.window_status_var,
            text_color=theme.MUTED,
            font=(theme.FONT_FAMILY, 11),
            wraplength=290,
            justify="left",
        ).grid(row=5, column=0, sticky="ew", padx=12, pady=(0, 12))

    def _build_target_panel(self, parent: Any, row: int) -> None:
        panel = self._panel(parent)
        panel.grid(row=row, column=0, sticky="ew", padx=14, pady=(0, 12))
        panel.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            panel,
            text="Pointer Targets",
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 14, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(12, 6))
        ctk.CTkLabel(
            panel,
            textvariable=self.current_pointer_var,
            text_color=theme.CYAN,
            font=("Consolas", 11, "bold"),
            wraplength=290,
            justify="left",
        ).grid(row=1, column=0, sticky="w", padx=12, pady=(0, 8))
        ctk.CTkLabel(
            panel,
            textvariable=self.copy_target_var,
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 11),
            wraplength=290,
            justify="left",
        ).grid(row=2, column=0, sticky="w", padx=12, pady=(0, 6))
        ctk.CTkLabel(
            panel,
            textvariable=self.next_target_var,
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 11),
            wraplength=290,
            justify="left",
        ).grid(row=3, column=0, sticky="w", padx=12, pady=(0, 8))

        copy_buttons = self._button_row(panel, 4)
        self._button(copy_buttons, "Set Copy Target", lambda: self._arm_pointer_capture("copy"), theme.CYAN).grid(
            row=0, column=0, sticky="ew", padx=(0, 4)
        )
        self._button(copy_buttons, "Test COPY", lambda: self._test_target_click("copy"), theme.EMERALD).grid(
            row=0, column=1, sticky="ew", padx=(4, 0)
        )

        next_buttons = self._button_row(panel, 5)
        self._button(next_buttons, "Set Next Target", lambda: self._arm_pointer_capture("next"), theme.CYAN).grid(
            row=0, column=0, sticky="ew", padx=(0, 4)
        )
        self._button(next_buttons, "Test NEXT", lambda: self._test_target_click("next"), theme.EMERALD).grid(
            row=0, column=1, sticky="ew", padx=(4, 0)
        )
        ctk.CTkLabel(
            panel,
            textvariable=self.target_status_var,
            text_color=theme.MUTED,
            font=(theme.FONT_FAMILY, 11),
            wraplength=290,
            justify="left",
        ).grid(row=6, column=0, sticky="ew", padx=12, pady=(8, 12))

    def _build_overlay_panel(self, parent: Any, row: int) -> None:
        panel = self._panel(parent)
        panel.grid(row=row, column=0, sticky="ew", padx=14, pady=(0, 12))
        panel.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            panel,
            text="Floating Pointer Overlay",
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 14, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(12, 6))
        ctk.CTkLabel(
            panel,
            textvariable=self.overlay_position_var,
            text_color=theme.MUTED,
            font=(theme.FONT_FAMILY, 11),
            wraplength=290,
            justify="left",
        ).grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 8))

        row_one = self._button_row(panel, 2)
        self._button(row_one, "Enable Pointer Overlay", self._show_pointer_overlay, theme.CYAN).grid(
            row=0, column=0, sticky="ew", padx=(0, 4)
        )
        self._button(row_one, "Hide Overlay", self._hide_pointer_overlay, theme.DANGER).grid(
            row=0, column=1, sticky="ew", padx=(4, 0)
        )

        row_two = self._button_row(panel, 3)
        self._button(row_two, "Save Position", self._save_overlay_positions, theme.EMERALD).grid(
            row=0, column=0, sticky="ew", padx=(0, 4)
        )
        self._button(row_two, "Reset Target", self._reset_pointer_targets, theme.WARNING).grid(
            row=0, column=1, sticky="ew", padx=(4, 0)
        )

        ctk.CTkSwitch(
            panel,
            text="Snap to target window",
            variable=self.snap_to_window_var,
            progress_color=theme.EMERALD,
            text_color=theme.TEXT,
        ).grid(row=4, column=0, sticky="w", padx=12, pady=(8, 4))
        ctk.CTkLabel(
            panel,
            textvariable=self.overlay_opacity_label_var,
            text_color=theme.MUTED,
            font=(theme.FONT_FAMILY, 11),
        ).grid(row=5, column=0, sticky="w", padx=12, pady=(4, 0))
        ctk.CTkSlider(
            panel,
            from_=0.35,
            to=1.0,
            variable=self.overlay_opacity_var,
            progress_color=theme.CYAN,
            button_color=theme.EMERALD,
            button_hover_color=self._darken(theme.EMERALD),
            command=self._set_overlay_opacity,
        ).grid(row=6, column=0, sticky="ew", padx=12, pady=(4, 12))

    def _build_run_panel(self, parent: Any, row: int) -> None:
        panel = self._panel(parent)
        panel.grid(row=row, column=0, sticky="ew", padx=14, pady=(0, 12))
        panel.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            panel,
            text="Run Control",
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 14, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(12, 4))
        self._entry(panel, "Source", self.source_var, 1)
        self._entry(panel, "Startup delay (s)", self.start_delay_var, 2)
        self._entry(panel, "Delay after COPY (s)", self.delay_after_copy_var, 3)
        self._entry(panel, "Delay after NEXT (s)", self.delay_after_next_var, 4)
        self._entry(panel, "Clipboard timeout (s)", self.clipboard_timeout_var, 5)
        self._entry(panel, "Max retry", self.max_retries_var, 6)
        self._entry(panel, "Retry delay (s)", self.retry_delay_var, 7)
        self._entry(panel, "No-change stop limit", self.no_change_limit_var, 8)
        self._entry(panel, "Max data (0 = unlimited)", self.max_items_var, 9)
        self._entry(panel, "Click duration (s)", self.click_duration_var, 10)
        self._entry(panel, "Random delay min", self.random_min_var, 11)
        self._entry(panel, "Random delay max", self.random_max_var, 12)
        ctk.CTkSwitch(
            panel,
            text="Auto resume on transient error",
            variable=self.auto_resume_var,
            progress_color=theme.EMERALD,
            text_color=theme.TEXT,
        ).grid(row=13, column=0, sticky="w", padx=12, pady=(8, 12))

    def _build_header(self) -> None:
        header = ctk.CTkFrame(self, fg_color=theme.BG)
        header.grid(row=0, column=1, columnspan=2, sticky="nsew", padx=(0, 12), pady=(12, 8))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text="Window-Relative Pointer Automation",
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 26, "bold"),
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            header,
            textvariable=self.message_var,
            text_color=theme.MUTED,
            font=(theme.FONT_FAMILY, 12),
        ).grid(row=1, column=0, sticky="w", pady=(4, 0))

    def _build_table(self) -> None:
        container = self._panel(self)
        container.grid(row=1, column=1, sticky="nsew", padx=(0, 10), pady=(0, 10))
        container.grid_rowconfigure(1, weight=1)
        container.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            container,
            text="Live Data",
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 16, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 8))

        table_shell = tk.Frame(container, bg=theme.PANEL)
        table_shell.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        table_shell.grid_columnconfigure(0, weight=1)
        table_shell.grid_rowconfigure(0, weight=1)

        self.table = ttk.Treeview(
            table_shell,
            columns=("number", "preview", "created_at"),
            show="headings",
            style="Cyber.Treeview",
            selectmode="browse",
        )
        self.table.heading("number", text="Nomor")
        self.table.heading("preview", text="Preview Text")
        self.table.heading("created_at", text="Waktu")
        self.table.column("number", width=80, minwidth=70, stretch=False, anchor="center")
        self.table.column("preview", width=540, minwidth=260, stretch=True)
        self.table.column("created_at", width=170, minwidth=150, stretch=False, anchor="center")
        self.table.grid(row=0, column=0, sticky="nsew")
        self.table.bind("<<TreeviewSelect>>", self._on_table_select)

        scrollbar = ttk.Scrollbar(table_shell, orient="vertical", command=self.table.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.table.configure(yscrollcommand=scrollbar.set)

    def _build_preview(self) -> None:
        preview = self._panel(self)
        preview.grid(row=2, column=1, sticky="nsew", padx=(0, 10), pady=(0, 10))
        preview.grid_rowconfigure(1, weight=1)
        preview.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            preview,
            text="Text Preview",
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 16, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 8))

        self.preview_box = ctk.CTkTextbox(
            preview,
            fg_color=theme.BG,
            border_color=theme.BORDER,
            border_width=1,
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 11),
            wrap="word",
        )
        self.preview_box.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self._set_textbox(self.preview_box, "Select a row to preview full text.")

    def _build_actions(self) -> None:
        actions = ctk.CTkScrollableFrame(
            self,
            fg_color=theme.PANEL,
            border_color=theme.BORDER,
            border_width=1,
            corner_radius=10,
        )
        actions.grid(row=1, column=2, rowspan=2, sticky="nsew", padx=(0, 12), pady=(0, 10))
        actions.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            actions,
            text="Automation Status",
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 16, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 8))

        stats = ctk.CTkFrame(actions, fg_color="transparent")
        stats.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 8))
        stats.grid_columnconfigure((0, 1), weight=1)
        self._stat(stats, "Records", self.total_records_var, 0, 0)
        self._stat(stats, "Saved", self.saved_var, 0, 1)
        self._stat(stats, "Duplicate", self.duplicate_var, 1, 0)
        self._stat(stats, "Empty", self.empty_var, 1, 1)
        self._stat(stats, "Errors", self.error_var, 2, 0)
        self._stat(stats, "Retries", self.retry_var, 2, 1)
        self._stat(stats, "NEXT", self.next_clicked_var, 3, 0)

        clipboard_panel = self._panel(actions)
        clipboard_panel.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 12))
        clipboard_panel.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            clipboard_panel,
            text="Clipboard Preview",
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 13, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(12, 6))
        self.clipboard_box = ctk.CTkTextbox(
            clipboard_panel,
            height=96,
            fg_color=theme.BG,
            border_color=theme.BORDER,
            border_width=1,
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 10),
            wrap="word",
        )
        self.clipboard_box.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 12))
        self._set_textbox(self.clipboard_box, "Waiting for COPY.")

        export_box = self._panel(actions)
        export_box.grid(row=3, column=0, sticky="ew", padx=12, pady=(0, 12))
        export_box.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            export_box,
            text="Export Data",
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 13, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(12, 8))
        self._button(export_box, "Export CSV", lambda: self._export("csv"), theme.CYAN).grid(
            row=1, column=0, sticky="ew", padx=12, pady=4
        )
        self._button(export_box, "Export TXT", lambda: self._export("txt"), theme.CYAN).grid(
            row=2, column=0, sticky="ew", padx=12, pady=4
        )
        self._button(export_box, "Export JSON", lambda: self._export("json"), theme.CYAN).grid(
            row=3, column=0, sticky="ew", padx=12, pady=4
        )
        self._button(export_box, "Export DOCX", lambda: self._export("docx"), theme.EMERALD).grid(
            row=4, column=0, sticky="ew", padx=12, pady=(4, 12)
        )

        hotkeys = self._panel(actions)
        hotkeys.grid(row=4, column=0, sticky="ew", padx=12, pady=(0, 12))
        hotkeys.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            hotkeys,
            text="Global Hotkeys",
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 13, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(12, 4))
        self._entry(hotkeys, "Start / pause", self.global_toggle_hotkey_var, 1)
        self._entry(hotkeys, "Emergency stop", self.global_stop_hotkey_var, 2)
        self._entry(hotkeys, "Toggle overlay", self.overlay_hotkey_var, 3)
        self._button(hotkeys, "Apply Hotkeys", self._apply_global_hotkeys, theme.EMERALD).grid(
            row=4, column=0, sticky="ew", padx=12, pady=(8, 12)
        )

        utilities = self._panel(actions)
        utilities.grid(row=5, column=0, sticky="ew", padx=12, pady=(0, 12))
        utilities.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            utilities,
            text="Utilities",
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 13, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(12, 8))
        self._button(utilities, "Refresh Table", self._load_table, theme.EMERALD).grid(
            row=1, column=0, sticky="ew", padx=12, pady=4
        )
        self._button(utilities, "Reset Live Data", self._reset_live_data, theme.DANGER).grid(
            row=2, column=0, sticky="ew", padx=12, pady=4
        )
        self._button(utilities, "Choose Export Folder", self._choose_export_folder, theme.EMERALD).grid(
            row=3, column=0, sticky="ew", padx=12, pady=(4, 12)
        )

    def _build_log_panel(self) -> None:
        log_panel = self._panel(self)
        log_panel.grid(row=3, column=1, columnspan=2, sticky="nsew", padx=(0, 12), pady=(0, 12))
        log_panel.grid_rowconfigure(1, weight=1)
        log_panel.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            log_panel,
            text="Log Panel",
            text_color=theme.TEXT,
            font=(theme.FONT_FAMILY, 15, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(10, 6))

        self.log_box = ctk.CTkTextbox(
            log_panel,
            fg_color=theme.BG,
            border_color=theme.BORDER,
            border_width=1,
            text_color=theme.TEXT,
            font=("Consolas", 10),
            wrap="word",
        )
        self.log_box.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self._set_textbox(self.log_box, "Ready.\n")

    def _panel(self, parent: Any, corner_radius: int = 10) -> ctk.CTkFrame:
        return ctk.CTkFrame(
            parent,
            fg_color=theme.PANEL,
            border_color=theme.BORDER,
            border_width=1,
            corner_radius=corner_radius,
        )

    def _button_row(self, parent: Any, row: int) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        frame.grid(row=row, column=0, sticky="ew", padx=12, pady=4)
        frame.grid_columnconfigure((0, 1), weight=1)
        return frame

    def _entry(self, parent: Any, label: str, variable: tk.StringVar, row: int) -> None:
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        frame.grid(row=row, column=0, sticky="ew", padx=12, pady=5)
        frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(frame, text=label, text_color=theme.MUTED, font=(theme.FONT_FAMILY, 11)).grid(
            row=0, column=0, sticky="w"
        )
        ctk.CTkEntry(
            frame,
            textvariable=variable,
            fg_color=theme.BG,
            border_color=theme.BORDER,
            text_color=theme.TEXT,
            height=30,
        ).grid(row=1, column=0, sticky="ew", pady=(3, 0))

    def _button(self, parent: Any, text: str, command: Callable[[], None], color: str) -> ctk.CTkButton:
        return ctk.CTkButton(
            parent,
            text=text,
            command=command,
            fg_color=color,
            hover_color=self._darken(color),
            text_color="#041015" if color in {theme.EMERALD, theme.CYAN} else theme.TEXT,
            corner_radius=8,
            height=34,
            font=(theme.FONT_FAMILY, 12, "bold"),
        )

    def _stat(self, parent: Any, label: str, variable: tk.StringVar, row: int, column: int) -> None:
        box = ctk.CTkFrame(parent, fg_color=theme.PANEL_ALT, corner_radius=8)
        box.grid(row=row, column=column, sticky="ew", padx=4, pady=4)
        ctk.CTkLabel(box, text=label, text_color=theme.MUTED, font=(theme.FONT_FAMILY, 10)).grid(
            row=0, column=0, padx=10, pady=(8, 0)
        )
        ctk.CTkLabel(box, textvariable=variable, text_color=theme.TEXT, font=(theme.FONT_FAMILY, 18, "bold")).grid(
            row=1, column=0, padx=10, pady=(0, 8)
        )

    @staticmethod
    def _darken(color: str) -> str:
        color = color.lstrip("#")
        red, green, blue = (int(color[index : index + 2], 16) for index in (0, 2, 4))
        return f"#{int(red * 0.78):02x}{int(green * 0.78):02x}{int(blue * 0.78):02x}"

    def _read_automation_settings(self) -> AutomationSettings:
        random_min = self._read_float(self.random_min_var, "Random delay min", minimum=0.0)
        random_max = self._read_float(self.random_max_var, "Random delay max", minimum=0.0)
        if random_max < random_min:
            raise ValueError("Random delay max must be greater than or equal to min")

        window = self.target_config.window
        copy_target = self.target_config.copy_target
        next_target = self.target_config.next_target
        if not window.is_configured:
            raise ValueError("Target window is not selected")
        if not copy_target.is_configured:
            raise ValueError("COPY target is not set")
        if not next_target.is_configured:
            raise ValueError("NEXT target is not set")

        return AutomationSettings(
            source=self.source_var.get().strip() or self.settings.default_source,
            window=window,
            copy_target=copy_target,
            next_target=next_target,
            start_delay=self._read_float(self.start_delay_var, "Startup delay", minimum=0.0),
            delay_after_copy=self._read_float(self.delay_after_copy_var, "Delay after COPY", minimum=0.0),
            delay_after_next=self._read_float(self.delay_after_next_var, "Delay after NEXT", minimum=0.0),
            clipboard_timeout=self._read_float(self.clipboard_timeout_var, "Clipboard timeout", minimum=0.1),
            max_retries=self._read_int(self.max_retries_var, "Max retry", minimum=0),
            retry_delay=self._read_float(self.retry_delay_var, "Retry delay", minimum=0.0),
            random_delay_min=random_min,
            random_delay_max=random_max,
            no_change_limit=self._read_int(self.no_change_limit_var, "No-change stop limit", minimum=1),
            max_items=self._read_int(self.max_items_var, "Max data", minimum=0),
            click_duration=self._read_float(self.click_duration_var, "Click duration", minimum=0.0),
            auto_resume_on_error=self.auto_resume_var.get(),
        )

    @staticmethod
    def _read_int(variable: tk.StringVar, label: str, minimum: int) -> int:
        try:
            value = int(float(variable.get().strip()))
        except ValueError as exc:
            raise ValueError(f"{label} must be a number") from exc
        if value < minimum:
            raise ValueError(f"{label} must be at least {minimum}")
        return value

    @staticmethod
    def _read_float(variable: tk.StringVar, label: str, minimum: float) -> float:
        try:
            value = float(variable.get().strip())
        except ValueError as exc:
            raise ValueError(f"{label} must be a number") from exc
        if value < minimum:
            raise ValueError(f"{label} must be at least {minimum}")
        return value

    def _start_worker(self) -> None:
        if self.worker and self.worker.is_alive:
            self.worker.resume()
            return

        try:
            if self.pointer_overlay.is_visible():
                self._save_overlay_positions(show_message=False)
                self._hide_pointer_overlay()
            automation_settings = self._read_automation_settings()
            self._save_target_config(show_message=False)
        except ValueError as exc:
            messagebox.showerror("Invalid Settings", str(exc))
            return

        callbacks = AutomationCallbacks(
            on_record_saved=lambda record: self.event_queue.put(("record", record)),
            on_stats=lambda stats: self.event_queue.put(("stats", stats)),
            on_state=lambda state: self.event_queue.put(("state", state)),
        )
        self.worker = AutomationWorker(
            settings=automation_settings,
            database=self.database,
            clipboard=self.clipboard,
            window_service=self.window_service,
            callbacks=callbacks,
            logger=self.logger,
        )
        self.worker.start()
        self.logger.info("Automation started")

    def _toggle_pause(self) -> None:
        if not self.worker or not self.worker.is_alive:
            self._start_worker()
            return
        self.worker.toggle_pause()

    def _stop_worker(self) -> None:
        if self.worker and self.worker.is_alive:
            self.worker.stop("Emergency stop requested")
            self.logger.info("Emergency stop requested")

    def _refresh_windows(self, select_saved: bool) -> None:
        self.window_snapshots = self.window_service.list_windows()
        self.window_display_map = {self._window_display(snapshot): snapshot for snapshot in self.window_snapshots}
        values = list(self.window_display_map.keys())
        self.window_combo.configure(values=values)

        selected = ""
        if select_saved and self.target_config.window.is_configured:
            selected = self._display_for_target(self.target_config.window)
        if not selected and values:
            selected = values[0]

        if selected:
            self.window_choice_var.set(selected)
            if selected in self.window_display_map:
                self._set_target_window(self.window_display_map[selected].target)
        self._update_window_status()

    def _window_display(self, snapshot: WindowSnapshot) -> str:
        hwnd = snapshot.target.hwnd or 0
        title = snapshot.target.title[:80]
        return f"{title}  [{hwnd}]"

    def _display_for_target(self, target: WindowTarget) -> str:
        for display, snapshot in self.window_display_map.items():
            if target.hwnd and snapshot.target.hwnd == target.hwnd:
                return display
            if target.title and snapshot.target.title == target.title:
                return display
        return ""

    def _on_window_selected(self) -> None:
        selected = self.window_choice_var.get()
        snapshot = self.window_display_map.get(selected)
        if snapshot is not None:
            self._set_target_window(snapshot.target)
            self._save_target_config(show_message=False)

    def _set_target_window(self, window: WindowTarget) -> None:
        self.target_config = TargetConfig(
            window=window,
            copy_target=self.target_config.copy_target,
            next_target=self.target_config.next_target,
        )
        self._update_window_status()

    def _arm_active_window_capture(self) -> None:
        self.message_var.set("Focus target window now; capturing active window in 3 seconds")
        self.logger.info("Active window capture armed")
        self.after(3000, self._capture_active_window)

    def _capture_active_window(self) -> None:
        snapshot = self.window_service.get_foreground_window()
        if snapshot is None:
            messagebox.showerror("Window Capture Failed", "Could not read active window.")
            return
        self._set_target_window(snapshot.target)
        self._refresh_windows(select_saved=True)
        self._save_target_config(show_message=False)
        self.message_var.set(f"Target window set: {snapshot.target.label()}")
        self.logger.info("Target window captured: %s", snapshot.label())

    def _focus_target_window(self) -> None:
        try:
            snapshot = self.window_service.focus_window(self.target_config.window)
            self.window_status_var.set(f"Window ready: {snapshot.label()}")
            self.logger.info("Focused target window: %s", snapshot.label())
        except Exception as exc:
            self.logger.exception("Target window focus failed")
            messagebox.showerror("Target Window Failed", str(exc))

    def _arm_pointer_capture(self, target: str) -> None:
        if target not in {"copy", "next"}:
            return
        if not self.target_config.window.is_configured:
            messagebox.showerror("Target Window Required", "Select or capture a target window first.")
            return

        self.capture_mode = target
        self.message_var.set(f"Move mouse to {target.upper()} button, press ENTER. Press ESC to cancel.")
        self.target_status_var.set(f"Capturing {target.upper()} target...")
        self.logger.info("Pointer target capture armed for %s", target.upper())
        self._start_capture_listener(target)

    def _start_capture_listener(self, target: str) -> None:
        self._stop_capture_listener()
        try:
            from pynput import keyboard

            def on_press(key: Any) -> bool | None:
                if key == keyboard.Key.enter:
                    self.event_queue.put(("capture_pointer", target))
                    return False
                if key == keyboard.Key.esc:
                    self.event_queue.put(("capture_cancelled", target))
                    return False
                return None

            self.capture_listener = keyboard.Listener(on_press=on_press)
            self.capture_listener.start()
        except Exception as exc:
            self.logger.exception("Pointer capture listener failed")
            messagebox.showerror("Capture Failed", str(exc))

    def _stop_capture_listener(self) -> None:
        if self.capture_listener is not None:
            try:
                self.capture_listener.stop()
            except Exception:
                self.logger.exception("Failed to stop capture listener")
        self.capture_listener = None
        self.capture_mode = None

    def _capture_pointer_target(self, target: str) -> None:
        try:
            name = "COPY" if target == "copy" else "NEXT"
            pointer = self.window_service.capture_pointer_target(name, self.target_config.window)
            self.target_config = TargetConfig(
                window=self.target_config.window,
                copy_target=pointer if target == "copy" else self.target_config.copy_target,
                next_target=pointer if target == "next" else self.target_config.next_target,
            )
            self._save_target_config(show_message=False)
            self._update_target_labels()
            self.target_status_var.set(pointer.label())
            self.message_var.set(f"{name} target captured")
            self.logger.info("%s target captured: %s", name, pointer.label())
        except Exception as exc:
            self.logger.exception("Pointer target capture failed")
            messagebox.showerror("Pointer Capture Failed", str(exc))
        finally:
            self._stop_capture_listener()

    def _save_target_config(self, show_message: bool = True) -> bool:
        self.target_service.save(self.target_config)
        self._update_target_labels()
        if show_message:
            messagebox.showinfo("Target Config Saved", "Window and pointer targets have been saved.")
        return True

    def _update_window_status(self) -> None:
        if not self.target_config.window.is_configured:
            self.window_status_var.set("Window: not selected")
            return
        snapshot = self.window_service.resolve_window(self.target_config.window)
        if snapshot:
            self.window_status_var.set(f"Window ready: {snapshot.label()}")
        else:
            self.window_status_var.set(f"Window not found: {self.target_config.window.label()}")

    def _update_target_labels(self) -> None:
        self.copy_target_var.set(self.target_config.copy_target.label())
        self.next_target_var.set(self.target_config.next_target.label())

    def _test_target_click(self, target: str) -> None:
        was_visible = self.pointer_overlay.is_visible()
        overlay_positions = self.pointer_overlay.positions() if was_visible else None
        try:
            if was_visible:
                self.pointer_overlay.hide()
                self.update_idletasks()
            pointer = self.target_config.copy_target if target == "copy" else self.target_config.next_target
            self.window_service.click_target(
                self.target_config.window,
                pointer,
                duration=max(0.0, self._read_float(self.click_duration_var, "Click duration", minimum=0.0)),
            )
            x, y, snapshot = self.window_service.target_to_screen_point(self.target_config.window, pointer)
            self.target_status_var.set(f"Test {target.upper()}: {x},{y} in {snapshot.target.label()}")
            self.logger.info("Test click %s at %s,%s", target.upper(), x, y)
        except Exception as exc:
            self.logger.exception("Test target click failed")
            messagebox.showerror("Test Click Failed", str(exc))
        finally:
            if was_visible and overlay_positions is not None:
                self.pointer_overlay.show(*overlay_positions)
                self._update_overlay_position_label()

    def _show_pointer_overlay(self) -> None:
        copy_position, next_position = self._overlay_initial_positions()
        self.pointer_overlay.set_opacity(float(self.overlay_opacity_var.get()))
        self.pointer_overlay.show(copy_position, next_position)
        self._update_overlay_position_label()
        self.message_var.set("Floating pointer overlay enabled")

    def _hide_pointer_overlay(self) -> None:
        self.pointer_overlay.hide()
        self.overlay_position_var.set("Overlay: hidden")
        self.message_var.set("Floating pointer overlay hidden")

    def _toggle_pointer_overlay(self) -> None:
        if self.pointer_overlay.is_visible():
            self._hide_pointer_overlay()
        else:
            self._show_pointer_overlay()

    def _set_overlay_opacity(self, value: float | str) -> None:
        opacity = float(value)
        self.pointer_overlay.set_opacity(opacity)
        self.overlay_opacity_label_var.set(f"Opacity: {int(opacity * 100)}%")

    def _overlay_initial_positions(self) -> tuple[FloatingPointerPosition, FloatingPointerPosition]:
        copy_position = self._position_from_target(self.target_config.copy_target)
        next_position = self._position_from_target(self.target_config.next_target)
        if copy_position and next_position:
            return copy_position, next_position

        current = pyautogui.position()
        return (
            copy_position or FloatingPointerPosition(x=int(current.x), y=int(current.y)),
            next_position or FloatingPointerPosition(x=int(current.x) + 90, y=int(current.y)),
        )

    def _position_from_target(self, target: PointerTarget) -> FloatingPointerPosition | None:
        point = self.window_service.target_to_screen_point_without_focus(self.target_config.window, target)
        if point is None:
            return None
        x, y, _snapshot = point
        return FloatingPointerPosition(x=x, y=y)

    def _save_overlay_positions(self, show_message: bool = True) -> bool:
        if not self.pointer_overlay.is_visible():
            if show_message:
                messagebox.showinfo("Overlay Hidden", "Enable pointer overlay first.")
            return False

        try:
            copy_position, next_position = self.pointer_overlay.positions()
            window_snapshot = self.window_service.resolve_window(self.target_config.window)
            if window_snapshot is None:
                window_snapshot = self.window_service.get_window_from_point(copy_position.x, copy_position.y)
            if window_snapshot is None:
                raise ValueError("Target window could not be detected from COPY pointer")

            if self.snap_to_window_var.get():
                if not self.window_service.is_point_inside_rect(copy_position.x, copy_position.y, window_snapshot.rect):
                    raise ValueError("COPY pointer is outside target window")
                if not self.window_service.is_point_inside_rect(next_position.x, next_position.y, window_snapshot.rect):
                    raise ValueError("NEXT pointer is outside target window")

            copy_target = self._pointer_from_overlay_position("COPY", copy_position, window_snapshot)
            next_target = self._pointer_from_overlay_position("NEXT", next_position, window_snapshot)
            self.target_config = TargetConfig(
                window=window_snapshot.target,
                copy_target=copy_target,
                next_target=next_target,
            )
            self.target_service.save(self.target_config)
            self._refresh_windows(select_saved=True)
            self._update_target_labels()
            self._update_overlay_position_label()
            self.target_status_var.set("Overlay positions saved as window-relative targets")
            self.logger.info("Overlay positions saved")
            if show_message:
                messagebox.showinfo("Target Saved", "Floating pointer positions have been saved.")
            return True
        except ValueError as exc:
            if show_message:
                messagebox.showerror("Save Position Failed", str(exc))
            else:
                raise
            return False

    def _pointer_from_overlay_position(
        self,
        name: str,
        position: FloatingPointerPosition,
        snapshot: WindowSnapshot,
    ) -> PointerTarget:
        rect = snapshot.rect
        relative_x = (position.x - rect.left) / max(1, rect.width)
        relative_y = (position.y - rect.top) / max(1, rect.height)
        metadata = self.window_service.inspect_element_at(position.x, position.y)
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

    def _reset_pointer_targets(self) -> None:
        self.target_config = TargetConfig(
            window=self.target_config.window,
            copy_target=PointerTarget(name="COPY"),
            next_target=PointerTarget(name="NEXT"),
        )
        self.target_service.save(self.target_config)
        self._update_target_labels()
        self.target_status_var.set("Pointer targets reset")
        if self.pointer_overlay.is_visible():
            current = pyautogui.position()
            self.pointer_overlay.show(
                FloatingPointerPosition(x=int(current.x), y=int(current.y)),
                FloatingPointerPosition(x=int(current.x) + 90, y=int(current.y)),
            )
        self._update_overlay_position_label()

    def _update_overlay_position_label(self) -> None:
        if not self.pointer_overlay.is_visible():
            self.overlay_position_var.set("Overlay: hidden")
            return
        copy_position, next_position = self.pointer_overlay.positions()
        self.overlay_position_var.set(
            f"COPY: {copy_position.x},{copy_position.y} | NEXT: {next_position.x},{next_position.y}"
        )

    def _apply_global_hotkeys(self) -> None:
        ok = self.hotkey_service.start(
            toggle_hotkey=self.global_toggle_hotkey_var.get(),
            stop_hotkey=self.global_stop_hotkey_var.get(),
            on_toggle=lambda: self.event_queue.put(("command", "toggle")),
            on_stop=lambda: self.event_queue.put(("command", "stop")),
            overlay_hotkey=self.overlay_hotkey_var.get(),
            on_overlay_toggle=lambda: self.event_queue.put(("command", "overlay")),
        )
        if ok:
            self._append_log("INFO", "Global hotkeys applied")
        else:
            self._append_log("WARNING", "Global hotkeys are unavailable on this system")

    def _load_table(self) -> None:
        for item in self.table.get_children():
            self.table.delete(item)
        for record in self.database.fetch_all(limit=1000, newest_first=True):
            self._insert_record(record, at_top=False)
        self.total_records_var.set(str(self.database.count()))

    def _reset_live_data(self) -> None:
        if self.worker and self.worker.is_alive:
            messagebox.showwarning(
                "Automation Running",
                "Stop automation before resetting live data.",
            )
            return

        confirmed = messagebox.askyesno(
            "Reset Live Data",
            "Delete all saved live data from the database and clear the table view?",
        )
        if not confirmed:
            return

        try:
            deleted_count = self.database.clear_all()
            for item in self.table.get_children():
                self.table.delete(item)
            self.total_records_var.set("0")
            self.saved_var.set("0")
            self.duplicate_var.set("0")
            self.empty_var.set("0")
            self.error_var.set("0")
            self.retry_var.set("0")
            self.next_clicked_var.set("0")
            self.message_var.set(f"Live data reset: {deleted_count} records deleted")
            self._set_textbox(self.preview_box, "Live data has been reset.")
            self._set_textbox(self.clipboard_box, "Waiting for COPY.")
            self.logger.info("Live data reset from UI: %s records deleted", deleted_count)
            messagebox.showinfo("Reset Complete", f"Deleted {deleted_count} records.")
        except Exception as exc:
            self.logger.exception("Reset live data failed")
            messagebox.showerror("Reset Failed", str(exc))

    def _insert_record(self, record: ScrapedRecord, at_top: bool) -> None:
        preview = " ".join(record.text_content.split())
        if len(preview) > 140:
            preview = preview[:137] + "..."

        iid = str(record.id)
        if self.table.exists(iid):
            self.table.item(iid, values=(record.id, preview, record.created_at))
            return

        index = 0 if at_top else "end"
        self.table.insert("", index, iid=iid, values=(record.id, preview, record.created_at))
        self.total_records_var.set(str(self.database.count()))

    def _on_table_select(self, _event: Any) -> None:
        selection = self.table.selection()
        if not selection:
            return
        try:
            record_id = int(selection[0])
        except ValueError:
            return
        record = self.database.get_by_id(record_id)
        if record:
            self._set_textbox(self.preview_box, record.text_content)

    def _export(self, export_type: str) -> None:
        try:
            if export_type == "csv":
                path = self.export_service.export_csv()
            elif export_type == "txt":
                path = self.export_service.export_txt()
            elif export_type == "json":
                path = self.export_service.export_json()
            elif export_type == "docx":
                path = self.export_service.export_docx()
            else:
                raise ValueError(f"Unsupported export type: {export_type}")
            messagebox.showinfo("Export Complete", f"Saved to:\n{path}")
        except Exception as exc:
            self.logger.exception("Export failed")
            messagebox.showerror("Export Failed", str(exc))

    def _choose_export_folder(self) -> None:
        selected = filedialog.askdirectory(initialdir=self.settings.exports_dir)
        if not selected:
            return
        self.export_service.exports_dir = Path(selected)
        self.export_service.exports_dir.mkdir(parents=True, exist_ok=True)
        self.logger.info("Export folder changed to %s", self.export_service.exports_dir)

    def _process_events(self) -> None:
        while True:
            try:
                event = self.event_queue.get_nowait()
            except queue.Empty:
                break

            event_type = event[0]
            if event_type == "record":
                self._insert_record(event[1], at_top=True)
            elif event_type == "stats":
                self._update_stats(event[1])
            elif event_type == "state":
                self._update_state(event[1])
            elif event_type == "log":
                self._append_log(event[1], event[2])
            elif event_type == "command":
                self._handle_command(event[1])
            elif event_type == "capture_pointer":
                self._capture_pointer_target(event[1])
            elif event_type == "capture_cancelled":
                self.target_status_var.set("Pointer capture cancelled")
                self._stop_capture_listener()

        if not self._is_shutting_down:
            self.after(self.settings.ui_refresh_ms, self._process_events)

    def _handle_command(self, command: str) -> None:
        if command == "toggle":
            if self.worker and self.worker.is_alive:
                self.worker.toggle_pause()
            else:
                self._start_worker()
        elif command == "stop":
            self._stop_worker()
        elif command == "overlay":
            self._toggle_pointer_overlay()

    def _update_pointer_preview(self) -> None:
        if self._is_shutting_down:
            return
        try:
            position = pyautogui.position()
            pointer_text = f"Pointer: X={position.x} Y={position.y}"
            snapshot = self.window_service.resolve_window(self.target_config.window)
            if snapshot:
                inside = self.window_service.is_point_inside_rect(position.x, position.y, snapshot.rect)
                if inside:
                    rel_x = (position.x - snapshot.rect.left) / max(1, snapshot.rect.width)
                    rel_y = (position.y - snapshot.rect.top) / max(1, snapshot.rect.height)
                    pointer_text += f" | Rel={rel_x:.4f},{rel_y:.4f}"
            self.current_pointer_var.set(pointer_text)
            if self.pointer_overlay.is_visible():
                self._update_overlay_position_label()
        except Exception:
            self.current_pointer_var.set("Pointer: unavailable")
        self.after(200, self._update_pointer_preview)

    def _update_state(self, state: str) -> None:
        self.state_var.set(state.upper())
        colors = {
            "running": ("#0f3329", theme.EMERALD),
            "starting": ("#173349", theme.CYAN),
            "paused": ("#3a2b10", theme.WARNING),
            "stopped": ("#2a1318", theme.DANGER),
            "error": ("#35151c", theme.DANGER),
            "idle": ("#123422", theme.EMERALD),
        }
        fg, text = colors.get(state, ("#123422", theme.EMERALD))
        self.state_badge.configure(fg_color=fg, text_color=text)

    def _update_stats(self, stats: AutomationStats) -> None:
        self.saved_var.set(str(stats.saved))
        self.duplicate_var.set(str(stats.duplicates_skipped))
        self.empty_var.set(str(stats.empty_clipboard))
        self.error_var.set(str(stats.errors))
        self.retry_var.set(str(stats.retries))
        self.next_clicked_var.set(str(stats.next_clicked))
        self.message_var.set(stats.last_message)
        if stats.target_status:
            self.target_status_var.set(stats.target_status)
        if stats.clipboard_preview:
            self._set_textbox(self.clipboard_box, stats.clipboard_preview)

    def _append_log(self, level: str, message: str) -> None:
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"[{level}] {message}\n")
        self.log_box.see("end")
        lines = int(float(self.log_box.index("end-1c").split(".")[0]))
        if lines > 600:
            self.log_box.delete("1.0", "80.0")
        self.log_box.configure(state="disabled")

    @staticmethod
    def _set_textbox(textbox: ctk.CTkTextbox, text: str) -> None:
        textbox.configure(state="normal")
        textbox.delete("1.0", "end")
        textbox.insert("1.0", text)
        textbox.configure(state="disabled")

    def _on_close(self) -> None:
        self.shutdown_services()
        self.destroy()
