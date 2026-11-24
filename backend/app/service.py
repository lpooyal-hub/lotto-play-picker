from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

from .dhlottery import fetch_draw_with_fallback, fetch_draw_with_prizes
from .draw_history import (
    HistoryUnavailable,
    assert_current_history,
    expected_published_draw,
    is_valid_draw,
    missing_draw_numbers,
    same_draw,
)
from .lotto_prizes import has_unresolved_variable_prize
from .picker import compare_pick_with_draw, generate_recommendation
from .store import (
    assert_enough_draws,
    fetch_latest_stored_draw,
    fetch_prediction_by_draw,
    fetch_stored_draws,
    fetch_unchecked_predictions,
    insert_prediction,
    save_draws,
    update_prediction_result,
)

logger = logging.getLogger("uvicorn.error")
SYNC_BATCH_SIZE = 12


def sync_draws() -> dict:
    draws = fetch_stored_draws()
    expected = expected_published_draw()
    missing = missing_draw_numbers(draws, expected)
    synced = 0
    if missing:
        with ThreadPoolExecutor(max_workers=4) as executor:
            for start in range(0, len(missing), SYNC_BATCH_SIZE):
                batch = missing[start:start + SYNC_BATCH_SIZE]
                fresh = list(executor.map(fetch_draw_with_fallback, batch))
                if any(not is_valid_draw(draw, draw_no) for draw, draw_no in zip(fresh, batch, strict=True)):
                    raise HistoryUnavailable("A scheduled lotto draw could not be verified. Retry the draw sync later.")
                synced += len(save_draws(fresh))
    return {"synced": synced, "firstDraw": missing[0] if missing else None, "latestDraw": expected or None}


def generate_weekly_prediction() -> dict:
    draws = fetch_stored_draws()
    target_draw_no = assert_current_history(draws) + 1
    existing = fetch_prediction_by_draw(target_draw_no)
    if existing:
        return existing

    assert_enough_draws(draws)
    recommendation = generate_recommendation(draws, count=5, target_draw_no=target_draw_no)
    assert_current_history(draws)
    return insert_prediction(target_draw_no, recommendation)


def load_verified_draw(draw_no: int, *, with_prizes: bool = False) -> dict | None:
    if not 1 <= draw_no <= expected_published_draw():
        return None
    try:
        draw = fetch_draw_with_prizes(draw_no) if with_prizes else fetch_draw_with_fallback(draw_no)
    except Exception:
        logger.warning("Official lotto draw lookup failed for draw %s", draw_no, exc_info=True)
        return None
    return draw if is_valid_draw(draw, draw_no) else None


def check_prediction_results() -> list[dict]:
    latest = fetch_latest_stored_draw()
    if not latest:
        return []
    predictions = fetch_unchecked_predictions(min(latest["drawNo"], expected_published_draw()))
    if not predictions:
        return []

    stored_draws = {draw["drawNo"]: draw for draw in fetch_stored_draws()}
    checked = []
    for prediction in predictions:
        draw_no = prediction["target_draw_no"]
        draw = stored_draws.get(draw_no) or fetch_draw_with_fallback(draw_no)
        if not is_valid_draw(draw, draw_no):
            continue
        results = [compare_pick_with_draw(pick, draw) for pick in prediction["picks"]]
        if has_unresolved_variable_prize(results):
            verified = load_verified_draw(draw_no, with_prizes=True)
            if verified and same_draw(draw, verified):
                results = [compare_pick_with_draw(pick, verified) for pick in prediction["picks"]]
            if has_unresolved_variable_prize(results):
                logger.warning("Lotto result check deferred: variable prize data unavailable for draw %s", draw_no)
                continue
        updated = update_prediction_result(prediction["id"], draw, results)
        if updated:
            checked.append(updated)
    return checked


def run_weekly_maintenance() -> dict:
    return run_lotto_maintenance()


def run_lotto_maintenance() -> dict:
    sync_result = sync_draws()
    checked = check_prediction_results()
    prediction = generate_weekly_prediction()
    return {"sync": sync_result, "checkedCount": len(checked), "prediction": prediction}


def ensure_lotto_current() -> dict:
    draws = fetch_stored_draws()
    expected = expected_published_draw()
    latest_stored = draws[-1]["drawNo"] if draws else 0
    target = expected + 1
    status = {"ok": True, "latestStoredDraw": latest_stored, "latestLiveDraw": expected, "targetDraw": target}
    needs_maintenance = (
        bool(missing_draw_numbers(draws, expected))
        or fetch_prediction_by_draw(target) is None
        or bool(fetch_unchecked_predictions(expected))
    )
    if not needs_maintenance:
        return {**status, "needed": False}
    return {**status, "needed": True, **run_lotto_maintenance()}
