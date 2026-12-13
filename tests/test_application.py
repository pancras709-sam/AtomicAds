import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import requests

from src.application import AtomicAdsApplication
from src.crawler import CrawlRecord, SafeCrawler
from src.url_parser import parse_url


class FakeResponse:
    def __init__(self, status=200, text="", url="https://example.com/article", headers=None):
        self.status_code = status
        self.text = text
        self.url = url
        self.headers = headers or {"Content-Type": "text/html"}
        self.history = []


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        if not self.responses:
            raise requests.ConnectionError("no mocked response")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class ApplicationIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.data_dir = Path(self.temp_dir.name) / "data"
        self.data_dir.mkdir()
        self.cache_path = self.data_dir / "crawl_cache.sqlite3"

    def tearDown(self):
        self.temp_dir.cleanup()

    def write_datasets(self, matches=(), misses=(), targets=(), match_column="url", miss_column="url", target_column="target"):
        pd.DataFrame({match_column: list(matches)}).to_csv(self.data_dir / "match_log.csv", index=False)
        pd.DataFrame({miss_column: list(misses)}).to_csv(self.data_dir / "miss_log.csv", index=False)
        pd.DataFrame({target_column: list(targets)}).to_csv(self.data_dir / "target_list.csv", index=False)

    @staticmethod
    def article_responses(urls):
        responses = []
        html = "<html><head><title>Homebuyer mortgage and kitchen renovation design</title></head>" \
               "<body><article><p>Homebuyers compare mortgage financing, kitchen renovation, " \
               "interior design, and new construction plans.</p></article></body></html>"
        for url in urls:
            domain = url.split("/")[2]
            responses.append(FakeResponse(status=404, url=f"https://{domain}/robots.txt"))
            responses.append(FakeResponse(text=html, url=url))
        return responses

    def test_complete_scoring_crawl_audit_and_json_workflow(self):
        matched = "https://example.com/mortgage/homebuyer/kitchen-renovation/interior-design/matched"
        missed = [
            f"https://example.com/mortgage/homebuyer/kitchen-renovation/interior-design/article-{index}"
            for index in range(3)
        ]
        urls = [matched, *missed]
        self.write_datasets(matches=[matched], misses=missed, targets=["example.com"])
        session = FakeSession(self.article_responses(urls))
        crawler = SafeCrawler(
            cache_path=str(self.cache_path),
            max_retries=0,
            min_domain_delay=0,
            session=session,
            resolver=lambda _hostname: ["93.184.216.34"],
        )
        app = AtomicAdsApplication(
            data_dir=self.data_dir,
            crawl_missing=True,
            max_crawl_urls=10,
            crawler=crawler,
            output_dir=self.data_dir / "submission",
        )

        report = app.run()
        report_path = self.data_dir / "phase6-report.json"
        app.write_json_report(report, report_path)
        saved_report = json.loads(report_path.read_text(encoding="utf-8"))

        self.assertEqual(report["errors"], [])
        self.assertEqual(report["scoring"]["unique_urls_scored"], 4)
        self.assertEqual(report["audit"]["matched_statistics"]["unique_urls"], 1)
        self.assertEqual(report["audit"]["missed_statistics"]["unique_urls"], 3)
        self.assertGreater(report["audit"]["recommendations_generated"], 0)
        self.assertTrue(any(item["recommendation_type"] == "domain" for item in report["audit"]["recommendations"]))
        self.assertEqual(report["crawling"]["fetch_attempts"], 4)
        self.assertEqual(len(session.calls), 8)
        self.assertEqual(saved_report["audit"]["recommendations_generated"], report["audit"]["recommendations_generated"])
        self.assertGreaterEqual(report["execution"]["elapsed_seconds"], 0)
        self.assertGreater(report["execution"]["peak_traced_memory_bytes"], 0)
        match_csv = pd.read_csv(self.data_dir / "submission" / "scored_matches.csv")
        miss_csv = pd.read_csv(self.data_dir / "submission" / "scored_misses.csv")
        recommendation_csv = pd.read_csv(self.data_dir / "submission" / "recommendations.csv")
        self.assertEqual(list(match_csv.columns), ["url", "score", "scored_from", "reason", "matched_target"])
        self.assertEqual(list(miss_csv.columns), ["url", "score", "scored_from", "reason"])
        self.assertEqual(list(recommendation_csv.columns), [
            "target", "action", "level", "score", "url_count", "sampled_count", "reason",
        ])
        self.assertEqual(len(match_csv), 1)
        self.assertEqual(len(miss_csv), 3)
        self.assertEqual(match_csv.iloc[0]["matched_target"], "example.com")
        self.assertEqual(match_csv.iloc[0]["scored_from"], "article_content")
        self.assertTrue({"site", "section", "page"}.issubset(set(recommendation_csv["level"])))

    def test_repeat_run_reuses_cache_and_replaces_deliverables(self):
        removed_url = (
            "https://example.com/mortgage/homebuyer/"
            "kitchen-renovation/interior-design/article-removed"
        )
        remaining_url = "https://example.com/recipe/pancakes/article-remaining"
        output_dir = self.data_dir / "submission"

        self.write_datasets(
            matches=[],
            misses=[removed_url, remaining_url],
            targets=["example.com"],
        )
        first_session = FakeSession(
            self.article_responses([removed_url, remaining_url])
        )
        first_crawler = SafeCrawler(
            cache_path=str(self.cache_path),
            max_retries=0,
            min_domain_delay=0,
            session=first_session,
            resolver=lambda _hostname: ["93.184.216.34"],
        )
        first_app = AtomicAdsApplication(
            data_dir=self.data_dir,
            crawl_missing=True,
            max_crawl_urls=10,
            crawler=first_crawler,
            output_dir=output_dir,
        )

        first_report = first_app.run()
        first_json_path = output_dir / "phase7_report.json"
        first_app.write_json_report(first_report, first_json_path)

        self.assertEqual(first_report["errors"], [])
        self.assertEqual(first_report["crawling"]["fetch_attempts"], 2)
        self.assertEqual(len(first_session.calls), 4)

        first_match_csv = pd.read_csv(output_dir / "scored_matches.csv")
        first_miss_csv = pd.read_csv(output_dir / "scored_misses.csv")
        first_recommendation_csv = pd.read_csv(output_dir / "recommendations.csv")
        self.assertEqual(set(first_miss_csv["url"]), {removed_url, remaining_url})
        self.assertEqual(len(first_match_csv), 0)

        self.write_datasets(
            matches=[],
            misses=[remaining_url],
            targets=["example.com"],
        )

        second_session = FakeSession([])
        second_crawler = SafeCrawler(
            cache_path=str(self.cache_path),
            max_retries=0,
            min_domain_delay=0,
            session=second_session,
            resolver=lambda _hostname: ["93.184.216.34"],
        )
        second_app = AtomicAdsApplication(
            data_dir=self.data_dir,
            crawl_missing=True,
            max_crawl_urls=10,
            crawler=second_crawler,
            output_dir=output_dir,
        )

        second_report = second_app.run()
        second_json_path = output_dir / "phase7_report.json"
        second_app.write_json_report(second_report, second_json_path)

        self.assertEqual(second_report["crawling"]["fetch_attempts"], 0)
        self.assertEqual(second_report["crawling"]["cache_hits"], 1)
        self.assertEqual(second_report["crawling"]["cache_misses"], 0)
        self.assertEqual(second_report["datasets"]["unique_urls"], 1)
        self.assertEqual(second_session.calls, [])

        second_match_csv = pd.read_csv(output_dir / "scored_matches.csv")
        second_miss_csv = pd.read_csv(output_dir / "scored_misses.csv")
        second_recommendation_csv = pd.read_csv(output_dir / "recommendations.csv")
        self.assertEqual(len(second_match_csv), 0)
        self.assertEqual(set(second_miss_csv["url"]), {remaining_url})
        self.assertNotIn(removed_url, set(second_miss_csv["url"]))
        self.assertEqual(
            list(second_recommendation_csv.columns),
            ["target", "action", "level", "score", "url_count", "sampled_count", "reason"],
        )
        self.assertEqual(len(second_recommendation_csv), 0)

        saved_second_report = json.loads(second_json_path.read_text(encoding="utf-8"))
        self.assertEqual(saved_second_report["datasets"]["unique_urls"], 1)
        self.assertEqual(saved_second_report["crawling"]["fetch_attempts"], 0)
        self.assertEqual(saved_second_report["crawling"]["cache_hits"], 1)
        self.assertEqual(saved_second_report["crawling"]["cache_misses"], 0)
        self.assertEqual(saved_second_report["deliverables"]["recommendations.csv"]["rows"], 0)

    def test_crawl_budget_limits_uncached_url_fetches(self):
        urls = [
            "https://example.com/mortgage/homebuyer/article-1",
            "https://example.com/mortgage/homebuyer/article-2",
            "https://example.com/mortgage/homebuyer/article-3",
        ]
        output_dir = self.data_dir / "submission"
        self.write_datasets(
            matches=[],
            misses=urls,
            targets=["example.com"],
        )

        session = FakeSession(
            [
                FakeResponse(status=404, url="https://example.com/robots.txt"),
                FakeResponse(
                    text=(
                        "<html><head><title>Homebuyer mortgage article</title></head>"
                        "<body><article><p>Mortgage financing and home buying guide.</p></article></body></html>"
                    ),
                    url=urls[0],
                ),
            ]
        )
        crawler = SafeCrawler(
            cache_path=str(self.cache_path),
            max_retries=0,
            min_domain_delay=0,
            session=session,
            resolver=lambda hostname: ["93.184.216.34"],
        )
        app = AtomicAdsApplication(
            data_dir=self.data_dir,
            crawl_missing=True,
            max_crawl_urls=1,
            crawler=crawler,
            output_dir=output_dir,
        )

        report = app.run()
        json_path = output_dir / "phase7_report.json"
        app.write_json_report(report, json_path)

        self.assertEqual(report["errors"], [])
        self.assertEqual(report["crawling"]["fetch_attempts"], 1)
        self.assertEqual(report["crawling"]["skipped_by_budget"], 2)
        self.assertEqual(report["crawling"]["cache_hits"], 0)
        self.assertEqual(
            session.calls,
            [
                "https://example.com/robots.txt",
                urls[0],
            ],
        )
        self.assertNotIn(urls[1], session.calls)
        self.assertNotIn(urls[2], session.calls)

        miss_csv = pd.read_csv(output_dir / "scored_misses.csv")
        recommendation_csv = pd.read_csv(output_dir / "recommendations.csv")
        saved_report = json.loads(json_path.read_text(encoding="utf-8"))

        self.assertEqual(set(miss_csv["url"]), set(urls))
        self.assertEqual(
            list(recommendation_csv.columns),
            ["target", "action", "level", "score", "url_count", "sampled_count", "reason"],
        )
        self.assertEqual(saved_report["crawling"]["fetch_attempts"], 1)
        self.assertEqual(saved_report["crawling"]["skipped_by_budget"], 2)
        self.assertEqual(saved_report["crawling"]["cache_hits"], 0)

    def test_empty_datasets_and_missing_cache_are_nonfatal(self):
        self.write_datasets()
        report = AtomicAdsApplication(data_dir=self.data_dir).run()
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["scoring"]["unique_urls_scored"], 0)
        self.assertEqual(report["audit"]["total_urls_analyzed"], 0)
        self.assertTrue(any("cache not found" in warning for warning in report["datasets"]["warnings"]))

    def test_duplicate_and_malformed_urls_are_counted_and_isolated(self):
        first = "https://example.com/kitchen?utm_source=one"
        duplicate = "https://example.com/kitchen?utm_source=two"
        self.write_datasets(matches=[first, duplicate, "not a valid URL", ""], targets=[])
        with patch("src.application.parse_url", wraps=parse_url) as parse_spy:
            report = AtomicAdsApplication(
                data_dir=self.data_dir,
                output_dir=self.data_dir / "submission",
            ).run()
        self.assertEqual(report["datasets"]["unique_urls"], 1)
        self.assertEqual(report["datasets"]["duplicate_url_references"], 1)
        self.assertEqual(report["datasets"]["malformed_log_urls"], 2)
        self.assertEqual(report["audit"]["matched_statistics"]["unique_urls"], 1)
        self.assertEqual(report["audit"]["invalid_url_records"], 2)
        self.assertEqual(report["errors"], [])
        self.assertEqual(parse_spy.call_count, 3)
        scored_matches = pd.read_csv(self.data_dir / "submission" / "scored_matches.csv")
        self.assertEqual(len(scored_matches), 3)

    def test_missing_dataset_and_required_column_are_reported(self):
        pd.DataFrame({"wrong": ["https://example.com/home"]}).to_csv(self.data_dir / "match_log.csv", index=False)
        pd.DataFrame({"url": []}).to_csv(self.data_dir / "miss_log.csv", index=False)

        report = AtomicAdsApplication(data_dir=self.data_dir).run()

        stages = {error["stage"] for error in report["errors"]}
        self.assertIn("dataset_schema", stages)
        self.assertIn("dataset_load", stages)
        self.assertEqual(report["audit"]["total_urls_analyzed"], 0)

    def test_cached_hit_is_reused_and_only_cache_miss_is_fetched(self):
        cached_url = "https://example.com/mortgage/homebuyer/kitchen-renovation/interior-design/cached"
        missing_url = "https://example.com/mortgage/homebuyer/kitchen-renovation/interior-design/missing"
        self.write_datasets(matches=[cached_url], misses=[missing_url])
        session = FakeSession(self.article_responses([missing_url]))
        crawler = SafeCrawler(
            cache_path=str(self.cache_path),
            max_retries=0,
            min_domain_delay=0,
            session=session,
            resolver=lambda _hostname: ["93.184.216.34"],
        )
        crawler._cache_put(CrawlRecord(
            original_url=cached_url,
            normalized_url=cached_url,
            canonical_url=cached_url,
            domain="example.com",
            title="Cached homebuyer mortgage renovation",
            extracted_text="Homebuyers compare mortgage and kitchen renovation design plans.",
            publication_date=None,
            fetch_timestamp=datetime.now(timezone.utc).isoformat(),
            http_status=200,
            extraction_status="success",
            cache_status="stored",
        ))

        report = AtomicAdsApplication(
            data_dir=self.data_dir,
            crawl_missing=True,
            max_crawl_urls=10,
            crawler=crawler,
        ).run()

        self.assertEqual(report["crawling"]["cache_hits"], 1)
        self.assertEqual(report["crawling"]["cache_misses"], 1)
        self.assertEqual(report["crawling"]["fetch_attempts"], 1)
        self.assertEqual(len(session.calls), 2)

    def test_expired_cache_record_is_not_used(self):
        url = "https://example.com/mortgage/homebuyer/kitchen-renovation/interior-design/stale"
        self.write_datasets(misses=[url])
        crawler = SafeCrawler(
            cache_path=str(self.cache_path),
            cache_ttl_seconds=-1,
            session=FakeSession([]),
            resolver=lambda _hostname: ["93.184.216.34"],
        )
        crawler._cache_put(CrawlRecord(
            original_url=url,
            normalized_url=url,
            canonical_url=url,
            domain="example.com",
            title="Stale homebuyer mortgage renovation",
            extracted_text="Homebuyers compare mortgage and kitchen renovation designs.",
            publication_date=None,
            fetch_timestamp=datetime.now(timezone.utc).isoformat(),
            http_status=200,
            extraction_status="success",
            cache_status="stored",
        ))

        report = AtomicAdsApplication(data_dir=self.data_dir, crawler=crawler).run()

        self.assertEqual(report["crawling"]["cache_records_loaded"], 0)
        self.assertEqual(report["audit"]["insufficient_evidence"]["count"], 1)
        self.assertTrue(any("expired SQLite cache record" in warning for warning in report["datasets"]["warnings"]))

    def test_failed_crawl_is_reported_without_aborting_audit(self):
        url = "https://example.com/mortgage/homebuyer/kitchen-renovation/interior-design/article"
        self.write_datasets(misses=[url])
        session = FakeSession([
            FakeResponse(status=404, url="https://example.com/robots.txt"),
            requests.ConnectionError("offline"),
        ])
        crawler = SafeCrawler(
            cache_path=str(self.cache_path),
            max_retries=0,
            min_domain_delay=0,
            session=session,
            resolver=lambda _hostname: ["93.184.216.34"],
        )

        report = AtomicAdsApplication(
            data_dir=self.data_dir,
            crawl_missing=True,
            crawler=crawler,
        ).run()

        self.assertEqual(report["crawling"]["failed_fetches"], 1)
        self.assertIn("connection error", report["crawling"]["failures"][0]["reason"])
        self.assertEqual(report["audit"]["total_urls_analyzed"], 1)
        self.assertEqual(report["errors"], [])

    def test_empty_extracted_content_is_insufficient_not_fatal(self):
        url = "https://example.com/mortgage/homebuyer/article"
        self.write_datasets(misses=[url])
        session = FakeSession([
            FakeResponse(status=404, url="https://example.com/robots.txt"),
            FakeResponse(text="<html><body><div></div></body></html>", url=url),
        ])
        crawler = SafeCrawler(
            cache_path=str(self.cache_path),
            max_retries=0,
            min_domain_delay=0,
            session=session,
            resolver=lambda _hostname: ["93.184.216.34"],
        )

        report = AtomicAdsApplication(
            data_dir=self.data_dir,
            crawl_missing=True,
            crawler=crawler,
        ).run()

        self.assertEqual(report["crawling"]["failed_fetches"], 0)
        self.assertEqual(report["audit"]["insufficient_evidence"]["count"], 1)
        self.assertEqual(report["errors"], [])

    def test_corrupt_database_is_reported_and_application_continues(self):
        url = "https://example.com/mortgage/homebuyer"
        self.write_datasets(misses=[url])
        self.cache_path.write_bytes(b"not a sqlite database")

        report = AtomicAdsApplication(data_dir=self.data_dir).run()

        self.assertTrue(any(error["stage"] == "cache_read" for error in report["errors"]))
        self.assertEqual(report["audit"]["total_urls_analyzed"], 1)


if __name__ == "__main__":
    unittest.main()