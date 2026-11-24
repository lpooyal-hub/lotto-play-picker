from __future__ import annotations

from collections import Counter
from itertools import combinations
from math import comb
from statistics import mean

import numpy as np

from backend.app.lotto_number_model import BASE_NUMBER_RATE, RECENT_DECAY, blend_rates, smoothed_rate
from .draws import TICKET_PRICE_FROM_DRAW_88


def evaluate(draw: dict, picks: list[list[int]], seconds: float) -> dict:
    if (len(picks) != 5 or len({tuple(sorted(pick)) for pick in picks}) != 5
            or any(len(pick) != 6 or len(set(pick)) != 6 or not all(type(n) is int and 1 <= n <= 45 for n in pick) for pick in picks)):
        raise ValueError("A portfolio must contain five distinct valid tickets")
    main = set(draw["numbers"])
    hits = [len(main.intersection(ticket)) for ticket in picks]
    ranks = [
        1 if count == 6 else (2 if draw["bonus"] in ticket else 3) if count == 5
        else 4 if count == 4 else 5 if count == 3 else None
        for ticket, count in zip(picks, hits, strict=True)
    ]
    amounts = [draw["prizes"].get(rank) if rank else 0 for rank in ranks]
    return {
        "draw": draw["drawNo"], "mean_hits": mean(hits), "best": max(hits),
        "at_least_3": sum(count >= 3 for count in hits) / 5,
        "at_least_4": sum(count >= 4 for count in hits) / 5,
        "overlap": mean(len(set(a).intersection(b)) for a, b in combinations(picks, 2)),
        "unique_numbers": len({n for ticket in picks for n in ticket}),
        "known_prize": sum(amount for amount in amounts if amount is not None),
        "unknown_winners": sum(amount is None for amount in amounts),
        "ranks": ranks, "hits": hits, "picks": picks, "seconds": seconds,
    }


def summarize(rows: list[dict], complete: set[int]) -> dict:
    cost = len(rows) * 5 * TICKET_PRICE_FROM_DRAW_88
    known = sum(row["known_prize"] for row in rows)
    unknown = sum(row["unknown_winners"] for row in rows)
    covered = [row for row in rows if row["draw"] in complete]
    covered_cost = len(covered) * 5 * TICKET_PRICE_FROM_DRAW_88
    covered_prize = sum(row["known_prize"] for row in covered)
    return {
        "rounds": len(rows), "tickets": 5 * len(rows),
        **{key: mean(row[key] for row in rows) for key in METRICS},
        "best_histogram": dict(sorted(Counter(row["best"] for row in rows).items())),
        "tickets_at_least_3": sum(round(row["at_least_3"] * 5) for row in rows),
        "tickets_at_least_4": sum(round(row["at_least_4"] * 5) for row in rows),
        "rank_counts": dict(sorted(Counter(rank for row in rows for rank in row["ranks"] if rank).items())),
        "simulated_cost_krw": cost,
        "total_prize_krw": None if unknown else known,
        "known_prize_krw": known,
        "unknown_winning_tickets": unknown,
        "roi": None if unknown else (known - cost) / cost,
        "common_prize_rounds": len(covered),
        "common_prize_cost_krw": covered_cost,
        "common_prize_krw": covered_prize,
        "common_prize_roi": (covered_prize - covered_cost) / covered_cost if covered_cost else None,
        "generation_seconds": sum(row["seconds"] for row in rows),
    }


METRICS = ("mean_hits", "best", "at_least_3", "at_least_4", "overlap", "unique_numbers")


def paired_bootstrap(rows: list[dict], reference: list[dict], indices: np.ndarray) -> dict:
    if [row["draw"] for row in rows] != [row["draw"] for row in reference]:
        raise ValueError("Paired evaluation requires the same draws")
    output = {}
    for key in METRICS:
        difference = np.array([a[key] - b[key] for a, b in zip(rows, reference, strict=True)])
        resampled = difference[indices].mean(axis=1)
        output[key] = {"delta": float(difference.mean()), "ci95": np.quantile(resampled, [0.025, 0.975]).tolist()}
    return output


def bootstrap_indices(rounds: int, sequence_seed: int, replicates: int, block_size: int) -> np.ndarray:
    # Draw circular blocks of paired round-level data rather than resampling individual tickets.
    generator = np.random.Generator(np.random.PCG64(sequence_seed))
    blocks = (rounds + block_size - 1) // block_size
    starts = generator.integers(0, rounds, size=(replicates, blocks, 1))
    return ((starts + np.arange(block_size)) % rounds).reshape(replicates, -1)[:, :rounds]


def brier(draws: list[dict]) -> dict:
    counts = [0] * 46
    recent = [0.0] * 46
    weight = 0.0
    errors = [[], [], []]
    for i, draw in enumerate(draws):
        winning = set(draw["numbers"])
        if i >= 100:
            round_error = [0.0] * 3
            for n in range(1, 46):
                observed = int(n in winning)
                full = smoothed_rate(counts[n], i, 24)
                blend = blend_rates(full, smoothed_rate(recent[n], weight, 16))
                for j, probability in enumerate((BASE_NUMBER_RATE, full, blend)):
                    round_error[j] += (probability - observed) ** 2 / 45
            for values, error in zip(errors, round_error, strict=True):
                values.append(error)
        recent = [value * RECENT_DECAY for value in recent]
        for n in winning:
            counts[n] += 1
            recent[n] += 1
        weight = weight * RECENT_DECAY + 1
    return {
        "first_draw": 101, "last_draw": draws[-1]["drawNo"],
        "uniform": mean(errors[0]), "all_time": mean(errors[1]), "blend_25": mean(errors[2]),
    }


def exact_null() -> dict:
    total = comb(45, 6)
    probabilities = {"mean_hits": 0.8, "per_ticket": {}, "five_uniform_max": {}, "five_disjoint_max": {}}
    for threshold in (3, 4, 6):
        winning_tickets = sum(comb(6, h) * comb(39, 6 - h) for h in range(threshold, 7))
        probabilities["per_ticket"][threshold] = winning_tickets / total
        portfolios = comb(total, 5)
        probabilities["five_uniform_max"][threshold] = (portfolios - comb(total - winning_tickets, 5)) / portfolios
        intersections = comb(5, 2) * comb(6, 3) ** 2 if threshold == 3 else 0
        probabilities["five_disjoint_max"][threshold] = (5 * winning_tickets - intersections) / total
    return probabilities
