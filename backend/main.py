import html
import json
import logging
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone
from io import BytesIO

import pandas as pd
from fastapi import (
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
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from backend.conversion import extract_statement
from backend.database import (
    get_database_engine,
    get_database_session
)
from backend.models import RevokedToken, Usage, User
from backend.schemas import (
    AccountDeleteRequest,
    ForgotPasswordRequest,
    ResetPasswordRequest,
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
def register_user(request: Request, user_data: UserRegister):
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

        return {
            "message": "Welcome to StatementFlow Dashboard",
            "user": {
                "id": user.id,
                "name": user.name,
                "email": user.email
            },
            "account_status": "active",
            "subscription": "free"
        }

    finally:
        db.close()


@app.get("/usage")
def get_user_usage(
    user_id: int = Depends(get_authenticated_user_id)
):
    db = get_database_session()

    try:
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

        monthly_limit = MONTHLY_CONVERSION_LIMIT

        return {
            "month": current_month,
            "conversion_count": conversion_count,
            "monthly_limit": monthly_limit,
            "remaining": max(
                0,
                monthly_limit - conversion_count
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
    user_id: int = Depends(get_authenticated_user_id)
):
    try:
        if file.content_type != "application/pdf":
            raise HTTPException(
                status_code=400,
                detail="Only PDF files are allowed"
            )

        # Pre-check monthly quota before reading/parsing PDF to avoid wasting CPU
        current_month = datetime.now(timezone.utc).strftime("%Y-%m")
        monthly_limit = MONTHLY_CONVERSION_LIMIT

        db_check = get_database_session()
        try:
            existing_usage = db_check.query(Usage).filter(
                Usage.user_id == user_id,
                Usage.month == current_month
            ).first()
            if existing_usage and existing_usage.conversion_count >= monthly_limit:
                raise HTTPException(
                    status_code=429,
                    detail="Monthly conversion limit reached."
                )
        finally:
            db_check.close()

        MAX_FILE_SIZE = 5 * 1024 * 1024
        pdf_bytes = await file.read(MAX_FILE_SIZE + 1)

        if not pdf_bytes:
            raise HTTPException(
                status_code=400,
                detail="Empty PDF file"
            )

        if len(pdf_bytes) > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=413,
                detail="PDF file is too large. Maximum size is 5 MB."
            )

        if not pdf_bytes.startswith(b"%PDF-"):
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

        # Offload CPU-bound pdfplumber parsing to threadpool so event loop stays responsive
        df, summary = await run_in_threadpool(
            extract_statement,
            BytesIO(pdf_bytes),
            pdf_password=clean_password
        )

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
