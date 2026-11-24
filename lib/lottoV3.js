import { createHash, randomBytes } from 'node:crypto';

export const LOTTO_MODEL_VERSION = '3.0';
export const DEFAULT_STRATEGY = 'uniform';

const RANGE = 0x100000000;
const sha256 = (value) => createHash('sha256').update(value).digest();
const ascending = (a, b) => a - b;

class Random32 {
  constructor(seed) {
    if (!Number.isInteger(seed) || seed < 0 || seed >= RANGE) {
      throw new RangeError('seed must be an unsigned 32-bit integer');
    }
    this.state = seed;
  }

  below(bound) {
    const limit = RANGE - (RANGE % bound);
    while (true) {
      this.state = (this.state + 0x9e3779b9) >>> 0;
      let word = this.state;
      word = Math.imul(word ^ (word >>> 16), 0x21f0aaad);
      word = Math.imul(word ^ (word >>> 15), 0x735a2d97);
      word = (word ^ (word >>> 15)) >>> 0;
      if (word < limit) return word % bound;
    }
  }

  sample(count) {
    const numbers = Array.from({ length: 45 }, (_, i) => i + 1);
    for (let i = 0; i < count; i++) {
      const selected = i + this.below(numbers.length - i);
      [numbers[i], numbers[selected]] = [numbers[selected], numbers[i]];
    }
    return numbers.slice(0, count);
  }
}

export function generateRecommendation(draws, {
  count = 5, seed, targetDrawNo = null, strategy = DEFAULT_STRATEGY,
} = {}) {
  if (!Number.isFinite(count)) throw new RangeError('count must be a finite number');
  count = Math.max(1, Math.min(Math.trunc(count), 20));
  if (strategy !== 'uniform' && strategy !== 'uniform-disjoint') {
    throw new RangeError('Unknown recommendation strategy');
  }
  seed ??= targetDrawNo === null
    ? randomBytes(4).readUInt32BE()
    : sha256(['lotto', LOTTO_MODEL_VERSION, strategy, targetDrawNo].join(':')).readUInt32BE();
  const random = new Random32(seed);
  const tickets = new Map();
  while (tickets.size < count) {
    const batchSize = strategy === 'uniform' ? 1 : Math.min(7, count - tickets.size);
    const batch = random.sample(batchSize * 6);
    for (let i = 0; i < batch.length; i += 6) {
      const ticket = batch.slice(i, i + 6).sort(ascending);
      tickets.set(ticket.join(','), ticket);
    }
  }

  const history = draws.slice().sort((a, b) => a.drawNo - b.drawNo);
  if (targetDrawNo !== null && history.some((draw) => draw.drawNo >= targetDrawNo)) {
    throw new RangeError('History must precede the target draw');
  }
  const encodedHistory = history.map(
    (draw) => [draw.drawNo, draw.numbers.slice().sort(ascending).join(',')].join(':'),
  ).join('\n');

  return {
    picks: [...tickets.values()],
    modelVersion: LOTTO_MODEL_VERSION,
    generation: {
      strategy, rng: 'splitmix32-v1', seed, targetDraw: targetDrawNo, count,
      history: {
        firstDraw: history[0]?.drawNo ?? null,
        latestDraw: history.at(-1)?.drawNo ?? null,
        count: history.length,
        sha256: sha256(encodedHistory).toString('hex'),
      },
    },
  };
}
