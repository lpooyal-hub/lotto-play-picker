from __future__ import annotations

from itertools import combinations

from backend.app.lotto_model import build_pair_matrix
from backend.app.lotto_v3 import Random32, unique_tickets

STAT_VARIANTS = ("frequency", "pair", "frequency_pair")
SAMPLED_TICKETS = 512


def statistics_candidates(seed: int, number_scores: dict, pair_scores: dict, variants: tuple[str, ...]) -> dict:
    random = Random32(seed)
    shortlist = unique_tickets(random, SAMPLED_TICKETS)
    matrix = build_pair_matrix(pair_scores)
    components = [
        (sum(number_scores[n] for n in pick) / 6, sum(matrix[a][b] for a, b in combinations(pick, 2)) / 15)
        for pick in shortlist
    ]
    results = {}
    for variant in variants:
        weights = (int(variant != "pair"), int(variant != "frequency"))
        scored = sorted(
            zip(shortlist, components, strict=True),
            key=lambda entry: (-sum(weight * value for weight, value in zip(weights, entry[1], strict=True)), entry[0]),
        )
        used: set[int] = set()
        selected = []
        for pick, _ in scored:
            if used.isdisjoint(pick):
                selected.append(list(pick))
                used.update(pick)
                if len(selected) == 5:
                    break
        # Complete the disjoint portfolio with uniform sampling if the shortlist cannot.
        variant_random = Random32(seed ^ 0x8343EE29)
        while len(selected) < 5:
            pick = sorted(variant_random.sample([n for n in range(1, 46) if n not in used], 6))
            selected.append(pick)
            used.update(pick)
        results[variant] = selected
    return results
