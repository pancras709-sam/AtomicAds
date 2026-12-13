"""Integrated application workflow for scoring, crawling, and auditing URLs."""

from __future__ import annotations

import argparse
import json
import sqlite3
import time
import tracemalloc
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import pandas as pd

from .auditor import AuditEngine
from .crawler import SafeCrawler
from .deliverables import (
    RECOMMENDATION_COLUMNS,
    SCORED_MATCH_COLUMNS,
    SCORED_MISS_COLUMNS,
    build_recommendation_rows,
    build_scored_rows,
    summarize_recommendations,
    write_csv,
)
from .relevance_scorer import RelevanceResult, RelevanceScorer
from .target_matcher import URLTargetMatcher
from .url_parser import InvalidURLError, ParsedURL, parse_url


EXPECTED_COLUMNS = {
    "match_log.csv": "url",
    "miss_log.csv": "url",
    "target_list.csv": "target",
}
CACHE_TTL_SECONDS = 7 * 24 * 60 * 60


class AtomicAdsApplication:
    """Run the project pipeline and return a JSON-serializable end-to-end report."""

    def __init__(
        self,
        data_dir: str | Path = "data",
        cache_path: Optional[str | Path] = None,
        crawl_missing: bool = False,
        max_crawl_urls: int = 100,
        crawler: Optional[SafeCrawler] = None,
        output_dir: Optional[str | Path] = None,
    ):
        self.data_dir = Path(data_dir)
        if cache_path is not None:
            self.cache_path = Path(cache_path)
        elif crawler is not None:
            self.cache_path = Path(crawler.cache_path)
        else:
            self.cache_path = self.data_dir / "crawl_cache.sqlite3"
        self.crawl_missing = crawl_missing
        self.max_crawl_urls = max(0, int(max_crawl_urls))
        self.crawler = crawler
        self.output_dir = Path(output_dir) if output_dir is not None else None

    def _load_dataset(
        self,
        filename: str,
        required_column: str,
        errors: list[dict[str, str]],
        warnings: list[str],
    ) -> pd.DataFrame:
        path = self.data_dir / filename
        if not path.is_file():
            errors.append({"stage": "dataset_load", "message": f"Missing CSV file: {path}"})
            return pd.DataFrame(columns=[required_column])
        try:
            frame = pd.read_csv(path)
        except pd.errors.EmptyDataError:
            warnings.append(f"{filename} is empty; using an empty dataset.")
            return pd.DataFrame(columns=[required_column])
        except (OSError, UnicodeError, pd.errors.ParserError, ValueError) as exc:
            errors.append({"stage": "dataset_load", "message": f"Could not read {path}: {exc}"})
            return pd.DataFrame(columns=[required_column])

        if required_column not in frame.columns:
            errors.append({
                "stage": "dataset_schema",
                "message": f"{filename} is missing required column '{required_column}'.",
            })
            return pd.DataFrame(columns=[required_column])
        return frame

    @staticmethod
    def _read_cache(
        path: Path,
        errors: list[dict[str, str]],
        warnings: list[str],
        cache_ttl_seconds: int = CACHE_TTL_SECONDS,
    ) -> list[dict[str, object]]:
        if not path.exists():
            warnings.append(f"SQLite cache not found at {path}; continuing without cached article content.")
            return []

        connection: Optional[sqlite3.Connection] = None
        try:
            connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
            table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'crawl_cache'"
            ).fetchone()
            if table is None:
                warnings.append("SQLite cache has no crawl_cache table; continuing without cached article content.")
                return []
            rows = connection.execute("SELECT record_json, fetched_at FROM crawl_cache").fetchall()
        except sqlite3.Error as exc:
            errors.append({"stage": "cache_read", "message": f"Could not read SQLite cache {path}: {exc}"})
            return []
        finally:
            if connection is not None:
                connection.close()

        records: list[dict[str, object]] = []
        malformed_rows = 0
        stale_rows = 0
        now = datetime.now(timezone.utc)
        for record_json, fetched_at in rows:
            try:
                record = json.loads(record_json)
            except (json.JSONDecodeError, TypeError):
                malformed_rows += 1
                continue
            try:
                timestamp = datetime.fromisoformat(str(fetched_at).replace("Z", "+00:00"))
                if timestamp.tzinfo is None:
                    timestamp = timestamp.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                malformed_rows += 1
                continue
            if now - timestamp > timedelta(seconds=max(0, cache_ttl_seconds)):
                stale_rows += 1
                continue
            if isinstance(record, dict) and isinstance(record.get("normalized_url"), str):
                records.append(record)
            else:
                malformed_rows += 1
        if malformed_rows:
            warnings.append(f"Skipped {malformed_rows} malformed SQLite cache record(s).")
        if stale_rows:
            warnings.append(f"Skipped {stale_rows} expired SQLite cache record(s).")
        return records

    @staticmethod
    def _prepare_urls(
        match_df: pd.DataFrame,
        miss_df: pd.DataFrame,
        target_df: pd.DataFrame,
    ) -> tuple[dict[str, Optional[ParsedURL]], dict[str, ParsedURL], list[str], set[str], int, int]:
        parsed_by_input: dict[str, Optional[ParsedURL]] = {}
        parsed_by_normalized: dict[str, ParsedURL] = {}
        log_normalized_urls: list[str] = []
        seen_log_normalized_urls: set[str] = set()
        log_url_inputs: set[str] = set()
        valid_log_occurrences = 0
        malformed_log_records = 0

        def remember(value: object, is_log_record: bool) -> None:
            nonlocal valid_log_occurrences, malformed_log_records
            if not isinstance(value, str) or not value.strip():
                if is_log_record:
                    malformed_log_records += 1
                return
            if is_log_record:
                log_url_inputs.add(value)
            if value not in parsed_by_input:
                try:
                    parsed_by_input[value] = parse_url(value)
                except (InvalidURLError, ValueError, TypeError):
                    parsed_by_input[value] = None
            parsed = parsed_by_input[value]
            if parsed is None:
                if is_log_record:
                    malformed_log_records += 1
                return
            if is_log_record:
                valid_log_occurrences += 1
                if parsed.normalized not in seen_log_normalized_urls:
                    log_normalized_urls.append(parsed.normalized)
                    seen_log_normalized_urls.add(parsed.normalized)
            parsed_by_normalized.setdefault(parsed.normalized, parsed)

        for frame in (match_df, miss_df):
            if "url" in frame.columns:
                for value in frame["url"]:
                    remember(value, True)
        if "target" in target_df.columns:
            for value in target_df["target"]:
                remember(value, False)
        return (
            parsed_by_input,
            parsed_by_normalized,
            log_normalized_urls,
            log_url_inputs,
            valid_log_occurrences,
            malformed_log_records,
        )

    def _crawl_urls(
        self,
        normalized_urls: dict[str, ParsedURL],
        cache_records: list[dict[str, object]],
        errors: list[dict[str, str]],
    ) -> tuple[list[dict[str, object]], dict[str, object]]:
        records_by_url = {
            str(record["normalized_url"]): record
            for record in cache_records
            if isinstance(record.get("normalized_url"), str)
        }
        stats: dict[str, object] = {
            "enabled": self.crawl_missing,
            "cache_records_loaded": len(records_by_url),
            "cache_hits": 0,
            "cache_misses": 0,
            "fetch_attempts": 0,
            "cached_article_pages_reused": sum(
                url in records_by_url and records_by_url[url].get("extraction_status") == "success"
                for url in normalized_urls
            ),
            "pages_fetched_successfully": 0,
            "failed_fetches": 0,
            "skipped_by_budget": 0,
            "max_crawl_urls": self.max_crawl_urls,
            "failures": [],
        }
        if not self.crawl_missing:
            stats["cache_hits"] = sum(url in records_by_url for url in normalized_urls)
            stats["cache_misses"] = max(0, len(normalized_urls) - int(stats["cache_hits"]))
            return list(records_by_url.values()), stats

        try:
            crawler = self.crawler or SafeCrawler(cache_path=str(self.cache_path))
        except (OSError, sqlite3.Error, ValueError) as exc:
            errors.append({"stage": "crawler_init", "message": f"Could not initialize crawler: {exc}"})
            stats["cache_misses"] = len(normalized_urls)
            stats["failed_fetches"] = len(normalized_urls)
            return list(records_by_url.values()), stats

        attempted = 0
        for normalized, parsed in normalized_urls.items():
            try:
                cached = crawler.get_cached_record(parsed.original)
            except (OSError, sqlite3.Error, ValueError) as exc:
                errors.append({"stage": "cache_lookup", "message": f"{normalized}: {exc}"})
                stats["failed_fetches"] += 1
                continue
            if cached is not None:
                records_by_url[normalized] = cached.to_dict()
                stats["cache_hits"] += 1
                if cached.extraction_status == "success":
                    stats["cached_article_pages_reused"] += 1
                continue

            stats["cache_misses"] += 1
            records_by_url.pop(normalized, None)
            if attempted >= self.max_crawl_urls:
                stats["skipped_by_budget"] += 1
                continue
            attempted += 1
            stats["fetch_attempts"] += 1
            try:
                record = crawler.fetch(parsed.original)
                records_by_url[normalized] = record.to_dict()
                if record.extraction_status == "success":
                    stats["pages_fetched_successfully"] += 1
                if record.extraction_status in {"failed", "blocked"}:
                    stats["failed_fetches"] += 1
                    failures = stats["failures"]
                    failures.append({"url": parsed.original, "reason": record.reason or record.extraction_status})
            except Exception as exc:
                stats["failed_fetches"] += 1
                failures = stats["failures"]
                failures.append({"url": parsed.original, "reason": str(exc)})

        stats["failures"] = stats["failures"][:20]
        return list(records_by_url.values()), stats

    @staticmethod
    def _score_summary(score_cache: dict[str, RelevanceResult]) -> dict[str, object]:
        results = list(score_cache.values())
        confidence_counts = Counter(result.confidence for result in results)
        score_bands = Counter(
            "low" if result.score < 40 else "medium" if result.score < 70 else "high"
            for result in results
        )
        return {
            "unique_urls_scored": len(results),
            "mean_score": round(sum(result.score for result in results) / len(results), 2) if results else 0.0,
            "score_bands": dict(score_bands),
            "confidence_counts": dict(confidence_counts),
        }

    @staticmethod
    def _label_score_distributions(
        analyzed: list[dict[str, object]],
    ) -> dict[str, dict[str, object]]:
        result = {}
        for label in ("matched", "missed"):
            bands = {
                "low": {"url_count": 0, "sampled_count": 0},
                "borderline": {"url_count": 0, "sampled_count": 0},
                "high": {"url_count": 0, "sampled_count": 0},
            }
            score_weighted_sum = 0
            sampled_total = 0
            url_count = 0
            for record in analyzed:
                if label not in record["labels"] or not record["domain"]:
                    continue
                score = int(record["score"])
                sampled_count = int(record["sampled_counts"].get(label, 1))
                band = "low" if score < 40 else "borderline" if score < 70 else "high"
                bands[band]["url_count"] += 1
                bands[band]["sampled_count"] += sampled_count
                score_weighted_sum += score * sampled_count
                sampled_total += sampled_count
                url_count += 1
            result[label] = {
                "url_count": url_count,
                "sampled_count": sampled_total,
                "sampled_weighted_mean_score": round(score_weighted_sum / sampled_total, 2) if sampled_total else 0.0,
                "bands": bands,
            }
        return result

    @staticmethod
    def _content_score_agreement(
        analyzed: list[dict[str, object]],
        score_cache: dict[str, RelevanceResult],
    ) -> dict[str, object]:
        comparisons = []
        for record in analyzed:
            if not record["evidence_available"]:
                continue
            url_result = score_cache.get(str(record["normalized_url"]))
            if url_result is None:
                continue
            comparisons.append({
                "url": record["url"],
                "title": record["title"],
                "url_only_score": url_result.score,
                "article_content_score": record["score"],
                "absolute_score_delta": abs(url_result.score - int(record["score"])),
            })
        return {
            "articles_with_content": len(comparisons),
            "exact_score_agreements": sum(
                item["absolute_score_delta"] == 0 for item in comparisons
            ),
            "mean_absolute_score_delta": round(
                sum(item["absolute_score_delta"] for item in comparisons) / len(comparisons), 2
            ) if comparisons else None,
            "examples": comparisons[:10],
            "note": "Agreement is descriptive only; cached content coverage is limited and is not an independent relevance label.",
        }

    @staticmethod
    def write_json_report(report: dict[str, object], output_path: str | Path) -> Path:
        destination = Path(output_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(destination.name + ".tmp")
        temporary.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        temporary.replace(destination)
        return destination

    def run(self) -> dict[str, object]:
        started = time.perf_counter()
        started_tracing = not tracemalloc.is_tracing()
        if started_tracing:
            tracemalloc.start()

        errors: list[dict[str, str]] = []
        warnings: list[str] = []
        datasets = {
            filename: self._load_dataset(filename, required, errors, warnings)
            for filename, required in EXPECTED_COLUMNS.items()
        }
        match_df = datasets["match_log.csv"]
        miss_df = datasets["miss_log.csv"]
        target_df = datasets["target_list.csv"]
        (
            parsed_by_input,
            parsed_by_normalized,
            log_normalized_urls,
            log_url_inputs,
            valid_log_occurrences,
            malformed_count,
        ) = self._prepare_urls(match_df, miss_df, target_df)

        try:
            scorer = RelevanceScorer(
                match_df,
                miss_df,
                target_df,
                parsed_url_cache=parsed_by_input,
            )
        except Exception as exc:
            errors.append({"stage": "scoring_setup", "message": str(exc)})
            scorer = RelevanceScorer()

        score_cache = {
            normalized: scorer.score_parsed(parsed_by_normalized[normalized])
            for normalized in log_normalized_urls
        }
        for raw_url in log_url_inputs:
            parsed = parsed_by_input[raw_url]
            if parsed is None:
                key = "invalid:" + raw_url.strip()
                score_cache.setdefault(key, scorer.score(raw_url))

        cache_ttl_seconds = getattr(self.crawler, "cache_ttl_seconds", CACHE_TTL_SECONDS)
        cache_records = self._read_cache(self.cache_path, errors, warnings, cache_ttl_seconds)
        log_parsed_urls = {url: parsed_by_normalized[url] for url in log_normalized_urls}
        crawl_records, crawl_stats = self._crawl_urls(log_parsed_urls, cache_records, errors)
        target_matcher = URLTargetMatcher(target_df["target"].tolist() if "target" in target_df.columns else [])
        audit_engine = AuditEngine(
            match_df=match_df,
            miss_df=miss_df,
            target_df=target_df,
            crawl_records=crawl_records,
            scorer=scorer,
            parsed_url_cache=parsed_by_input,
            score_cache=score_cache,
        )
        try:
            analyzed, invalid_count = audit_engine.analyze()
            audit = audit_engine.build_report(analyzed, invalid_count)
        except Exception as exc:
            errors.append({"stage": "audit", "message": str(exc)})
            audit = {"error": str(exc), "recommendations": [], "recommendations_generated": 0}
            analyzed = []

        analyzed_by_url = {str(record["normalized_url"]): record for record in analyzed}
        scored_matches = build_scored_rows(
            match_df, parsed_by_input, score_cache, analyzed_by_url, target_matcher
        )
        scored_misses = build_scored_rows(
            miss_df, parsed_by_input, score_cache, analyzed_by_url
        )
        recommendation_rows = build_recommendation_rows(audit.get("recommendations", []), analyzed)

        deliverables = {
            "scored_matches.csv": {"columns": SCORED_MATCH_COLUMNS, "rows": len(scored_matches)},
            "scored_misses.csv": {"columns": SCORED_MISS_COLUMNS, "rows": len(scored_misses)},
            "recommendations.csv": {
                "columns": RECOMMENDATION_COLUMNS,
                **summarize_recommendations(recommendation_rows),
            },
        }
        if self.output_dir is not None:
            paths = {
                "scored_matches.csv": write_csv(self.output_dir / "scored_matches.csv", scored_matches, SCORED_MATCH_COLUMNS),
                "scored_misses.csv": write_csv(self.output_dir / "scored_misses.csv", scored_misses, SCORED_MISS_COLUMNS),
                "recommendations.csv": write_csv(self.output_dir / "recommendations.csv", recommendation_rows, RECOMMENDATION_COLUMNS),
            }
            for filename, path in paths.items():
                deliverables[filename]["path"] = str(path)

        target_counts = Counter(
            str(row["matched_target"]) for row in scored_matches if row.get("matched_target")
        )
        matched_target_rows = sum(bool(row.get("matched_target")) for row in scored_matches)

        current_memory, peak_memory = tracemalloc.get_traced_memory()
        if started_tracing:
            tracemalloc.stop()
        elapsed = time.perf_counter() - started

        return {
            "application": "atomic-ads",
            "datasets": {
                "rows_loaded": {filename: len(frame) for filename, frame in datasets.items()},
                "unique_urls": len(log_normalized_urls),
                "duplicate_url_references": max(0, valid_log_occurrences - len(log_normalized_urls)),
                "malformed_log_urls": malformed_count,
                "warnings": warnings,
            },
            "scoring": self._score_summary(score_cache),
            "score_distributions": self._label_score_distributions(analyzed),
            "url_content_score_agreement": self._content_score_agreement(analyzed, score_cache),
            "target_matching": {
                "scored_match_rows": len(scored_matches),
                "matched_target_rows": matched_target_rows,
                "unmatched_target_rows": len(scored_matches) - matched_target_rows,
                "most_specific_targets": [
                    {"target": target, "rows": count}
                    for target, count in target_counts.most_common(10)
                ],
                "rule": "Exact hostname; exact URL or slash-boundary path descendant; longest matching path wins.",
            },
            "crawling": crawl_stats,
            "audit": audit,
            "deliverables": deliverables,
            "errors": errors,
            "execution": {
                "elapsed_seconds": round(elapsed, 4),
                "current_traced_memory_bytes": current_memory,
                "peak_traced_memory_bytes": peak_memory,
            },
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Atomic Ads scoring, crawl-cache, audit, and recommendation pipeline.")
    parser.add_argument("--data-dir", default="data", help="Directory containing CSV datasets and the SQLite cache.")
    parser.add_argument("--cache-path", help="Override the SQLite cache path.")
    parser.add_argument("--output-dir", default="outputs", help="Directory for the required CSV deliverables and default JSON report.")
    parser.add_argument("--output", help="Override the default JSON report path inside --output-dir.")
    parser.add_argument("--crawl-missing", action="store_true", help="Crawl URLs not found in the fresh cache.")
    parser.add_argument("--max-crawl-urls", type=int, default=100, help="Maximum URLs to fetch when crawling is enabled.")
    arguments = parser.parse_args()

    application = AtomicAdsApplication(
        data_dir=arguments.data_dir,
        cache_path=arguments.cache_path,
        crawl_missing=arguments.crawl_missing,
        max_crawl_urls=arguments.max_crawl_urls,
        output_dir=arguments.output_dir,
    )
    report = application.run()
    report_path = Path(arguments.output) if arguments.output else Path(arguments.output_dir) / "phase7_report.json"
    application.write_json_report(report, report_path)
    print(json.dumps({
        "report": str(report_path),
        "deliverables": report["deliverables"],
        "errors": report["errors"],
        "execution": report["execution"],
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()