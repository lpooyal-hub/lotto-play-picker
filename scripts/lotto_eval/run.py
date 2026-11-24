from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import sys
from pathlib import Path
from statistics import mean
from time import perf_counter

import numpy as np

from backend.app import lotto_model
from backend.app.lotto_v3 import generate_recommendation
from scripts.lotto_eval.candidates import SAMPLED_TICKETS, STAT_VARIANTS, statistics_candidates
from scripts.lotto_eval.draws import FIRST_FIXED_FOURTH_DRAW, read_draws
from scripts.lotto_eval.legacy import VARIANTS, generate_variant, positions, prepare_legacy, prepare_signals
from scripts.lotto_eval.metrics import brier, bootstrap_indices, evaluate, exact_null, paired_bootstrap, summarize

SEED = 0x6A09E667
BOOTSTRAPS = 4_000
BLOCK_SIZE = 8
MIN_PRACTICAL_GAIN = 0.05


def seed_for(seed: int, draw_no: int) -> int:
    return int.from_bytes(hashlib.sha256(f"lotto-eval-v1:{seed}:{draw_no}".encode()).digest()[:4], "big")


def describe(all_rows: dict, bootstrap_seed: int) -> dict:
    models = {}

    # Use the same set of complete-payout rounds for each A–D comparison.
    def complete(keys):
        return {
            row["draw"] for row in all_rows["A"]
        } - {
            row["draw"] for key in keys for row in all_rows[key] if row["unknown_winners"]
        }

    common = complete(key for key in all_rows if key in ("A", "B", "C") or key.startswith("D"))
    ablation_complete = complete(VARIANTS)
    indices = bootstrap_indices(len(all_rows["A"]), bootstrap_seed, BOOTSTRAPS, BLOCK_SIZE)
    for model, rows in all_rows.items():
        reference = "B" if model.startswith("B_without_") else "A"
        metrics = summarize(rows, ablation_complete if reference == "B" else common)
        metrics["vs_" + reference] = paired_bootstrap(rows, all_rows[reference], indices)
        if model == "B":
            metrics["vs_B_ablation_common_prize_roi"] = summarize(rows, ablation_complete)["common_prize_roi"]
        if model.startswith("D"):
            metrics["vs_C"] = paired_bootstrap(rows, all_rows["C"], indices)
        models[model] = metrics
    return models


