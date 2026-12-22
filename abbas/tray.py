"""The tray icon: quiet when idle, one right-click away when needed."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from . import autostart
from .config import Config

__all__ = ["run_tray", "make_icon_image"]


def make_icon_image(size: int = 64):
    """A small microphone glyph drawn with Pillow (no asset files needed)."""
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((2, 2, size - 2, size - 2), fill=(28, 30, 38, 255))
    body_w = size * 0.26
    left = (size - body_w) / 2
    draw.rounded_rectangle(
        (left, size * 0.18, left + body_w, size * 0.56),
        radius=body_w / 2,
        fill=(245, 245, 245, 255),
    )
    draw.arc(
        (size * 0.26, size * 0.30, size * 0.74, size * 0.68),
        start=0,
        end=180,
        fill=(245, 245, 245, 255),
        width=max(2, int(size * 0.06)),
    )
    draw.line(
        (size * 0.5, size * 0.68, size * 0.5, size * 0.80),
        fill=(245, 245, 245, 255),
        width=max(2, int(size * 0.06)),
    )
    draw.line(
        (size * 0.36, size * 0.82, size * 0.64, size * 0.82),
        fill=(245, 245, 245, 255),
        width=max(2, int(size * 0.06)),
    )
    return image


def _open_path(path: Path) -> None:
    try:
        if sys.platform.startswith("win"):
            import os

            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass


def run_tray(assistant, config: Config, log=None) -> None:
    """Blocking: runs the tray icon in the calling (main) thread."""
    import pystray

    def listen_now(icon, item):  # noqa: ARG001
        assistant.trigger()

    def open_config(icon, item):  # noqa: ARG001
        _open_path(config.path.parent)

    def open_logs(icon, item):  # noqa: ARG001
        _open_path(config.log_dir())

    def toggle_autostart(icon, item):  # noqa: ARG001
        if autostart.status():
            autostart.disable()
        else:
            autostart.enable()

    def quit_app(icon, item):  # noqa: ARG001
        assistant.stop()
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("اتكلم دلوقتي (Ctrl+Alt+A)", listen_now, default=True),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("مجلد الإعدادات", open_config),
        pystray.MenuItem("ملف اللوج", open_logs),
        pystray.MenuItem(
            "يشتغل مع الويندوز",
            toggle_autostart,
            checked=lambda item: autostart.status(),  # noqa: ARG005
        ),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("خروج", quit_app),
    )

    icon = pystray.Icon("abbas", make_icon_image(), "عباس", menu)
    icon.run()
