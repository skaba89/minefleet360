"""Pure half-open binding interval rules; not a database write service."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class BindingWindow:
    start: datetime
    end: datetime | None = None

    def __post_init__(self) -> None:
        if self.start.utcoffset() is None or (
            self.end is not None and self.end.utcoffset() is None
        ):
            raise ValueError("binding timestamps require timezones")
        if self.end is not None and self.end <= self.start:
            raise ValueError("invalid binding interval")

    def overlaps(self, other: "BindingWindow") -> bool:
        return (self.end is None or other.start < self.end) and (
            other.end is None or self.start < other.end
        )

    def contains(self, instant: datetime) -> bool:
        if instant.utcoffset() is None:
            raise ValueError("timestamp requires timezone")
        return self.start <= instant and (self.end is None or instant < self.end)
