"""Shared test setup: real system fonts for Qt's offscreen platform on Windows."""

from __future__ import annotations

import os
import sys
from pathlib import Path

# On Windows, Qt's offscreen platform looks for fonts only inside PySide6, which ships none.
# It then measures text with a placeholder font (every character 12 px wide), so the
# width tests fail although the real app fits. Point it at the Windows fonts instead.
if sys.platform == "win32":
    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    if fonts.is_dir():
        os.environ.setdefault("QT_QPA_FONTDIR", str(fonts))
