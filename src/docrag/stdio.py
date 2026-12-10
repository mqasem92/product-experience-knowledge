"""Standard streams as UTF-8 on every platform. Without this Python uses the system code page when input or output is
redirected (Windows: cp1252), which corrupts passages and raises UnicodeEncodeError on characters it cannot represent."""
from __future__ import annotations

import sys


def force_utf8(protocol: bool = False) -> None:
    """protocol=True (MCP): also end lines with a plain newline. A character that cannot be encoded is written as an
    escape (also valid JSON) and malformed input is replaced, so neither can stop the process."""
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace", **({"newline": "\n"} if protocol else {}))
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
