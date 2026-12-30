
from alembic import op
import sqlalchemy as sa


revision = "0002_add_password_hash"
down_revision = "0001_create_users"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "users",
        sa.Column(
            "password_hash",
            sa.String(length=255),
            nullable=False
        )
    )


def downgrade():
    op.drop_column(
        "users",
        "password_hash"
    )
  
