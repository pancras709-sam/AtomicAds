import tempfile
import unittest
from pathlib import Path

import pandas as pd

from src.deliverables import (
    RECOMMENDATION_COLUMNS,
    build_recommendation_rows,
    write_csv,
)


class DeliverableTests(unittest.TestCase):
    def test_recommendations_cover_levels_actions_and_sample_weights(self):
        recommendations = [
            {
                "recommendation_type": "domain",
                "recommended_item": "example.com",
                "relevance_score": 88,
                "evidence_count": 4,
                "sampled_count": 500,
                "reason": "Four articles support the site.",
                "suggested_action": "Review the site.",
            },
            {
                "recommendation_type": "topic",
                "recommended_item": "kitchen",
                "relevance_score": 82,
                "evidence_count": 3,
                "sampled_count": 240,
                "reason": "Three articles support the topic.",
                "suggested_action": "Review the section.",
            },
            {
                "recommendation_type": "article",
                "recommended_item": "https://example.com/kitchen/article",
                "relevance_score": 90,
                "evidence_count": 1,
                "sampled_count": 80,
                "reason": "Direct evidence.",
                "suggested_action": "Review the page.",
            },
        ]
        analyzed = [{
            "potential_false_positive": True,
            "url": "https://example.com/recipe/pancakes",
            "score": 12,
            "negative_signals": ["recipe", "food"],
            "sampled_counts": {"matched": 25},
        }]

        rows = build_recommendation_rows(recommendations, analyzed)

        self.assertEqual({row["level"] for row in rows}, {"site", "section", "page"})
        self.assertEqual({row["action"] for row in rows}, {"add", "remove"})
        site = next(row for row in rows if row["level"] == "site")
        removal = next(row for row in rows if row["action"] == "remove")
        self.assertEqual(site["sampled_count"], 500)
        self.assertEqual(removal["sampled_count"], 25)

    def test_empty_recommendations_csv_has_required_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write_csv(Path(directory) / "recommendations.csv", [], RECOMMENDATION_COLUMNS)
            frame = pd.read_csv(path)
        self.assertEqual(list(frame.columns), [
            "target", "action", "level", "score", "url_count", "sampled_count", "reason",
        ])
        self.assertEqual(len(frame), 0)


if __name__ == "__main__":
    unittest.main()