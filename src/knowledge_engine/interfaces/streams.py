from __future__ import annotations

import sys


def use_utf8() -> None:
    """Windows otherwise uses a legacy code page for redirected text, which damages passages or stops the program."""
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace", newline="\n")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
