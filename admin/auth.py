"""Single administrator from .env, signed session cookie, login throttling and a CSRF header check."""

import hmac
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from core.config import get_settings

COOKIE = "tgtable_session"
CSRF_HEADER = "x-tgtable"  # browsers cannot add a custom header cross-site without CORS approval
MAX_FAILURES = 10
FAILURE_WINDOW = 15 * 60

_failures: dict[str, deque[float]] = defaultdict(deque)


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().session_secret, salt="admin-session")


def check_credentials(username: str, password: str) -> bool:
    s = get_settings()
    ok_user = hmac.compare_digest(username.encode(), s.admin_username.encode())
    ok_pass = hmac.compare_digest(password.encode(), s.admin_password.encode())
    return ok_user and ok_pass and bool(s.admin_password)


def throttled(client: str) -> bool:
    now = time.monotonic()
    attempts = _failures[client]
    while attempts and now - attempts[0] > FAILURE_WINDOW:
        attempts.popleft()
    return len(attempts) >= MAX_FAILURES


def record_failure(client: str) -> None:
    _failures[client].append(time.monotonic())


def clear_failures(client: str) -> None:
    _failures.pop(client, None)


def make_token() -> str:
    return _serializer().dumps({"u": get_settings().admin_username})


def is_valid_token(token: str | None) -> bool:
    if not token:
        return False
    try:
        data = _serializer().loads(token, max_age=get_settings().session_max_age)
    except (BadSignature, SignatureExpired):
        return False
    return hmac.compare_digest(str(data.get("u", "")).encode(), get_settings().admin_username.encode())


async def require_admin(request: Request) -> None:
    if not is_valid_token(request.cookies.get(COOKIE)):
        raise HTTPException(status_code=401, detail="Not signed in")
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get(CSRF_HEADER) != "1":
        raise HTTPException(status_code=403, detail="Missing X-TGTable header")
