import base64
import hashlib
import hmac
import html
import json
import logging
import os
import secrets
import time
import urllib.parse
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from io import BytesIO

import pandas as pd
from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    status
)
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer
)
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address
from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from backend.conversion import extract_statement, get_table_candidates
from backend.ocr_fallback import extract_statement_with_ocr, is_ocr_configured
from backend.dodo_billing import create_dodo_checkout_session, is_dodo_configured, verify_dodo_webhook_signature, USD_CENTS_MAP
from backend.database import (
    get_database_engine,
    get_database_session
)
from backend.models import PaymentOrder, RevokedToken, Usage, User
from backend.schemas import (
    AccountDeleteRequest,
    CreateOrderRequest,
    FeedbackRequest,
    ForgotPasswordRequest,
    GoogleAuthRequest,
    ResetPasswordRequest,
    ValidateCouponRequest,
    VerifyPaymentRequest,
    TokenResponse,
    UserLogin,
    UserPublic,
    UserRegister
)
from backend.security import (
    create_access_token,
    create_password_reset_token,
    decode_access_token,
    decode_password_reset_token,
    hash_password,
    password_fingerprint,
    verify_password
)

logger = logging.getLogger(__name__)

MONTHLY_CONVERSION_LIMIT = int(os.getenv("MONTHLY_CONVERSION_LIMIT", "10"))

PLAN_CONFIG = {
    "free": {
        "name": "Free",
        "monthly_limit": MONTHLY_CONVERSION_LIMIT,
        "max_file_mb": 5,
        "amount_paise": 0,
        "duration_days": 0
    },
    "starter": {
        "name": "Starter",
        "monthly_limit": 30,
        "max_file_mb": 10,
        "amount_paise": 19900,
        "duration_days": 30
    },
    "pro": {
        "name": "Pro",
        "monthly_limit": 150,
        "max_file_mb": 20,
        "amount_paise": 49900,
        "duration_days": 30
    },
    "business": {
        "name": "Business",
        "monthly_limit": 500,
        "max_file_mb": 50,
        "amount_paise": 199900,
        "duration_days": 30
    }
}



ADMIN_EMAILS = {
    e.strip().lower()
    for e in os.getenv(
        "ADMIN_EMAIL",
        "support.statementflow@gmail.com"
    ).split(",")
    if e.strip()
}

COUPON_CODES = {
    "LAUNCH20": 20,
    "FIRST50": 50,
    "STUDENT25": 25,
}


def is_admin_email(email: str | None) -> bool:
    return bool(email and email.strip().lower() in ADMIN_EMAILS)


REFERRAL_BONUS_PER_SIGNUP = 5
MAX_REFERRAL_BONUS_PDFS = 50


def _generate_referral_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "SF-" + "".join(secrets.choice(alphabet) for _ in range(6))


def _ensure_user_referral_code(db, user: User) -> str:
    if user.referral_code:
        return user.referral_code
    for _ in range(10):
        code = _generate_referral_code()
        exists = db.query(User.id).filter(User.referral_code == code).first()
        if not exists:
            user.referral_code = code
            db.commit()
            return code
    fallback = f"SF-U{user.id}"
    user.referral_code = fallback
    db.commit()
    return fallback


def _apply_referral_bonus(db, new_user: User, raw_code: str | None) -> bool:
    code = (raw_code or "").strip().upper()
    if not code or new_user.referred_by_id is not None:
        return False
    referrer = db.query(User).filter(User.referral_code == code, User.is_active == True).first()
    if not referrer or referrer.id == new_user.id:
        return False

    new_user.referred_by_id = referrer.id
    new_user.bonus_pdfs = min(
        MAX_REFERRAL_BONUS_PDFS,
        int(new_user.bonus_pdfs or 0) + REFERRAL_BONUS_PER_SIGNUP
    )
    referrer.bonus_pdfs = min(
        MAX_REFERRAL_BONUS_PDFS,
        int(referrer.bonus_pdfs or 0) + REFERRAL_BONUS_PER_SIGNUP
    )
    db.commit()
    return True


def calculate_order_pricing(
    plan: str,
    billing_cycle: str = "monthly",
    coupon_code: str | None = None
) -> dict:
    plan_cfg = PLAN_CONFIG.get(plan)
    if not plan_cfg or plan_cfg["amount_paise"] <= 0:
        raise ValueError("Invalid subscription plan.")

    base_monthly = plan_cfg["amount_paise"]
    if billing_cycle == "yearly":
        # 20% off annual billing
        base_paise = int(round(base_monthly * 12 * 0.80))
        duration_days = 365
    else:
        base_paise = base_monthly
        duration_days = plan_cfg["duration_days"] or 30

    applied_coupon = None
    discount_pct = 0
    if coupon_code:
        clean_code = coupon_code.strip().upper()
        if clean_code in COUPON_CODES:
            applied_coupon = clean_code
            discount_pct = COUPON_CODES[clean_code]
        else:
            raise ValueError("Invalid or expired coupon code.")

    discount_paise = int(round(base_paise * (discount_pct / 100.0)))
    final_paise = max(100, base_paise - discount_paise)

    return {
        "base_paise": base_paise,
        "discount_paise": discount_paise,
        "final_paise": final_paise,
        "discount_pct": discount_pct,
        "applied_coupon": applied_coupon,
        "duration_days": duration_days,
        "billing_cycle": billing_cycle,
    }


def get_effective_plan(user: User) -> tuple[str, dict]:
    tier = (getattr(user, "plan_tier", None) or "free").lower()
    if tier not in PLAN_CONFIG:
        tier = "free"

    expires_at = getattr(user, "plan_expires_at", None)
    if tier != "free" and expires_at is not None:
        now_utc = datetime.now(timezone.utc)
        exp_utc = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=timezone.utc)
        if exp_utc <= now_utc:
            tier = "free"

    return tier, PLAN_CONFIG[tier]


def ensure_billing_schema() -> None:
    """Safely add billing columns/table on startup without manual migrations."""
    try:
        engine = get_database_engine()
        with engine.begin() as conn:
            conn.execute(text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS "
                "plan_tier VARCHAR(32) NOT NULL DEFAULT 'free'"
            ))
            conn.execute(text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS "
                "plan_expires_at TIMESTAMPTZ"
            ))
            conn.execute(text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS "
                "expiry_reminder_sent_for TIMESTAMPTZ"
            ))
            conn.execute(text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS "
                "referral_code VARCHAR(24)"
            ))
            conn.execute(text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS "
                "referred_by_id INTEGER"
            ))
            conn.execute(text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS "
                "bonus_pdfs INTEGER NOT NULL DEFAULT 0"
            ))
        PaymentOrder.__table__.create(bind=engine, checkfirst=True)
        with engine.begin() as conn:
            conn.execute(text(
                "ALTER TABLE payment_orders ADD COLUMN IF NOT EXISTS "
                "billing_cycle VARCHAR(16) NOT NULL DEFAULT 'monthly'"
            ))
            conn.execute(text(
                "ALTER TABLE payment_orders ADD COLUMN IF NOT EXISTS "
                "duration_days INTEGER NOT NULL DEFAULT 30"
            ))
            conn.execute(text(
                "ALTER TABLE payment_orders ADD COLUMN IF NOT EXISTS "
                "coupon_code VARCHAR(32)"
            ))
    except Exception:
        logger.exception("Auto billing schema check failed")


