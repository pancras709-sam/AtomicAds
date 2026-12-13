"""Run a reproducible URL-only evaluation of the labeled benchmark candidates."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import statistics
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
EVALUATION_DIR = PROJECT_ROOT / "evaluation"
DEFAULT_INPUT = EVALUATION_DIR / "benchmark_candidates.csv"
DEFAULT_OUTPUT_DIR = EVALUATION_DIR / "results"
DEFAULT_SCORING_YEAR = 2026
EXPECTED_COLUMNS = ["url", "candidate_id", "review_note", "expected_label"]
LABELS = ("relevant", "irrelevant", "uncertain")
SCORE_BANDS = {
    "low": "score < 40",
    "medium": "40 <= score < 70",
    "high": "score >= 70",
}

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.relevance_scorer import RelevanceScorer
from src.url_parser import InvalidURLError, normalize_url


def load_candidates(input_path: Path) -> tuple[list[dict[str, str]], str]:
    """Load and validate benchmark rows without changing their order or URLs."""
    try:
        input_bytes = input_path.read_bytes()
    except OSError as exc:
        raise ValueError(f"Cannot read benchmark CSV '{input_path}': {exc}") from exc

    input_sha256 = hashlib.sha256(input_bytes).hexdigest()
    try:
        input_text = input_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(
            f"Benchmark CSV '{input_path}' is not valid UTF-8: {exc}"
        ) from exc

    candidates: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    try:
        reader = csv.DictReader(io.StringIO(input_text, newline=""))
        if reader.fieldnames != EXPECTED_COLUMNS:
            raise ValueError(
                f"Invalid columns in '{input_path}': expected "
                f"{EXPECTED_COLUMNS}, found {reader.fieldnames}"
            )

        for line_number, row in enumerate(reader, start=2):
            if None in row:
                raise ValueError(
                    f"Invalid row {line_number} in '{input_path}': "
                    "more values than header columns"
                )

            candidate_id = row.get("candidate_id") or ""
            url = row.get("url") or ""
            label = row.get("expected_label") or ""

            if not candidate_id or candidate_id != candidate_id.strip():
                raise ValueError(
                    f"Invalid candidate_id on row {line_number}: "
                    "value must be nonblank and have no surrounding whitespace"
                )
            if candidate_id in seen_ids:
                raise ValueError(
                    f"Duplicate candidate_id '{candidate_id}' on row {line_number}"
                )
            seen_ids.add(candidate_id)

            if not url or url != url.strip():
                raise ValueError(
                    f"Invalid URL for {candidate_id} on row {line_number}: "
                    "value is blank or has surrounding whitespace"
                )
            try:
                normalize_url(url)
            except (InvalidURLError, TypeError, ValueError) as exc:
                raise ValueError(
                    f"Invalid URL for {candidate_id} on row {line_number}: {exc}"
                ) from exc

            if label not in LABELS:
                raise ValueError(
                    f"Invalid expected_label for {candidate_id} on row "
                    f"{line_number}: expected one of {LABELS}, found {label!r}"
                )

            candidates.append({
                "candidate_id": candidate_id,
                "url": url,
                "expected_label": label,
            })
    except csv.Error as exc:
        raise ValueError(f"Malformed CSV in '{input_path}': {exc}") from exc

    if not candidates:
        raise ValueError(f"No candidate rows found in '{input_path}'")
    return candidates, input_sha256


def _score_band(score: int) -> str:
    if score < 40:
        return "low"
    if score < 70:
        return "medium"
    return "high"


def _summarize_label(records: list[dict[str, Any]]) -> dict[str, Any]:
    scores = [int(record["score"]) for record in records]
    score_bands = Counter(_score_band(score) for score in scores)
    confidence = Counter(record["confidence"] for record in records)

    return {
        "candidate_count": len(records),
        "score": {
            "mean": round(sum(scores) / len(scores), 2) if scores else None,
            "median": statistics.median(scores) if scores else None,
            "minimum": min(scores) if scores else None,
            "maximum": max(scores) if scores else None,
        },
        "score_band_distribution": {
            band: score_bands.get(band, 0) for band in SCORE_BANDS
        },
        "confidence_distribution": {
            level: confidence.get(level, 0) for level in ("low", "medium", "high")
        },
    }


def run_benchmark(
    input_path: Path = DEFAULT_INPUT,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    scoring_year: int = DEFAULT_SCORING_YEAR,
) -> dict[str, Any]:
    """Score candidates using URL evidence only and write CSV and JSON reports."""
    if isinstance(scoring_year, bool) or not isinstance(scoring_year, int):
        raise ValueError("scoring_year must be an integer between 1 and 9999")
    if not 1 <= scoring_year <= 9999:
        raise ValueError("scoring_year must be an integer between 1 and 9999")

    candidates, input_sha256 = load_candidates(Path(input_path))
    scorer = RelevanceScorer()
    scored: list[dict[str, Any]] = []
    # Pin only this evaluation run's scorer clock; production behavior is untouched.
    with patch("src.relevance_scorer.datetime") as scoring_clock:
        scoring_clock.now.return_value = SimpleNamespace(year=scoring_year)
        for candidate in candidates:
            result = scorer.score(candidate["url"])
            scored.append({
                **candidate,
                "score": int(result.score),
                "confidence": result.confidence,
                "reason": result.reason,
            })

    label_summaries = {
        label: _summarize_label(
            [record for record in scored if record["expected_label"] == label]
        )
        for label in LABELS
    }
    relevant_and_irrelevant_count = sum(
        label_summaries[label]["candidate_count"]
        for label in ("relevant", "irrelevant")
    )
    uncertain_count = label_summaries["uncertain"]["candidate_count"]

    report: dict[str, Any] = {
        "evaluation_mode": "url_only",
        "input_file": str(Path(input_path).name),
        "input_sha256": input_sha256,
        "scoring_year": scoring_year,
        "candidate_count": len(scored),
        "scoring_inputs": {
            "match_history_loaded": False,
            "miss_history_loaded": False,
            "target_history_loaded": False,
            "cached_article_content_loaded": False,
        },
        "score_bands": SCORE_BANDS,
        "label_summaries": label_summaries,
        "binary_comparison": {
            "included_labels": ["relevant", "irrelevant"],
            "included_candidate_count": relevant_and_irrelevant_count,
            "uncertain_candidates_excluded": uncertain_count,
            "classification_threshold": None,
            "classification_metrics_computed": False,
        },
        "limitations": [
            (
                "Relevant candidates in this run: "
                f"{label_summaries['relevant']['candidate_count']}. "
                "Interpret positive-class summaries in light of this sample size."
            ),
            (
                "Labels are human judgments about URLs/pages, while the scorer uses "
                "URL evidence only and does not read article content."
            ),
            "There is no independent held-out split; these results are descriptive.",
            (
                "The scorer's URL date-recency contribution depends on the current "
                "year; scoring_year records the year used for this run."
            ),
            (
                "Uncertain labels are summarized separately and excluded from "
                "binary comparisons."
            ),
            (
                "Score bands are descriptive only. No binary relevance threshold or "
                "validated accuracy, precision, recall, or F1 metric is produced."
            ),
        ],
    }

    output_dir = Path(output_dir)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        with (output_dir / "candidate_scores.csv").open(
            "w", encoding="utf-8", newline=""
        ) as destination:
            writer = csv.DictWriter(
                destination,
                fieldnames=[
                    "candidate_id",
                    "url",
                    "expected_label",
                    "score",
                    "confidence",
                    "reason",
                ],
            )
            writer.writeheader()
            writer.writerows(scored)
        with (output_dir / "benchmark_report.json").open(
            "w", encoding="utf-8", newline=""
        ) as destination:
            json.dump(report, destination, indent=2, ensure_ascii=False)
            destination.write("\n")
    except OSError as exc:
        raise ValueError(f"Cannot write benchmark outputs to '{output_dir}': {exc}") from exc

    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Score labeled benchmark candidates using URL evidence only."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--scoring-year",
        type=int,
        default=DEFAULT_SCORING_YEAR,
        help=f"Year used for URL recency scoring (default: {DEFAULT_SCORING_YEAR})",
    )
    args = parser.parse_args(argv)

    try:
        report = run_benchmark(args.input, args.output_dir, args.scoring_year)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    print(f"Scored {report['candidate_count']} candidates using URL evidence only.")
    print(f"Outputs written to: {args.output_dir}")
    for label in LABELS:
        print(
            f"{label}: "
            f"{report['label_summaries'][label]['candidate_count']} candidates"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
