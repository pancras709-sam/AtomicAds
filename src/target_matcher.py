"""Exact-domain URL target matching with slash-boundary prefix semantics."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional
from urllib.parse import urlsplit

from .url_parser import InvalidURLError, ParsedURL, parse_url


@dataclass(frozen=True)
class TargetMatch:
    target: str
    normalized_target: str
    domain: str
    path: str


class URLTargetMatcher:
    """Match exact URLs or path descendants on the exact same hostname."""

    def __init__(self, targets: Iterable[str]):
        by_domain: dict[str, dict[str, TargetMatch]] = {}
        for value in targets:
            if not isinstance(value, str) or not value.strip():
                continue
            try:
                parsed = parse_url(value)
            except (InvalidURLError, TypeError, ValueError):
                continue
            match = TargetMatch(
                target=value.strip(),
                normalized_target=parsed.normalized,
                domain=parsed.domain,
                path=parsed.path.rstrip("/"),
            )
            by_domain.setdefault(parsed.domain, {}).setdefault(parsed.normalized, match)

        self._targets_by_domain = {
            domain: sorted(
                entries.values(),
                key=lambda entry: (len(entry.path.split("/")) if entry.path else 0, len(entry.path), entry.normalized_target),
                reverse=True,
            )
            for domain, entries in by_domain.items()
        }

    def find(self, value: str | ParsedURL) -> Optional[TargetMatch]:
        try:
            parsed = value if isinstance(value, ParsedURL) else parse_url(value)
        except (InvalidURLError, TypeError, ValueError):
            return None

        page_query = urlsplit(parsed.normalized).query
        for target in self._targets_by_domain.get(parsed.domain, ()):
            target_query = urlsplit(target.normalized_target).query
            if target.path == parsed.path:
                if not target_query or target_query == page_query:
                    return target
                continue
            if target_query:
                continue
            if not target.path or parsed.path.startswith(target.path + "/"):
                return target
        return None

    def match_target(self, value: str | ParsedURL) -> str:
        match = self.find(value)
        return match.target if match is not None else ""