
from sqlalchemy import (
    Column,
    Integer,
    String,
    DateTime,
    Boolean,
    UniqueConstraint,
    foreignkey
)
from sqlalchemy.sql import func
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class User(Base):

    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)

    name = Column(String(100), nullable=False)

    email = Column(
        String(255),
        unique=True,
        index=True,
        nullable=False
    )
    password_hash = Column(
    String(255),
    nullable=False
    )
    is_active = Column(Boolean, default=True, nullable=False)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )


class Usage(Base):

    __tablename__ = "usage"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "month",
            name="uq_usage_user_month"
        ),
    )
    id = Column(Integer, primary_key=True, index=True)
   
    user_id = Column(
    Integer,
    ForeignKey("users.id", ondelete="CASCADE"),
    nullable=False,
    index=True
    )
    

    conversion_count = Column(
        Integer,
        default=0,
        nullable=False
    )

    month = Column(
        String(7),
        nullable=False
    )

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )
    
class RevokedToken(Base):

    __tablename__ = "revoked_tokens"

    id = Column(
        Integer,
        primary_key=True,
        index=True
    )

    token_jti = Column(
        String(255),
        unique=True,
        index=True,
        nullable=False
    )

    expires_at = Column(
        DateTime(timezone=True),
        nullable=False
    )

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )
