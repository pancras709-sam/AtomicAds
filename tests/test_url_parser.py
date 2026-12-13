import unittest

from src.url_parser import (
    InvalidURLError,
    classify_numeric_segment,
    deduplicate_urls,
    normalize_url,
    parse_url,
)


class URLNormalizationTests(unittest.TestCase):
    def test_normal_url(self):
        parsed = parse_url("Zillow.com/Homes/For_Sale/")
        self.assertEqual(parsed.domain, "zillow.com")
        self.assertEqual(parsed.normalized, "https://zillow.com/Homes/For_Sale")
        self.assertIn("homes", parsed.tokens)
        self.assertIn("sale", parsed.tokens)

    def test_real_estate_phrase_is_tokenized_as_real_and_estate(self):
        parsed = parse_url("https://realtor.com/news/real-estate/home-buying-guide")

        self.assertIn("real", parsed.tokens)
        self.assertIn("estate", parsed.tokens)

    def test_tracking_parameters_removed(self):
        normalized = normalize_url(
            "https://example.com/real-estate?utm_source=google&fbclid=abc&gclid=123&page=2"
        )
        self.assertEqual(normalized, "https://example.com/real-estate?page=2")

    def test_fragment_removed(self):
        normalized = normalize_url("https://example.com/news/article#mortgage-rates")
        self.assertEqual(normalized, "https://example.com/news/article")

    def test_trailing_slash_removed(self):
        self.assertEqual(normalize_url("https://example.com/homes/"), "https://example.com/homes")

    def test_duplicate_url_normalization(self):
        urls = [
            "example.com/decor/?utm_source=test",
            "https://example.com/decor",
            "https://example.com/decor/#gallery",
        ]
        self.assertEqual(deduplicate_urls(urls), ["https://example.com/decor"])

    def test_numeric_date_is_identified_but_url_is_preserved(self):
        parsed = parse_url("https://example.com/2026/12/11/news/home-market")
        self.assertEqual(parsed.numeric_segments[:3], ("2026", "12", "11"))
        self.assertEqual(parsed.numeric_segment_types[:3], ("date", "date", "date"))
        self.assertIn("2026", parsed.normalized)
        self.assertNotIn("2026", parsed.tokens)

    def test_article_id_is_preserved_not_merged(self):
        first = parse_url("https://news.example.com/article/20802005.php")
        second = parse_url("https://news.example.com/article/20802006.php")
        self.assertNotEqual(first.normalized, second.normalized)
        self.assertEqual(first.numeric_segments, ("20802005",))
        self.assertEqual(first.numeric_segment_types, ("article_id",))

    def test_meaningful_numeric_segment_is_kept(self):
        parsed = parse_url("barndominiumlife.com/3-bedroom/barndominium-floor-plan")
        self.assertIn("3", parsed.tokens)
        self.assertIn("bedroom", parsed.tokens)
        standalone = parse_url("example.com/floor-plan/1234")
        self.assertEqual(standalone.numeric_segment_types, ("meaningful_numeric",))

    def test_numeric_classifier_boundaries(self):
        self.assertEqual(classify_numeric_segment("2026"), "year")
        self.assertEqual(classify_numeric_segment("20261211"), "date_yyyymmdd")
        self.assertEqual(classify_numeric_segment("20802005"), "article_id")
        self.assertEqual(classify_numeric_segment("1700000000"), "timestamp")
        self.assertEqual(classify_numeric_segment("1234"), "meaningful_numeric")

    def test_query_parameters_other_than_tracking_are_sorted(self):
        normalized = normalize_url("https://example.com/search?z=2&a=1")
        self.assertEqual(normalized, "https://example.com/search?a=1&z=2")

    def test_malformed_urls(self):
        malformed = ["", "not a url.com/path", "https:///missing-domain", "://broken", "https://exa mple.com"]
        for url in malformed:
            with self.subTest(url=url):
                with self.assertRaises(InvalidURLError):
                    normalize_url(url)

    def test_different_domains_remain_distinct(self):
        a = parse_url("https://zillow.com/homes/for-sale")
        b = parse_url("https://realtor.com/homes/for-sale")
        self.assertNotEqual(a.normalized, b.normalized)

    def test_urls_that_must_not_be_merged(self):
        christmas_a = parse_url("homesandgardens.com/decor/christmas-decor-a")
        christmas_b = parse_url("homesandgardens.com/decor/christmas-decor-b")
        self.assertNotEqual(christmas_a.normalized, christmas_b.normalized)


class DiverseDomainTests(unittest.TestCase):
    def test_entertainment_url(self):
        parsed = parse_url("people.com/celebrity/article-name")
        self.assertEqual(parsed.domain, "people.com")

    def test_sports_url(self):
        parsed = parse_url("espn.com/nba/story/_/id/50672256/game-report")
        self.assertEqual(parsed.domain, "espn.com")
        self.assertIn("nba", parsed.tokens)

    def test_finance_url(self):
        parsed = parse_url("finance.yahoo.com/quote/MSFT")
        self.assertEqual(parsed.domain, "finance.yahoo.com")
        self.assertIn("quote", parsed.tokens)

    def test_weather_url(self):
        parsed = parse_url("weather.com/weather/tenday/l/city")
        self.assertEqual(parsed.domain, "weather.com")

    def test_recipe_url(self):
        parsed = parse_url("allrecipes.com/recipe/21014/good-old-fashioned-pancakes")
        self.assertEqual(parsed.domain, "allrecipes.com")
        self.assertIn("pancakes", parsed.tokens)


if __name__ == "__main__":
    unittest.main()
