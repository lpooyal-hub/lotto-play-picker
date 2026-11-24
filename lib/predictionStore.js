let warned = false;

export async function insertPrediction(supabase, targetDrawNo, recommendation) {
  const base = {
    target_draw_no: targetDrawNo,
    picks: recommendation.picks,
    generated_at: new Date().toISOString(),
  };
  const versioned = {
    ...base, model_version: recommendation.modelVersion, generation_metadata: recommendation.generation,
  };
  const insert = (row) => supabase.from('lotto_predictions')
    .upsert(row, { onConflict: 'target_draw_no', ignoreDuplicates: true })
    .select('*');

  let result = await insert(versioned);
  if (result.error?.code === 'PGRST204' && /(?:model_version|generation_metadata)/.test(result.error.message)) {
    if (!warned) {
      console.warn('Lotto recommendation metadata unavailable: apply the v3 schema migration.');
      warned = true;
    }
    result = await insert(base);
  }
  if (result.error) throw result.error;
  if (result.data?.length) return result.data[0];

  const existing = await supabase.from('lotto_predictions')
    .select('*').eq('target_draw_no', targetDrawNo).single();
  if (existing.error) throw existing.error;
  return existing.data;
}
