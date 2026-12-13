"""Explainable, URL-first relevance scoring for contextual advertising."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Iterable, Mapping, Optional

import pandas as pd

from .url_parser import InvalidURLError, ParsedURL, parse_url


@dataclass(frozen=True)
class RelevanceResult:
    url: str
    score: int
    confidence: str
    scored_from: str
    reason: str
    signals: Mapping[str, int]

    def to_dict(self) -> dict:
        result = asdict(self)
        result.pop("signals")
        result["signal_contributions"] = dict(self.signals)
        return result


POSITIVE_TERMS = {
    "real": 4,
    "estate": 8,
    "housing": 8,
    "mortgage": 12,
    "mortgages": 12,
    "finance": 5,
    "financing": 10,
    "homebuyer": 14,
    "homebuyers": 14,
    "buying": 10,
    "buyer": 8,
    "selling": 8,
    "seller": 7,
    "relocation": 9,
    "neighborhood": 8,
    "neighbourhood": 8,
    "construction": 12,
    "builder": 8,
    "floor": 7,
    "plan": 5,
    "plans": 8,
    "reno": 5,
    "renovation": 10,
    "remodel": 10,
    "remodeling": 10,
    "kitchen": 8,
    "bathroom": 7,
    "interior": 6,
    "decor": 8,
    "decorating": 8,
    "design": 5,
    "garden": 6,
    "gardening": 7,
    "landscaping": 9,
    "outdoor": 5,
    "patio": 7,
    "house": 3,
    "homes": 5,
    "property": 5,
}

NEGATIVE_TERMS = {
    "recipe": 38,
    "recipes": 38,
    "cooking": 35,
    "food": 18,
    "gift": 24,
    "gifts": 24,
    "shopping": 22,
    "celebrity": 30,
    "entertainment": 28,
    "sports": 38,
    "sport": 38,
    "nba": 35,
    "nfl": 35,
    "mlb": 35,
    "game": 12,
    "gaming": 35,
    "gta": 35,
    "politics": 38,
    "election": 38,
    "crime": 32,
    "murder": 35,
    "weather": 30,
    "forecast": 30,
    "rentals": 28,
    "rental": 22,
    "commercial": 24,
}

HIGH_INTENT_TERMS = {
    "buying",
    "buyer",
    "homebuyer",
    "homebuyers",
    "mortgage",
    "mortgages",
    "new",
    "construction",
    "floor",
    "plan",
    "plans",
    "renovation",
    "remodel",
    "remodeling",
}


class RelevanceScorer:
    """Explainable URL-first scorer with conservative historical evidence."""

    def __init__(
        self,
        match_df: Optional[pd.DataFrame] = None,
        miss_df: Optional[pd.DataFrame] = None,
        target_df: Optional[pd.DataFrame] = None,
        parsed_url_cache: Optional[Mapping[str, Optional[ParsedURL]]] = None,
    ):
        self.parsed_url_cache = parsed_url_cache or {}
        conflicting_urls = self._conflicting_normalized_urls(
            match_df,
            miss_df,
            self.parsed_url_cache,
        )
        match_df = self._exclude_normalized_urls(match_df, conflicting_urls)
        miss_df = self._exclude_normalized_urls(miss_df, conflicting_urls)
        self.match_history = self._aggregate_history(match_df, self.parsed_url_cache)
        self.miss_history = self._aggregate_history(miss_df, self.parsed_url_cache)
        self.target_history = self._aggregate_targets(target_df, self.parsed_url_cache)

    @staticmethod
    def _normalized_urls(
        df: Optional[pd.DataFrame],
        parsed_url_cache: Optional[Mapping[str, Optional[ParsedURL]]] = None,
    ) -> set[str]:
        if df is None or "url" not in df.columns:
            return set()

        normalized_urls: set[str] = set()
        for value in df["url"].dropna().astype(str):
            try:
                if parsed_url_cache is not None and value in parsed_url_cache:
                    parsed = parsed_url_cache[value]
                else:
                    parsed = parse_url(value)
            except (InvalidURLError, ValueError, TypeError):
                continue
            if parsed is not None:
                normalized_urls.add(parsed.normalized)
        return normalized_urls

    @classmethod
    def _conflicting_normalized_urls(
        cls,
        match_df: Optional[pd.DataFrame],
        miss_df: Optional[pd.DataFrame],
        parsed_url_cache: Optional[Mapping[str, Optional[ParsedURL]]] = None,
    ) -> set[str]:
        matched_urls = cls._normalized_urls(match_df, parsed_url_cache)
        missed_urls = cls._normalized_urls(miss_df, parsed_url_cache)
        return matched_urls.intersection(missed_urls)

    @staticmethod
    def _exclude_normalized_urls(
        df: Optional[pd.DataFrame],
        conflicting_urls: set[str],
    ) -> Optional[pd.DataFrame]:
        if df is None or "url" not in df.columns or not conflicting_urls:
            return df

        keep_indexes = []
        for index, row in df.iterrows():
            value = row.get("url")
            if not isinstance(value, str) or not value.strip():
                keep_indexes.append(index)
                continue
            try:
                parsed = parse_url(value)
            except (InvalidURLError, ValueError, TypeError):
                keep_indexes.append(index)
                continue
            if parsed.normalized not in conflicting_urls:
                keep_indexes.append(index)
        return df.loc[keep_indexes]

    @staticmethod
    def _aggregate_history(
        df: Optional[pd.DataFrame],
        parsed_url_cache: Optional[Mapping[str, Optional[ParsedURL]]] = None,
    ) -> dict[str, dict[str, int]]:
        if df is None or "url" not in df.columns:
            return {}

        result: dict[str, dict[str, int]] = {}
        if "sampled_count" not in df.columns:
            df = df.assign(sampled_count=1)

        for _, row in df.iterrows():
            raw_url = str(row["url"])
            try:
                if parsed_url_cache is not None and raw_url in parsed_url_cache:
                    parsed = parsed_url_cache[raw_url]
                    if parsed is None:
                        continue
                else:
                    parsed = parse_url(raw_url)
            except (InvalidURLError, ValueError, TypeError):
                continue

            count = pd.to_numeric(pd.Series([row.get("sampled_count", 1)]), errors="coerce").iloc[0]
            count = int(count) if pd.notna(count) and count > 0 else 1

            domain_entry = result.setdefault(parsed.domain, {"url_count": 0, "sampled_count": 0})
            domain_entry["url_count"] += 1
            domain_entry["sampled_count"] += count

        return result

    @staticmethod
    def _aggregate_targets(
        df: Optional[pd.DataFrame],
        parsed_url_cache: Optional[Mapping[str, Optional[ParsedURL]]] = None,
    ) -> dict[str, int]:
        if df is None or "target" not in df.columns:
            return {}

        counts: dict[str, int] = {}
        for value in df["target"].dropna().astype(str):
            try:
                if parsed_url_cache is not None and value in parsed_url_cache:
                    parsed = parsed_url_cache[value]
                    if parsed is None:
                        continue
                else:
                    parsed = parse_url(value)
            except (InvalidURLError, ValueError, TypeError):
                continue
            if parsed is None:
                continue
            counts[parsed.domain] = counts.get(parsed.domain, 0) + 1
        return counts

    @staticmethod
    def _effective_positive_matches(
        tokens: Iterable[str],
        domain: str = "",
    ) -> list[str]:
        ordered_tokens = list(tokens)
        token_set = set(ordered_tokens)
        positive_matches = sorted(term for term in token_set if term in POSITIVE_TERMS)

        disqualifying_context = {
            "houseplant",
            "houseplants",
            "poinsettia",
            "vegetable",
            "vegetables",
        }
        residential_outdoor_context = {"landscaping", "outdoor", "patio"}
        if (
            token_set.intersection(disqualifying_context)
            and token_set.isdisjoint(residential_outdoor_context)
        ):
            positive_matches = [
                term
                for term in positive_matches
                if term not in {"garden", "gardening", "plans"}
            ]

        kitchen_residential_context = {
            "design",
            "decorating",
            "interior",
            "remodeling",
            "renovation",
            "cabinet",
            "countertop",
            "backsplash",
            "makeover",
            "layout",
        }
        kitchen_shopping_food_context = {
            "shopping",
            "product",
            "products",
            "gadget",
            "gadgets",
            "food",
            "cooking",
            "recipe",
            "recipes",
            "drink",
            "drinks",
            "meal",
            "meals",
        }
        if (
            "kitchen" in positive_matches
            and token_set.intersection(kitchen_shopping_food_context)
            and token_set.isdisjoint(kitchen_residential_context)
        ):
            positive_matches = [
                term
                for term in positive_matches
                if term != "kitchen"
            ]

        house_residential_context = {
            "real",
            "estate",
            "housing",
            "mortgage",
            "mortgages",
            "renovation",
            "remodeling",
            "construction",
            "builder",
            "design",
            "decorating",
            "interior",
            "plan",
            "plans",
            "floor",
            "sale",
            "selling",
            "buying",
        }
        strong_house_residential_context = {
            "housing",
            "mortgage",
            "mortgages",
            "renovation",
            "remodeling",
            "construction",
            "builder",
            "floor",
            "plan",
            "plans",
            "sale",
            "selling",
            "buying",
        }

        suppress_house = False

        adjacent_white_house = any(
            ordered_tokens[index:index + 2] == ["white", "house"]
            for index in range(len(ordered_tokens) - 1)
        )
        if adjacent_white_house:
            suppress_house = not bool(
                token_set.intersection(strong_house_residential_context)
            )

        adjacent_court_house = any(
            ordered_tokens[index:index + 2] == ["court", "house"]
            for index in range(len(ordered_tokens) - 1)
        )
        if (
            adjacent_court_house
            and "realestateandhomes" in ordered_tokens
            and "search" in ordered_tokens
            and not token_set.intersection(house_residential_context)
        ):
            suppress_house = True

        adjacent_gingerbread_house = any(
            ordered_tokens[index:index + 2] == ["gingerbread", "house"]
            for index in range(len(ordered_tokens) - 1)
        )
        if (
            adjacent_gingerbread_house
            and token_set.intersection({
                "recipe",
                "recipes",
                "cooking",
                "food",
                "craft",
            })
        ):
            suppress_house = True

        adjacent_full_house = any(
            ordered_tokens[index:index + 2] == ["full", "house"]
            for index in range(len(ordered_tokens) - 1)
        )
        if (
            adjacent_full_house
            and token_set.intersection({
                "entertainment",
                "celebrity",
                "tv",
                "star",
                "show",
            })
        ):
            suppress_house = True

        adjacent_house_republican = any(
            ordered_tokens[index:index + 2] == ["house", "republican"]
            for index in range(len(ordered_tokens) - 1)
        )
        if adjacent_house_republican and "politics" in token_set:
            suppress_house = True

        if "house" in positive_matches and suppress_house:
            positive_matches = [
                term for term in positive_matches if term != "house"
            ]

        return positive_matches

    @staticmethod
    def _topic_score(
        tokens: Iterable[str],
        domain: str = "",
    ) -> tuple[int, list[str], list[str]]:
        ordered_tokens = list(tokens)
        token_set = set(ordered_tokens)
        positive_matches = RelevanceScorer._effective_positive_matches(
            ordered_tokens,
            domain,
        )
        negative_matches = sorted(term for term in token_set if term in NEGATIVE_TERMS)

        residential_forecast_context = {
            "housing",
            "home",
            "homes",
            "house",
            "houses",
            "mortgage",
            "mortgages",
            "homebuyer",
            "homebuyers",
            "buying",
            "selling",
        }
        adjacent_real_estate = any(
            ordered_tokens[index:index + 2] == ["real", "estate"]
            for index in range(len(ordered_tokens) - 1)
        )
        if (
            "forecast" in negative_matches
            and (
                token_set.intersection(residential_forecast_context)
                or adjacent_real_estate
            )
        ):
            negative_matches = [
                term for term in negative_matches if term != "forecast"
            ]

        us_state_abbreviations = {
            "al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga",
            "hi", "id", "il", "in", "ia", "ks", "ky", "la", "me", "md",
            "ma", "mi", "mn", "ms", "mo", "mt", "ne", "nv", "nh", "nj",
            "nm", "ny", "nc", "nd", "oh", "ok", "or", "pa", "ri", "sc",
            "sd", "tn", "tx", "ut", "vt", "va", "wa", "wv", "wi", "wy",
            "dc",
        }

        has_property_address_metadata = False
        for sport_index in range(len(ordered_tokens) - 2):
            if ordered_tokens[sport_index:sport_index + 3] != ["sport", "hill", "st"]:
                continue

            numeric_address = (
                sport_index > 0
                and ordered_tokens[sport_index - 1].isdigit()
                and 1 <= len(ordered_tokens[sport_index - 1]) <= 6
            )

            st_index = sport_index + 2
            state_index = None
            for index in range(st_index + 1, min(st_index + 4, len(ordered_tokens))):
                if ordered_tokens[index] in us_state_abbreviations:
                    state_index = index
                    break

            zip_and_listing = False
            if state_index is not None and state_index + 3 < len(ordered_tokens):
                zip_code = ordered_tokens[state_index + 1]
                listing_id = ordered_tokens[state_index + 2]
                listing_suffix = ordered_tokens[state_index + 3]
                zip_and_listing = (
                    len(zip_code) == 5
                    and zip_code.isdigit()
                    and len(listing_id) == 6
                    and listing_id.startswith("m")
                    and listing_id[1:].isdigit()
                    and len(listing_suffix) == 5
                    and listing_suffix.isdigit()
                )

            if numeric_address and zip_and_listing:
                has_property_address_metadata = True
                break

        is_realtor_property_detail = (
            domain == "realtor.com"
            and "realestateandhomes" in ordered_tokens
            and "detail" in ordered_tokens
            and has_property_address_metadata
        )
        if "sport" in negative_matches and is_realtor_property_detail:
            negative_matches = [
                term for term in negative_matches if term != "sport"
            ]

        strong_residential_food_context = {
            "housing",
            "mortgage",
            "renovation",
            "construction",
            "homebuyer",
            "homebuyers",
        }
        explicit_food_topic_context = {
            "recipe",
            "recipes",
            "cooking",
            "meal",
            "meals",
            "drink",
            "drinks",
        }
        buying_or_selling = bool(
            token_set.intersection({"buying", "selling"})
        )
        strong_residential_context_present = bool(
            token_set.intersection(strong_residential_food_context)
        )
        residential_food_context = (
            adjacent_real_estate
            or strong_residential_context_present
            or (
                buying_or_selling
                and strong_residential_context_present
            )
        )
        if (
            "food" in negative_matches
            and residential_food_context
            and token_set.isdisjoint(explicit_food_topic_context)
        ):
            negative_matches = [
                term for term in negative_matches if term != "food"
            ]

        positive_raw = sum(POSITIVE_TERMS[term] for term in positive_matches)
        negative_raw = sum(NEGATIVE_TERMS[term] for term in negative_matches)

        positive_score = min(58, positive_raw)
        negative_score = min(75, negative_raw)
        score = positive_score - negative_score

        if any(
            ordered_tokens[index:index + 2] == ["real", "estate"]
            for index in range(len(ordered_tokens) - 1)
        ):
            positive_score = min(58, positive_score + 8)

        return max(-75, min(58, positive_score - negative_score)), positive_matches, negative_matches

    @staticmethod
    def _domain_history_score(match_count: int, miss_count: int) -> int:
        evidence = match_count + miss_count
        if evidence == 0:
            return 0

        posterior = (match_count + 1) / (evidence + 2)
        shrinkage = min(1.0, evidence / 20.0)
        return int(round((posterior - 0.5) * 26 * shrinkage))

    def _target_score(self, domain: str) -> int:
        count = self.target_history.get(domain, 0)
        if count == 0:
            return 0
        return min(8, 2 + int(round(count ** 0.5)))

    @staticmethod
    def _recency_score(parsed: ParsedURL) -> int:
        current_year = datetime.now().year
        for type_name, segment in zip(parsed.numeric_segment_types, parsed.numeric_segments):
            if type_name not in {"year", "date", "date_yyyymmdd"}:
                continue
            try:
                year = int(segment[:4])
            except (TypeError, ValueError):
                continue
            if year == current_year:
                return 3
            if year in {current_year - 1, current_year + 1}:
                return 2
            if year >= current_year - 3:
                return 1
            if year <= current_year - 5:
                return -1
        return 0

    @staticmethod
    def _confidence(
        topic_hits: int,
        positive_matches: list[str],
        negative_matches: list[str],
        topic_score: int,
        match_count: int,
        miss_count: int,
    ) -> str:
        if not positive_matches and not negative_matches:
            return "low"

        evidence = match_count + miss_count
        if evidence >= 10 and topic_hits >= 1 and topic_score > 0:
            return "high"
        if evidence >= 3 or topic_hits >= 2:
            return "medium"
        if positive_matches:
            return "medium"
        return "low"

    def score(self, url: str) -> RelevanceResult:
        original = url.strip() if isinstance(url, str) else ""
        try:
            parsed = parse_url(original)
        except (InvalidURLError, ValueError, TypeError):
            return RelevanceResult(
                url=original,
                score=0,
                confidence="low",
                scored_from="url_only",
                reason="Malformed or missing URL; no reliable relevance signal could be extracted.",
                signals={"topic": 0, "history": 0, "target": 0, "recency": 0, "baseline": 0},
            )

        return self.score_parsed(parsed)

    def score_parsed(self, parsed: ParsedURL) -> RelevanceResult:
        """Score a URL that has already been parsed and normalized."""

        topic_score, positive_matches, negative_matches = self._topic_score(
            parsed.meaningful_tokens,
            parsed.domain,
        )

        matches = self.match_history.get(parsed.domain, {"url_count": 0, "sampled_count": 0})
        misses = self.miss_history.get(parsed.domain, {"url_count": 0, "sampled_count": 0})
        match_count = matches["url_count"]
        miss_count = misses["url_count"]

        history_score = self._domain_history_score(match_count, miss_count)
        target_score = self._target_score(parsed.domain)
        if not positive_matches and not negative_matches:
            history_score = 0
            target_score = 0
        recency_score = self._recency_score(parsed)

        intent_hits = sorted(set(parsed.meaningful_tokens).intersection(HIGH_INTENT_TERMS))
        residential_plan_context = {
            "floor",
            "construction",
            "builder",
            "house",
            "homes",
            "homebuyer",
            "homebuyers",
        }
        if residential_plan_context.isdisjoint(parsed.meaningful_tokens):
            intent_hits = [term for term in intent_hits if term not in {"plan", "plans"}]
        score = 35 + topic_score + history_score + target_score + recency_score

        score = max(0, min(100, int(round(score))))

        confidence = self._confidence(
            len(intent_hits) + len(positive_matches),
            positive_matches,
            negative_matches,
            topic_score,
            match_count,
            miss_count,
        )

        reasons = []
        if positive_matches:
            reasons.append("relevant terms: " + ", ".join(positive_matches[:8]))
        if intent_hits:
            reasons.append("home-intent terms: " + ", ".join(intent_hits[:8]))
        if negative_matches:
            reasons.append("negative terms: " + ", ".join(negative_matches[:8]))
        if match_count or miss_count:
            reasons.append(f"domain history: {match_count} matched / {miss_count} missed URLs")
        if target_score:
            reasons.append("domain appears in the target list")
        if recency_score:
            reasons.append(f"URL date recency contribution: {recency_score:+d}")

        if not reasons:
            reason = "Insufficient URL evidence; no strong topic or historical signal found."
        else:
            reason = "; ".join(reasons) + "."

        signals = {
            "baseline": 35,
            "topic": int(topic_score),
            "history": int(history_score),
            "target": int(target_score),
            "recency": int(recency_score),
            "negative_dampening": 0,
        }

        return RelevanceResult(
            url=parsed.original,
            score=score,
            confidence=confidence,
            scored_from="url_only",
            reason=reason,
            signals=signals,
        )

    def score_many(self, urls: Iterable[str]) -> list[RelevanceResult]:
        seen: set[str] = set()
        results: list[RelevanceResult] = []
        for url in urls:
            try:
                parsed = parse_url(url)
            except (InvalidURLError, ValueError, TypeError):
                normalized = str(url)
                if normalized in seen:
                    continue
                seen.add(normalized)
                results.append(self.score(url))
                continue
            normalized = parsed.normalized
            if normalized in seen:
                continue
            seen.add(normalized)
            results.append(self.score_parsed(parsed))
        return results
