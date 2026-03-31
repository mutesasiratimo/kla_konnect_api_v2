import datetime as dt
from typing import Any, Optional

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import get_settings


pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
settings = get_settings()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


# Stored when onboarding creates a user with no password (bcrypt rejects empty input).
_ONBOARDING_EMPTY_PASSWORD_PEPPER = "dmmp:onboarding:no-password:v1"


def hash_onboarding_password(plain: Optional[str]) -> str:
    """
    Hash password for vehicle/revenue onboarding when the client sends no password.
    None or "" is stored as a hash of a fixed internal string (not user-facing), so
    normal login with an empty password still fails until the user sets a real password.
    """
    if plain is None or plain == "":
        return pwd_context.hash(_ONBOARDING_EMPTY_PASSWORD_PEPPER)
    return pwd_context.hash(plain)


def _create_token(subject: str, expires_delta: dt.timedelta, token_type: str) -> str:
    now = dt.datetime.utcnow()
    to_encode: dict[str, Any] = {
        "sub": subject,
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    secret_key = settings.JWT_SECRET_KEY or "change-me-in-env"
    return jwt.encode(to_encode, secret_key, algorithm=settings.JWT_ALGORITHM)


def create_access_token(subject: str) -> str:
    minutes = settings.ACCESS_TOKEN_EXPIRE_MINUTES
    return _create_token(subject, dt.timedelta(minutes=minutes), token_type="access")


def create_refresh_token(subject: str) -> str:
    # Longer-lived token
    return _create_token(subject, dt.timedelta(days=30), token_type="refresh")


def decode_token(token: str) -> Optional[dict[str, Any]]:
    try:
        secret_key = settings.JWT_SECRET_KEY or "change-me-in-env"
        return jwt.decode(token, secret_key, algorithms=[settings.JWT_ALGORITHM])
    except JWTError:
        return None