def _razorpay_credentials() -> tuple[str, str]:
    key_id = os.getenv("RAZORPAY_KEY_ID", "").strip()
    key_secret = os.getenv("RAZORPAY_KEY_SECRET", "").strip()
    return key_id, key_secret


def _create_razorpay_order_api(
    key_id: str,
    key_secret: str,
    amount_paise: int,
    receipt: str,
    notes: dict
) -> dict:
    auth_bytes = f"{key_id}:{key_secret}".encode("utf-8")
    auth_header = "Basic " + base64.b64encode(auth_bytes).decode("ascii")

    payload = json.dumps({
        "amount": amount_paise,
        "currency": "INR",
        "receipt": receipt[:40],
        "notes": notes
    }).encode("utf-8")

    req = urllib.request.Request(
        "https://api.razorpay.com/v1/orders",
        data=payload,
        headers={
            "Authorization": auth_header,
            "Content-Type": "application/json",
            "User-Agent": "StatementFlow/1.0"
        },
        method="POST"
    )

    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _verify_razorpay_signature(
    order_id: str,
    payment_id: str,
    signature: str,
    key_secret: str
) -> bool:
    expected = hmac.new(
        key_secret.encode("utf-8"),
        f"{order_id}|{payment_id}".encode("utf-8"),
        hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def _activate_user_plan(db, user: User, order: PaymentOrder, payment_id: str) -> None:
    now_utc = datetime.now(timezone.utc)
    plan_cfg = PLAN_CONFIG.get(order.plan_tier, PLAN_CONFIG["starter"])
    duration_days = plan_cfg["duration_days"] or 30

    if order.status != "paid":
        order.status = "paid"
        order.razorpay_payment_id = payment_id
        order.paid_at = now_utc

        base_time = now_utc
        if user.plan_tier == order.plan_tier and user.plan_expires_at is not None:
            existing_exp = (
                user.plan_expires_at
                if user.plan_expires_at.tzinfo
                else user.plan_expires_at.replace(tzinfo=timezone.utc)
            )
            if existing_exp > now_utc:
                base_time = existing_exp

        user.plan_tier = order.plan_tier
        user.plan_expires_at = base_time + timedelta(days=duration_days)
        db.commit()

ENABLE_DOCS = os.getenv("ENABLE_DOCS", "true").lower() == "true"

_raw_origins = os.getenv(
    "CORS_ORIGINS",
    "https://statementflow-1.onrender.com"
)
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in _raw_origins.split(",")
    if origin.strip()
]


def get_client_ip(request: Request) -> str:
    """Resolve real client IP behind Cloudflare/Render reverse proxies."""
    cf_ip = request.headers.get("cf-connecting-ip")
    if cf_ip:
        return cf_ip.strip()

    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()

    return get_remote_address(request)


app = FastAPI(
    title="StatementFlow API",
    description="StatementFlow Backend API",
    version="1.0.0",
    docs_url="/docs" if ENABLE_DOCS else None,
    redoc_url="/redoc" if ENABLE_DOCS else None,
    openapi_url="/openapi.json" if ENABLE_DOCS else None
)

limiter = Limiter(key_func=get_client_ip)

app.state.limiter = limiter
app.add_exception_handler(
    RateLimitExceeded,
    _rate_limit_exceeded_handler
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)
app.add_middleware(SlowAPIMiddleware)


@app.on_event("startup")
def _on_startup_ensure_billing():
    ensure_billing_schema()


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def home():
    return {
        "message": "Welcome to StatementFlow API",
        "status": "running"
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "StatementFlow API"
    }


@app.get("/db-health")
def database_health_check():
    try:
        engine = get_database_engine()

        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        return {
            "status": "healthy",
            "database": "connected",
            "service": "StatementFlow API"
        }

    except Exception:
        logger.exception("Database connection failed")

        raise HTTPException(
            status_code=503,
            detail={
                "status": "degraded",
                "database": "disconnected",
                "message": "Database connection unavailable"
            }
        )


@app.post(
    "/register",
    response_model=UserPublic,
    status_code=status.HTTP_201_CREATED
)
@limiter.limit("5/minute")
def register_user(request: Request, user_data: UserRegister, background_tasks: BackgroundTasks):
    db = get_database_session()

    try:
        normalized_email = str(user_data.email).strip().lower()

        existing_user = db.query(User).filter(
            User.email == normalized_email
        ).first()

        if existing_user:
            raise HTTPException(
                status_code=409,
                detail="Email already registered"
            )

        new_user = User(
            name=user_data.name.strip(),
            email=normalized_email,
            password_hash=hash_password(user_data.password)
        )

        db.add(new_user)
        db.commit()
        db.refresh(new_user)
        _ensure_user_referral_code(db, new_user)
        _apply_referral_bonus(db, new_user, user_data.referral_code)
        background_tasks.add_task(send_welcome_email, new_user.email, new_user.name)

        return new_user

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=409,
            detail="Email already registered"
        )

    finally:
        db.close()


@app.post(
    "/login",
    response_model=TokenResponse
)
@limiter.limit("5/minute")
def login_user(request: Request, user_data: UserLogin):
    db = get_database_session()

    try:
        user = db.query(User).filter(
            User.email == str(user_data.email).strip().lower()
        ).first()

        if not user or not verify_password(
            user_data.password,
            user.password_hash
        ):
            raise HTTPException(
                status_code=401,
                detail="Invalid email or password"
            )

        if not user.is_active:
            raise HTTPException(
                status_code=403,
                detail="Account is inactive"
            )

        access_token = create_access_token(user.id)

        return {
            "access_token": access_token,
            "token_type": "bearer"
        }

    finally:
        db.close()






GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GA4_MEASUREMENT_ID = os.getenv("GA4_MEASUREMENT_ID", "").strip()
CLARITY_PROJECT_ID = os.getenv("CLARITY_PROJECT_ID", "").strip()


def _verify_google_id_token(id_token: str) -> dict:
    if not GOOGLE_CLIENT_ID:
        raise ValueError("Google Sign-In is not configured on the server.")
    url = "https://oauth2.googleapis.com/tokeninfo?id_token=" + urllib.parse.quote(id_token, safe="")
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception:
        raise ValueError("Invalid or expired Google sign-in token.")

    if payload.get("aud") != GOOGLE_CLIENT_ID:
        raise ValueError("Google token audience mismatch.")
    if payload.get("iss") not in {"https://accounts.google.com", "accounts.google.com"}:
        raise ValueError("Invalid Google token issuer.")
    if str(payload.get("email_verified", "")).lower() != "true":
        raise ValueError("Google account email is not verified.")
    try:
        exp_ts = int(payload.get("exp", 0))
    except Exception:
        exp_ts = 0
    if exp_ts <= int(time.time()):
        raise ValueError("Google sign-in token has expired.")

    email = (payload.get("email") or "").strip().lower()
    if not email:
        raise ValueError("Google account did not provide an email address.")
    name = (payload.get("name") or email.split("@")[0]).strip()[:100]
    return {"email": email, "name": name or "StatementFlow User"}


@app.get("/auth/public-config")
def get_public_config():
    return {
        "google_client_id": GOOGLE_CLIENT_ID,
        "ga4_measurement_id": GA4_MEASUREMENT_ID,
        "clarity_project_id": CLARITY_PROJECT_ID,
        "ocr_enabled": is_ocr_configured(),
        "international_billing_enabled": is_dodo_configured()
    }


