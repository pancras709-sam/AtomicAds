"""Backward-compatible entry point for the URL parser.

New code should import from ``src.url_parser``.  This module keeps the original
``python src/url_parser.py.py`` usage working.
"""

try:
    from .url_parser import (  # type: ignore
        InvalidURLError,
        ParsedURL,
        classify_numeric_segment,
        deduplicate_urls,
        normalize_url,
        parse_url,
    )
except ImportError:
    from url_parser import (  # type: ignore
        InvalidURLError,
        ParsedURL,
        classify_numeric_segment,
        deduplicate_urls,
        normalize_url,
        parse_url,
    )


if __name__ == "__main__":
    sample = parse_url("zillow.com/homes/for_sale/12345")
    print(sample)
