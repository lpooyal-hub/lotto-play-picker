alter table public.lotto_predictions
  add column if not exists model_version text,
  add column if not exists generation_metadata jsonb;
