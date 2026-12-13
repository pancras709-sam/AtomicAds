import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from evaluation.run_benchmark import run_benchmark


class BenchmarkRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.input_path = self.root / "benchmark_candidates.csv"
        self.output_dir = self.root / "results"

    def write_candidates(self, rows):
        with self.input_path.open("w", encoding="utf-8", newline="") as destination:
            writer = csv.DictWriter(
                destination,
                fieldnames=["url", "candidate_id", "review_note", "expected_label"],
            )
            writer.writeheader()
            writer.writerows(rows)

    def sample_rows(self):
        return [
            {
                "url": "https://example.com/mortgage",
                "candidate_id": "CAND-0001",
                "review_note": "",
                "expected_label": "relevant",
            },
            {
                "url": "https://example.net/sports",
                "candidate_id": "CAND-0002",
                "review_note": "",
                "expected_label": "irrelevant",
            },
            {
                "url": "https://example.org/unknown-page",
                "candidate_id": "CAND-0003",
                "review_note": "",
                "expected_label": "uncertain",
            },
        ]

    def test_scores_each_url_without_scorer_history_and_writes_summaries(self):
        self.write_candidates(self.sample_rows())
        results = [
            SimpleNamespace(score=39, confidence="medium", reason="low band"),
            SimpleNamespace(score=40, confidence="low", reason="medium band"),
            SimpleNamespace(score=70, confidence="high", reason="high band"),
        ]

        with patch("evaluation.run_benchmark.RelevanceScorer") as scorer_class:
            scorer_class.return_value.score.side_effect = results
            report = run_benchmark(self.input_path, self.output_dir)

        scorer_class.assert_called_once_with()
        self.assertEqual(
            scorer_class.return_value.score.call_args_list,
            [
                unittest.mock.call("https://example.com/mortgage"),
                unittest.mock.call("https://example.net/sports"),
                unittest.mock.call("https://example.org/unknown-page"),
            ],
        )

        with (self.output_dir / "candidate_scores.csv").open(
            "r", encoding="utf-8", newline=""
        ) as source:
            scored_rows = list(csv.DictReader(source))
        self.assertEqual(
            [row["candidate_id"] for row in scored_rows],
            ["CAND-0001", "CAND-0002", "CAND-0003"],
        )
        self.assertEqual(
            list(scored_rows[0]),
            ["candidate_id", "url", "expected_label", "score", "confidence", "reason"],
        )
        self.assertEqual(
            [
                report["label_summaries"][label]["score_band_distribution"]
                for label in ("relevant", "irrelevant", "uncertain")
            ],
            [
                {"low": 1, "medium": 0, "high": 0},
                {"low": 0, "medium": 1, "high": 0},
                {"low": 0, "medium": 0, "high": 1},
            ],
        )
        self.assertEqual(report["binary_comparison"]["included_candidate_count"], 2)
        self.assertEqual(report["binary_comparison"]["uncertain_candidates_excluded"], 1)
        self.assertIsNone(report["binary_comparison"]["classification_threshold"])
        self.assertFalse(report["binary_comparison"]["classification_metrics_computed"])
        self.assertEqual(report["scoring_year"], 2026)
        self.assertEqual(
            report["input_sha256"],
            hashlib.sha256(self.input_path.read_bytes()).hexdigest(),
        )
        self.assertEqual(report["label_summaries"]["relevant"]["score"]["median"], 39)
        self.assertEqual(report["label_summaries"]["irrelevant"]["score"]["median"], 40)
        self.assertEqual(report["label_summaries"]["uncertain"]["score"]["median"], 70)
        self.assertIn(
            "Relevant candidates in this run: 1.",
            report["limitations"][0],
        )
        self.assertNotIn("current benchmark has 8", report["limitations"][0])
        self.assertTrue((self.output_dir / "benchmark_report.json").is_file())

        with (self.output_dir / "benchmark_report.json").open(
            "r", encoding="utf-8"
        ) as source:
            saved_report = json.load(source)
        self.assertEqual(saved_report, report)

    def test_repeated_run_produces_identical_output_bytes(self):
        self.write_candidates(self.sample_rows())
        run_benchmark(self.input_path, self.output_dir)
        first_csv = (self.output_dir / "candidate_scores.csv").read_bytes()
        first_json = (self.output_dir / "benchmark_report.json").read_bytes()

        run_benchmark(self.input_path, self.output_dir)

        self.assertEqual((self.output_dir / "candidate_scores.csv").read_bytes(), first_csv)
        self.assertEqual((self.output_dir / "benchmark_report.json").read_bytes(), first_json)

    def test_scoring_year_controls_url_recency(self):
        row = {
            "url": "https://example.com/2025/mortgage",
            "candidate_id": "CAND-0001",
            "review_note": "",
            "expected_label": "relevant",
        }
        self.write_candidates([row])
        report_2025 = run_benchmark(
            self.input_path,
            self.root / "results-2025",
            scoring_year=2025,
        )
        report_2026 = run_benchmark(
            self.input_path,
            self.root / "results-2026",
            scoring_year=2026,
        )

        self.assertEqual(report_2025["scoring_year"], 2025)
        self.assertEqual(report_2026["scoring_year"], 2026)
        with (self.root / "results-2025" / "candidate_scores.csv").open(
            "r", encoding="utf-8", newline=""
        ) as source:
            score_2025 = int(next(csv.DictReader(source))["score"])
        with (self.root / "results-2026" / "candidate_scores.csv").open(
            "r", encoding="utf-8", newline=""
        ) as source:
            score_2026 = int(next(csv.DictReader(source))["score"])
        self.assertEqual(score_2025 - score_2026, 1)

    def test_rejects_invalid_scoring_year(self):
        self.write_candidates(self.sample_rows())
        with self.assertRaisesRegex(ValueError, "scoring_year"):
            run_benchmark(self.input_path, self.output_dir, scoring_year=0)

    def test_rejects_invalid_urls_labels_and_duplicate_ids(self):
        invalid_cases = [
            (
                {**self.sample_rows()[0], "url": "not a valid URL"},
                "Invalid URL for CAND-0001",
            ),
            (
                {**self.sample_rows()[0], "expected_label": "maybe"},
                "Invalid expected_label for CAND-0001",
            ),
        ]
        for row, expected_message in invalid_cases:
            with self.subTest(message=expected_message):
                self.write_candidates([row])
                with self.assertRaisesRegex(ValueError, expected_message):
                    run_benchmark(self.input_path, self.output_dir)

        duplicate_rows = self.sample_rows()[:2]
        duplicate_rows[1]["candidate_id"] = duplicate_rows[0]["candidate_id"]
        self.write_candidates(duplicate_rows)
        with self.assertRaisesRegex(ValueError, "Duplicate candidate_id"):
            run_benchmark(self.input_path, self.output_dir)

    def test_rejects_missing_required_column(self):
        with self.input_path.open("w", encoding="utf-8", newline="") as destination:
            writer = csv.DictWriter(
                destination,
                fieldnames=["url", "candidate_id", "review_note"],
            )
            writer.writeheader()
        with self.assertRaisesRegex(ValueError, "Invalid columns"):
            run_benchmark(self.input_path, self.output_dir)


if __name__ == "__main__":
    unittest.main()
