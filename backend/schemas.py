from typing import Literal
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class UserRegister(BaseModel):

    name: str = Field(
        min_length=2,
        max_length=100
    )

    email: EmailStr

    password: str = Field(
        min_length=12,
        max_length=128
    )

    referral_code: str | None = Field(default=None, max_length=24)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        value = value.strip()

        if not value:
            raise ValueError("Name cannot be empty")

        return value


class UserPublic(BaseModel):

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: EmailStr
    plan_tier: str = "free"


class UserLogin(BaseModel):

    email: EmailStr

    password: str = Field(
        min_length=1,
        max_length=128
    )


class TokenResponse(BaseModel):

    access_token: str
    token_type: str = "bearer"


class AccountDeleteRequest(BaseModel):

    password: str = Field(
        min_length=1,
        max_length=128
    )


class ForgotPasswordRequest(BaseModel):

    email: EmailStr


class ResetPasswordRequest(BaseModel):

    token: str = Field(
        min_length=10,
        max_length=1024
    )

    new_password: str = Field(
        min_length=12,
        max_length=128
    )


class CreateOrderRequest(BaseModel):

    plan: Literal["starter", "pro", "business"]
    billing_cycle: Literal["monthly", "yearly"] = "monthly"
    coupon_code: str | None = Field(default=None, max_length=32)


class ValidateCouponRequest(BaseModel):

    plan: Literal["starter", "pro", "business"]
    billing_cycle: Literal["monthly", "yearly"] = "monthly"
    coupon_code: str = Field(min_length=2, max_length=32)


class VerifyPaymentRequest(BaseModel):

    razorpay_order_id: str = Field(min_length=5, max_length=128)
    razorpay_payment_id: str = Field(min_length=5, max_length=128)
    razorpay_signature: str = Field(min_length=16, max_length=256)


class GoogleAuthRequest(BaseModel):

    credential: str = Field(min_length=20, max_length=8192)
    referral_code: str | None = Field(default=None, max_length=24)


class FeedbackRequest(BaseModel):

    bank_name: str = Field(min_length=2, max_length=80)
    message: str = Field(min_length=5, max_length=1500)
