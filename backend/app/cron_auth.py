import re
from hmac import compare_digest


def cron_auth_status(authorization: str | None, secret: str) -> int:
    if not secret.strip():
        return 503
    match = re.fullmatch(r"Bearer ([^\s]+)", authorization or "")
    if not match or not compare_digest(match[1].encode(), secret.encode()):
        return 401
    return 200
