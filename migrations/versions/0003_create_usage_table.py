
from alembic import op
import sqlalchemy as sa


revision = "0003_create_usage"
down_revision = "0002_add_password_hash"
branch_labels = None
depends_on = None


def upgrade():

    op.create_table(
        "usage",

        sa.Column(
            "id",
            sa.Integer(),
            primary_key=True
        ),

        sa.Column(
            "user_id",
            sa.Integer(),
            nullable=False
        ),

        sa.Column(
            "conversion_count",
            sa.Integer(),
            nullable=False,
            server_default="0"
        ),

        sa.Column(
            "month",
            sa.String(7),
            nullable=False
        ),

        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now()
        )
    )

    op.create_index(
        "ix_usage_id",
        "usage",
        ["id"]
    )

    op.create_index(
        "ix_usage_user_id",
        "usage",
        ["user_id"]
    )


def downgrade():

    op.drop_index(
        "ix_usage_user_id",
        table_name="usage"
    )

    op.drop_index(
        "ix_usage_id",
        table_name="usage"
    )

    op.drop_table("usage")
