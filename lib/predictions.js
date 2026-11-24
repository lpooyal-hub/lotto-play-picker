import { fetchDraw } from './dhlottery.js';
import { assertCurrentHistory, expectedPublishedDraw, isValidDraw } from './drawHistory.js';
import { assertEnoughDraws, fetchLatestStoredDraw, fetchStoredDraws } from './drawStore.js';
import { fetchVerifiedPrizeDraw } from './lottoBackend.js';
import { comparePickWithDraw, generateRecommendation } from './picker.js';
import { hasUnresolvedVariablePrize } from './lottoPrizes.js';
import { insertPrediction } from './predictionStore.js';
import { createSupabaseAdmin } from './supabase.js';

export async function generateWeeklyPrediction() {
  const draws = await fetchStoredDraws();
  const targetDrawNo = assertCurrentHistory(draws) + 1;
  const supabase = createSupabaseAdmin();
  const { data: existing, error: existingError } = await supabase
    .from('lotto_predictions').select('*').eq('target_draw_no', targetDrawNo).maybeSingle();
  if (existingError) throw existingError;
  if (existing) return existing;

  assertEnoughDraws(draws);
  const recommendation = generateRecommendation(draws, { count: 5, targetDrawNo });
  // A draw may have become due while this task was waiting.
  assertCurrentHistory(draws);
  return insertPrediction(supabase, targetDrawNo, recommendation);
}

export async function checkLatestPredictionResult() {
  const latest = await fetchLatestStoredDraw();
  if (!latest) return [];
  const supabase = createSupabaseAdmin();
  const { data: predictions, error: readError } = await supabase
    .from('lotto_predictions').select('*').lte('target_draw_no', Math.min(latest.drawNo, expectedPublishedDraw()))
    .is('checked_at', null).order('target_draw_no', { ascending: true });
  if (readError) throw readError;
  if (!predictions?.length) return [];

  const storedDraws = new Map((await fetchStoredDraws()).map((draw) => [draw.drawNo, draw]));
  const checked = [];
  for (const prediction of predictions) {
    const draw = storedDraws.get(prediction.target_draw_no) || (await fetchDraw(prediction.target_draw_no).catch(() => null));
    if (!isValidDraw(draw, prediction.target_draw_no)) continue;
    let results = prediction.picks.map((pick) => comparePickWithDraw(pick, draw));
    if (hasUnresolvedVariablePrize(results)) {
      const verified = await fetchVerifiedPrizeDraw(draw).catch(() => null);
      if (verified) results = prediction.picks.map((pick) => comparePickWithDraw(pick, verified));
      if (hasUnresolvedVariablePrize(results)) {
        console.warn('Lotto result check deferred: variable prize data unavailable for draw', prediction.target_draw_no);
        continue;
      }
    }
    const { data, error } = await supabase.from('lotto_predictions')
      .update({
        winning_numbers: draw.numbers, bonus_number: draw.bonus, match_results: results,
        checked_at: new Date().toISOString(),
      })
      .eq('id', prediction.id).is('checked_at', null).select('*');
    if (error) throw error;
    if (data?.length) checked.push(data[0]);
  }
  return checked;
}
