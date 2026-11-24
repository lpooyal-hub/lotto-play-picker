import importlib.util
import json
from types import ModuleType
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from backend.app import lotto_model, store
from backend.app.cron_auth import cron_auth_status
from backend.app.draw_history import FIRST_DRAW_TIME, HistoryUnavailable, assert_current_history, expected_published_draw
from backend.app.lotto_v3 import generate_recommendation
from backend.app.picker import compare_pick_with_draw
from scripts.lotto_eval.draws import read_draws
from scripts.lotto_eval.legacy import generate_variant, positions, prepare_legacy, prepare_signals
from scripts.lotto_eval.metrics import brier, evaluate, exact_null, summarize


def local_service():
    # Replace only the delivery adapter; no web requests or Playwright imports are needed.
    upstream = ModuleType("backend.app.dhlottery")
    upstream.fetch_draw_with_fallback = Mock()
    upstream.fetch_draw_with_prizes = Mock()
    spec = importlib.util.spec_from_file_location("backend.app.service_test", "backend/app/service.py")
    service = importlib.util.module_from_spec(spec)
    with patch.dict("sys.modules", {upstream.__name__: upstream}):
        spec.loader.exec_module(service)
    return service


class LottoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.draws = read_draws(Path("lotto.xlsx"))

    def test_contiguous_workbook_and_payments(self):
        self.assertEqual(len(self.draws), 1228)
        self.assertNotIn(4, self.draws[399]["prizes"])
        self.assertEqual(self.draws[400]["prizes"][4], 50000)
        self.assertEqual(self.draws[-1]["prizes"][1], 2698334421)
        self.assertNotIn(3, self.draws[-1]["prizes"])

    def test_exact_legacy_path_and_diversity_ablation(self):
        history = self.draws[:599]
        columns, features = prepare_legacy(history, positions(), prepare_signals(history))
        baseline, shortlist = generate_variant(columns, features)
        self.assertEqual(baseline, lotto_model.generate_combinations(history))
        picks, disabled = generate_variant(columns, features, "diversity")
        self.assertEqual(disabled, shortlist)
        self.assertEqual(picks, [item["combo"] for item in shortlist[:5]])

    def test_shared_recommendation_and_result_vectors(self):
        vectors = json.loads(Path("tests/lotto-v3-vectors.json").read_text(encoding="utf-8"))
        for case in vectors["recommendations"]:
            self.assertEqual(
                generate_recommendation(vectors["history"], target_draw_no=vectors["target"], **case["options"]),
                case["expected"],
            )
        prizes = vectors["prizes"]
        self.assertEqual([compare_pick_with_draw(pick, prizes["draw"]) for pick in prizes["tickets"]], prizes["expected"])

    def test_no_leakage_and_disjoint_default_candidate(self):
        options = {"seed": 13, "target_draw_no": 3, "strategy": "uniform-disjoint"}
        portfolios = generate_recommendation(self.draws[:2], **options)
        self.assertEqual(len({number for pick in portfolios["picks"] for number in pick}), 30)
        self.assertEqual(portfolios["picks"], generate_recommendation([], **options)["picks"])
        with self.assertRaises(ValueError):
            generate_recommendation(self.draws[:3], **options)

    def test_existing_brier_and_theoretical_baselines(self):
        values = brier(self.draws)
        self.assertAlmostEqual(values["uniform"], 0.115556, places=6)
        self.assertAlmostEqual(values["all_time"], 0.115798, places=6)
        self.assertAlmostEqual(values["blend_25"], 0.115799, places=6)
        null = exact_null()
        self.assertEqual(null["five_uniform_max"][6], null["five_disjoint_max"][6])
        self.assertGreater(null["five_disjoint_max"][3], null["five_uniform_max"][3])

    def test_unknown_prize_is_not_assumed_zero(self):
        scoring_round = {"drawNo": 600, "numbers": [1, 2, 3, 4, 5, 6], "bonus": 45, "prizes": {5: 5000}}
        tickets = [[1, 2, 3, 4, 5, 7], [1, 2, 3, 8, 9, 10],
                   [11, 12, 13, 14, 15, 16], [17, 18, 19, 20, 21, 22], [23, 24, 25, 26, 27, 28]]
        row = evaluate(scoring_round, tickets, 0)
        self.assertEqual(row["ranks"][:2], [3, 5])
        result = summarize([row], set())
        self.assertEqual(result["known_prize_krw"], 5000)
        self.assertEqual(result["simulated_cost_krw"], 5000)
        self.assertIsNone(result["total_prize_krw"])
        self.assertIsNone(result["roi"])

    def test_auth_and_freshness_fail_closed(self):
        self.assertEqual(cron_auth_status("Bearer something", ""), 503)
        self.assertEqual(cron_auth_status("something", "something"), 401)
        self.assertEqual(cron_auth_status("Bearer something", "something"), 200)
        now = datetime.fromisoformat("2002-12-14T20:35:00+09:00")
        self.assertEqual(expected_published_draw(now), 2)
        self.assertEqual(assert_current_history(self.draws[:2], now), 2)
        for rows in ([self.draws[0]], [self.draws[1]], [self.draws[1], self.draws[1]]):
            with self.assertRaises(HistoryUnavailable):
                assert_current_history(rows, now)

    def test_duplicate_write_and_checked_result_use_database_guards(self):
        recommendation = generate_recommendation(self.draws[:2], target_draw_no=3)
        existing = {"id": "already-stored", "picks": []}
        with patch.object(store, "_headers", return_value={}), patch.object(store, "_request", return_value=[]) as request:
            with patch.object(store, "fetch_prediction_by_draw", return_value=existing):
                self.assertIs(store.insert_prediction(3, recommendation), existing)
            self.assertIn("resolution=ignore-duplicates", request.call_args.kwargs["headers"]["Prefer"])
            self.assertEqual(request.call_args.kwargs["json"]["model_version"], "3.0")
            self.assertIsNone(store.update_prediction_result("test", self.draws[0], []))
            self.assertIn("checked_at=is.null", request.call_args.args[1])

    def test_sync_repairs_interior_gaps_and_verifies_identity_before_saving(self):
        service = local_service()
        history = self.draws[:3]
        with (
            patch.object(service, "fetch_stored_draws", return_value=[history[0], history[2]]),
            patch.object(service, "expected_published_draw", return_value=3),
            patch.object(service, "save_draws", side_effect=lambda draws: draws) as write,
        ):
            service.fetch_draw_with_fallback.return_value = history[2]
            with self.assertRaises(HistoryUnavailable):
                service.sync_draws()
            write.assert_not_called()
            service.fetch_draw_with_fallback.return_value = history[1]
            self.assertEqual(service.sync_draws(), {"synced": 1, "firstDraw": 2, "latestDraw": 3})
            write.assert_called_once_with([history[1]])

    def test_weekly_preserves_existing_and_does_not_write_stale_recommendations(self):
        service = local_service()
        now = FIRST_DRAW_TIME + timedelta(weeks=99)
        existing = {"id": "prior", "picks": [[1, 2, 3, 4, 5, 6]]}
        with (
            patch.object(service, "assert_current_history", side_effect=lambda draws: assert_current_history(draws, now)),
            patch.object(service, "fetch_stored_draws", return_value=self.draws[:99]) as history,
            patch.object(service, "fetch_prediction_by_draw", return_value=existing) as read,
            patch.object(service, "insert_prediction") as write,
        ):
            with self.assertRaises(HistoryUnavailable):
                service.generate_weekly_prediction()
            read.assert_not_called()
            history.return_value = self.draws[:100]
            self.assertIs(service.generate_weekly_prediction(), existing)
            write.assert_not_called()
            read.return_value = None
            service.generate_weekly_prediction()
            self.assertEqual(write.call_args.args[0], 101)
            self.assertEqual(write.call_args.args[1]["generation"]["history"]["latestDraw"], 100)

    def test_variable_prize_is_deferred_on_conflict_and_racing_finalization_is_ignored(self):
        service = local_service()
        draw = self.draws[599]
        recommendation = {"id": "pending", "target_draw_no": draw["drawNo"], "picks": [draw["numbers"]]}
        stored = {**draw, "prizes": {}}
        with (
            patch.object(service, "fetch_latest_stored_draw", return_value=stored),
            patch.object(service, "fetch_stored_draws", return_value=[stored]),
            patch.object(service, "fetch_unchecked_predictions", return_value=[recommendation]),
            patch.object(service, "update_prediction_result", return_value=None) as write,
        ):
            service.fetch_draw_with_prizes.return_value = {**stored, "drawNo": draw["drawNo"] + 1}
            self.assertEqual(service.check_prediction_results(), [])
            write.assert_not_called()
            service.fetch_draw_with_prizes.return_value = {**stored, "prizes": {"1등": {"amount": 12_345}}}
            self.assertEqual(service.check_prediction_results(), [])
            self.assertEqual(write.call_args.args[2][0]["prizeAmount"], 12_345)

    def test_existing_schema_fallback_is_narrow(self):
        missing_column = store.SupabaseError(400, {"code": "PGRST204", "message": "missing model_version column"})
        with patch.object(store, "_headers", return_value={}), patch.object(store, "_request", side_effect=[missing_column, [{"id": "legacy"}]]) as request:
            self.assertEqual(store.insert_prediction(3, generate_recommendation([], seed=3)), {"id": "legacy"})
            self.assertNotIn("model_version", request.call_args.kwargs["json"])


if __name__ == "__main__":
    unittest.main()
