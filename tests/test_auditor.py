import unittest

import pandas as pd

from src.auditor import AuditEngine
from src.relevance_scorer import RelevanceResult, RelevanceScorer
from src.url_parser import parse_url


def crawl_record(url, title, text, status="success"):
    from src.url_parser import normalize_url

    return {
        "normalized_url": normalize_url(url),
        "title": title,
        "extracted_text": text,
        "extraction_status": status,
    }


class AuditEngineTests(unittest.TestCase):
    def engine(self, matches=(), misses=(), crawl_records=()):
        return AuditEngine(
            match_df=pd.DataFrame({"url": list(matches)}),
            miss_df=pd.DataFrame({"url": list(misses)}),
            crawl_records=crawl_records,
        )

    def strong_url(self, index, domain="example.com"):
        return f"https://{domain}/mortgage/homebuyer/kitchen-renovation/interior-design/article-{index}"

    def controlled_content_domain_case(self, article_text, url_score, domain="sample.example"):
        urls = [f"https://{domain}/article-{index}" for index in range(1, 4)]
        miss_df = pd.DataFrame({
            "url": urls,
            "sampled_count": [2, 3, 4],
        })
        score_cache = {
            parse_url(url).normalized: RelevanceResult(
                url=url,
                score=url_score,
                confidence="high",
                scored_from="url_only",
                reason="Controlled test score",
                signals={
                    "baseline": url_score,
                    "topic": 0,
                    "history": 0,
                    "target": 0,
                    "recency": 0,
                },
            )
            for url in urls
        }
        engine = AuditEngine(
            miss_df=miss_df,
            crawl_records=[crawl_record(url, "", article_text) for url in urls],
            scorer=RelevanceScorer(),
            score_cache=score_cache,
        )
        analyzed, _ = engine.analyze()
        self.assertEqual(len(analyzed), 3)
        self.assertTrue(all(record["score"] >= 70 for record in analyzed))
        self.assertTrue(
            all(record["confidence"] in {"medium", "high"} for record in analyzed)
        )
        self.assertEqual(
            [record["sampled_counts"]["missed"] for record in analyzed],
            [2, 3, 4],
        )
        return engine, analyzed

    @staticmethod
    def domain_recommendations(engine, analyzed):
        return [
            item for item in engine.build_report(analyzed)["recommendations"]
            if item["recommendation_type"] == "domain"
        ]

    def test_repeated_missed_topics_generate_topic_recommendation(self):
        urls = [self.strong_url(index, f"site{index}.example") for index in range(3)]
        report = self.engine(misses=urls).audit()
        recommendations = [item for item in report["recommendations"] if item["recommendation_type"] == "topic"]
        kitchen = next(item for item in recommendations if item["recommended_item"] == "kitchen")
        self.assertEqual(kitchen["evidence_count"], 3)
        self.assertEqual(len(kitchen["supporting_article_examples"]), 3)
        self.assertIn("distinct missed articles", kitchen["reason"])

    def test_three_kitchen_shopping_misses_do_not_generate_kitchen_topic(self):
        urls = [
            "https://example.com/kitchen-gadgets-shopping/article-1",
            "https://example.com/kitchen-products-food/article-2",
            "https://example.com/kitchen-cooking-recipes/article-3",
        ]

        report = self.engine(misses=urls).audit()

        normalized_urls = [parse_url(url).normalized for url in urls]
        self.assertEqual(len(normalized_urls), len(set(normalized_urls)))

        analyzed, _ = self.engine(misses=urls).analyze()
        for record in analyzed:
            parsed = parse_url(record["url"])
            effective_matches = RelevanceScorer._effective_positive_matches(
                parsed.meaningful_tokens,
                parsed.domain,
            )
            self.assertNotIn("kitchen", effective_matches)
            self.assertNotIn("kitchen", record["topic_terms"])

        topic_recommendations = [
            item for item in report["recommendations"]
            if item["recommendation_type"] == "topic"
        ]
        self.assertFalse(
            any(item["recommended_item"] == "kitchen" for item in topic_recommendations)
        )

    def test_three_residential_landscaping_misses_generate_landscaping_topic(self):
        urls = [
            "https://example.com/outdoor-landscaping-patio-renovation-design/article-1",
            "https://example.com/outdoor-landscaping-patio-renovation-design/article-2",
            "https://example.com/outdoor-landscaping-patio-renovation-design/article-3",
        ]

        report = self.engine(misses=urls).audit()

        normalized_urls = [parse_url(url).normalized for url in urls]
        self.assertEqual(len(normalized_urls), len(set(normalized_urls)))

        topic_recommendations = [
            item for item in report["recommendations"]
            if item["recommendation_type"] == "topic"
        ]
        landscaping = next(
            item for item in topic_recommendations
            if item["recommended_item"] == "landscaping"
        )
        self.assertEqual(landscaping["evidence_count"], 3)
        self.assertGreaterEqual(landscaping["relevance_score"], 70)
        self.assertEqual(landscaping["confidence"], "medium")

    def test_irrelevant_url_only_recipe_does_not_generate_article_recommendation(self):
        url = (
            "https://example.com/mortgage-construction-floor-plans-"
            "kitchen-renovation-design-recipes/article-1"
        )
        engine = AuditEngine(
            match_df=pd.DataFrame({
                "url": [f"https://example.com/matched-{index}" for index in range(20)],
                "sampled_count": [1] * 20,
            }),
            miss_df=pd.DataFrame({
                "url": [url],
                "sampled_count": [1],
            }),
            target_df=pd.DataFrame({
                "target": ["https://example.com"] * 4,
            }),
            crawl_records=[],
        )

        analyzed, _ = engine.analyze()
        record = next(
            item for item in analyzed
            if item["normalized_url"].endswith(
                "mortgage-construction-floor-plans-kitchen-renovation-design-recipes/article-1"
            )
        )
        self.assertFalse(record["evidence_available"])
        self.assertEqual(record["score"], 70)
        self.assertTrue(record["positive_signals"])

        report = engine.build_report(analyzed)

        article_recommendations = [
            item for item in report["recommendations"]
            if item["recommendation_type"] == "article"
        ]
        self.assertEqual(article_recommendations, [])

    def test_topic_terms_use_effective_positive_matches(self):
        cases = [
            (
                "bhg.com/gardening/houseplants/care/houseplant-care-guide",
                {"garden", "gardening"},
                set(),
            ),
            (
                "homesandgardens.com/gardens/backyard-landscaping-ideas",
                set(),
                {"landscaping"},
            ),
            (
                "example.com/kitchen-food-shopping",
                set(),
                set(),
            ),
            (
                "example.com/kitchen-renovation",
                set(),
                {"kitchen"},
            ),
            (
                "housebeautiful.com/lifestyle/top-white-house-wedding-history-photos",
                set(),
                set(),
            ),
            (
                "example.com/house-for-sale",
                set(),
                set(),
            ),
            (
                "example.com/floor-renovation",
                set(),
                {"floor", "renovation"},
            ),
        ]

        for url, forbidden_topics, expected_topics in cases:
            analyzed, _ = self.engine(misses=[url]).analyze()
            record = analyzed[0]
            with self.subTest(url=url):
                self.assertTrue(forbidden_topics.isdisjoint(record["topic_terms"]))
                for topic in expected_topics:
                    self.assertIn(topic, record["topic_terms"])

    def test_url_only_missed_article_does_not_generate_article_recommendation(self):
        url = self.strong_url(1)
        report = self.engine(misses=[url]).audit()
        article_recommendations = [item for item in report["recommendations"] if item["recommendation_type"] == "article"]
        self.assertEqual(len(article_recommendations), 0)
        self.assertFalse(any(item["recommendation_type"] == "domain" for item in report["recommendations"]))

    def test_cached_missed_article_generates_article_recommendation(self):
        url = self.strong_url(1)
        evidence = crawl_record(
            url,
            "Mortgage and kitchen renovation guide for new homebuyers",
            "Homebuyers can compare mortgage financing and kitchen renovation plans. "
            "This home design guide explains construction and remodeling options.",
        )
        report = self.engine(misses=[url], crawl_records=[evidence]).audit()
        article_recommendations = [
            item for item in report["recommendations"]
            if item["recommendation_type"] == "article"
        ]

        self.assertEqual(len(article_recommendations), 1)
        self.assertEqual(article_recommendations[0]["recommended_item"], url)

    def test_multiple_articles_same_domain_do_not_recommend_domain_below_threshold(self):
        urls = [self.strong_url(index) for index in range(2)]
        report = self.engine(misses=urls).audit()
        self.assertFalse(any(item["recommendation_type"] == "domain" for item in report["recommendations"]))

    def test_domain_recommendation_requires_multiple_distinct_articles(self):
        urls = [self.strong_url(index) for index in range(3)]
        report = self.engine(misses=urls).audit()
        domain_recommendations = [item for item in report["recommendations"] if item["recommendation_type"] == "domain"]
        self.assertEqual(len(domain_recommendations), 1)
        self.assertEqual(domain_recommendations[0]["recommended_item"], "example.com")
        self.assertEqual(domain_recommendations[0]["evidence_count"], 3)

    def test_domain_recommendation_uses_effective_positive_signals(self):
        engine = self.engine()

        def records(effective_positive_signals):
            return [
                {
                    "url": f"https://shopping.example/kitchen-shopping/article-{index}",
                    "normalized_url": f"https://shopping.example/kitchen-shopping/article-{index}",
                    "domain": "shopping.example",
                    "labels": ["missed"],
                    "confidence": "medium",
                    "score": 70,
                    "title": "",
                    "evidence_scope": "article_url",
                    "positive_signals": ["kitchen"],
                    "effective_positive_signals": effective_positive_signals,
                    "evidence_available": False,
                    "sampled_counts": {"missed": 1},
                    "topic_terms": [],
                }
                for index in range(1, 4)
            ]

        eligible_recommendations = [
            item for item in engine._recommendations(records(["kitchen"]))
            if item["recommendation_type"] == "domain"
        ]
        self.assertEqual(len(eligible_recommendations), 1)
        self.assertEqual(eligible_recommendations[0]["recommended_item"], "shopping.example")
        self.assertEqual(eligible_recommendations[0]["evidence_count"], 3)
        self.assertEqual(eligible_recommendations[0]["relevance_score"], 70)

        recommendations_without_effective_evidence = engine._recommendations(records([]))
        domain_recommendations = [
            item for item in recommendations_without_effective_evidence
            if item["recommendation_type"] == "domain"
        ]
        self.assertEqual(domain_recommendations, [])

    def test_domain_history_and_target_boosts_do_not_qualify_irrelevant_url(self):
        domain = "housebeautiful.com"
        match_history = pd.DataFrame({
            "url": [f"https://{domain}/matched/{index}" for index in range(69)],
        })
        miss_history = pd.DataFrame({
            "url": [f"https://{domain}/missed/{index}" for index in range(26)],
        })
        targets = pd.DataFrame({
            "target": [f"https://{domain}/target/{index}" for index in range(18)],
        })
        scorer = RelevanceScorer(match_history, miss_history, targets)
        url = f"https://{domain}/lifestyle/gardening/prettiest-flowers-in-the-world"
        url_result = scorer.score(url)

        self.assertEqual(url_result.signals["baseline"], 35)
        self.assertEqual(url_result.signals["topic"], 7)
        self.assertEqual(url_result.signals["history"], 6)
        self.assertEqual(url_result.signals["target"], 6)
        self.assertEqual(url_result.signals["recency"], 0)
        self.assertEqual(
            url_result.score,
            url_result.signals["baseline"]
            + url_result.signals["topic"]
            + url_result.signals["history"]
            + url_result.signals["target"]
            + url_result.signals["recency"],
        )
        self.assertEqual(url_result.score, 54)

        engine = AuditEngine(
            miss_df=pd.DataFrame({"url": [url]}),
            scorer=scorer,
            crawl_records=[],
        )
        analyzed, _ = engine.analyze()
        self.assertEqual(analyzed[0]["score"], 54)
        self.assertEqual(engine.build_report(analyzed)["recommendations"], [])

        candidates = [
            {
                "url": f"https://{domain}/lifestyle/gardening/flowers-{index}",
                "normalized_url": f"https://{domain}/lifestyle/gardening/flowers-{index}",
                "domain": domain,
                "labels": ["missed"],
                "confidence": "medium",
                "score": url_result.score,
                "title": "",
                "evidence_scope": "article_url",
                "positive_signals": ["gardening"],
                "effective_positive_signals": ["gardening"],
                "evidence_available": False,
                "sampled_counts": {"missed": 1},
                "topic_terms": [],
            }
            for index in range(3)
        ]
        self.assertEqual(engine._recommendations(candidates), [])

    def test_cached_article_positive_and_negative_evidence_remain_distinguishable(self):
        positive_url = "https://news.example/article/positive"
        negative_url = "https://news.example/article/negative"
        urls = [positive_url, negative_url]
        scorer = RelevanceScorer()
        score_cache = {
            parse_url(url).normalized: scorer.score(url)
            for url in urls
        }
        crawl_records = [
            crawl_record(positive_url, "", "Mortgage guide"),
            crawl_record(negative_url, "", "Recipe guide"),
        ]
        engine = AuditEngine(
            miss_df=pd.DataFrame({"url": urls}),
            crawl_records=crawl_records,
            scorer=scorer,
            score_cache=score_cache,
        )

        analyzed, _ = engine.analyze()
        by_url = {record["url"]: record for record in analyzed}

        positive = by_url[positive_url]
        positive_url_score = score_cache[parse_url(positive_url).normalized]
        self.assertEqual(positive_url_score.score, 35)
        self.assertEqual(positive["score"], positive_url_score.score + 5)
        self.assertEqual(positive["evidence_scope"], "article_content")
        self.assertEqual(positive["content_positive_signals"], ["mortgage"])
        self.assertEqual(positive["content_negative_signals"], [])

        negative = by_url[negative_url]
        negative_url_score = score_cache[parse_url(negative_url).normalized]
        self.assertEqual(negative_url_score.score, 35)
        self.assertEqual(negative["score"], negative_url_score.score - 5)
        self.assertEqual(negative["evidence_scope"], "article_content")
        self.assertEqual(negative["content_positive_signals"], [])
        self.assertEqual(negative["content_negative_signals"], ["recipe"])

    def test_unavailable_content_does_not_affect_scores_or_recommendations(self):
        cases = [
            ("empty-title-only", "empty", "Mortgage guide", ""),
            ("failed-with-payload", "failed", "Mortgage guide", "Homebuyer kitchen renovation"),
            ("unavailable-with-payload", "unavailable", "Mortgage guide", "Recipe home design"),
        ]
        urls = [
            f"https://unknown.example/unclassified-{case_name}"
            for case_name, _, _, _ in cases
        ]
        scorer = RelevanceScorer()
        score_cache = {
            parse_url(url).normalized: scorer.score(url)
            for url in urls
        }
        crawl_records = [
            crawl_record(url, title, text, status=status)
            for url, (_, status, title, text) in zip(urls, cases)
        ]
        engine = AuditEngine(
            miss_df=pd.DataFrame({"url": urls}),
            crawl_records=crawl_records,
            scorer=scorer,
            score_cache=score_cache,
        )

        analyzed, _ = engine.analyze()
        by_url = {record["url"]: record for record in analyzed}

        for url in urls:
            with self.subTest(url=url):
                record = by_url[url]
                url_score = score_cache[parse_url(url).normalized].score
                self.assertFalse(record["evidence_available"])
                self.assertEqual(record["evidence_scope"], "article_url")
                self.assertEqual(record["score"], url_score)
                self.assertEqual(record["content_positive_signals"], [])
                self.assertEqual(record["content_negative_signals"], [])
                self.assertEqual(record["effective_positive_signals"], [])
                self.assertEqual(record["topic_terms"], [])

        self.assertEqual(engine.build_report(analyzed)["recommendations"], [])

    def test_domain_recommendation_keeps_cached_article_positive_evidence(self):
        urls = [self.strong_url(index) for index in range(3)]
        evidence = [
            crawl_record(
                url,
                "Mortgage and kitchen renovation guide",
                "Homebuyers compare mortgage financing and kitchen renovation plans.",
            )
            for url in urls
        ]
        report = self.engine(misses=urls, crawl_records=evidence).audit()
        domain_recommendations = [
            item for item in report["recommendations"]
            if item["recommendation_type"] == "domain"
        ]
        self.assertEqual(len(domain_recommendations), 1)

    def test_recipe_content_positive_is_not_effective_domain_evidence(self):
        article_text = "Kitchen recipe cooking food guide."
        engine, analyzed = self.controlled_content_domain_case(
            article_text,
            url_score=80,
        )
        matcher_evidence = RelevanceScorer._effective_positive_matches(
            AuditEngine._terms(article_text),
            "sample.example",
        )

        self.assertTrue(all(record["score"] == 70 for record in analyzed))
        self.assertNotIn("kitchen", matcher_evidence)
        self.assertTrue(all(record["confidence"] == "high" for record in analyzed))
        self.assertEqual(
            [record["sampled_counts"]["missed"] for record in analyzed],
            [2, 3, 4],
        )
        for record in analyzed:
            with self.subTest(url=record["url"]):
                self.assertIn("kitchen", record["content_positive_signals"])
                self.assertIn("kitchen", record["positive_signals"])
                self.assertNotIn("kitchen", record["effective_positive_signals"])
                self.assertNotIn("kitchen", record["topic_terms"])
        self.assertEqual(self.domain_recommendations(engine, analyzed), [])

    def test_kitchen_design_content_remains_effective_domain_evidence(self):
        engine, analyzed = self.controlled_content_domain_case(
            "Kitchen design renovation and cabinet layout ideas.",
            url_score=55,
        )

        self.assertTrue(all(record["score"] == 70 for record in analyzed))
        for record in analyzed:
            self.assertIn("kitchen", record["content_positive_signals"])
            self.assertIn("kitchen", record["effective_positive_signals"])

        recommendations = self.domain_recommendations(engine, analyzed)
        self.assertEqual(len(recommendations), 1)
        self.assertEqual(recommendations[0]["recommended_item"], "sample.example")
        self.assertEqual(recommendations[0]["evidence_count"], 3)
        self.assertEqual(recommendations[0]["sampled_count"], 9)

    def test_mortgage_and_financing_content_remains_effective_domain_evidence(self):
        engine, analyzed = self.controlled_content_domain_case(
            "Mortgage financing for homebuyers and housing plans.",
            url_score=55,
        )

        self.assertTrue(all(record["score"] == 70 for record in analyzed))
        for record in analyzed:
            self.assertTrue(
                {"mortgage", "financing", "homebuyers", "housing", "plans"}.issubset(
                    record["content_positive_signals"]
                )
            )
            self.assertTrue(
                {"mortgage", "financing", "homebuyers", "housing", "plans"}.issubset(
                    record["effective_positive_signals"]
                )
            )

        recommendations = self.domain_recommendations(engine, analyzed)
        self.assertEqual(len(recommendations), 1)
        self.assertEqual(recommendations[0]["recommended_item"], "sample.example")
        self.assertEqual(recommendations[0]["evidence_count"], 3)

    def test_mixed_kitchen_renovation_and_cooking_context_keeps_kitchen_evidence(self):
        article_text = (
            "Kitchen renovation and design for homebuyers, with cooking and recipes."
        )
        engine, analyzed = self.controlled_content_domain_case(
            article_text,
            url_score=65,
        )
        matcher_evidence = RelevanceScorer._effective_positive_matches(
            AuditEngine._terms(article_text),
            "sample.example",
        )

        self.assertTrue(all(record["score"] == 70 for record in analyzed))
        self.assertIn("kitchen", matcher_evidence)
        for record in analyzed:
            with self.subTest(url=record["url"]):
                self.assertIn("kitchen", record["content_positive_signals"])
                self.assertIn("cooking", record["content_negative_signals"])
                self.assertIn("recipes", record["content_negative_signals"])
                self.assertIn("kitchen", record["effective_positive_signals"])

        recommendations = self.domain_recommendations(engine, analyzed)
        self.assertEqual(len(recommendations), 1)
        self.assertEqual(recommendations[0]["evidence_count"], 3)

    def test_garden_context_filters_plant_care_but_keeps_residential_landscaping(self):
        plant_care_engine, plant_care_records = self.controlled_content_domain_case(
            "Garden gardening plans for houseplant care and vegetable growing.",
            url_score=55,
            domain="plant-care.example",
        )
        for record in plant_care_records:
            with self.subTest(url=record["url"]):
                self.assertTrue(
                    {"garden", "gardening", "plans"}.issubset(record["content_positive_signals"])
                )
                self.assertTrue(
                    {"garden", "gardening", "plans"}.isdisjoint(
                        record["effective_positive_signals"]
                    )
                )
        self.assertEqual(
            self.domain_recommendations(plant_care_engine, plant_care_records),
            [],
        )

        landscaping_engine, landscaping_records = self.controlled_content_domain_case(
            "Garden landscaping and patio design for residential outdoor spaces.",
            url_score=55,
            domain="landscaping.example",
        )
        self.assertTrue(all(record["score"] == 70 for record in landscaping_records))
        for record in landscaping_records:
            with self.subTest(url=record["url"]):
                self.assertTrue(
                    {"garden", "landscaping", "patio", "design", "outdoor"}.issubset(
                        record["content_positive_signals"]
                    )
                )
                self.assertTrue(
                    {"garden", "landscaping", "patio", "design", "outdoor"}.issubset(
                        record["effective_positive_signals"]
                    )
                )

        recommendations = self.domain_recommendations(
            landscaping_engine,
            landscaping_records,
        )
        self.assertEqual(len(recommendations), 1)
        self.assertEqual(recommendations[0]["recommended_item"], "landscaping.example")
        self.assertEqual(recommendations[0]["evidence_count"], 3)

    def test_conflicting_match_and_miss_evidence_is_not_classified(self):
        url = self.strong_url(1)
        report = self.engine(matches=[url], misses=[url]).audit()
        self.assertEqual(report["conflicting_label_urls"], 1)
        self.assertEqual(report["potential_false_positive_count"], 0)
        self.assertEqual(report["potential_false_negative_count"], 0)
        self.assertEqual(report["recommendations"], [])
        self.assertEqual(report["matched_statistics"]["sampled_count"], 1)
        self.assertEqual(report["missed_statistics"]["sampled_count"], 1)

    def test_duplicate_urls_do_not_duplicate_recommendations(self):
        url = self.strong_url(1)
        duplicate = url + "?utm_source=newsletter"
        evidence = crawl_record(
            url,
            "Mortgage and kitchen renovation guide for new homebuyers",
            "Homebuyers can compare mortgage financing and kitchen renovation plans.",
        )
        report = self.engine(misses=[url, duplicate], crawl_records=[evidence]).audit()
        article_recommendations = [item for item in report["recommendations"] if item["recommendation_type"] == "article"]
        self.assertEqual(report["missed_statistics"]["unique_urls"], 1)
        self.assertEqual(len(article_recommendations), 1)

    def test_unavailable_crawl_content_is_reported_without_error_flag(self):
        url = "https://example.com/unknown-page"
        report = self.engine(
            matches=[url],
            crawl_records=[crawl_record(url, "", "", status="failed")],
        ).audit()
        self.assertEqual(report["insufficient_evidence"]["count"], 1)
        self.assertEqual(report["potential_false_positive_count"], 0)
        self.assertEqual(report["potential_false_negative_count"], 0)

    def test_low_confidence_url_evidence_does_not_recommend(self):
        url = "https://unknown.example/article"
        report = self.engine(misses=[url]).audit()
        self.assertEqual(report["recommendations"], [])

    def test_repeated_low_evidence_topics_are_reported_but_withheld(self):
        urls = [
            "https://site1.example/kitchen/one",
            "https://site2.example/kitchen/two",
        ]
        report = self.engine(misses=urls).audit()
        kitchen = next(item for item in report["frequently_missed_topics"] if item["topic"] == "kitchen")
        self.assertEqual(kitchen["evidence_count"], 2)
        self.assertEqual(kitchen["recommendation_status"], "withheld")
        self.assertFalse(any(item["recommended_item"] == "kitchen" for item in report["recommendations"]))

    def test_cached_irrelevant_article_flags_potential_false_positive(self):
        url = "https://news.example/recipe/old-fashioned-pancakes"
        evidence = crawl_record(
            url,
            "Old-Fashioned Pancakes",
            "This recipe uses flour, milk, eggs, and butter. Cooking food in the kitchen at home.",
        )
        report = self.engine(matches=[url], crawl_records=[evidence]).audit()
        self.assertEqual(report["potential_false_positive_count"], 1)
        self.assertEqual(report["potential_false_positives"][0]["evidence_scope"], "article_content")

    def test_irrelevant_body_mention_does_not_create_missed_topic(self):
        url = "https://news.example/recipe/pancake-recipe"
        evidence = crawl_record(
            url,
            "Old-Fashioned Pancakes",
            "This recipe uses flour, milk, eggs, and butter. Cooking food in the kitchen at home.",
        )
        report = self.engine(misses=[url], crawl_records=[evidence]).audit()
        self.assertFalse(any(item["topic"] == "kitchen" for item in report["frequently_missed_topics"]))

    def test_cached_relevant_article_flags_potential_false_negative(self):
        url = "https://news.example/mortgage-renovation-kitchen-design"
        evidence = crawl_record(
            url,
            "Mortgage and kitchen renovation guide for new homebuyers",
            "Homebuyers can compare mortgage financing and kitchen renovation plans. "
            "This home design guide explains construction and remodeling options.",
        )
        report = self.engine(misses=[url], crawl_records=[evidence]).audit()
        self.assertEqual(report["potential_false_negative_count"], 1)
        self.assertEqual(report["potential_false_negatives"][0]["evidence_scope"], "article_content")

    def test_domain_recommendation_requires_high_domain_support_ratio(self):
        relevant = [self.strong_url(index) for index in range(3)]
        unrelated = "https://example.com/recipe/cooking/pancakes"
        report = self.engine(misses=relevant + [unrelated]).audit()
        self.assertFalse(any(item["recommendation_type"] == "domain" for item in report["recommendations"]))

    def test_domain_support_is_weighted_by_sampled_count(self):
        relevant = [self.strong_url(index) for index in range(4)]
        unrelated = "https://example.com/recipe/cooking/pancakes"
        frame = pd.DataFrame({
            "url": relevant + [unrelated],
            "sampled_count": [100, 100, 100, 100, 1000],
        })
        report = AuditEngine(miss_df=frame).audit()

        kitchen = next(
            item for item in report["recommendations"]
            if item["recommendation_type"] == "topic" and item["recommended_item"] == "kitchen"
        )
        self.assertEqual(kitchen["evidence_count"], 4)
        self.assertEqual(kitchen["sampled_count"], 400)
        self.assertFalse(any(item["recommendation_type"] == "domain" for item in report["recommendations"]))


if __name__ == "__main__":
    unittest.main()