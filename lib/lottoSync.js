import { fetchDraw } from './dhlottery.js';
import { expectedPublishedDraw, isValidDraw, missingDrawNumbers } from './drawHistory.js';
import { fetchStoredDraws, saveDraws } from './drawStore.js';
import { fetchTrustedDraw } from './lottoBackend.js';

const SYNC_BATCH_SIZE = 12;

async function lookup(drawNo) {
  const draw = await fetchDraw(drawNo).catch(() => null);
  return isValidDraw(draw, drawNo) ? draw : fetchTrustedDraw(drawNo);
}

export async function syncDrawHistory() {
  const draws = await fetchStoredDraws();
  const expected = expectedPublishedDraw();
  const missing = missingDrawNumbers(draws, expected);
  let synced = 0;
  for (let i = 0; i < missing.length; i += SYNC_BATCH_SIZE) {
    const batch = missing.slice(i, i + SYNC_BATCH_SIZE);
    const fresh = await Promise.all(batch.map(lookup));
    if (fresh.some((draw, j) => !isValidDraw(draw, batch[j]))) {
      const error = new Error('A scheduled lotto draw could not be verified. Retry the draw sync later.');
      error.status = 503;
      throw error;
    }
    synced += (await saveDraws(fresh)).length;
  }
  return { synced, firstDraw: missing[0] ?? null, latestDraw: expected || null };
}
