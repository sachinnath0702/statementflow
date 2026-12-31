from alembic import op
import sqlalchemy as sa


revision = "0005_revoked_tokens"
down_revision = "0004_usage_unique"
branch_labels = None
depends_on = None


def upgrade():

    op.create_table(
        "revoked_tokens",

        sa.Column(
            "id",
            sa.Integer(),
            primary_key=True
        ),

        sa.Column(
            "token_jti",
            sa.String(255),
            nullable=False,
            unique=True
        ),

        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            nullable=False
        ),

        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now()
        )
    )

    op.create_index(
        "ix_revoked_tokens_token_jti",
        "revoked_tokens",
        ["token_jti"],
        unique=True
    )


def downgrade():

    op.drop_index(
        "ix_revoked_tokens_token_jti",
        table_name="revoked_tokens"
    )

    op.drop_table("revoked_tokens")
