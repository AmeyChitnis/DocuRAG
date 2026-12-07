import unittest

from metrics import hit_at_k, ndcg_at_k, precision_at_k, reciprocal_rank

URLS = ["a.html#x", "b.html#y", "gold.html#z", "c.html"]
GOLD = ["gold.html"]


class MetricTests(unittest.TestCase):
    def test_hit_at_k(self):
        self.assertEqual(hit_at_k(URLS, GOLD, 4), 1.0)
        self.assertEqual(hit_at_k(URLS, GOLD, 2), 0.0)

    def test_reciprocal_rank(self):
        self.assertAlmostEqual(reciprocal_rank(URLS, GOLD), 1 / 3)
        self.assertEqual(reciprocal_rank(URLS, ["missing.html"]), 0.0)

    def test_precision_at_k(self):
        self.assertEqual(precision_at_k(URLS, GOLD, 4), 0.25)

    def test_ndcg_perfect_ranking_is_one(self):
        self.assertAlmostEqual(ndcg_at_k(["gold.html#1", "gold.html#2"], GOLD, 4, total_relevant=2), 1.0)

    def test_ndcg_drops_when_relevant_result_is_lower(self):
        self.assertLess(ndcg_at_k(URLS, GOLD, 4, total_relevant=1), 1.0)