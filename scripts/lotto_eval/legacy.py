from __future__ import annotations

from itertools import chain, combinations
from math import comb

import numpy as np

from backend.app import lotto_model as legacy
from backend.app.lotto_number_model import build_number_rates

FEATURES = ("frequency", "pair", "sum", "odd_even", "low_high", "span", "consecutive", "last_digit")
WEIGHTS = (0.34, 0.12, 0.18, 0.09, 0.09, 0.1, 0.05, 0.03)
VARIANTS = ("B", *(f"B_without_{feature}" for feature in FEATURES), "B_without_diversity")
N = comb(legacy.CANDIDATE_POOL_SIZE, 6)


def positions() -> np.ndarray:
    return np.fromiter(
        chain.from_iterable(combinations(range(legacy.CANDIDATE_POOL_SIZE), 6)),
        dtype=np.int8, count=N * 6,
    ).reshape(N, 6)


def ticket_key(columns: np.ndarray) -> np.ndarray:
    # Base-64 digits encode six sorted numbers in the same order as tuple comparison.
    keys = columns[0].astype(np.int64)
    for column in columns[1:]:
        keys = (keys << 6) + column
    return keys


def score_features(columns: np.ndarray, number_scores: dict, pair_scores: dict, shape: dict) -> tuple:
    matrix = np.array(legacy.build_pair_matrix(pair_scores))
    levels = np.array(legacy.build_number_score_list(number_scores))
    total = columns.sum(axis=0)
    spread = columns[-1] - columns[0]
    odd = (columns & 1).sum(axis=0)
    low = (columns <= 22).sum(axis=0)
    adjacent = np.count_nonzero(np.diff(columns, axis=0) == 1, axis=0)
    digits = np.bitwise_or.reduce(1 << (columns.astype(np.int16) % 10), axis=0)
    distinct_digits = np.array([i.bit_count() for i in range(1024)])[digits]
    histogram = lambda name, index: np.array([shape[name].get(i, 0) for i in range(7)])[index]
    sum_scores = np.array([legacy.bell_score(i, shape["sumMean"], shape["sumStdev"]) for i in range(271)])
    spread_scores = np.array([legacy.bell_score(i, shape["spreadMean"], shape["spreadStdev"]) for i in range(45)])
    values = (
        sum(levels[column] for column in columns) / 6,
        sum(matrix[columns[i], columns[j]] for i, j in combinations(range(6), 2)) / 15,
        sum_scores[total], histogram("odd", odd), histogram("low", low), spread_scores[spread],
        histogram("consecutive", adjacent), histogram("lastDigits", distinct_digits),
    )
    return tuple(value * weight for value, weight in zip(values, WEIGHTS, strict=True))


def shortlist(columns: np.ndarray, scores: np.ndarray) -> list[dict]:
    k = legacy.SHORTLIST_SIZE
    cutoff = np.partition(scores, scores.size - k)[scores.size - k]
    higher = np.flatnonzero(scores > cutoff)
    tied = np.flatnonzero(scores == cutoff)[:k - len(higher)]
    retained = np.concatenate((higher, tied))
    ordered = retained[np.lexsort((retained, -scores[retained]))]
    return [{"combo": columns[:, i].tolist(), "quality": float(scores[i])} for i in ordered]


def prepare_signals(history: list[dict]) -> tuple:
    all_rates, rates = build_number_rates(history)
    return all_rates, rates, legacy.rank_normalize(rates), legacy.build_pair_scores(history)


def prepare_legacy(history: list[dict], grid: np.ndarray, signals: tuple) -> tuple:
    all_rates, rates, number_scores, pair_scores = signals
    pool = np.array(legacy.build_candidate_pool(rates, all_rates), dtype=np.int8)
    buckets = pool[grid].T
    historically_excluded = ticket_key(np.array([draw["numbers"] for draw in history]).T)
    columns = buckets[:, ~np.isin(ticket_key(buckets), historically_excluded, kind="sort")]
    features = score_features(columns, number_scores, pair_scores, legacy.build_shape_model(history))
    return columns, features


def generate_variant(columns: np.ndarray, features: tuple, omit: str | None = None) -> tuple:
    # Keep left-to-right v2.1 addition order and leave other coefficient magnitudes unchanged.
    ranked = shortlist(columns, sum(value for feature, value in zip(FEATURES, features, strict=True) if feature != omit))
    picks = [item["combo"] for item in ranked[:5]] if omit == "diversity" else legacy.select_diversified(ranked, 5)
    return picks, ranked