@app.post(
    "/auth/google",
    response_model=TokenResponse
)
@limiter.limit("10/minute")
async def google_login(
    request: Request,
    payload: GoogleAuthRequest,
    background_tasks: BackgroundTasks
):
    try:
        info = await run_in_threadpool(_verify_google_id_token, payload.credential)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc))

    db = get_database_session()
    try:
        user = db.query(User).filter(User.email == info["email"]).first()
        is_new = False
        if not user:
            is_new = True
            user = User(
                name=info["name"],
                email=info["email"],
                password_hash=hash_password(secrets.token_urlsafe(32))
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            _ensure_user_referral_code(db, user)
            _apply_referral_bonus(db, user, payload.referral_code)
            background_tasks.add_task(send_welcome_email, user.email, user.name)
        else:
            if not user.is_active:
                raise HTTPException(status_code=403, detail="Account is inactive")
            if not user.name and info["name"]:
                user.name = info["name"]
                db.commit()

        access_token = create_access_token(user.id)
        return {
            "access_token": access_token,
            "token_type": "bearer"
        }
    finally:
        db.close()


FRONTEND_URL = os.getenv(
    "FRONTEND_URL",
    "https://statementflow-1.onrender.com"
).rstrip("/")


def _build_reset_email_content(user_name: str, reset_link: str) -> tuple[str, str, str]:
    safe_name = html.escape((user_name or "there").strip())
    safe_link = html.escape(reset_link, quote=True)
    subject = "Reset your StatementFlow password"
    html_body = (
        f"<p>Hi {safe_name},</p>"
        "<p>We received a request to reset your StatementFlow password. "
        "Click the button below to set a new password (link expires in 15 minutes):</p>"
        f'<p><a href="{safe_link}" style="display:inline-block;padding:12px 20px;'
        'background:#2563eb;color:#ffffff;text-decoration:none;border-radius:8px;'
        'font-weight:bold;">Reset Password</a></p>'
        f"<p>Or copy this link into your browser:<br>{safe_link}</p>"
        "<p>If you did not request this, you can safely ignore this email.</p>"
    )
    text_body = (
        f"Hi {user_name or 'there'},\n\n"
        "We received a request to reset your StatementFlow password. "
        "Open the link below within 15 minutes to set a new password:\n\n"
        f"{reset_link}\n\n"
        "If you did not request this, you can safely ignore this email."
    )
    return subject, html_body, text_body


def _send_via_brevo(
    api_key: str,
    to_email: str,
    user_name: str,
    subject: str,
    html_body: str,
    text_body: str
) -> bool:
    sender_email = os.getenv(
        "BREVO_SENDER_EMAIL",
        "support.statementflow@gmail.com"
    ).strip()
    sender_name = os.getenv("BREVO_SENDER_NAME", "StatementFlow").strip()

    payload = json.dumps({
        "sender": {"name": sender_name, "email": sender_email},
        "to": [{"email": to_email, "name": (user_name or "").strip() or to_email}],
        "subject": subject,
        "htmlContent": html_body,
        "textContent": text_body
    }).encode("utf-8")

    req = urllib.request.Request(
        "https://api.brevo.com/v3/smtp/email",
        data=payload,
        headers={
            "api-key": api_key,
            "accept": "application/json",
            "content-type": "application/json",
            "User-Agent": "StatementFlow/1.0"
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 300
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="ignore")[:300]
        logger.error("Brevo API error %s: %s", exc.code, err_body)
        return False
    except (urllib.error.URLError, TimeoutError):
        logger.exception("Failed to send password reset email via Brevo")
        return False


def _send_via_resend(
    api_key: str,
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str
) -> bool:
    from_email = os.getenv(
        "RESEND_FROM_EMAIL",
        "StatementFlow <onboarding@resend.dev>"
    ).strip()

    payload = json.dumps({
        "from": from_email,
        "to": [to_email],
        "subject": subject,
        "html": html_body,
        "text": text_body
    }).encode("utf-8")

    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "StatementFlow/1.0"
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 300
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="ignore")[:300]
        logger.error("Resend API error %s: %s", exc.code, err_body)
        return False
    except (urllib.error.URLError, TimeoutError):
        logger.exception("Failed to send password reset email via Resend")
        return False


def send_reset_email(to_email: str, user_name: str, reset_link: str) -> bool:
    subject, html_body, text_body = _build_reset_email_content(
        user_name,
        reset_link
    )

    brevo_api_key = os.getenv("BREVO_API_KEY", "").strip()
    if brevo_api_key:
        return _send_via_brevo(
            brevo_api_key,
            to_email,
            user_name,
            subject,
            html_body,
            text_body
        )

    resend_api_key = os.getenv("RESEND_API_KEY", "").strip()
    if resend_api_key:
        return _send_via_resend(
            resend_api_key,
            to_email,
            subject,
            html_body,
            text_body
        )

    logger.warning(
        "Neither BREVO_API_KEY nor RESEND_API_KEY is configured; "
        "reset email not sent."
    )
    return False

def send_welcome_email(to_email: str, user_name: str) -> bool:
    safe_name = html.escape((user_name or "there").strip())
    safe_url = html.escape(FRONTEND_URL, quote=True)
    subject = "Welcome to StatementFlow!"
    html_body = (
        f"<p>Hi {safe_name},</p>"
        "<p>Welcome to <strong>StatementFlow</strong>! Your account is ready with "
        "<strong>10 free PDF conversions every month</strong>.</p>"
        "<ul>"
        "<li>Convert multi-page &amp; password-protected bank PDFs into CSV, Excel (.xlsx), or Tally/CA CSV</li>"
        "<li>Automatic Indian &amp; global transaction categorization + visual spending charts</li>"
        "<li>Zero file storage — PDFs are parsed strictly in memory</li>"
        "</ul>"
        f'<p><a href="{safe_url}" style="display:inline-block;padding:12px 20px;'
        'background:#2563eb;color:#ffffff;text-decoration:none;border-radius:8px;'
        'font-weight:bold;">Open StatementFlow Dashboard</a></p>'
        "<p>Need help? Just reply to support.statementflow@gmail.com.</p>"
    )
    text_body = (
        f"Hi {user_name or 'there'},\n\n"
        "Welcome to StatementFlow! Your account is ready with 10 free PDF conversions every month.\n"
        f"Open your dashboard: {FRONTEND_URL}\n\n"
        "Need help? Email support.statementflow@gmail.com."
    )

    brevo_api_key = os.getenv("BREVO_API_KEY", "").strip()
    if brevo_api_key:
        return _send_via_brevo(
            brevo_api_key, to_email, user_name, subject, html_body, text_body
        )

    resend_api_key = os.getenv("RESEND_API_KEY", "").strip()
    if resend_api_key:
        return _send_via_resend(
            resend_api_key, to_email, subject, html_body, text_body
        )

    return False

def send_expiry_reminder_email(
    to_email: str,
    user_name: str,
    plan_name: str,
    expires_at: datetime
) -> bool:
    safe_name = html.escape((user_name or "there").strip())
    safe_plan = html.escape(plan_name)
    safe_url = html.escape(FRONTEND_URL, quote=True)
    exp_str = expires_at.strftime("%B %d, %Y")
    subject = f"Your StatementFlow {plan_name} Plan expires on {exp_str}"
    html_body = (
        f"<p>Hi {safe_name},</p>"
        f"<p>Friendly reminder: your StatementFlow <strong>{safe_plan} Plan</strong> "
        f"will expire on <strong>{exp_str}</strong>.</p>"
        "<p>Renew anytime from your dashboard to keep your higher monthly PDF quota, "
        "larger file limits, and priority extraction active without interruption.</p>"
        f'<p><a href="{safe_url}" style="display:inline-block;padding:12px 20px;'
        'background:#2563eb;color:#ffffff;text-decoration:none;border-radius:8px;'
        'font-weight:bold;">Renew Plan in Dashboard</a></p>'
        "<p>Questions? Reply to support.statementflow@gmail.com.</p>"
    )
    text_body = (
        f"Hi {user_name or 'there'},\n\n"
        f"Your StatementFlow {plan_name} Plan expires on {exp_str}.\n"
        f"Renew anytime from your dashboard: {FRONTEND_URL}\n"
    )

    brevo_api_key = os.getenv("BREVO_API_KEY", "").strip()
    if brevo_api_key:
        return _send_via_brevo(
            brevo_api_key, to_email, user_name, subject, html_body, text_body
        )

    resend_api_key = os.getenv("RESEND_API_KEY", "").strip()
    if resend_api_key:
        return _send_via_resend(
            resend_api_key, to_email, subject, html_body, text_body
        )

    return False


def run_expiry_reminders_sweep() -> int:
    """Send 3-day expiry reminders to eligible paid users (idempotent)."""
    now_utc = datetime.now(timezone.utc)
    cutoff = now_utc + timedelta(days=3)
    sent_count = 0

    db = get_database_session()
    try:
        candidates = (
            db.query(User)
            .filter(
                User.is_active == True,
                User.plan_tier != "free",
                User.plan_expires_at.isnot(None),
                User.plan_expires_at > now_utc,
                User.plan_expires_at <= cutoff,
            )
            .all()
        )
        for u in candidates:
            if u.expiry_reminder_sent_for and u.expiry_reminder_sent_for == u.plan_expires_at:
                continue
            plan_cfg = PLAN_CONFIG.get(u.plan_tier, PLAN_CONFIG["starter"])
            ok = send_expiry_reminder_email(
                u.email, u.name, plan_cfg["name"], u.plan_expires_at
            )
            if ok:
                u.expiry_reminder_sent_for = u.plan_expires_at
                db.commit()
                sent_count += 1
    except Exception:
        logger.exception("Expiry reminder sweep failed")
    finally:
        db.close()

    return sent_count




@app.post("/forgot-password")
@limiter.limit("3/minute")
async def forgot_password(
    request: Request,
    payload: ForgotPasswordRequest
):
    generic_response = {
        "message": (
            "If an account with that email exists, "
            "a password reset link has been sent."
        )
    }

    db = get_database_session()
    try:
        normalized_email = str(payload.email).strip().lower()
        user = db.query(User).filter(
            User.email == normalized_email
        ).first()

        if not user or not user.is_active:
            return generic_response

        token = create_password_reset_token(user.id, user.password_hash)
        reset_link = f"{FRONTEND_URL}/?reset_token={token}"
        user_name = user.name
    finally:
        db.close()

    await run_in_threadpool(
        send_reset_email,
        normalized_email,
        user_name,
        reset_link
    )
    return generic_response


@app.post("/reset-password")
@limiter.limit("5/minute")
def reset_password(
    request: Request,
    payload: ResetPasswordRequest
):
    token_data = decode_password_reset_token(payload.token)
    if not token_data:
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired password reset link."
        )

    try:
        user_id = int(token_data.get("sub"))
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=400,
            detail="Invalid password reset link."
        )

    token_fp = token_data.get("pwd_fp")
    if not token_fp:
        raise HTTPException(
            status_code=400,
            detail="Invalid password reset link."
        )

    db = get_database_session()
    try:
        user = db.query(User).filter(User.id == user_id).first()
        if not user or not user.is_active:
            raise HTTPException(
                status_code=400,
                detail="Invalid or expired password reset link."
            )

        # Single-use guarantee: token fingerprint must match current password hash
        if password_fingerprint(user.password_hash) != token_fp:
            raise HTTPException(
                status_code=400,
                detail="This reset link has already been used or is no longer valid."
            )

        user.password_hash = hash_password(payload.new_password)
        db.commit()

        return {
            "message": "Password updated successfully! You can now log in."
        }
    finally:
        db.close()


