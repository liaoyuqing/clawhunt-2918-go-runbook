"""最小可用的口令散列与内部令牌签发（演练用，不引入外部 SDK）。"""

import base64
import hashlib
import hmac
import json
import time

from app.config import settings


def hash_password(password: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{password}".encode("utf-8")).hexdigest()


def make_token(subject: str, role: str, ttl_seconds: int | None = None) -> str:
    ttl = ttl_seconds or settings.token_ttl_seconds
    payload = {"sub": subject, "role": role, "exp": int(time.time()) + ttl}
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).rstrip(b"=")
    sig = hmac.new(settings.secret_key.encode(), raw, hashlib.sha256).hexdigest()[:32]
    return raw.decode() + "." + sig


def verify_token(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    raw, sig = token.rsplit(".", 1)
    expect = hmac.new(settings.secret_key.encode(), raw.encode(), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(sig, expect):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    except Exception:
        return None
    if int(payload.get("exp", 0)) < int(time.time()):
        return None
    return payload


def derive_openid(code: str) -> str:
    """小程序登录凭证转 openid 的桩实现：真实对接点为微信 code2session。"""
    digest = hmac.new(settings.secret_key.encode(), b"miniapp:" + code.encode(), hashlib.sha256).hexdigest()
    return "oi_" + digest[:24]
