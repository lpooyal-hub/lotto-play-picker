import { generateWeeklyPrediction } from '../../../../lib/predictions';
import { cronAuthError } from '../../../../lib/cronAuth';

export async function GET(request) {
  const authError = cronAuthError(request);
  if (authError) return authError;
  try {
    const prediction = await generateWeeklyPrediction();
    return Response.json({ ok: true, prediction });
  } catch (error) {
    return Response.json({ ok: false, error: error.message }, { status: error.status ?? 500 });
  }
}
