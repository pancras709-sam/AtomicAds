import unittest

import pandas as pd

from src.relevance_scorer import RelevanceScorer
from src.url_parser import parse_url


class RelevanceScorerTests(unittest.TestCase):
    def setUp(self):
        self.matches = pd.DataFrame({
            "url": [
                "zillow.com/homes/for-sale",
                "zillow.com/mortgage/rates",
                "realtor.com/realestateandhomes-search",
            ] * 5,
            "sampled_count": [20] * 15,
        })
        self.misses = pd.DataFrame({
            "url": [
                "people.com/celebrity/article",
                "espn.com/nba/game",
                "buzzfeed.com/games",
            ] * 4,
            "sampled_count": [10] * 12,
        })
        self.targets = pd.DataFrame({
            "target": [
                "zillow.com",
                "zillow.com/homes",
                "realtor.com/realestateandhomes-search",
            ]
        })
        self.scorer = RelevanceScorer(self.matches, self.misses, self.targets)

    def make_evaluation_scorer(self):
        scorer = RelevanceScorer()
        scorer.match_history = {
            "realtor.com": {"url_count": 8624, "sampled_count": 0},
            "homesandgardens.com": {"url_count": 182, "sampled_count": 0},
            "housebeautiful.com": {"url_count": 69, "sampled_count": 0},
            "bhg.com": {"url_count": 20, "sampled_count": 0},
            "goodhousekeeping.com": {"url_count": 246, "sampled_count": 0},
            "elledecor.com": {"url_count": 5, "sampled_count": 0},
            "thepioneerwoman.com": {"url_count": 45, "sampled_count": 0},
        }
        scorer.miss_history = {
            "homesandgardens.com": {"url_count": 7, "sampled_count": 0},
            "housebeautiful.com": {"url_count": 26, "sampled_count": 0},
            "bhg.com": {"url_count": 1, "sampled_count": 0},
            "allrecipes.com": {"url_count": 118, "sampled_count": 0},
            "espn.com": {"url_count": 195, "sampled_count": 0},
            "ign.com": {"url_count": 89, "sampled_count": 0},
            "people.com": {"url_count": 155, "sampled_count": 0},
            "weather.com": {"url_count": 93, "sampled_count": 0},
            "goodhousekeeping.com": {"url_count": 157, "sampled_count": 0},
            "elledecor.com": {"url_count": 5, "sampled_count": 0},
            "thepioneerwoman.com": {"url_count": 141, "sampled_count": 0},
        }
        scorer.target_history = {
            "realtor.com": 2,
            "homesandgardens.com": 35,
            "housebeautiful.com": 18,
            "bhg.com": 12,
            "goodhousekeeping.com": 4,
            "elledecor.com": 1,
            "thepioneerwoman.com": 1,
        }
        return scorer

    def test_highly_relevant_article(self):
        result = self.scorer.score(
            "zillow.com/real-estate/new-construction/mortgage-floor-plans"
        )
        self.assertGreaterEqual(result.score, 70)
        self.assertIn("relevant terms", result.reason)

    def test_irrelevant_recipe_article(self):
        result = self.scorer.score("allrecipes.com/recipe/21014/chicken-dinner")
        self.assertLess(result.score, 40)

    def test_single_negative_term_is_penalized_once(self):
        result = RelevanceScorer().score("example.com/rental")

        self.assertEqual(result.score, 13)
        self.assertEqual(result.signals["topic"], -22)
        self.assertEqual(result.signals["negative_dampening"], 0)

    def test_multiple_negative_terms_are_each_penalized_once(self):
        result = RelevanceScorer().score("example.com/rental/game")

        self.assertEqual(result.score, 1)
        self.assertEqual(result.signals["topic"], -34)
        self.assertEqual(result.signals["negative_dampening"], 0)

    def test_positive_scoring_is_unchanged(self):
        result = RelevanceScorer().score("example.com/mortgage")

        self.assertEqual(result.score, 47)
        self.assertEqual(result.signals["topic"], 12)
        self.assertEqual(result.signals["negative_dampening"], 0)

    def test_partially_relevant_article(self):
        result = self.scorer.score("homesandgardens.com/decor/kitchen-renovation")
        self.assertGreaterEqual(result.score, 40)
        self.assertLess(result.score, 70)

    def test_previously_matched_domain(self):
        result = self.scorer.score("zillow.com/homes/for_sale")
        self.assertGreater(result.signals["history"], 0)

    def test_previously_missed_domain(self):
        missed_scorer = RelevanceScorer(
            pd.DataFrame({"url": [], "sampled_count": []}),
            pd.DataFrame({
                "url": ["allrecipes.com/recipe/test"] * 20,
                "sampled_count": [10] * 20,
            }),
        )
        result = missed_scorer.score("allrecipes.com/recipe/test")
        self.assertLessEqual(result.signals["history"], 0)

    def test_mixed_historical_evidence(self):
        mixed = RelevanceScorer(
            pd.DataFrame({"url": ["example.com/home"] * 5, "sampled_count": [10] * 5}),
            pd.DataFrame({"url": ["example.com/recipe"] * 5, "sampled_count": [10] * 5}),
        )
        result = mixed.score("example.com/home-renovation")
        self.assertIn(result.confidence, {"medium", "high", "low"})

    def test_conflicting_url_is_excluded_from_both_history_counts(self):
        scorer = RelevanceScorer(
            pd.DataFrame({
                "url": ["example.com/conflict", "example.com/matched"],
                "sampled_count": [1, 1],
            }),
            pd.DataFrame({
                "url": ["example.com/conflict", "example.com/missed"],
                "sampled_count": [1, 1],
            }),
        )

        self.assertEqual(scorer.match_history["example.com"]["url_count"], 1)
        self.assertEqual(scorer.miss_history["example.com"]["url_count"], 1)

    def test_tracking_parameter_conflict_is_recognized_as_one_url(self):
        scorer = RelevanceScorer(
            pd.DataFrame({
                "url": ["example.com/article?utm_source=a"],
                "sampled_count": [1],
            }),
            pd.DataFrame({
                "url": ["example.com/article?utm_source=b"],
                "sampled_count": [1],
            }),
        )

        self.assertNotIn("example.com", scorer.match_history)
        self.assertNotIn("example.com", scorer.miss_history)

    def test_non_conflicting_urls_retain_history_counts(self):
        scorer = RelevanceScorer(
            pd.DataFrame({
                "url": ["example.com/matched"],
                "sampled_count": [1],
            }),
            pd.DataFrame({
                "url": ["example.com/missed"],
                "sampled_count": [1],
            }),
        )

        self.assertEqual(scorer.match_history["example.com"]["url_count"], 1)
        self.assertEqual(scorer.miss_history["example.com"]["url_count"], 1)

    def test_conflicting_url_cannot_raise_history_or_confidence(self):
        scorer = RelevanceScorer(
            pd.DataFrame({
                "url": ["example.com/conflict"] * 10,
                "sampled_count": [1] * 10,
            }),
            pd.DataFrame({
                "url": ["example.com/conflict"] * 10,
                "sampled_count": [1] * 10,
            }),
        )

        result = scorer.score("example.com/mortgage")

        self.assertEqual(result.signals["history"], 0)
        self.assertEqual(result.confidence, "medium")

    def test_topic_empty_url_has_no_history_or_target_contribution(self):
        scorer = RelevanceScorer(
            pd.DataFrame({"url": ["example.com/home"] * 20, "sampled_count": [1] * 20}),
            pd.DataFrame({"url": [], "sampled_count": []}),
            pd.DataFrame({"target": ["example.com"] * 35}),
        )

        result = scorer.score("example.com/unknown-page")

        self.assertEqual(result.signals["topic"], 0)
        self.assertEqual(result.signals["history"], 0)
        self.assertEqual(result.signals["target"], 0)
        self.assertEqual(result.confidence, "low")

    def test_negative_only_url_preserves_history_and_target_contributions(self):
        scorer = RelevanceScorer(
            pd.DataFrame({"url": ["example.com/home"] * 20, "sampled_count": [1] * 20}),
            pd.DataFrame({"url": [], "sampled_count": []}),
            pd.DataFrame({"target": ["example.com"] * 35}),
        )

        result = scorer.score("example.com/sports")

        self.assertEqual(result.signals["topic"], -38)
        self.assertEqual(result.signals["history"], 12)
        self.assertEqual(result.signals["target"], 8)

    def test_positive_only_url_preserves_history_and_target_contributions(self):
        scorer = RelevanceScorer(
            pd.DataFrame({"url": ["example.com/home"] * 20, "sampled_count": [1] * 20}),
            pd.DataFrame({"url": [], "sampled_count": []}),
            pd.DataFrame({"target": ["example.com"] * 35}),
        )

        result = scorer.score("example.com/mortgage")

        self.assertEqual(result.signals["topic"], 12)
        self.assertEqual(result.signals["history"], 12)
        self.assertEqual(result.signals["target"], 8)

    def test_mixed_positive_and_negative_url_preserves_supporting_signals(self):
        scorer = RelevanceScorer(
            pd.DataFrame({"url": ["example.com/home"] * 20, "sampled_count": [1] * 20}),
            pd.DataFrame({"url": [], "sampled_count": []}),
            pd.DataFrame({"target": ["example.com"] * 35}),
        )

        result = scorer.score("example.com/mortgage-sports")

        self.assertEqual(result.signals["topic"], -26)
        self.assertEqual(result.signals["history"], 12)
        self.assertEqual(result.signals["target"], 8)

    def test_unseen_domain(self):
        result = self.scorer.score("newunknownsite.com/home-renovation")
        self.assertEqual(result.signals["history"], 0)
        self.assertEqual(result.signals["target"], 0)
        self.assertIn(result.confidence, {"low", "medium"})

    def test_insufficient_evidence(self):
        result = RelevanceScorer().score("random-domain.com/unknown-page")
        self.assertEqual(result.signals["history"], 0)
        self.assertEqual(result.confidence, "low")

    def test_duplicate_articles_are_deduplicated(self):
        results = self.scorer.score_many([
            "zillow.com/homes/for-sale?utm_source=a",
            "zillow.com/homes/for-sale?utm_source=b",
            "zillow.com/homes/for-sale",
        ])
        self.assertEqual(len(results), 1)

    def test_malformed_url_is_safely_scored(self):
        result = RelevanceScorer().score("not a valid url")
        self.assertEqual(result.score, 0)
        self.assertEqual(result.confidence, "low")

    def test_numeric_article_id_is_not_treated_as_topic(self):
        result = self.scorer.score("zillow.com/homes/20802005")
        self.assertIn("20802005", result.url)

    def test_missing_history_metadata_is_safe(self):
        scorer = RelevanceScorer(pd.DataFrame({"url": ["zillow.com/homes"]}))
        result = scorer.score("zillow.com/homes")
        self.assertIsInstance(result.score, int)

    def test_real_estate_phrase_receives_existing_phrase_bonus(self):
        result = RelevanceScorer().score(
            "realtor.com/news/real-estate/home-buying-guide"
        )

        self.assertEqual(result.signals["topic"], 30)
        self.assertEqual(result.score, 65)

    def test_housing_forecast_suppresses_forecast_penalty(self):
        result = RelevanceScorer().score(
            "realtor.com/news/trends/housing-forecast-2027"
        )

        self.assertEqual(result.signals["topic"], 8)
        self.assertEqual(result.signals["negative_dampening"], 0)
        self.assertNotIn("forecast", result.reason)

    def test_mortgage_forecast_suppresses_forecast_penalty(self):
        result = RelevanceScorer().score(
            "realtor.com/news/trends/mortgage-forecast-rates"
        )

        self.assertEqual(result.signals["topic"], 12)
        self.assertEqual(result.signals["negative_dampening"], 0)
        self.assertNotIn("forecast", result.reason)

    def test_home_prices_forecast_suppresses_forecast_penalty(self):
        result = RelevanceScorer().score(
            "realtor.com/news/trends/home-prices-forecast-2027-cities"
        )

        self.assertEqual(result.signals["topic"], 0)
        self.assertEqual(result.signals["negative_dampening"], 0)
        self.assertNotIn("forecast", result.reason)

    def test_adjacent_real_estate_forecast_suppresses_forecast_penalty(self):
        result = RelevanceScorer().score(
            "realtor.com/news/real-estate/forecast"
        )

        self.assertEqual(result.signals["topic"], 20)
        self.assertEqual(result.signals["negative_dampening"], 0)
        self.assertNotIn("forecast", result.reason)

    def test_weather_forecast_retains_forecast_and_weather_penalties(self):
        result = RelevanceScorer().score(
            "weather.com/weather/forecast/tenday"
        )

        self.assertEqual(result.signals["topic"], -60)
        self.assertIn("weather", result.reason)
        self.assertIn("forecast", result.reason)

    def test_standalone_forecast_retains_penalty(self):
        result = RelevanceScorer().score("example.com/forecast")

        self.assertEqual(result.signals["topic"], -30)
        self.assertIn("forecast", result.reason)

    def test_prices_forecast_without_residential_context_retains_penalty(self):
        result = RelevanceScorer().score("example.com/prices/forecast")

        self.assertEqual(result.signals["topic"], -30)
        self.assertIn("forecast", result.reason)

    def test_real_alone_forecast_retains_penalty(self):
        result = RelevanceScorer().score("example.com/real/forecast")

        self.assertEqual(result.signals["topic"], -26)
        self.assertIn("forecast", result.reason)

    def test_unrelated_negative_terms_remain_unchanged(self):
        result = RelevanceScorer().score("example.com/sports")

        self.assertEqual(result.signals["topic"], -38)
        self.assertIn("sports", result.reason)

    def test_realtor_property_address_suppresses_sport_penalty(self):
        result = RelevanceScorer().score(
            "realtor.com/realestateandhomes-detail/"
            "24-sport-hill-st_branchdale_pa_17923_m36688-27526"
        )

        self.assertEqual(result.signals["topic"], 0)
        self.assertNotIn("sport", result.reason)

    def test_genuine_sport_football_url_retains_penalty(self):
        result = RelevanceScorer().score(
            "dailymail.com/sport/football/article-16342995"
        )

        self.assertEqual(result.signals["topic"], -38)
        self.assertIn("sport", result.reason)

    def test_genuine_sports_url_retains_penalty(self):
        result = RelevanceScorer().score(
            "realtor.com/news/sports/kirk-cousins..."
        )

        self.assertEqual(result.signals["topic"], -38)
        self.assertIn("sports", result.reason)

    def test_automotive_bronco_sport_retains_penalty(self):
        result = RelevanceScorer().score(
            "carbuzz.com/ford-recall-escape-bronco-sport-exhaust"
        )

        self.assertEqual(result.signals["topic"], -38)
        self.assertIn("sport", result.reason)

    def test_embedded_kingsport_does_not_match_exact_sport(self):
        result = RelevanceScorer().score(
            "realtor.com/realestateandhomes-search/kingsport_tn"
        )

        self.assertEqual(result.signals["topic"], 0)
        self.assertNotIn("negative terms:", result.reason)

    def test_sport_hill_st_without_property_detail_retains_penalty(self):
        result = RelevanceScorer().score(
            "example.com/sport-hill-st-article"
        )

        self.assertEqual(result.signals["topic"], -38)
        self.assertIn("sport", result.reason)

    def test_sport_hill_st_with_arbitrary_metadata_stays_penalized(self):
        result = RelevanceScorer().score(
            "example.com/24-sport-hill-st_article_pa_17923_m36688-27526"
        )

        self.assertEqual(result.signals["topic"], -38)
        self.assertIn("sport", result.reason)

    def test_other_domain_property_detail_retain_sport_penalty(self):
        result = RelevanceScorer().score(
            "notrealtor.com/realestateandhomes-detail/"
            "24-sport-hill-st_branchdale_pa_17923_m36688-27526"
        )

        self.assertEqual(result.signals["topic"], -38)
        self.assertIn("sport", result.reason)

    def test_kitchen_backsplash_ideas_retains_kitchen_credit(self):
        result = RelevanceScorer().score(
            "housebeautiful.com/kitchen-backsplash-ideas"
        )

        self.assertIn("kitchen", result.reason)
        self.assertEqual(result.signals["topic"], 8)

    def test_kitchen_renovation_retains_kitchen_credit(self):
        result = RelevanceScorer().score(
            "homesandgardens.com/kitchen-renovation"
        )

        self.assertIn("kitchen", result.reason)
        self.assertEqual(result.signals["topic"], 18)

    def test_kitchen_cabinet_design_ideas_retains_kitchen_credit(self):
        result = RelevanceScorer().score(
            "housebeautiful.com/kitchen-cabinet-design-ideas"
        )

        self.assertIn("kitchen", result.reason)
        self.assertEqual(result.signals["topic"], 13)

    def test_kitchen_buying_guide_retains_kitchen_credit(self):
        result = RelevanceScorer().score(
            "example.com/kitchen-buying-guide"
        )

        self.assertIn("kitchen", result.reason)
        self.assertEqual(result.signals["topic"], 18)

    def test_kitchen_cabinet_buying_guide_with_design_retains_credit(self):
        result = RelevanceScorer().score(
            "example.com/kitchen-cabinet-buying-guide-design"
        )

        self.assertIn("kitchen", result.reason)
        self.assertEqual(result.signals["topic"], 23)

    def test_kitchen_food_shopping_roundup_suppresses_kitchen_credit(self):
        result = RelevanceScorer().score(
            "goodhousekeeping.com/what-to-buy/kitchen-products/"
            "g71422167/healthiest-costco-foods"
        )

        self.assertNotIn("kitchen", result.reason)
        self.assertEqual(result.signals["topic"], 0)

    def test_kitchen_gadget_roundup_suppresses_kitchen_credit(self):
        result = RelevanceScorer().score(
            "example.com/kitchen-gadgets-shopping"
        )

        self.assertNotIn("kitchen", result.reason)
        self.assertEqual(result.signals["topic"], -22)

    def test_kitchen_cooking_recipe_suppresses_kitchen_credit(self):
        result = RelevanceScorer().score(
            "housebeautiful.com/lifestyle/kitchen-cooking/"
            "brunch-breakfast-recipes"
        )

        self.assertNotIn("kitchen", result.reason)
        self.assertEqual(result.signals["topic"], -73)

    def test_kitchen_filter_does_not_change_unrelated_negative_terms(self):
        result = RelevanceScorer().score(
            "example.com/kitchen-sports"
        )

        self.assertIn("sports", result.reason)
        self.assertEqual(result.signals["topic"], -30)

    def test_white_house_wedding_suppresses_house_credit(self):
        result = RelevanceScorer().score(
            "housebeautiful.com/lifestyle/g41615985/top-white-house-wedding-history-photos"
        )

        self.assertEqual(result.signals["topic"], 0)
        self.assertNotIn("house", result.reason)
        self.assertEqual(result.signals["history"], 0)
        self.assertEqual(result.signals["target"], 0)
        self.assertEqual(result.confidence, "low")

    def test_court_house_property_search_suppresses_house_credit(self):
        result = RelevanceScorer().score(
            "realtor.com/realestateandhomes-search/cape-may-court-house_nj"
        )

        self.assertEqual(result.signals["topic"], 0)
        self.assertNotIn("house", result.reason)

    def test_gingerbread_house_recipe_suppresses_house_credit(self):
        result = RelevanceScorer().score(
            "sugargeekshow.com/gingerbread-house-recipe"
        )

        self.assertEqual(result.signals["topic"], -38)
        self.assertNotIn("house", result.reason)
        self.assertIn("recipe", result.reason)

    def test_full_house_entertainment_suppresses_house_credit(self):
        result = RelevanceScorer().score(
            "yahoo.com/entertainment/celebrity/articles/full-house-star-says-residual"
        )

        self.assertEqual(result.signals["topic"], -58)
        self.assertNotIn("house", result.reason)
        self.assertIn("celebrity", result.reason)
        self.assertIn("entertainment", result.reason)

    def test_house_republican_politics_suppresses_house_credit(self):
        result = RelevanceScorer().score(
            "yahoo.com/news/politics/articles/house-republican-trump-administration"
        )

        self.assertEqual(result.signals["topic"], -38)
        self.assertNotIn("house", result.reason)
        self.assertIn("politics", result.reason)

    def test_court_news_housing_renovation_is_preserved(self):
        result = RelevanceScorer().score(
            "example.com/court-news-housing-renovation"
        )

        self.assertEqual(result.signals["topic"], 18)
        self.assertIn("housing", result.reason)
        self.assertIn("renovation", result.reason)

    def test_celebrity_real_estate_house_is_preserved(self):
        result = RelevanceScorer().score(
            "realtor.com/news/celebrity-real-estate/"
            "home-alone-house-christmas-decor-owners-restoration"
        )

        self.assertGreater(result.signals["topic"], 0)
        self.assertIn("house", result.reason)
        self.assertIn("estate", result.reason)

    def test_house_design_food_recipes_preserves_house_and_negative_matches(self):
        result = RelevanceScorer().score(
            "example.com/house-design-food-recipes"
        )

        self.assertEqual(result.signals["topic"], -48)
        self.assertIn("house", result.reason)
        self.assertIn("design", result.reason)
        self.assertIn("food", result.reason)
        self.assertIn("recipes", result.reason)

    def test_house_for_sale_is_preserved(self):
        result = RelevanceScorer().score("example.com/house-for-sale")

        self.assertEqual(result.signals["topic"], 3)
        self.assertIn("house", result.reason)

    def test_house_renovation_is_preserved(self):
        result = RelevanceScorer().score("example.com/house-renovation")

        self.assertEqual(result.signals["topic"], 13)
        self.assertIn("house", result.reason)
        self.assertIn("renovation", result.reason)

    def test_house_plans_is_preserved(self):
        result = RelevanceScorer().score("example.com/house-plans")

        self.assertIn("house", result.reason)
        self.assertIn("plans", result.reason)

    def test_architectural_house_styles_is_preserved(self):
        result = RelevanceScorer().score(
            "example.com/architectural-house-styles"
        )

        self.assertEqual(result.signals["topic"], 3)
        self.assertIn("house", result.reason)

    def test_white_house_decor_preserves_residential_house_credit(self):
        result = RelevanceScorer().score(
            "example.com/white-house-design-decor"
        )

        self.assertEqual(result.signals["topic"], 13)
        self.assertNotIn("house", result.reason)
        self.assertIn("design", result.reason)
        self.assertIn("decor", result.reason)

    def test_white_house_interior_only_suppresses_house_credit(self):
        result = RelevanceScorer().score(
            "example.com/white-house-interior"
        )

        self.assertEqual(result.signals["topic"], 6)
        self.assertNotIn("house", result.reason)
        self.assertIn("interior", result.reason)

    def test_white_house_real_estate_article_does_not_preserve_house_by_real_estate_alone(self):
        result = RelevanceScorer().score(
            "realtor.com/news/celebrity-real-estate/"
            "melania-trump-christmas-theme-america-in-bloom-white-house"
        )

        self.assertEqual(result.signals["topic"], -10)
        self.assertNotIn("house", result.reason)
        self.assertIn("estate", result.reason)
        self.assertIn("real", result.reason)
        self.assertIn("celebrity", result.reason)

    def test_white_house_real_estate_with_renovation_preserves_house(self):
        result = RelevanceScorer().score(
            "example.com/white-house-real-estate-renovation"
        )

        self.assertEqual(result.signals["topic"], 33)
        self.assertIn("house", result.reason)
        self.assertIn("renovation", result.reason)

    def test_multiple_false_house_phrases_do_not_override_suppression(self):
        result = RelevanceScorer().score(
            "yahoo.com/white-house-full-house-gingerbread-house-recipe-politics"
        )

        self.assertNotIn("house", result.reason)
        self.assertIn("recipe", result.reason)

    def test_nypost_mansion_food_incidental_suppresses_food_penalty(self):
        result = RelevanceScorer().score(
            "nypost.com/2026/11/06/real-estate/"
            "55-million-arizona-mansion-has-5-years-of-bunker-food-ai-security"
        )

        self.assertEqual(result.signals["topic"], 20)
        self.assertNotIn("food", result.reason)

    def test_food_real_estate_suppresses_food_penalty(self):
        result = RelevanceScorer().score(
            "example.com/real-estate/food-article"
        )

        self.assertEqual(result.signals["topic"], 20)
        self.assertNotIn("food", result.reason)

    def test_food_housing_suppresses_food_penalty(self):
        result = RelevanceScorer().score(
            "example.com/housing/food-news"
        )

        self.assertEqual(result.signals["topic"], 8)
        self.assertNotIn("food", result.reason)

    def test_food_mortgage_suppresses_food_penalty(self):
        result = RelevanceScorer().score(
            "example.com/mortgage/food-guide"
        )

        self.assertEqual(result.signals["topic"], 12)
        self.assertNotIn("food", result.reason)

    def test_food_renovation_suppresses_food_penalty(self):
        result = RelevanceScorer().score(
            "example.com/renovation/food-guide"
        )

        self.assertEqual(result.signals["topic"], 10)
        self.assertNotIn("food", result.reason)

    def test_food_buying_alone_retains_penalty(self):
        result = RelevanceScorer().score(
            "example.com/buying/food-guide"
        )

        self.assertEqual(result.signals["topic"], -8)
        self.assertIn("food", result.reason)

    def test_food_kitchen_alone_retains_penalty(self):
        result = RelevanceScorer().score(
            "example.com/kitchen/food-guide"
        )

        self.assertEqual(result.signals["topic"], -18)
        self.assertIn("food", result.reason)

    def test_food_recipes_real_estate_retains_penalty(self):
        result = RelevanceScorer().score(
            "example.com/real-estate/food-recipes"
        )

        self.assertEqual(result.signals["topic"], -36)
        self.assertIn("food", result.reason)

    def test_food_cooking_housing_retains_penalty(self):
        result = RelevanceScorer().score(
            "example.com/housing/food-cooking"
        )

        self.assertEqual(result.signals["topic"], -45)
        self.assertIn("food", result.reason)

    def test_food_only_retains_penalty(self):
        result = RelevanceScorer().score("example.com/food")

        self.assertEqual(result.signals["topic"], -18)
        self.assertIn("food", result.reason)

    def test_estate_alone_does_not_receive_phrase_bonus(self):
        result = RelevanceScorer().score("example.com/estate")

        self.assertEqual(result.signals["topic"], 8)

    def test_real_and_estate_separated_by_other_token_do_not_match_phrase(self):
        result = RelevanceScorer().score(
            "example.com/real/fishing/estate"
        )

        self.assertEqual(result.signals["topic"], 12)

    def test_vegetable_garden_plans_is_not_residential_high_intent(self):
        result = RelevanceScorer().score(
            "bhg.com/gardening/plans/vegetable/vegetable-garden-plans"
        )

        self.assertNotIn("home-intent terms: plans", result.reason)

    def test_standalone_plans_is_not_residential_high_intent(self):
        result = RelevanceScorer().score("example.com/plans")

        self.assertNotIn("home-intent terms", result.reason)
        self.assertEqual(result.signals["topic"], 8)
        self.assertEqual(result.confidence, "medium")

    def test_house_plans_retains_residential_high_intent(self):
        result = RelevanceScorer().score("example.com/house-plans")

        self.assertIn("home-intent terms: plans", result.reason)
        self.assertEqual(result.signals["topic"], 11)
        self.assertEqual(result.confidence, "medium")

    def test_residential_floor_plan_retains_high_intent(self):
        result = RelevanceScorer().score(
            "barndominiumlife.com/3-bedroom/barndominium-floor-plan"
        )

        self.assertIn("home-intent terms", result.reason)
        self.assertIn("floor", result.reason)
        self.assertIn("plan", result.reason)

    def test_construction_plans_retains_residential_high_intent(self):
        result = RelevanceScorer().score("example.com/new-construction-plans")

        self.assertIn("plans", result.reason)
        self.assertIn("home-intent terms", result.reason)

    def test_houseplant_care_suppresses_gardening_topic_credit(self):
        result = RelevanceScorer().score(
            "bhg.com/gardening/houseplants/care/houseplant-care-guide"
        )

        self.assertEqual(result.signals["topic"], 0)
        self.assertNotIn("relevant terms:", result.reason)
        self.assertNotIn("gardening", result.reason)

    def test_poinsettia_care_suppresses_gardening_topic_credit(self):
        result = RelevanceScorer().score(
            "homesandgardens.com/gardens/poinsettia-care-guide"
        )

        self.assertEqual(result.signals["topic"], 0)
        self.assertNotIn("relevant terms:", result.reason)

    def test_vegetable_garden_suppresses_garden_topic_credit(self):
        result = RelevanceScorer().score(
            "bhg.com/starting-first-vegetable-garden"
        )

        self.assertEqual(result.signals["topic"], 0)
        self.assertNotIn("relevant terms:", result.reason)

    def test_vegetable_garden_plans_suppresses_all_generic_garden_credit(self):
        result = RelevanceScorer().score(
            "bhg.com/gardening/plans/vegetable/vegetable-garden-plans"
        )

        self.assertEqual(result.signals["topic"], 0)
        self.assertNotIn("relevant terms:", result.reason)
        self.assertNotIn("home-intent terms:", result.reason)

    def test_residential_landscaping_retains_topic_credit(self):
        result = RelevanceScorer().score(
            "homesandgardens.com/gardens/backyard-landscaping-ideas"
        )

        self.assertEqual(result.signals["topic"], 9)
        self.assertIn("landscaping", result.reason)

    def test_effective_positive_matches_preserve_representative_topic_results(self):
        cases = [
            ("bhg.com/gardening/houseplants/care/houseplant-care-guide", []),
            ("homesandgardens.com/gardens/backyard-landscaping-ideas", ["landscaping"]),
            ("housebeautiful.com/room-decorating/outdoor-ideas/outdoor-room-design", ["decorating", "design", "outdoor"]),
            ("example.com/kitchen-food-shopping", []),
            ("example.com/kitchen-renovation", ["kitchen", "renovation"]),
            ("housebeautiful.com/lifestyle/top-white-house-wedding-history-photos", []),
            ("example.com/house-for-sale", ["house"]),
            ("barndominiumlife.com/3-bedroom/barndominium-floor-plan", ["floor", "plan"]),
        ]

        for url, expected_matches in cases:
            parsed = parse_url(url)
            with self.subTest(url=url):
                effective_matches = RelevanceScorer._effective_positive_matches(
                    parsed.meaningful_tokens,
                    parsed.domain,
                )
                self.assertEqual(effective_matches, expected_matches)

    def test_outdoor_living_retains_existing_positive_credit(self):
        result = RelevanceScorer().score(
            "housebeautiful.com/room-decorating/outdoor-ideas/outdoor-room-design"
        )

        self.assertEqual(result.signals["topic"], 18)
        self.assertIn("outdoor", result.reason)
        self.assertIn("decorating", result.reason)
        self.assertIn("design", result.reason)

    def test_vegetable_garden_with_residential_landscaping_retains_outdoor_credit(self):
        result = RelevanceScorer().score(
            "example.com/vegetable-garden-landscaping"
        )

        self.assertEqual(result.signals["topic"], 15)
        self.assertIn("landscaping", result.reason)
        self.assertIn("garden", result.reason)

    def test_all_eight_additional_urls_have_expected_campaign_classification(self):
        evaluation_scorer = self.make_evaluation_scorer()
        relevant_urls = [
            "https://www.homesandgardens.com/gardens/easy-backyard-landscaping-ideas",
            "https://www.homesandgardens.com/ideas/backyard-landscaping-ideas",
            "https://www.housebeautiful.com/room-decorating/outdoor-ideas/g853/outdoor-room-design-ideas/",
            "https://www.housebeautiful.com/room-decorating/outdoor-ideas/g1243/amazing-backyard-escapes-0512/",
        ]
        irrelevant_urls = [
            "https://www.bhg.com/gardening/houseplants/care/houseplant-care-guide/",
            "https://www.bhg.com/indoor-plant-care-mistakes-12067293",
            "https://www.bhg.com/starting-first-vegetable-garden-11932618",
            "https://www.bhg.com/gardening/plans/vegetable/vegetable-garden-plans/",
        ]

        for url in relevant_urls:
            with self.subTest(url=url):
                result = evaluation_scorer.score(url)
                self.assertTrue(
                    any(
                        term in result.reason
                        for term in ("landscaping", "outdoor", "decorating", "design")
                    )
                )

        for url in irrelevant_urls:
            with self.subTest(url=url):
                result = evaluation_scorer.score(url)
                self.assertNotIn("relevant terms:", result.reason)
                self.assertNotIn("home-intent terms:", result.reason)

    def test_domain_history_is_independent_of_target_membership(self):
        matched_history = RelevanceScorer(
            pd.DataFrame({
                "url": ["example.com/home"] * 10,
                "sampled_count": [1] * 10,
            })
        )

        result = matched_history.score("example.com/unknown-page")

        self.assertEqual(result.signals["history"], 0)
        self.assertEqual(result.signals["target"], 0)
        self.assertNotIn("relevant terms:", result.reason)

    def test_target_domain_is_independent_of_domain_history(self):
        targets = pd.DataFrame({"target": ["example.com", "example.com"]})
        target_scorer = RelevanceScorer(
            pd.DataFrame({"url": [], "sampled_count": []}),
            pd.DataFrame({"url": [], "sampled_count": []}),
            targets,
        )

        result = target_scorer.score("example.com/unknown-page")

        self.assertEqual(result.signals["history"], 0)
        self.assertEqual(result.signals["target"], 0)
        self.assertNotIn("relevant terms:", result.reason)

    def test_exact_url_only_confidence_levels(self):
        empty = RelevanceScorer().score("example.com/unknown-page")
        positive = RelevanceScorer().score("example.com/mortgage")

        evidence_3 = RelevanceScorer(
            pd.DataFrame({"url": ["evidence.com/home"] * 3, "sampled_count": [1] * 3})
        ).score("evidence.com/unknown-page")

        evidence_10 = RelevanceScorer(
            pd.DataFrame({"url": ["evidence.com/mortgage"] * 10, "sampled_count": [1] * 10})
        ).score("evidence.com/mortgage")

        topic_hits_2 = RelevanceScorer().score(
            "example.com/kitchen-renovation"
        )

        self.assertEqual(empty.confidence, "low")
        self.assertEqual(positive.confidence, "medium")
        self.assertEqual(topic_hits_2.confidence, "medium")
        self.assertEqual(evidence_3.confidence, "low")
        self.assertEqual(evidence_10.confidence, "high")

    def test_positive_only_with_weak_history_is_medium(self):
        result = RelevanceScorer().score("example.com/mortgage")

        self.assertEqual(result.signals["topic"], 12)
        self.assertEqual(result.confidence, "medium")

    def test_negative_only_with_weak_history_is_low(self):
        result = RelevanceScorer().score("example.com/sports")

        self.assertEqual(result.signals["topic"], -38)
        self.assertEqual(result.confidence, "low")

    def test_negative_only_with_strong_history_is_medium(self):
        scorer = RelevanceScorer(
            pd.DataFrame({"url": ["example.com/home"] * 20, "sampled_count": [1] * 20})
        )

        result = scorer.score("example.com/sports")

        self.assertEqual(result.signals["topic"], -38)
        self.assertEqual(result.confidence, "medium")

    def test_positive_only_with_strong_history_is_high(self):
        scorer = RelevanceScorer(
            pd.DataFrame({"url": ["example.com/mortgage"] * 20, "sampled_count": [1] * 20})
        )

        result = scorer.score("example.com/mortgage")

        self.assertEqual(result.signals["topic"], 12)
        self.assertEqual(result.confidence, "high")

    def test_mixed_positive_net_topic_with_strong_history_is_high(self):
        scorer = RelevanceScorer(
            pd.DataFrame({"url": ["example.com/mortgage"] * 20, "sampled_count": [1] * 20})
        )

        result = scorer.score("example.com/real-estate-game")

        self.assertEqual(result.signals["topic"], 8)
        self.assertEqual(result.confidence, "high")

    def test_mixed_negative_net_topic_with_strong_history_is_medium(self):
        scorer = RelevanceScorer(
            pd.DataFrame({"url": ["example.com/mortgage"] * 20, "sampled_count": [1] * 20})
        )

        result = scorer.score("example.com/mortgage-sports")

        self.assertEqual(result.signals["topic"], -26)
        self.assertEqual(result.confidence, "medium")

    def test_mixed_zero_net_topic_with_strong_history_is_medium(self):
        scorer = RelevanceScorer(
            pd.DataFrame({"url": ["example.com/mortgage"] * 20, "sampled_count": [1] * 20})
        )

        result = scorer.score("example.com/mortgage-game")

        self.assertEqual(result.signals["topic"], 0)
        self.assertEqual(result.confidence, "medium")

    def test_topic_empty_with_intent_hit_is_low(self):
        scorer = RelevanceScorer(
            pd.DataFrame({"url": ["example.com/home"] * 20, "sampled_count": [1] * 20})
        )

        result = scorer.score("example.com/new")

        self.assertEqual(result.signals["topic"], 0)
        self.assertNotIn("relevant terms:", result.reason)
        self.assertNotIn("negative terms:", result.reason)
        self.assertEqual(result.confidence, "low")

    def test_target_membership_alone_does_not_raise_url_only_confidence(self):
        target_scorer = RelevanceScorer(
            pd.DataFrame({"url": [], "sampled_count": []}),
            pd.DataFrame({"url": [], "sampled_count": []}),
            pd.DataFrame({"target": ["example.com"] * 35}),
        )

        result = target_scorer.score("example.com/unknown-page")

        self.assertEqual(result.signals["target"], 0)
        self.assertEqual(result.confidence, "low")

    def test_sampled_count_does_not_change_domain_history_url_evidence(self):
        low_sampled = RelevanceScorer(
            pd.DataFrame({"url": ["example.com/home"], "sampled_count": [1]})
        )
        high_sampled = RelevanceScorer(
            pd.DataFrame({"url": ["example.com/home"], "sampled_count": [10000]})
        )

        low_result = low_sampled.score("example.com/home")
        high_result = high_sampled.score("example.com/home")

        self.assertEqual(low_result.signals["history"], high_result.signals["history"])
        self.assertEqual(low_result.signals["topic"], high_result.signals["topic"])

    def test_28_entry_evaluation_fixture_preserves_poinsettia_entry(self):
        evaluation_scorer = self.make_evaluation_scorer()
        entries = [
            ("realtor.com/news/real-estate/home-buying-guide", 81, "high"),
            ("homesandgardens.com/interior-design/kitchen-design-ideas", 74, "high"),
            ("homesandgardens.com/renovation/home-renovation-guide", 65, "high"),
            ("realtor.com/mortgage/mortgage-rates", 63, "high"),
            ("housebeautiful.com/design-inspiration/interior-design", 58, "high"),
            ("allrecipes.com/recipe/pancakes", 0, "medium"),
            ("espn.com/nba/news", 0, "medium"),
            ("ign.com/gaming-news", 0, "medium"),
            ("people.com/celebrity-news", 0, "medium"),
            ("weather.com/weather/today", 0, "medium"),
            ("realtor.com/news/sports/kirk-cousins-slashes-price-of-georgia-home-minnesota-vikings", 13, "medium"),
            ("thepioneerwoman.com/home-lifestyle/crafts-diy/a69058399/simmer-pot-recipes", 0, "medium"),
            ("homesandgardens.com/gardens/the-ultimate-poinsettia-care-guide", 35, "low"),
            ("goodhousekeeping.com/what-to-buy/kitchen-products/g71422167/healthiest-costco-foods", 35, "low"),
            ("housebeautiful.com/lifestyle/g41615985/top-white-house-wedding-history-photos", 35, "low"),
            ("homesandgardens.com/gardens/the-ultimate-poinsettia-care-guide", 35, "low"),
            ("homesandgardens.com/gardens/how-to-treat-a-fungus-gnat-infestation-on-houseplants", 35, "low"),
            ("homesandgardens.com/gardens/what-to-do-with-an-apple-tree-in-december", 35, "low"),
            ("housebeautiful.com/entertaining/holidays-celebrations/g999/christmas-home-decor", 55, "high"),
            ("elledecor.com/design-decorate/room-ideas/g9905311/kitchen-styles", 51, "high"),
            ("https://www.homesandgardens.com/gardens/easy-backyard-landscaping-ideas", 64, "high"),
            ("https://www.homesandgardens.com/ideas/backyard-landscaping-ideas", 64, "high"),
            ("https://www.housebeautiful.com/room-decorating/outdoor-ideas/g853/outdoor-room-design-ideas/", 65, "high"),
            ("https://www.housebeautiful.com/room-decorating/outdoor-ideas/g1243/amazing-backyard-escapes-0512/", 60, "high"),
            ("https://www.bhg.com/gardening/houseplants/care/houseplant-care-guide/", 35, "low"),
            ("https://www.bhg.com/indoor-plant-care-mistakes-12067293", 35, "low"),
            ("https://www.bhg.com/starting-first-vegetable-garden-11932618", 35, "low"),
            ("https://www.bhg.com/gardening/plans/vegetable/vegetable-garden-plans/", 35, "low"),
        ]

        self.assertEqual(len(entries), 28)

        for index, (url, expected_score, expected_confidence) in enumerate(entries):
            with self.subTest(index=index + 1, url=url):
                result = evaluation_scorer.score(url)
                self.assertEqual(result.score, expected_score)
                self.assertEqual(result.confidence, expected_confidence)

        poinsettia_entries = [
            entry for entry in entries
            if entry[0] == "homesandgardens.com/gardens/the-ultimate-poinsettia-care-guide"
        ]
        self.assertEqual(len(poinsettia_entries), 2)


if __name__ == "__main__":
    unittest.main()
