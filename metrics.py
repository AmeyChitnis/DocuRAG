"""Retrieval and abstention metrics. Every function scores ONE question; evaluate.py averages them."""

import math


def is_relevant(url, gold):
    """A retrieved passage counts as relevant if its URL contains any gold fragment."""
    return any(fragment in url for fragment in gold)


def hit_at_k(urls, gold, k):
    """1.0 if at least one of the top-k results is relevant, else 0.0."""
    return 1.0 if any(is_relevant(url, gold) for url in urls[:k]) else 0.0


def reciprocal_rank(urls, gold):
    """1 / position of the first relevant result (1st -> 1.0, 2nd -> 0.5, none -> 0.0)."""
    for position, url in enumerate(urls, 1):
        if is_relevant(url, gold):
            return 1.0 / position
    return 0.0


def precision_at_k(urls, gold, k):
    """Share of the top-k slots that hold a relevant result."""
    top = urls[:k]
    return sum(is_relevant(url, gold) for url in top) / k if top else 0.0


def ndcg_at_k(urls, gold, k, total_relevant):
    """Normalised discounted cumulative gain with yes/no relevance.

    DCG rewards relevant results more the higher they rank: position i adds 1 / log2(i + 1).
    IDCG is the best possible DCG: all of the top min(k, total_relevant) slots relevant.
    """
    dcg = sum(1.0 / math.log2(i + 1) for i, url in enumerate(urls[:k], 1) if is_relevant(url, gold))
    ideal = sum(1.0 / math.log2(i + 1) for i in range(1, min(k, total_relevant) + 1))
    return dcg / ideal if ideal else 0.0