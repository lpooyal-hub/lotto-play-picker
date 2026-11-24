from datetime import datetime, timezone

FIRST_DRAW_TIME = datetime.fromisoformat("2002-12-07T20:35:00+09:00")
WEEK_SECONDS = 7 * 24 * 60 * 60


class HistoryUnavailable(RuntimeError):
    pass


def expected_published_draw(now: datetime | None = None) -> int:
    elapsed = ((now or datetime.now(timezone.utc)) - FIRST_DRAW_TIME).total_seconds()
    return max(0, int(elapsed // WEEK_SECONDS) + 1)


def is_valid_draw(draw: dict | None, draw_no: int) -> bool:
    if type(draw_no) is not int or draw_no < 1 or not isinstance(draw, dict) or draw.get("drawNo") != draw_no:
        return False
    numbers = draw.get("numbers")
    if not isinstance(numbers, list) or len(numbers) != 6:
        return False
    values = [*numbers, draw.get("bonus")]
    return all(type(n) is int and 1 <= n <= 45 for n in values) and len(set(values)) == 7


def same_draw(first: dict, second: dict) -> bool:
    draw_no = first["drawNo"]
    return (
        is_valid_draw(first, draw_no) and is_valid_draw(second, draw_no)
        and first["bonus"] == second["bonus"] and set(first["numbers"]) == set(second["numbers"])
    )


def missing_draw_numbers(draws: list[dict], latest: int) -> list[int]:
    present = {draw["drawNo"] for draw in draws if is_valid_draw(draw, draw.get("drawNo"))}
    return [draw_no for draw_no in range(1, latest + 1) if draw_no not in present]


def assert_current_history(draws: list[dict], now: datetime | None = None) -> int:
    expected = expected_published_draw(now)
    if not draws or draws[-1]["drawNo"] < expected:
        raise HistoryUnavailable("The latest scheduled draw is not in the cache. Run draw sync and retry.")
    if missing_draw_numbers(draws, expected) or len(draws) != expected:
        raise HistoryUnavailable("Lotto draw history is incomplete or does not match the current round.")
    return expected
