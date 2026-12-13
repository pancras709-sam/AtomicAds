"""Robust URL parsing and normalization utilities."""

from __future__ import annotations

import ipaddress
import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit


TRACKING_PARAMETERS = {
    "fbclid",
    "gclid",
    "dclid",
    "msclkid",
    "mc_cid",
    "mc_eid",
    "twclid",
    "igshid",
}

FILE_EXTENSIONS = {"html", "htm", "php", "asp", "aspx", "jsp"}


class InvalidURLError(ValueError):
    """Raised when a value cannot be safely interpreted as a public URL."""


@dataclass(frozen=True)
class ParsedURL:
    original: str
    normalized: str
    domain: str
    path: str
    tokens: tuple[str, ...]
    meaningful_tokens: tuple[str, ...]
    numeric_segments: tuple[str, ...]
    numeric_segment_types: tuple[str, ...]


def _is_tracking_parameter(name: str) -> bool:
    lowered = name.lower()
    return lowered in TRACKING_PARAMETERS or lowered.startswith("utm_")


def _clean_domain(domain: str) -> str:
    domain = domain.lower().rstrip(".")
    domain = re.sub(r"^www\d?\.", "", domain)

    if domain.startswith("["):
        try:
            ipaddress.ip_address(domain.strip("[]"))
        except ValueError:
            raise InvalidURLError("Invalid IP address literal")
        return domain

    try:
        domain = domain.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise InvalidURLError("Domain is not a valid IDN") from exc

    if not domain or len(domain) > 253:
        raise InvalidURLError("Invalid domain length")

    if re.fullmatch(r"\d+(?:\.\d+){3}", domain):
        try:
            ipaddress.ip_address(domain)
        except ValueError:
            raise InvalidURLError("Invalid IPv4 address")
        return domain

    labels = domain.split(".")
    if len(labels) < 2:
        raise InvalidURLError("Domain must contain at least two labels")

    for label in labels:
        if not label or len(label) > 63:
            raise InvalidURLError("Invalid domain label")
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", label):
            raise InvalidURLError("Invalid characters in domain")

    return domain


def normalize_url(url: str) -> str:
    """Return a canonical public URL while preserving meaningful path content."""
    if not isinstance(url, str):
        raise InvalidURLError("URL must be a string")

    original = url.strip()
    if not original:
        raise InvalidURLError("URL is empty")
    if any(char.isspace() for char in original):
        raise InvalidURLError("URL contains whitespace")
    if any(ord(char) < 32 or ord(char) == 127 for char in original):
        raise InvalidURLError("URL contains control characters")

    with_scheme = original if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", original) else "https://" + original

    try:
        parsed = urlsplit(with_scheme)
        port = parsed.port
    except (ValueError, UnicodeError) as exc:
        raise InvalidURLError("Malformed URL") from exc

    if parsed.scheme.lower() not in {"http", "https"}:
        raise InvalidURLError("Only HTTP and HTTPS URLs are supported")
    if not parsed.netloc or not parsed.hostname:
        raise InvalidURLError("URL must include a domain")

    try:
        domain = _clean_domain(parsed.hostname)
    except InvalidURLError:
        raise

    if port is not None:
        if port not in {80, 443}:
            raise InvalidURLError("Unexpected non-standard port")

    path = unquote(parsed.path or "")
    path = unicodedata.normalize("NFKC", path)
    path = path.replace("\\", "/")
    path = re.sub(r"/+", "/", path)
    if not path.startswith("/"):
        path = "/" + path
    path = path.rstrip("/")
    if not path:
        path = ""

    retained_query = []
    for name, value in parse_qsl(parsed.query, keep_blank_values=False):
        if not _is_tracking_parameter(name):
            retained_query.append((name, value))
    retained_query.sort(key=lambda item: (item[0].lower(), item[1]))

    query = urlencode(retained_query, doseq=True) if retained_query else ""
    normalized = urlunsplit((parsed.scheme.lower(), domain, path, query, ""))
    return normalized


def classify_numeric_segment(segment: str) -> str:
    """Classify numeric segments used for explicit, conservative token handling."""
    value = segment.strip()
    if re.fullmatch(r"(?:19|20)\d{2}", value):
        return "year"
    if re.fullmatch(r"(?:19|20)\d{6}", value):
        year = int(value[:4])
        month = int(value[4:6])
        day = int(value[6:8])
        if 1 <= month <= 12 and 1 <= day <= 31:
            return "date_yyyymmdd"
    if re.fullmatch(r"(?:19|20)\d{2}[/-]\d{1,2}[/-]\d{1,2}", value):
        return "date"
    if re.fullmatch(r"\d{10,13}", value):
        return "timestamp"
    if re.fullmatch(r"\d{6,12}", value):
        return "article_id"
    return "meaningful_numeric"


def split_path_segments(path: str) -> list[str]:
    decoded = unquote(path)
    decoded = re.sub(r"/+", "/", decoded)
    return [segment for segment in decoded.strip("/").split("/") if segment]


def parse_url(url: str) -> ParsedURL:
    """Parse and normalize a URL; never raises for caller-facing invalid input."""
    if not isinstance(url, str):
        raise InvalidURLError("URL must be a string")

    original = url.strip()
    normalized = normalize_url(original)
    parsed = urlsplit(normalized)
    domain = parsed.hostname or ""

    raw_path = parsed.path.lower()
    segments = split_path_segments(raw_path)

    numeric_segments: list[str] = []
    numeric_segment_types: list[str] = []

    tokens: list[str] = []
    meaningful_tokens: list[str] = []

    date_segment_indexes: set[int] = set()
    for index in range(len(segments) - 2):
        first, month, day = segments[index:index + 3]
        if (
            re.fullmatch(r"(?:19|20)\d{2}", first)
            and re.fullmatch(r"(?:0?[1-9]|1[0-2])", month)
            and re.fullmatch(r"(?:0?[1-9]|[12]\d|3[01])", day)
        ):
            date_segment_indexes.update(range(index, index + 3))

    for index, segment in enumerate(segments):
        segment = segment.strip()
        if not segment:
            continue

        if "." in segment:
            stem, extension = segment.rsplit(".", 1)
            if extension.lower() in FILE_EXTENSIONS:
                segment = stem

        pieces = re.findall(r"[a-z0-9]+", segment.lower())

        if len(pieces) == 1 and pieces[0].isdigit():
            if index in date_segment_indexes:
                classification = "date"
            else:
                classification = classify_numeric_segment(pieces[0])
            numeric_segments.append(pieces[0])
            numeric_segment_types.append(classification)
            # Standalone noise is excluded from topic tokens, but retained in ParsedURL metadata.
            if classification == "meaningful_numeric":
                meaningful_tokens.append(pieces[0])
                tokens.append(pieces[0])
            continue

        for piece in pieces:
            tokens.append(piece)
            meaningful_tokens.append(piece)

    return ParsedURL(
        original=original,
        normalized=normalized,
        domain=domain,
        path=parsed.path,
        tokens=tuple(tokens),
        meaningful_tokens=tuple(meaningful_tokens),
        numeric_segments=tuple(numeric_segments),
        numeric_segment_types=tuple(numeric_segment_types),
    )


def deduplicate_urls(urls: Iterable[str]) -> list[str]:
    """Deduplicate URLs by normalized value; invalid values are skipped explicitly."""
    unique: dict[str, str] = {}
    for url in urls:
        try:
            normalized = normalize_url(url)
        except InvalidURLError:
            continue
        unique.setdefault(normalized, url.strip())
    return list(unique.keys())
