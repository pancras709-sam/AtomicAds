"""Safe webpage crawling, article extraction, and SQLite caching."""

from __future__ import annotations

import ipaddress
import json
import socket
import sqlite3
import time
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional
from urllib import robotparser
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from .url_parser import InvalidURLError, normalize_url, parse_url


USER_AGENT = "AtomicAdsContextualBot/1.0 (+offline assignment; respectful crawler)"


@dataclass
class CrawlRecord:
    original_url: str
    normalized_url: str
    canonical_url: str
    domain: str
    title: str
    extracted_text: str
    publication_date: Optional[str]
    fetch_timestamp: str
    http_status: Optional[int]
    extraction_status: str
    cache_status: str
    reason: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class SafeCrawler:
    """Crawl public HTTP(S) pages with robots, delays, caching, and network safeguards."""

    def __init__(
        self,
        cache_path: str = "data/crawl_cache.sqlite3",
        timeout: float = 8.0,
        max_retries: int = 2,
        min_domain_delay: float = 1.0,
        cache_ttl_seconds: int = 7 * 24 * 60 * 60,
        session: Optional[requests.Session] = None,
        resolver: Optional[Callable[[str], Iterable[str]]] = None,
    ):
        self.cache_path = Path(cache_path)
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        self.max_retries = max_retries
        self.min_domain_delay = min_domain_delay
        self.cache_ttl_seconds = cache_ttl_seconds
        self.session = session or requests.Session()
        self.resolver = resolver or self._resolve_hostnames
        self.last_request_by_domain: dict[str, float] = {}
        self._init_cache()

    def _init_cache(self) -> None:
        with closing(sqlite3.connect(self.cache_path)) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS crawl_cache (
                        normalized_url TEXT PRIMARY KEY,
                        record_json TEXT NOT NULL,
                        fetched_at TEXT NOT NULL
                    )
                    """
                )

    @staticmethod
    def _resolve_hostnames(hostname: str) -> list[str]:
        addresses = socket.getaddrinfo(hostname, None)
        return sorted({item[4][0] for item in addresses})

    def validate_url(self, url: str) -> tuple[bool, str, str, str]:
        try:
            normalized = normalize_url(url)
            parsed = parse_url(normalized)
            split = urlsplit(normalized)
        except (InvalidURLError, ValueError, TypeError) as exc:
            return False, "", "", f"invalid URL: {exc}"

        if split.scheme not in {"http", "https"}:
            return False, normalized, parsed.domain, "unsafe scheme"

        hostname = split.hostname or ""
        try:
            addresses = list(self.resolver(hostname))
        except (socket.gaierror, OSError) as exc:
            return False, normalized, parsed.domain, f"DNS resolution failed: {exc}"

        if not addresses:
            return False, normalized, parsed.domain, "DNS resolution returned no addresses"

        for address in addresses:
            try:
                ip = ipaddress.ip_address(address)
            except ValueError:
                return False, normalized, parsed.domain, "DNS returned invalid address"
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False, normalized, parsed.domain, "private or internal address blocked"

        return True, normalized, parsed.domain, ""

    def _robots_allowed(self, normalized_url: str) -> tuple[bool, str]:
        split = urlsplit(normalized_url)
        robots_url = f"{split.scheme}://{split.netloc}/robots.txt"

        parser = robotparser.RobotFileParser()
        parser.set_url(robots_url)
        try:
            response = self.session.get(
                robots_url,
                headers={"User-Agent": USER_AGENT},
                timeout=self.timeout,
                allow_redirects=False,
            )
            if response.status_code >= 400:
                return True, "robots.txt unavailable; no robots rule applied"
            parser.parse(response.text.splitlines())
            if not parser.can_fetch(USER_AGENT, normalized_url):
                return False, "robots.txt disallows this URL"
            return True, ""
        except requests.RequestException as exc:
            return True, f"robots.txt request failed: {exc}; crawl proceeds conservatively"

    def _wait_for_domain(self, domain: str) -> None:
        previous = self.last_request_by_domain.get(domain)
        if previous is not None:
            remaining = self.min_domain_delay - (time.monotonic() - previous)
            if remaining > 0:
                time.sleep(remaining)

    def _cache_get(self, normalized_url: str) -> tuple[Optional[CrawlRecord], str]:
        with closing(sqlite3.connect(self.cache_path)) as connection:
            row = connection.execute(
                "SELECT record_json, fetched_at FROM crawl_cache WHERE normalized_url = ?",
                (normalized_url,),
            ).fetchone()

        if row is None:
            return None, "miss"

        try:
            data = json.loads(row[0])
            record = CrawlRecord(**data)
        except (json.JSONDecodeError, TypeError, ValueError, KeyError):
            return None, "expired"

        fetched_at = datetime.fromisoformat(row[1].replace("Z", "+00:00"))
        age = (datetime.now(timezone.utc) - fetched_at).total_seconds()
        if age > self.cache_ttl_seconds:
            return None, "expired"
        record.cache_status = "hit"
        return record, "hit"

    def get_cached_record(self, url: str) -> Optional[CrawlRecord]:
        """Return a fresh cached record without DNS lookup or network access."""
        try:
            normalized = normalize_url(url)
        except (InvalidURLError, ValueError, TypeError):
            return None
        record, _ = self._cache_get(normalized)
        return record

    def _cache_put(self, record: CrawlRecord) -> None:
        fetched_at = datetime.now(timezone.utc).isoformat()
        record.cache_status = "stored"
        with closing(sqlite3.connect(self.cache_path)) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO crawl_cache (normalized_url, record_json, fetched_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(normalized_url) DO UPDATE SET
                        record_json = excluded.record_json,
                        fetched_at = excluded.fetched_at
                    """,
                    (record.normalized_url, json.dumps(record.to_dict()), fetched_at),
                )

    @staticmethod
    def _extract_content(html: str, normalized_url: str) -> dict:
        soup = BeautifulSoup(html, "html.parser")

        for element in soup(["script", "style", "noscript", "svg", "form", "nav", "footer", "aside"]):
            element.decompose()

        title = ""
        if soup.title and soup.title.get_text(strip=True):
            title = soup.title.get_text(" ", strip=True)

        og_title = soup.find("meta", attrs={"property": "og:title"})
        if og_title and og_title.get("content"):
            title = og_title["content"].strip() or title

        canonical_url = normalized_url
        canonical = soup.find("link", attrs={"rel": lambda value: value and "canonical" in value})
        if canonical and canonical.get("href"):
            canonical_url = urljoin(normalized_url, canonical["href"])

        publication_date = None
        date_selectors = [
            ("meta", {"property": "article:published_time"}),
            ("meta", {"name": "pubdate"}),
            ("meta", {"name": "date"}),
            ("meta", {"name": "publishdate"}),
            ("time", {"datetime": True}),
        ]
        for tag_name, attrs in date_selectors:
            element = soup.find(tag_name, attrs=attrs)
            if element:
                value = element.get("content") or element.get("datetime") or element.get_text(" ", strip=True)
                if value:
                    publication_date = value.strip()
                    break

        main = soup.find("article") or soup.find("main") or soup.find("div", attrs={"role": "main"})
        text_source = main or soup.body or soup
        text = " ".join(text_source.stripped_strings)

        return {
            "title": title,
            "canonical_url": canonical_url,
            "publication_date": publication_date,
            "text": text,
        }

    def fetch(self, url: str) -> CrawlRecord:
        safe, normalized, domain, reason = self.validate_url(url)
        fetch_timestamp = datetime.now(timezone.utc).isoformat()

        if not safe:
            return CrawlRecord(url, normalized, normalized, domain, "", "", None, fetch_timestamp,
                               None, "failed", "miss", reason)

        cached, cache_status = self._cache_get(normalized)
        if cached is not None:
            return cached

        allowed, robots_reason = self._robots_allowed(normalized)
        if not allowed:
            return CrawlRecord(url, normalized, normalized, domain, "", "", None, fetch_timestamp,
                               None, "blocked", "miss", robots_reason)

        last_error = ""
        for attempt in range(self.max_retries + 1):
            self._wait_for_domain(domain)
            try:
                self.last_request_by_domain[domain] = time.monotonic()
                current_url = normalized
                response = None
                for _redirect_hop in range(5):
                    response = self.session.get(
                        current_url,
                        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
                        timeout=self.timeout,
                        allow_redirects=False,
                    )
                    if response.status_code not in {301, 302, 303, 307, 308}:
                        break
                    location = response.headers.get("Location")
                    if not location:
                        break
                    redirect_url = urljoin(current_url, location)
                    redirect_safe, redirect_normalized, _, redirect_reason = self.validate_url(redirect_url)
                    if not redirect_safe:
                        return CrawlRecord(url, normalized, redirect_url, domain, "", "", None,
                                           fetch_timestamp, response.status_code, "failed", "miss", redirect_reason)
                    current_url = redirect_normalized
                else:
                    return CrawlRecord(url, normalized, normalized, domain, "", "", None,
                                       fetch_timestamp, response.status_code if response else None,
                                       "failed", "miss", "redirect loop or too many redirects")

                if response is None:
                    raise requests.ConnectionError("no HTTP response")

                if response.history:
                    redirect_url = getattr(response, "url", current_url)
                    redirect_safe, redirect_normalized, _, redirect_reason = self.validate_url(redirect_url)
                    if not redirect_safe:
                        return CrawlRecord(url, normalized, redirect_url, domain, "", "", None,
                                           fetch_timestamp, response.status_code, "failed", "miss", redirect_reason)

                if response.status_code >= 400:
                    reason = f"HTTP error {response.status_code}"
                    return CrawlRecord(url, normalized, response.url, domain, "", "", None,
                                       fetch_timestamp, response.status_code, "failed", "miss", reason)

                content_type = response.headers.get("Content-Type", "")
                if "text/html" not in content_type.lower() and "application/xhtml" not in content_type.lower():
                    return CrawlRecord(url, normalized, response.url, domain, "", "", None,
                                       fetch_timestamp, response.status_code, "failed", "miss",
                                       "unsupported content type")

                extracted = self._extract_content(response.text, response.url)
                if not extracted["text"]:
                    record = CrawlRecord(url, normalized, extracted["canonical_url"], domain,
                                         extracted["title"], "", extracted["publication_date"],
                                         fetch_timestamp, response.status_code, "empty", "miss",
                                         "page contained no extracted article text")
                    self._cache_put(record)
                    return record

                record = CrawlRecord(url, normalized, extracted["canonical_url"], domain,
                                     extracted["title"], extracted["text"], extracted["publication_date"],
                                     fetch_timestamp, response.status_code, "success", "miss", "")
                self._cache_put(record)
                return record

            except requests.Timeout as exc:
                last_error = f"timeout: {exc}"
            except requests.ConnectionError as exc:
                last_error = f"connection error: {exc}"
            except requests.RequestException as exc:
                last_error = f"request error: {exc}"

        return CrawlRecord(url, normalized, normalized, domain, "", "", None, fetch_timestamp,
                           None, "failed", "miss", last_error)
