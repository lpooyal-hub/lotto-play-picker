import { createHash, timingSafeEqual } from 'node:crypto';

export function cronAuthStatus(authorization, secret = process.env.CRON_SECRET) {
  if (!secret?.trim()) return 503;
  const match = /^Bearer ([^\s]+)$/.exec(authorization ?? '');
  if (!match) return 401;
  const digest = (value) => createHash('sha256').update(value).digest();
  return timingSafeEqual(digest(match[1]), digest(secret)) ? 200 : 401;
}

export function cronAuthError(request) {
  const status = cronAuthStatus(request.headers.get('authorization'));
  if (status === 200) return null;
  return Response.json(
    { ok: false, error: status === 503 ? 'Cron authentication is not configured.' : 'Unauthorized' },
    { status },
  );
}
