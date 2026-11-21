"""Shared-password access with revocable, server-side opaque sessions."""

import hashlib
import hmac
import secrets
import time
from collections import deque

from backend.app.core.config import Settings
from backend.app.core.errors import AppError

COOKIE_NAME = "fsm_session"


def require_auth_config(settings: Settings) -> None:
    if not settings.shared_password or not settings.session_secret:
        raise AppError(503, "auth_not_configured", "请先配置共享口令和会话密钥。")


def token_hash(token: str, settings: Settings) -> str:
    return hmac.new(settings.session_secret.encode(), token.encode(), hashlib.sha256).hexdigest()


def password_matches(value: str, settings: Settings) -> bool:
    return secrets.compare_digest(value.encode(), settings.shared_password.encode())


class LoginLimiter:
    """Bounded global attempt window for this shared-password, single-worker app."""

    def __init__(self) -> None:
        self.attempts: deque[float] = deque()

    def check(self) -> None:
        now = time.monotonic()
        while self.attempts and self.attempts[0] <= now - 60:
            self.attempts.popleft()
        if len(self.attempts) >= 20:
            raise AppError(429, "login_rate_limited", "登录请求过于频繁，请稍后重试。")
        self.attempts.append(now)
