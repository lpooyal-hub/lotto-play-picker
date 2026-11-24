from __future__ import annotations

import hashlib
import math
import secrets

MASK = 0xFFFFFFFF
VERSION = "3.0"
DEFAULT_STRATEGY = "uniform"


class Random32:
    """SplitMix32 with rejection sampling; shared with the JavaScript port."""

    def __init__(self, seed: int):
        if type(seed) is not int or not 0 <= seed <= MASK:
            raise ValueError("seed must be an unsigned 32-bit integer")
        self.state = seed

    def below(self, bound: int) -> int:
        limit = (MASK + 1) - (MASK + 1) % bound
        while True:
            self.state = (self.state + 0x9E3779B9) & MASK
            word = self.state
            word = ((word ^ (word >> 16)) * 0x21F0AAAD) & MASK
            word = ((word ^ (word >> 15)) * 0x735A2D97) & MASK
            word ^= word >> 15
            if word < limit:
                return word % bound

    def sample(self, pool: range | list[int], count: int) -> list[int]:
        numbers = list(pool)
        for index in range(count):
            selected = index + self.below(len(numbers) - index)
            numbers[index], numbers[selected] = numbers[selected], numbers[index]
        return numbers[:count]


def unique_tickets(random: Random32, count: int) -> list[tuple[int, ...]]:
    tickets: dict[tuple[int, ...], None] = {}
    while len(tickets) < count:
        tickets[tuple(sorted(random.sample(range(1, 46), 6)))] = None
    return list(tickets)


def generate_recommendation(
    draws: list[dict], *, count: int = 5, seed: int | None = None, target_draw_no: int | None = None,
    strategy: str = DEFAULT_STRATEGY,
) -> dict:
    if type(count) not in (int, float) or not math.isfinite(count):
        raise ValueError("count must be a finite number")
    count = max(1, min(int(count), 20))
    if strategy not in {"uniform", "uniform-disjoint"}:
        raise ValueError("Unknown recommendation strategy")
    if seed is None:
        if target_draw_no is None:
            seed = secrets.randbits(32)
        else:
            material = f"lotto:{VERSION}:{strategy}:{target_draw_no}".encode()
            seed = int.from_bytes(hashlib.sha256(material).digest()[:4], "big")
    random = Random32(seed)

    if strategy == "uniform":
        tickets = unique_tickets(random, count)
    else:
        tickets = []
        while len(tickets) < count:
            batch_size = min(7, count - len(tickets))
            batch = random.sample(range(1, 46), batch_size * 6)
            for start in range(0, len(batch), 6):
                ticket = tuple(sorted(batch[start:start + 6]))
                if ticket not in tickets:
                    tickets.append(ticket)

    history = sorted(draws, key=lambda draw: draw["drawNo"])
    if target_draw_no is not None and any(draw["drawNo"] >= target_draw_no for draw in history):
        raise ValueError("History must precede the target draw")
    encoded_history = "\n".join(
        f'{draw["drawNo"]}:{",".join(map(str, sorted(draw["numbers"])))}' for draw in history
    ).encode()
    return {
        "picks": [list(ticket) for ticket in tickets],
        "modelVersion": VERSION,
        "generation": {
            "strategy": strategy, "rng": "splitmix32-v1", "seed": seed,
            "targetDraw": target_draw_no, "count": count,
            "history": {
                "firstDraw": history[0]["drawNo"] if history else None,
                "latestDraw": history[-1]["drawNo"] if history else None,
                "count": len(history),
                "sha256": hashlib.sha256(encoded_history).hexdigest(),
            },
        },
    }
