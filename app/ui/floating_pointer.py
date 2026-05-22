from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from typing import Literal


PointerKind = Literal["copy", "next"]


@dataclass(frozen=True)
class FloatingPointerPosition:
    x: int
    y: int


class FloatingPointer:
    def __init__(
        self,
        master: tk.Misc,
        kind: PointerKind,
        label: str,
        color: str,
        accent: str,
        size: int = 38,
        opacity: float = 0.82,
    ) -> None:
        self.master = master
        self.kind = kind
        self.label = label
        self.color = color
        self.accent = accent
        self.size = size
        self.opacity = opacity
        self._drag_offset = (0, 0)
        self._transparent_color = "#010203"

        self.window = tk.Toplevel(master)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.attributes("-alpha", self.opacity)
        self.window.configure(bg=self._transparent_color)
        try:
            self.window.attributes("-transparentcolor", self._transparent_color)
        except tk.TclError:
            pass

        self.canvas = tk.Canvas(
            self.window,
            width=self.size,
            height=self.size,
            bg=self._transparent_color,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack(fill="both", expand=True)
        self._draw(normal=True)

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<Enter>", lambda _event: self._draw(normal=False))
        self.canvas.bind("<Leave>", lambda _event: self._draw(normal=True))

    def show(self, x: int, y: int) -> None:
        self.move_center(x, y)
        self.window.deiconify()
        self.window.lift()

    def hide(self) -> None:
        self.window.withdraw()

    def destroy(self) -> None:
        self.window.destroy()

    def is_visible(self) -> bool:
        return self.window.state() != "withdrawn"

    def set_opacity(self, opacity: float) -> None:
        self.opacity = min(1.0, max(0.2, opacity))
        self.window.attributes("-alpha", self.opacity)

    def center(self) -> FloatingPointerPosition:
        self.window.update_idletasks()
        return FloatingPointerPosition(
            x=self.window.winfo_x() + self.size // 2,
            y=self.window.winfo_y() + self.size // 2,
        )

    def move_center(self, x: int, y: int) -> None:
        left = int(x - self.size // 2)
        top = int(y - self.size // 2)
        self.window.geometry(f"{self.size}x{self.size}+{left}+{top}")

    def _draw(self, normal: bool) -> None:
        self.canvas.delete("all")
        pad = 5 if normal else 3
        width = 2 if normal else 3
        self.canvas.create_oval(
            pad,
            pad,
            self.size - pad,
            self.size - pad,
            outline=self.color,
            width=width,
        )
        self.canvas.create_oval(
            pad + 5,
            pad + 5,
            self.size - pad - 5,
            self.size - pad - 5,
            outline=self.accent,
            width=1,
        )
        center = self.size // 2
        self.canvas.create_line(center, 2, center, self.size - 2, fill=self.color, width=1)
        self.canvas.create_line(2, center, self.size - 2, center, fill=self.color, width=1)
        self.canvas.create_text(
            center,
            center,
            text=self.label,
            fill="#f8fafc",
            font=("Segoe UI", 9, "bold"),
        )

    def _on_press(self, event: tk.Event) -> None:
        self._drag_offset = (
            int(event.x_root) - self.window.winfo_x(),
            int(event.y_root) - self.window.winfo_y(),
        )

    def _on_drag(self, event: tk.Event) -> None:
        left = int(event.x_root) - self._drag_offset[0]
        top = int(event.y_root) - self._drag_offset[1]
        self.window.geometry(f"{self.size}x{self.size}+{left}+{top}")


class FloatingPointerOverlay:
    def __init__(self, master: tk.Misc, opacity: float = 0.82) -> None:
        self.copy_pointer = FloatingPointer(
            master=master,
            kind="copy",
            label="C",
            color="#00f5d4",
            accent="#22c55e",
            opacity=opacity,
        )
        self.next_pointer = FloatingPointer(
            master=master,
            kind="next",
            label="N",
            color="#f59e0b",
            accent="#fde047",
            opacity=opacity,
        )

    def show(
        self,
        copy_position: FloatingPointerPosition,
        next_position: FloatingPointerPosition,
    ) -> None:
        self.copy_pointer.show(copy_position.x, copy_position.y)
        self.next_pointer.show(next_position.x, next_position.y)

    def hide(self) -> None:
        self.copy_pointer.hide()
        self.next_pointer.hide()

    def destroy(self) -> None:
        self.copy_pointer.destroy()
        self.next_pointer.destroy()

    def is_visible(self) -> bool:
        return self.copy_pointer.is_visible() or self.next_pointer.is_visible()

    def set_opacity(self, opacity: float) -> None:
        self.copy_pointer.set_opacity(opacity)
        self.next_pointer.set_opacity(opacity)

    def positions(self) -> tuple[FloatingPointerPosition, FloatingPointerPosition]:
        return self.copy_pointer.center(), self.next_pointer.center()