auth_scheme = HTTPBearer()


def get_authenticated_user_id(
    credentials: HTTPAuthorizationCredentials = Depends(auth_scheme)
):
    payload = decode_access_token(
        credentials.credentials
    )

    if payload is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token"
        )

    user_id = payload.get("sub")
    token_jti = payload.get("jti")

    if not user_id or not token_jti:
        raise HTTPException(
            status_code=401,
            detail="Invalid token"
        )

    try:
        user_id = int(user_id)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=401,
            detail="Invalid token"
        )

    db = get_database_session()

    try:
        revoked = db.query(RevokedToken).filter(
            RevokedToken.token_jti == token_jti
        ).first()

        if revoked:
            raise HTTPException(
                status_code=401,
                detail="Token has been revoked. Please login again."
            )

        user = db.query(User).filter(
            User.id == user_id
        ).first()

        if not user or not user.is_active:
            raise HTTPException(
                status_code=401,
                detail="User account is inactive or not found"
            )

        return user_id

    finally:
        db.close()


@app.post("/logout")
def logout_user(
    credentials: HTTPAuthorizationCredentials = Depends(auth_scheme),
    user_id: int = Depends(get_authenticated_user_id)
):
    payload = decode_access_token(
        credentials.credentials
    )

    if payload is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token"
        )

    token_jti = payload.get("jti")
    token_exp = payload.get("exp")

    if not token_jti or not token_exp:
        raise HTTPException(
            status_code=401,
            detail="Invalid token"
        )

    db = get_database_session()

    try:
        db.query(RevokedToken).filter(
            RevokedToken.expires_at <= datetime.now(timezone.utc)
        ).delete(synchronize_session=False)

        revoked_token = RevokedToken(
            token_jti=token_jti,
            expires_at=datetime.fromtimestamp(
                token_exp,
                timezone.utc
            )
        )

        db.add(revoked_token)
        db.commit()

    except IntegrityError:
        # Idempotent logout if duplicate concurrent requests arrive
        db.rollback()

    finally:
        db.close()

    return {
        "message": "Successfully logged out"
    }


@app.delete("/account")
@limiter.limit("5/minute")
def delete_account(
    request: Request,
    delete_data: AccountDeleteRequest,
    user_id: int = Depends(get_authenticated_user_id)
):
    db = get_database_session()

    try:
        user = db.query(User).filter(
            User.id == user_id
        ).first()

        if not user:
            raise HTTPException(
                status_code=404,
                detail="Account not found"
            )

        if not verify_password(
            delete_data.password,
            user.password_hash
        ):
            raise HTTPException(
                status_code=400,
                detail="Incorrect password"
            )

        db.delete(user)
        db.commit()

        return {
            "message": "Account deleted successfully"
        }

    except HTTPException:
        db.rollback()
        raise

    except Exception:
        db.rollback()
        logger.exception("Account deletion failed")

        raise HTTPException(
            status_code=500,
            detail="Unable to delete account"
        )

    finally:
        db.close()


