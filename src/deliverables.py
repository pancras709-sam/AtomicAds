"""CSV deliverable construction for scored URL logs and recommendations."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Mapping, Optional

import pandas as pd

from .relevance_scorer import RelevanceResult
from .target_matcher import URLTargetMatcher
from .url_parser import ParsedURL


SCORED_MATCH_COLUMNS = ["url", "score", "scored_from", "reason", "matched_target"]
SCORED_MISS_COLUMNS = ["url", "score", "scored_from", "reason"]
RECOMMENDATION_COLUMNS = [
    "target", "action", "level", "score", "url_count", "sampled_count", "reason",
]


def build_scored_rows(
    frame: pd.DataFrame,
    parsed_by_input: Mapping[str, Optional[ParsedURL]],
    score_cache: Mapping[str, RelevanceResult],
    analyzed_by_url: Mapping[str, dict[str, object]],
    matcher: Optional[URLTargetMatcher] = None,
) -> list[dict[str, object]]:
    """Score each distinct valid URL once, preserving first-seen row order."""
    if "url" not in frame.columns:
        return []

    rows = []
    seen: set[str] = set()
    for value in frame["url"]:
        original = value if isinstance(value, str) else ""
        parsed = parsed_by_input.get(original) if original else None
        key = parsed.normalized if parsed is not None else "invalid:" + original.strip()
        if key in seen:
            continue
        seen.add(key)

        analysis = analyzed_by_url.get(parsed.normalized) if parsed is not None else None
        score_result = score_cache.get(key)
        score = int(analysis["score"]) if analysis is not None else (
            score_result.score if score_result is not None else 0
        )
        scored_from = "article_content" if analysis is not None and analysis["evidence_available"] else "url_only"
        if analysis is not None:
            reason = str(analysis["reason"])
        elif score_result is not None:
            reason = score_result.reason
        else:
            reason = "Malformed or missing URL; no reliable relevance signal could be extracted."

        row = {
            "url": original,
            "score": score,
            "scored_from": scored_from,
            "reason": reason,
        }
        if matcher is not None:
            row["matched_target"] = matcher.match_target(parsed) if parsed is not None else ""
        rows.append(row)
    return rows


def build_recommendation_rows(
    recommendations: list[dict[str, object]],
    analyzed_records: list[dict[str, object]],
) -> list[dict[str, object]]:
    """Convert explainable audit candidates into add/remove CSV actions."""
    level_by_type = {"domain": "site", "topic": "section", "article": "page"}
    rows_by_key: dict[tuple[str, str, str], dict[str, object]] = {}
    for recommendation in recommendations:
        recommendation_type = str(recommendation.get("recommendation_type", ""))
        level = level_by_type.get(recommendation_type)
        if level is None:
            continue
        row = {
            "target": str(recommendation.get("recommended_item", "")),
            "action": "add",
            "level": level,
            "score": int(recommendation.get("relevance_score", 0)),
            "url_count": int(recommendation.get("evidence_count", 0)),
            "sampled_count": int(recommendation.get("sampled_count", 0)),
            "reason": str(recommendation.get("reason", "")) + " "
                      + str(recommendation.get("suggested_action", "")),
        }
        key = (row["action"], row["level"], row["target"])
        rows_by_key.setdefault(key, row)

    for record in analyzed_records:
        if not record.get("potential_false_positive"):
            continue
        signals = ", ".join(str(value) for value in record.get("negative_signals", []))
        row = {
            "target": str(record.get("url", "")),
            "action": "remove",
            "level": "page",
            "score": int(record.get("score", 0)),
            "url_count": 1,
            "sampled_count": int(record.get("sampled_counts", {}).get("matched", 1)),
            "reason": "Cached article content supports a potential false positive"
                      + (f" (irrelevant signals: {signals})." if signals else ".")
                      + " Review this page before removing it.",
        }
        key = (row["action"], row["level"], row["target"])
        rows_by_key.setdefault(key, row)

    level_order = {"site": 0, "section": 1, "page": 2}
    return sorted(
        rows_by_key.values(),
        key=lambda row: (level_order.get(str(row["level"]), 3), str(row["action"]), str(row["target"])),
    )


def write_csv(path: str | Path, rows: list[dict[str, object]], columns: list[str]) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    pd.DataFrame(rows, columns=columns).to_csv(temporary, index=False)
    temporary.replace(destination)
    return destination


def summarize_recommendations(rows: list[dict[str, object]]) -> dict[str, object]:
    return {
        "rows": len(rows),
        "actions": dict(Counter(str(row["action"]) for row in rows)),
        "levels": dict(Counter(str(row["level"]) for row in rows)),
        "sampled_count_total": sum(int(row["sampled_count"]) for row in rows),
    }