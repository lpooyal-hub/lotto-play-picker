const FIRST_DRAW_TIME = Date.parse('2002-12-07T20:35:00+09:00');
const WEEK_MS = 7 * 24 * 60 * 60 * 1000;
const validNumber = (number) => Number.isInteger(number) && number >= 1 && number <= 45;

export function expectedPublishedDraw(now = new Date()) {
  return Math.max(0, Math.floor((now - FIRST_DRAW_TIME) / WEEK_MS) + 1);
}

export function isValidDraw(draw, drawNo) {
  return Number.isInteger(drawNo) && drawNo > 0 && draw?.drawNo === drawNo && Array.isArray(draw.numbers)
    && draw.numbers.length === 6 && new Set(draw.numbers).size === 6
    && draw.numbers.every(validNumber) && validNumber(draw.bonus)
    && !draw.numbers.includes(draw.bonus);
}

export function sameDraw(a, b) {
  return isValidDraw(a, a?.drawNo) && isValidDraw(b, a.drawNo) && a.bonus === b.bonus
    && a.numbers.every((number) => b.numbers.includes(number));
}

export function missingDrawNumbers(draws, latest) {
  const valid = new Set(
    draws.filter((draw) => Number.isInteger(draw.drawNo) && isValidDraw(draw, draw.drawNo)).map(({ drawNo }) => drawNo),
  );
  return Array.from({ length: latest }, (_, index) => index + 1).filter((drawNo) => !valid.has(drawNo));
}

export function assertCurrentHistory(draws, now = new Date()) {
  const expected = expectedPublishedDraw(now);
  if ((draws.at(-1)?.drawNo ?? 0) < expected) {
    const error = new Error('The latest scheduled draw is not in the cache. Run draw sync and retry.');
    error.status = 503;
    throw error;
  }
  const missing = missingDrawNumbers(draws, expected);
  if (missing.length || draws.length !== expected) {
    const error = new Error('Lotto draw history is incomplete or does not match the current round.');
    error.status = 503;
    throw error;
  }
  return expected;
}