@app.get("/me", response_model=UserPublic)
def get_current_user(
    user_id: int = Depends(get_authenticated_user_id)
):
    db = get_database_session()

    try:
        user = db.query(User).filter(
            User.id == user_id
        ).first()

        if not user:
            raise HTTPException(
                status_code=404,
                detail="User not found"
            )

        if not user.is_active:
            raise HTTPException(
                status_code=403,
                detail="Account is inactive"
            )

        return user

    finally:
        db.close()


@app.get("/dashboard")
def user_dashboard(
    background_tasks: BackgroundTasks,
    user_id: int = Depends(get_authenticated_user_id)
):
    db = get_database_session()

    try:
        user = db.query(User).filter(
            User.id == user_id
        ).first()

        if not user:
            raise HTTPException(
                status_code=404,
                detail="User not found"
            )

        if not user.is_active:
            raise HTTPException(
                status_code=403,
                detail="Account is inactive"
            )

        plan_tier, plan_cfg = get_effective_plan(user)
        if plan_tier != "free" and user.plan_expires_at:
            now_utc = datetime.now(timezone.utc)
            exp_utc = (
                user.plan_expires_at
                if user.plan_expires_at.tzinfo
                else user.plan_expires_at.replace(tzinfo=timezone.utc)
            )
            if now_utc < exp_utc <= now_utc + timedelta(days=3):
                if user.expiry_reminder_sent_for != user.plan_expires_at:
                    background_tasks.add_task(run_expiry_reminders_sweep)

        return {
            "message": "Welcome to StatementFlow Dashboard",
            "user": {
                "id": user.id,
                "name": user.name,
                "email": user.email,
                "plan_tier": plan_tier
            },
            "is_admin": is_admin_email(user.email),
            "referral_code": _ensure_user_referral_code(db, user),
            "referral_link": f"{FRONTEND_URL}/?ref={user.referral_code}",
            "bonus_pdfs": int(getattr(user, "bonus_pdfs", 0) or 0),
            "referrals_count": int(db.query(func.count(User.id)).filter(User.referred_by_id == user.id).scalar() or 0),
            "account_status": "active",
            "subscription": plan_tier,
            "plan_name": plan_cfg["name"],
            "monthly_limit": plan_cfg["monthly_limit"] + int(getattr(user, "bonus_pdfs", 0) or 0),
            "max_file_mb": plan_cfg["max_file_mb"],
            "plan_expires_at": (
                user.plan_expires_at.isoformat()
                if plan_tier != "free" and user.plan_expires_at
                else None
            )
        }

    finally:
        db.close()


@app.get("/usage")
def get_user_usage(
    user_id: int = Depends(get_authenticated_user_id)
):
    db = get_database_session()

    try:
        user = db.query(User).filter(User.id == user_id).first()
        if not user or not user.is_active:
            raise HTTPException(status_code=404, detail="User not found")

        plan_tier, plan_cfg = get_effective_plan(user)
        current_month = datetime.now(
            timezone.utc
        ).strftime("%Y-%m")

        usage = db.query(Usage).filter(
            Usage.user_id == user_id,
            Usage.month == current_month
        ).first()

        conversion_count = (
            usage.conversion_count if usage else 0
        )

        bonus_pdfs = int(getattr(user, "bonus_pdfs", 0) or 0)
        monthly_limit = plan_cfg["monthly_limit"] + bonus_pdfs

        return {
            "month": current_month,
            "conversion_count": conversion_count,
            "monthly_limit": monthly_limit,
            "bonus_pdfs": bonus_pdfs,
            "remaining": max(
                0,
                monthly_limit - conversion_count
            ),
            "plan_tier": plan_tier,
            "plan_name": plan_cfg["name"],
            "max_file_mb": plan_cfg["max_file_mb"],
            "plan_expires_at": (
                user.plan_expires_at.isoformat()
                if plan_tier != "free" and user.plan_expires_at
                else None
            )
        }

    finally:
        db.close()


@app.post("/upload-pdf")
@limiter.limit("5/minute")
async def upload_pdf(
    request: Request,
    file: UploadFile = File(...),
    pdf_password: str | None = Form(default=None),
    manual_mapping: str | None = Form(default=None),
    use_ocr: str | None = Form(default=None),
    user_id: int = Depends(get_authenticated_user_id)
):
    try:
        allowed_types = {
            "application/pdf",
            "image/jpeg",
            "image/jpg",
            "image/png",
            "image/webp"
        }
        mime_type = (file.content_type or "").lower()
        if mime_type == "image/jpg":
            mime_type = "image/jpeg"
        if mime_type not in allowed_types:
            raise HTTPException(
                status_code=400,
                detail="Only PDF, JPG, PNG, or WEBP statement files are allowed"
            )
        is_image_upload = mime_type.startswith("image/")

        # Pre-check plan quota & file size limit before reading/parsing PDF
        current_month = datetime.now(timezone.utc).strftime("%Y-%m")

        db_check = get_database_session()
        try:
            user_obj = db_check.query(User).filter(User.id == user_id).first()
            if not user_obj or not user_obj.is_active:
                raise HTTPException(status_code=404, detail="User not found")
            _, plan_cfg = get_effective_plan(user_obj)
            monthly_limit = plan_cfg["monthly_limit"] + int(getattr(user_obj, "bonus_pdfs", 0) or 0)
            max_file_mb = plan_cfg["max_file_mb"]

            existing_usage = db_check.query(Usage).filter(
                Usage.user_id == user_id,
                Usage.month == current_month
            ).first()
            if existing_usage and existing_usage.conversion_count >= monthly_limit:
                raise HTTPException(
                    status_code=429,
                    detail=f"Monthly limit ({monthly_limit} PDFs) reached. Upgrade your plan for more conversions."
                )
        finally:
            db_check.close()

        MAX_FILE_SIZE = max_file_mb * 1024 * 1024
        pdf_bytes = await file.read(MAX_FILE_SIZE + 1)

        if not pdf_bytes:
            raise HTTPException(
                status_code=400,
                detail="Empty PDF file"
            )

        if len(pdf_bytes) > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=413,
                detail=f"PDF file is too large. Your plan limit is {max_file_mb} MB."
            )

        if not is_image_upload and not pdf_bytes.startswith(b"%PDF-"):
            raise HTTPException(
                status_code=400,
                detail="Invalid PDF file."
            )

        clean_password = pdf_password if pdf_password else None
        if clean_password and len(clean_password) > 128:
            raise HTTPException(
                status_code=400,
                detail="PDF password is too long."
            )

        parsed_mapping = None
        if manual_mapping:
            try:
                raw_map = json.loads(manual_mapping)
                if isinstance(raw_map, dict):
                    parsed_mapping = {
                        str(k): int(v)
                        for k, v in raw_map.items()
                        if v is not None and str(v) != ""
                    }
            except Exception:
                raise HTTPException(
                    status_code=400,
                    detail="Invalid custom column mapping."
                )

        force_ocr = is_image_upload or str(use_ocr or "").strip().lower() in {"1", "true", "yes"}
        used_ocr = False

        if force_ocr:
            df, summary = await run_in_threadpool(
                extract_statement_with_ocr,
                pdf_bytes,
                mime_type=mime_type,
                filename=file.filename or "statement.pdf"
            )
            used_ocr = True
        else:
            # Offload CPU-bound pdfplumber parsing to threadpool so event loop stays responsive
            try:
                df, summary = await run_in_threadpool(
                    extract_statement,
                    BytesIO(pdf_bytes),
                    manual_mapping=parsed_mapping,
                    pdf_password=clean_password
                )
            except ValueError as parse_err:
                err_msg = str(parse_err)
                is_pw_err = "password" in err_msg.lower()
                if not is_pw_err and not parsed_mapping and is_ocr_configured():
                    df, summary = await run_in_threadpool(
                        extract_statement_with_ocr,
                        pdf_bytes,
                        mime_type="application/pdf",
                        filename=file.filename or "statement.pdf"
                    )
                    used_ocr = True
                else:
                    raise

        if "Date" not in df.columns:
            raise ValueError("Required Date column is missing.")

        df["Date"] = df["Date"].dt.strftime("%Y-%m-%d")

        df = df.astype(object).where(
            pd.notna(df),
            None
        )

        transactions = df.to_dict(orient="records")

        db = get_database_session()

        try:
            usage_statement = (
                insert(Usage)
                .values(
                    user_id=user_id,
                    month=current_month,
                    conversion_count=1
                )
                .on_conflict_do_update(
                    index_elements=[
                        Usage.user_id,
                        Usage.month
                    ],
                    set_={
                        "conversion_count": Usage.conversion_count + 1
                    },
                    where=(
                        Usage.conversion_count < monthly_limit
                    )
                )
                .returning(Usage.conversion_count)
            )

            result = db.execute(
                usage_statement
            ).scalar_one_or_none()

            if result is None:
                db.rollback()

                raise HTTPException(
                    status_code=429,
                    detail="Monthly conversion limit reached."
                )

            db.commit()

        finally:
            db.close()

        return {
            "message": "Transactions extracted successfully",
            "status": "processed",
            "ocr_used": used_ocr,
            "total_transactions": len(transactions),
            "summary": summary,
            "transactions": transactions
        }

    except HTTPException:
        raise

    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail=str(error)
        )

    except Exception:
        logger.exception("PDF processing failed")

        raise HTTPException(
            status_code=500,
            detail="An internal server error occurred."
        )

    finally:
        await file.close()


