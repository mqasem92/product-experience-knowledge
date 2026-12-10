from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Protocol


@dataclass(frozen=True)
class Item:
    """One document as the source offers it now."""
    location: str                                   # inside the source; the same on every computer
    signature: str                                  # changes when the content may have changed; cheap to get
    media_type: str
    read: Callable[[], bytes] = field(repr=False, compare=False)
    collection: str | None = None

    @property
    def name(self) -> str:
        return self.location.rsplit("/", 1)[-1]


@dataclass
class Discovery:
    items: list[Item] = field(default_factory=list)
    complete: bool = True                           # False: something could not be listed, so a missing document
    warnings: list[str] = field(default_factory=list)  # may still exist and must not be removed
    unsupported: list[str] = field(default_factory=list)


class Source(Protocol):
    def discover(self) -> Discovery:
        """Everything the source offers now. Raises KnowledgeError if it cannot be reached at all."""
