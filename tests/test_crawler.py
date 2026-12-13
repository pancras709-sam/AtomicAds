import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import requests

from src.crawler import SafeCrawler


class FakeResponse:
    def __init__(self, status=200, text="", url="https://example.com/article", headers=None, history=None):
        self.status_code = status
        self.text = text
        self.url = url
        self.headers = headers or {"Content-Type": "text/html"}
        self.history = history or []


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if not self.responses:
            raise requests.ConnectionError("no fake response")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class CrawlerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.cache_path = str(Path(self.temp_dir.name) / "cache.sqlite3")

    def tearDown(self):
        self.temp_dir.cleanup()

    def make_crawler(self, responses, resolver=None, ttl=3600):
        session = FakeSession(responses)
        crawler = SafeCrawler(
            cache_path=self.cache_path,
            timeout=1,
            max_retries=0,
            min_domain_delay=0,
            cache_ttl_seconds=ttl,
            session=session,
            resolver=resolver or (lambda hostname: ["93.184.216.34"]),
        )
        return crawler, session

    def test_successful_article_extraction(self):
        html = """
        <html><head>
          <title>Default title</title>
          <meta property='og:title' content='Buying a new home'>
          <meta property='article:published_time' content='2026-12-01'>
          <link rel='canonical' href='/homes/new-construction'>
        </head><body><article><h1>New construction</h1><p>Find your new home.</p></article></body></html>
        """
        crawler, _ = self.make_crawler([
            FakeResponse(text="robots.txt", url="https://example.com/robots.txt"),
            FakeResponse(text=html, url="https://example.com/homes/new-construction"),
        ])
        record = crawler.fetch("example.com/homes/new-construction")
        self.assertEqual(record.extraction_status, "success")
        self.assertIn("new home", record.extracted_text.lower())
        self.assertEqual(record.title, "Buying a new home")
        self.assertEqual(record.publication_date, "2026-12-01")
        self.assertEqual(record.http_status, 200)

    def test_empty_webpage(self):
        crawler, _ = self.make_crawler([
            FakeResponse(text="robots.txt"),
            FakeResponse(text="<html><body><div></div></body></html>"),
        ])
        record = crawler.fetch("example.com/empty")
        self.assertEqual(record.extraction_status, "empty")

    def test_invalid_url(self):
        crawler, _ = self.make_crawler([])
        record = crawler.fetch("not a valid url")
        self.assertEqual(record.extraction_status, "failed")
        self.assertIn("invalid URL", record.reason)

    def test_http_error(self):
        crawler, _ = self.make_crawler([
            FakeResponse(text="robots.txt"),
            FakeResponse(status=404, text="missing"),
        ])
        record = crawler.fetch("example.com/missing")
        self.assertEqual(record.extraction_status, "failed")
        self.assertEqual(record.http_status, 404)

    def test_timeout(self):
        crawler, _ = self.make_crawler([
            FakeResponse(text="robots.txt"),
            requests.Timeout("slow page"),
        ])
        record = crawler.fetch("example.com/slow")
        self.assertIn("timeout", record.reason)

    def test_redirect_to_public_url(self):
        crawler, _ = self.make_crawler([
            FakeResponse(text="robots.txt"),
            FakeResponse(text="<article><p>Redirected article text</p></article>",
                         url="https://example.com/final", history=[Mock()]),
        ])
        record = crawler.fetch("example.com/start")
        self.assertEqual(record.extraction_status, "success")
        self.assertEqual(record.normalized_url, "https://example.com/start")
        self.assertEqual(record.canonical_url, "https://example.com/final")

    def test_duplicate_requests_use_cache(self):
        crawler, session = self.make_crawler([
            FakeResponse(text="robots.txt"),
            FakeResponse(text="<article><p>Cached article</p></article>",
                         url="https://example.com/article"),
        ])
        first = crawler.fetch("example.com/article")
        second = crawler.fetch("https://example.com/article")
        self.assertEqual(first.extraction_status, "success")
        self.assertEqual(second.cache_status, "hit")
        self.assertEqual(len([call for call in session.calls if call[0].endswith("/article")]), 1)

    def test_cached_lookup_avoids_dns_and_network(self):
        crawler, session = self.make_crawler([
            FakeResponse(text="robots.txt"),
            FakeResponse(text="<article><p>Cached article</p></article>",
                         url="https://example.com/article"),
        ])
        crawler.fetch("example.com/article")
        call_count = len(session.calls)

        cached = crawler.get_cached_record("https://example.com/article?utm_source=test")

        self.assertIsNotNone(cached)
        self.assertEqual(cached.cache_status, "hit")
        self.assertEqual(len(session.calls), call_count)

    def test_cache_expiration(self):
        crawler, _ = self.make_crawler([
            FakeResponse(text="robots.txt"),
            FakeResponse(text="<article><p>Old cache</p></article>", url="https://example.com/article"),
        ], ttl=-1)
        record = crawler.fetch("example.com/article")
        self.assertEqual(record.extraction_status, "success")
        cached, status = crawler._cache_get("https://example.com/article")
        self.assertIsNone(cached)
        self.assertEqual(status, "expired")

    def test_malformed_html_is_empty_or_safe(self):
        crawler, _ = self.make_crawler([
            FakeResponse(text="robots.txt"),
            FakeResponse(text="<<<broken<html", url="https://example.com/broken"),
        ])
        record = crawler.fetch("example.com/broken")
        self.assertIn(record.extraction_status, {"empty", "success", "failed"})

    def test_robots_disallow(self):
        crawler, _ = self.make_crawler([
            FakeResponse(text="User-agent: *\nDisallow: /blocked", url="https://example.com/robots.txt"),
        ])
        record = crawler.fetch("example.com/blocked/article")
        self.assertEqual(record.extraction_status, "blocked")
        self.assertIn("robots.txt", record.reason)

    def test_private_network_url_blocked(self):
        crawler, _ = self.make_crawler([], resolver=lambda hostname: ["127.0.0.1"])
        record = crawler.fetch("internal.example.com/article")
        self.assertEqual(record.extraction_status, "failed")
        self.assertIn("private", record.reason)

    def test_unreachable_dns(self):
        crawler, _ = self.make_crawler([], resolver=lambda hostname: [])
        record = crawler.fetch("missing.example/article")
        self.assertEqual(record.extraction_status, "failed")
        self.assertIn("DNS", record.reason)


if __name__ == "__main__":
    unittest.main()
