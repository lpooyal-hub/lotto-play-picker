import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { cronAuthError, cronAuthStatus } from '../lib/cronAuth.js';
import { assertCurrentHistory, expectedPublishedDraw, missingDrawNumbers, sameDraw } from '../lib/drawHistory.js';
import { fetchVerifiedPrizeDraw } from '../lib/lottoBackend.js';
import { comparePickWithDraw } from '../lib/picker.js';
import { generateRecommendation } from '../lib/lottoV3.js';
import { insertPrediction } from '../lib/predictionStore.js';

const vectors = JSON.parse(readFileSync(new URL('./lotto-v3-vectors.json', import.meta.url), 'utf8'));
const { history, target: targetDrawNo } = vectors;

test('JS matches shared Python/JS seeded recommendation vectors', () => {
  for (const { options, expected } of vectors.recommendations) {
    assert.deepEqual(generateRecommendation(history, { targetDrawNo, ...options }), expected);
  }
});

test('both v3 strategies use all 45 numbers and produce valid nonduplicate tickets', () => {
  for (const strategy of ['uniform', 'uniform-disjoint']) {
    const seen = new Set();
    for (let seed = 0; seed < 80; seed++) {
      const { picks } = generateRecommendation([], { strategy, seed });
      assert.equal(picks.length, 5);
      assert.equal(new Set(picks.map(String)).size, 5);
      for (const ticket of picks) {
        assert.equal(new Set(ticket).size, 6);
        assert(ticket.every((n) => Number.isInteger(n) && n >= 1 && n <= 45));
        ticket.forEach((n) => seen.add(n));
      }
      if (strategy === 'uniform-disjoint') assert.equal(new Set(picks.flat()).size, 30);
    }
    assert.equal(seen.size, 45);
  }
});

test('changing history does not change a seeded uniform ticket; a future draw is refused', () => {
  const options = { seed: 42, targetDrawNo: 3 };
  const { picks } = generateRecommendation([], options);
  const previouslyWon = [{ drawNo: 1, numbers: picks[0] }];
  assert.deepEqual(generateRecommendation(history, options).picks, picks);
  assert.deepEqual(generateRecommendation(previouslyWon, options).picks, picks);
  assert.throws(() => generateRecommendation(history, { seed: 42, targetDrawNo: 2 }), /precede/);
  assert.notDeepEqual(generateRecommendation(history, options).generation.history, generateRecommendation([], options).generation.history);
});

test('HTTP maintenance denies missing and invalid bearer credentials', () => {
  assert.equal(cronAuthStatus('Bearer secret', ''), 503);
  assert.equal(cronAuthStatus(null, 'secret'), 401);
  assert.equal(cronAuthStatus('secret', 'secret'), 401);
  assert.equal(cronAuthStatus('Bearer wrong', 'secret'), 401);
  assert.equal(cronAuthStatus('Bearer secret', 'secret'), 200);
});

test('user-agent does not affect cron authorization', (t) => {
  const previous = process.env.CRON_SECRET;
  process.env.CRON_SECRET = 'fixture-only';
  t.after(() => {
    if (previous === undefined) delete process.env.CRON_SECRET;
    else process.env.CRON_SECRET = previous;
  });
  const request = new Request('https://fixture.invalid/api/cron/sync-draws', {
    headers: { 'user-agent': 'vercel-cron/1.0' },
  });
  assert.equal(cronAuthError(request).status, 401);
});

test('weekly eligibility rejects stale, missing, duplicate and malformed rows', () => {
  const now = new Date('2002-12-14T20:35:00+09:00');
  assert.equal(expectedPublishedDraw(new Date('2002-12-14T20:34:59+09:00')), 1);
  assert.equal(expectedPublishedDraw(now), 2);
  const [second, first] = history;
  assert.equal(assertCurrentHistory([first, second], now), 2);
  for (const rows of [[first], [second], [second, second], [first, { ...second, bonus: second.numbers[0] }]]) {
    assert.throws(() => assertCurrentHistory(rows, now), { status: 503 });
  }
  assert.deepEqual(missingDrawNumbers([second], 2), [1]);
  assert(sameDraw(first, { ...first, numbers: first.numbers.slice().reverse() }));
  assert(!sameDraw(first, { ...first, bonus: 44 }));
});

test('legacy result fields and JS/Python prize values match on all ranks', () => {
  const { draw, tickets, expected } = vectors.prizes;
  const results = tickets.map((ticket) => comparePickWithDraw(ticket, draw));
  assert.deepEqual(results, expected);
  assert.deepEqual(results.map(({ prizeAmount }) => prizeAmount), [60000, null, null, 50000, 5000, null]);
});

test('duplicate insert returns the stored recommendation and never overwrites it', async () => {
  const existing = { id: 'existing', picks: [[1, 2, 3, 4, 5, 6]] };
  let written;
  const client = { from: () => ({
    upsert(row, options) {
      assert.deepEqual(options, { onConflict: 'target_draw_no', ignoreDuplicates: true });
      written = row;
      return { select: async () => ({ data: [] }) };
    },
    select: () => ({ eq: () => ({ single: async () => ({ data: existing }) }) }),
  }) };
  assert.equal(await insertPrediction(client, 3, generateRecommendation(history, { targetDrawNo: 3 })), existing);
  assert.equal(written.target_draw_no, 3);
  assert.equal(written.generation_metadata.targetDraw, 3);
});

test('official prize bridge checks draw identity and does not follow redirects', async (t) => {
  const previous = { CRON_SECRET: process.env.CRON_SECRET, LOTTO_BACKEND_URL: process.env.LOTTO_BACKEND_URL };
  process.env.LOTTO_BACKEND_URL = 'https://fixture.invalid';
  process.env.CRON_SECRET = 'fixture-only';
  t.after(() => {
    for (const [key, value] of Object.entries(previous)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  });
  const draw = { ...history[1], prizes: { '1등': { amount: 1000 } } };
  const mock = t.mock.method(globalThis, 'fetch', (url, options) => {
    assert.equal(url.href, 'https://fixture.invalid/api/draws/1?with_prizes=true');
    assert.equal(options.headers.Authorization, 'Bearer fixture-only');
    assert.equal(options.redirect, 'error');
    return Promise.resolve(Response.json({ draw }));
  });
  assert.deepEqual(await fetchVerifiedPrizeDraw(history[1]), draw);
  mock.mock.mockImplementation(async () => Response.json({ draw: { ...draw, drawNo: 2 } }));
  assert.equal(await fetchVerifiedPrizeDraw(history[1]), null);
});
