"""Read-only auditing and explainable recommendations for URL match logs."""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable, Mapping, Optional

import pandas as pd

from .relevance_scorer import NEGATIVE_TERMS, POSITIVE_TERMS, RelevanceResult, RelevanceScorer
from .url_parser import InvalidURLError, ParsedURL, parse_url


TOPIC_TERMS = {
    "bathroom", "bedroom", "construction", "decor", "decorating", "design",
    "furniture", "garden", "gardening", "housing", "homebuyer", "interior",
    "kitchen", "landscaping", "mortgage", "remodel", "remodeling", "reno",
    "renovation", "relocation", "floor", "plans", "patio", "outdoor",
}
MIN_TOPIC_ARTICLES = 3
MIN_DOMAIN_ARTICLES = 3
ARTICLE_RECOMMENDATION_SCORE = 70
FALSE_POSITIVE_SCORE = 35
FALSE_NEGATIVE_SCORE = 70
REPORT_EXAMPLE_LIMIT = 20
RECOMMENDATION_EXAMPLE_LIMIT = 5


class AuditEngine:
    """Audit match/miss history using URL signals and existing cached article text."""

    def __init__(
        self,
        match_df: Optional[pd.DataFrame] = None,
        miss_df: Optional[pd.DataFrame] = None,
        target_df: Optional[pd.DataFrame] = None,
        crawl_records: Optional[Iterable[Mapping[str, object]]] = None,
        cache_path: Optional[str | Path] = None,
        scorer: Optional[RelevanceScorer] = None,
        parsed_url_cache: Optional[Mapping[str, Optional[ParsedURL]]] = None,
        score_cache: Optional[Mapping[str, RelevanceResult]] = None,
    ):
        self.match_df = match_df if match_df is not None else pd.DataFrame(columns=["url"])
        self.miss_df = miss_df if miss_df is not None else pd.DataFrame(columns=["url"])
        self.target_df = target_df if target_df is not None else pd.DataFrame(columns=["target"])
        self.scorer = scorer or RelevanceScorer(self.match_df, self.miss_df, self.target_df)
        self.parsed_url_cache = parsed_url_cache or {}
        self.score_cache = score_cache or {}
        self.cache_path = Path(cache_path) if cache_path is not None else None
        self.crawl_records = list(crawl_records) if crawl_records is not None else None

    @classmethod
    def from_files(cls, data_dir: str | Path = "data") -> "AuditEngine":
        directory = Path(data_dir)
        return cls(
            match_df=pd.read_csv(directory / "match_log.csv"),
            miss_df=pd.read_csv(directory / "miss_log.csv"),
            target_df=pd.read_csv(directory / "target_list.csv"),
            cache_path=directory / "crawl_cache.sqlite3",
        )

    def _load_crawl_records(self) -> dict[str, dict[str, object]]:
        if self.crawl_records is not None:
            records = self.crawl_records
        elif self.cache_path is not None and self.cache_path.exists():
            try:
                uri = self.cache_path.resolve().as_uri() + "?mode=ro"
                connection = sqlite3.connect(uri, uri=True)
                try:
                    rows = connection.execute(
                        "SELECT record_json FROM crawl_cache"
                    ).fetchall()
                finally:
                    connection.close()
                records = [json.loads(row[0]) for row in rows]
            except (sqlite3.Error, OSError, json.JSONDecodeError):
                records = []
        else:
            records = []

        by_url: dict[str, dict[str, object]] = {}
        for record in records:
            normalized = record.get("normalized_url")
            if not isinstance(normalized, str) or not normalized:
                continue
            by_url[normalized] = dict(record)
        return by_url

    @staticmethod
    def _sampled_count(value: object) -> int:
        try:
            count = int(float(value))
        except (TypeError, ValueError, OverflowError):
            return 1
        return count if count > 0 else 1

    def _records(self) -> tuple[dict[str, dict[str, object]], int]:
        records: dict[str, dict[str, object]] = {}
        invalid_count = 0
        for label, frame in (("matched", self.match_df), ("missed", self.miss_df)):
            if "url" not in frame.columns:
                continue
            for _, row in frame.iterrows():
                value = row.get("url")
                if not isinstance(value, str) or not value.strip():
                    invalid_count += 1
                    continue
                try:
                    if value in self.parsed_url_cache:
                        parsed = self.parsed_url_cache[value]
                        if parsed is None:
                            raise InvalidURLError("URL was rejected during application normalization")
                    else:
                        parsed = parse_url(value)
                    key = parsed.normalized
                except (InvalidURLError, ValueError, TypeError):
                    invalid_count += 1
                    key = "invalid:" + value.strip()
                    parsed = None

                item = records.setdefault(key, {
                    "url": value.strip(),
                    "normalized_url": key,
                    "labels": set(),
                    "sampled_counts": Counter(),
                    "parsed": parsed,
                })
                item["labels"].add(label)
                item["sampled_counts"][label] += self._sampled_count(row.get("sampled_count", 1))
        return records, invalid_count

    @staticmethod
    def _terms(value: str) -> set[str]:
        return set(re.findall(r"[a-z0-9]+", value.lower()))

    @staticmethod
    def _confidence(
        content_available: bool,
        content_positive: set[str],
        content_negative: set[str],
        url_positive: set[str],
        url_negative: set[str],
    ) -> str:
        if content_available:
            positive_strength = len(content_positive - content_negative)
            negative_strength = len(content_negative - content_positive)
            if max(positive_strength, negative_strength) >= 3:
                return "high"
            if max(positive_strength, negative_strength) >= 1:
                return "medium"
            return "low"

        direct_signals = url_positive | url_negative
        if len(direct_signals) >= 3:
            return "medium"
        return "low"

    def _analyze_record(
        self,
        item: dict[str, object],
        crawl_by_url: Mapping[str, dict[str, object]],
    ) -> dict[str, object]:
        url = str(item["url"])
        parsed = item["parsed"]
        labels = sorted(item["labels"])
        conflict = len(labels) > 1
        crawl = crawl_by_url.get(str(item["normalized_url"]), {})
        title = str(crawl.get("title") or "")
        extracted_text = str(crawl.get("extracted_text") or "")
        extraction_status = str(crawl.get("extraction_status") or "unavailable")
        content_available = extraction_status == "success" and bool(title or extracted_text.strip())

        if parsed is None:
            url_terms: set[str] = set()
            domain = ""
            score_result = self.score_cache.get(str(item["normalized_url"])) or self.scorer.score(url)
        else:
            url_terms = set(parsed.meaningful_tokens)
            domain = parsed.domain
            score_result = self.score_cache.get(str(item["normalized_url"]))
            if score_result is None:
                score_result = self.scorer.score_parsed(parsed)

        if content_available:
            content_terms = self._terms(title + " " + extracted_text[:5000])
        else:
            content_terms = set()
        effective_content_positive = set(
            self.scorer._effective_positive_matches(content_terms, domain)
        )
        url_positive = url_terms.intersection(POSITIVE_TERMS)
        url_negative = url_terms.intersection(NEGATIVE_TERMS)
        if parsed is None:
            effective_url_positive: set[str] = set()
        else:
            effective_url_positive = set(
                self.scorer._effective_positive_matches(
                    parsed.meaningful_tokens,
                    parsed.domain,
                )
            )
        content_positive = content_terms.intersection(POSITIVE_TERMS)
        content_negative = content_terms.intersection(NEGATIVE_TERMS)

        additional_positive = content_positive - url_positive
        additional_negative = content_negative - url_negative
        score = max(0, min(100, score_result.score + min(15, 5 * len(additional_positive))
                            - min(35, 5 * len(additional_negative))))
        confidence = self._confidence(
            content_available,
            content_positive,
            content_negative,
            url_positive,
            url_negative,
        )
        content_polarity = len(content_positive - content_negative) - len(content_negative - content_positive)
        conflict_reason = "Conflicting match and miss labels; excluded from error flags and recommendations."
        reason = score_result.reason
        if content_available:
            reason += " Cached article title/text signals: "
            reason += ", ".join(sorted(content_positive | content_negative)[:10]) or "no known terms"
            reason += "."
        elif extraction_status != "unavailable":
            reason += f" Cached crawl status is {extraction_status}, with no usable article text."
        if conflict:
            reason = conflict_reason

        false_positive = (
            not conflict and "matched" in labels and content_available
            and score <= FALSE_POSITIVE_SCORE and len(content_negative) >= 2
            and content_polarity <= -2
        )
        false_negative = (
            not conflict and "missed" in labels and content_available
            and score >= FALSE_NEGATIVE_SCORE and len(content_positive) >= 2
            and content_polarity >= 2
        )
        if parsed is None:
            topic_terms: set[str] = set()
        else:
            topic_terms = effective_url_positive.intersection(TOPIC_TERMS)
            if content_available and content_polarity >= 2:
                topic_terms.update(content_terms.intersection(TOPIC_TERMS))

        evidence_scope = "article_content" if content_available else (
            "article_url" if parsed is not None else "insufficient"
        )
        effective_positive_signals = sorted(
            set(effective_url_positive).union(effective_content_positive)
        )
        return {
            "url": url,
            "normalized_url": item["normalized_url"],
            "domain": domain,
            "labels": labels,
            "conflicting_labels": conflict,
            "sampled_counts": dict(item["sampled_counts"]),
            "title": title,
            "extraction_status": extraction_status,
            "evidence_scope": evidence_scope,
            "evidence_available": content_available,
            "score": score,
            "score_confidence": score_result.confidence,
            "confidence": confidence,
            "positive_signals": sorted(url_positive | content_positive),
            "negative_signals": sorted(url_negative | content_negative),
            "effective_positive_signals": effective_positive_signals,
            "content_positive_signals": sorted(content_positive),
            "content_negative_signals": sorted(content_negative),
            "topic_terms": sorted(topic_terms),
            "reason": reason,
            "potential_false_positive": false_positive,
            "potential_false_negative": false_negative,
        }

    @staticmethod
    def _example(record: Mapping[str, object]) -> dict[str, object]:
        return {
            "url": record["url"],
            "title": record["title"] or "",
            "relevance_score": record["score"],
            "evidence_scope": record["evidence_scope"],
            "evidence": record["positive_signals"],
        }

    def _recommendations(self, analyzed: list[dict[str, object]]) -> list[dict[str, object]]:
        missed = [
            record for record in analyzed
            if record["labels"] == ["missed"] and record["confidence"] in {"medium", "high"}
        ]
        recommendations: list[dict[str, object]] = []

        for record in missed:
            direct_positive = record["positive_signals"]
            if (
                record["score"] < ARTICLE_RECOMMENDATION_SCORE
                or not direct_positive
                or not record["evidence_available"]
            ):
                continue
            sampled_count = int(record["sampled_counts"].get("missed", 1))
            recommendations.append({
                "recommended_item": record["url"],
                "recommendation_type": "article",
                "relevance_score": record["score"],
                "confidence": record["confidence"],
                "supporting_article_examples": [self._example(record)],
                "reason": "This missed article has a strong relevance score and direct article-level signals: "
                         + ", ".join(direct_positive[:8]) + ".",
                "evidence_count": 1,
                "sampled_count": sampled_count,
                "suggested_action": "Review this article for article-level inclusion; do not extend the decision to its domain.",
            })

        topic_records: dict[str, list[dict[str, object]]] = defaultdict(list)
        for record in missed:
            if record["score"] < ARTICLE_RECOMMENDATION_SCORE:
                continue
            for term in record["topic_terms"]:
                topic_records[term].append(record)
        for term, examples in sorted(topic_records.items()):
            distinct = {record["normalized_url"]: record for record in examples}
            supported = list(distinct.values())
            if len(supported) < MIN_TOPIC_ARTICLES:
                continue
            sampled_count = sum(int(record["sampled_counts"].get("missed", 1)) for record in supported)
            weighted_score = sum(
                int(record["score"]) * int(record["sampled_counts"].get("missed", 1))
                for record in supported
            )
            average_score = round(weighted_score / sampled_count) if sampled_count else 0
            if average_score < ARTICLE_RECOMMENDATION_SCORE:
                continue
            confidence = "high" if len(supported) >= 5 and average_score >= 75 else "medium"
            recommendations.append({
                "recommended_item": term,
                "recommendation_type": "topic",
                "relevance_score": average_score,
                "confidence": confidence,
                "supporting_article_examples": [self._example(record) for record in supported[:RECOMMENDATION_EXAMPLE_LIMIT]],
                "reason": f"{len(supported)} distinct missed articles contain this topic and meet the relevance threshold.",
                "evidence_count": len(supported),
                "sampled_count": sampled_count,
                "suggested_action": "Review this topic for a targeted contextual rule; retain article-level exclusions for unrelated content.",
            })

        domain_records: dict[str, list[dict[str, object]]] = defaultdict(list)
        for record in missed:
            if record["score"] >= ARTICLE_RECOMMENDATION_SCORE and record["effective_positive_signals"]:
                domain_records[str(record["domain"])].append(record)
        for domain, examples in sorted(domain_records.items()):
            distinct = {record["normalized_url"]: record for record in examples}
            supported = list(distinct.values())
            all_domain_misses = [
                record for record in analyzed
                if record["domain"] == domain and record["labels"] == ["missed"]
            ]
            sampled_count = sum(int(record["sampled_counts"].get("missed", 1)) for record in supported)
            total_domain_sampled_count = sum(
                int(record["sampled_counts"].get("missed", 1)) for record in all_domain_misses
            )
            support_ratio = sampled_count / total_domain_sampled_count if total_domain_sampled_count else 0.0
            if len(supported) < MIN_DOMAIN_ARTICLES or support_ratio < 0.80:
                continue
            average_score = round(sum(record["score"] for record in supported) / len(supported))
            confidence = "high" if len(supported) >= 5 and support_ratio >= 0.85 else "medium"
            recommendations.append({
                "recommended_item": domain,
                "recommendation_type": "domain",
                "relevance_score": average_score,
                "confidence": confidence,
                "supporting_article_examples": [self._example(record) for record in supported[:RECOMMENDATION_EXAMPLE_LIMIT]],
                "reason": f"{len(supported)} distinct missed articles support this domain-level review; "
                         f"{support_ratio:.0%} of its missed URLs meet the article threshold.",
                "evidence_count": len(supported),
                "sampled_count": sampled_count,
                "suggested_action": "Review the domain as a candidate, then validate section-level exclusions before any broad rule.",
            })

        unique: dict[tuple[str, str], dict[str, object]] = {}
        for recommendation in recommendations:
            key = (str(recommendation["recommendation_type"]), str(recommendation["recommended_item"]))
            unique.setdefault(key, recommendation)
        return sorted(
            unique.values(),
            key=lambda item: (-int(item["evidence_count"]), -int(item["relevance_score"]), str(item["recommended_item"])),
        )

    @staticmethod
    def _patterns(analyzed: list[dict[str, object]], label: str, signal_key: str) -> list[dict[str, object]]:
        counts: Counter[str] = Counter()
        for record in analyzed:
            if label in record["labels"]:
                counts.update(record[signal_key])
        return [
            {"pattern": term, "article_count": count, "evidence_scope": "url_or_article_content"}
            for term, count in counts.most_common(20)
        ]

    @staticmethod
    def _frequently_missed_topics(
        analyzed: list[dict[str, object]], recommendations: list[dict[str, object]]
    ) -> list[dict[str, object]]:
        topic_records: dict[str, dict[str, dict[str, object]]] = defaultdict(dict)
        for record in analyzed:
            if record["labels"] != ["missed"]:
                continue
            for term in record["topic_terms"]:
                topic_records[term][str(record["normalized_url"])] = record

        recommended_terms = {
            str(item["recommended_item"])
            for item in recommendations
            if item["recommendation_type"] == "topic"
        }
        result = []
        for term, records_by_url in topic_records.items():
            topic_articles = list(records_by_url.values())
            if len(topic_articles) < 2:
                continue
            qualifying = [
                record for record in topic_articles
                if record["score"] >= ARTICLE_RECOMMENDATION_SCORE
                and record["confidence"] in {"medium", "high"}
            ]
            sampled_count = sum(int(record["sampled_counts"].get("missed", 1)) for record in topic_articles)
            weighted_score = sum(
                int(record["score"]) * int(record["sampled_counts"].get("missed", 1))
                for record in topic_articles
            )
            average_score = round(weighted_score / sampled_count) if sampled_count else 0
            if len(qualifying) >= 5 and average_score >= 75:
                confidence = "high"
            elif len(qualifying) >= MIN_TOPIC_ARTICLES:
                confidence = "medium"
            else:
                confidence = "low"
            result.append({
                "topic": term,
                "evidence_count": len(topic_articles),
                "sampled_count": sampled_count,
                "relevance_score": average_score,
                "confidence": confidence,
                "qualifying_article_count": len(qualifying),
                "recommendation_status": "recommended" if term in recommended_terms else "withheld",
                "reason": f"Observed in {len(topic_articles)} distinct missed URLs; "
                          f"{len(qualifying)} meet the article recommendation threshold.",
                "supporting_article_examples": [
                    AuditEngine._example(record) for record in topic_articles[:RECOMMENDATION_EXAMPLE_LIMIT]
                ],
            })
        return sorted(result, key=lambda item: (-int(item["evidence_count"]), -int(item["relevance_score"]), str(item["topic"])))[:20]

    def audit(self) -> dict[str, object]:
        analyzed, invalid_count = self.analyze()
        return self.build_report(analyzed, invalid_count)

    def analyze(self) -> tuple[list[dict[str, object]], int]:
        """Return normalized article evidence and the invalid input count."""
        records, invalid_count = self._records()
        crawl_by_url = self._load_crawl_records()
        analyzed = [self._analyze_record(item, crawl_by_url) for item in records.values()]
        return analyzed, invalid_count

    def build_report(
        self,
        analyzed: list[dict[str, object]],
        invalid_count: int = 0,
    ) -> dict[str, object]:
        """Build the audit report from already analyzed records."""
        recommendations = self._recommendations(analyzed)
        matched = [record for record in analyzed if "matched" in record["labels"] and record["domain"]]
        missed = [record for record in analyzed if "missed" in record["labels"] and record["domain"]]
        conflicts = [record for record in analyzed if record["conflicting_labels"]]
        false_positives = [record for record in analyzed if record["potential_false_positive"]]
        false_negatives = [record for record in analyzed if record["potential_false_negative"]]
        insufficient = [record for record in analyzed if not record["evidence_available"]]

        domain_counts: dict[str, dict[str, object]] = defaultdict(lambda: {
            "matched_urls": 0, "missed_urls": 0, "article_content_urls": 0,
        })
        for record in analyzed:
            domain = str(record["domain"])
            if not domain:
                continue
            entry = domain_counts[domain]
            if "matched" in record["labels"]:
                entry["matched_urls"] += 1
            if "missed" in record["labels"]:
                entry["missed_urls"] += 1
            if record["evidence_available"]:
                entry["article_content_urls"] += 1
        domain_trends = [
            {"domain": domain, **values, "evidence_scope": "observed_urls_only"}
            for domain, values in sorted(
                domain_counts.items(),
                key=lambda pair: (-(pair[1]["matched_urls"] + pair[1]["missed_urls"]), pair[0]),
            )[:20]
        ]

        return {
            "total_urls_analyzed": len(analyzed),
            "invalid_url_records": invalid_count,
            "matched_statistics": {
                "unique_urls": len(matched),
                "sampled_count": sum(record["sampled_counts"].get("matched", 0) for record in matched),
            },
            "missed_statistics": {
                "unique_urls": len(missed),
                "sampled_count": sum(record["sampled_counts"].get("missed", 0) for record in missed),
            },
            "conflicting_label_urls": len(conflicts),
            "relevant_patterns": self._patterns(analyzed, "matched", "positive_signals"),
            "irrelevant_patterns": self._patterns(analyzed, "missed", "negative_signals"),
            "potential_false_positives": false_positives[:REPORT_EXAMPLE_LIMIT],
            "potential_false_positive_count": len(false_positives),
            "potential_false_negatives": false_negatives[:REPORT_EXAMPLE_LIMIT],
            "potential_false_negative_count": len(false_negatives),
            "frequently_missed_topics": self._frequently_missed_topics(analyzed, recommendations),
            "domain_level_trends": domain_trends,
            "recommendations": recommendations,
            "recommendations_generated": len(recommendations),
            "insufficient_evidence": {
                "count": len(insufficient),
                "examples": insufficient[:REPORT_EXAMPLE_LIMIT],
                "note": "Crawl content was unavailable or unusable; URL-only signals were not treated as article verification.",
            },
            "evidence_summary": {
                "cached_article_content_urls": len(analyzed) - len(insufficient),
                "url_only_or_unavailable_urls": len(insufficient),
                "recommendation_precision_caveat": "Match/miss logs are observed outcomes, not independent ground truth. "
                    "Recommendations are candidates for review; URL-only and domain-level evidence can overgeneralize.",
            },
        }


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Audit match/miss logs and emit JSON recommendations.")
    parser.add_argument("--data-dir", default="data", help="Directory containing CSV logs and crawl cache.")
    arguments = parser.parse_args()
    report = AuditEngine.from_files(arguments.data_dir).audit()
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()