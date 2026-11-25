"""Source adapter contract used by collection and ad-hoc search jobs.

Network-specific adapters are intentionally isolated here. A production adapter
must return public title, URL, timestamp, rank, and summary only.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol


@dataclass(frozen=True)
class SourceResult:
    platform: str
    title: str
    url: str
    captured_at: int
    rank: int | None = None
    summary: str = ""
    status: str = "success"


class SourceAdapter(Protocol):
    platform: str

    def trending(self) -> list[SourceResult]: ...

    def search(self, query: str) -> list[SourceResult]: ...


class StaticAdapter:
    """Deterministic adapter for local development and acceptance fixtures."""

    def __init__(self, platform: str, results: list[SourceResult] | None = None):
        self.platform = platform
        self._results = results or []

    def trending(self) -> list[SourceResult]:
        return list(self._results)

    def search(self, query: str) -> list[SourceResult]:
        query = query.casefold()
        return [result for result in self._results if query in f"{result.title} {result.summary}".casefold()]


def utc_timestamp() -> int:
    return int(datetime.now(timezone.utc).timestamp())


def default_registry() -> dict[str, SourceAdapter]:
    return {platform: StaticAdapter(platform) for platform in ("微博", "知乎", "抖音", "今日头条", "新闻")}
