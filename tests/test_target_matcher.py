import unittest

from src.target_matcher import URLTargetMatcher


class URLTargetMatcherTests(unittest.TestCase):
    def test_longest_matching_target_wins(self):
        matcher = URLTargetMatcher([
            "example.com",
            "example.com/section",
            "example.com/section/page",
        ])
        self.assertEqual(
            matcher.match_target("https://example.com/section/page/article"),
            "example.com/section/page",
        )

    def test_exact_url_and_slash_boundary_prefix_match(self):
        matcher = URLTargetMatcher(["example.com/section/page"])
        self.assertEqual(matcher.match_target("example.com/section/page"), "example.com/section/page")
        self.assertEqual(matcher.match_target("example.com/section/page/child"), "example.com/section/page")
        self.assertEqual(matcher.match_target("example.com/section/page-two"), "")

    def test_similar_domain_names_do_not_match(self):
        matcher = URLTargetMatcher(["example.com"])
        self.assertEqual(matcher.match_target("otherexample.com/page"), "")
        self.assertEqual(matcher.match_target("example.co/page"), "")

    def test_subdomains_are_separate_sites(self):
        matcher = URLTargetMatcher(["example.com", "news.example.com/section"])
        self.assertEqual(matcher.match_target("shop.example.com/page"), "")
        self.assertEqual(matcher.match_target("news.example.com/section/article"), "news.example.com/section")

    def test_query_target_requires_exact_query(self):
        matcher = URLTargetMatcher(["example.com/article?id=12"])
        self.assertEqual(matcher.match_target("example.com/article?id=12"), "example.com/article?id=12")
        self.assertEqual(matcher.match_target("example.com/article?id=13"), "")
        self.assertEqual(matcher.match_target("example.com/article?id=12/child"), "")

    def test_invalid_targets_are_ignored(self):
        matcher = URLTargetMatcher(["not a url", "example.com/valid"])
        self.assertEqual(matcher.match_target("example.com/valid/child"), "example.com/valid")


if __name__ == "__main__":
    unittest.main()