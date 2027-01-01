import hashlib
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash

logger = logging.getLogger(__name__)

password_hash = PasswordHash.recommended()

JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")

if not JWT_SECRET_KEY:
    raise RuntimeError("JWT_SECRET_KEY is missing")

JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(
    os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60")
)
RESET_TOKEN_EXPIRE_MINUTES = int(
    os.getenv("RESET_TOKEN_EXPIRE_MINUTES", "15")
)


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(
    plain_password: str,
    hashed_password: str
) -> bool:
    return password_hash.verify(
        plain_password,
        hashed_password
    )


def create_access_token(user_id: int) -> str:
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=ACCESS_TOKEN_EXPIRE_MINUTES
    )

    payload = {
        "sub": str(user_id),
        "jti": str(uuid.uuid4()),
        "purpose": "access",
        "exp": expire
    }

    return jwt.encode(
        payload,
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM
    )


def decode_access_token(token: str):
    try:
        payload = jwt.decode(
            token,
            JWT_SECRET_KEY,
            algorithms=[JWT_ALGORITHM]
        )
        if payload.get("purpose", "access") != "access":
            logger.warning("Rejected non-access JWT on access endpoint")
            return None
        return payload

    except jwt.ExpiredSignatureError:
        logger.warning("JWT token expired")
        return None

    except jwt.InvalidSignatureError:
        logger.warning("JWT signature mismatch")
        return None

    except jwt.InvalidTokenError:
        logger.warning("Invalid JWT token")
        return None

    except (ValueError, TypeError):
        logger.warning("Invalid JWT token data")
        return None


def verify_access_token(token: str):
    payload = decode_access_token(token)

    if payload is None:
        return None

    user_id = payload.get("sub")

    if user_id is None:
        return None

    try:
        return int(user_id)

    except (ValueError, TypeError):
        return None


def password_fingerprint(hashed_password: str) -> str:
    return hashlib.sha256(hashed_password.encode("utf-8")).hexdigest()[:16]


def create_password_reset_token(user_id: int, hashed_password: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=RESET_TOKEN_EXPIRE_MINUTES
    )
    payload = {
        "sub": str(user_id),
        "jti": str(uuid.uuid4()),
        "purpose": "password_reset",
        "pwd_fp": password_fingerprint(hashed_password),
        "exp": expire
    }
    return jwt.encode(
        payload,
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM
    )


def decode_password_reset_token(token: str):
    try:
        payload = jwt.decode(
            token,
            JWT_SECRET_KEY,
            algorithms=[JWT_ALGORITHM]
        )
        if payload.get("purpose") != "password_reset":
            return None
        return payload
    except (jwt.PyJWTError, ValueError, TypeError):
        return None
