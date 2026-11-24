import { assertCurrentHistory } from '../../../lib/drawHistory';
import { assertEnoughDraws, fetchStoredDraws } from '../../../lib/drawStore';
import { generateRecommendation } from '../../../lib/picker';

export async function POST(request) {
  try {
    const body = await request.json().catch(() => ({}));
    const count = Math.max(1, Math.min(20, Number(body?.count) || 5));
    const { seed, strategy } = body ?? {};
    if ((seed !== undefined && (!Number.isInteger(seed) || seed < 0 || seed > 0xffffffff))
      || (strategy !== undefined && !['uniform', 'uniform-disjoint'].includes(strategy))) {
      return Response.json({ error: 'Invalid seed or strategy.' }, { status: 400 });
    }

    const draws = await fetchStoredDraws();
    assertCurrentHistory(draws);
    assertEnoughDraws(draws);

    const recommendation = generateRecommendation(draws, { count, seed, strategy });

    return Response.json({
      ...recommendation,
      history: {
        firstDraw: draws[0]?.drawNo,
        latestDraw: draws[draws.length - 1]?.drawNo,
        count: draws.length,
      },
    });
  } catch (error) {
    return Response.json(
      {
        error: error.message || 'Failed to generate lotto picks.',
      },
      { status: error.status ?? 500 },
    );
  }
}