def run(draws: list[dict], start: int, validation_end: int, end: int, seed: int) -> tuple[dict, dict]:
    if not FIRST_FIXED_FOURTH_DRAW <= start < validation_end < end <= len(draws):
        raise ValueError("Use a valid chronological range from draw 401 onward with nonempty splits")
    overall_start = perf_counter()
    grid = positions()
    setup_seconds = perf_counter() - overall_start
    validation: dict[str, list] = {}
    final: dict[str, list] = {}
    chosen = None
    legacy_references = []
    for draw_no in range(start, end + 1):
        target = draws[draw_no - 1]
        history = draws[:draw_no - 1]
        if not history or history[-1]["drawNo"] >= target["drawNo"]:
            raise ValueError("Training history must precede evaluation draw")
        if draw_no == validation_end + 1:
            chosen = max(STAT_VARIANTS, key=lambda name: mean(row["mean_hits"] for row in validation["D_" + name]))
            print(f"Validation frozen before evaluating draw {draw_no}: D_{chosen}", file=sys.stderr, flush=True)
        rows = validation if draw_no <= validation_end else final
        round_seed = seed_for(seed, draw_no)

        def add(name, picks, seconds):
            rows.setdefault(name, []).append(evaluate(target, picks, seconds))

        for name, strategy in (("A", "uniform"), ("C", "uniform-disjoint")):
            clock = perf_counter()
            picks = generate_recommendation(history, strategy=strategy, seed=round_seed, target_draw_no=draw_no)["picks"]
            add(name, picks, perf_counter() - clock)

        clock = perf_counter()
        signals = prepare_signals(history)
        signal_seconds = perf_counter() - clock
        _, _, number_scores, pair_scores = signals
        columns, features = prepare_legacy(history, grid, signals)
        preparation = perf_counter() - clock
        clock = perf_counter()
        picks, _ = generate_variant(columns, features)
        base_seconds = perf_counter() - clock
        add("B", picks, preparation + base_seconds)
        clock = perf_counter()
        _, ranked = generate_variant(columns, features, "diversity")
        add("B_without_diversity", [entry["combo"] for entry in ranked[:5]], preparation + perf_counter() - clock)
        for name in VARIANTS[1:-1]:
            clock = perf_counter()
            variant, _ = generate_variant(columns, features, name.removeprefix("B_without_"))
            add(name, variant, preparation + perf_counter() - clock)
        if draw_no in {start, validation_end, end}:
            clock = perf_counter()
            reference = lotto_model.generate_combinations(history)
            elapsed = perf_counter() - clock
            if picks != reference:
                raise ValueError(f"Accelerated v2.1 mismatch at draw {draw_no}")
            legacy_references.append({"draw": draw_no, "seconds": elapsed})

        clock = perf_counter()
        for variant in (chosen,) if chosen else STAT_VARIANTS:
            clock = perf_counter()
            picks = statistics_candidates(round_seed, number_scores, pair_scores, (variant,))[variant]
            add("D" if chosen else "D_" + variant, picks, signal_seconds + perf_counter() - clock)

        if (draw_no - start) % 50 == 0:
            print(f"Evaluated draw {draw_no}/{end}", file=sys.stderr, flush=True)

    def windows(rows, split_seed):
        count = len(rows["A"])
        examples = (rows["A"][0]["draw"], rows["A"][-1]["draw"])
        def one(subset, number):
            return describe({name: measures[subset] for name, measures in rows.items()}, split_seed + number)
        middle = count // 2
        subwindows = []
        for number, (left, right) in enumerate(((0, middle), (middle, count)), 1):
            if right > left:
                subwindows.append({
                    "first_draw": rows["A"][left]["draw"], "last_draw": rows["A"][right - 1]["draw"],
                    "models": one(slice(left, right), number),
                })
        return {"first_draw": examples[0], "last_draw": examples[1], "models": one(slice(None), 0), "blocks": subwindows}

    held_out = windows(final, seed + 30)
    reference = held_out["models"]["D"]
    passed = all(
        reference[f"vs_{key}"]["mean_hits"]["ci95"][0] > MIN_PRACTICAL_GAIN for key in ("A", "C")
    )
    return {
        "protocol": {
            "seed": seed, "round_seed": 'uint32be(sha256("lotto-eval-v1:{seed}:{draw}"))',
            "minimum_practical_mean_hit_delta": MIN_PRACTICAL_GAIN,
            "bootstrap_replicates": BOOTSTRAPS, "bootstrap_circular_block": BLOCK_SIZE,
            "sampled_tickets_d": SAMPLED_TICKETS, "chosen_d": chosen,
            "selection": "D only if its lower 95% paired interval exceeds the minimum vs A and C",
        },
        "null_model": exact_null(), "brier": brier(draws[:end]),
        "validation": windows(validation, seed + 10), "holdout": held_out,
        "decision": {"statistical_candidate_passed": passed, "recommendation": "D" if passed else "A"},
        "round_best": {
            split: {name: [row["best"] for row in values] for name, values in rows.items()}
            for split, rows in (("validation", validation), ("holdout", final))
        },
        "timing": {
            "grid_setup_seconds": setup_seconds, "native_v21_reference": legacy_references,
            "wall_seconds": perf_counter() - overall_start, "python": platform.python_version(), "numpy": np.__version__,
        },
    }, {"validation": validation, "holdout": final}


def main():
    args = argparse.ArgumentParser(description="Offline expanding-prefix Lotto 6/45 evaluation")
    args.add_argument("--data", type=Path, default=Path("lotto.xlsx"))
    args.add_argument("--prizes-json", type=Path, help='Optional verified amounts, e.g. {"1100":{"3":1500000}}')
    args.add_argument("--start", type=int, default=600)
    args.add_argument("--validation-end", type=int, default=999)
    args.add_argument("--end", type=int, default=1228)
    args.add_argument("--seed", type=int, default=SEED)
    args.add_argument("--report", type=Path)
    args.add_argument("--round-output", type=Path)
    options = args.parse_args()
    if not 0 <= options.seed < 2 ** 32:
        args.error("seed must be an unsigned 32-bit integer")
    draws = read_draws(options.data, options.prizes_json)
    report, rounds = run(draws, options.start, options.validation_end, options.end, options.seed)
    report["data"] = {
        "name": options.data.name, "sha256": hashlib.sha256(options.data.read_bytes()).hexdigest(),
        "first_draw": 1, "last_draw": draws[-1]["drawNo"],
        "prizes_sha256": hashlib.sha256(options.prizes_json.read_bytes()).hexdigest() if options.prizes_json else None,
    }
    if options.round_output:
        with options.round_output.open("w", encoding="utf-8", newline="") as output:
            writer = csv.writer(output)
            writer.writerow(("split", "model", "draw", "best", "mean_hits", "at_least_3", "at_least_4",
                             "overlap", "unique_numbers", "known_prize", "unknown_winners", "seconds", "picks", "hits", "ranks"))
            for split, models in rounds.items():
                for model, scores in models.items():
                    for row in scores:
                        writer.writerow((split, model, *(row[key] for key in ("draw", "best", "mean_hits", "at_least_3", "at_least_4",
                            "overlap", "unique_numbers", "known_prize", "unknown_winners", "seconds")),
                            *(json.dumps(row[key], separators=(",", ":")) for key in ("picks", "hits", "ranks"))))
    rendered = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if options.report:
        options.report.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
