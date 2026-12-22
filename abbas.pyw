"""Launcher for the Start Menu shortcut and the Windows autostart entry.

Using a file instead of ``-m abbas`` matters for autostart: Windows starts a
Run-key command in whatever directory it likes, so the package has to be found
from this file's location instead of the current directory.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from abbas.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