@app.post("/billing/create-order")
@limiter.limit("10/minute")
async def create_billing_order(
    request: Request,
    payload: CreateOrderRequest,
    user_id: int = Depends(get_authenticated_user_id)
):
    key_id, key_secret = _razorpay_credentials()
    if not key_id or not key_secret:
        raise HTTPException(
            status_code=503,
            detail="Online payments are being configured. Please try again shortly."
        )

    plan_cfg = PLAN_CONFIG.get(payload.plan)
    try:
        pricing = calculate_order_pricing(
            payload.plan,
            payload.billing_cycle,
            payload.coupon_code
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    db = get_database_session()
    try:
        user = db.query(User).filter(User.id == user_id).first()
        if not user or not user.is_active:
            raise HTTPException(status_code=404, detail="User not found")
        user_name = user.name
        user_email = user.email
    finally:
        db.close()

    receipt = f"sf_{user_id}_{payload.plan}_{int(datetime.now(timezone.utc).timestamp())}"
    try:
        rzp_order = await run_in_threadpool(
            _create_razorpay_order_api,
            key_id,
            key_secret,
            pricing["final_paise"],
            receipt,
            {
                "user_id": str(user_id),
                "plan_tier": payload.plan,
                "billing_cycle": pricing["billing_cycle"],
                "coupon": pricing["applied_coupon"] or ""
            }
        )
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="ignore")[:300]
        logger.error("Razorpay order creation failed (%s): %s", exc.code, err_body)
        raise HTTPException(
            status_code=502,
            detail="Payment gateway could not create order. Please try again."
        )
    except Exception:
        logger.exception("Razorpay order creation failed")
        raise HTTPException(
            status_code=502,
            detail="Could not connect to payment gateway."
        )

    order_id = rzp_order.get("id")
    if not order_id:
        raise HTTPException(status_code=502, detail="Invalid response from payment gateway.")

    db = get_database_session()
    try:
        db_order = PaymentOrder(
            user_id=user_id,
            plan_tier=payload.plan,
            amount_paise=pricing["final_paise"],
            currency="INR",
            billing_cycle=pricing["billing_cycle"],
            duration_days=pricing["duration_days"],
            coupon_code=pricing["applied_coupon"],
            razorpay_order_id=order_id,
            status="created"
        )
        db.add(db_order)
        db.commit()
    finally:
        db.close()

    return {
        "order_id": order_id,
        "amount": pricing["final_paise"],
        "currency": "INR",
        "key_id": key_id,
        "plan": payload.plan,
        "plan_name": plan_cfg["name"],
        "billing_cycle": pricing["billing_cycle"],
        "duration_days": pricing["duration_days"],
        "applied_coupon": pricing["applied_coupon"],
        "discount_pct": pricing["discount_pct"],
        "user_name": user_name,
        "user_email": user_email
    }


@app.post("/billing/verify-payment")
@limiter.limit("10/minute")
def verify_billing_payment(
    request: Request,
    payload: VerifyPaymentRequest,
    user_id: int = Depends(get_authenticated_user_id)
):
    _, key_secret = _razorpay_credentials()
    if not key_secret:
        raise HTTPException(status_code=503, detail="Payment verification is not configured.")

    if not _verify_razorpay_signature(
        payload.razorpay_order_id,
        payload.razorpay_payment_id,
        payload.razorpay_signature,
        key_secret
    ):
        raise HTTPException(status_code=400, detail="Invalid payment signature.")

    db = get_database_session()
    try:
        order = db.query(PaymentOrder).filter(
            PaymentOrder.razorpay_order_id == payload.razorpay_order_id,
            PaymentOrder.user_id == user_id
        ).first()
        if not order:
            raise HTTPException(status_code=404, detail="Payment order not found.")

        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise HTTPException(status_code=404, detail="User not found.")

        _activate_user_plan(db, user, order, payload.razorpay_payment_id)
        plan_tier, plan_cfg = get_effective_plan(user)

        return {
            "message": f"Upgraded to {plan_cfg['name']} plan successfully!",
            "plan_tier": plan_tier,
            "plan_name": plan_cfg["name"],
            "monthly_limit": plan_cfg["monthly_limit"],
            "max_file_mb": plan_cfg["max_file_mb"],
            "plan_expires_at": (
                user.plan_expires_at.isoformat() if user.plan_expires_at else None
            )
        }
    finally:
        db.close()


@app.post("/billing/webhook")
async def razorpay_webhook(request: Request):
    webhook_secret = os.getenv("RAZORPAY_WEBHOOK_SECRET", "").strip()
    if not webhook_secret:
        raise HTTPException(status_code=503, detail="Webhook secret not configured.")

    raw_body = await request.body()
    received_sig = request.headers.get("X-Razorpay-Signature", "").strip()
    expected_sig = hmac.new(
        webhook_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256
    ).hexdigest()

    if not received_sig or not hmac.compare_digest(expected_sig, received_sig):
        raise HTTPException(status_code=400, detail="Invalid webhook signature.")

    try:
        event = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload.")

    event_type = event.get("event", "")
    if event_type not in ("payment.captured", "order.paid"):
        return {"status": "ignored"}

    payment_entity = (
        event.get("payload", {})
        .get("payment", {})
        .get("entity", {})
    )
    order_id = payment_entity.get("order_id")
    payment_id = payment_entity.get("id")
    if not order_id or not payment_id:
        return {"status": "ignored"}

    db = get_database_session()
    try:
        order = db.query(PaymentOrder).filter(
            PaymentOrder.razorpay_order_id == order_id
        ).first()
        if not order:
            return {"status": "order_not_found"}
        user = db.query(User).filter(User.id == order.user_id).first()
        if not user:
            return {"status": "user_not_found"}
        _activate_user_plan(db, user, order, payment_id)
        return {"status": "ok"}
    finally:
        db.close()


