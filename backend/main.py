
import logging
from io import BytesIO
from datetime import datetime, timezone

import pandas as pd
from slowapi.middleware import SlowAPIMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from fastapi import (
    FastAPI,
    Request,
    UploadFile,
    File,
    Depends,
    HTTPException,
    status
)

from fastapi.middleware.cors import CORSMiddleware

from fastapi.security import (
    HTTPBearer,
    HTTPAuthorizationCredentials
)

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from backend.conversion import extract_statement
from backend.models import User, Usage, RevokedToken
from backend.schemas import (
    UserRegister,
    UserPublic,
    UserLogin,
    TokenResponse,
    AccountDeleteRequest
)
from backend.database import (
    get_database_session,
    get_database_engine
)

from backend.security import (
    decode_access_token,
    verify_password,
    create_access_token,
    hash_password
)
logger = logging.getLogger(__name__)


app = FastAPI(
    title="StatementFlow API",
    description="StatementFlow Backend API",
    version="1.0.0"
)
limiter = Limiter(key_func=get_remote_address)

app.state.limiter = limiter
app.add_exception_handler(
    RateLimitExceeded,
    _rate_limit_exceeded_handler
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
    "https://statementflow-1.onrender.com"
],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)
app.add_middleware(SlowAPIMiddleware)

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

        return {
            "message": "Successfully logged out"
        }

    finally:
        db.close()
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

        monthly_limit = 10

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
    user_id: int = Depends(get_authenticated_user_id)
):
    try:
        if file.content_type != "application/pdf":
            raise HTTPException(
                status_code=400,
                detail="Only PDF files are allowed"
            )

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

        df, summary = extract_statement(
            BytesIO(pdf_bytes)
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
            current_month = datetime.now(
                timezone.utc
            ).strftime("%Y-%m")

            monthly_limit = 10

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
                        "conversion_count":
                            Usage.conversion_count + 1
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
        

