
from pydantic import BaseModel, Field, field_validator


class UserRegister(BaseModel):

    name: str = Field(
        min_length=2,
        max_length=100
    )

    email: str = Field(
        min_length=5,
        max_length=255
    )

    password: str = Field(
        min_length=12,
        max_length=128
    )

    @field_validator("email")
    @classmethod
    def validate_email(cls, value):

        value = value.strip().lower()

        if "@" not in value or "." not in value.split("@")[-1]:
            raise ValueError("Invalid email address")

        return value

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):

        return value.strip()