@app.get("/billing/history")
def get_billing_history(
    user_id: int = Depends(get_authenticated_user_id)
):
    db = get_database_session()
    try:
        orders = (
            db.query(PaymentOrder)
            .filter(PaymentOrder.user_id == user_id)
            .order_by(PaymentOrder.created_at.desc())
            .limit(25)
            .all()
        )

        items = []
        for o in orders:
            cfg = PLAN_CONFIG.get(o.plan_tier, {})
            inv_year = (o.paid_at or o.created_at or datetime.now(timezone.utc)).year
            items.append({
                "id": o.id,
                "invoice_number": f"SF-{inv_year}-{o.id:04d}",
                "plan_tier": o.plan_tier,
                "plan_name": cfg.get("name", o.plan_tier.title()),
                "amount_inr": round((o.amount_paise or 0) / 100.0, 2),
                "currency": o.currency or "INR",
                "status": o.status,
                "razorpay_order_id": o.razorpay_order_id,
                "razorpay_payment_id": o.razorpay_payment_id,
                "created_at": o.created_at.isoformat() if o.created_at else None,
                "paid_at": o.paid_at.isoformat() if o.paid_at else None
            })

        return {"payments": items}
    finally:
        db.close()


@app.post("/preview-pdf-tables")
@limiter.limit("10/minute")
async def preview_pdf_tables(
    request: Request,
    file: UploadFile = File(...),
    pdf_password: str | None = Form(default=None),
    user_id: int = Depends(get_authenticated_user_id)
):
    pdf_bytes = await file.read(15 * 1024 * 1024)
    if not pdf_bytes or not pdf_bytes.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="Invalid PDF file.")

    clean_pw = pdf_password if pdf_password else None
    try:
        candidates = await run_in_threadpool(
            get_table_candidates,
            BytesIO(pdf_bytes),
            pdf_password=clean_pw
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if not candidates:
        raise HTTPException(
            status_code=400,
            detail="No tables found in this PDF for manual column mapping."
        )

    rows = candidates[0]["rows"][:6]
    max_cols = max((len(r) for r in rows), default=0)
    return {
        "columns_count": max_cols,
        "preview_rows": rows
    }


@app.post("/billing/validate-coupon")
@limiter.limit("15/minute")
def validate_coupon(
    request: Request,
    payload: ValidateCouponRequest,
    user_id: int = Depends(get_authenticated_user_id)
):
    try:
        pricing = calculate_order_pricing(
            payload.plan,
            payload.billing_cycle,
            payload.coupon_code
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return {
        "valid": True,
        "coupon_code": pricing["applied_coupon"],
        "discount_pct": pricing["discount_pct"],
        "base_inr": round(pricing["base_paise"] / 100.0, 2),
        "final_inr": round(pricing["final_paise"] / 100.0, 2),
        "duration_days": pricing["duration_days"]
    }


def _require_admin_user(db, user_id: int) -> User:
    user = db.query(User).filter(User.id == user_id).first()
    if not user or not user.is_active or not is_admin_email(user.email):
        raise HTTPException(status_code=403, detail="Admin access required.")
    return user


@app.get("/admin/stats")
def get_admin_stats(
    user_id: int = Depends(get_authenticated_user_id)
):
    db = get_database_session()
    try:
        _require_admin_user(db, user_id)
        now_utc = datetime.now(timezone.utc)
        current_month = now_utc.strftime("%Y-%m")

        total_users = db.query(func.count(User.id)).scalar() or 0
        paid_users = (
            db.query(User)
            .filter(
                User.plan_tier != "free",
                User.plan_expires_at.isnot(None),
                User.plan_expires_at > now_utc
            )
            .all()
        )
        tier_counts = {"starter": 0, "pro": 0, "business": 0}
        for pu in paid_users:
            if pu.plan_tier in tier_counts:
                tier_counts[pu.plan_tier] += 1

        total_rev_paise = (
            db.query(func.coalesce(func.sum(PaymentOrder.amount_paise), 0))
            .filter(PaymentOrder.status == "paid")
            .scalar()
            or 0
        )
        month_conversions = (
            db.query(func.coalesce(func.sum(Usage.conversion_count), 0))
            .filter(Usage.month == current_month)
            .scalar()
            or 0
        )

        recent_payments = (
            db.query(PaymentOrder, User.email)
            .join(User, PaymentOrder.user_id == User.id)
            .order_by(PaymentOrder.created_at.desc())
            .limit(10)
            .all()
        )

        return {
            "total_users": int(total_users),
            "active_paid_users": len(paid_users),
            "tier_counts": tier_counts,
            "total_revenue_inr": round(float(total_rev_paise) / 100.0, 2),
            "month_conversions": int(month_conversions),
            "current_month": current_month,
            "recent_payments": [
                {
                    "email": email,
                    "plan_tier": po.plan_tier,
                    "billing_cycle": getattr(po, "billing_cycle", "monthly"),
                    "amount_inr": round((po.amount_paise or 0) / 100.0, 2),
                    "status": po.status,
                    "coupon_code": getattr(po, "coupon_code", None),
                    "date": (po.paid_at or po.created_at).isoformat() if (po.paid_at or po.created_at) else None
                }
                for po, email in recent_payments
            ]
        }
    finally:
        db.close()


@app.post("/admin/send-expiry-reminders")
@limiter.limit("3/minute")
async def trigger_expiry_reminders(
    request: Request,
    user_id: int = Depends(get_authenticated_user_id)
):
    db = get_database_session()
    try:
        _require_admin_user(db, user_id)
    finally:
        db.close()

    sent = await run_in_threadpool(run_expiry_reminders_sweep)
    return {
        "message": f"Expiry reminder check complete. Sent {sent} email(s).",
        "sent_count": sent
    }


@app.post("/feedback")
@limiter.limit("5/minute")
async def submit_feedback(
    request: Request,
    payload: FeedbackRequest,
    user_id: int = Depends(get_authenticated_user_id)
):
    db = get_database_session()
    try:
        user = db.query(User).filter(User.id == user_id).first()
        if not user or not user.is_active:
            raise HTTPException(status_code=404, detail="User not found")
        user_name = user.name or "User"
        user_email = user.email
        plan_tier = user.plan_tier or "free"
    finally:
        db.close()

    support_email = os.getenv("BREVO_SENDER_EMAIL", "support.statementflow@gmail.com").strip()
    brevo_key = os.getenv("BREVO_API_KEY", "").strip()
    safe_bank = html.escape(payload.bank_name.strip())
    safe_msg = html.escape(payload.message.strip()).replace("\n", "<br>")
    subject = f"[StatementFlow Feedback] {payload.bank_name.strip()[:50]}"
    html_body = (
        f"<h3>New User Feedback / Bank Layout Report</h3>"
        f"<p><strong>User:</strong> {html.escape(user_name)} ({html.escape(user_email)}) &middot; Plan: {html.escape(plan_tier)}</p>"
        f"<p><strong>Bank / Topic:</strong> {safe_bank}</p>"
        f"<p><strong>Message:</strong><br>{safe_msg}</p>"
    )
    text_body = (
        f"User: {user_name} ({user_email}) | Plan: {plan_tier}\n"
        f"Bank / Topic: {payload.bank_name.strip()}\n"
        f"Message:\n{payload.message.strip()}"
    )

    if brevo_key:
        await run_in_threadpool(
            _send_via_brevo,
            brevo_key,
            support_email,
            "StatementFlow Support",
            subject,
            html_body,
            text_body
        )

    return {"message": "Thank you! Your feedback has been sent to our team."}


@app.post("/public/form-submit")
@limiter.limit("5/minute")
async def submit_public_website_form(request: Request):
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid form payload.")

    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Invalid form payload.")

    allowed_types = {
        "contact": "Contact & Support",
        "bank_request": "New Bank Format Request",
        "enterprise": "CA / Enterprise Bulk Inquiry",
        "feedback": "Product Feedback & Feature Request",
    }
    form_type = str(body.get("form_type") or "contact").strip().lower()
    if form_type not in allowed_types:
        raise HTTPException(status_code=400, detail="Unsupported form type.")

    name = str(body.get("name") or "").strip()[:120]
    email = str(body.get("email") or "").strip()[:160]
    message = str(body.get("message") or "").strip()[:2500]
    extra = body.get("fields") if isinstance(body.get("fields"), dict) else {}

    if len(name) < 2:
        raise HTTPException(status_code=400, detail="Please enter your name.")
    if "@" not in email or "." not in email:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    if len(message) < 5 and not extra:
        raise HTTPException(status_code=400, detail="Please enter a few details before submitting.")

    form_label = allowed_types[form_type]
    support_email = os.getenv("BREVO_SENDER_EMAIL", "support.statementflow@gmail.com").strip()
    brevo_key = os.getenv("BREVO_API_KEY", "").strip()

    extra_html_rows = ""
    extra_text_rows = ""
    for k, v in list(extra.items())[:10]:
        ks = str(k).strip()[:60]
        vs = str(v).strip()[:400]
        if ks and vs:
            extra_html_rows += f"<p><strong>{html.escape(ks)}:</strong> {html.escape(vs)}</p>"
            extra_text_rows += f"{ks}: {vs}\n"

    subject = f"[StatementFlow {form_label}] from {name[:40]}"
    html_body = (
        f"<h3>New {html.escape(form_label)}</h3>"
        f"<p><strong>Name:</strong> {html.escape(name)}</p>"
        f"<p><strong>Email:</strong> {html.escape(email)}</p>"
        f"{extra_html_rows}"
        f"<p><strong>Message / Notes:</strong><br>{html.escape(message or '-').replace(chr(10), '<br>')}</p>"
    )
    text_body = (
        f"Form: {form_label}\n"
        f"Name: {name}\n"
        f"Email: {email}\n"
        f"{extra_text_rows}"
        f"Message:\n{message or '-'}"
    )

    if brevo_key:
        await run_in_threadpool(
            _send_via_brevo,
            brevo_key,
            support_email,
            "StatementFlow Support",
            subject,
            html_body,
            text_body
        )

    return {"message": f"Thank you! Your {form_label.lower()} has been sent to our team."}


@app.post("/billing/dodo/create-checkout")
@limiter.limit("10/minute")
async def create_dodo_checkout(
    request: Request,
    payload: CreateOrderRequest,
    user_id: int = Depends(get_authenticated_user_id)
):
    if not is_dodo_configured():
        raise HTTPException(
            status_code=503,
            detail="International checkout is being configured. You can switch to INR (Razorpay) or try again shortly."
        )

    db = get_database_session()
    try:
        user = db.query(User).filter(User.id == user_id).first()
        if not user or not user.is_active:
            raise HTTPException(status_code=404, detail="User not found")
        user_email = user.email
        user_name = user.name
    finally:
        db.close()

    return_url = f"{FRONTEND_URL}/?payment=dodo_success"
    try:
        session_info = await run_in_threadpool(
            create_dodo_checkout_session,
            user_id=user_id,
            user_email=user_email,
            user_name=user_name,
            plan=payload.plan,
            billing_cycle=payload.billing_cycle,
            return_url=return_url,
            coupon_code=payload.coupon_code
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return session_info


@app.post("/billing/dodo/webhook")
async def dodo_payments_webhook(request: Request):
    raw_body = await request.body()
    wh_id = request.headers.get("webhook-id", "")
    wh_ts = request.headers.get("webhook-timestamp", "")
    wh_sig = request.headers.get("webhook-signature", "")

    if not verify_dodo_webhook_signature(raw_body, wh_id, wh_ts, wh_sig):
        raise HTTPException(status_code=401, detail="Invalid Dodo webhook signature.")

    try:
        event = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid webhook JSON payload.")

    event_type = str(event.get("type") or "").strip().lower()
    if event_type not in {"payment.succeeded", "subscription.active", "subscription.renewed"}:
        return {"status": "ignored", "event_type": event_type}

    data = event.get("data") or {}
    meta = data.get("metadata") or {}
    plan = str(meta.get("plan") or "pro").strip().lower()
    if plan not in {"starter", "pro", "business"}:
        plan = "pro"
    billing_cycle = "yearly" if str(meta.get("billing_cycle") or "").lower() == "yearly" else "monthly"
    try:
        duration_days = int(meta.get("duration_days") or (365 if billing_cycle == "yearly" else 30))
    except Exception:
        duration_days = 365 if billing_cycle == "yearly" else 30

    payment_ref = str(data.get("payment_id") or data.get("subscription_id") or wh_id or "").strip()
    order_key = f"dodo_{payment_ref}" if payment_ref else f"dodo_{int(time.time())}"
    coupon_code = str(meta.get("coupon_code") or "").strip().upper() or None

    db = get_database_session()
    try:
        # Idempotency check
        existing = db.query(PaymentOrder).filter(PaymentOrder.razorpay_order_id == order_key).first()
        if existing and existing.status == "paid":
            return {"status": "already_processed"}

        user = None
        raw_uid = meta.get("user_id")
        if raw_uid and str(raw_uid).isdigit():
            user = db.query(User).filter(User.id == int(raw_uid)).first()
        if not user:
            cust_email = ((data.get("customer") or {}).get("email") or "").strip().lower()
            if cust_email:
                user = db.query(User).filter(User.email == cust_email).first()
        if not user:
            return {"status": "user_not_found"}

        now_utc = datetime.now(timezone.utc)
        base_expiry = user.plan_expires_at if (user.plan_expires_at and user.plan_expires_at > now_utc) else now_utc
        user.plan_tier = plan
        user.plan_expires_at = base_expiry + timedelta(days=duration_days)
        user.expiry_reminder_sent_for = None

        amount_minor = int(data.get("total_amount") or USD_CENTS_MAP.get((plan, billing_cycle), 1200))
        currency = str(data.get("currency") or "USD").upper()[:10]

        if not existing:
            order = PaymentOrder(
                user_id=user.id,
                plan_tier=plan,
                amount_paise=amount_minor,
                currency=currency,
                billing_cycle=billing_cycle,
                duration_days=duration_days,
                coupon_code=coupon_code,
                razorpay_order_id=order_key,
                razorpay_payment_id=payment_ref or order_key,
                status="paid",
                paid_at=now_utc
            )
            db.add(order)
        else:
            existing.status = "paid"
            existing.paid_at = now_utc

        db.commit()
        return {"status": "activated", "plan": plan, "user_id": user.id}
    finally:
        db.close()
