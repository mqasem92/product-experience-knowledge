from __future__ import annotations


class KnowledgeError(Exception):
    """A problem to show the user as is: what is wrong and, in `hint`, what to do about it."""

    def __init__(self, message: str, hint: str = ""):
        super().__init__(message)
        self.hint = hint
