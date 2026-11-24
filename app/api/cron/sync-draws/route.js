import { syncDrawHistory } from '../../../../lib/lottoSync';
import { cronAuthError } from '../../../../lib/cronAuth';

export async function GET(request) {
  const authError = cronAuthError(request);
  if (authError) return authError;
  try {
    const result = await syncDrawHistory();
    return Response.json({ ok: true, ...result });
  } catch (error) {
    return Response.json({ ok: false, error: error.message }, { status: error.status ?? 500 });
  }
}
