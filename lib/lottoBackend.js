import { isValidDraw, sameDraw } from './drawHistory.js';

export async function fetchTrustedDraw(drawNo, { withPrizes = false } = {}) {
  const baseUrl = process.env.LOTTO_BACKEND_URL;
  const secret = process.env.CRON_SECRET;
  if (!baseUrl || !secret?.trim()) return null;
  const url = new URL('/api/draws/' + drawNo, baseUrl);
  if (withPrizes) url.searchParams.set('with_prizes', 'true');
  if (url.protocol !== 'https:' && !(url.protocol === 'http:' && ['localhost', '127.0.0.1'].includes(url.hostname))) {
    throw new Error('LOTTO_BACKEND_URL must use HTTPS in production.');
  }
  const response = await fetch(url, {
    headers: { Authorization: 'Bearer ' + secret },
    cache: 'no-store',
    redirect: 'error',
    signal: AbortSignal.timeout(30_000),
  });
  if (response.status === 404 || response.status === 503) return null;
  if (!response.ok) throw new Error('The lotto backend could not verify the draw.');
  const { draw } = await response.json();
  return isValidDraw(draw, drawNo) ? draw : null;
}

export async function fetchVerifiedPrizeDraw(cachedDraw) {
  const draw = await fetchTrustedDraw(cachedDraw.drawNo, { withPrizes: true });
  return sameDraw(cachedDraw, draw) ? draw : null;
}
